"""The current config, shared by the scheduler and the web UI; the UI saves changes to the file."""

import os
import shutil
import tempfile
import threading
from pathlib import Path

import yaml

from openrole.config import Config

HEADER = (
    "# Written by the OpenRole web UI (Settings). Comments are not kept when saving.\n"
    "# Syntax: config.example.yaml and docs/phases/3. Draft.md\n\n"
)


def dump_config(config: Config) -> str:
    """config.yaml text for a config; default values are left out, like in a hand-written file."""
    data = config.model_dump(mode="json", exclude_defaults=True)
    return HEADER + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=100)


class ConfigStore:
    """Holds the current config; `save` writes config.yaml and swaps the config in one step.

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

    def save(self, config: Config) -> None:
        """Write the (already validated) config atomically; the old file is kept as .bak."""
        with self._lock:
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
