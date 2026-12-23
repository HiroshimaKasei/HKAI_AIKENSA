"""Areas H-M: engineer screens, read only, and the two test commands (docs/ASSISTANT_PLAN.md §5.3).

For outside agents only; a local assistant would not get these areas. Everything that edits (kind E) is
missing on purpose: it belongs to a later phase.
"""

from __future__ import annotations

import shutil
from typing import Any, Literal

import cv2
import numpy as np
from pydantic import BaseModel, Field

from aikensa import __version__
from aikensa.api.routes import parts as part_routes
from aikensa.api.routes.settings import camera_settings
from aikensa.assistant.analyze import pitch_note, pitches
from aikensa.assistant.commands.common import (
    TOLERANCE_NOTE,
    find_part,
    infos,
    need_idle,
    no_paths,
    part_problems,
    pitch_table,
    reason,
    small_jpeg,
)
from aikensa.assistant.commands.read import result_picture, step_view
from aikensa.assistant.core import CommandError, Ctx, Inputs, NoInputs, Result, command
from aikensa.engine.runner import CompiledRecipe
from aikensa.inference.environment import ml_report
from aikensa.runtime.setup_status import part_status, setup_status


def _dump(m: BaseModel) -> dict[str, Any]:
    return m.model_dump(mode="json")


# -- H. parts and recipes ------------------------------------------------------------------------
class PartSettings(Inputs):
    part: str = Field(description="Part id or number")
    section: Literal["summary", "pitch", "area", "windows", "clips", "window_checks", "prompts", "ai"] = (
        Field(
            "summary",
            description="pitch = nominals and tolerances; area = crop; prompts = bundle, packing, timer; "
            "ai = confidence and size per step",
        )
    )


@command("recipes", "R")
def get_part_settings(ctx: Ctx, p: PartSettings) -> dict[str, Any]:
    """Settings of a part as the part page shows them, one section at a time."""
    st = ctx.state
    i = find_part(ctx, p.part)
    rid = i.id
    if p.section == "summary":
        pf, variant = part_routes._part_file(st, rid)
        rec = pf.resolve(variant)
        data: Any = {
            **{k: v for k, v in i.to_json().items() if not k.startswith("thumbnail")},
            "steps": [{"step": s.id, "type": s.step} for s in rec.pipeline],
            "verdict_first": part_check_text(st.runtime.inspector.compiled(rid)),
            "verdict": [{"when": v.when, "reason": reason(ctx, v.reason)} for v in rec.verdict],
        }
    elif p.section == "clips":
        pf, variant = part_routes._part_file(st, rid)
        data = _dump(part_routes._chain_view(st, rid, pf, variant, None))
    else:
        fn = {
            "pitch": part_routes._pitch,
            "area": part_routes._geometry,
            "windows": part_routes._regions,
            "window_checks": part_routes._window_checks,
            "prompts": part_routes._operator,
            "ai": part_routes._inference,
        }[p.section]
        data = _dump(fn(st, rid))
        if p.section == "pitch":
            data = _pitch_settings(data)
    data.pop("file", None)  # where this PC keeps its own values: a path, of no use to an agent
    return {"part": rid, "section": p.section, "settings": no_paths(ctx, data)}


def _pitch_settings(d: dict[str, Any]) -> dict[str, Any]:
    """The pitch card as one row per pitch. The part file's own tolerances only where this PC uses others."""
    out = {
        "pitches": pitch_table(d["table"]),
        "note": TOLERANCE_NOTE,
        "this_pc_uses_its_own_tolerances": d["local_judge_tol"] or d["local_display_tol"],
        **{k: d[k] for k in ("part_file", "applies_to", "nominal_backups")},
    }
    if out["this_pc_uses_its_own_tolerances"]:
        out |= {k: v for k, v in d.items() if k.startswith("file_")}
    return out


def part_check_text(c: CompiledRecipe) -> str | None:
    if c.part_check is None:
        return None
    ends = [s.cfg.id for s in c.part_check.ends]
    return (
        "before the rules below, for every part: the reason is PART_NOT_FOUND when "
        + (f"an end is not found ({', '.join(ends)}) or " if ends else "")
        + f"nothing is found at all ({', '.join(s.cfg.id for s in c.part_check.finders)})"
    )


