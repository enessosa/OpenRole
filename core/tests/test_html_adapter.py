import httpx
import pytest
import respx

from openrole.adapters.html import HtmlAdapter, parse_jobs
from openrole.adapters.http import USER_AGENT, Fetcher, Rendered, RobotsDisallowed, make_client
from openrole.config import HtmlCompany

MTU = HtmlCompany.model_validate(
    {
        "id": "mtu",
        "name": "MTU Aero Engines",
        "source": "html",
        "url": "https://www.mtu.de/de/karriere/jobboerse/",
        "item": 'div.jobs-list__item[data-job-id$="de_DE"]',
        "fields": {
            "source_id": {"attr": "data-job-id"},
            "title": {"attr": "data-title"},
            "location": {"attr": "data-location"},
            "url": {"selector": "a", "attr": "href"},
        },
    }
)

PAGE = """
<div class="jobs-list__item" data-job-id="1-de_DE" data-title="Werkstudent Einkauf"
     data-location="München"><a href="/job/1">Details</a></div>
<div class="jobs-list__item" data-job-id="1-en_US" data-title="Working Student Purchasing"
     data-location="Munich"><a href="/job/1-en">Details</a></div>
<div class="jobs-list__item" data-job-id="2-de_DE" data-title="">
     <a href="/job/2">Details</a></div>
"""


def test_reads_german_roles_only() -> None:
    jobs = parse_jobs(PAGE, MTU)
    assert [job.source_id for job in jobs] == ["1-de_DE"]


def test_fields_and_absolute_url() -> None:
    job = parse_jobs(PAGE, MTU)[0]
    assert job.title == "Werkstudent Einkauf"
    assert job.location == "München"
    assert job.url == "https://www.mtu.de/job/1"


def test_empty_page_gives_no_roles() -> None:
    assert parse_jobs("<html></html>", MTU) == []


@respx.mock
def test_fetch_jobs_downloads_and_parses() -> None:
    respx.get("https://www.mtu.de/robots.txt").mock(return_value=httpx.Response(404))
    route = respx.get(MTU.url).mock(return_value=httpx.Response(200, text=PAGE))
    with make_client() as client:
        jobs = HtmlAdapter(Fetcher(client)).fetch_jobs(MTU).jobs
    assert [job.source_id for job in jobs] == ["1-de_DE"]
    assert route.calls.last.request.headers["User-Agent"] == USER_AGENT


