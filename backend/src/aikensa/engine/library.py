"""Part library (``data/parts/**.yaml``, this PC's parts, + ``config/builtin_parts``, the parts that come
with the program: the 日常点検 gauge) and the inspection service that runs recipes."""

from __future__ import annotations

import copy
import logging
import os
import shutil
import threading
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from aikensa.core.paths import AppPaths
from aikensa.domain.reasons import ReasonCatalog, load_reasons
from aikensa.domain.recipe import PartFile, Recipe, load_part_file
from aikensa.engine import thumbnails
from aikensa.engine.annotate import annotate
from aikensa.engine.inference_settings import apply_local
from aikensa.engine.part_settings import (
    apply_geometry,
    apply_operator,
    apply_pitch,
    apply_regions,
    geometry_key,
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
    status: str = "released"  # draft = a new part being set up (not on 品番選択, not inspected)
    builtin: bool = False  # comes with the program (config/builtin_parts): never edited or deleted here

    def to_json(self) -> dict[str, Any]:
        out = self.__dict__.copy()
        out["display_number"] = display_number(self.part_number, self.id.partition("/")[0])
        out["vehicle_code"] = vehicle_code(self.vehicle)
        return out


class PartLibrary:
    """Every ``*.yaml`` under ``data/parts`` (README.md and files starting with ``_`` are ignored), and under
    ``builtin`` (``config/builtin_parts``: parts that come with the program, marked ``builtin``; one of them
    wins over a file of the same name in ``data/parts``). File stems must be unique; a recipe id is ``<stem>``
    or ``<stem>/<variant>``."""

    def __init__(
        self,
        root: Path,
        reasons: ReasonCatalog | None = None,
        reasons_file: Path | None = None,
        builtin: Path | None = None,
    ) -> None:
        """``reasons_file``: load the catalogue from it, and again whenever the file changes (an import can
        add codes while the station runs)."""
        self.root = root
        self.builtin = builtin
        self._reasons = reasons
        self._reasons_file = reasons_file
        self._reasons_stamp: float | None = None
        # parsed part files by path, reused while the file is unchanged (modified time + size)
        self._parsed: dict[Path, tuple[tuple[int, int], PartFile]] = {}
        self._parsed_lock = threading.Lock()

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

    @classmethod
    def of(cls, paths: AppPaths, reasons: ReasonCatalog | None = None) -> PartLibrary:
        """This PC's parts and the program's built-in parts."""
        return cls(paths.parts_dir, reasons, builtin=paths.builtin_parts_dir)

    def files(self) -> dict[str, PartFile]:
        out: dict[str, PartFile] = {}
        for root, builtin in ((self.builtin, True), (self.root, False)):
            if root is None or not root.is_dir():
                continue
            for p in sorted(root.rglob("*.yaml")):
                if p.name.startswith("_"):
                    continue
                if p.stem in out:
                    if out[p.stem].builtin and not builtin:
                        continue  # the program's version wins (an old copy, see retire_shadowed_parts)
                    raise ValueError(f"duplicate part file name '{p.stem}': {out[p.stem].path} and {p}")
                out[p.stem] = self._load(p, builtin)
        return out

    def rel(self, pf: PartFile) -> str:
        """The part file's path under its folder (data/parts or config/builtin_parts)."""
        if pf.path is None:
            return pf.file_id
        root = self.builtin if pf.builtin and self.builtin is not None else self.root
        return pf.path.relative_to(root).as_posix()

    def _load(self, p: Path, builtin: bool = False) -> PartFile:
        """A part file, parsed again only when it changed (YAML parsing was most of the time of every call).
        Each caller gets its own copy of the data."""
        st = p.stat()
        stamp = (st.st_mtime_ns, st.st_size)
        with self._parsed_lock:
            hit = self._parsed.get(p)
        if hit is None or hit[0] != stamp:
            hit = (stamp, load_part_file(p))
            with self._parsed_lock:
                self._parsed[p] = hit
        pf = hit[1]
        return PartFile(raw=copy.deepcopy(pf.raw), file_id=pf.file_id, path=pf.path, builtin=builtin)

    def recipe(self, recipe_id: str) -> Recipe:
        file_id, _, variant = recipe_id.partition("/")
        files = self.files()
        if file_id not in files:
            raise KeyError(f"part '{file_id}' not found under {self.root}")
        return files[file_id].resolve(variant or None)

    def infos(self, only: Collection[str] | None = None) -> list[RecipeInfo]:
        """Every recipe of this PC, or those of ``only`` (recipe ids) it has."""
        out = []
        for fid, pf in self.files().items():
            for rid in pf.recipe_ids():
                if only is not None and rid not in only:
                    continue
                rel = self.rel(pf)
                pic, pic_src = thumbnails.find(pf, rid.partition("/")[2] or None)
                pic_info = {"thumbnail": thumbnails.version(pic), "thumbnail_source": pic_src}
                try:
                    r = pf.resolve(rid.partition("/")[2] or None)
                    c = compile_recipe(r, self.reasons)
                    out.append(RecipeInfo(
                        rid, rel, r.part_number, {"ja": r.name.ja, "en": r.name.en, "id": r.name.id},
                        r.customer, r.vehicle,
                        True, None, c.model_names, r.image.calibration_profile, **pic_info, side=r.side,
                        kind=r.kind, image_size=part_image_size(r), status=r.status, builtin=pf.builtin,
                    ))  # fmt: skip
                except Exception as exc:
                    raw = pf.raw
                    out.append(RecipeInfo(
                        rid, rel, str(raw.get("part_number", fid)), {"ja": fid, "en": None},
                        raw.get("customer"), raw.get("vehicle"), False, str(exc), [],
                        "default", **pic_info,
                        kind=str(raw.get("kind") or "part"), status=str(raw.get("status") or "released"),
                        builtin=pf.builtin,
                    ))  # fmt: skip
        return out


def adopt_legacy_parts(paths: AppPaths) -> int:
    """Part files used to ship in git (``config/parts``). The first time this PC runs with ``data/parts``, the
    files still in ``config/parts`` (e.g. imported from a package, so not in git) are copied there once. Once
    ``data/parts`` exists nothing is copied again: an empty folder means "no parts", not "copy them again".
    Returns the number of files copied."""
    dest, src = paths.parts_dir, paths.legacy_parts_dir
    if dest.exists() or not src.is_dir() or not any(src.rglob("*.yaml")):
        return 0
    tmp = dest.with_name(dest.name + ".adopting")
    if tmp.exists():
        shutil.rmtree(tmp)
    n = 0
    for f in sorted(src.rglob("*")):
        if f.is_file() and f.name.lower() != "readme.md":
            out = tmp / f.relative_to(src)
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, out)
            n += 1
    tmp.rename(dest)  # all or nothing
    log.warning("part files moved to %s: %d file(s) copied from %s (no longer read)", dest, n, src)
    return n


