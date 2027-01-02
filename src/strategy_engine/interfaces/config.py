"""Settings come from the environment, with defaults that work on a laptop."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from ..domain.account import AccountKind

PORTS = {AccountKind.PAPER: 8321, AccountKind.DEMO: 8322, AccountKind.LIVE: 8323}


@dataclass(frozen=True, slots=True)
class Config:
    base: Path
    account: AccountKind = AccountKind.PAPER
    password: str = field(default="", repr=False)  # only `se serve` needs one

    @classmethod
    def from_env(cls) -> Config:
        base = Path(os.environ.get("SE_HOME") or Path.home() / ".ai-strategy-engine")
        kind = AccountKind(os.environ.get("SE_ACCOUNT") or AccountKind.PAPER)
        return cls(base, kind, os.environ.get("SE_PASSWORD", ""))

    @property
    def home(self) -> Path:
        """Each account has its own folder, so mock and real money never share a database or a worker."""
        return self.base if self.account is AccountKind.PAPER else self.base / self.account

    @property
    def port(self) -> int:
        return PORTS[self.account]

    @property
    def database(self) -> Path:
        return self.home / "state.db"

    @property
    def history(self) -> Path:
        return self.base / "history"

    @property
    def worker_pid(self) -> Path:
        return self.home / "worker.pid"

    @property
    def worker_lock(self) -> Path:
        return self.home / "worker.lock"

    @property
    def worker_log(self) -> Path:
        return self.home / "worker.log"

    @property
    def key_id(self) -> Path:
        return self.home / "kalshi-key-id"

    @property
    def private_key(self) -> Path:
        return self.home / "kalshi-key.pem"

    @property
    def permit(self) -> Path:
        return self.home / "permit.json"
