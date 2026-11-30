"""Command line interface: `openrole fetch`, `openrole list`, `openrole run`."""

import logging
from datetime import datetime
from typing import Annotated

import typer
import uvicorn
from pydantic import ValidationError
from sqlalchemy import select

from openrole import __version__
from openrole.adapters.browser import Browser
from openrole.adapters.http import Fetcher, make_client
from openrole.config import Config, HtmlCompany, Settings, SitemapCompany, load_config
from openrole.config_store import ConfigStore
from openrole.db.models import Job, utcnow
from openrole.db.session import open_database
from openrole.logs import setup_logging
from openrole.notifiers.email import EmailNotifier
from openrole.pipeline import ERROR, fetch_and_store, last_run_started, run_once, sync_config
from openrole.scheduler import make_scheduler
from openrole.web.app import create_app

app = typer.Typer(help="Watch company career pages and get notified about new matching roles.")
log = logging.getLogger("openrole")


@app.callback()
def main() -> None:
    """Keeps `openrole` a command group, so subcommands like `fetch` can be added."""


@app.command()
def version() -> None:
    """Show the installed version."""
    typer.echo(__version__)


def load(settings: Settings) -> Config:
    """Load config.yaml or exit with a message that names the broken field (FR-10)."""
    try:
        return load_config(settings.config_path)
    except FileNotFoundError:
        typer.echo(f"Config file not found: {settings.config_path}", err=True)
    except ValidationError as error:
        typer.echo(f"Invalid config {settings.config_path}:\n{error}", err=True)
    raise typer.Exit(2)


def find_company(config: Config, company_id: str) -> HtmlCompany | SitemapCompany:
    company = config.company(company_id)
    if company is None:
        known = ", ".join(c.id for c in config.companies)
        typer.echo(f"Unknown company: {company_id} (known: {known})", err=True)
        raise typer.Exit(1)
    return company


CompanyArg = Annotated[str, typer.Argument(help="Company ID from config.yaml, e.g. mtu")]


@app.command()
def fetch(company_id: CompanyArg) -> None:
    """Fetch one company, store its roles (no email) and print them."""
    settings = Settings()
    setup_logging(settings.log_level)
    config = load(settings)
    company = find_company(config, company_id)
    sessions = open_database(settings.database_path)
    with sessions() as session, make_client() as client, Browser() as browser:
        sync_config(session, config)
        outcome = fetch_and_store(session, company, Fetcher(client, browser=browser), utcnow())
    if outcome.status == ERROR:
        typer.echo(f"Error: {outcome.error}", err=True)
        raise typer.Exit(1)
    assert outcome.result is not None
    for job in outcome.result.jobs:
        typer.echo(f"{job.title} | {job.location or '-'} | {job.url}")
    if outcome.error:
        typer.echo(f"Warning: {outcome.error}", err=True)
    changes = outcome.changes
    typer.echo(
        f"{len(outcome.result.jobs)} role(s): {changes.new} new, {changes.reappeared} back again, "
        f"{changes.removed} removed",
        err=True,
    )


@app.command("list")
def list_roles(company_id: CompanyArg) -> None:
    """Print the stored open roles of one company (no network)."""
    settings = Settings()
    config = load(settings)
    company = find_company(config, company_id)
    sessions = open_database(settings.database_path)
    with sessions() as session:
        jobs = session.scalars(
            select(Job)
            .where(Job.company_id == company.id, Job.removed_at.is_(None))
            .order_by(Job.first_seen.desc(), Job.id.desc())
        ).all()
    for job in jobs:
        typer.echo(f"{job.title} | {job.location or '-'} | {job.url}")
    typer.echo(f"{len(jobs)} open role(s)", err=True)


@app.command()
def run(
    once: Annotated[bool, typer.Option(help="Run once and exit, without web UI.")] = False,
) -> None:
    """Start the service: a run every 3 hours plus the web UI. With --once: one run only."""
    settings = Settings()
    setup_logging(settings.log_level)
    store = ConfigStore(load(settings), settings.config_path)
    sessions = open_database(settings.database_path)
    notifier = EmailNotifier(settings)

    def one_run() -> None:
        """Uses the config as it is at the start of the run (the web UI may change it)."""
        with make_client() as client, Browser() as browser:
            run_once(
                store.config,
                sessions,
                Fetcher(client, browser=browser),
                notifier,
                retry_seconds=settings.send_retry_seconds,
            )

    if once:
        one_run()
        return

    scheduler = make_scheduler(
        one_run,
        interval_hours=settings.run_interval_hours,
        jitter_minutes=settings.run_jitter_minutes,
        last_started=last_run_started(sessions),
    )

    def next_run() -> datetime | None:
        job = scheduler.get_job("run")
        return job.next_run_time if job else None

    web = create_app(
        store,
        sessions,
        settings=settings,
        next_run=next_run,
        on_start=scheduler.start,
        on_stop=scheduler.shutdown,
    )
    log.info("web UI on http://%s:%d", settings.web_host, settings.web_port)
    uvicorn.run(web, host=settings.web_host, port=settings.web_port, log_config=None)
