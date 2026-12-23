"""Part packages: one .zip that moves parts, with everything they need, to another machine.

```
aikensa-parts-<station>-<YYYYMMDD-HHMM>.zip
  manifest.yaml                          what is inside + SHA-256 of every other file
  parts/<CUSTOMER>/<VEHICLE>/<PART>.yaml part files, with their pictures next to them
  models/<sha12>-<name>.pt               every checkpoint the parts' model aliases point to
  sounds/<name>.wav                      sounds the parts choose (operator:)
  settings/parts/<PART>.yaml             the exporting station's crops / tolerances / prompts (optional)
```
The manifest also carries the model aliases (alias -> SHA-256), the NG reason texts the parts use and,
when this PC has one, the model repository (where the released models are + whose releases to trust; never an
access key). A package without ``models/`` is small: the new PC gets its models from that
repository (``model_updates``).

**Import** never deletes anything and never changes what it was not asked to:

* a part that is new is added; one that differs is replaced only with ``overwrite``;
* checkpoints are added to the model store (by SHA-256: nothing is ever overwritten) and the aliases point to
  them; the previous target stays in the alias history (rollback on the Models page);
* missing NG reason codes are added to ``config/reasons.yaml`` and missing sounds to ``config/sounds/``; a
  code or sound that exists with other content keeps this machine's version (reported);
* station settings are written only with ``settings`` (crops depend on this machine's calibration); for a
  part that comes with the program (日常点検 gauge) ``settings`` takes only its gauge values (crop, rotation,
  mm/px, windows, tolerances: ``part_settings.GAUGE_FIELDS``) and this PC's AI values stay;
* without ``crop`` a part that is replaced keeps this machine's crop (part image rectangle and rotation of
  every variant it had);
* every replaced file is copied first to ``data/backups/import-<time>/``.

Not in a package: calibration, camera assignment, PLC timing, MySQL (they belong to one machine).
"""

from __future__ import annotations

import hashlib
import shutil
import zipfile
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from aikensa import __version__
from aikensa.calibration.store import CalibrationStore
from aikensa.core.files import replace_file
from aikensa.core.paths import AppPaths
from aikensa.domain.calibration import PartAdjust
from aikensa.domain.reasons import ReasonCatalog, ReasonDef, load_reasons
from aikensa.domain.recipe import ImageSource, PartFile, Recipe, load_part_file
from aikensa.domain.sounds import sound_path
from aikensa.engine import thumbnails
from aikensa.engine.class_names import Origin, came_from, name_classes, other_model
from aikensa.engine.library import Inspector, PartLibrary
from aikensa.engine.own_slot import repair
from aikensa.engine.part_settings import (
    PartRegions,
    gauge_values,
    load_regions,
    regions_path,
    save_regions,
    with_gauge_values,
)
from aikensa.engine.runner import compile_recipe
from aikensa.inference.registry import ModelRegistry, sha256_file
from aikensa.model_updates import settings as repo_settings
from aikensa.model_updates.settings import Connection

FORMAT = "aikensa-parts"
MANIFEST = "manifest.yaml"
MAX_FILES = 5000
MAX_TOTAL = 16 * 1024**3  # uncompressed bytes
_STORED = {".pt", ".jpg", ".jpeg", ".png", ".webp", ".zip"}  # already compressed


class PackageError(ValueError):
    """The package is unreadable, unsafe or inconsistent."""


# ------------------------------------------------------------------------------------------------
# Manifest
# ------------------------------------------------------------------------------------------------
class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ManifestModel(_M):
    sha256: str
    file: str = Field(description="Path in the package")
    name: str = Field(description="Original checkpoint file name")
    size: int
    source: str | None = None


class ManifestPart(_M):
    file_id: str
    path: str = Field(description="Part file in the package (parts/...)")
    recipes: list[str]
    pictures: list[str] = []
    aliases: list[str] = Field([], description="Model aliases the part uses")
    reasons: list[str] = []
    sounds: list[str] = []
    settings: str | None = Field(None, description="Station settings file in the package, if exported")
    offsets: dict[str, str] = Field(
        {}, description="Recipe id -> its camera offset (手動補正, 品番毎) in the package, if exported"
    )


class ManifestReason(_M):
    ja: str
    en: str


