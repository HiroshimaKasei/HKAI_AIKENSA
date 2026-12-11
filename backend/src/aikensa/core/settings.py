"""Process-level settings (environment / ``.env``).

Only things that differ per *process launch* live here (which station, where data goes, the port).
Everything about the machine itself (cameras, PLC, enabled parts) is in this PC's station file
(``data/station/station.yaml``, see ``aikensa.runtime.pc_station``).
"""

from __future__ import annotations

from functools import cached_property
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

from aikensa.core.paths import AppPaths, find_home


def _env_file() -> str:
    """``<install root>/.env`` (independent of the working directory, e.g. under Task Scheduler)."""
    try:
        return str(find_home() / ".env")
    except RuntimeError:
        return str(Path.cwd() / ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AIKENSA_",
        env_file=_env_file(),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    station: str | None = Field(
        None,
        description="Empty = this PC's own station (data/station). A development station of config/stations "
        "(simulated hardware) by id; an old hand-written one there is adopted as this PC's station once",
    )
    home: Path | None = Field(None, description="Install root; auto-detected when empty")
    data_dir: Path | None = Field(None, description="Runtime data root; defaults to <home>/data")
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    # central MySQL mirror (station file: mysql.enabled); secrets only here, never in YAML
    mysql_host: str | None = None
    mysql_port: int = 3306
    mysql_user: str | None = None
    mysql_password: SecretStr | None = Field(None, repr=False)

    @cached_property
    def paths(self) -> AppPaths:
        home = (self.home or find_home()).resolve()
        data = (self.data_dir or home / "data").resolve()
        return AppPaths(home=home, data_dir=data)


def load_settings(**overrides: object) -> Settings:
    """Build settings from env/.env, then apply explicit (non-None) overrides, e.g. CLI flags."""
    clean = {k: v for k, v in overrides.items() if v is not None}
    return Settings(**clean)  # type: ignore[arg-type]
