"""Settings come from the environment, with defaults that work on a laptop."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Config:
    home: Path

    @classmethod
    def from_env(cls) -> Config:
        return cls(Path(os.environ.get("SE_HOME") or Path.home() / ".ai-strategy-engine"))

    @property
    def database(self) -> Path:
        return self.home / "state.db"

    @property
    def history(self) -> Path:
        return self.home / "history"

    @property
    def worker_pid(self) -> Path:
        return self.home / "worker.pid"

    @property
    def worker_log(self) -> Path:
        return self.home / "worker.log"
