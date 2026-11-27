import pytest
from pydantic import ValidationError

from openrole.config import HtmlCompany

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
