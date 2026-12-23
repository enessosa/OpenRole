import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from openrole.config import load_config
from openrole.config_store import ConfigStore, dump_config
from openrole.db.models import Company, CompanyRun, Job, OutboxEntry, Run, User
from openrole.web.app import ago, duration, keywords

from .conftest import make_config

NOW = datetime(2026, 11, 27, 12, 0, tzinfo=UTC)
RUN_START = NOW - timedelta(minutes=2)


def make_client(
    sessions: sessionmaker[Session], store: ConfigStore | None = None, **options: object
) -> TestClient:
    from openrole.web.app import create_app

    app = create_app(store or ConfigStore(make_config()), sessions, now=lambda: NOW, **options)  # type: ignore[arg-type]
    return TestClient(app)


@pytest.fixture
def client(sessions: sessionmaker[Session]) -> TestClient:
    return make_client(sessions)


def add_job(session: Session, company: str, source_id: str, title: str, **values: object) -> None:
    session.add(
        Job(
            company_id=company,
            source_id=source_id,
            title=title,
            url=f"https://{company}.example/{source_id}",
            location=values.pop("location", "München"),
            first_seen=values.pop("first_seen", NOW - timedelta(minutes=1)),
            last_seen=NOW,
            appearance=1,
            **values,
        )
    )


def add_data(sessions: sessionmaker[Session]) -> None:
    with sessions() as session:
        session.add_all([Company(id="acme", name="Acme"), Company(id="globex", name="Globex")])
        session.add_all([User(id="a", name="User A"), User(id="b", name="User B")])
        session.add(Run(id=1, started_at=RUN_START, finished_at=NOW))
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
        session.add(CompanyRun(run_id=1, company_id="globex", status="ok", roles_found=1))
        add_job(session, "acme", "1", "Werkstudent Einkauf")
        add_job(session, "acme", "2", "Praktikant")
        add_job(session, "acme", "3", "Werkstudent <b>X</b>")
        add_job(session, "globex", "4", "Werkstudent Logistik", location="Berlin")
        add_job(
            session,
            "acme",
            "5",
            "Werkstudent Alt",
            first_seen=NOW - timedelta(days=30),
            removed_at=RUN_START + timedelta(seconds=30),
        )
        session.flush()
        session.add(
            OutboxEntry(
                user_id="a",
                job_id=1,
                appearance=1,
                created_at=NOW,
                attempts=2,
                last_error="SMTPAuthenticationError: bad login",
            )
        )
        session.commit()


# --- read-only pages ------------------------------------------------------------------


def test_dashboard_without_data(client: TestClient) -> None:
    html = client.get("/").text
    assert "No run yet" in html
    assert "No new roles in the last 7 days" in html


def test_dashboard_shows_kpis_runs_and_new_roles(sessions: sessionmaker[Session]) -> None:
    add_data(sessions)
    html = make_client(sessions, next_run=lambda: NOW + timedelta(hours=3)).get("/").text
    assert "Run #1" in html
    assert "Werkstudent Einkauf" in html
    assert "in 3 h" in html
    assert "sending failed" in html
    assert "&lt;b&gt;X&lt;/b&gt;" in html  # escaped


def test_dashboard_survives_a_broken_next_run(sessions: sessionmaker[Session]) -> None:
    def broken() -> datetime:
        raise RuntimeError("scheduler gone")

    assert make_client(sessions, next_run=broken).get("/").status_code == 200


def test_runs_page_lists_runs(sessions: sessionmaker[Session], client: TestClient) -> None:
    add_data(sessions)
    html = client.get("/runs").text
    assert 'href="/runs/1"' in html
    assert "1 suspicious" in html
    assert "1 ok" in html
    assert "2 min 00 s" in html


def test_run_page_shows_companies_and_changes(
    sessions: sessionmaker[Session], client: TestClient
) -> None:
    add_data(sessions)
    html = client.get("/runs/1").text
    assert "selectors may be broken" in html
    assert "Werkstudent Logistik" in html  # new in this run
    assert "Werkstudent Alt" in html  # gone in this run


