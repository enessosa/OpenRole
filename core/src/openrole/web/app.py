"""FastAPI app: roles per user, status per company, health check."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from openrole.config import Config
from openrole.db.models import CompanyRun, Job, OutboxEntry, Run
from openrole.matcher import Matcher
from openrole.outbox import open_jobs

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


@dataclass(frozen=True)
class CompanyStatus:
    id: str
    name: str
    last_run: datetime | None
    status: str | None
    roles_found: int | None
    error: str | None
    open_roles: int


@dataclass(frozen=True)
class PendingStatus:
    user: str
    count: int
    last_error: str | None


def company_statuses(session: Session, config: Config) -> list[CompanyStatus]:
    statuses = []
    for company in config.companies:
        last = session.execute(
            select(Run.started_at, CompanyRun)
            .join(Run, CompanyRun.run_id == Run.id)
            .where(CompanyRun.company_id == company.id)
            .order_by(Run.started_at.desc())
            .limit(1)
        ).first()
        open_roles = session.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.company_id == company.id, Job.removed_at.is_(None))
        )
        started, company_run = last if last else (None, None)
        statuses.append(
            CompanyStatus(
                id=company.id,
                name=company.name,
                last_run=started,
                status=company_run.status if company_run else None,
                roles_found=company_run.roles_found if company_run else None,
                error=company_run.error if company_run else None,
                open_roles=open_roles or 0,
            )
        )
    return statuses


def pending_statuses(session: Session, config: Config) -> list[PendingStatus]:
    statuses = []
    for user in config.users:
        entries = session.scalars(
            select(OutboxEntry)
            .where(OutboxEntry.user_id == user.id, OutboxEntry.sent_at.is_(None))
            .order_by(OutboxEntry.id.desc())
        ).all()
        last_error = next((e.last_error for e in entries if e.last_error), None)
        statuses.append(PendingStatus(user.name, len(entries), last_error))
    return statuses


def create_app(
    config: Config,
    sessions: sessionmaker[Session],
    *,
    on_start: Callable[[], None] | None = None,
    on_stop: Callable[[], None] | None = None,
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

    def page(request: Request, name: str, **context: object) -> HTMLResponse:
        return templates.TemplateResponse(
            request, name, {"users": config.users, "active": None, **context}
        )

    @app.get("/")
    def index() -> RedirectResponse:
        if not config.users:
            return RedirectResponse("/companies")
        return RedirectResponse(f"/users/{config.users[0].id}")

    @app.get("/users/{user_id}", response_class=HTMLResponse)
    def user_page(request: Request, user_id: str) -> HTMLResponse:
        user = config.user(user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="unknown user")
        matcher = Matcher.from_filters(user.filters)
        with sessions() as session:
            any_run = session.scalar(select(func.count()).select_from(Run))
            roles = [
                (job, company)
                for job, company in open_jobs(session, user.companies)
                if matcher.matches(job.title, job.location)
            ]
        return page(
            request, "user.html", user=user, roles=roles, any_run=bool(any_run), active=user.id
        )

    @app.get("/companies", response_class=HTMLResponse)
    def companies_page(request: Request) -> HTMLResponse:
        with sessions() as session:
            companies = company_statuses(session, config)
            pending = pending_statuses(session, config)
        return page(
            request, "companies.html", companies=companies, pending=pending, active="companies"
        )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
