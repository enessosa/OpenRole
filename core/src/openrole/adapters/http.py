"""Shared HTTP access for all adapters.

Honest user agent, timeout, robots.txt check, delay per site and retries on temporary errors.
"""

import time
from collections.abc import Callable
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from openrole import __version__

USER_AGENT = (
    f"Mozilla/5.0 (compatible; OpenRole/{__version__}; +https://github.com/enessosa/OpenRole)"
)
ROBOTS_AGENT = "OpenRole"
TIMEOUT_SECONDS = 20
RETRIES = 3
BACKOFF_SECONDS = 1.0


class RobotsDisallowed(Exception):
    """robots.txt does not allow OpenRole to fetch this URL."""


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
    ) -> None:
        self.client = client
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
        last = self.last_request.get(site)
        if last is not None:
            remaining = delay - (self.clock() - last)
            if remaining > 0:
                self.sleep(remaining)
        try:
            return self.client.get(url)
        finally:
            self.last_request[site] = self.clock()
