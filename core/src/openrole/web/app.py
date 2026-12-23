"""FastAPI app: dashboard, runs, results, companies, settings (users and filters), health check."""

import hashlib
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from urllib.parse import urlencode, urlsplit

from fastapi import FastAPI, Form, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context
from jinja2.runtime import Context
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from openrole import __version__
from openrole.config import Config, Filters, Settings, User
from openrole.config_store import ConfigFileError, ConfigStore
from openrole.db.models import Job, Run, utcnow
from openrole.web import queries

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=HERE / "templates")

PAGE_SIZE = 50
RUNS_PAGE_SIZE = 25
USER_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
NOTICES = {
    "created": "User added. Matching open roles go out with the next run.",
    "saved": "Saved. Changes apply from the next run; newly matching roles are emailed then.",
    "deleted": "User removed.",
}


def local(value: datetime | None, fmt: str = "%Y-%m-%d %H:%M") -> str:
    """Server-local time (TZ of the container) for a stored UTC time."""
    return value.astimezone().strftime(fmt) if value else ""


def ago(value: datetime | None, now: datetime | None = None) -> str:
    if value is None:
        return "never"
    seconds = int(((now or datetime.now(UTC)) - value).total_seconds())
    future = seconds < 0
    seconds = abs(seconds)
    if seconds < 60:
        return "in under a minute" if future else "just now"
    unit, size = next(u for u in (("d", 86400), ("h", 3600), ("min", 60)) if seconds >= u[1])
    amount = f"{seconds // size} {unit}"
    return f"in {amount}" if future else f"{amount} ago"


def duration(start: datetime | None, end: datetime | None) -> str:
    if start is None or end is None:
        return "running"
    seconds = int((end - start).total_seconds())
    return f"{seconds // 60} min {seconds % 60:02d} s" if seconds >= 60 else f"{seconds} s"


templates.env.filters["local"] = local


@pass_context
def ago_filter(context: Context, value: datetime | None) -> str:
    """`ago` relative to the page's `now`, so tests and the page agree on the time."""
    return ago(value, context.get("now"))


templates.env.filters["ago"] = ago_filter
templates.env.globals["duration"] = duration
templates.env.globals["version"] = __version__


def keywords(text: str) -> list[str]:
    """One keyword per line or separated by commas; blanks and duplicates are dropped."""
    seen: list[str] = []
    for part in re.split(r"[,\n]", text):
        word = part.strip()
        if word and word not in seen:
            seen.append(word)
    return seen


def user_version(user: User) -> str:
    """Changes with every value of the user; shows if config.yaml was edited in the meantime."""
    return hashlib.sha256(user.model_dump_json().encode()).hexdigest()[:16]


class UserChanged(Exception):
    """The user was changed after the form was opened."""

    def __init__(self, current: User) -> None:
        super().__init__("changed in the meantime")
        self.current = current


@dataclass
class UserForm:
    """The values of the user form as typed, so a rejected form is shown again unchanged."""

    id: str = ""
    name: str = ""
    email: str = ""
    companies: tuple[str, ...] = ()
    title_any: str = ""
    title_also_any: str = ""
    location_any: str = ""
    version: str = ""
    """`user_version` of the user the form was opened with."""

    @classmethod
    def of(cls, user: User) -> UserForm:
        return cls(
            id=user.id,
            name=user.name,
            email=user.email,
            companies=tuple(user.companies),
            title_any="\n".join(user.filters.title_any),
            title_also_any="\n".join(user.filters.title_also_any),
            location_any="\n".join(user.filters.location_any),
            version=user_version(user),
        )

    def to_user(self, base: User | None = None) -> User:
        data = base.model_dump() if base else {}
        data.update(
            id=self.id.strip(),
            name=self.name.strip(),
            email=self.email.strip(),
            companies=list(self.companies),
            filters=Filters(
                title_any=keywords(self.title_any),
                title_also_any=keywords(self.title_also_any),
                location_any=keywords(self.location_any),
            ).model_dump(),
        )
        return User.model_validate(data)


