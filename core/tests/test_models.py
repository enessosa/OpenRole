import pytest
from pydantic import ValidationError

from openrole.models import Job


def make_job() -> Job:
    return Job(source_id="123", title="Werkstudent Einkauf", url="https://example.com/123")


def test_location_is_optional() -> None:
    job = make_job()
    assert job.location is None


def test_job_is_frozen() -> None:
    job = make_job()
    with pytest.raises(ValidationError):
        job.title = "anders"


def test_missing_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Job(title="Werkstudent Einkauf", url="https://example.com/123")
