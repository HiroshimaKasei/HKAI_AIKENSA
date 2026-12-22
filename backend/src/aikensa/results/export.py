"""Export of the saved inspection pictures (nama / kekka) of a part as one .zip, for training and reports.

Layout: ``<part>/<OK|NG|RECHECK>/<nama|kekka>/<YYYYMMDD>_<HHMMSS>_<mmm>_<id>_<verdict>_<kind>.jpg`` and
``results.csv`` (last entry): the rows of exactly the inspections in the .zip, with the path of each picture.

The .zip is made while it is sent: one picture at a time in memory, stored as it is (a JPEG does not get
smaller). Nothing is locked: the results DB is read through its own read-only connection (WAL: readers never
hold up the inspection that writes), and between two pictures the export waits while an inspection runs. Only
pictures the DB rows point to are read, and only inside the images folder.
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import os
import re
import zipfile
from collections.abc import AsyncIterator, Callable, Collection, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from aikensa.domain.reasons import ReasonCatalog
from aikensa.results.images import IMAGE_SUFFIXES, resolve
from aikensa.results.store import ResultStore, Status

log = logging.getLogger(__name__)

Kind = Literal["nama", "kekka"]
CSV_NAME = "results.csv"
BUSY_POLL_S = 0.05

CSV_HEADER = [
    "id", "time", "station", "recipe", "part_number", "status", "reason", "reason_text",
    "inspector", "ppms", "input_status", "cycle_ms", "labels", "values_mm", "results", "layout", "position",
]  # fmt: skip


def csv_row(r: dict[str, Any], reasons: ReasonCatalog | None, lang: str) -> list[Any]:
    """One inspection as a CSV row (``CSV_HEADER``): the 検査結果 download and the picture export."""
    m = r.get("measurements") or {}
    text = ""
    if r["reason"] and reasons is not None:
        try:
            rt = reasons.text(r["reason"])
            text = rt.get(lang) or rt.get("en") or rt.get("ja") or ""
        except Exception:
            text = ""
    return [
        r["id"], r["ts"], r["station"], r["recipe_id"], r["part_number"], r["status"],
        r["reason"] or "", text, r["inspector_id"] or "", r["ppms"] or "", r["input_status"],
        "" if r["duration_ms"] is None else round(r["duration_ms"]),
        " ".join(str(x) for x in m.get("labels") or []),
        " ".join("" if v is None else f"{v:.2f}" for v in m.get("values") or []),
        " ".join("1" if v else "0" for v in m.get("results") or []),
        r.get("layout") or "", r.get("position") or "",
    ]  # fmt: skip


_UNSAFE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = re.compile(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(\.|$)")


def safe_name(name: str) -> str:
    """A name Windows accepts as a folder or file name (Japanese stays)."""
    s = _UNSAFE.sub("_", name).rstrip(" .") or "_"
    return f"_{s}" if _RESERVED.match(s) else s


@dataclass(frozen=True)
class Picture:
    inspection: int
    kind: Kind
    rel: str  # below the images folder (from the DB)
    name: str  # in the .zip
    ts: datetime
    size: int


@dataclass
class ExportPlan:
    pictures: list[Picture] = field(default_factory=list)
    inspections: int = 0  # with at least one picture in the export
    missing: int = 0  # pictures the DB knows but the disk no longer has (retention)
    by_verdict: dict[str, int] = field(default_factory=lambda: {"OK": 0, "NG": 0, "RECHECK": 0})

    @property
    def bytes(self) -> int:
        return sum(p.size for p in self.pictures)


class _Folders:
    """Sizes of the pictures on disk, one directory listing per folder (not one look-up per picture)."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self._known: dict[str, dict[str, int]] = {}

    def size(self, rel: str) -> int | None:
        folder, _, name = rel.replace("\\", "/").rpartition("/")
        if folder not in self._known:
            self._known[folder] = self._list(folder)
        return self._known[folder].get(name)

    def _list(self, folder: str) -> dict[str, int]:
        d = (self.root / folder).resolve()
        if not d.is_relative_to(self.root):
            return {}
        try:
            with os.scandir(d) as it:
                return {e.name: e.stat().st_size for e in it if e.is_file(follow_symlinks=False)}
        except OSError:
            return {}