def test_unknown_run_is_404(client: TestClient) -> None:
    assert client.get("/runs/99").status_code == 404


def test_results_default_to_open_roles(sessions: sessionmaker[Session], client: TestClient) -> None:
    add_data(sessions)
    html = client.get("/results").text
    assert "Praktikant" in html
    assert "Werkstudent Alt" not in html
    assert "4 role(s)" in html


def test_results_filter_by_user(sessions: sessionmaker[Session], client: TestClient) -> None:
    add_data(sessions)
    html = client.get("/results?user=a").text
    assert "Werkstudent Einkauf" in html
    assert "Praktikant" not in html
    assert "Werkstudent Logistik" not in html  # Berlin, user a wants München


def test_results_search_company_and_state(
    sessions: sessionmaker[Session], client: TestClient
) -> None:
    add_data(sessions)
    assert "Werkstudent Logistik" in client.get("/results?q=logistik berlin").text
    assert "Werkstudent Logistik" not in client.get("/results?company=acme").text
    removed = client.get("/results?state=removed").text
    assert "Werkstudent Alt" in removed
    assert "Praktikant" not in removed
    assert "Werkstudent Alt" not in client.get("/results?state=all&since=7").text


def test_results_paginate(sessions: sessionmaker[Session], client: TestClient) -> None:
    with sessions() as session:
        session.add(Company(id="acme", name="Acme"))
        for i in range(60):
            add_job(session, "acme", str(i), f"Role {i:02d}", first_seen=NOW - timedelta(hours=i))
        session.commit()
    first = client.get("/results").text
    assert "Role 00" in first
    assert "Role 59" not in first
    assert "Page 1 of 2" in first
    assert "Role 59" in client.get("/results?page=2").text


def test_old_user_page_redirects_to_results(client: TestClient) -> None:
    response = client.get("/users/a", follow_redirects=False)
    assert response.headers["location"] == "/results?user=a"
    assert client.get("/users/nobody").status_code == 404


def test_companies_page_shows_status(sessions: sessionmaker[Session], client: TestClient) -> None:
    add_data(sessions)
    html = client.get("/companies").text
    assert "suspicious" in html
    assert "selectors may be broken" in html
    assert "User B" in html  # follower of Globex


def test_health(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok"}


def test_static_css(client: TestClient) -> None:
    assert "--accent" in client.get("/static/style.css").text


# --- settings ---------------------------------------------------------------------------


def test_settings_lists_users_and_pending_errors(
    sessions: sessionmaker[Session], client: TestClient
) -> None:
    add_data(sessions)
    html = client.get("/settings").text
    assert "a@example.com" in html
    assert "1 pending" in html
    assert "bad login" in html


def test_settings_never_shows_the_smtp_password(sessions: sessionmaker[Session]) -> None:
    from openrole.config import Settings

    settings = Settings(smtp_host="mail.example", smtp_password="s3cret-pw")  # type: ignore[arg-type]
    html = make_client(sessions, settings=settings).get("/settings").text
    assert "mail.example" in html
    assert "s3cret-pw" not in html


def form(**values: object) -> dict[str, object]:
    data: dict[str, object] = {
        "name": "User C",
        "email": "c@example.com",
        "companies": ["acme"],
        "title_any": "Werkstudent\nWorking Student",
        "title_also_any": "",
        "location_any": "München, Munich",
    }
    data.update(values)
    return data


def test_add_user(tmp_path: Path, sessions: sessionmaker[Session]) -> None:
    path = tmp_path / "config.yaml"
    store = ConfigStore(make_config(), path)
    client = make_client(sessions, store)

    response = client.post("/settings/users/new", data=form(id="user-c"), follow_redirects=False)

    assert response.status_code == 303
    user = store.config.user("user-c")
    assert user is not None
    assert user.filters.title_any == ["Werkstudent", "Working Student"]
    assert user.filters.location_any == ["München", "Munich"]
    assert load_config(path) == store.config
    assert "User added" in client.get(response.headers["location"]).text


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"id": "a"}, "duplicate user id"),
        ({"id": "Bad Id"}, "lowercase letters"),
        ({"id": "user-c", "email": "nope"}, "not an email address"),
        ({"id": "user-c", "companies": ["nowhere"]}, "unknown company"),
    ],
)
def test_add_user_rejects_invalid_input(
    sessions: sessionmaker[Session], values: dict[str, object], message: str
) -> None:
    store = ConfigStore(make_config())
    response = make_client(sessions, store).post("/settings/users/new", data=form(**values))
    assert response.status_code == 400
    assert message in response.text
    assert "User C" in response.text  # typed values are kept
    assert len(store.config.users) == 2


