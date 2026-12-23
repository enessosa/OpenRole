"""Headless Chromium for career pages that load their roles with JavaScript (render: browser).

One browser per run, started on the first page that needs it and closed at the end of the run.
Each page gets a fresh context (no cookies from other companies). Images, media and fonts are
not loaded. The HTML after rendering goes to the same parser as downloaded pages.
"""

import logging
from collections.abc import Callable
from types import TracebackType
from typing import Self

from playwright.sync_api import Browser as Chromium
from playwright.sync_api import Locator, Page, Playwright, Route, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeout

from openrole.adapters.http import USER_AGENT, Rendered
from openrole.config import HtmlCompany

log = logging.getLogger(__name__)

PAGE_TIMEOUT_MS = 45_000
"""Loading the page and waiting for the first roles."""
STEP_TIMEOUT_MS = 15_000
"""Waiting for new roles after a click on "load more"."""
DISMISS_TIMEOUT_MS = 5_000
BUTTON_TIMEOUT_MS = 10_000
"""Waiting for the "load more"/"next page" button; some pages render it after the roles."""
SKIPPED_RESOURCES = {"image", "media", "font"}

MORE_ITEMS = "([selector, count]) => document.querySelectorAll(selector).length > count"
FIRST_ITEM_CHANGED = """([selector, before]) => {
    const first = document.querySelector(selector);
    return first !== null && first.outerHTML !== before;
}"""


class Browser:
    """Renders pages with headless Chromium; use as a context manager around one run."""

    def __init__(self) -> None:
        self._playwright: Playwright | None = None
        self._chromium: Chromium | None = None

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def close(self) -> None:
        if self._chromium is not None:
            self._chromium.close()
            self._chromium = None
        if self._playwright is not None:
            self._playwright.stop()
            self._playwright = None

    def chromium(self) -> Chromium:
        if self._chromium is None:
            log.info("starting headless Chromium")
            self._playwright = sync_playwright().start()
            self._chromium = self._playwright.chromium.launch()
        return self._chromium

    def render(self, url: str, company: HtmlCompany, pause: Callable[[], None]) -> Rendered:
        """Open `url`, wait for the roles, click "load more"/"next page" as configured.

        Raises on a failed page load. If no role shows up in time, the HTML is returned anyway;
        the pipeline then reports the company as suspicious (no roles found).
        """
        context = self.chromium().new_context(user_agent=USER_AGENT, locale="de-DE")
        try:
            page = context.new_page()
            page.route("**/*", skip_heavy_resources)
            pause()
            response = page.goto(url, wait_until="domcontentloaded", timeout=PAGE_TIMEOUT_MS)
            if response is not None and response.status >= 400:
                raise RuntimeError(f"HTTP {response.status} for {url}")
            if company.dismiss:
                click_if_shown(page, company.dismiss)
            try:
                page.wait_for_selector(
                    company.wait_for or company.item, state="attached", timeout=PAGE_TIMEOUT_MS
                )
            except PlaywrightTimeout:
                log.warning("%s: no role appeared within %d s", company.id, PAGE_TIMEOUT_MS // 1000)
                return Rendered([page.content()])
            if company.next_page:
                return read_all_pages(page, company, pause)
            more_left = load_all(page, company, pause) if company.load_more else False
            return Rendered([page.content()], more_left)
        finally:
            context.close()


def skip_heavy_resources(route: Route) -> None:
    if route.request.resource_type in SKIPPED_RESOURCES:
        route.abort()
    else:
        route.continue_()


def click_if_shown(page: Page, selector: str) -> None:
    """Click e.g. a cookie banner button if it appears; a missing banner is fine."""
    try:
        page.locator(selector).first.click(timeout=DISMISS_TIMEOUT_MS)
    except PlaywrightTimeout:
        log.info("dismiss button %r did not show up", selector)


def wait_for_button(button: Locator, company: HtmlCompany) -> None:
    """Give a late button time to show up, so a slow page is not read as a single page.
    No button at all is fine: then everything fits on one page."""
    try:
        button.wait_for(state="visible", timeout=BUTTON_TIMEOUT_MS)
    except PlaywrightTimeout:
        log.info("%s: no load more/next page button shown", company.id)


def load_all(page: Page, company: HtmlCompany, pause: Callable[[], None]) -> bool:
    """Click "load more" until it is gone, adds nothing in time or `max_clicks` is reached.

    Returns True if the button is still there at the end (result probably truncated).
    """
    assert company.load_more is not None
    button = page.locator(company.load_more).first
    wait_for_button(button, company)
    for clicks in range(company.max_clicks):
        if not button.is_visible():
            log.info("%s: all roles loaded after %d click(s)", company.id, clicks)
            return False
        count = page.locator(company.item).count()
        pause()
        button.click(timeout=STEP_TIMEOUT_MS)
        try:
            page.wait_for_function(MORE_ITEMS, arg=[company.item, count], timeout=STEP_TIMEOUT_MS)
        except PlaywrightTimeout:
            log.warning("%s: click %d loaded no new roles, stopping", company.id, clicks + 1)
            return button.is_visible()
    more_left = button.is_visible()
    if more_left:
        log.warning("%s: load more still shown after %d clicks", company.id, company.max_clicks)
    return more_left


def read_all_pages(page: Page, company: HtmlCompany, pause: Callable[[], None]) -> Rendered:
    """Click "next page" and keep the HTML of every page, until the button is gone or
    disabled, the list does not change in time or `max_clicks` is reached."""
    assert company.next_page is not None
    button = page.locator(company.next_page).first
    first_item = page.locator(company.item).first
    wait_for_button(button, company)
    pages = [page.content()]
    for clicks in range(company.max_clicks):
        if not (button.is_visible() and button.is_enabled()):
            log.info("%s: read %d page(s)", company.id, clicks + 1)
            return Rendered(pages)
        before = first_item.evaluate("element => element.outerHTML")
        pause()
        button.click(timeout=STEP_TIMEOUT_MS)
        try:
            page.wait_for_function(
                FIRST_ITEM_CHANGED, arg=[company.item, before], timeout=STEP_TIMEOUT_MS
            )
        except PlaywrightTimeout:
            log.warning("%s: page %d did not change the list, stopping", company.id, clicks + 2)
            # Visible is enough: some pages disable the button while they are still loading.
            return Rendered(pages, button.is_visible())
        pages.append(page.content())
    more_left = button.is_visible() and button.is_enabled()
    if more_left:
        log.warning("%s: next page still shown after %d clicks", company.id, company.max_clicks)
    return Rendered(pages, more_left)