def plan_export(
    store: ResultStore,
    root: Path,
    recipes: Collection[str],
    *,
    verdicts: Collection[Status],
    kinds: Collection[Kind],
    day_from: str | None = None,
    day_to: str | None = None,
) -> ExportPlan:
    """Which pictures an export has, how large it is and what is gone. ``by_verdict`` counts every inspection
    of the part in the period, chosen or not."""
    plan = ExportPlan()
    folders = _Folders(root)
    columns: list[tuple[Kind, str]] = [("nama", "image_raw"), ("kekka", "image_result")]
    for r in store.image_index(recipes, day_from=day_from, day_to=day_to):
        status = r["status"]
        plan.by_verdict[status] = plan.by_verdict.get(status, 0) + 1
        if status not in verdicts:
            continue
        ts = datetime.fromisoformat(r["ts"])
        found = False
        for kind, column in columns:
            rel = r[column]
            if kind not in kinds or not rel:
                continue
            suffix = os.path.splitext(rel)[1].lower()
            size = folders.size(rel) if suffix in IMAGE_SUFFIXES else None
            if size is None:
                plan.missing += 1
                continue
            stem = f"{ts:%Y%m%d_%H%M%S}_{ts.microsecond // 1000:03d}_{r['id']}_{status}_{kind}"
            name = f"{safe_name(r['recipe_id'])}/{status}/{kind}/{stem}{suffix}"
            plan.pictures.append(Picture(r["id"], kind, rel, name, ts, size))
            found = True
        plan.inspections += found
    return plan


class _Sink:
    """What ``zipfile`` writes into: the bytes not sent yet. It can go back within them, so every entry gets
    its size and checksum in front (no data descriptors, which some unpackers refuse for stored files)."""

    def __init__(self) -> None:
        self._sent = 0
        self._buf = io.BytesIO()

    def write(self, data: bytes) -> int:
        return self._buf.write(data)

    def tell(self) -> int:
        return self._sent + self._buf.tell()

    def seek(self, pos: int, whence: int = 0) -> int:
        if whence != 0 or pos < self._sent:
            raise OSError("already sent")
        self._buf.seek(pos - self._sent)
        return pos

    def flush(self) -> None:
        pass

    def take(self) -> bytes:
        data = self._buf.getvalue()
        self._sent += len(data)
        self._buf = io.BytesIO()
        return data


class _ZipStream:
    """A .zip of any size (zip64), entry by entry: every call returns the bytes to send."""

    def __init__(self) -> None:
        self._sink = _Sink()
        self._zip = zipfile.ZipFile(self._sink, "w", zipfile.ZIP_STORED, allowZip64=True)  # type: ignore[arg-type]

    def add(self, name: str, data: bytes, ts: datetime, *, compress: bool = False) -> bytes:
        info = zipfile.ZipInfo(name, (max(ts.year, 1980), *ts.timetuple()[1:6]))  # .zip starts in 1980
        info.external_attr = 0o644 << 16
        info.compress_type = zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED
        self._zip.writestr(info, data)
        return self._sink.take()

    def finish(self) -> bytes:
        self._zip.close()
        return self._sink.take()


def _csv(
    store: ResultStore, names: dict[int, dict[str, str]], reasons: ReasonCatalog | None, lang: str
) -> bytes:
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\r\n")
    w.writerow([*CSV_HEADER, "image_nama", "image_kekka"])
    for r in store.by_ids(names):
        files = names[r["id"]]
        w.writerow([*csv_row(r, reasons, lang), files.get("nama", ""), files.get("kekka", "")])
    return out.getvalue().encode("utf-8-sig")  # BOM: Excel then reads the Japanese text


async def stream_zip(
    pictures: Iterable[Picture],
    root: Path,
    store: ResultStore,
    *,
    busy: Callable[[], bool],
    reasons: ReasonCatalog | None,
    lang: str = "ja",
) -> AsyncIterator[bytes]:
    """The .zip, one piece per picture. Nothing stays open between two pieces: a client that goes away simply
    ends it. A picture deleted in the meantime is left out (and out of the CSV)."""
    z = _ZipStream()
    names: dict[int, dict[str, str]] = {}

    def add(p: Picture) -> bytes | None:
        path = resolve(root, p.rel)
        if path is None:
            return None
        try:
            data = path.read_bytes()
        except OSError as exc:
            log.warning("picture export: %s left out: %s", p.rel, exc)
            return None
        return z.add(p.name, data, p.ts)

    for p in pictures:
        while busy():  # inspections first: the disk and the processor are theirs
            await asyncio.sleep(BUSY_POLL_S)
        piece = await asyncio.to_thread(add, p)
        if piece is not None:
            names.setdefault(p.inspection, {})[p.kind] = p.name
            yield piece

    def end() -> bytes:
        return z.add(CSV_NAME, _csv(store, names, reasons, lang), datetime.now(), compress=True) + z.finish()

    yield await asyncio.to_thread(end)
