"""Part settings on the model repository (品番・レシピ管理 → アセット管理): the publishing PC sends
part files, the other PCs see what is new and take it by hand. Nothing is installed by itself: a wrong part
file on the server changes no station until somebody there chooses to take it (and every version stays
there, so the one before can be taken again).

```
parts.json                   the newest list (signed, like release.json of the models)
part-releases/0007.json      every list
parts/<sha256>.zip           one part package per version (transfer/package.py, without models and without the
                             publishing PC's own values), never overwritten
```
A version is known by ``content``: the SHA-256 over the part file's settings (without the crop) and its
pictures. The same part on two PCs gives the same ``content``, so a station can tell "the same as the server",
"an older version" or "changed on this PC". The crop (``crop``) and the camera offsets of the part (手動補正
品番毎, ``offsets``) travel in the package too, but each PC chooses whether to take them, so they are compared
apart. The publishing PC can archive a part (the other PCs no longer see it; 復元 brings it back) or delete it
from the server (its packages too). Models are not in the packages: they come from the model releases (the
model slots of a new check must be published there too, which the publishing page says).

The 日常点検 gauge comes with the program (``config/builtin_parts``): its part file is never published nor
replaced. What the publishing PC sends of it are its own values - the gauge values of its PC settings
(crop, rotation, mm/px, the windows of the positions, the tolerances: ``part_settings.GAUGE_FIELDS``; the AI
values stay on each PC) and its camera offsets - so ``content`` and ``crop`` of a gauge version are both the
SHA-256 of those values, and a station takes them, or one of them, by hand like the crop and offsets of any
part. A station that took the newest version of the gauge holds it, also when it kept (or since moved) its
own crop: then only "own crop" is shown, like for any part.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from aikensa import __version__
from aikensa.calibration.store import CalibrationStore
from aikensa.core.fetch import Cancelled, DownloadError
from aikensa.core.files import replace_file
from aikensa.core.paths import AppPaths
from aikensa.domain.reasons import load_reasons
from aikensa.domain.recipe import PartFile
from aikensa.engine import thumbnails
from aikensa.engine.part_settings import GAUGE_FIELDS, PartRegions, gauge_values, load_regions
from aikensa.engine.runner import compile_recipe
from aikensa.model_updates import settings as cfg
from aikensa.model_updates.release import SHA, UpdateError, sign, verify_text
from aikensa.model_updates.service import read_bytes, read_text
from aikensa.model_updates.sources import Source, open_source

log = logging.getLogger(__name__)

HEAD = "parts.json"
CONTEXT = b"AIKENSA part settings v1\n"
MAX_VERSIONS = 20  # versions listed per part (older packages stay in the repository)
MAX_PACKAGE = 200 * 1024**2


class _M(BaseModel):
    model_config = ConfigDict(extra="ignore")  # a newer AIKENSA may add fields


class PartVersion(_M):
    number: int = Field(ge=1, description="List this version came with")
    created_at: str
    publisher: str
    note: str = ""
    package: str = Field(pattern=SHA, description="SHA-256 of parts/<package>.zip")
    size: int = Field(gt=0, le=MAX_PACKAGE)
    content: str = Field(
        pattern=SHA,
        description="SHA-256 over the part file (without crop) and its pictures; a part that comes with the "
        "program (日常点検 gauge): over its crop values",
    )
    crop: str | None = Field(None, description="SHA-256 of the crops of every variant")
    offsets: str | None = Field(
        None, description="SHA-256 of the camera offsets in the package (None = none)"
    )


class PartEntry(_M):
    vehicle: str | None = None
    numbers: list[str] = Field([], description="Part numbers of the variants (side in brackets)")
    name: dict[str, str] = Field({}, description="Name of the part (ja / en / id)")
    recipes: list[str] = []
    models: list[str] = Field([], description="Model slots (aliases) the part uses")
    versions: list[PartVersion] = Field(min_length=1, description="Oldest first")
    archived: str | None = Field(None, description="When the publishing PC archived it (None = offered)")

    @property
    def newest(self) -> PartVersion:
        return self.versions[-1]


class PartsRelease(_M):
    format: Literal["aikensa-part-settings"] = "aikensa-part-settings"
    schema_: Literal[1] = Field(1, alias="schema")
    number: int = Field(ge=1)
    created_at: str
    publisher: str
    note: str = ""
    app_version: str = ""
    parts: dict[str, PartEntry]

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    @property
    def file(self) -> str:
        return f"part-releases/{self.number:04d}.json"


class Taken(BaseModel):
    number: int
    content: str
    at: str


class PartUpdateState(BaseModel):
    """``data/part_updates/state.yaml``"""

    source: str | None = None
    number: int = 0  # newest list seen: an older one is never accepted again
    checked_at: str | None = None
    taken: dict[str, Taken] = {}  # file id -> the version taken from the server last


def package_path(sha256: str) -> str:
    return f"parts/{sha256}.zip"


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


CROP_KEYS = ("rect", "rotation", "warp", "size")


def _hash(data: Any) -> str:
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def content_of(pf: PartFile) -> str | None:
    """The SHA-256 over the part file's settings without the crop (camera set included), and its pictures
    (names and bytes). Comments and layout do not count. A file that never named its set counts as changed
    when one is chosen (nearly every file says ``default``)."""
    if pf.path is None or not pf.path.is_file():
        return None
    raw = copy.deepcopy(pf.raw)
    for node in [raw, *((raw.get("variants") or {}).values())]:
        image = node.get("image") if isinstance(node, dict) else None
        if isinstance(image, dict):
            for k in CROP_KEYS:
                image.pop(k, None)
            if image.get("calibration_profile") not in (None, "default", "high"):
                image["calibration_profile"] = "default"  # another camera set: part of the crop
            if not image:
                node.pop("image")
    pictures = sorted((p.name, _sha(p)) for p in thumbnails.all_pictures(pf))
    return _hash({"part": raw, "pictures": pictures})


def crop_of(pf: PartFile) -> str | None:
    """The SHA-256 of the crop of every variant (as the inspection uses it)."""
    out = {}
    for rid in pf.recipe_ids():
        try:
            img = pf.resolve(rid.partition("/")[2] or None).image
        except Exception:
            return None
        out[rid] = {k: getattr(img, k) for k in CROP_KEYS}
        if img.calibration_profile != "default":  # only then: the hashes published before stay right
            out[rid]["camera_set"] = img.calibration_profile
    return _hash(out)


def offsets_of(paths: AppPaths, station: str | None, pf: PartFile) -> str | None:
    """The SHA-256 of the part's camera offsets on this PC (手動補正 品番毎; None = none)."""
    from aikensa.transfer.package import _offset

    if not station:
        return None
    store = CalibrationStore.for_station(paths.calibration_dir, station)
    out = {}
    for rid in pf.recipe_ids():
        try:
            r = pf.resolve(rid.partition("/")[2] or None)
        except Exception:
            continue
        pa = _offset(store, rid, r.image.calibration_profile)
        if pa is not None:
            out[rid] = {c: a.model_dump(mode="json") for c, a in sorted(pa.cameras.items())}
    return _hash(out) if out else None


