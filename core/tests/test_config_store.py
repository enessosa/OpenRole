import stat
from pathlib import Path

import pytest

from openrole.config import Config, load_config
from openrole.config_store import ConfigFileError, ConfigStore, dump_config

from .conftest import CORE, make_config


def test_dump_round_trips_the_example_config(tmp_path: Path) -> None:
    config = load_config(CORE / "config.example.yaml")
    path = tmp_path / "config.yaml"
    path.write_text(dump_config(config), encoding="utf-8")
    assert load_config(path) == config


def test_dump_leaves_out_defaults() -> None:
    text = dump_config(make_config())
    assert "notify" not in text
    assert "request_delay" not in text
    assert "München" in text  # unicode kept as is


def without_users(config: Config) -> Config:
    return config.model_copy(update={"users": []})


def test_update_writes_file_keeps_backup_and_mode(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    before = "# hand-written\n" + dump_config(make_config())
    path.write_text(before, encoding="utf-8")
    path.chmod(0o640)
    store = ConfigStore(make_config(), path)

    store.update(without_users)

    changed = make_config(users=[])
    assert store.config == changed
    assert load_config(path) == changed
    assert (tmp_path / "config.yaml.bak").read_text(encoding="utf-8") == before
    assert stat.S_IMODE(path.stat().st_mode) == 0o640
    assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")] == []


def test_update_without_path_keeps_config_in_memory() -> None:
    store = ConfigStore(make_config())
    store.update(without_users)
    assert store.config.users == []


def test_update_keeps_manual_edits(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(dump_config(make_config()), encoding="utf-8")
    store = ConfigStore(load_config(path), path)
    edited = path.read_text(encoding="utf-8").replace(
        "users:", "- {id: new, name: New, source: sitemap, url: https://new.example/s.xml}\nusers:"
    )
    path.write_text(edited, encoding="utf-8")

    store.update(without_users)

    assert store.config.company("new") is not None
    assert load_config(path) == store.config
    assert store.config.users == []


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("companies: [\n", "YAML error in line"),
        ("companies: []\nusers: []\ntypo: secret-value\n", "typo: Extra inputs"),
        ("", "companies: Field required"),
    ],
)
def test_update_never_overwrites_an_invalid_file(tmp_path: Path, text: str, problem: str) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    store = ConfigStore(make_config(), path)

    with pytest.raises(ConfigFileError, match=problem) as error:
        store.update(without_users)

    assert "secret-value" not in str(error.value)
    assert path.read_text(encoding="utf-8") == text
    assert store.config == make_config()
    assert [p.name for p in tmp_path.iterdir()] == ["config.yaml"]
