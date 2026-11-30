import stat
from pathlib import Path

from openrole.config import load_config
from openrole.config_store import ConfigStore, dump_config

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


def test_save_writes_file_keeps_backup_and_mode(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text("# hand-written\n", encoding="utf-8")
    path.chmod(0o640)
    store = ConfigStore(make_config(), path)
    changed = make_config(users=[])

    store.save(changed)

    assert store.config == changed
    assert load_config(path) == changed
    assert (tmp_path / "config.yaml.bak").read_text(encoding="utf-8") == "# hand-written\n"
    assert stat.S_IMODE(path.stat().st_mode) == 0o640
    assert [p.name for p in tmp_path.iterdir() if p.name.endswith(".tmp")] == []


def test_save_without_path_keeps_config_in_memory() -> None:
    store = ConfigStore(make_config())
    store.save(make_config(users=[]))
    assert store.config.users == []
