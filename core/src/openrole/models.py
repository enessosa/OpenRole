"""Domain models shared by all modules, e.g. Job, Company, User."""

from pydantic import BaseModel, ConfigDict


class Job(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_id: str
    title: str
    url: str
    location: str | None = None
