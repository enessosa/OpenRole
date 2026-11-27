"""sitemap adapter: read roles from a sitemap with SAP SuccessFactors job URLs (e.g. MAN).

Job URLs look like https://jobs.man.eu/job/München-Werkstudent-(mwd)-Netz-&-Bau-80807/1416109633/:
the city is the first part of the slug, the title the rest without the postal code, the job ID
the last path segment. Hyphens inside the title become spaces (the matcher treats both alike).
"""

import logging
import re
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree

from openrole.adapters.http import Fetcher
from openrole.config import SitemapCompany
from openrole.models import FetchResult, Job

log = logging.getLogger(__name__)

JOB_PATH = re.compile(r"/job/(?P<slug>[^/]+)/(?P<id>\d+)/?$")


def job_from_url(url: str) -> Job | None:
    """Build a role from a job URL; None if the URL is not a job URL."""
    found = JOB_PATH.search(urlsplit(url).path)
    if found is None:
        return None
    parts = [part for part in unquote(found["slug"]).split("-") if part]
    if parts and parts[-1].isdigit():
        parts = parts[:-1]
    if len(parts) < 2:
        return None
    return Job(source_id=found["id"], title=" ".join(parts[1:]), url=url, location=parts[0])


def parse_sitemap(xml: str) -> list[Job]:
    """All job URLs in a sitemap (<urlset>) as roles; other URLs are skipped."""
    root = ElementTree.fromstring(xml)
    jobs: dict[str, Job] = {}
    for element in root.iter():
        if element.tag.endswith("loc") and element.text:
            job = job_from_url(element.text.strip())
            if job is not None:
                jobs.setdefault(job.source_id, job)
    return list(jobs.values())


class SitemapAdapter:
    """Reads roles of companies with source `sitemap`."""

    def __init__(self, fetcher: Fetcher) -> None:
        self.fetcher = fetcher

    def fetch_jobs(self, company: SitemapCompany) -> FetchResult:
        log.info("%s: fetching %s", company.id, company.url)
        jobs = parse_sitemap(self.fetcher.get_text(company.url, company.request_delay))
        log.info("%s: sitemap has %d role(s)", company.id, len(jobs))
        return FetchResult(jobs=jobs)
