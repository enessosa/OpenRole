from datetime import UTC, datetime

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from openrole.db.models import Company, CompanyRun, Job, Run

from .conftest import make_config

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)


def client(sessions: sessionmaker[Session]) -> TestClient:
    from openrole.web.app import create_app

    return TestClient(create_app(make_config(), sessions))


def add_data(sessions: sessionmaker[Session]) -> None:
    with sessions() as session:
        session.add_all([Company(id="acme", name="Acme"), Company(id="globex", name="Globex")])
        session.add(Run(id=1, started_at=NOW, finished_at=NOW))
        session.flush()
        session.add(
            CompanyRun(
                run_id=1,
                company_id="acme",
                status="suspicious",
                roles_found=0,
                error="no roles found (selectors may be broken)",
            )
        )
        for source_id, title, location in [
            ("1", "Werkstudent Einkauf", "München"),
            ("2", "Praktikant", "München"),
            ("3", "Werkstudent <b>X</b>", "München"),
        ]:
            session.add(
                Job(
                    company_id="acme",
                    source_id=source_id,
                    title=title,
                    url=f"https://acme.example/{source_id}",
                    location=location,
                    first_seen=NOW,
                    last_seen=NOW,
                    appearance=1,
                )
            )
        session.commit()


def test_index_redirects_to_first_user(sessions: sessionmaker[Session]) -> None:
    response = client(sessions).get("/", follow_redirects=False)
    assert response.headers["location"] == "/users/a"


def test_user_page_shows_matching_roles(sessions: sessionmaker[Session]) -> None:
    add_data(sessions)
    html = client(sessions).get("/users/a").text
    assert "Werkstudent Einkauf" in html
    assert "Praktikant" not in html
    assert "&lt;b&gt;X&lt;/b&gt;" in html


def test_user_page_without_run(sessions: sessionmaker[Session]) -> None:
    assert "No run yet" in client(sessions).get("/users/a").text


def test_unknown_user_is_404(sessions: sessionmaker[Session]) -> None:
    assert client(sessions).get("/users/nobody").status_code == 404


def test_companies_page_shows_status(sessions: sessionmaker[Session]) -> None:
    add_data(sessions)
    html = client(sessions).get("/companies").text
    assert "suspicious" in html
    assert "selectors may be broken" in html
    assert "no run yet" in html


def test_health(sessions: sessionmaker[Session]) -> None:
    assert client(sessions).get("/health").json() == {"status": "ok"}