def test_edit_user_page_shows_current_values(client: TestClient) -> None:
    html = client.get("/settings/users/a").text
    assert 'value="a@example.com"' in html
    assert "Werkstudent</textarea>" in html
    assert client.get("/settings/users/nobody").status_code == 404


def test_update_user(sessions: sessionmaker[Session]) -> None:
    store = ConfigStore(make_config())
    client = make_client(sessions, store)
    data = form(
        name="Renamed", email="new@example.com", companies=["acme", "globex"], title_also_any="IT"
    )

    response = client.post("/settings/users/a", data=data, follow_redirects=False)

    assert response.status_code == 303
    user = store.config.user("a")
    assert user is not None
    assert (user.name, user.email, user.companies) == (
        "Renamed",
        "new@example.com",
        ["acme", "globex"],
    )
    assert user.filters.title_also_any == ["IT"]
    assert [u.id for u in store.config.users] == ["a", "b"]  # order kept


def test_update_user_rejects_invalid_email(sessions: sessionmaker[Session]) -> None:
    store = ConfigStore(make_config())
    response = make_client(sessions, store).post("/settings/users/a", data=form(email="x"))
    assert response.status_code == 400
    assert store.config.user("a").email == "a@example.com"  # type: ignore[union-attr]


def test_delete_user(sessions: sessionmaker[Session]) -> None:
    store = ConfigStore(make_config())
    response = make_client(sessions, store).post("/settings/users/b/delete", follow_redirects=False)
    assert response.status_code == 303
    assert [u.id for u in store.config.users] == ["a"]


def form_version(html: str) -> str:
    found = re.search(r'name="version" value="(\w+)"', html)
    assert found is not None
    return found[1]


def test_manual_edits_survive_saving_in_the_browser(
    tmp_path: Path, sessions: sessionmaker[Session]
) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(dump_config(make_config()), encoding="utf-8")
    client = make_client(sessions, ConfigStore(load_config(path), path))
    old_form = form_version(client.get("/settings/users/a").text)
    path.write_text(
        path.read_text(encoding="utf-8")
        .replace("a@example.com", "by-hand@example.com")
        .replace("name: Globex", "name: Globex by hand"),
        encoding="utf-8",
    )

    # another user: the edited company and user stay
    assert client.post("/settings/users/b", data=form(), follow_redirects=False).status_code == 303
    config = load_config(path)
    assert config.company("globex").name == "Globex by hand"  # type: ignore[union-attr]
    assert config.user("a").email == "by-hand@example.com"  # type: ignore[union-attr]

    # the same user, with a form from before the edit: refused once, input kept
    refused = client.post("/settings/users/a", data=form(version=old_form))
    assert refused.status_code == 409
    assert "changed since you opened the form" in refused.text
    assert "c@example.com" in refused.text
    assert load_config(path) == config

    again = form(version=form_version(refused.text))
    assert client.post("/settings/users/a", data=again, follow_redirects=False).status_code == 303
    assert load_config(path).user("a").email == "c@example.com"  # type: ignore[union-attr]


def test_edit_form_shows_manual_edits(tmp_path: Path, sessions: sessionmaker[Session]) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(dump_config(make_config()), encoding="utf-8")
    client = make_client(sessions, ConfigStore(load_config(path), path))
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace("a@example.com", "by-hand@example.com").replace(
            "name: Globex", "name: Edited"
        ),
        encoding="utf-8",
    )
    html = client.get("/settings/users/a").text
    assert 'value="by-hand@example.com"' in html
    assert "Edited" in html


