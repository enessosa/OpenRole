"""The real browser against a local page whose roles only JavaScript adds.

Needs Chromium (`uv run playwright install chromium`). Without it the tests are skipped,
unless OPENROLE_REQUIRE_BROWSER is set (CI), then they fail.
"""

import os
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from playwright.sync_api import sync_playwright

from openrole.adapters import browser as browser_module
from openrole.adapters.browser import Browser
from openrole.adapters.html import parse_jobs
from openrole.config import HtmlCompany


def chromium_installed() -> bool:
    with sync_playwright() as playwright:
        try:
            playwright.chromium.launch().close()
        except Exception:
            return False
        return True


if not os.environ.get("OPENROLE_REQUIRE_BROWSER") and not chromium_installed():
    pytest.skip("Chromium not installed", allow_module_level=True)

# 7 roles; 3 are shown after a short delay, each click on "more" adds up to 3 more.
# A cookie banner covers the page until it is accepted.
PAGE = """<!doctype html>
<html><body>
<div id="banner" style="position:fixed;inset:0;background:#fff">
  <button id="accept" onclick="this.parentNode.remove()">OK</button>
</div>
<ul id="jobs"></ul>
<button id="more" style="display:none">Mehr anzeigen</button>
<script>
  const all = [1, 2, 3, 4, 5, 6, 7];
  let shown = 0;
  function add() {
    for (const id of all.slice(shown, shown + 3)) {
      const li = document.createElement("li");
      li.className = "job";
      li.innerHTML = `<a href="/job/${id}">Werkstudent ${id}</a>`;
      document.getElementById("jobs").append(li);
    }
    shown = Math.min(shown + 3, all.length);
    document.getElementById("more").style.display = shown < all.length ? "" : "none";
  }
  document.getElementById("more").onclick = () => setTimeout(add, 100);
  setTimeout(add, 300);
</script>
</body></html>"""


# The same 7 roles on 3 pages of 3; "next" replaces the list and is disabled on the last page.
PAGED = """<!doctype html>
<html><body>
<ul id="jobs"></ul>
<button id="next">Weiter</button>
<script>
  const all = [1, 2, 3, 4, 5, 6, 7];
  let page = 0;
  function show() {
    const list = document.getElementById("jobs");
    list.replaceChildren();
    for (const id of all.slice(page * 3, page * 3 + 3)) {
      const li = document.createElement("li");
      li.className = "job";
      li.innerHTML = `<a href="/job/${id}">Werkstudent ${id}</a>`;
      list.append(li);
    }
    document.getElementById("next").disabled = (page + 1) * 3 >= all.length;
  }
  document.getElementById("next").onclick = () => { page += 1; setTimeout(show, 100); };
  show();
</script>
</body></html>"""

# Like PAGED, but the "next" button only appears a while after the roles (as on Accenture).
PAGED_LATE = PAGED.replace('<button id="next">', '<button id="next" style="display:none">').replace(
    "  show();\n",
    '  show();\n  setTimeout(() => document.getElementById("next").style.display = "", 1500);\n',
)

# The click never loads anything; the second one disables its button while "loading".
STUCK = PAGE.replace("() => setTimeout(add, 100)", "() => {}")
PAGED_STUCK = PAGED.replace(
    "() => { page += 1; setTimeout(show, 100); }", "(event) => { event.target.disabled = true; }"
)

PAGES = {
    "/jobs": PAGE,
    "/stuck": STUCK,
    "/paged": PAGED,
    "/paged-late": PAGED_LATE,
    "/paged-stuck": PAGED_STUCK,
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = PAGES.get(self.path, "not found").encode()
        self.send_response(200 if self.path in PAGES else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        pass


@pytest.fixture(scope="module")
def site() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser() -> Iterator[Browser]:
    with Browser() as browser:
        yield browser


def company(site: str, **changes: object) -> HtmlCompany:
    data = {
        "id": "acme",
        "name": "Acme",
        "source": "html",
        "url": f"{site}/jobs",
        "item": "li.job",
        "fields": {
            "source_id": {"selector": "a", "attr": "href", "pattern": r"/job/(\d+)$"},
            "title": {"selector": "a"},
            "url": {"selector": "a", "attr": "href"},
        },
        "render": "browser",
        "dismiss": "#accept",
    }
    data.update(changes)
    return HtmlCompany.model_validate(data)


def ids(html: str, acme: HtmlCompany) -> list[str]:
    return [job.source_id for job in parse_jobs(html, acme)]


def test_waits_for_roles_added_by_javascript(site: str, browser: Browser) -> None:
    acme = company(site)
    rendered = browser.render(acme.url, acme, lambda: None)
    assert ids("".join(rendered.pages), acme) == ["1", "2", "3"]
    assert not rendered.more_left


def test_clicks_load_more_until_all_roles_are_shown(site: str, browser: Browser) -> None:
    acme = company(site, load_more="#more")
    pauses: list[None] = []
    rendered = browser.render(acme.url, acme, lambda: pauses.append(None))
    assert ids("".join(rendered.pages), acme) == ["1", "2", "3", "4", "5", "6", "7"]
    assert not rendered.more_left
    assert len(pauses) == 3  # page load + 2 clicks


def test_max_clicks_reached_reports_more_left(site: str, browser: Browser) -> None:
    acme = company(site, load_more="#more", max_clicks=1)
    rendered = browser.render(acme.url, acme, lambda: None)
    assert ids("".join(rendered.pages), acme) == ["1", "2", "3", "4", "5", "6"]
    assert rendered.more_left


def test_missing_page_raises(site: str, browser: Browser) -> None:
    acme = company(site, url=f"{site}/gone")
    with pytest.raises(RuntimeError, match="HTTP 404"):
        browser.render(acme.url, acme, lambda: None)


def test_next_page_reads_every_page(site: str, browser: Browser) -> None:
    acme = company(site, url=f"{site}/paged", dismiss=None, next_page="#next")
    pauses: list[None] = []
    rendered = browser.render(acme.url, acme, lambda: pauses.append(None))
    assert [ids(html, acme) for html in rendered.pages] == [["1", "2", "3"], ["4", "5", "6"], ["7"]]
    assert not rendered.more_left
    assert len(pauses) == 3  # page load + 2 clicks; the button is disabled on the last page


def test_next_page_max_clicks_reports_more_left(site: str, browser: Browser) -> None:
    acme = company(site, url=f"{site}/paged", dismiss=None, next_page="#next", max_clicks=1)
    rendered = browser.render(acme.url, acme, lambda: None)
    assert len(rendered.pages) == 2
    assert rendered.more_left


def test_next_page_button_that_appears_late(site: str, browser: Browser) -> None:
    assert "1500" in PAGED_LATE
    acme = company(site, url=f"{site}/paged-late", dismiss=None, next_page="#next")
    rendered = browser.render(acme.url, acme, lambda: None)
    assert len(rendered.pages) == 3


@pytest.mark.parametrize(
    ("path", "options"),
    [
        ("/stuck", {"load_more": "#more"}),
        ("/paged-stuck", {"dismiss": None, "next_page": "#next"}),
    ],
)
def test_click_that_loads_nothing_reports_more_left(
    site: str,
    browser: Browser,
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    options: dict[str, object],
) -> None:
    monkeypatch.setattr(browser_module, "STEP_TIMEOUT_MS", 500)
    acme = company(site, url=f"{site}{path}", **options)
    rendered = browser.render(acme.url, acme, lambda: None)
    assert ids("".join(rendered.pages), acme) == ["1", "2", "3"]
    assert rendered.more_left
