"""The inspection layouts of this PC (domain/layout.py): files, checks, and the crop of each position."""

from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import cv2
import numpy as np
import yaml

from aikensa.core.files import replace_file
from aikensa.domain.layout import InspectionLayout, LayoutPosition
from aikensa.domain.recipe import ImageSource
from aikensa.engine.part_settings import Quad, part_image_size, rect_quad, rotate_quad, warp_quad
from aikensa.runtime.local_settings import settings_dir

if TYPE_CHECKING:
    from aikensa.runtime.station import StationRuntime

log = logging.getLogger(__name__)

OVERLAP = 0.3  # share of the smaller frame two positions may have in common before the builder warns


def frame_corners(src: ImageSource) -> Quad:
    """Canvas corners (TL, TR, BR, BL) of a part's crop frame, before its rotation."""
    if src.rect is not None:
        return rect_quad(src.rect)
    q = warp_quad(src)
    assert q is not None
    return q


def placed(src: ImageSource, x: float, y: float, rotation: float, camera_set: str) -> ImageSource:
    """The part's crop with its frame moved to ``x`` / ``y`` and turned by ``rotation``. Its size (and so mm
    per px) stays."""
    update: dict[str, Any] = {"rotation": rotation, "calibration_profile": camera_set}
    if src.rect is not None:
        update["rect"] = (round(x), round(y), src.rect[2], src.rect[3])
    else:
        x0, y0 = frame_corners(src)[0]
        shift = np.array([[1, 0, x0 - x], [0, 1, y0 - y], [0, 0, 1]], np.float64)
        update["warp"] = (np.asarray(src.warp, np.float64) @ shift).tolist()
    return src.model_copy(update=update)


def canvas_quad(src: ImageSource) -> Quad:
    """Canvas corners of a crop as it is cut, turned by its rotation."""
    return rotate_quad(frame_corners(src), src.rotation)


def place(src: ImageSource, p: LayoutPosition) -> ImageSource:
    return placed(src, p.x, p.y, p.rotation, p.camera_set)


@dataclass(frozen=True)
class Problem:
    no: int  # position number
    code: Literal[
        "no_part", "invalid", "draft", "gauge", "not_enabled", "camera_set", "outside", "overlap",
        "camera_gone", "not_calibrated",
    ]  # fmt: skip
    detail: str | None = None
    level: Literal["error", "warning"] = "error"


