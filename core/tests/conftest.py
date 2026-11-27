from pathlib import Path

import pytest
from sqlalchemy.orm import Session, sessionmaker

from openrole.config import Config
from openrole.db.session import open_database

CORE = Path(__file__).parent.parent
FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def sessions(tmp_path: Path) -> sessionmaker[Session]:
    """A fresh, migrated SQLite file per test."""
    return open_database(tmp_path / "test.db")


def make_config(**changes: object) -> Config:
    """Two html companies and two users; `changes` replaces top-level keys."""
    data: dict[str, object] = {
        "companies": [
            {
                "id": "acme",
                "name": "Acme",
                "source": "html",
                "url": "https://acme.example/jobs",
                "item": "li",
                "fields": {"source_id": {"attr": "id"}, "title": {}, "url": {"attr": "data-url"}},
            },
            {
                "id": "globex",
                "name": "Globex",
                "source": "html",
                "url": "https://globex.example/jobs",
                "item": "li",
                "fields": {"source_id": {"attr": "id"}, "title": {}, "url": {"attr": "data-url"}},
            },
        ],
        "users": [
            {
                "id": "a",
                "name": "User A",
                "email": "a@example.com",
                "companies": ["acme", "globex"],
                "filters": {"title_any": ["Werkstudent"], "location_any": ["München"]},
            },
            {
                "id": "b",
                "name": "User B",
                "email": "b@example.com",
                "companies": ["globex"],
                "filters": {"title_any": ["Werkstudent"]},
            },
        ],
    }
    data.update(changes)
    return Config.model_validate(data)