class Manifest(_M):
    format: Literal["aikensa-parts"] = FORMAT
    # 2: has a model with classes switched off (a copy); programs from before 2026-12-23 would still find them
    schema_: Literal[1, 2] = Field(1, alias="schema")
    created_at: str
    app_version: str
    station: str | None = Field(None, description="Station the package was exported from")
    parts: list[ManifestPart]
    models: list[ManifestModel] = []
    aliases: dict[str, str] = Field({}, description="alias -> SHA-256 of the checkpoint")
    reasons: dict[str, ManifestReason] = {}
    sounds: dict[str, str] = Field({}, description="sound name -> path in the package")
    files: dict[str, str] = Field({}, description="path in the package -> SHA-256 (every file)")
    model_repo: Connection | None = Field(None, description="Where the released models are (no key in it)")
    warnings: list[str] = []

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


# ------------------------------------------------------------------------------------------------
# Export
# ------------------------------------------------------------------------------------------------
@dataclass
class ExportPlan:
    manifest: Manifest
    entries: dict[str, Path] = field(default_factory=dict)  # path in the package -> file on this machine

    @property
    def total_bytes(self) -> int:
        return sum(p.stat().st_size for p in self.entries.values())


def _offset(store: CalibrationStore | None, recipe_id: str, profile: str) -> PartAdjust | None:
    """A recipe's own camera offset (手動補正, 品番毎) that is in use on this PC. It is relative to the canvas
    (the printed template board), so it is a useful start on another PC with the same arrangement; the lens
    calibration and the homography belong to the cameras of one PC and never travel."""
    pa = store.load_part_adjust(recipe_id) if store else None
    if pa is None or pa.profile != profile or all(a.is_identity for a in pa.cameras.values()):
        return None
    return pa


def _recipes(pf: PartFile) -> tuple[list[Recipe], list[str]]:
    out, problems = [], []
    for rid in pf.recipe_ids():
        try:
            out.append(pf.resolve(rid.partition("/")[2] or None))
        except Exception as exc:
            problems.append(f"{rid}: {exc}")
    return out, problems


def _sounds_of(r: Recipe) -> list[str]:
    op = r.operator
    names = [op.sounds.ok, op.sounds.ng] + [p.sound for p in (op.bundle, op.pack) if p is not None]
    return [n for n in names if n]


def plan_export(
    paths: AppPaths,
    station: str | None,
    file_ids: list[str] | None = None,
    *,
    models: bool = True,
    settings: bool = True,
    repo: bool = True,
) -> ExportPlan:
    """What a package of these part files (None = all) would contain; nothing is written."""
    try:
        catalog: ReasonCatalog | None = load_reasons(paths.reasons_file)
    except (FileNotFoundError, ValueError):
        catalog = None
    lib = PartLibrary.of(paths, catalog)
    files = lib.files()
    wanted = file_ids if file_ids else list(files)
    unknown = [f for f in wanted if f not in files]
    if unknown:
        raise KeyError(f"unknown part files: {', '.join(unknown)}")
    if not wanted:
        raise ValueError("no part files to export")
    reg = ModelRegistry(paths.models_dir)
    m = Manifest(
        created_at=datetime.now().isoformat(timespec="seconds"),
        app_version=__version__,
        station=station,
        parts=[],
        model_repo=repo_settings.load(paths).connection() if repo else None,
    )
    plan = ExportPlan(m)
    for fid in wanted:
        pf = files[fid]
        assert pf.path is not None
        rel = lib.rel(pf)
        part = ManifestPart(file_id=fid, path=f"parts/{rel}", recipes=pf.recipe_ids())
        plan.entries[part.path] = pf.path
        folder = PurePosixPath(part.path).parent
        for pic in thumbnails.all_pictures(pf):
            zp = f"{folder}/{pic.name}"
            plan.entries[zp] = pic
            part.pictures.append(zp)
        recipes, problems = _recipes(pf)
        m.warnings += [f"{fid}: {p}" for p in problems]
        for r in recipes:
            for slot, ref in r.models.items():
                if ref.alias is None:
                    m.warnings.append(f"{r.id}: model '{slot}' is a file path, not an alias: copy it by hand")
                    continue
                if ref.alias not in part.aliases:
                    part.aliases.append(ref.alias)
            for rule in r.verdict:
                if rule.reason not in part.reasons:
                    part.reasons.append(rule.reason)
            for s in _sounds_of(r):
                if s not in part.sounds:
                    part.sounds.append(s)
        if models:
            for alias in part.aliases:
                if alias in m.aliases:
                    continue
                try:
                    e = reg.resolve_alias(alias)
                except KeyError:
                    m.warnings.append(
                        f"{fid}: model alias '{alias}' is not set on this machine (not exported)"
                    )
                    continue
                src = paths.models_dir / e.file
                if not src.is_file():
                    m.warnings.append(f"{fid}: checkpoint of '{alias}' is missing from the store")
                    continue
                m.aliases[alias] = e.sha256
                if all(x.sha256 != e.sha256 for x in m.models):
                    zp = f"models/{Path(e.file).name}"
                    name = Path(e.file).name.split("-", 1)[-1]
                    m.models.append(ManifestModel(
                        sha256=e.sha256, file=zp, name=name, size=src.stat().st_size, source=e.source,
                    ))  # fmt: skip
                    plan.entries[zp] = src
                    if _switched_off(reg, e.sha256):
                        m.schema_ = 2
        for code in part.reasons:
            d = catalog.reasons.get(code) if catalog else None
            if d is not None and not d.builtin:
                m.reasons[code] = ManifestReason(ja=d.ja, en=d.en)
        for s in part.sounds:
            sp = sound_path(paths.sounds_dir, s)
            if sp is None:
                m.warnings.append(f"{fid}: sound '{s}' is missing on this machine")
            elif s not in m.sounds:
                m.sounds[s] = f"sounds/{s}"
                plan.entries[f"sounds/{s}"] = sp
        if settings and station:
            sp = regions_path(paths, station, fid)
            if sp.is_file():
                part.settings = f"settings/parts/{fid}.yaml"
                plan.entries[part.settings] = sp
            store = CalibrationStore.for_station(paths.calibration_dir, station)
            for r in recipes:
                if _offset(store, r.id, r.image.calibration_profile) is not None:
                    src = store.part_adjust_path(r.id)
                    part.offsets[r.id] = f"offsets/{src.name}"
                    plan.entries[part.offsets[r.id]] = src
        m.parts.append(part)
    return plan


