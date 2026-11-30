"""html adapter: read roles from a career page with CSS selectors from the config."""

import logging
import re
from urllib.parse import urljoin, urlsplit

import httpx
from selectolax.lexbor import LexborHTMLParser, LexborNode

from openrole.adapters.http import Fetcher
from openrole.config import FieldSpec, HtmlCompany
from openrole.models import FetchResult, Job

log = logging.getLogger(__name__)


def read_field(item: LexborNode, spec: FieldSpec) -> str | None:
    """Return the value of one field inside an item, or None if it is missing or empty."""
    node = item.css_first(spec.selector) if spec.selector else item
    if node is None:
        return None
    value = node.attributes.get(spec.attr) if spec.attr else node.text(separator=" ", strip=True)
    if value is None:
        return None
    if spec.pattern:
        found = re.search(spec.pattern, value)
        if found is None:
            return None
        value = found.group(1)
    return " ".join(value.split()) or None


def parse_jobs(html: str, company: HtmlCompany) -> list[Job]:
    """Turn one page of HTML into roles; items without id, title or http(s) url are skipped."""
    tree = LexborHTMLParser(html)
    fields = company.fields
    jobs = []
    for item in tree.css(company.item):
        source_id = read_field(item, fields.source_id)
        title = read_field(item, fields.title)
        url = read_field(item, fields.url)
        if source_id is None or title is None or url is None:
            continue
        url = urljoin(company.url, url)
        if urlsplit(url).scheme not in ("http", "https"):
            continue
        location = company.fixed_location
        if fields.location:
            location = read_field(item, fields.location)
        jobs.append(Job(source_id=source_id, title=title, url=url, location=location))
    return jobs


def page_url(company: HtmlCompany, index: int) -> str:
    """URL of page `index` (0-based); without pagination always the configured URL."""
    pagination = company.pagination
    if pagination is None:
        return company.url
    value = pagination.start + index * pagination.step
    return str(httpx.URL(company.url).copy_set_param(pagination.param, str(value)))


class HtmlAdapter:
    """Reads roles of companies with source `html`."""

    def __init__(self, fetcher: Fetcher) -> None:
        self.fetcher = fetcher

    def fetch_jobs(self, company: HtmlCompany) -> FetchResult:
        """Read all pages; stops at a page without new roles, a 404 page or after `max_pages`."""
        max_pages = company.pagination.max_pages if company.pagination else 1
        jobs: dict[str, Job] = {}
        truncated = False
        for index in range(max_pages):
            url = page_url(company, index)
            log.info("%s: fetching %s", company.id, url)
            if company.render == "browser":
                rendered = self.fetcher.render(url, company)
                htmls = rendered.pages
                truncated = truncated or rendered.more_left
            else:
                try:
                    htmls = [self.fetcher.get_text(url, company.request_delay)]
                except httpx.HTTPStatusError as error:
                    if index > 0 and error.response.status_code == 404:
                        break  # some sites answer pages after the last one with 404
                    raise
            found = [job for html in htmls for job in parse_jobs(html, company)]
            new = [job for job in found if job.source_id not in jobs]
            log.info("%s: page %d has %d new role(s)", company.id, index + 1, len(new))
            if not new:
                break
            for job in new:
                jobs.setdefault(job.source_id, job)
        else:
            truncated = truncated or company.pagination is not None
        if company.max_results is not None and len(jobs) >= company.max_results:
            truncated = True
        return FetchResult(jobs=list(jobs.values()), truncated=truncated)
