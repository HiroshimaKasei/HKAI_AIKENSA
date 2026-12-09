"""Part library (``config/parts/**.yaml``) and the inspection service that runs recipes on images."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from aikensa.core.paths import AppPaths
from aikensa.domain.reasons import ReasonCatalog, load_reasons
from aikensa.domain.recipe import PartFile, Recipe, load_part_file
from aikensa.engine import thumbnails
from aikensa.engine.annotate import annotate
from aikensa.engine.part_settings import (
    apply_geometry,
    apply_operator,
    apply_pitch,
    apply_regions,
    load_regions,
    part_image_size,
    regions_path,
    variant_key,
)
from aikensa.engine.runner import CompiledRecipe, InspectionResult, compile_recipe, run
from aikensa.inference.backend import InferenceBackend, ModelHandle
from aikensa.inference.registry import ModelRegistry

log = logging.getLogger(__name__)


def display_number(part_number: str, file_id: str) -> str:
    """The part number an operator reads. A part file named ``<stem>_<TAG>`` whose part number repeats the
    tag (828XXW0X0P_CLIPSOUNYUUKI: 82832W080PCLIPSOUNYUUKI, kept for the legacy result rows) shows the
    real number, 82832W080P; the tag is told by the part's name."""
    _, sep, tag = file_id.partition("_")
    t = tag.replace("_", "").upper()
    if sep and t and part_number.upper().endswith(t) and len(part_number) > len(t):
        return part_number[: -len(t)]
    return part_number


def vehicle_code(vehicle: str | None) -> str | None:
    """Short vehicle code for labels: ``M_5A45`` -> ``5A45``, ``M_JC2D`` -> ``JC2D``."""
    if not vehicle:
        return None
    return vehicle[2:] if vehicle.upper().startswith("M_") and len(vehicle) > 2 else vehicle


@dataclass(frozen=True)
class RecipeInfo:
    id: str
    file: str
    part_number: str
    name: dict[str, str | None]
    customer: str | None
    vehicle: str | None
    valid: bool
    error: str | None
    models: list[str]
    profile: str | None = None  # calibration profile the part is inspected on
    thumbnail: str | None = None  # version token of the part picture (None = no picture)
    thumbnail_source: str | None = None  # recipe / variant / file (engine.thumbnails)
    side: str | None = None  # LH / RH (recipe ``side:``)
    kind: str = "part"  # part / daily_check
    image_size: tuple[int, int] | None = None  # part image [w, h] (part file); copy a crop only to the same

    def to_json(self) -> dict[str, Any]:
        out = self.__dict__.copy()
        out["display_number"] = display_number(self.part_number, self.id.partition("/")[0])
        out["vehicle_code"] = vehicle_code(self.vehicle)
        return out


class PartLibrary:
    """Every ``*.yaml`` under ``config/parts`` (README.md and files starting with ``_`` are ignored).
    File stems must be unique; a recipe id is ``<stem>`` or ``<stem>/<variant>``."""

    def __init__(
        self, root: Path, reasons: ReasonCatalog | None = None, reasons_file: Path | None = None
    ) -> None:
        """``reasons_file``: load the catalogue from it, and again whenever the file changes (an import can
        add codes while the station runs)."""
        self.root = root
        self._reasons = reasons
        self._reasons_file = reasons_file
        self._reasons_stamp: float | None = None

    @property
    def reasons(self) -> ReasonCatalog | None:
        f = self._reasons_file
        if f is not None:
            stamp = f.stat().st_mtime if f.is_file() else 0.0
            if stamp != self._reasons_stamp:
                self._reasons = _load_catalogue(f)
                self._reasons_stamp = stamp
        return self._reasons

    @property
    def reasons_stamp(self) -> float:
        _ = self.reasons
        return self._reasons_stamp or 0.0

    def files(self) -> dict[str, PartFile]:
        out: dict[str, PartFile] = {}
        if not self.root.is_dir():
            return out
        for p in sorted(self.root.rglob("*.yaml")):
            if p.name.startswith("_"):
                continue
            if p.stem in out:
                raise ValueError(f"duplicate part file name '{p.stem}': {out[p.stem].path} and {p}")
            out[p.stem] = load_part_file(p)
        return out

    def recipe(self, recipe_id: str) -> Recipe:
        file_id, _, variant = recipe_id.partition("/")
        files = self.files()
        if file_id not in files:
            raise KeyError(f"part '{file_id}' not found under {self.root}")
        return files[file_id].resolve(variant or None)

    def infos(self) -> list[RecipeInfo]:
        out = []
        for fid, pf in self.files().items():
            for rid in pf.recipe_ids():
                rel = pf.path.relative_to(self.root).as_posix() if pf.path else fid
                pic, pic_src = thumbnails.find(pf, rid.partition("/")[2] or None)
                pic_info = {"thumbnail": thumbnails.version(pic), "thumbnail_source": pic_src}
                try:
                    r = pf.resolve(rid.partition("/")[2] or None)
                    c = compile_recipe(r, self.reasons)
                    out.append(RecipeInfo(
                        rid, rel, r.part_number, {"ja": r.name.ja, "en": r.name.en}, r.customer, r.vehicle,
                        True, None, c.model_names, r.image.calibration_profile, **pic_info, side=r.side,
                        kind=r.kind, image_size=part_image_size(r),
                    ))  # fmt: skip
                except Exception as exc:
                    raw = pf.raw
                    out.append(RecipeInfo(
                        rid, rel, str(raw.get("part_number", fid)), {"ja": fid, "en": None},
                        raw.get("customer"), raw.get("vehicle"), False, str(exc), [],
                        (raw.get("image") or {}).get("calibration_profile"), **pic_info,
                        kind=str(raw.get("kind") or "part"),
                    ))  # fmt: skip
        return out