def values_only(plan: ExportPlan, file_id: str, settings: Path) -> ExportPlan:
    """A package of a part that comes with the program (日常点検 gauge) for the asset manager: this PC's
    gauge values (``settings``: a PC settings file with only ``GAUGE_FIELDS``) and the camera offsets of the
    part. Its part file and pictures come with the program and are never in it, nor are reasons or sounds."""
    m = plan.manifest
    mp = next(p for p in m.parts if p.file_id == file_id)
    for zp in [mp.path, *mp.pictures, *(m.sounds.values() if len(m.parts) == 1 else ())]:
        plan.entries.pop(zp, None)
    mp.pictures, mp.reasons, mp.sounds = [], [], []
    if len(m.parts) == 1:
        m.reasons, m.sounds = {}, {}
    mp.settings = f"settings/parts/{file_id}.yaml"
    plan.entries[mp.settings] = settings
    return plan


def _sha(p: Path) -> str:
    if p.suffix == ".pt":
        return sha256_file(p)  # cached by size / mtime
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write_package(plan: ExportPlan, dest: Path) -> Manifest:
    """Write the package (to a temporary name first; ``dest`` appears only when complete)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    files: dict[str, str] = {}
    try:
        with zipfile.ZipFile(tmp, "w", allowZip64=True) as z:
            for zp, src in plan.entries.items():
                files[zp] = _sha(src)
                kind = zipfile.ZIP_STORED if src.suffix.lower() in _STORED else zipfile.ZIP_DEFLATED
                z.write(src, zp, compress_type=kind)
            manifest = plan.manifest.model_copy(update={"files": files})
            raw = manifest.model_dump(mode="json", by_alias=True)
            if raw["model_repo"] is None:
                del raw["model_repo"]  # an older AIKENSA refuses fields it does not know
            for p in raw["parts"]:
                if not p["offsets"]:
                    del p["offsets"]
            body = yaml.safe_dump(raw, allow_unicode=True, sort_keys=False)
            z.writestr(MANIFEST, body, compress_type=zipfile.ZIP_DEFLATED)
        replace_file(tmp, dest)
    finally:
        tmp.unlink(missing_ok=True)
    return manifest


def default_name(station: str | None) -> str:
    return f"aikensa-parts-{station or 'all'}-{datetime.now():%Y%m%d-%H%M}.zip"


# ------------------------------------------------------------------------------------------------
# Reading a package
# ------------------------------------------------------------------------------------------------
@dataclass
class Package:
    """An extracted and verified package (every file matched its SHA-256)."""

    root: Path
    manifest: Manifest

    def path(self, zp: str) -> Path:
        return self.root / zp


def _safe(name: str) -> bool:
    p = PurePosixPath(name)
    return (
        bool(name)
        and "\\" not in name
        and ":" not in name
        and not p.is_absolute()
        and ".." not in p.parts
        and p.parts[0] in {"parts", "models", "sounds", "settings", "offsets", MANIFEST}
    )


def open_package(zip_path: Path, folder: Path) -> Package:
    """Check and extract a package into ``folder`` (created; must be empty)."""
    try:
        z = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as exc:
        raise PackageError(f"not a zip file: {exc}") from None
    with z:
        infos = [i for i in z.infolist() if not i.is_dir()]
        if len(infos) > MAX_FILES:
            raise PackageError(f"too many files ({len(infos)})")
        if sum(i.file_size for i in infos) > MAX_TOTAL:
            raise PackageError("package too large")
        names = {i.filename for i in infos}
        if MANIFEST not in names:
            raise PackageError("not an AIKENSA part package (manifest.yaml missing)")
        try:
            raw = yaml.safe_load(z.read(MANIFEST).decode("utf-8")) or {}
            if raw.get("format") != FORMAT:
                raise PackageError("not an AIKENSA part package")
            manifest = Manifest.model_validate(raw)
        except PackageError:
            raise
        except Exception as exc:
            raise PackageError(f"manifest.yaml: {exc}") from None
        bad = sorted(n for n in names if not _safe(n))
        if bad:
            raise PackageError(f"unsafe paths in the package: {', '.join(bad[:5])}")
        extra = sorted(names - set(manifest.files) - {MANIFEST})
        missing = sorted(set(manifest.files) - names)
        if extra or missing:
            raise PackageError(
                f"package does not match its manifest (extra {extra[:3]}, missing {missing[:3]})"
            )
        folder.mkdir(parents=True, exist_ok=True)
        for info in infos:
            if info.filename == MANIFEST:
                continue
            dest = folder / info.filename
            dest.parent.mkdir(parents=True, exist_ok=True)
            h = hashlib.sha256()
            with z.open(info) as src, dest.open("wb") as out:
                for chunk in iter(lambda: src.read(1 << 20), b""):
                    h.update(chunk)
                    out.write(chunk)
            if h.hexdigest() != manifest.files[info.filename]:
                raise PackageError(f"{info.filename} is damaged (SHA-256 does not match)")
    return Package(folder, manifest)


# ------------------------------------------------------------------------------------------------
# Import: plan, then apply
# ------------------------------------------------------------------------------------------------
Status = Literal["new", "same", "changed"]


class PartPlan(_M):
    file_id: str
    target: str = Field(description="Where the part file goes, relative to the parts folder (data/parts)")
    recipes: list[str]
    status: Status
    changed_files: list[str] = Field([], description="Files that differ from this machine's")
    valid: bool
    error: str | None = None
    models_missing: list[str] = Field([], description="Aliases neither in the package nor on this machine")
    settings: Status | None = Field(None, description="Station settings in the package vs this station")
    offsets: Status | None = Field(
        None, description="Camera offsets in the package vs this station (changed = at least one differs)"
    )
    not_enabled: list[str] = Field([], description="Recipes this station does not inspect (parts.enabled)")
    builtin: bool = Field(
        False, description="The part comes with the program: its file is never imported, only its models"
    )
    crop: Status | None = Field(
        None,
        description="Crop of the package vs this machine's (None = a new part: it takes the package's); "
        "a part that comes with the program: its crop values in the package's PC settings vs this PC's",
    )


class ModelPlan(_M):
    sha256: str
    name: str
    size: int
    present: bool


class AliasPlan(_M):
    alias: str
    sha256: str
    status: Status
    current: str | None = None


class NamedPlan(_M):
    name: str
    status: Literal["new", "same", "different"]


class ImportPlan(_M):
    created_at: str
    station: str | None
    app_version: str
    parts: list[PartPlan]
    models: list[ModelPlan]
    aliases: list[AliasPlan]
    reasons: list[NamedPlan]
    sounds: list[NamedPlan]
    warnings: list[str]
    model_repo: str | None = Field(None, description="Model repository in the package")
    model_repo_status: Status | None = Field(None, description="... compared with this PC's")


def _same_file(a: Path, b: Path) -> bool:
    return a.is_file() and b.is_file() and a.read_bytes() == b.read_bytes()


def _status(new: bool, changed: bool) -> Status:
    return "new" if new else ("changed" if changed else "same")


def _check_part(src: Path, p: ManifestPart, catalog: ReasonCatalog | None) -> str | None:
    """Why the package's part file cannot be used (None = it can)."""
    try:
        pf = load_part_file(src, p.file_id)
        if pf.recipe_ids() != p.recipes:
            raise ValueError("recipes in the part file do not match the manifest")
        recipes, problems = _recipes(pf)
        if problems:
            raise ValueError(problems[0])
        for r in recipes:
            compile_recipe(r, catalog)
    except Exception as exc:
        return str(exc)
    return None


