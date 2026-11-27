"""Load and validate config.yaml (companies, users, filters) and environment settings."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class FieldSpec(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    selector: str | None = None
    attr: str | None = None


class HtmlFields(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    source_id: FieldSpec
    title: FieldSpec
    url: FieldSpec
    location: FieldSpec | None = None


class HtmlCompany(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    name: str
    source: Literal["html"]
    url: str
    item: str
    fields: HtmlFields
    request_delay: float = 0