class TestPart(Inputs):
    part: str = Field(description="Part id or number")
    result_id: int | None = Field(
        None, ge=1, description="Use the stored raw picture of this result; null = the cameras now"
    )


def _test(ctx: Ctx, p: TestPart) -> tuple[str, Any, bytes | None]:
    """Run the recipe on a picture: nothing is counted, stored or signalled."""
    need_idle(ctx)  # production first: the GPU is shared
    rid = find_part(ctx, p.part).id
    insp = ctx.state.runtime.inspector
    recipe = insp.compiled(rid).recipe
    if p.result_id is not None:
        r = ctx.state.runtime.results.inspection(p.result_id)
        if r is None:
            raise CommandError("not_found", f"there is no result {p.result_id}")
        img = cv2.imdecode(np.frombuffer(result_picture(ctx, r, raw=True), np.uint8), cv2.IMREAD_COLOR)
    else:
        img = part_routes._test_image(ctx.state, recipe, rid, "canvas", None, "part", b"")
    res, annotated = insp.inspect(rid, img, with_image=True)
    return rid, res, None if annotated is None else small_jpeg(annotated)


@command("recipes", "T")
def test_part(ctx: Ctx, p: TestPart) -> Result:
    """Test a part on the cameras' picture now, or on the raw picture of an old result. Returns the verdict,
    pitches and steps. Nothing is counted or stored."""
    rid, res, jpg = _test(ctx, p)
    d = part_routes.InspectionOut.model_validate(res.to_json()).model_dump(mode="json")
    data = {
        "part": rid,
        "stored": False,
        "status": d["status"],
        "reason": reason(ctx, d["reason"]),
        "pitches": pitches(d["measurements"]),
        "pitch_note": pitch_note(d["measurements"]),
        "steps": [step_view(t) for t in d["trace"]],
        "duration_ms": d["duration_ms"],
    }
    return Result(data, jpg)


# -- I. models -----------------------------------------------------------------------------------
class OptionalPart(Inputs):
    part: str | None = Field(None, description="Part id or number; null = every part")


@command("models", "R")
def get_model_status(ctx: Ctx, p: OptionalPart) -> dict[str, Any]:
    """Are the AI models linked, loadable and of the right classes? Without part: how many parts are ready and
    what is wrong with the others. With part: every model of that part."""
    rows = part_status(ctx.state.runtime)
    if p.part is None:
        bad = [r for r in rows if not r["ready"]]
        return {
            "parts": len(rows),
            "ready": len(rows) - len(bad),
            "not_ready": [_model_row(ctx, r) for r in bad],
            "note": "give part to see every model of one part",
        }
    want = find_part(ctx, p.part).id
    row = next(r for r in rows if r["recipe_id"] == want)
    models = [{k: m[k] for k in ("name", "alias", "task", "status")} for m in row["models"]]
    return {"ready": row["ready"], **_model_row(ctx, row), "models": models}


def _model_row(ctx: Ctx, r: dict[str, Any]) -> dict[str, Any]:
    out = {"recipe_id": r["recipe_id"], "part_number": r["part_number"], "name": r["name"]}
    if r["draft"]:
        out["draft"] = True  # a new part still being set up
    if not r["enabled"]:
        out["used_on_this_station"] = False
    return {**out, "problems": no_paths(ctx, part_problems(r))}


@command("models", "R")
def list_models(ctx: Ctx, p: NoInputs) -> dict[str, Any]:
    """Every AI model on this PC, newest first, and which part slots use it."""
    reg = ctx.state.runtime.inspector.registry
    rows = sorted(reg.entries(), key=lambda e: e.added_at, reverse=True)
    return {"models": [_dump(part_routes._detail(reg, e)) for e in rows]}


# -- J. detection viewer -------------------------------------------------------------------------
class RunDetection(TestPart):
    step: str | None = Field(None, description="Only this step's detections (step id); null = all steps")


