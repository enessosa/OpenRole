"""The adapter interface every source implements: fetch_jobs(company) -> FetchResult."""

from typing import Protocol

from openrole.models import FetchResult


class Adapter[C](Protocol):
    """Reads all open roles of one company; pagination is up to the adapter."""

    def fetch_jobs(self, company: C) -> FetchResult: ...
