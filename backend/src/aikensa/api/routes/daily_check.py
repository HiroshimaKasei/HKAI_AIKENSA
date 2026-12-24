"""日常点検 (daily check): the 100 mm gauge measured at fixed canvas positions.

The check is a part file with ``kind: daily_check``; each variant is one gauge position (e.g. centre of the
left camera, the seam between the cameras, centre of the right camera). A measurement is an ordinary
inspection of that variant (production cycle: PLC button or POST /api/production/trigger), so results, images
and the MySQL row are stored like any other inspection. This route only gathers the positions and today's
results for the 日常点検 page.
"""

from __future__ import annotations

import math
from datetime import date

from fastapi import APIRouter, Depends
from fastapi.concurrency import run_in_threadpool

from aikensa.api.deps import AppState, get_state
from aikensa.api.routes.parts import _call, _geometry, _insp
from aikensa.api.schemas import DailyCheckOut, DailyGateOut, DailyLastOut, DailyPositionOut, DailyRuleIn
from aikensa.domain.calibration import DEFAULT_SET
from aikensa.engine.part_settings import rect_windows
from aikensa.engine.runner import pitch_spec
from aikensa.runtime.daily_gate import other_models

Pt = tuple[float, float]


def _zone_on_canvas(crop: tuple[int, int, int, int], zone: tuple[int, int, int, int], deg: float) -> list[Pt]:
    """The zone's corners on the canvas: zone inside the crop, the crop turned by ``deg`` around its centre
    (+ = clockwise on screen, as the crop rotation)."""
    x0, y0, w0, h0 = crop
    zx, zy, zw, zh = zone
    cx, cy = x0 + w0 / 2, y0 + h0 / 2
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    pts = [(x0 + zx, y0 + zy), (x0 + zx + zw, y0 + zy), (x0 + zx + zw, y0 + zy + zh), (x0 + zx, y0 + zy + zh)]
    return [
        (round(cx + (x - cx) * c - (y - cy) * s, 1), round(cy + (x - cx) * s + (y - cy) * c, 1))
        for x, y in pts
    ]


router = APIRouter(tags=["daily-check"])


def daily_check(state: AppState) -> DailyCheckOut:
    insp = _insp(state)
    prod = state.runtime.production
    canvas = state.runtime.calibration.cfg.canvas_of(DEFAULT_SET)
    size = (canvas.width, canvas.height)
    infos = [i for i in insp.library.infos() if i.kind == "daily_check" and prod.enabled(i.id)]
    if not infos:
        return DailyCheckOut(
            canvas_size=size,
            problem="no 日常点検 part file (kind: daily_check) is enabled on this station",
        )
    file = infos[0].file
    today = date.today().isoformat()
    positions: list[DailyPositionOut] = []
    profile = None
    for info in (i for i in infos if i.file == file):
        if not info.valid:
            positions.append(
                DailyPositionOut(
                    recipe_id=info.id, name=info.name, rect=None, mm_per_px=0.0, valid=False, error=info.error
                )
            )
            continue
        r = insp.recipe(info.id)
        profile = profile or r.image.calibration_profile
        geo = _geometry(state, info.id)
        crop = geo.image_rect
        windows = rect_windows(r)
        zone_step = next(iter(windows), None)  # the gauge step's window = where the gauge must lie
        zone = windows.get(zone_step) if zone_step else None
        outline = rect = None
        if crop is not None:
            zone = zone or (0, 0, int(crop[2]), int(crop[3]))
            outline = _zone_on_canvas(tuple(int(v) for v in crop), zone, geo.rotation_deg or 0.0)  # type: ignore[arg-type]
            xs, ys = [p[0] for p in outline], [p[1] for p in outline]
            rect = (round(min(xs)), round(min(ys)), round(max(xs) - min(xs)), round(max(ys) - min(ys)))
        spec = pitch_spec(insp.compiled(info.id))
        rows = prod.store.recent(limit=1, recipe_id=info.id, day=today)
        last = None
        if rows and other_models(insp, info.id, rows[0].get("models")):
            rows = []  # the gauge's model changed since (update): the check has to be done again
        if rows:
            row = rows[0]
            values = (row.get("measurements") or {}).get("values") or []
            last = DailyLastOut(
                id=int(row["id"]),
                ts=str(row["ts"]),
                status=str(row["status"]),
                value_mm=None if not values or values[0] is None else float(values[0]),
            )
        positions.append(
            DailyPositionOut(
                recipe_id=info.id,
                name=info.name,
                rect=rect,
                crop=crop,
                crop_outline=geo.outline,
                zone=zone,
                zone_step=zone_step,
                outline=outline,
                mm_per_px=r.mm_per_px,
                spec_mm=spec["spec"][0] if spec and spec["spec"] else None,
                tol_mm=spec["judge_tol"][0] if spec and spec["judge_tol"] else None,
                display_tol_mm=spec["tol"][0] if spec and spec["tol"] else None,
                today=last,
            )
        )
    return DailyCheckOut(file=file, profile=profile, canvas_size=size, positions=positions)


@router.get("/api/daily-check", response_model=DailyCheckOut)
async def get_daily_check(state: AppState = Depends(get_state)) -> DailyCheckOut:
    """The 日常点検 positions of this station (gauge length, tolerance, scale, canvas crop) and today's
    latest measurement at each."""
    return await _call(lambda: daily_check(state))


@router.get("/api/daily-check/status", response_model=DailyGateOut)
async def get_daily_gate(state: AppState = Depends(get_state)) -> DailyGateOut:
    """Is the 日常点検 valid now (every position OK within the hours); is the 検査 button refused?"""
    return DailyGateOut.model_validate(await run_in_threadpool(state.runtime.daily_gate.status))


@router.put("/api/daily-check/rule", response_model=DailyGateOut)
async def put_daily_rule(body: DailyRuleIn, state: AppState = Depends(get_state)) -> DailyGateOut:
    """日常点検 before inspecting on / off and how many hours an OK counts (this PC)."""
    out = await run_in_threadpool(state.runtime.daily_gate.set_rule, body.required, body.hours)
    return DailyGateOut.model_validate(out)