class Inspector:
    """Compiles recipes (cached until the part file changes) and runs them with the station's backend."""

    def __init__(self, paths: AppPaths, device: str = "cpu", half: bool = False,
                 backend: InferenceBackend | None = None, station: str | None = None) -> None:  # fmt: skip
        self.paths = paths
        self.station = station  # machine-local part settings (crop rectangles) are per station
        self.library = PartLibrary(paths.parts_dir, reasons_file=paths.reasons_file)
        self.registry = ModelRegistry(paths.models_dir)
        self.device = device
        self.half = half
        self._backend = backend
        self._cache: dict[str, tuple[tuple[float, float, float], CompiledRecipe]] = {}
        self._lock = threading.Lock()

    @property
    def backend(self) -> InferenceBackend:
        with self._lock:
            if self._backend is None:
                from aikensa.inference.ultralytics_backend import UltralyticsBackend

                self._backend = UltralyticsBackend(
                    self.device,
                    self.half,
                    self.paths.models_dir / "ultralytics",
                    compat_dir=self.paths.models_dir / "compat",
                )
            return self._backend

    def compiled(self, recipe_id: str) -> CompiledRecipe:
        file_id = recipe_id.partition("/")[0]
        pf = self.library.files().get(file_id)
        if pf is None or pf.path is None:
            raise KeyError(f"part '{file_id}' not found")
        local = regions_path(self.paths, self.station, file_id) if self.station else None
        stamp = (
            pf.path.stat().st_mtime,
            local.stat().st_mtime if local and local.is_file() else 0.0,
            self.library.reasons_stamp,
        )
        hit = self._cache.get(recipe_id)
        if hit and hit[0] == stamp:
            return hit[1]
        c = compile_recipe(self.recipe(recipe_id), self.library.reasons)
        self._cache[recipe_id] = (stamp, c)
        return c

    def recipe(self, recipe_id: str, local: bool = True) -> Recipe:
        """The resolved recipe; ``local`` adds this station's crop rectangles, tolerances and 拘束 / 梱包
        intervals."""
        r = self.library.recipe(recipe_id)
        if not local:
            return r
        regions = load_regions(self.paths, self.station, recipe_id.partition("/")[0])
        key = variant_key(recipe_id)
        r = apply_geometry(
            r,
            regions.scale.get(key),
            regions.image_rect.get(key),
            regions.image_quad.get(key),
            regions.rotation.get(key),
        )
        r = apply_regions(r, regions.regions.get(key, {}))
        r = apply_pitch(r, regions.pitch.get(key, {}))
        return apply_operator(r, dict(regions.operator))

    def models_for(self, c: CompiledRecipe) -> dict[str, ModelHandle]:
        return {n: self.registry.handle(n, c.recipe.models[n]) for n in c.model_names}

    def trial(
        self, recipe: Recipe, part_image: np.ndarray, until: str | None = None
    ) -> tuple[CompiledRecipe, InspectionResult]:
        """Run a (possibly edited, unsaved) recipe on a part image, optionally only up to one step."""
        c = compile_recipe(recipe, self.library.reasons)
        models = self.models_for(c)
        return c, run(c, part_image, self.backend if models else self._backend, models, until=until)

    def inspect(
        self, recipe_id: str, part_image: np.ndarray, with_image: bool = True
    ) -> tuple[InspectionResult, np.ndarray | None]:
        c = self.compiled(recipe_id)
        models = self.models_for(c)
        res = run(c, part_image, self.backend if models else self._backend, models)
        return res, (annotate(c, res, part_image) if with_image else None)


def _load_catalogue(path: Path) -> ReasonCatalog | None:
    """The NG reason catalogue; when it is missing the station still inspects (texts show the code) and
    the problem is logged - ``aikensa parts check`` fails on it."""
    try:
        return load_reasons(path)
    except (FileNotFoundError, ValueError) as exc:
        log.error("reason catalogue not loaded: %s", exc)
        return None