def gauge_values_of(paths: AppPaths, station: str | None, pf: PartFile) -> str:
    """A part that comes with the program: the SHA-256 of this PC's values of it (crop, rotation, mm/px,
    windows, tolerances; none = the program's values)."""
    return _hash({"builtin": pf.file_id, **gauge_values(load_regions(paths, station, pf.file_id))})


def _identity(pf: PartFile) -> dict[str, Any]:
    numbers, name, vehicle, recipes, models = [], {}, None, [], []
    for rid in pf.recipe_ids():
        try:
            r = pf.resolve(rid.partition("/")[2] or None)
        except Exception:
            continue
        recipes.append(rid)
        n = f"{r.part_number} ({r.side})" if r.side else r.part_number
        if n not in numbers:
            numbers.append(n)
        if not name:
            name = {k: v for k, v in r.name.model_dump().items() if v}
        vehicle = vehicle or r.vehicle
        for ref in r.models.values():
            if ref.alias and ref.task != "sam" and ref.alias not in models:
                models.append(ref.alias)
    if pf.builtin:  # its file and models come with the program and the model releases
        models = []
        name = {k: v for k, v in (pf.raw.get("name") or {}).items() if v} or name  # not a position's name
    return {"vehicle": vehicle, "numbers": numbers, "name": name, "recipes": recipes, "models": models}


