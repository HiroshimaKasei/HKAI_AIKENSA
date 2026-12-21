"""Filesystem locations.

Every path the program uses is derived here from two roots:

* ``home``     - the repository / install root (contains ``config/`` and ``frontend/``)
* ``data_dir`` - where runtime data is written (DB, images, models, logs, samples)

Nothing else in the code base may build paths from the current working directory.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

_MARKER = Path("config") / "stations"


def find_home(start: Path | None = None) -> Path:
    """Locate the install root by walking up until ``config/stations`` exists."""
    here = (start or Path(__file__)).resolve()
    for candidate in [here, *here.parents]:
        if (candidate / _MARKER).is_dir():
            return candidate
    raise RuntimeError(
        f"Could not find the AIKENSA root (a folder containing {_MARKER}) above {here}. "
        "Set AIKENSA_HOME to the install folder."
    )


@dataclass(frozen=True)
class AppPaths:
    home: Path
    data_dir: Path

    # --- read-only, shipped with the program -------------------------------------------------
    @property
    def config_dir(self) -> Path:
        return self.home / "config"

    @property
    def stations_dir(self) -> Path:
        """Development stations (simulated hardware) and the old hand-written ones (adopted once)."""
        return self.config_dir / "stations"

    @property
    def station_templates_dir(self) -> Path:
        """Kinds of machine (hardware) a PC's own station is made from (docs/WORKFLOW_DESIGN.md §6.3)."""
        return self.config_dir / "station_templates"

    @property
    def legacy_parts_dir(self) -> Path:
        """Where part files were shipped (git) before 2026-12-11; read once to fill ``parts_dir``."""
        return self.config_dir / "parts"

    @property
    def builtin_parts_dir(self) -> Path:
        """Part files that come with the program (in git, updated with it): the 日常点検 gauge. Same layout as
        ``parts_dir``; a file here wins over one of the same name in ``parts_dir``. Never written at run time:
        a PC's own values (crop, windows, mm/px, step values) go to its settings (``data/settings``)."""
        return self.config_dir / "builtin_parts"

    @property
    def reasons_file(self) -> Path:
        """NG reason catalogue shared by every part."""
        return self.config_dir / "reasons.yaml"

    @property
    def models_config_dir(self) -> Path:
        return self.config_dir / "models"

    @property
    def assistant_dir(self) -> Path:
        """Instructions of the local AI assistant, one file per language."""
        return self.config_dir / "assistant"

    @property
    def sounds_dir(self) -> Path:
        """Sound library (operator OK / NG / bundle / pack sounds) and its sounds.yaml defaults."""
        return self.config_dir / "sounds"

    @property
    def frontend_dist(self) -> Path:
        return self.home / "frontend" / "dist"

    @property
    def manual_dir(self) -> Path:
        """The in-app manual (Markdown, ja / en / id), also searched by the agents' ``search_manual``."""
        return self.home / "frontend" / "src" / "help"

    @property
    def logo_file(self) -> Path:
        """The AIKENSA mark (SVG master; the browser tab icon and assets/aikensa.ico are made from it)."""
        return self.home / "assets" / "aikensa-logo.svg"

    # --- runtime data ------------------------------------------------------------------------
    @property
    def db_dir(self) -> Path:
        return self.data_dir / "db"

    @property
    def parts_dir(self) -> Path:
        """This PC's part files (recipes) + pictures: ``<CUSTOMER>/<VEHICLE>/<PART>.yaml``. Not in git:
        a new PC starts empty and gets its parts from a part package (.zip, 品番・レシピ管理 →
        エクスポート / インポート)."""
        return self.data_dir / "parts"

    @property
    def agc_parts_dir(self) -> Path:
        """AGC machine (branch agc): this PC's AGC part files ``<id>.yaml`` (aikensa agc import-legacy)."""
        return self.data_dir / "agc" / "parts"

    @property
    def agc_registers_file(self) -> Path:
        """AGC machine: the PLC's Modbus holding-register map."""
        return self.config_dir / "agc" / "registers.yaml"

    @property
    def pc_station_file(self) -> Path:
        """This PC's own station (made on the first start, named on セットアップ / 設定)."""
        return self.data_dir / "station" / "station.yaml"

    @property
    def part_history_dir(self) -> Path:
        """Previous versions of edited part files, one folder per part file."""
        return self.data_dir / "part_history"

    @property
    def images_dir(self) -> Path:
        return self.data_dir / "images"

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def image_share_dir(self) -> Path:
        """画像の共有: what this PC sent / received last (state only, no images)."""
        return self.data_dir / "image_share"

    @property
    def collected_images_dir(self) -> Path:
        """画像の共有, collecting PC: every station's images, ``<station>/<YYYYMMDD>/<part>/<file>``."""
        return self.data_dir / "collected_images"

    @property
    def calibration_dir(self) -> Path:
        return self.data_dir / "calibration"

    @property
    def samples_dir(self) -> Path:
        return self.data_dir / "samples"

    @property
    def settings_dir(self) -> Path:
        """Machine-local settings chosen on site (camera assignment, ...)."""
        return self.data_dir / "settings"

    @property
    def uploads_dir(self) -> Path:
        """Big files arriving in pieces (packages, checkpoints) until the endpoint using them takes them."""
        return self.data_dir / "uploads"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    def resolve_data(self, p: str | Path) -> Path:
        """Resolve a path from config: absolute paths are kept, relative ones live under data_dir."""
        path = Path(p)
        return path if path.is_absolute() else self.data_dir / path

    def ensure_runtime_dirs(self) -> None:
        for d in (
            self.db_dir,
            self.images_dir,
            self.models_dir,
            self.calibration_dir,
            self.samples_dir,
            self.logs_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)