@command("detection", "T")
def run_detection(ctx: Ctx, p: RunDetection) -> Result:
    """Run a part's AI and return every detection with box, class and confidence. Nothing is stored."""
    rid, res, jpg = _test(ctx, p)
    trace = part_routes.InspectionOut.model_validate(res.to_json()).model_dump(mode="json")["trace"]
    steps = [
        {"step": t["id"], "type": t["step"], "ms": t["ms"], "error": t["error"], "output": t["output"]}
        for t in trace
        if p.step in (None, t["id"])
    ]
    if not steps:
        raise CommandError("not_found", f"{rid} has no step '{p.step}'", steps=[t["id"] for t in trace])
    return Result({"part": rid, "image_size": list(res.image_size), "steps": steps}, jpg)


# -- K. data acquisition -------------------------------------------------------------------------
@command("acquisition", "R")
def get_acquisition(ctx: Ctx, p: NoInputs) -> dict[str, Any]:
    """データ収集: what is saved, into which folder, and the newest pictures."""
    acq = ctx.state.runtime.acquisition
    s = acq.settings()
    return {
        "settings": s.model_dump(mode="json", exclude={"root"}),
        "folder": str(acq.target(s)),
        "captures_since_start": acq.count,
        "plc_button_captures": acq.armed(),
        "newest": [dict(f) for f in acq.recent(10)],
    }


# -- L. calibration and I/O ----------------------------------------------------------------------
@command("calibration", "R")
def get_calibration_status(ctx: Ctx, p: NoInputs) -> dict[str, Any]:
    """Lens calibration per camera and homography: done, when, error, problem."""
    return ctx.state.runtime.calibration.status()


class Camera(Inputs):
    camera: str = Field(description="camera id, e.g. cam1 (get_status lists them)")


@command("calibration", "R")
def get_lens_quality(ctx: Ctx, p: Camera) -> dict[str, Any]:
    """How well the lens calibration of a camera fits and which image areas it covers. The first call takes
    a few seconds."""
    return ctx.state.runtime.calibration.lens_quality(p.camera)


@command("calibration", "R")
def get_io_state(ctx: Ctx, p: NoInputs) -> dict[str, Any]:
    """PLC inputs and outputs and the connection. Outputs can never be set by an agent."""
    io = ctx.state.runtime.io
    if io is None:
        return {"io": None}
    return {"io": {k: v for k, v in io.describe().items() if k != "driver_info"}}


# -- M. settings, setup, system ------------------------------------------------------------------
@command("system", "R")
def get_setup_checklist(ctx: Ctx, p: NoInputs) -> dict[str, Any]:
    """セットアップ: what is done and what is still missing on this PC."""
    return setup_status(ctx.state.runtime, locked=ctx.state.lock.password_set)


class SettingsSection(Inputs):
    section: Literal["display", "metrics", "images", "plc", "cameras", "mysql", "sam"]


@command("system", "R")
def get_settings(ctx: Ctx, p: SettingsSection) -> dict[str, Any]:
    """Values of one tab of the settings page. Logins and server addresses are never included."""
    rt = ctx.state.runtime
    data: Any
    if p.section == "display":
        data = rt.display_settings()
    elif p.section == "metrics":
        data = rt.metrics_settings()
    elif p.section == "images":
        data = rt.image_retention.settings()
    elif p.section == "plc":
        hide = ("host", "port", "address")
        data = {k: v for k, v in rt.io_timing().items() if not any(h in k for h in hide)}
    elif p.section == "cameras":
        data = _dump(camera_settings(ctx.state))
    elif p.section == "mysql":
        my = rt.mysql_status()
        data = {"enabled": rt.config.mysql.enabled, "state": my["state"], "waiting_to_be_sent": my["pending"]}
    else:
        data = {k: v for k, v in rt.sam.state().items() if k != "job"}
    return {"section": p.section, "settings": data}


@command("system", "R")
def get_system_info(ctx: Ctx, p: NoInputs) -> dict[str, Any]:
    """Version of AIKENSA, GPU, free disk space, number of parts."""
    disk = shutil.disk_usage(ctx.state.runtime.paths.data_dir)
    ml = ml_report(run_kernel=False)
    keys = ("torch", "ultralytics", "cuda_available", "device", "memory_gb", "error")
    return {
        "version": __version__,
        "station": {"id": ctx.state.station.id, "name": ctx.state.runtime.config.name},
        "gpu": {k: ml[k] for k in keys},
        "disk_gb": {"free": round(disk.free / 2**30, 1), "total": round(disk.total / 2**30, 1)},
        "parts": len(infos(ctx)),
    }
