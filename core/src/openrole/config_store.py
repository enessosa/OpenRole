"""The current config, shared by the scheduler and the web UI; the UI saves changes to the file."""

import os
import re
import shutil
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

import yaml
from pydantic import ValidationError

from openrole.config import Config, load_config

HEADER = (
    "# Written by the OpenRole web UI (Settings). Comments are not kept when saving.\n"
    "# Syntax: config.example.yaml and docs/phases/3. Draft.md\n\n"
)


def dump_config(config: Config) -> str:
    """config.yaml text for a config; default values are left out, like in a hand-written file."""
    data = config.model_dump(mode="json", exclude_defaults=True)
    return HEADER + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)


class ConfigFileError(Exception):
    """config.yaml was changed by hand and cannot be read, so it must not be overwritten."""


def read_problem(error: Exception) -> str:
    """Where config.yaml is broken, in one line and without the values in it."""
    if isinstance(error, ValidationError):
        first = error.errors(include_input=False)[0]
        where = ".".join(str(part) for part in first["loc"])
        return f"{where}: {first['msg']}" if where else first["msg"]
    if isinstance(error, yaml.MarkedYAMLError) and error.problem_mark:
        return f"YAML error in line {error.problem_mark.line + 1}"
    return type(error).__name__


class ConfigStore:
    """Holds the current config; `update` writes config.yaml and swaps the config in one step.

    The file can also be edited by hand while the service runs. `update` therefore changes the
    config that is in the file now, not the one loaded at the start.

    A run reads `config` once at its start, so a change takes effect with the next run.
    Without a path (tests), changes are kept in memory only.
    """

    def __init__(self, config: Config, path: Path | None = None) -> None:
        self._config = config
        self._path = path
        self._lock = threading.Lock()

    @property
    def config(self) -> Config:
        return self._config

    def read(self) -> Config:
        """The config as it is in the file now; raises ConfigFileError if it is not valid."""
        if self._path is None:
            return self._config
        try:
            return load_config(self._path)
        except FileNotFoundError:
            return self._config
        except (OSError, UnicodeDecodeError, yaml.YAMLError, ValidationError, re.error) as error:
            raise ConfigFileError(
                f"{self._path.name} was changed and is not valid ({read_problem(error)}). "
                "Fix the file first; it was not overwritten."
            ) from error

    def update(self, change: Callable[[Config], Config]) -> None:
        """Apply `change` to the config in the file and write it atomically (old file: .bak).

        Nothing is written if the file is not valid or `change` raises.
        """
        with self._lock:
            config = change(self.read())
            if self._path is not None:
                write_atomic(self._path, dump_config(config))
            self._config = config


def write_atomic(path: Path, text: str) -> None:
    """Replace `path` by a temp file in the same folder, so a crash never leaves half a file."""
    if path.exists():
        shutil.copy2(path, path.with_name(path.name + ".bak"))
    fd, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(text)
        mode = path.stat().st_mode if path.exists() else 0o644
        os.chmod(temp, mode & 0o777)
        os.replace(temp, path)
    except BaseException:
        Path(temp).unlink(missing_ok=True)
        raise
