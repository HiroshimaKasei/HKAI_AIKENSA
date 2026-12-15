"""Annotated result image (kekka) drawn from a run's outputs, in the one style shared by every part.

Layout: a result banner (status, reason text from config/reasons.yaml, part number / name, unlocated values
such as TOTAL) above the part image. On the image, by output type:

* detections a pitch chain measures - thin ``detect`` boxes;
* NG / uncertain items (classifier outcome, failed per-position check, items of a step whose presence is
  an NG rule) - thick ``ng`` box / dashed ``recheck`` box with the rule's reason text as a tag;
* pitch tables - dimension lines with end ticks, ``ok`` / ``ng`` by the tolerance check, labels ``P3 97.8``
  (NG labels filled, with the spec ``98±1.8``);
* part ends (points) - ``end`` crosshair; side marking (型部) - ``mark`` boxes and diamond points;
* markings (between clips, in a clip / marking order, ``gap_marking``) - ``mark`` boxes with the class name; a
  wrong-colour one ``ng`` with the reason; a missing one a dashed ``ng`` box over the place it was looked in.

The input is never drawn on (it is resized or copied first). Colours and sizes: ``annotate_style``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import cv2
import numpy as np

from aikensa.engine.annotate_style import (
    BGR,
    PALETTE,
    Sizes,
    TextRenderer,
    crosshair,
    diamond,
    fill_rect,
    line,
    polygon,
    rect,
    text_renderer,
)
from aikensa.engine.runner import CompiledRecipe, InspectionResult, final_outcomes
from aikensa.engine.types import (
    Check,
    Classified,
    Detection,
    Detections,
    MarkingFound,
    Measurements,
    PointValue,
    Scalar,
)

_SEVERITY = {"recheck": 1, "NG": 2}
HEIGHT_VIEW_MIN = 240  # px: a clip-height crop smaller than this is enlarged for the 試す view
_TAG_ALL_UP_TO = 3  # more flagged items from one step: only the first is tagged (with "×n")


@dataclass
class _Label:
    ax: int  # anchor point (what the label belongs to)
    ay: int
    lines: list[tuple[str, int]]  # (text, font size)
    fg: BGR
    fill: BGR | None = None  # filled chip (NG / recheck); None = dark panel
    border: BGR | None = None
    below: bool = False  # preferred side


@dataclass
class _Flag:
    det: Detection
    severity: str
    tags: list[str] = field(default_factory=list)


@dataclass
class _Ctx:
    c: CompiledRecipe
    res: InspectionResult
    s: float  # image scale
    z: Sizes
    t: TextRenderer
    lang: str
    oy: int = 0  # rows of label lane above the part (long thin parts)

    def p(self, x: float, y: float) -> tuple[int, int]:
        return round(x * self.s), round(y * self.s) + self.oy

    def rule_text(self, func: str, sid: str, negate: bool = False) -> tuple[str, str] | None:
        """(operator text, status) of the first verdict rule with the term ``[not] func(sid)``."""
        for r in self.c.rules:
            if any((neg, f, t) == (negate, func, sid) for g in r.terms for neg, f, t in g):
                return r.message.get(self.lang) or r.rule.reason, r.rule.status
        return None

    def step_text(self, sid: str) -> str:
        step = next((s for s in self.c.steps if s.cfg.id == sid), None)
        return step.cfg.label.get(self.lang) if step is not None and step.cfg.label else sid


def annotate(
    c: CompiledRecipe, res: InspectionResult, image: np.ndarray, line_width: float = 1.0
) -> np.ndarray:
    """Result banner on top of the (``result_scale``-resized) part image. Returns a new BGR image.
    ``line_width`` scales the lines and boxes (this PC's Settings → 検査画面 value)."""
    cfg = c.recipe.annotate
    s = cfg.result_scale
    body = cv2.resize(image, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) if s != 1 else image.copy()
    if body.ndim == 2:
        body = cv2.cvtColor(body, cv2.COLOR_GRAY2BGR)
    h, w = body.shape[:2]
    t = text_renderer()
    z = Sizes.for_image(w, h, cfg.scale, line_width)
    lane = 0
    wide = Sizes.for_width(w, cfg.scale, line_width)
    if wide.unit > z.unit * 1.2:
        # A long thin part (a weatherstrip, 15:1): sized by its height, the text is unreadable once the image
        # is shown full width. Size it by the width; the labels get a dark lane above and below the part.
        z = wide
        label_h = t.size("P1 0.0", z.font)[1] + t.size("0±0", z.font_small)[1] + 2 * z.pad + z.gap // 2
        lane = z.tick + 2 * z.gap + label_h
        band = np.empty((lane, w, 3), np.uint8)
        band[:] = PALETTE.panel
        body = np.vstack([band, body, band])
    x = _Ctx(c, res, s, z, t, "ja" if t.japanese else "en", lane)
    outs = res.outputs

    _detections(x, body, outs)
    sam_tags = _sam(x, body, outs)
    flags = _flags(x, outs)
    for f in flags:
        d, z = f.det, x.z
        a, b = x.p(d.x1, d.y1), x.p(d.x2, d.y2)
        colour = PALETTE.ng if f.severity == "NG" else PALETTE.recheck
        p0, p1 = (a[0] - z.margin, a[1] - z.margin), (b[0] + z.margin, b[1] + z.margin)
        rect(body, p0, p1, colour, z.box_flag, z.halo, dashed=f.severity != "NG")
    labels, extras = _measurements(x, body, outs, cfg.labels)
    labels.extend(sam_tags)
    labels.extend(_markings(x, body, outs, {_key(f.det) for f in flags}))
    _points(x, body, outs, labels)
    for f in flags:
        if f.tags:
            d = f.det
            fill = PALETTE.ng if f.severity == "NG" else PALETTE.recheck
            ax, ay = x.p(d.cx, d.y2)
            labels.append(
                _Label(ax, ay + x.z.margin, [(" / ".join(f.tags), x.z.font_small)],
                       PALETTE.on_status("NG" if f.severity == "NG" else "RECHECK"), fill, below=True)
            )  # fmt: skip
    _draw_labels(x, body, labels)
    return np.vstack([_banner(x, w, extras), body])


# ------------------------------------------------------------------------------------------------
# What is drawn
# ------------------------------------------------------------------------------------------------
def _detections(x: _Ctx, img: np.ndarray, outs: dict[str, Any]) -> None:
    """Neutral boxes for what the pitch chains measure; side-marking detections in the mark colour."""
    z = x.z
    for step in x.c.steps:
        if not step.cfg.enabled:
            continue
        p: Any = step.params
        sid, colour = None, PALETTE.detect
        if step.cfg.step == "pitch_chain":
            sid = p.chain
        elif step.cfg.step == "marker_pitch":
            sid, colour = p.source, PALETTE.mark
        o = outs.get(sid or "")
        if isinstance(o, Detections):
            for d in o.items:
                rect(img, x.p(d.x1, d.y1), x.p(d.x2, d.y2), colour, z.box, z.halo)


def _key(d: Detection) -> tuple[float, float, float, float]:
    return d.x1, d.y1, d.x2, d.y2


def _markings(
    x: _Ctx, img: np.ndarray, outs: dict[str, Any], flagged: set[tuple[float, float, float, float]]
) -> list[_Label]:
    """Markings: the ones a ``gap_marking`` step found (right colour = mark box, wrong colour = NG box with
    its reason, none = a dashed NG box over the place looked in, with the reason), and the markings of a
    clip / marking order (``class_sequence_check``: the items of its source that are not clips of a pitch
    chain). Items already flagged NG elsewhere (e.g. a wrong colour by a rule) keep that box and tag only."""
    z, tags = x.z, []
    clips = {
        _key(d)
        for step in x.c.steps
        if step.cfg.step == "pitch_chain"
        and isinstance(o := outs.get(getattr(step.params, "chain", "")), Detections)
        for d in o.items
    }
    done: set[tuple[float, float, float, float]] = set()

    def box(d: Detection, colour: BGR, thick: int, text: str, fill: BGR | None = None) -> None:
        k = _key(d)
        if k in done:
            return
        done.add(k)
        if k in flagged:  # its NG box and reason tag are drawn already
            return
        rect(img, x.p(d.x1, d.y1), x.p(d.x2, d.y2), colour, thick, z.halo)
        ax, ay = x.p(d.cx, d.y1)
        fg = PALETTE.on_status("NG") if fill is not None else colour
        tags.append(_Label(ax, ay, [(text, z.font_small)], fg, fill, border=None if fill else colour))

    for step in x.c.steps:
        sid = step.cfg.id
        o = outs.get(sid)
        if not step.cfg.enabled:
            continue
        if isinstance(o, MarkingFound):
            for d in o.items:
                box(d, PALETTE.mark, z.box_flag, d.name)
            rt = x.rule_text("wrong", sid)
            for d in o.wrong_items:
                box(d, PALETTE.ng, z.box_flag, f"{d.name} · {rt[0]}" if rt else d.name, PALETTE.ng)
            if not o.found and not o.wrong_items and o.area is not None:
                x1, y1, x2, y2 = o.area
                p0, p1 = x.p(x1, y1), x.p(x2, y2)
                p0, p1 = (p0[0] + z.margin, p0[1] - z.margin), (p1[0] - z.margin, p1[1] + z.margin)
                rect(img, p0, p1, PALETTE.ng, z.box_flag, z.halo, dashed=True)
                rt = x.rule_text("missing", sid)
                tags.append(
                    _Label((p0[0] + p1[0]) // 2, p1[1], [(rt[0] if rt else x.step_text(sid), z.font_small)],
                           PALETTE.on_status("NG"), PALETTE.ng, below=True)
                )  # fmt: skip
        elif step.cfg.step == "class_sequence_check" and isinstance(o, Check):
            src = outs.get(o.source or "")
            if isinstance(src, Detections):
                for d in src.items:
                    if _key(d) not in clips:
                        box(d, PALETTE.mark, z.box_flag, d.name)
    return tags


def _sam(x: _Ctx, img: np.ndarray, outs: dict[str, Any]) -> list[_Label]:
    """SAM 2 (sam_refine): the border = the enlarged box given to SAM (dashed), the mask outline SAM
    returned and the rectangle the length is measured on. A mask not used: its border in the recheck
    colour."""
    z, tags = x.z, []
    for step in x.c.steps:
        o = outs.get(step.cfg.id)
        if step.cfg.step != "sam_refine" or not isinstance(o, Detections):
            continue
        for sh in o.sam:
            colour = PALETTE.sam if sh.used else PALETTE.recheck
            p0, p1 = x.p(sh.prompt[0], sh.prompt[1]), x.p(sh.prompt[2], sh.prompt[3])
            rect(img, p0, p1, colour, z.box, z.halo, dashed=True)
            if sh.outline:
                polygon(img, [x.p(px, py) for px, py in sh.outline], PALETTE.sam, z.box, 0)
            if sh.rect and sh.used:
                polygon(img, [x.p(px, py) for px, py in sh.rect], PALETTE.end, z.box, z.halo)
            text = "SAM 枠" if x.lang == "ja" else "SAM border"
            if not sh.used:
                text += " (未使用)" if x.lang == "ja" else " (not used)"
            ax, ay = x.p(sh.prompt[0], sh.prompt[1])
            tags.append(_Label(ax, ay, [(text, z.font_small)], colour, border=colour))
    return tags


def _flags(x: _Ctx, outs: dict[str, Any]) -> list[_Flag]:
    """Items that made (or could make) the part NG / RECHECK, one entry per detection."""
    per_step: list[tuple[str, list[tuple[Detection, str]]]] = []
    for step in x.c.steps:
        sid = step.cfg.id
        o = outs.get(sid)
        if not step.cfg.enabled or o is None:
            continue
        items: list[tuple[Detection, str]] = []
        text = None
        if isinstance(o, Classified) and not o.source.endswith(".uncertain"):
            for item, oc in zip(o.items, final_outcomes(outs, sid), strict=False):
                if oc in _SEVERITY:
                    items.append((item.detection, oc))
                    rt = x.rule_text("ng" if oc == "NG" else "recheck", sid)
                    text = rt[0] if rt else x.step_text(sid)
        elif isinstance(o, Check) and step.cfg.step != "count_check":
            src = outs.get(o.source or "")
            if isinstance(src, Detections) and not o.ok:
                rt = x.rule_text("fail", sid)
                sev = "recheck" if rt and rt[1] == "RECHECK" else "NG"
                items = [
                    (src.items[i], sev) for i, ok in enumerate(o.results) if not ok and i < len(src.items)
                ]
                text = rt[0] if rt else x.step_text(sid)
        elif isinstance(o, Detections) and o.items:
            rt = x.rule_text("empty", sid, negate=True) or x.rule_text("missing", sid, negate=True)
            if rt is not None:  # a rule fires when this step finds anything: every item is a problem
                sev = "recheck" if rt[1] == "RECHECK" else "NG"
                items, text = [(d, sev) for d in o.items], rt[0]
        if items and text:
            per_step.append((text, items))

    flags: dict[tuple[float, float, float, float], _Flag] = {}
    for text, items in per_step:
        for i, (d, sev) in enumerate(items):
            f = flags.setdefault((d.x1, d.y1, d.x2, d.y2), _Flag(d, sev))
            if _SEVERITY[sev] > _SEVERITY[f.severity]:
                f.severity = sev
            if len(items) <= _TAG_ALL_UP_TO:
                f.tags.append(text)
            elif i == 0:
                f.tags.append(f"{text} ×{len(items)}")
    return list(flags.values())


def _tolerances(x: _Ctx, sid: str, n: int) -> tuple[list[float], list[float]] | None:
    """Spec and tolerance of the tolerance check on measurement step ``sid``."""
    spec = x.c.recipe.spec
    for step in x.c.steps:
        p: Any = step.params
        if step.cfg.step == "tolerance_check" and p.source == sid:
            shown = p.display_tol if p.display_tol is not None else p.tol  # the operator sees display_tol
            vals = [list(spec.get(v, [])) if isinstance(v, str) else list(v) for v in (p.spec, shown)]
            if len(vals[0]) >= n and len(vals[1]) >= n:
                return [float(v) for v in vals[0]], [float(v) for v in vals[1]]
    return None


def _measurements(
    x: _Ctx, img: np.ndarray, outs: dict[str, Any], with_labels: bool
) -> tuple[list[_Label], list[_Label]]:
    """Dimension lines and their labels; values without geometry (TOTAL) go to the banner."""
    z = x.z
    checks = {o.source: o for o in outs.values() if isinstance(o, Check)}
    labels: list[_Label] = []
    extras: list[_Label] = []
    for sid, o in outs.items():
        if not isinstance(o, Measurements):
            continue
        chk = checks.get(sid)
        tols = _tolerances(x, sid, len(o.values)) if chk is not None else None
        for i, v in enumerate(o.values):
            state = None if chk is None else bool(i < len(chk.results) and chk.results[i])
            colour = PALETTE.neutral if state is None else PALETTE.ok if state else PALETTE.ng
            lines = [(f"{o.labels[i]} {'-' if v is None else f'{v:.1f}'}", z.font)]
            if state is False and tols is not None and i < len(tols[0]):
                lines.append((f"{tols[0][i]:g}±{tols[1][i]:g}", z.font_small))
            seg = o.segments[i] if i < len(o.segments) else None
            if seg is None:
                extras.append(_label(0, 0, lines, state))
                continue
            a, b = x.p(seg[0].x, seg[0].y), x.p(seg[1].x, seg[1].y)
            _dimension(img, a, b, colour, z.line if state is not False else z.line_ng, z)
            if with_labels:
                labels.append(_label((a[0] + b[0]) // 2, min(a[1], b[1]), lines, state))
    return labels, extras


def _label(ax: int, ay: int, lines: list[tuple[str, int]], state: bool | None) -> _Label:
    if state is False:
        return _Label(ax, ay, lines, PALETTE.on_dark, PALETTE.ng)
    if state is True:
        return _Label(ax, ay, lines, PALETTE.ok, border=PALETTE.ok)
    return _Label(ax, ay, lines, PALETTE.text, border=PALETTE.neutral)


def _dimension(
    img: np.ndarray, a: tuple[int, int], b: tuple[int, int], colour: BGR, t: int, z: Sizes
) -> None:
    """Measurement line with perpendicular end ticks."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    n = float(np.hypot(dx, dy)) or 1.0
    nx, ny = -dy / n * z.tick, dx / n * z.tick
    ticks = [((round(p[0] - nx), round(p[1] - ny)), (round(p[0] + nx), round(p[1] + ny))) for p in (a, b)]
    for p0, p1 in [(a, b), *ticks]:
        cv2.line(img, p0, p1, PALETTE.halo, t + 2 * z.halo, cv2.LINE_AA)
    for p0, p1 in [(a, b), *ticks]:
        cv2.line(img, p0, p1, colour, t, cv2.LINE_AA)


def _points(x: _Ctx, img: np.ndarray, outs: dict[str, Any], labels: list[_Label]) -> None:
    """Part ends (crosshair) and side-marking points (diamonds; their own line if no table shows them)."""
    z = x.z
    drawn = {id(seg) for o in outs.values() if isinstance(o, Measurements) for seg in o.segments if seg}
    for sid, o in outs.items():
        if isinstance(o, PointValue) and o.point is not None:
            crosshair(img, x.p(o.point.x, o.point.y), z.marker, PALETTE.end, z.box_flag // 2 + 1, z.halo)
        elif isinstance(o, Scalar) and o.segment is not None:
            a, b = (x.p(q.x, q.y) for q in o.segment)
            if id(o.segment) not in drawn:
                line(img, a, b, PALETTE.mark, z.line, z.halo)
                if o.value is not None:
                    text = f"{x.step_text(sid)} {o.value:.1f}"
                    labels.append(_Label((a[0] + b[0]) // 2, min(a[1], b[1]), [(text, z.font)], PALETTE.mark))
            for q in (a, b):
                diamond(img, q, max(3, z.marker * 2 // 3), PALETTE.mark, z.halo)


# ------------------------------------------------------------------------------------------------
# Labels
# ------------------------------------------------------------------------------------------------
def _label_box(x: _Ctx, lb: _Label) -> tuple[int, int, list[tuple[int, int]]]:
    sizes = [x.t.size(text, size) for text, size in lb.lines]
    w = max(s[0] for s in sizes) + 2 * x.z.pad
    h = sum(s[1] for s in sizes) + 2 * x.z.pad + x.z.gap // 2 * (len(sizes) - 1)
    return w, h, sizes


def _draw_labels(x: _Ctx, img: np.ndarray, labels: list[_Label]) -> None:
    """Place every label next to its anchor without overlaps (above / below, stacked in rows)."""
    z = x.z
    H, W = img.shape[:2]
    placed: list[tuple[int, int, int, int]] = []
    plan = []
    for lb in labels:
        w, h, sizes = _label_box(x, lb)
        cands = []
        for side in ("below", "above") if lb.below else ("above", "below"):
            for row in range(4):
                bx = min(max(0, lb.ax - w // 2), max(0, W - w))
                off = z.tick + z.gap + row * (h + z.gap)
                by = lb.ay - off - h if side == "above" else lb.ay + off
                cands.append((bx, by, row))
        ok = [
            (cx, cy, row)
            for cx, cy, row in cands
            if cy >= 0 and cy + h <= H and not any(_overlap((cx, cy, w, h), r) for r in placed)
        ]
        bx, by, row = ok[0] if ok else (cands[0][0], min(max(0, cands[0][1]), max(0, H - h)), 0)
        placed.append((bx, by, w, h))
        plan.append((lb, bx, by, w, h, sizes, row))
    for lb, bx, by, w, h, _, row in plan:  # leaders under every label
        if row:
            ey = by + h if by + h <= lb.ay else by
            line(img, (lb.ax, lb.ay), (min(max(bx, lb.ax), bx + w), ey), PALETTE.neutral, 1, z.halo)
    for lb, bx, by, w, h, sizes, _ in plan:
        _draw_chip(x, img, bx, by, w, h, lb, sizes)


def _draw_chip(
    x: _Ctx, img: np.ndarray, bx: int, by: int, w: int, h: int, lb: _Label, sizes: list[tuple[int, int]]
) -> None:
    z = x.z
    if lb.fill is not None:
        fill_rect(img, bx, by, bx + w, by + h, lb.fill)
    else:
        fill_rect(img, bx, by, bx + w, by + h, PALETTE.panel, PALETTE.panel_alpha)
    if lb.border is not None:
        cv2.rectangle(img, (bx, by), (bx + w - 1, by + h - 1), lb.border, max(1, z.box), cv2.LINE_AA)
    ty = by + z.pad
    for (text, size), (tw, th) in zip(lb.lines, sizes, strict=True):
        x.t.draw(img, bx + (w - tw) // 2, ty, text, size, lb.fg)
        ty += th + z.gap // 2


def _overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


# ------------------------------------------------------------------------------------------------
# Result banner
# ------------------------------------------------------------------------------------------------
def _banner(x: _Ctx, width: int, extras: list[_Label]) -> np.ndarray:
    z, res, t = x.z, x.res, x.t
    sc = PALETTE.status(res.status)
    band = np.empty((z.banner, width, 3), np.uint8)
    band[:] = PALETTE.panel
    accent = max(2, round(z.unit * 0.08))
    band[-accent:] = sc
    m = round(z.unit * 0.3)
    inner = z.banner - accent

    # status chip
    tw, th = t.size(res.status, z.font_status)
    cw = tw + 2 * round(z.unit * 0.5)
    fill_rect(band, m, m, m + cw, inner - m, sc)
    t.draw(
        band, m + (cw - tw) // 2, (inner - th) // 2, res.status, z.font_status, PALETTE.on_status(res.status)
    )

    # reason + part
    name = x.c.recipe.name.get(x.lang)
    part = res.part_number if name in ("", res.part_number) else f"{res.part_number}  {name}"
    if res.status == "OK":
        rows = [(part, z.font_title, PALETTE.text)]
    else:
        msg = (res.message.get(x.lang) or res.reason or "") + _count_detail(x)
        rows = [(msg, z.font_title, sc), (part, z.font_sub, PALETTE.muted)]
    sizes = [t.size(text, size) for text, size, _ in rows]
    y = (inner - sum(s[1] for s in sizes) - z.gap * (len(rows) - 1)) // 2
    tx = m + cw + round(z.unit * 0.5)
    for (text, size, colour), (_, rh) in zip(rows, sizes, strict=True):
        t.draw(band, tx, y, text, size, colour)
        y += rh + z.gap
    text_right = tx + max(s[0] for s in sizes)

    # values without a place on the image (TOTAL ...), right-aligned
    rx = width - m
    for lb in reversed(extras):
        w, h, lsizes = _label_box(x, lb)
        if rx - w < text_right + m:
            break
        _draw_chip(x, band, rx - w, (inner - h) // 2, w, h, lb, lsizes)
        rx -= w + m
    return band


def _count_detail(x: _Ctx) -> str:
    """'  7 / 9' when the deciding rule is about a single-value check (e.g. the clip count)."""
    rule = next((r for r in x.c.rules if r.rule.reason == x.res.reason), None)
    if rule is None:
        return ""
    for _, func, sid in (term for g in rule.terms for term in g):
        o = x.res.outputs.get(sid)
        if (
            func in ("fail", "count_mismatch")
            and isinstance(o, Check)
            and len(o.expected) == 1
            and o.actual
            and not o.ok
        ):
            return f"  ({o.actual[0]} / {o.expected[0]})"
    return ""


def height_crop(image: np.ndarray, detail: dict[str, Any], axis: str, status: str | None) -> np.ndarray:
    """One clip of a clip-height measurement (試す): the crop the keypoint model saw, the clip box, the
    reference line (yellow, through the point measured from), the keypoint and the measured distance (the
    status colour). ``detail``: an item of ``Measurements.details`` (part-image px)."""
    x1, y1, x2, y2 = (int(v) for v in detail["box"])
    out = image[y1:y2, x1:x2].copy()
    if out.size == 0:
        return np.zeros((HEIGHT_VIEW_MIN, HEIGHT_VIEW_MIN, 3), np.uint8)
    f = max(1.0, HEIGHT_VIEW_MIN / min(out.shape[:2]))
    if f > 1:
        out = cv2.resize(out, None, fx=f, fy=f, interpolation=cv2.INTER_LINEAR)
    h, w = out.shape[:2]
    t = max(1, round(min(h, w) / 160))

    def at(x: float, y: float) -> tuple[int, int]:
        return round((x - x1) * f), round((y - y1) * f)

    c = detail.get("clip")
    if c:
        rect(out, at(c[0], c[1]), at(c[2], c[3]), PALETTE.detect, t, 0)
    ref, kp = detail.get("ref"), detail.get("kp")
    if ref:
        r = at(*ref)
        if axis == "y":
            line(out, (0, r[1]), (w - 1, r[1]), PALETTE.sam, t, t)
        else:
            line(out, (r[0], 0), (r[0], h - 1), PALETTE.sam, t, t)
    if kp and ref:
        k, r = at(*kp), at(*ref)
        end = (k[0], r[1]) if axis == "y" else (r[0], k[1])
        colour = PALETTE.status(status) if status else PALETTE.neutral
        line(out, k, end, colour, t + 1, t)
        crosshair(out, k, 4 * t + 2, colour, t, t)
    return out