def retire_shadowed_parts(paths: AppPaths) -> list[str]:
    """A part file in ``data/parts`` with the name of a built-in part (the 日常点検 gauge, imported before
    it came with the program) is moved into ``data/part_history/<file>/replaced-by-program/``, so the
    program's version is the only one. This PC's values (crop, windows, mm/px) are in its settings and
    stay. Returns the names."""
    src = paths.builtin_parts_dir
    if not src.is_dir() or not paths.parts_dir.is_dir():
        return []
    names = {p.stem for p in src.rglob("*.yaml") if not p.name.startswith("_")}
    out = []
    for p in sorted(paths.parts_dir.rglob("*.yaml")):
        if p.stem in names and not p.name.startswith("_"):
            hist = paths.part_history_dir / p.stem / "replaced-by-program"
            hist.mkdir(parents=True, exist_ok=True)
            os.replace(p, hist / f"{datetime.now():%Y%m%d-%H%M%S-%f}.yaml")
            out.append(p.stem)
            log.warning("%s: the part comes with the program now; this PC's copy moved to %s", p.stem, hist)
    return out


class Inspector:
    """Compiles recipes (cached until the part file changes) and runs them with the station's backend."""

    def __init__(self, paths: AppPaths, device: str = "cpu", half: bool = False,
                 backend: InferenceBackend | None = None, station: str | None = None) -> None:  # fmt: skip
        self.paths = paths
        self.station = station  # machine-local part settings (crop rectangles) are per station
        adopt_legacy_parts(paths)
        retire_shadowed_parts(paths)
        self.library = PartLibrary(
            paths.parts_dir, reasons_file=paths.reasons_file, builtin=paths.builtin_parts_dir
        )
        self.registry = ModelRegistry(paths.models_dir)
        self.device = device
        self.half = half
        self._backend = backend
        self.on_out_of_memory: Callable[[], bool] | None = None  # frees GPU memory (the local AI assistant)
        self.on_classes_named: Callable[[PartFile], None] | None = None  # gets the part as it was
        self.line_width = 1.0  # result image lines (this PC's Settings → 検査画面 value, set by the runtime)
        self._cache: dict[str, tuple[tuple[float, float, float], CompiledRecipe]] = {}
        self._lock = threading.Lock()

    def name_classes(self, files: Iterable[str] | None = None, as_linked: bool = False) -> list[str]:
        """Part files that name detector classes by id get the names (class_names.py): called at the start,
        before a model is linked, after an import and when an older file is put back. ``as_linked``: the ids
        are known to mean the models linked now."""
        from aikensa.engine.class_names import name_classes

        named = self.on_classes_named
        return name_classes(self.paths, self.library, self.registry, files, named, as_linked)

    def part_came_back(self, file_id: str) -> None:
        """An older part file is in its place again (元に戻す, 削除した品番): it may name classes by id, or a
        shared model slot whose model does not have its classes any more."""
        from aikensa.engine.own_slot import repair

        self.name_classes([file_id])
        repair(self, files=[file_id])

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
                self._backend.on_out_of_memory = lambda: bool(
                    self.on_out_of_memory and self.on_out_of_memory()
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
        return self.localize(r, recipe_id) if local else r

    def localize(self, r: Recipe, recipe_id: str) -> Recipe:
        """``r`` (e.g. an edited, unsaved recipe) with this station's values, as ``recipe`` adds them."""
        regions = load_regions(self.paths, self.station, recipe_id.partition("/")[0])
        key = variant_key(recipe_id)
        gk = geometry_key(r, recipe_id)  # 日常点検: one crop for every position
        r = apply_geometry(
            r,
            regions.scale.get(gk),
            regions.image_rect.get(gk),
            regions.image_quad.get(gk),
            regions.rotation.get(gk),
        )
        r = apply_regions(r, regions.regions.get(key, {}))
        r = apply_pitch(r, regions.pitch.get(key, {}))
        r = apply_operator(r, dict(regions.operator))
        if regions.steps:
            r = apply_local(r, regions.steps)
        if regions.result_hold_s is not None:
            r = r.model_copy(
                update={"operator": r.operator.model_copy(update={"result_hold_s": regions.result_hold_s})}
            )
        return r

    def models_for(self, c: CompiledRecipe) -> dict[str, ModelHandle]:
        return {n: self.registry.handle(n, c.recipe.models[n]) for n in c.model_names}

    def release_models(self, recipe_ids: Iterable[str]) -> int:
        """Unload every model these recipes do not use (returns how many)."""
        release = getattr(self._backend, "release", None)  # no models loaded yet / a fake backend
        if release is None:
            return 0
        keep: set[str] = set()
        for rid in recipe_ids:
            try:
                keep |= {h.sha256 for h in self.models_for(self.compiled(rid)).values()}
            except Exception as exc:  # a part without its models keeps nothing
                log.debug("models of %s: %s", rid, exc)
        return int(release(keep))

    def trial(
        self, recipe: Recipe, part_image: np.ndarray, until: str | None = None
    ) -> tuple[CompiledRecipe, InspectionResult]:
        """Run a (possibly edited, unsaved) recipe on a part image, optionally only up to one step. A sandbox
        (nothing stored): a model not linked on this PC yet (a slot just added) only fails the steps using it
        ("model … is not loaded"), the rest still runs. Production (``inspect``) refuses the part instead."""
        c = compile_recipe(recipe, self.library.reasons)
        models = {}
        for n in c.model_names:
            try:
                models[n] = self.registry.handle(n, c.recipe.models[n])
            except (KeyError, FileNotFoundError):
                log.info("trial of %s: model '%s' is not linked on this PC", recipe.id, n)
        return c, run(c, part_image, self.backend if models else self._backend, models, until=until)

    def inspect(
        self, recipe_id: str, part_image: np.ndarray, with_image: bool = True
    ) -> tuple[InspectionResult, np.ndarray | None]:
        c = self.compiled(recipe_id)
        models = self.models_for(c)
        res = run(c, part_image, self.backend if models else self._backend, models)
        return res, (annotate(c, res, part_image, self.line_width) if with_image else None)


def _load_catalogue(path: Path) -> ReasonCatalog | None:
    """The NG reason catalogue; when it is missing the station still inspects (texts show the code) and
    the problem is logged - ``aikensa parts check`` fails on it."""
    try:
        return load_reasons(path)
    except (FileNotFoundError, ValueError) as exc:
        log.error("reason catalogue not loaded: %s", exc)
        return None
