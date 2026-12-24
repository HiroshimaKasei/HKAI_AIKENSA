"""What another number of cameras, or other camera sets, does to the parts of this PC (設定 → カメラ).

A crop is a place on the canvas of its camera set, so the parts keep working as long as the canvas px of their
set mean the same place. Therefore a set that parts use can only take a board with the same canvas (the long
boards for 3 to 8 cameras); any other board means a new set beside it. What a change does to each part is
worked out before it is saved.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from aikensa.calibration.board_options import option_of
from aikensa.domain.calibration import (
    DEFAULT_SET,
    BoardOption,
    BoardSpec,
    CalibrationConfig,
    CameraSet,
    CanvasSpec,
)
from aikensa.domain.recipe import ImageSource
from aikensa.domain.station import StationConfig

if TYPE_CHECKING:
    from aikensa.runtime.station import StationRuntime


@dataclass
class SetUsers:
    parts: list[str] = field(default_factory=list)  # recipe ids, drafts too
    layouts: list[str] = field(default_factory=list)  # layout ids


@dataclass(frozen=True)
class Effect:
    """A part (layout, gauge) that does not work as before after the change."""

    kind: Literal["part", "layout", "gauge"]
    id: str
    # camera_set: its set is gone; camera_gone: it needs ``cameras``; unknown: a camera leaves its set, which
    # has no calibration to tell from; moved: the canvas is another one, its place has to be set again
    code: Literal["camera_set", "camera_gone", "unknown", "moved"]
    cameras: tuple[str, ...] = ()


@dataclass(frozen=True)
class SetWish:
    """A camera set as asked for on the Settings page."""

    name: str
    label: str | None
    cameras: list[str]
    board: str | None = None  # key of the catalogue; None = the board it has
    square_mm: float | None = None  # measured; None = as it is


def set_users(rt: StationRuntime) -> dict[str, SetUsers]:
    """Which parts and layouts are cut from which camera set (also from one that is not on this PC)."""
    out: dict[str, SetUsers] = defaultdict(SetUsers)
    for i in rt.inspector.library.infos():
        if i.kind == "part" and i.valid and i.profile:
            out[i.profile].parts.append(i.id)
    for layout in rt.layouts.all()[0]:
        for name in dict.fromkeys(p.camera_set for p in layout.positions):
            out[name].layouts.append(layout.id)
    return dict(out)


def wanted_sets(
    cal: CalibrationConfig,
    wishes: list[SetWish],
    all_before: list[str],
    all_cameras: list[str],
    options: list[BoardOption],
    users: dict[str, SetUsers],
) -> list[CameraSet]:
    """The camera sets to write into the station file. A set keeps its board unless another one is chosen.
    ``all_before`` / ``all_cameras``: the cameras of the PC before and after the change."""
    out = []
    for w in wishes:
        was = cal.camera_set(w.name)
        canvas = was.canvas if was else None
        board = was.template_board if was else None
        now_canvas, now_board = canvas or cal.canvas, board or cal.template_board
        n = len(w.cameras)
        if w.board is not None:
            o = next((x for x in options if x.key == w.board), None)
            if o is None:
                raise ValueError(f"unknown board '{w.board}'")
            lo, hi = o.cameras
            has_it = option_of(options, now_board, now_canvas) is o
            before = len(cal.set_cameras(w.name, all_before)) if has_it else 0
            if n > max(hi, before) or (n < lo and not has_it):
                raise ValueError(
                    f"camera set '{w.name}': the board '{o.label.ja}' is for {lo} to {hi} cameras, not {n}"
                )
            new = o.canvas_for(min(max(n, lo), hi))
            if w.name in users and new.same_place(now_canvas):  # never shorter under a crop
                new = new.model_copy(update={"width": max(new.width, now_canvas.width)})
            if not has_it:
                canvas, board = new, o.board_for_set()
                now_board = board
            elif new.width != now_canvas.width:
                canvas = now_canvas.model_copy(update={"width": new.width})
        if w.square_mm is not None and w.square_mm != now_board.printed_square_mm:
            board = now_board.model_copy(update={"printed_square_mm": w.square_mm})
        s = CameraSet(name=w.name, label=w.label, cameras=w.cameras, canvas=canvas, template_board=board)
        plain = s.label is None and s.canvas is None and s.template_board is None
        if not (s.name == DEFAULT_SET and plain and s.cameras == all_cameras):  # that one always exists
            out.append(s)
    return out


def boards_for(
    cfg: CalibrationConfig, name: str, options: list[BoardOption], used: bool
) -> list[BoardOption]:
    """The boards a set can take: every one, or under crops only those with the same canvas."""
    return [o for o in options if not used or o.canvas.same_place(cfg.canvas_of(name))]


def _place(rt: StationRuntime, cal: CalibrationConfig, name: str) -> tuple[CanvasSpec, BoardSpec] | None:
    """Canvas and board of a set: on this PC now, else as it was calibrated here before (None = never)."""
    if name in cal.profile_names:
        return cal.canvas_of(name), cal.board_of(name)
    prof = rt.calibration.store.load_profile(name)
    return None if prof is None else (prof.canvas, prof.template_board or cal.template_board)


def _moved(rt: StationRuntime, old: CalibrationConfig, new: CalibrationConfig, name: str) -> bool:
    """The canvas px of this set mean another place than before."""
    was = _place(rt, old, name)
    return was is not None and not was[0].same_place(new.canvas_of(name))


def _other_board(rt: StationRuntime, old: CalibrationConfig, new: CalibrationConfig, name: str) -> bool:
    was = _place(rt, old, name)
    return was is not None and not was[1].same_layout(new.board_of(name))


def check_places(
    rt: StationRuntime, old: CalibrationConfig, new: CalibrationConfig, users: dict[str, SetUsers]
) -> None:
    """Refuses another board or canvas under the crops of parts: their numbers would mean another place."""
    for name in new.profile_names:
        u = users.get(name)
        if u is not None and _moved(rt, old, new, name):
            who = ", ".join([*u.parts, *u.layouts][:3])
            raise ValueError(
                f"camera set '{name}' is used by {len(u.parts) + len(u.layouts)} part(s) / layout(s) "
                f"({who} …): its board cannot be changed. Add a camera set for the other board and move the "
                "parts to it"
            )


def effects(
    rt: StationRuntime, old: StationConfig, new: StationConfig, users: dict[str, SetUsers]
) -> tuple[list[Effect], int]:
    """(what no longer works as before, how many parts stay as they are)."""
    from aikensa.runtime.layouts import canvas_quad, place

    out: list[Effect] = []
    kept = 0
    insp = rt.inspector

    def crop(
        kind: Literal["part", "layout", "gauge"], item: str, name: str, image: ImageSource, part: str
    ) -> Effect | None:
        if name not in new.calibration.profile_names:
            return Effect(kind, item, "camera_set")
        stay = new.set_camera_ids(name)
        gone = [c for c in old.set_camera_ids(name) if c not in stay]
        if name not in old.calibration.profile_names or not gone:
            return None
        p = rt.calibration.crop_problem(name, canvas_quad(image), part, cameras=stay)
        if p is None or p.code == "not_calibrated":  # that was so before
            return None
        if p.code == "no_calibration":
            return Effect(kind, item, "unknown", tuple(gone))
        return Effect(kind, item, "camera_gone", p.cameras)

    for name, u in users.items():
        for part in u.parts:
            e = crop("part", part, name, insp.recipe(part).image, part)
            out += [e] if e else []
            kept += e is None
    for layout in rt.layouts.all()[0]:
        for p in layout.positions:
            try:
                image = place(insp.recipe(p.part).image, p)
            except Exception:  # a part that is gone or broken: shown in the 検査ビルダー
                continue
            if (e := crop("layout", layout.id, p.camera_set, image, p.part)) is not None:
                out.append(e)
                break
    moved = _moved(rt, old.calibration, new.calibration, DEFAULT_SET)
    gauges: dict[str, Effect] = {}  # 日常点検, one line per gauge file: measured on the main set
    for i in insp.library.infos():
        if i.kind == "daily_check" and i.valid and i.file not in gauges:
            image = insp.recipe(i.id).image
            e = (
                Effect("gauge", i.file, "moved")
                if moved
                else crop("gauge", i.file, i.profile or DEFAULT_SET, image, i.id)
            )
            if e is not None:
                gauges[i.file] = e
    out += [gauges[f] for f in sorted(gauges)]
    return out, kept


def to_calibrate(rt: StationRuntime, old: StationConfig, new: StationConfig) -> list[tuple[str, list[str]]]:
    """(set, cameras) that need a homography after the change."""
    out = []
    for name in new.calibration.profile_names:
        cal = old.calibration, new.calibration
        fresh = _moved(rt, *cal, name) or _other_board(rt, *cal, name)
        prof = None if fresh else rt.calibration.store.load_profile(name)
        need = [c for c in new.set_camera_ids(name) if prof is None or c not in prof.cameras]
        if need:
            out.append((name, need))
    return out
