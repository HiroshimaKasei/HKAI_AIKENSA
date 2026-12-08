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
from aikensa.engine.annotate import annotate
from aikensa.engine.part_settings import (
    apply_operator,
    apply_regions,
    load_regions,
    regions_path,
    variant_key,
)
from aikensa.engine.runner import CompiledRecipe, InspectionResult, compile_recipe, run
from aikensa.inference.backend import InferenceBackend, ModelHandle
from aikensa.inference.registry import ModelRegistry

log = logging.getLogger(__name__)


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

    def to_json(self) -> dict[str, Any]:
        return self.__dict__.copy()


class PartLibrary:
    """Every ``*.yaml`` under ``config/parts`` (README.md and files starting with ``_`` are ignored).
    File stems must be unique; a recipe id is ``<stem>`` or ``<stem>/<variant>``."""

    def __init__(self, root: Path, reasons: ReasonCatalog | None = None) -> None:
        self.root = root
        self.reasons = reasons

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
                try:
                    r = pf.resolve(rid.partition("/")[2] or None)
                    c = compile_recipe(r, self.reasons)
                    out.append(RecipeInfo(
                        rid, rel, r.part_number, {"ja": r.name.ja, "en": r.name.en}, r.customer, r.vehicle,
                        True, None, c.model_names, r.image.calibration_profile,
                    ))  # fmt: skip
                except Exception as exc:
                    raw = pf.raw
                    out.append(RecipeInfo(
                        rid, rel, str(raw.get("part_number", fid)), {"ja": fid, "en": None},
                        raw.get("customer"), raw.get("vehicle"), False, str(exc), [],
                        (raw.get("image") or {}).get("calibration_profile"),
                    ))  # fmt: skip
        return out


class Inspector:
    """Compiles recipes (cached until the part file changes) and runs them with the station's backend."""

    def __init__(self, paths: AppPaths, device: str = "cpu", half: bool = False,
                 backend: InferenceBackend | None = None, station: str | None = None) -> None:  # fmt: skip
        self.paths = paths
        self.station = station  # machine-local part settings (crop rectangles) are per station
        self.library = PartLibrary(paths.parts_dir, _catalogue(paths))
        self.registry = ModelRegistry(paths.models_dir)
        self.device = device
        self.half = half
        self._backend = backend
        self._cache: dict[str, tuple[tuple[float, float], CompiledRecipe]] = {}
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
        stamp = (pf.path.stat().st_mtime, local.stat().st_mtime if local and local.is_file() else 0.0)
        hit = self._cache.get(recipe_id)
        if hit and hit[0] == stamp:
            return hit[1]
        c = compile_recipe(self.recipe(recipe_id), self.library.reasons)
        self._cache[recipe_id] = (stamp, c)
        return c

    def recipe(self, recipe_id: str, local: bool = True) -> Recipe:
        """The resolved recipe; ``local`` adds this station's crop rectangles and 拘束 / 梱包 intervals."""
        r = self.library.recipe(recipe_id)
        if not local:
            return r
        regions = load_regions(self.paths, self.station, recipe_id.partition("/")[0])
        r = apply_regions(r, regions.regions.get(variant_key(recipe_id), {}))
        return apply_operator(r, dict(regions.operator))

    def models_for(self, c: CompiledRecipe) -> dict[str, ModelHandle]:
        return {n: self.registry.handle(n, c.recipe.models[n]) for n in c.model_names}

    def inspect(
        self, recipe_id: str, part_image: np.ndarray, with_image: bool = True
    ) -> tuple[InspectionResult, np.ndarray | None]:
        c = self.compiled(recipe_id)
        models = self.models_for(c)
        res = run(c, part_image, self.backend if models else self._backend, models)
        return res, (annotate(c, res, part_image) if with_image else None)


def _catalogue(paths: AppPaths) -> ReasonCatalog | None:
    """The NG reason catalogue; when it is missing the station still inspects (texts show the code) and
    the problem is logged - ``aikensa parts check`` fails on it."""
    try:
        return load_reasons(paths.reasons_file)
    except (FileNotFoundError, ValueError) as exc:
        log.error("reason catalogue not loaded: %s", exc)
        return None
