import httpx
import respx

from openrole.adapters.http import Fetcher, make_client
from openrole.adapters.sitemap import SitemapAdapter, job_from_url
from openrole.config import SitemapCompany

from .conftest import FIXTURES


def test_job_from_url() -> None:
    job = job_from_url(
        "https://jobs.man.eu/job/M%C3%BCnchen-Werkstudent-%28mwd%29-Netz-&-Bau-80807/1416109633/"
    )
    assert job is not None
    assert (job.source_id, job.location, job.title) == (
        "1416109633",
        "München",
        "Werkstudent (mwd) Netz & Bau",
    )


def test_other_urls_are_no_jobs() -> None:
    assert job_from_url("https://jobs.man.eu/") is None
    assert job_from_url("https://jobs.man.eu/job/X/abc/") is None


@respx.mock
def test_fetch_jobs() -> None:
    respx.get("https://jobs.man.eu/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://jobs.man.eu/sitemap.xml").mock(
        return_value=httpx.Response(200, text=(FIXTURES / "man.xml").read_text(encoding="utf-8"))
    )
    company = SitemapCompany(
        id="man", name="MAN", source="sitemap", url="https://jobs.man.eu/sitemap.xml"
    )
    with make_client() as client:
        result = SitemapAdapter(Fetcher(client)).fetch_jobs(company)
    assert len(result.jobs) == 3
    assert not result.truncated