def _read_offset(pkg: Package, p: ManifestPart, recipe_id: str) -> PartAdjust:
    try:
        raw = yaml.safe_load(pkg.path(p.offsets[recipe_id]).read_text(encoding="utf-8"))
        pa = PartAdjust.model_validate(raw)
        if pa.recipe_id != recipe_id or recipe_id not in p.recipes:
            raise ValueError("it belongs to another part")
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise PackageError(f"the camera offset of {recipe_id} cannot be read: {exc}") from None
    return pa


def _read_settings(pkg: Package, zp: str) -> PartRegions:
    try:
        raw: Any = yaml.safe_load(pkg.path(zp).read_text(encoding="utf-8")) or {}
        return PartRegions.model_validate(raw)
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise PackageError(f"the PC settings in the package cannot be read: {exc}") from None


def _same_offset(a: PartAdjust, b: PartAdjust | None) -> bool:
    return b is not None and (a.profile, a.cameras) == (b.profile, b.cameras)


def plan_import(
    paths: AppPaths, station: str | None, pkg: Package, enabled: Callable[[str], bool] | None = None
) -> ImportPlan:
    m = pkg.manifest
    try:
        catalog: ReasonCatalog | None = load_reasons(paths.reasons_file)
    except (FileNotFoundError, ValueError):
        catalog = None
    lib = PartLibrary.of(paths, catalog)
    try:
        here = lib.files()
    except ValueError as exc:
        raise PackageError(f"the part library on this machine has a problem: {exc}") from None
    reg = ModelRegistry(paths.models_dir)
    aliases_here = reg.aliases()
    shas_here = {e.sha256 for e in reg.entries()}
    merged = dict(catalog.reasons) if catalog else {}
    for code, d in m.reasons.items():
        merged.setdefault(code, ReasonDef(ja=d.ja, en=d.en))
    check_catalog = ReasonCatalog(reasons=merged) if merged else None

    store = CalibrationStore.for_station(paths.calibration_dir, station) if station else None

    parts: list[PartPlan] = []
    for p in m.parts:
        src = pkg.path(p.path)
        cur = here.get(p.file_id)
        builtin = cur is not None and cur.builtin  # the program's version is used; models / aliases come
        target = lib.rel(cur) if cur is not None else p.path.removeprefix("parts/")
        target_dir = (paths.parts_dir / target).parent
        changed: list[str] = []
        if cur is not None and not builtin:
            if not _same_file(src, paths.parts_dir / target):
                changed.append(Path(target).name)
            for zp in p.pictures:
                name = PurePosixPath(zp).name
                if not _same_file(pkg.path(zp), target_dir / name):
                    changed.append(name)
        error = None if builtin else _check_part(src, p, check_catalog)
        crop: Status | None = None
        if cur is not None and not builtin and error is None:
            theirs = _crops(load_part_file(src, p.file_id))
            mine = _crops(cur)
            crop = _status(False, any(theirs.get(r) != c for r, c in mine.items() if r in theirs))
        settings: Status | None = None
        if p.settings and station:
            dest = regions_path(paths, station, p.file_id)
            here_settings = dest.is_file()
            if builtin:  # only its crop values are taken: compared alone
                theirs_crop = gauge_values(_read_settings(pkg, p.settings))
                differs = theirs_crop != gauge_values(load_regions(paths, station, p.file_id))
                crop = _status(False, differs)
                settings = _status(not here_settings, differs)
            else:
                settings = _status(
                    not here_settings, here_settings and not _same_file(pkg.path(p.settings), dest)
                )
        offsets: Status | None = None
        if p.offsets and store:
            states = []
            for rid in p.offsets:
                theirs, mine_ = _read_offset(pkg, p, rid), store.load_part_adjust(rid)
                fresh = mine_ is None or not mine_.cameras
                states.append(_status(fresh, not fresh and not _same_offset(theirs, mine_)))
            offsets = next((s for s in ("changed", "new") if s in states), "same")  # type: ignore[assignment]
        parts.append(PartPlan(
            file_id=p.file_id, target=target, recipes=p.recipes, status=_status(cur is None, bool(changed)),
            builtin=builtin, crop=crop,
            changed_files=changed, valid=error is None, error=error,
            models_missing=[a for a in p.aliases if a not in m.aliases and a not in aliases_here],
            settings=settings, offsets=offsets,
            not_enabled=[r for r in p.recipes if enabled is not None and not enabled(r)],
        ))  # fmt: skip

    def named(have: Callable[[str], Path | None], items: dict[str, str]) -> list[NamedPlan]:
        out = []
        for name, zp in items.items():
            h = have(name)
            st = "new" if h is None else ("same" if _same_file(pkg.path(zp), h) else "different")
            out.append(NamedPlan(name=name, status=st))  # type: ignore[arg-type]
        return out

    reasons = []
    for code, d in m.reasons.items():
        old = catalog.reasons.get(code) if catalog else None
        st = "new" if old is None else ("same" if (old.ja, old.en) == (d.ja, d.en) else "different")
        reasons.append(NamedPlan(name=code, status=st))  # type: ignore[arg-type]
    mine = repo_settings.load(paths).connection()
    return ImportPlan(
        model_repo=m.model_repo.source if m.model_repo else None,
        model_repo_status=_status(mine is None, _other_repo(m.model_repo, mine)) if m.model_repo else None,
        created_at=m.created_at,
        station=m.station,
        app_version=m.app_version,
        parts=parts,
        models=[
            ModelPlan(sha256=x.sha256, name=x.name, size=x.size, present=x.sha256 in shas_here)
            for x in m.models
        ],
        aliases=[
            AliasPlan(
                alias=a,
                sha256=s,
                status=_status(a not in aliases_here, aliases_here.get(a, s) != s),
                current=aliases_here.get(a),
            )
            for a, s in m.aliases.items()
        ],
        reasons=reasons,
        sounds=named(lambda n: sound_path(paths.sounds_dir, n), m.sounds),
        warnings=list(m.warnings),
    )