class LayoutStore:
    def __init__(self, rt: StationRuntime) -> None:
        self.rt = rt
        self._lock = threading.Lock()

    @property
    def root(self) -> Path:
        return settings_dir(self.rt.paths, self.rt.config.id) / "layouts"

    def _file(self, lid: str) -> Path:
        return self.root / f"{lid}.yaml"

    # -- files -----------------------------------------------------------------------------------
    def all(self) -> tuple[list[InspectionLayout], list[str]]:
        """(layouts in the order they were made, files that cannot be read)."""
        out, broken = [], []
        files = list(self.root.glob("L*.yaml")) if self.root.is_dir() else []
        for f in files:
            try:
                out.append(self.get(f.stem))
            except (KeyError, ValueError, yaml.YAMLError, OSError) as exc:
                log.error("inspection layout %s cannot be read: %s", f, exc)
                broken.append(f.name)
        return sorted(out, key=lambda x: int(x.id[1:])), sorted(broken)

    def get(self, lid: str) -> InspectionLayout:
        if not re.fullmatch(r"L[0-9]{1,6}", lid) or not self._file(lid).is_file():
            raise KeyError(f"inspection layout '{lid}' not found")
        raw = yaml.safe_load(self._file(lid).read_text(encoding="utf-8")) or {}
        return InspectionLayout.model_validate({**raw, "id": lid})

    def create(self, layout: InspectionLayout) -> InspectionLayout:
        """Save under a new id. A number is never used twice (results and the PLC name it), not even after the
        layout was deleted."""
        with self._lock:
            used = [
                int(m.group(1))
                for f in (self.root.rglob("L*.yaml") if self.root.is_dir() else [])
                if (m := re.match(r"L([0-9]{1,6})(?:-|$)", f.stem))
            ]
            layout = layout.model_copy(update={"id": f"L{max(used, default=0) + 1}"})
            self._write(layout)
        return layout

    def save(self, layout: InspectionLayout) -> InspectionLayout:
        self.get(layout.id)  # KeyError: deleted meanwhile
        with self._lock:
            self._write(layout)
        return layout

    def _write(self, layout: InspectionLayout) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        f = self._file(layout.id)
        body = layout.model_dump(mode="json", by_alias=True, exclude={"id"}, exclude_none=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(yaml.safe_dump(body, sort_keys=False, allow_unicode=True), encoding="utf-8")
        replace_file(tmp, f)
        log.info("inspection layout %s saved: %d position(s)", layout.id, len(layout.positions))

    def rename_part(self, old: str, new: str) -> None:
        """A part got another recipe id (variant renamed): its positions and its lot number follow."""
        self.rt.production.part_renamed(old, new)
        for layout in self.all()[0]:
            if any(p.part == old for p in layout.positions):
                rows = [p.model_copy(update={"part": new}) if p.part == old else p for p in layout.positions]
                layout = self.save(layout.model_copy(update={"positions": rows}))
                self.rt.production.layout_saved(layout)

    def delete(self, lid: str) -> None:
        """Into ``layouts/deleted/`` (put back by hand). Results stay."""
        self.get(lid)
        with self._lock:
            trash = self.root / "deleted"
            trash.mkdir(exist_ok=True)
            replace_file(self._file(lid), trash / f"{lid}-{datetime.now():%Y%m%d-%H%M%S}.yaml")
        log.info("inspection layout %s deleted", lid)

    # -- checks ----------------------------------------------------------------------------------
    def problems(self, layout: InspectionLayout) -> list[Problem]:
        """What stops an inspection with this layout (``error``) or looks wrong (``warning``)."""
        out: list[Problem] = []
        insp, cfg = self.rt.inspector, self.rt.config
        parts = set(layout.parts())
        infos = {i.id: i for i in insp.library.infos(parts)}  # not every part of the PC: asked twice a second
        files = insp.library.files()  # read once: every insp.recipe() would read them all again
        images = {
            p: insp.localize(files[p.partition("/")[0]].resolve(p.partition("/")[2] or None), p).image
            for p in parts
            if p in infos and infos[p].valid
        }
        sets = set(cfg.calibration.profile_names)
        frames: list[tuple[int, str, np.ndarray]] = []
        for no, p in layout.numbered():
            info = infos.get(p.part)
            if info is None:
                out.append(Problem(no, "no_part", p.part))
                continue
            if not info.valid:
                out.append(Problem(no, "invalid", info.error))
                continue
            if info.kind != "part":
                out.append(Problem(no, "gauge", p.part))
            if info.status == "draft":
                out.append(Problem(no, "draft", p.part))
            if not self.rt.part_enabled(p.part):
                out.append(Problem(no, "not_enabled", p.part))
            if p.camera_set not in sets:
                out.append(Problem(no, "camera_set", p.camera_set))
                continue
            canvas = self.rt.calibration.cfg.canvas_of(p.camera_set)
            quad = np.asarray(rotate_quad(frame_corners(place(images[p.part], p)), p.rotation))
            lo, hi = quad.min(axis=0), quad.max(axis=0)
            if lo.min() < -0.5 or hi[0] > canvas.width + 0.5 or hi[1] > canvas.height + 0.5:
                out.append(Problem(no, "outside", f"{canvas.width}×{canvas.height}"))
            blind = self.rt.calibration.crop_problem(
                p.camera_set, [(float(x), float(y)) for x, y in quad], p.part
            )
            if blind is not None and blind.code in ("camera_gone", "not_calibrated"):
                out.append(Problem(no, blind.code, ", ".join(blind.cameras)))  # type: ignore[arg-type]
            frames.append((no, p.camera_set, quad.astype(np.float32)))
        for i, (n1, s1, q1) in enumerate(frames):
            for n2, s2, q2 in frames[i + 1 :]:
                if s1 != s2:
                    continue
                common = cv2.intersectConvexConvex(q1, q2)[0]
                if common > OVERLAP * min(cv2.contourArea(q1), cv2.contourArea(q2)):
                    out.append(Problem(n2, "overlap", f"P{n1}", "warning"))
        return out

    def usable(self, layout: InspectionLayout) -> bool:
        return not any(p.level == "error" for p in self.problems(layout))

    # -- for the builder -------------------------------------------------------------------------
    def part_frames(self) -> list[dict[str, Any]]:
        """Every part that can be put into a layout, with its own crop frame (where a new position starts)."""
        out = []
        insp = self.rt.inspector
        for i in insp.library.infos():
            if i.kind != "part" or not i.valid or i.status == "draft" or not self.rt.part_enabled(i.id):
                continue
            r = insp.recipe(i.id)
            out.append(
                {
                    "recipe_id": i.id,
                    "camera_set": r.image.calibration_profile,
                    "corners": [(float(x), float(y)) for x, y in frame_corners(r.image)],
                    "rotation": r.image.rotation,
                    "size": part_image_size(r),
                }
            )
        return out