def error_messages(error: ValidationError) -> list[str]:
    messages = []
    for item in error.errors():
        where = ".".join(str(p) for p in item["loc"] if not isinstance(p, int))
        message = item["msg"].removeprefix("Value error, ")
        messages.append(f"{where}: {message}" if where else message)
    return messages


def create_app(
    store: ConfigStore,
    sessions: sessionmaker[Session],
    *,
    settings: Settings | None = None,
    next_run: Callable[[], datetime | None] | None = None,
    on_start: Callable[[], None] | None = None,
    on_stop: Callable[[], None] | None = None,
    now: Callable[[], datetime] = utcnow,
) -> FastAPI:
    """The web app; `on_start`/`on_stop` start and stop the scheduler with the server."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if on_start:
            on_start()
        yield
        if on_stop:
            on_stop()

    app = FastAPI(title="OpenRole", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    @app.middleware("http")
    async def same_origin_posts(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """No login, so at least refuse form posts sent by other websites (CSRF)."""
        if request.method == "POST":
            origin = request.headers.get("origin")
            site = request.headers.get("sec-fetch-site")
            host = request.headers.get("host")
            if site == "cross-site" or (origin and urlsplit(origin).netloc != host):
                return Response("cross-site request refused", status_code=403)
        return await call_next(request)

    def safe_next_run() -> datetime | None:
        try:
            return next_run() if next_run else None
        except Exception:
            return None

    def page(
        request: Request, name: str, active: str, status_code: int = 200, **context: object
    ) -> HTMLResponse:
        notice = NOTICES.get(request.query_params.get("notice", ""))
        return templates.TemplateResponse(
            request,
            name,
            {"config": store.config, "active": active, "notice": notice, "now": now(), **context},
            status_code=status_code,
        )

    @app.get("/", response_class=HTMLResponse)
    def dashboard(request: Request) -> HTMLResponse:
        config = store.config
        current = now()
        with sessions() as session:
            runs = queries.run_rows(session, limit=6)
            companies = queries.company_statuses(session, config)
            pending = queries.pending_statuses(session, config)
            newest = queries.results(session, config, queries.ResultQuery(since_days=7), current)
        return page(
            request,
            "dashboard.html",
            "dashboard",
            runs=runs,
            last_run=runs[0] if runs else None,
            next_run=safe_next_run(),
            companies=companies,
            problems=[c for c in companies if c.status and c.status != "ok"],
            open_roles=sum(c.open_roles for c in companies),
            pending=pending,
            pending_total=sum(p.count for p in pending),
            newest=newest[:12],
            newest_total=len(newest),
        )

    @app.get("/runs", response_class=HTMLResponse)
    def runs_page(
        request: Request, page_no: Annotated[int, Query(alias="page", ge=1)] = 1
    ) -> HTMLResponse:
        with sessions() as session:
            total = queries.count_runs(session)
            runs = queries.run_rows(
                session, limit=RUNS_PAGE_SIZE, offset=(page_no - 1) * RUNS_PAGE_SIZE
            )
        pages = max(1, -(-total // RUNS_PAGE_SIZE))
        return page(
            request, "runs.html", "runs", runs=runs, total=total, page_no=page_no, pages=pages
        )

    @app.get("/runs/{run_id}", response_class=HTMLResponse)
    def run_page(request: Request, run_id: int) -> HTMLResponse:
        with sessions() as session:
            run = session.get(Run, run_id)
            if run is None:
                raise HTTPException(status_code=404, detail="unknown run")
            row = queries.run_row(session, run)
            companies = queries.run_companies(session, run_id)
            end = run.finished_at or now()
            new = queries.jobs_between(session, Job.first_seen, run.started_at, end)
            removed = queries.jobs_between(session, Job.removed_at, run.started_at, end)
            newer = session.scalar(select(func.min(Run.id)).where(Run.started_at > run.started_at))
            older = session.scalar(select(func.max(Run.id)).where(Run.started_at < run.started_at))
        return page(
            request,
            "run.html",
            "runs",
            run=row,
            companies=companies,
            new=new,
            removed=removed,
            newer=newer,
            older=older,
        )

    @app.get("/results", response_class=HTMLResponse)
    def results_page(
        request: Request,
        q: str = "",
        company: str = "",
        user: str = "",
        state: str = "open",
        since: str = "",
        page_no: Annotated[int, Query(alias="page", ge=1)] = 1,
    ) -> HTMLResponse:
        if state not in {"open", "removed", "all"}:
            state = "open"
        since_days = int(since) if since.isdigit() and int(since) > 0 else None
        query = queries.ResultQuery(q.strip(), company, user, state, since_days)
        with sessions() as session:
            rows = queries.results(session, store.config, query, now())
        pages = max(1, -(-len(rows) // PAGE_SIZE))
        page_no = min(page_no, pages)
        params = {"q": q, "company": company, "user": user, "state": state, "since": since}
        base_query = urlencode({k: v for k, v in params.items() if v})
        return page(
            request,
            "results.html",
            "results",
            rows=rows[(page_no - 1) * PAGE_SIZE : page_no * PAGE_SIZE],
            total=len(rows),
            query=query,
            since=since,
            page_no=page_no,
            pages=pages,
            base_query=base_query,
        )

    @app.get("/analytics", response_class=HTMLResponse)
    def analytics_page(request: Request, user: str = "", state: str = "open") -> HTMLResponse:
        config = store.config
        if user and config.user(user) is None:
            raise HTTPException(status_code=404, detail="unknown user")
        if state not in {"open", "all"}:
            state = "open"
        with sessions() as session:
            rows = queries.results(session, config, queries.ResultQuery(state=state), now())
            analytics = queries.job_analytics(rows, user)
        return page(
            request,
            "analytics.html",
            "analytics",
            config=config,
            stats=analytics,
            user_id=user,
            state=state,
        )

    @app.get("/users/{user_id}")
    def user_page(user_id: str) -> RedirectResponse:
        """Old address of a user's roles; now the results page filtered by that user."""
        if store.config.user(user_id) is None:
            raise HTTPException(status_code=404, detail="unknown user")
        return RedirectResponse(f"/results?user={user_id}")

    @app.get("/companies", response_class=HTMLResponse)
    def companies_page(request: Request) -> HTMLResponse:
        with sessions() as session:
            companies = queries.company_statuses(session, store.config)
        return page(request, "companies.html", "companies", companies=companies)

    # --- settings ---------------------------------------------------------------------

    @app.get("/settings", response_class=HTMLResponse)
    def settings_page(request: Request) -> HTMLResponse:
        with sessions() as session:
            pending = {p.user_id: p for p in queries.pending_statuses(session, store.config)}
        return page(
            request,
            "settings.html",
            "settings",
            pending=pending,
            settings=settings,
            next_run=safe_next_run(),
        )

    def user_form_page(
        request: Request,
        form: UserForm,
        *,
        new: bool,
        errors: list[str] | None = None,
        status_code: int = 200,
    ) -> HTMLResponse:
        """The form with the companies of config.yaml as it is now (maybe edited by hand)."""
        errors = list(errors or [])
        try:
            config = store.read()
        except ConfigFileError as error:
            config = store.config
            errors.append(str(error))
        return page(
            request,
            "user_form.html",
            "settings",
            config=config,
            form=form,
            new=new,
            errors=errors,
            status_code=status_code,
        )

    def read_form(
        user_id: str,
        name: str,
        email: str,
        companies: list[str],
        title_any: str,
        title_also_any: str,
        location_any: str,
        version: str = "",
    ) -> UserForm:
        return UserForm(
            user_id, name, email, tuple(companies), title_any, title_also_any, location_any, version
        )

    def current_user(user_id: str) -> User:
        """The user as in config.yaml now (the running config if the file is broken)."""
        try:
            config = store.read()
        except ConfigFileError:
            config = store.config
        user = config.user(user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="unknown user")
        return user

    FormStr = Annotated[str, Form()]
    FormList = Annotated[list[str], Form()]

    @app.get("/settings/users/new", response_class=HTMLResponse)
    def new_user_page(request: Request) -> HTMLResponse:
        return user_form_page(request, UserForm(), new=True)

    @app.post("/settings/users/new", response_model=None)
    def create_user(
        request: Request,
        id: FormStr = "",
        name: FormStr = "",
        email: FormStr = "",
        companies: FormList = [],  # noqa: B006 (FastAPI copies defaults)
        title_any: FormStr = "",
        title_also_any: FormStr = "",
        location_any: FormStr = "",
    ) -> HTMLResponse | RedirectResponse:
        form = read_form(
            id.strip().lower(), name, email, companies, title_any, title_also_any, location_any
        )
        if not USER_ID.match(form.id):
            errors = ["id: use lowercase letters, digits and '-' (e.g. user-c)"]
            return user_form_page(request, form, new=True, errors=errors, status_code=400)

        def add(config: Config) -> Config:
            return Config.model_validate(
                {**config.model_dump(), "users": [*config.users, form.to_user()]}
            )

        try:
            store.update(add)
        except ValidationError as error:
            return user_form_page(
                request, form, new=True, errors=error_messages(error), status_code=400
            )
        except ConfigFileError:  # user_form_page shows the message
            return user_form_page(request, form, new=True, status_code=409)
        return RedirectResponse("/settings?notice=created", status_code=303)

    @app.get("/settings/users/{user_id}", response_class=HTMLResponse)
    def edit_user_page(request: Request, user_id: str) -> HTMLResponse:
        return user_form_page(request, UserForm.of(current_user(user_id)), new=False)

    @app.post("/settings/users/{user_id}", response_model=None)
    def update_user(
        request: Request,
        user_id: str,
        name: FormStr = "",
        email: FormStr = "",
        companies: FormList = [],  # noqa: B006
        title_any: FormStr = "",
        title_also_any: FormStr = "",
        location_any: FormStr = "",
        version: FormStr = "",
    ) -> HTMLResponse | RedirectResponse:
        form = read_form(
            user_id, name, email, companies, title_any, title_also_any, location_any, version
        )

        def replace(config: Config) -> Config:
            old = config.user(user_id)
            if old is None:
                raise HTTPException(status_code=404, detail="unknown user")
            user = form.to_user(old)
            users = [user if u.id == user_id else u for u in config.users]
            updated = Config.model_validate({**config.model_dump(), "users": users})
            if form.version and form.version != user_version(old):
                raise UserChanged(old)
            return updated

        try:
            store.update(replace)
        except UserChanged as error:
            form.version = user_version(error.current)
            message = (
                "This user was changed since you opened the form. Your input is still here; "
                "save again to overwrite, or reload the page to see the current values."
            )
            return user_form_page(request, form, new=False, errors=[message], status_code=409)
        except ConfigFileError:  # user_form_page shows the message
            return user_form_page(request, form, new=False, status_code=409)
        except ValidationError as error:
            return user_form_page(
                request, form, new=False, errors=error_messages(error), status_code=400
            )
        return RedirectResponse("/settings?notice=saved", status_code=303)

    @app.post("/settings/users/{user_id}/delete", response_model=None)
    def delete_user(request: Request, user_id: str) -> HTMLResponse | RedirectResponse:
        def remove(config: Config) -> Config:
            if config.user(user_id) is None:
                raise HTTPException(status_code=404, detail="unknown user")
            users = [u for u in config.users if u.id != user_id]
            return Config.model_validate({**config.model_dump(), "users": users})

        try:
            store.update(remove)
        except ConfigFileError:  # user_form_page shows the message
            form = UserForm.of(current_user(user_id))
            return user_form_page(request, form, new=False, status_code=409)
        return RedirectResponse("/settings?notice=deleted", status_code=303)

    @app.post("/settings/preview", response_class=HTMLResponse)
    def preview(
        request: Request,
        companies: FormList = [],  # noqa: B006
        title_any: FormStr = "",
        title_also_any: FormStr = "",
        location_any: FormStr = "",
    ) -> HTMLResponse:
        """Live preview in the user form: open roles the unsaved filters would match."""
        filters = Filters(
            title_any=keywords(title_any),
            title_also_any=keywords(title_also_any),
            location_any=keywords(location_any),
        )
        user = User(id="preview", name="", email="x@x", companies=companies, filters=filters)
        with sessions() as session:
            count, rows = queries.preview_matches(session, user)
        return templates.TemplateResponse(
            request, "_preview.html", {"count": count, "rows": rows, "companies": companies}
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
