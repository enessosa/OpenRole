from collections.abc import Callable

import httpx
import pytest
import respx

from openrole.adapters.http import Fetcher, Rendered, RobotsDisallowed, make_client
from openrole.config import HtmlCompany

ROBOTS = "https://example.com/robots.txt"
PAGE = "https://example.com/jobs"


@respx.mock
def test_allowed_page_is_fetched() -> None:
    respx.get(ROBOTS).mock(return_value=httpx.Response(200, text="User-agent: *\nAllow: /\n"))
    respx.get(PAGE).mock(return_value=httpx.Response(200, text="hello"))
    with make_client() as client:
        assert Fetcher(client).get_text(PAGE) == "hello"


@respx.mock
def test_disallowed_page_is_not_fetched() -> None:
    respx.get(ROBOTS).mock(
        return_value=httpx.Response(200, text="User-agent: *\nDisallow: /jobs\n")
    )
    page = respx.get(PAGE).mock(return_value=httpx.Response(200, text="hello"))
    with make_client() as client, pytest.raises(RobotsDisallowed):
        Fetcher(client).get_text(PAGE)
    assert not page.called


@respx.mock
def test_rule_for_openrole_is_respected() -> None:
    robots = "User-agent: OpenRole\nDisallow: /\n\nUser-agent: *\nAllow: /\n"
    respx.get(ROBOTS).mock(return_value=httpx.Response(200, text=robots))
    with make_client() as client, pytest.raises(RobotsDisallowed):
        Fetcher(client).get_text(PAGE)


@respx.mock
def test_missing_robots_allows_everything() -> None:
    respx.get(ROBOTS).mock(return_value=httpx.Response(404))
    respx.get(PAGE).mock(return_value=httpx.Response(200, text="hello"))
    with make_client() as client:
        assert Fetcher(client).get_text(PAGE) == "hello"


@respx.mock
def test_robots_is_loaded_once_per_site() -> None:
    robots = respx.get(ROBOTS).mock(return_value=httpx.Response(404))
    respx.get(PAGE).mock(return_value=httpx.Response(200, text="hello"))
    with make_client() as client:
        fetcher = Fetcher(client)
        fetcher.get_text(PAGE)
        fetcher.get_text(PAGE)
    assert robots.call_count == 1


class FakeTime:
    """Replaces time.sleep and time.monotonic so tests do not really wait."""

    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def clock(self) -> float:
        return self.now


def fake_fetcher(client: httpx.Client, fake: FakeTime) -> Fetcher:
    return Fetcher(client, sleep=fake.sleep, clock=fake.clock)


@respx.mock
def test_waits_delay_between_requests_to_same_site() -> None:
    respx.get(ROBOTS).mock(return_value=httpx.Response(404))
    respx.get(PAGE).mock(return_value=httpx.Response(200, text="hello"))
    fake = FakeTime()
    with make_client() as client:
        fetcher = fake_fetcher(client, fake)
        fetcher.get_text(PAGE, delay=10)
        fetcher.get_text(PAGE, delay=10)
    assert fake.sleeps == [10, 10]


@respx.mock
def test_no_wait_without_delay() -> None:
    respx.get(ROBOTS).mock(return_value=httpx.Response(404))
    respx.get(PAGE).mock(return_value=httpx.Response(200, text="hello"))
    fake = FakeTime()
    with make_client() as client:
        fetcher = fake_fetcher(client, fake)
        fetcher.get_text(PAGE)
        fetcher.get_text(PAGE)
    assert fake.sleeps == []


@respx.mock
def test_server_error_is_retried() -> None:
    respx.get(ROBOTS).mock(return_value=httpx.Response(404))
    respx.get(PAGE).mock(side_effect=[httpx.Response(503), httpx.Response(200, text="hello")])
    fake = FakeTime()
    with make_client() as client:
        assert fake_fetcher(client, fake).get_text(PAGE) == "hello"
    assert fake.sleeps == [1]


@respx.mock
def test_network_error_is_retried() -> None:
    respx.get(ROBOTS).mock(return_value=httpx.Response(404))
    respx.get(PAGE).mock(side_effect=[httpx.ConnectError("down"), httpx.Response(200, text="ok")])
    fake = FakeTime()
    with make_client() as client:
        assert fake_fetcher(client, fake).get_text(PAGE) == "ok"


@respx.mock
def test_gives_up_after_three_retries() -> None:
    respx.get(ROBOTS).mock(return_value=httpx.Response(404))
    page = respx.get(PAGE).mock(return_value=httpx.Response(503))
    fake = FakeTime()
    with make_client() as client, pytest.raises(httpx.HTTPStatusError):
        fake_fetcher(client, fake).get_text(PAGE)
    assert page.call_count == 4
    assert fake.sleeps == [1, 2, 4]


@respx.mock
def test_not_found_is_not_retried() -> None:
    respx.get(ROBOTS).mock(return_value=httpx.Response(404))
    page = respx.get(PAGE).mock(return_value=httpx.Response(404))
    fake = FakeTime()
    with make_client() as client, pytest.raises(httpx.HTTPStatusError):
        fake_fetcher(client, fake).get_text(PAGE)
    assert page.call_count == 1
    assert fake.sleeps == []


class PausingBrowser:
    """Calls `pause` like the real browser: once for the page, once per click."""

    def __init__(self, clicks: int) -> None:
        self.clicks = clicks

    def render(self, url: str, company: HtmlCompany, pause: Callable[[], None]) -> Rendered:
        for _ in range(1 + self.clicks):
            pause()
        return Rendered(["<html></html>"])


@respx.mock
def test_render_waits_delay_before_page_and_each_click() -> None:
    respx.get(ROBOTS).mock(return_value=httpx.Response(404))
    fake = FakeTime()
    company = HtmlCompany.model_validate(
        {
            "id": "acme",
            "name": "Acme",
            "source": "html",
            "url": PAGE,
            "item": "li",
            "fields": {"source_id": {}, "title": {}, "url": {}},
            "render": "browser",
            "request_delay": 5,
        }
    )
    with make_client() as client:
        fetcher = Fetcher(client, sleep=fake.sleep, clock=fake.clock, browser=PausingBrowser(2))
        fetcher.render(PAGE, company)
    assert fake.sleeps == [5, 5, 5]  # robots.txt, page, click, click: 5 s between each pair