@pytest.mark.parametrize(
    "url", ["/settings/users/new", "/settings/users/a", "/settings/users/a/delete"]
)
def test_invalid_config_file_is_not_overwritten(
    tmp_path: Path, sessions: sessionmaker[Session], url: str
) -> None:
    path = tmp_path / "config.yaml"
    path.write_text("companies: [\n", encoding="utf-8")
    store = ConfigStore(make_config(), path)

    response = make_client(sessions, store).post(url, data=form(id="user-c"))

    assert response.status_code == 409
    assert response.text.count("it was not overwritten") == 1
    assert path.read_text(encoding="utf-8") == "companies: [\n"
    assert store.config == make_config()


def test_cross_site_posts_are_refused(sessions: sessionmaker[Session]) -> None:
    store = ConfigStore(make_config())
    client = make_client(sessions, store)
    evil = client.post("/settings/users/b/delete", headers={"origin": "https://evil.example"})
    assert evil.status_code == 403
    sec = client.post("/settings/users/b/delete", headers={"sec-fetch-site": "cross-site"})
    assert sec.status_code == 403
    assert len(store.config.users) == 2


def test_preview_counts_matching_open_roles(
    sessions: sessionmaker[Session], client: TestClient
) -> None:
    add_data(sessions)
    html = client.post(
        "/settings/preview", data={"companies": ["acme", "globex"], "title_any": "werkstudent"}
    ).text
    assert '<span class="kpi-value">3</span>' in html
    assert "Werkstudent Alt" not in html  # gone
    assert "Choose at least one company" in client.post("/settings/preview", data={}).text


# --- helpers ----------------------------------------------------------------------------


def test_keywords_split_lines_and_commas() -> None:
    assert keywords(" a, b\n\nc ,a\n") == ["a", "b", "c"]


def test_ago_and_duration() -> None:
    assert ago(None) == "never"
    assert ago(NOW - timedelta(seconds=5), NOW) == "just now"
    assert ago(NOW - timedelta(hours=5), NOW) == "5 h ago"
    assert ago(NOW + timedelta(minutes=42), NOW) == "in 42 min"
    assert ago(NOW - timedelta(days=3), NOW) == "3 d ago"
    assert duration(NOW, None) == "running"
    assert duration(NOW, NOW + timedelta(seconds=75)) == "1 min 15 s"


def test_analytics_ranks_distinct_title_words_and_uses_saved_matchers(
    sessions: sessionmaker[Session], client: TestClient
) -> None:
    add_data(sessions)
    with sessions.begin() as session:
        add_job(session, "globex", "6", "Werkstudent Cloud CLOUD and C++ (m/w/d)")

    response = client.get("/analytics")
    assert response.status_code == 200
    assert 'aria-label="Analytics" aria-current="page"' in response.text
    all_roles, matching = response.text.split("<h2>Matching roles</h2>")
    assert "5 roles" in all_roles
    assert "4 roles" in matching  # the Globex Cloud role matches both users
    assert '<th scope="row">cloud</th><td>1</td><td>20.0%</td>' in all_roles
    assert '<th scope="row">c++</th>' in matching
    assert '<th scope="row">and</th>' not in response.text
    assert '<th scope="row">alt</th>' not in response.text

    html = client.get("/analytics", params={"state": "all", "user": "a"}).text
    all_roles, matching = html.split("<h2>Matching roles</h2>")
    assert "6 roles" in all_roles
    assert "4 roles" in matching
    assert '<th scope="row">alt</th>' in matching
    assert '<th scope="row">logistik</th>' not in matching


def test_analytics_empty_database(client: TestClient) -> None:
    response = client.get("/analytics")
    assert response.status_code == 200
    assert "No title words in these roles." in response.text
    assert "No title words in matching roles." in response.text
