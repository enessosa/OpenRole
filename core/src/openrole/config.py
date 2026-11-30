"""Load and validate config.yaml (companies, users, filters) and environment settings."""

import re
from pathlib import Path
from typing import Annotated, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Strict(BaseModel):
    """Base for config models: immutable, unknown keys are an error (catches typos)."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class FieldSpec(Strict):
    """Where one value of a role is found inside an item.

    `selector`: CSS selector inside the item (none: the item itself).
    `attr`: attribute to read (none: the text of the element).
    `pattern`: regular expression with one group; the value is the group (no match: missing).
    """

    selector: str | None = None
    attr: str | None = None
    pattern: str | None = None

    @field_validator("pattern")
    @classmethod
    def pattern_has_one_group(cls, value: str | None) -> str | None:
        if value is not None and re.compile(value).groups != 1:
            raise ValueError("pattern needs exactly one group, e.g. '/(\\d+)/'")
        return value


class HtmlFields(Strict):
    """Field specs of the html adapter; location is optional."""

    source_id: FieldSpec
    title: FieldSpec
    url: FieldSpec
    location: FieldSpec | None = None


class Pagination(Strict):
    """Pages are requested with `param` = start, start + step, ... up to `max_pages` pages."""

    param: str
    start: int = 1
    step: int = 1
    max_pages: int = Field(default=20, ge=1)


class HtmlCompany(Strict):
    """One company read by the html adapter."""

    id: str
    name: str
    source: Literal["html"]
    url: str
    item: str
    fields: HtmlFields
    pagination: Pagination | None = None
    max_results: int | None = Field(default=None, ge=1)
    request_delay: float = Field(default=0, ge=0)
    fixed_location: str | None = Field(default=None, min_length=1)
    """Location of every role, for a search URL that already filters by location
    (e.g. adesso lists only the first of several locations)."""
    render: Literal["http", "browser"] = "http"
    """`http`: download the HTML. `browser`: open the page in headless Chromium, so roles that
    JavaScript loads are in the HTML too (slower; only for pages that need it)."""
    wait_for: str | None = None
    """browser: CSS selector to wait for before reading the page (none: `item`)."""
    dismiss: str | None = None
    """browser: CSS selector of a button to click first if it shows up, e.g. a cookie banner."""
    load_more: str | None = None
    """browser: CSS selector of a "load more" button that adds roles to the list; clicked
    until it disappears."""
    next_page: str | None = None
    """browser: CSS selector of a "next page" button that replaces the list; every page is
    read, until the button disappears or is disabled."""
    max_clicks: int = Field(default=20, ge=1)
    """browser: at most this many clicks on `load_more` or `next_page`; still more then means
    truncated."""

    @model_validator(mode="after")
    def one_location_source(self) -> HtmlCompany:
        if self.fixed_location is not None and self.fields.location is not None:
            raise ValueError("use either fixed_location or fields.location, not both")
        return self

    @model_validator(mode="after")
    def browser_options_need_browser(self) -> HtmlCompany:
        if self.render != "browser":
            used = [
                name
                for name in ("wait_for", "dismiss", "load_more", "next_page", "max_clicks")
                if getattr(self, name) != type(self).model_fields[name].default
            ]
            if used:
                raise ValueError(f"{', '.join(used)} only work with render: browser")
        if self.load_more is not None and self.next_page is not None:
            raise ValueError("use either load_more or next_page, not both")
        return self


class SitemapCompany(Strict):
    """One company read from a sitemap with job URLs like /job/<City>-<Title>-<Zip>/<id>/."""

    id: str
    name: str
    source: Literal["sitemap"]
    url: str
    request_delay: float = Field(default=0, ge=0)


Company = Annotated[HtmlCompany | SitemapCompany, Field(discriminator="source")]


class Filters(Strict):
    """Keyword lists; see the filter rules in docs/phases/2. Specification.md."""

    title_any: list[str] = []
    title_also_any: list[str] = []
    location_any: list[str] = []


class User(Strict):
    id: str
    name: str
    notify: Literal["email"] = "email"
    email: str
    companies: list[str]
    filters: Filters = Filters()

    @field_validator("email")
    @classmethod
    def looks_like_email(cls, value: str) -> str:
        if "@" not in value:
            raise ValueError("not an email address")
        return value


class Config(Strict):
    """Content of config.yaml: the single source of truth for companies, users and filters."""

    companies: list[Company]
    users: list[User]

    @model_validator(mode="after")
    def check_references(self) -> Config:
        company_ids = [company.id for company in self.companies]
        user_ids = [user.id for user in self.users]
        for kind, ids in (("company", company_ids), ("user", user_ids)):
            duplicates = sorted({i for i in ids if ids.count(i) > 1})
            if duplicates:
                raise ValueError(f"duplicate {kind} id: {', '.join(duplicates)}")
        for user in self.users:
            unknown = [c for c in user.companies if c not in company_ids]
            if unknown:
                raise ValueError(f"user {user.id} follows unknown company: {', '.join(unknown)}")
        return self

    def company(self, company_id: str) -> HtmlCompany | SitemapCompany | None:
        return next((c for c in self.companies if c.id == company_id), None)

    def user(self, user_id: str) -> User | None:
        return next((u for u in self.users if u.id == user_id), None)


def load_config(path: Path) -> Config:
    """Read and validate config.yaml; raises FileNotFoundError or pydantic.ValidationError."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return Config.model_validate(data or {})


class Settings(BaseSettings):
    """Settings from environment variables (or a local .env file); secrets live only here."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    config_path: Path = Path("config.yaml")
    database_path: Path = Path("openrole.db")
    log_level: str = "INFO"

    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_security: Literal["starttls", "ssl", "none"] = "starttls"
    smtp_user: str | None = None
    smtp_password: SecretStr | None = None
    smtp_from: str | None = None

    run_interval_hours: float = 3
    run_jitter_minutes: float = 10
    send_retry_seconds: float = 30

    web_host: str = "0.0.0.0"
    web_port: int = 6767