def _gauge_file(data: PartRegions) -> bytes:
    """A PC settings file with only the gauge values (what a gauge version carries)."""
    body = data.model_dump(mode="json", by_alias=True, include={"schema_", *GAUGE_FIELDS})
    PartRegions.model_validate(body)
    return yaml.safe_dump(body, sort_keys=True, allow_unicode=True).encode("utf-8")


def row_state(here: str | None, entry: PartEntry | None, taken: Taken | None, builtin: bool = False) -> str:
    if entry is None:
        return "only_here"
    if entry.archived:
        return "archived"
    if here is None:
        return "new"
    if here == entry.newest.content:
        return "same"
    if builtin and taken is not None:
        # the gauge has only this PC's values: a PC that took the newest version and kept (or since changed)
        # its own crop holds the newest one, like a part with its own crop; an older one = a newer is there
        return "same" if taken.number >= entry.newest.number else "update"
    if taken is not None and taken.content == here and taken.number >= entry.newest.number:
        return "same"  # the newest one, with its class ids changed to names on this PC (see ``renamed``)
    if (taken is not None and taken.content == here) or any(v.content == here for v in entry.versions):
        return "update"
    return "changed"


class PartUpdates:
    def __init__(self, paths: AppPaths, library: Any, models: Any = None, station: str | None = None) -> None:
        """``library``: this PC's PartLibrary; ``models``: the model updates (which slots are released);
        ``station``: whose camera offsets are published."""
        self.paths, self.library, self.models, self.station = paths, library, models, station
        self._lock = threading.Lock()
        self.problem: dict[str, str] | None = None

    # -- files --------------------------------------------------------------------------------------
    @property
    def dir(self) -> Path:
        return self.paths.data_dir / "part_updates"

    def _load_state(self, source: str | None) -> PartUpdateState:
        f = self.dir / "state.yaml"
        s = PartUpdateState()
        if f.is_file():
            try:
                s = PartUpdateState.model_validate(yaml.safe_load(read_text(f)) or {})
            except (ValueError, yaml.YAMLError) as exc:
                log.error("ignoring %s: %s", f, exc)
        if s.source != source:  # another repository counts from 1 and has other versions
            s = PartUpdateState(source=source)
        return s

    def _save_state(self, s: PartUpdateState) -> None:
        self._write(self.dir / "state.yaml", yaml.safe_dump(s.model_dump(), sort_keys=False).encode("utf-8"))

    @staticmethod
    def _write(f: Path, data: bytes) -> None:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_bytes(data)
        replace_file(tmp, f)

    def _parse(self, body: bytes, publishers: list[str]) -> PartsRelease:
        text = verify_text(body, publishers, CONTEXT)
        try:
            return PartsRelease.model_validate_json(text)
        except ValidationError as exc:
            raise UpdateError("bad_release", f"this AIKENSA cannot read the part list: {exc}") from None

    def release(self) -> PartsRelease | None:
        """The newest list this PC has seen (verified again: the file lies on the disk)."""
        s = cfg.load(self.paths)
        f = self.dir / HEAD
        if not s.source or not f.is_file() or self._load_state(s.source).number == 0:
            return None
        try:
            return self._parse(read_bytes(f), s.publishers)
        except UpdateError:
            return None

    def _source(self, s: cfg.UpdateSettings) -> Source:
        if not s.source or not s.publishers:
            raise UpdateError("not_set", "no model repository is set on this PC")
        return open_source(s.source, s.secret("token"))

    # -- this PC's parts ----------------------------------------------------------------------------
    def _local(self) -> dict[str, PartFile]:
        """This PC's parts and the ones that come with the program (of those only this PC's values)."""
        return dict(self.library.files())

    def _content(self, pf: PartFile) -> str | None:
        if pf.builtin:
            return gauge_values_of(self.paths, self.station, pf)
        return content_of(pf)

    def _crop(self, pf: PartFile) -> str | None:
        return self._content(pf) if pf.builtin else crop_of(pf)

    def _released_models(self) -> set[str]:
        rel = self.models.release() if self.models is not None else None
        return set(rel.models) if rel else set()

    def _problem(self, pf: PartFile) -> dict[str, str] | None:
        """Why this part cannot be published (None = it can)."""
        if pf.raw.get("status") == "draft":
            return {"code": "draft", "message": "a draft: 公開 it on its part page first"}
        if pf.builtin:
            if not self.station:
                return {"code": "no_station", "message": "this PC has no station"}
            return None  # the program's file: only this PC's values are sent
        try:
            catalog = load_reasons(self.paths.reasons_file)
        except (FileNotFoundError, ValueError):
            catalog = None
        try:
            for rid in pf.recipe_ids():
                compile_recipe(pf.resolve(rid.partition("/")[2] or None), catalog)
        except Exception as exc:
            return {"code": "invalid", "message": str(exc)}
        return None

    def rows(self, publishing: bool = False) -> list[dict[str, Any]]:
        s = cfg.load(self.paths)
        st = self._load_state(s.source)
        rel = self.release()
        local = self._local()
        released = self._released_models()
        out = []
        for fid in sorted(set(local) | set(rel.parts if rel else {})):
            pf, e = local.get(fid), rel.parts.get(fid) if rel else None
            if pf is None and e is not None and e.archived and not publishing:
                continue  # withdrawn by the publishing PC: only a PC that has it sees it
            here = self._content(pf) if pf else None
            crop = self._crop(pf) if pf and e else None
            offsets = offsets_of(self.paths, self.station, pf) if pf and e else None
            ident = _identity(pf) if pf else e.model_dump(include={"vehicle", "numbers", "name", "models"})
            state = row_state(here, e, st.taken.get(fid), bool(pf and pf.builtin))
            row = {
                "file_id": fid,
                "vehicle": ident["vehicle"],
                "numbers": ident["numbers"],
                "name": ident["name"],
                "state": state,
                "draft": bool(pf and pf.raw.get("status") == "draft"),
                "builtin": bool(pf and pf.builtin),
                "here_number": next((v.number for v in reversed(e.versions) if v.content == here), None)
                if e and here
                else None,
                "taken": st.taken[fid].number if fid in st.taken else None,
                "versions": [v.model_dump(exclude={"package", "content"}) for v in reversed(e.versions)]
                if e
                else [],
                "models_unpublished": [a for a in ident["models"] if a not in released],
                # a version published before 2026-12-18 has no crop / offsets record: not known
                "crop_same": crop == e.newest.crop if pf and e and e.newest.crop else None,
                "offsets_same": offsets == e.newest.offsets if pf and e and e.newest.crop else None,
                "server_offsets": bool(e and e.newest.offsets),
                "archived": e.archived if e else None,
                "problem": None,
            }
            row["publishable"] = pf is not None and (
                state in ("only_here", "changed")
                or (state == "same" and not (row["crop_same"] and row["offsets_same"]))
            )
            if publishing and row["publishable"]:
                row["problem"] = self._problem(pf)
            out.append(row)
        return out

    def state(self, publishing: bool = False) -> dict[str, Any]:
        s = cfg.load(self.paths)
        rel = self.release()
        st = self._load_state(s.source)
        return {
            "configured": s.connection() is not None,
            "source": s.source,
            "publisher": s.publisher if s.signing_key else None,
            "release": None
            if rel is None
            else {k: getattr(rel, k) for k in ("number", "created_at", "publisher", "note")},
            "checked_at": st.checked_at,
            "problem": self.problem,
            "rows": self.rows(publishing),
        }

    def waiting(self) -> list[str]:
        """Parts the server has newer (or new) versions of: for the notice on the dashboard."""
        rel = self.release()
        if rel is None:
            return []
        return [r["file_id"] for r in self.rows() if r["state"] in ("update", "new")]

    # -- check ----------------------------------------------------------------------------------------
    def check(self) -> None:
        """Read the newest list (changes no part)."""
        with self._lock:
            try:
                self._read()
                self.problem = None
            except UpdateError as exc:
                self.problem = {"code": exc.code, "message": str(exc)}
                raise

    def _read(self) -> tuple[cfg.UpdateSettings, Source, PartsRelease | None, PartUpdateState]:
        s = cfg.load(self.paths)
        src = self._source(s)
        st = self._load_state(s.source)
        body = src.read_file(HEAD)
        rel = self._parse(body, s.publishers) if body else None
        if (rel.number if rel else 0) < st.number:
            raise UpdateError(
                "older", f"part list {rel.number if rel else '-'} is older than list {st.number} seen before"
            )
        if rel is not None and body is not None:
            self._write(self.dir / HEAD, body)
            st.number = rel.number
        st.checked_at = _now()
        self._save_state(st)
        return s, src, rel, st

    # -- take -----------------------------------------------------------------------------------------
    def fetch(self, file_id: str, number: int | None, dest: Path) -> PartVersion:
        """Download one version (None = the newest) of a part's package to ``dest`` (checked by SHA-256)."""
        with self._lock:
            _, src, rel, _ = self._read()
        e = rel.parts.get(file_id) if rel else None
        if e is None:
            raise UpdateError("unknown", f"{file_id} is not on the server")
        v = e.newest if number is None else next((x for x in e.versions if x.number == number), None)
        if v is None:
            raise UpdateError("unknown", f"{file_id}: version {number} is not listed")
        try:
            src.fetch_file(
                package_path(v.package), v.package, v.size, dest, lambda n: None, threading.Event()
            )
        except (DownloadError, Cancelled) as exc:
            raise UpdateError("download", str(exc)) from None
        return v

    def taken(self, file_id: str, number: int) -> None:
        """Remember which version this PC took (the part file now holds it)."""
        s = cfg.load(self.paths)
        st = self._load_state(s.source)
        pf = self.library.files().get(file_id)
        here = self._content(pf) if pf else None
        if here:
            st.taken[file_id] = Taken(number=number, content=here, at=_now())
            self._save_state(st)

    def renamed(self, old: PartFile) -> None:
        """The class ids of a part became names on this PC (engine/class_names.py; ``old`` = the part as it
        was): it is still the version it was, not "changed on this PC". The publishing PC shows it as changed,
        so that it can be published with the names."""
        s = cfg.load(self.paths)
        rel = self.release()
        entry = rel.parts.get(old.file_id) if rel else None
        if entry is None or s.publisher:
            return
        st = self._load_state(s.source)
        before, was = content_of(old), st.taken.get(old.file_id)
        numbers = [v.number for v in entry.versions if v.content == before]
        if was is not None and was.content == before:
            numbers.append(was.number)
        pf = self.library.files().get(old.file_id)
        here = content_of(pf) if pf else None
        if numbers and here:
            st.taken[old.file_id] = Taken(number=max(numbers), content=here, at=_now())
            self._save_state(st)

    # -- publish --------------------------------------------------------------------------------------
    def publish(self, file_ids: list[str], note: str = "") -> list[str]:
        """Send these part files as a new list; returns the parts that got a new version."""
        s = cfg.load(self.paths)
        if not s.signing_key:
            raise UpdateError("not_publisher", "this PC is not set up for publishing")
        if not file_ids:
            raise UpdateError("nothing", "choose at least one part")
        note = note.strip()[:500]
        with self._lock:
            return self._publish(s, file_ids, note)

    def _publish(self, s: cfg.UpdateSettings, file_ids: list[str], note: str) -> list[str]:
        from aikensa.transfer.package import plan_export, values_only, write_package

        _, src, prev, st = self._read()  # never on top of a list that is not signed by a known PC
        was = (self.dir / HEAD).read_bytes() if prev else None
        number = (prev.number if prev else 0) + 1
        parts = dict(prev.parts) if prev else {}
        local = self._local()
        now = _now()
        done: list[str] = []
        with tempfile.TemporaryDirectory(prefix="aikensa-parts-") as tmp:
            files: dict[str, Path] = {}
            for fid in file_ids:
                pf = local.get(fid)
                if pf is None:
                    raise UpdateError("unknown", f"{fid} is not a part of this PC")
                if (p := self._problem(pf)) is not None:
                    raise UpdateError(p["code"], f"{fid}: {p['message']}")
                content, crop = self._content(pf), self._crop(pf)
                offsets = offsets_of(self.paths, self.station, pf)
                old = parts.get(fid)
                if content is None or (
                    old is not None
                    and (old.newest.content, old.newest.crop, old.newest.offsets) == (content, crop, offsets)
                ):
                    continue
                zp = Path(tmp) / f"{fid}.zip"
                # with this PC's camera offsets of the part (and old per-PC values): each PC chooses
                plan = plan_export(self.paths, self.station, [fid], models=False, settings=True, repo=False)
                if pf.builtin:  # never the program's file: this PC's crop values and offsets of it
                    values = Path(tmp) / f"{fid}.values.yaml"
                    self._write(values, _gauge_file(load_regions(self.paths, self.station, fid)))
                    values_only(plan, fid, values)
                write_package(plan, zp)
                sha, size = _sha(zp), zp.stat().st_size
                if size > MAX_PACKAGE:
                    raise UpdateError("too_big", f"{fid}: the package is larger than 200 MB")
                files[package_path(sha)] = zp
                v = PartVersion(
                    number=number, created_at=now, publisher=s.publisher, note=note, package=sha, size=size,
                    content=content, crop=crop, offsets=offsets,
                )  # fmt: skip
                versions = [*(old.versions if old else []), v][-MAX_VERSIONS:]
                parts[fid] = PartEntry(**_identity(pf), versions=versions)
                done.append(fid)
            if not done:
                raise UpdateError("nothing", "these parts are already published")
            rel = PartsRelease(
                number=number, created_at=now, publisher=s.publisher, note=note, app_version=__version__,
                parts=parts,
            )  # fmt: skip
            body = sign(rel, s.secret("signing_key") or "", CONTEXT)
            src.publish_files(HEAD, rel.file, body, files, was)
        self._write(self.dir / HEAD, body)
        st.number, st.checked_at = number, _now()
        for fid in done:  # the publishing PC holds exactly what it sent
            st.taken[fid] = Taken(number=number, content=parts[fid].newest.content, at=now)
        self._save_state(st)
        log.info("part list %d published: %s", number, ", ".join(done))
        return done

    # -- archive, restore, delete (publishing PC) -----------------------------------------------------
    def archive(self, file_ids: list[str], archived: bool = True) -> list[str]:
        """Withdraw parts from the other PCs (``archived``) or offer them again; every version stays."""

        def change(parts: dict[str, PartEntry]) -> tuple[list[str], list[str]]:
            done = []
            for fid in file_ids:
                e = parts.get(fid)
                if e is None:
                    raise UpdateError("unknown", f"{fid} is not on the server")
                if bool(e.archived) != archived:
                    parts[fid] = e.model_copy(update={"archived": _now() if archived else None})
                    done.append(fid)
            return done, []

        return self._change_list(file_ids, change, "archived" if archived else "restored")

    def delete(self, file_ids: list[str]) -> list[str]:
        """Remove parts and every package of theirs from the server (this PC keeps its part files)."""

        def change(parts: dict[str, PartEntry]) -> tuple[list[str], list[str]]:
            gone: list[str] = []
            for fid in file_ids:
                e = parts.pop(fid, None)
                if e is None:
                    raise UpdateError("unknown", f"{fid} is not on the server")
                gone += [package_path(v.package) for v in e.versions]
            used = {package_path(v.package) for e in parts.values() for v in e.versions}
            return list(file_ids), [p for p in dict.fromkeys(gone) if p not in used]

        return self._change_list(file_ids, change, "deleted")

    def _change_list(self, file_ids: list[str], change: Any, what: str) -> list[str]:
        s = cfg.load(self.paths)
        if not s.signing_key:
            raise UpdateError("not_publisher", "this PC is not set up for publishing")
        if not file_ids:
            raise UpdateError("nothing", "choose at least one part")
        with self._lock:
            _, src, prev, st = self._read()
            if prev is None:
                raise UpdateError("unknown", "nothing is published yet")
            was = (self.dir / HEAD).read_bytes()
            parts = dict(prev.parts)
            done, deletes = change(parts)
            if not done:
                raise UpdateError("nothing", "nothing to change")
            rel = PartsRelease(
                number=prev.number + 1, created_at=_now(), publisher=s.publisher, app_version=__version__,
                parts=parts,  # no note: the page says it in the reader's language
            )  # fmt: skip
            body = sign(rel, s.secret("signing_key") or "", CONTEXT)
            src.publish_files(HEAD, rel.file, body, {}, was, deletes=deletes)
            self._write(self.dir / HEAD, body)
            st.number, st.checked_at = rel.number, _now()
            self._save_state(st)
        log.info("part list %d: %s %s", rel.number, what, ", ".join(done))
        return done