def _other_repo(theirs: Connection, mine: Connection | None) -> bool:
    return mine is None or mine.source != theirs.source or not set(theirs.publishers) <= set(mine.publishers)


class ImportChoice(_M):
    parts: list[str] | None = Field(None, description="Part files to import (None = all)")
    overwrite: bool = Field(False, description="Replace parts that differ from this machine's")
    settings: bool = Field(False, description="Also write the exported station settings for this station")
    offsets: bool = Field(False, description="Also take the parts' camera offsets (手動補正, 品番毎)")
    crop: bool = Field(True, description="Take the package's crop (false = a replaced part keeps this PC's)")
    model_repo: bool = Field(False, description="Use the package's model repository on this PC")


class ImportResult(_M):
    imported: list[str] = []
    skipped: dict[str, str] = Field({}, description="part file -> why it was not imported")
    models_added: list[str] = []
    aliases_set: list[str] = []
    reasons_added: list[str] = []
    sounds_added: list[str] = []
    settings_written: list[str] = []
    offsets_written: list[str] = Field([], description="Recipes whose camera offset was taken")
    crops_kept: list[str] = Field([], description="Part files that kept this PC's crop")
    model_repo: str | None = Field(None, description="Model repository this PC uses now (set by the import)")
    models_online: list[str] = Field([], description="Model slots waiting for the model repository")
    backup: str | None = Field(None, description="Folder with the files that were replaced")


