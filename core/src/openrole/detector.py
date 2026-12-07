"""Change detection: which roles are new, still open, removed or back again."""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from openrole.db.models import Job as JobRow
from openrole.models import Job

log = logging.getLogger(__name__)

REAPPEAR_AFTER = timedelta(days=3)
"""A removed role counts as back again (and is reported again) only after being gone this long.

Some career pages page through results in an unstable order, so a role can be missing from a
single fetch and show up in the next one. Without this grace period every such gap would send
the same role again.
"""


@dataclass(frozen=True)
class Changes:
    new: int = 0
    reappeared: int = 0
    removed: int = 0
    still_open: int = 0


def apply_fetch(
    session: Session,
    company_id: str,
    jobs: list[Job],
    now: datetime,
    *,
    remove_missing: bool,
) -> Changes:
    """Store the fetched roles of one company and return what changed.

    New roles are inserted. A removed role that shows up again after at least `REAPPEAR_AFTER`
    gets `appearance` + 1, so it is reported again; one that was gone for a shorter time is just
    open again under its old appearance. Open roles missing from the fetch are marked as removed
    only if `remove_missing` is set, i.e. only after a successful fetch (FR-03).
    """
    stored = {
        row.source_id: row
        for row in session.scalars(select(JobRow).where(JobRow.company_id == company_id))
    }
    new = reappeared = still_open = 0
    seen: set[str] = set()
    for job in jobs:
        if job.source_id in seen:
            continue
        seen.add(job.source_id)
        row = stored.get(job.source_id)
        if row is None:
            session.add(
                JobRow(
                    company_id=company_id,
                    source_id=job.source_id,
                    url=job.url,
                    title=job.title,
                    location=job.location,
                    first_seen=now,
                    last_seen=now,
                    appearance=1,
                )
            )
            new += 1
            continue
        if row.removed_at is not None and now - row.removed_at >= REAPPEAR_AFTER:
            row.removed_at = None
            row.appearance += 1
            reappeared += 1
        else:
            row.removed_at = None
            still_open += 1
        row.url, row.title, row.location, row.last_seen = job.url, job.title, job.location, now

    removed = 0
    if remove_missing:
        for row in stored.values():
            if row.removed_at is None and row.source_id not in seen:
                row.removed_at = now
                removed += 1

    changes = Changes(new=new, reappeared=reappeared, removed=removed, still_open=still_open)
    log.info(
        "%s: %d new, %d back again, %d still open, %d removed",
        company_id,
        changes.new,
        changes.reappeared,
        changes.still_open,
        changes.removed,
    )
    return changes
