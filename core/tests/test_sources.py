"""config.example.yaml against the fixtures: the selectors of all five companies still fit."""

from openrole.adapters.html import parse_jobs
from openrole.adapters.sitemap import parse_sitemap
from openrole.config import HtmlCompany, load_config

from .conftest import CORE, FIXTURES

CONFIG = load_config(CORE / "config.example.yaml")


def html_company(company_id: str) -> HtmlCompany:
    company = CONFIG.company(company_id)
    assert isinstance(company, HtmlCompany)
    return company


def parse(company_id: str) -> list[tuple[str, str, str | None, str]]:
    html = (FIXTURES / f"{company_id}.html").read_text(encoding="utf-8")
    return [
        (j.source_id, j.title, j.location, j.url)
        for j in parse_jobs(html, html_company(company_id))
    ]


def test_mtu() -> None:
    assert parse("mtu") == [
        (
            "9001-de_DE",
            "Werkstudent Qualitätsmanagement (all genders)",
            "münchen_ger",
            "https://www.mtu.de/de/karriere/jobboerse/stellenanzeige/werkstudent-qualitaetsmanagement-all-genders/",
        ),
        (
            "9002-de_DE",
            "Ingenieur Triebwerksmontage (all genders)",
            "hannover_ger",
            "https://www.mtu.de/de/karriere/jobboerse/stellenanzeige/ingenieur-triebwerksmontage-all-genders/",
        ),
    ]


def test_adesso() -> None:
    jobs = parse("adesso")
    assert [j[0] for j in jobs] == ["900000155", "900000255"]
    assert jobs[0][1:3] == (
        "Werkstudent/-in Projektmanagement (all genders)",
        "München",
    )
    assert jobs[0][3].startswith("https://jobs.adesso-group.com/job/M%C3%BCnchen-")


def test_bsh() -> None:
    jobs = parse("bsh")
    assert jobs[0] == (
        "90001",
        "Werkstudent Einkauf (m/w/d)",
        "Deutschland: München, Giengen",
        "https://jobs.bsh-group.de/90001-werkstudent-einkauf-m-w-d/de/job.html",
    )
    assert jobs[1][1] == "Werkstudent Logistik (m/w/d)"


def test_rohde_schwarz() -> None:
    jobs = parse("rohde-schwarz")
    assert [j[0] for j in jobs] == ["9000001", "9000002"]
    assert jobs[0][1:3] == ("Werkstudent Prozessmanagement (m/w/d)", "München")
    assert jobs[0][3] == (
        "https://www.rohde-schwarz.com/de/karriere/stellenangebote/"
        "werkstudent-prozessmanagement-m-w-d_251563-9000001.html"
    )


def test_man() -> None:
    jobs = parse_sitemap((FIXTURES / "man.xml").read_text(encoding="utf-8"))
    assert [(j.source_id, j.location, j.title) for j in jobs] == [
        ("9000000133", "München", "Werkstudent im Bereich Supply Chain (wmd)"),
        ("9000000233", "Salzgitter", "Werkstudent Fertigung & Montage (mwd)"),
        ("9000000333", "Korntal", "Münchingen Trainee Vertrieb (mwd)"),
    ]


def test_example_users_follow_known_companies() -> None:
    assert {c for u in CONFIG.users for c in u.companies} <= {c.id for c in CONFIG.companies}