def _switched_off(reg: ModelRegistry, sha256: str) -> bool:
    try:
        return any(now is None for _, now in reg.class_names(sha256).values())
    except Exception:  # a checkpoint this PC cannot read: told where it is used
        return False


class _Backup:
    def __init__(self, paths: AppPaths) -> None:
        self.home = paths.home
        self.dir = paths.data_dir / "backups" / f"import-{datetime.now():%Y%m%d-%H%M%S}"
        self.used = False

    def keep(self, p: Path) -> None:
        if not p.is_file():
            return
        try:
            rel = p.resolve().relative_to(self.home.resolve())
        except ValueError:  # data_dir outside the install folder
            rel = Path("outside") / p.name
        dest = self.dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dest)
        self.used = True


def _crops(pf: PartFile) -> dict[str, ImageSource]:
    """recipe id -> its crop (camera set, rectangle / warp and rotation), as the inspection uses it."""
    out = {}
    for rid in pf.recipe_ids():
        try:
            out[rid] = pf.resolve(rid.partition("/")[2] or None).image
        except Exception:
            continue
    return out


def _keep_crops(dest: Path, file_id: str, keep: dict[str, ImageSource]) -> bool:
    """Write this machine's crops back into the imported part file (only those lines change). False = the
    package's crop stays (a variant cut another way, e.g. legacy warp: changed only by hand)."""
    from aikensa.engine import part_edit

    data = dest.read_bytes()
    text = data.decode("utf-8")

    def parsed(t: str) -> PartFile:
        return PartFile(raw=yaml.safe_load(t), file_id=file_id, path=dest)

    def values(img: ImageSource) -> dict[tuple[str, ...], Any] | None:
        if img.rect is None:
            return None
        return {
            ("image", "calibration_profile"): img.calibration_profile,  # the crop is on that set's canvas
            ("image", "rect"): list(img.rect),
            ("image", "rotation"): img.rotation,
        }

    try:
        for only in (False, True):  # first where the value is written (base: once for all), then per variant
            for rid, img in keep.items():
                pf = parsed(text)
                if rid not in pf.recipe_ids():
                    continue
                v = rid.partition("/")[2] or None
                now = pf.resolve(v).image
                if now.rect is None or values(img) is None:
                    continue
                if (now.calibration_profile, tuple(now.rect), now.rotation) != (
                    img.calibration_profile,
                    tuple(img.rect or ()),
                    img.rotation,
                ):
                    text = part_edit.edit_text(
                        pf, text, v, values(img) or {}, variant_only=only and v is not None
                    )
        pf = parsed(text)
        for rid in pf.recipe_ids():
            pf.resolve(rid.partition("/")[2] or None)
    except Exception:
        return False
    if text.encode("utf-8") == data:
        return False
    tmp = dest.with_name(dest.name + ".importing")
    tmp.write_bytes(text.encode("utf-8"))
    replace_file(tmp, dest)
    return True


