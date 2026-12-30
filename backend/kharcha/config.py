"""Settings, read from environment variables so there is no config file to manage."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _default_database() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "kharcha" / "kharcha.db"


def _default_hosts() -> list[str]:
    extra = os.environ.get("KHARCHA_ALLOWED_HOSTS", "")
    return ["localhost", "127.0.0.1", "[::1]", *[h.strip() for h in extra.split(",") if h.strip()]]


@dataclass(frozen=True)
class Settings:
    database: Path = field(
        default_factory=lambda: Path(os.environ.get("KHARCHA_DB") or _default_database())
    )
    allowed_hosts: list[str] = field(default_factory=_default_hosts)
    max_upload_bytes: int = 5 * 1024 * 1024

    @property
    def database_url(self) -> str:
        return f"sqlite:///{self.database}"
