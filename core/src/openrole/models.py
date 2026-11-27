"""Domain models shared by all modules: a role as read from a source, and a fetch result."""

from pydantic import BaseModel, ConfigDict


class Job(BaseModel):
    """One open role as an adapter reads it from a source."""

    model_config = ConfigDict(frozen=True)

    source_id: str
    title: str
    url: str
    location: str | None = None


class FetchResult(BaseModel):
    """All roles of one company; `truncated` means the source probably showed only a part."""

    model_config = ConfigDict(frozen=True)

    jobs: list[Job]
    truncated: bool = False
