"""Adapters fetch the open roles of a company from one kind of source."""

from openrole.adapters.html import HtmlAdapter
from openrole.adapters.http import Fetcher
from openrole.adapters.sitemap import SitemapAdapter
from openrole.config import HtmlCompany, SitemapCompany
from openrole.models import FetchResult


def fetch_company(company: HtmlCompany | SitemapCompany, fetcher: Fetcher) -> FetchResult:
    """Fetch one company with the adapter for its source type."""
    match company:
        case HtmlCompany():
            return HtmlAdapter(fetcher).fetch_jobs(company)
        case SitemapCompany():
            return SitemapAdapter(fetcher).fetch_jobs(company)
