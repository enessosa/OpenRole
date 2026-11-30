from pathlib import Path

import pytest
from pydantic import ValidationError

from openrole.config import Config, HtmlCompany, Settings, SitemapCompany, load_config

from .conftest import CORE, make_config

MTU = {
    "id": "mtu",
    "name": "MTU Aero Engines",
    "source": "html",
    "url": "https://www.mtu.de/de/karriere/jobboerse/",
    "item": 'div.jobs-list__item[data-job-id$="de_DE"]',
    "fields": {
        "source_id": {"attr": "data-job-id"},
        "title": {"attr": "data-title"},
        "location": {"attr": "data-location"},
        "url": {"selector": "a", "attr": "href"},
    },
}


def test_mtu_config_is_valid() -> None:
    company = HtmlCompany.model_validate(MTU)
    assert company.fields.url.selector == "a"
    assert company.fields.url.attr == "href"
    assert company.request_delay == 0


def test_unknown_key_is_rejected() -> None:
    with pytest.raises(ValidationError):
        HtmlCompany.model_validate({**MTU, "selctor": "typo"})


def test_wrong_source_is_rejected() -> None:
    with pytest.raises(ValidationError):
        HtmlCompany.model_validate({**MTU, "source": "phenom"})


def test_pattern_needs_one_group() -> None:
    fields = {**MTU["fields"], "source_id": {"attr": "href", "pattern": "no-group"}}
    with pytest.raises(ValidationError):
        HtmlCompany.model_validate({**MTU, "fields": fields})


def test_fixed_location_and_location_field_exclude_each_other() -> None:
    with pytest.raises(ValidationError, match="fixed_location"):
        HtmlCompany.model_validate({**MTU, "fixed_location": "München"})
    fields = {k: v for k, v in MTU["fields"].items() if k != "location"}
    company = HtmlCompany.model_validate({**MTU, "fields": fields, "fixed_location": "München"})
    assert company.fixed_location == "München"


def test_render_defaults_to_http() -> None:
    assert HtmlCompany.model_validate(MTU).render == "http"


def test_browser_options() -> None:
    company = HtmlCompany.model_validate(
        {**MTU, "render": "browser", "load_more": "button.more", "max_clicks": 5}
    )
    assert (company.load_more, company.max_clicks, company.wait_for) == ("button.more", 5, None)


def test_browser_options_need_render_browser() -> None:
    with pytest.raises(ValidationError, match="load_more only work with render: browser"):
        HtmlCompany.model_validate({**MTU, "load_more": "button.more"})


def test_load_more_and_next_page_exclude_each_other() -> None:
    with pytest.raises(ValidationError, match="either load_more or next_page"):
        HtmlCompany.model_validate(
            {**MTU, "render": "browser", "load_more": "button.more", "next_page": "button.next"}
        )


def test_example_config_is_valid() -> None:
    config = load_config(CORE / "config.example.yaml")
    assert [c.id for c in config.companies] == [
        "mtu",
        "adesso",
        "bsh",
        "rohde-schwarz",
        "man",
        "adesso-praktikum",
        "bsh-praktikum",
        "rohde-schwarz-praktikum",
    ]
    assert isinstance(config.company("man"), SitemapCompany)
    assert config.company("bsh").request_delay == 10


def test_unknown_source_is_rejected() -> None:
    with pytest.raises(ValidationError):
        make_config(companies=[{**MTU, "source": "phenom"}], users=[])


def test_user_following_unknown_company_is_rejected() -> None:
    config = make_config()
    users = [{**config.users[0].model_dump(), "companies": ["nope"]}]
    with pytest.raises(ValidationError, match="unknown company: nope"):
        make_config(users=users)


def test_duplicate_company_id_is_rejected() -> None:
    with pytest.raises(ValidationError, match="duplicate company id: mtu"):
        make_config(companies=[MTU, MTU], users=[])


def test_load_config_from_yaml(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text("companies: []\nusers: []\n", encoding="utf-8")
    assert load_config(path) == Config(companies=[], users=[])


def test_settings_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SMTP_PASSWORD", "secret")
    monkeypatch.setenv("CONFIG_PATH", "/data/config.yaml")
    settings = Settings(_env_file=None)
    assert settings.smtp_password is not None
    assert settings.smtp_password.get_secret_value() == "secret"
    assert "secret" not in repr(settings)
    assert settings.config_path == Path("/data/config.yaml")
