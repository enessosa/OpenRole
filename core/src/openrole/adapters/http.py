"""Shared HTTP access for all adapters.

Honest user agent, timeout, robots.txt check, delay per site and retries on temporary errors.
"""

import time
from collections.abc import Callable
from typing import NamedTuple, Protocol
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from openrole import __version__
from openrole.config import HtmlCompany

USER_AGENT = (
    f"Mozilla/5.0 (compatible; OpenRole/{__version__}; +https://github.com/enessosa/OpenRole)"
)
ROBOTS_AGENT = "OpenRole"
TIMEOUT_SECONDS = 20
RETRIES = 3
BACKOFF_SECONDS = 1.0


class RobotsDisallowed(Exception):
    """robots.txt does not allow OpenRole to fetch this URL."""


class Rendered(NamedTuple):
    """HTML after JavaScript ran: one entry per page (several with `next_page`).

    `more_left`: the "load more"/"next page" button was still there after `max_clicks` or
    after a click that changed nothing in time.
    """

    pages: list[str]
    more_left: bool = False


class Renderer(Protocol):
    """Opens pages in a browser (see adapters/browser.py)."""

    def render(self, url: str, company: HtmlCompany, pause: Callable[[], None]) -> Rendered:
        """Load `url`, run its JavaScript and return the HTML; calls `pause` before each
        request it starts itself (the page load and every click)."""
        ...


def make_client() -> httpx.Client:
    """Create the HTTP client that all adapters share during one run."""
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=TIMEOUT_SECONDS,
        follow_redirects=True,
    )


def site_of(url: str) -> str:
    """Scheme and host of a URL, e.g. https://www.mtu.de."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


class Fetcher:
    """HTTP access for one run.

    Before every request: robots.txt check and waiting `delay` seconds since the last
    request to the same site. Network errors and 5xx are retried with backoff.
    """

    def __init__(
        self,
        client: httpx.Client,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        browser: Renderer | None = None,
    ) -> None:
        self.client = client
        self.browser = browser
        self.sleep = sleep
        self.clock = clock
        self.robots: dict[str, RobotFileParser] = {}
        self.last_request: dict[str, float] = {}

    def get_text(self, url: str, delay: float = 0) -> str:
        """Download a page and return its text; raises on 4xx, 5xx and robots.txt."""
        if not self.allowed(url, delay):
            raise RobotsDisallowed(url)
        response = self.request(url, delay)
        response.raise_for_status()
        return response.text

    def render(self, url: str, company: HtmlCompany) -> Rendered:
        """Open a page in the browser; same robots.txt check and delay as `get_text`."""
        if self.browser is None:
            raise RuntimeError("no browser available for render: browser")
        if not self.allowed(url, company.request_delay):
            raise RobotsDisallowed(url)
        site = site_of(url)

        def pause() -> None:
            self.wait(site, company.request_delay)
            self.last_request[site] = self.clock()

        return self.browser.render(url, company, pause)

    def allowed(self, url: str, delay: float) -> bool:
        site = site_of(url)
        if site not in self.robots:
            self.robots[site] = self.load_robots(site, delay)
        return self.robots[site].can_fetch(ROBOTS_AGENT, url)

    def load_robots(self, site: str, delay: float) -> RobotFileParser:
        parser = RobotFileParser()
        response = self.request(f"{site}/robots.txt", delay)
        if response.status_code in (404, 410):
            parser.parse([])
        else:
            response.raise_for_status()
            parser.parse(response.text.splitlines())
        return parser

    def request(self, url: str, delay: float) -> httpx.Response:
        """GET with retries; network errors and 5xx of the last attempt go to the caller."""
        for attempt in range(RETRIES):
            try:
                response = self.send(url, delay)
            except httpx.TransportError:
                pass
            else:
                if response.status_code < 500:
                    return response
            self.sleep(BACKOFF_SECONDS * 2**attempt)
        return self.send(url, delay)

    def send(self, url: str, delay: float) -> httpx.Response:
        """One GET, after waiting until `delay` seconds have passed since the last one."""
        site = site_of(url)
        self.wait(site, delay)
        try:
            return self.client.get(url)
        finally:
            self.last_request[site] = self.clock()

    def wait(self, site: str, delay: float) -> None:
        """Sleep until `delay` seconds have passed since the last request to `site`."""
        last = self.last_request.get(site)
        if last is not None:
            remaining = delay - (self.clock() - last)
            if remaining > 0:
                self.sleep(remaining)
