import logging
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import respx
from typer.testing import CliRunner

from openrole import __version__
from openrole.cli import app

CONFIG = """
companies:
  - id: acme
    name: Acme
    source: html
    url: https://acme.example/jobs
    item: li
    fields:
      source_id: { attr: id }
      title: {}
      location: { attr: data-location }
      url: { attr: data-url }
users: []
"""


@pytest.fixture(autouse=True)
def restore_logging() -> Iterator[None]:
    """The CLI logs to the runner's stdout, which is closed after the test."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    config = tmp_path / "config.yaml"
    config.write_text(CONFIG, encoding="utf-8")
    monkeypatch.setenv("CONFIG_PATH", str(config))
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "data" / "openrole.db"))
    monkeypatch.chdir(tmp_path)
    return config


def test_version() -> None:
    result = CliRunner().invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.stdout


@respx.mock
def test_fetch_stores_and_prints_roles(env: Path) -> None:
    respx.get("https://acme.example/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://acme.example/jobs").mock(
        return_value=httpx.Response(
            200,
            text='<li id="1" data-location="München" data-url="/j/1">Werkstudent Einkauf</li>',
        )
    )
    result = CliRunner().invoke(app, ["fetch", "acme"])
    assert result.exit_code == 0, result.output
    assert "Werkstudent Einkauf | München | https://acme.example/j/1" in result.stdout

    listed = CliRunner().invoke(app, ["list", "acme"])
    assert listed.exit_code == 0
    assert "Werkstudent Einkauf" in listed.stdout


def test_unknown_company_exits_with_error(env: Path) -> None:
    result = CliRunner().invoke(app, ["fetch", "nope"])
    assert result.exit_code == 1
    assert "Unknown company: nope" in result.stderr


@respx.mock
def test_network_error_exits_with_error(env: Path) -> None:
    respx.get("https://acme.example/robots.txt").mock(side_effect=httpx.ConnectError("down"))
    result = CliRunner().invoke(app, ["fetch", "acme"])
    assert result.exit_code == 1
    assert "ConnectError" in result.stderr


@respx.mock
def test_zero_roles_warns(env: Path) -> None:
    respx.get("https://acme.example/robots.txt").mock(return_value=httpx.Response(404))
    respx.get("https://acme.example/jobs").mock(return_value=httpx.Response(200, text=""))
    result = CliRunner().invoke(app, ["fetch", "acme"])
    assert result.exit_code == 0
    assert "selectors may be broken" in result.stderr


def test_invalid_config_names_the_field(env: Path) -> None:
    env.write_text(CONFIG.replace("source: html", "source: phenom"), encoding="utf-8")
    result = CliRunner().invoke(app, ["fetch", "acme"])
    assert result.exit_code == 2
    assert "source" in result.stderr