@respx.mock
def test_blocked_page_raises() -> None:
    respx.get("https://www.mtu.de/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(MTU.url).mock(return_value=httpx.Response(403))
    with make_client() as client, pytest.raises(httpx.HTTPStatusError):
        HtmlAdapter(Fetcher(client)).fetch_jobs(MTU)


def company(**changes: object) -> HtmlCompany:
    data = {
        "id": "acme",
        "name": "Acme",
        "source": "html",
        "url": "https://acme.example/jobs?q=Werkstudent",
        "item": "li",
        "fields": {
            "source_id": {"selector": "a", "attr": "href", "pattern": r"/job/(\d+)$"},
            "title": {"selector": "a"},
            "url": {"selector": "a", "attr": "href"},
        },
    }
    data.update(changes)
    return HtmlCompany.model_validate(data)


def page(*ids: int) -> str:
    return "".join(f'<li><a href="/job/{i}">  Werkstudent\n {i} </a></li>' for i in ids)


def test_pattern_and_whitespace() -> None:
    jobs = parse_jobs(page(7), company())
    assert (jobs[0].source_id, jobs[0].title) == ("7", "Werkstudent 7")


def test_non_http_links_are_skipped() -> None:
    html = '<li><a href="javascript:alert(1)">x</a></li><li><a href="/job/1">ok</a></li>'
    jobs = parse_jobs(
        html, company(fields={**company().fields.model_dump(), "source_id": {"selector": "a"}})
    )
    assert [job.url for job in jobs] == ["https://acme.example/job/1"]


@respx.mock
def test_pagination_stops_at_page_without_new_roles() -> None:
    respx.get("https://acme.example/robots.txt").mock(return_value=httpx.Response(404))
    pages = respx.get(url__startswith="https://acme.example/jobs").mock(
        side_effect=[httpx.Response(200, text=page(1, 2)), httpx.Response(200, text=page(2))]
    )
    acme = company(pagination={"param": "page", "start": 1, "max_pages": 5})
    with make_client() as client:
        result = HtmlAdapter(Fetcher(client)).fetch_jobs(acme)
    assert [job.source_id for job in result.jobs] == ["1", "2"]
    assert not result.truncated
    assert [str(call.request.url) for call in pages.calls] == [
        "https://acme.example/jobs?q=Werkstudent&page=1",
        "https://acme.example/jobs?q=Werkstudent&page=2",
    ]


@respx.mock
def test_pagination_with_step() -> None:
    respx.get("https://acme.example/robots.txt").mock(return_value=httpx.Response(404))
    pages = respx.get(url__startswith="https://acme.example/jobs").mock(
        side_effect=[httpx.Response(200, text=page(1)), httpx.Response(200, text="")]
    )
    acme = company(pagination={"param": "startrow", "start": 0, "step": 25})
    with make_client() as client:
        HtmlAdapter(Fetcher(client)).fetch_jobs(acme)
    assert [call.request.url.params["startrow"] for call in pages.calls] == ["0", "25"]


@respx.mock
def test_max_pages_reached_means_truncated() -> None:
    respx.get("https://acme.example/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(url__startswith="https://acme.example/jobs").mock(
        side_effect=[httpx.Response(200, text=page(1)), httpx.Response(200, text=page(2))]
    )
    acme = company(pagination={"param": "page", "max_pages": 2})
    with make_client() as client:
        result = HtmlAdapter(Fetcher(client)).fetch_jobs(acme)
    assert len(result.jobs) == 2
    assert result.truncated


@respx.mock
def test_max_results_reached_means_truncated() -> None:
    respx.get("https://acme.example/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(url__startswith="https://acme.example/jobs").mock(
        return_value=httpx.Response(200, text=page(1, 2, 3))
    )
    with make_client() as client:
        fetcher = Fetcher(client)
        assert HtmlAdapter(fetcher).fetch_jobs(company(max_results=3)).truncated
        assert not HtmlAdapter(fetcher).fetch_jobs(company(max_results=4)).truncated


@respx.mock
def test_not_found_after_first_page_ends_pagination() -> None:
    respx.get("https://acme.example/robots.txt").mock(return_value=httpx.Response(404))
    respx.get(url__startswith="https://acme.example/jobs").mock(
        side_effect=[httpx.Response(200, text=page(1)), httpx.Response(404)]
    )
    acme = company(pagination={"param": "page", "max_pages": 5})
    with make_client() as client:
        result = HtmlAdapter(Fetcher(client)).fetch_jobs(acme)
    assert [job.source_id for job in result.jobs] == ["1"]
    assert not result.truncated


def test_fixed_location_applies_to_every_role() -> None:
    data = MTU.model_dump(exclude_none=True)
    del data["fields"]["location"]
    company = HtmlCompany.model_validate({**data, "fixed_location": "München"})
    assert [job.location for job in parse_jobs(PAGE, company)] == ["München"]


class FakeBrowser:
    """Answers render() with prepared pages and records the URLs."""

    def __init__(self, *pages: Rendered) -> None:
        self.pages = list(pages)
        self.urls: list[str] = []

    def render(self, url: str, company: HtmlCompany, pause: object) -> Rendered:
        self.urls.append(url)
        return self.pages.pop(0)


@respx.mock
def test_browser_pages_are_parsed_like_downloaded_ones() -> None:
    respx.get("https://acme.example/robots.txt").mock(return_value=httpx.Response(404))
    page_route = respx.get(url__startswith="https://acme.example/jobs")
    browser = FakeBrowser(Rendered([page(1, 2)]))
    with make_client() as client:
        result = HtmlAdapter(Fetcher(client, browser=browser)).fetch_jobs(company(render="browser"))
    assert [job.source_id for job in result.jobs] == ["1", "2"]
    assert not result.truncated
    assert browser.urls == ["https://acme.example/jobs?q=Werkstudent"]
    assert not page_route.called  # the page itself is never downloaded


@respx.mock
def test_load_more_left_means_truncated() -> None:
    respx.get("https://acme.example/robots.txt").mock(return_value=httpx.Response(404))
    browser = FakeBrowser(Rendered([page(1)], more_left=True))
    acme = company(render="browser", load_more="button.more")
    with make_client() as client:
        assert HtmlAdapter(Fetcher(client, browser=browser)).fetch_jobs(acme).truncated


@respx.mock
def test_browser_respects_robots_txt() -> None:
    respx.get("https://acme.example/robots.txt").mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /jobs")
    )
    browser = FakeBrowser(Rendered([page(1)]))
    with make_client() as client, pytest.raises(RobotsDisallowed):
        HtmlAdapter(Fetcher(client, browser=browser)).fetch_jobs(company(render="browser"))
    assert browser.urls == []


@respx.mock
def test_render_browser_without_browser_fails() -> None:
    respx.get("https://acme.example/robots.txt").mock(return_value=httpx.Response(404))
    with make_client() as client, pytest.raises(RuntimeError, match="no browser"):
        HtmlAdapter(Fetcher(client)).fetch_jobs(company(render="browser"))


@respx.mock
def test_every_rendered_page_is_parsed() -> None:
    respx.get("https://acme.example/robots.txt").mock(return_value=httpx.Response(404))
    browser = FakeBrowser(Rendered([page(1, 2), page(3), page(3)]))
    acme = company(render="browser", next_page="button.next")
    with make_client() as client:
        result = HtmlAdapter(Fetcher(client, browser=browser)).fetch_jobs(acme)
    assert [job.source_id for job in result.jobs] == ["1", "2", "3"]