def _copy(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".importing")
    shutil.copy2(src, tmp)
    replace_file(tmp, dest)


def _add_reasons(file: Path, new: dict[str, ManifestReason], note: str) -> None:
    """Append codes to config/reasons.yaml (its comments and layout stay); checked by reading it back."""
    old = load_reasons(file)
    text = file.read_text(encoding="utf-8")
    if not text.endswith("\n"):
        text += "\n"
    text += f"  # added by import ({note})\n"
    for code, d in new.items():
        flow = yaml.safe_dump({"ja": d.ja, "en": d.en}, default_flow_style=True, allow_unicode=True).strip()
        text += f"  {code}: {flow}\n"
    tmp = file.with_name(file.name + ".importing")
    tmp.write_text(text, encoding="utf-8")
    try:
        got = load_reasons(tmp)
        want = {**old.reasons, **{c: ReasonDef(ja=d.ja, en=d.en) for c, d in new.items()}}
        if got.reasons != want:
            raise ValueError("unexpected layout")
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        raise PackageError(
            f"could not add reason codes {', '.join(new)} to {file.name} ({exc}): add them by hand"
        ) from None
    replace_file(tmp, file)


def apply_import(
    paths: AppPaths,
    station: str | None,
    pkg: Package,
    choice: ImportChoice,
    enabled: Callable[[str], bool] | None = None,
    note: str | None = None,
    named: Callable[[PartFile], None] | None = None,
    hold: AbstractContextManager[Any] | None = None,
) -> ImportResult:
    """``named`` gets a part whose class ids became names (``Inspector.on_classes_named``). ``hold`` keeps
    inspections out while models, part files and class names change (``StationRuntime.part_files``)."""
    plan = plan_import(paths, station, pkg, enabled)
    m = pkg.manifest
    note = note or f"package {m.station or '?'} {m.created_at}"
    wanted = set(choice.parts) if choice.parts is not None else {p.file_id for p in plan.parts}
    unknown = wanted - {p.file_id for p in plan.parts}
    if unknown:
        raise KeyError(f"not in the package: {', '.join(sorted(unknown))}")
    res = ImportResult()
    use_repo = choice.model_repo and m.model_repo is not None
    # parts whose models are not in the package may come when the models can be had from the repository
    online = use_repo or repo_settings.load(paths).connection() is not None
    todo: list[tuple[PartPlan, ManifestPart]] = []
    by_id = {p.file_id: p for p in m.parts}
    for pp in plan.parts:
        if pp.file_id not in wanted:
            continue
        if not pp.valid:
            res.skipped[pp.file_id] = f"invalid: {pp.error}"
        elif pp.models_missing and not pp.builtin and not online:  # a built-in part: take what there is
            res.skipped[pp.file_id] = f"models missing: {', '.join(pp.models_missing)}"
        elif pp.status == "changed" and not choice.overwrite:
            res.skipped[pp.file_id] = "differs from this machine's part (choose overwrite)"
        else:
            todo.append((pp, by_id[pp.file_id]))
            res.models_online += [a for a in pp.models_missing if online and a not in res.models_online]
    reg = ModelRegistry(paths.models_dir)
    # class ids of a part file mean the model of its own time, not the one linked here now
    origin = Origin.of_package(m.created_at, m.aliases)
    for pp, mp in list(todo):
        if pp.builtin or pp.status == "same":  # no part file comes in
            if not pp.builtin and set(mp.aliases) & set(origin.models):
                came_from(paths, paths.parts_dir / pp.target, origin)  # but its models do
            continue
        if why := other_model(load_part_file(pkg.path(mp.path), pp.file_id), reg, origin):
            res.skipped[pp.file_id] = f"{why}. Take a newer version of the part."
            todo.remove((pp, mp))
    lib = PartLibrary.of(paths)
    stay = set(lib.files()) - {pp.file_id for pp, _ in todo}
    name_classes(paths, lib, reg, stay, named)  # this PC's other parts, before a slot they share moves
    backup = _Backup(paths)
    if use_repo and m.model_repo is not None:  # no backup copy: the old file holds this PC's (encrypted) keys
        res.model_repo = repo_settings.connect(paths, m.model_repo).source
    models = {x.sha256: x for x in m.models}

    # 1. models + aliases (the store never overwrites; the alias history keeps the previous target)
    aliases = {a for _, mp in todo for a in mp.aliases if a in m.aliases}
    if aliases:
        backup.keep(reg.file)
    have = {e.sha256 for e in reg.entries()}
    for a in sorted(aliases):
        sha = m.aliases[a]
        if sha not in have:
            x = models[sha]
            reg.add(pkg.path(x.file), source=f"import: {x.name} ({note})", name=x.name)
            have.add(sha)
            res.models_added.append(x.name)
    with hold or nullcontext():
        for a in sorted(aliases):
            sha = m.aliases[a]
            if reg.aliases().get(a) != sha:
                reg.set_alias(a, sha, note=f"import ({note})")
                res.aliases_set.append(a)

        # 2. reason codes and sounds that this machine does not have
        codes = {c for _, mp in todo for c in mp.reasons}
        new_reasons = {
            c: m.reasons[c] for c in sorted(codes) if c in m.reasons and any(
                r.name == c and r.status == "new" for r in plan.reasons
            )
        }  # fmt: skip
        if new_reasons:
            backup.keep(paths.reasons_file)
            _add_reasons(paths.reasons_file, new_reasons, note)
            res.reasons_added = list(new_reasons)
        for s in sorted({s for _, mp in todo for s in mp.sounds}):
            if s in m.sounds and sound_path(paths.sounds_dir, s) is None:
                _copy(pkg.path(m.sounds[s]), paths.sounds_dir / s)
                res.sounds_added.append(s)

        # 3. part files and pictures
        for pp, mp in todo:
            dest = paths.parts_dir / pp.target
            if pp.status != "same":
                backup.keep(dest)
                cur = PartLibrary(paths.parts_dir).files().get(pp.file_id)
                keep = _crops(cur) if cur is not None and not choice.crop and pp.crop == "changed" else None
                incoming = {PurePosixPath(z).name for z in mp.pictures}
                if cur is not None:
                    for old in thumbnails.all_pictures(cur):
                        if old.name not in incoming:  # a picture the new version no longer has
                            backup.keep(old)
                            old.unlink()
                _copy(pkg.path(mp.path), dest)
                came_from(paths, dest, origin)
                for zp in mp.pictures:
                    pic = dest.parent / PurePosixPath(zp).name
                    if not _same_file(pkg.path(zp), pic):
                        backup.keep(pic)
                        _copy(pkg.path(zp), pic)
                if keep and _keep_crops(dest, pp.file_id, keep):
                    res.crops_kept.append(pp.file_id)
            res.imported.append(pp.file_id)
            # 4. this station's settings (only when asked)
            if choice.settings and station and mp.settings and pp.settings != "same":
                data = _read_settings(pkg, mp.settings)
                if pp.builtin:  # its crop values; this PC's AI values stay
                    data = with_gauge_values(load_regions(paths, station, pp.file_id), data)
                save_regions(paths, station, pp.file_id, data)  # the old file goes to settings history
                res.settings_written.append(pp.file_id)
            # 5. the part's camera offsets (only when asked; used as soon as this PC has its own homography)
            if choice.offsets and station:
                store = CalibrationStore.for_station(paths.calibration_dir, station)
                for rid in mp.offsets:
                    pa = _read_offset(pkg, mp, rid)
                    if not _same_offset(pa, store.load_part_adjust(rid)):  # the old file goes to its history
                        store.save_part_adjust(
                            pa.model_copy(update={"updated_at": datetime.now(), "note": f"import ({note})"})
                        )
                        res.offsets_written.append(rid)
        # 6. an older part file names its clips by class id: names, from the models that came with it
        name_classes(paths, PartLibrary.of(paths), reg, res.imported, named)
        # 7. a part on a slot that got another model, or came with a shared slot, and misses a class there
        insp = Inspector(paths)
        insp.on_classes_named = named
        repair(insp, aliases=res.aliases_set, files=res.imported)
    res.backup = str(backup.dir) if backup.used else None
    return res
