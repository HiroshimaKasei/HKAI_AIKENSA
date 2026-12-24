"""Setting up a station PC, as a checklist (セットアップ page), and which parts are ready to inspect.

The order is the onboarding order: 1 install (GPU), 2 cameras (which is cam1 / cam2, rotation), 3 lens
calibration per camera, 4 homography (merge) per calibration profile, 5 parts: imported, with working AI
models, crop set on this PC. Every value comes from the same places the pages use; nothing here changes state.
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Any

from aikensa.engine.model_check import part_model_report
from aikensa.engine.part_settings import leftover_fields, load_regions, variant_key

if TYPE_CHECKING:
    from aikensa.runtime.station import StationRuntime

# problems that make a model / class check fail (no_model = the check cannot tell: not a failure)
_CLASS_FAIL = {"unknown_class", "model_unavailable"}


def part_status(rt: StationRuntime) -> list[dict[str, Any]]:
    """Every part of the library: enabled on this station? valid? its models ready? crop / window values
    still on this PC (``local_crop``: from before they moved into the part file, 2026-12-10)?"""
    insp = rt.inspector
    lib = insp.library
    prod = rt.production
    info_cache: dict[str, Any] = {}
    out: list[dict[str, Any]] = []
    for info in lib.infos():
        row: dict[str, Any] = {
            "recipe_id": info.id,
            "part_number": info.part_number,
            "name": info.name,
            "kind": info.kind,
            "draft": info.status == "draft",
            "enabled": prod.enabled(info.id),
            "valid": info.valid,
            "error": info.error,
            "profile": info.profile,
            "models": [],
            "class_problems": 0,
            "class_messages": [],  # the wrong classes by name (not the ones whose model is missing)
            "ready": False,
            "local_crop": False,
            "camera_problem": None,
        }
        if info.valid:
            try:
                reports, checks = part_model_report(insp.registry, insp.compiled(info.id), info_cache)
                row["models"] = [
                    {k: getattr(r, k) for k in ("name", "alias", "task", "status", "problem")}
                    for r in reports
                ]
                row["class_problems"] = sum(1 for c in checks if c.status in _CLASS_FAIL)
                row["class_messages"] = [
                    f"step {c.step}, {c.field}: {c.message}" for c in checks if c.status == "unknown_class"
                ]
                row["ready"] = all(r.status == "ok" for r in reports) and row["class_problems"] == 0
                regions = load_regions(insp.paths, insp.station, info.id.partition("/")[0])
                vk = variant_key(info.id)  # a part's crop is in its part file; values left on this PC
                row["local_crop"] = info.kind == "part" and bool(leftover_fields(regions, vk))
                if (seen := prod.camera_problem(info.id)) is not None:
                    row["camera_problem"] = {
                        "code": seen.code,
                        "cameras": list(seen.cameras),
                        "text": str(seen),
                    }
            except Exception as exc:  # report, never break the page
                row["valid"], row["error"] = False, f"{type(exc).__name__}: {exc}"
        out.append(row)
    return out


@functools.lru_cache(maxsize=1)
def _ml() -> dict[str, Any]:
    from aikensa.inference.environment import ml_report

    return ml_report(run_kernel=True)


def _step(key: str, status: str, items: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {"key": key, "status": status, "items": items, **extra}


def _worst(items: list[dict[str, Any]], empty: str = "todo") -> str:
    if not items:
        return empty
    states = {i["status"] for i in items}
    return "todo" if "todo" in states else "warn" if "warn" in states else "ok"


def setup_status(rt: StationRuntime, *, locked: bool = False) -> dict[str, Any]:
    """``locked``: engineering has a password (設定 → ロック)."""
    steps: list[dict[str, Any]] = []

    # 0 この PC: this PC's station has a name (a development station of config/stations needs none)
    from aikensa.runtime.pc_station import source

    own = source(rt.paths, rt.config.id) == "pc"
    named = bool(rt.config.name.strip())
    pc_state = "ok" if named or not own else "todo"
    steps.append(
        _step(
            "pc",
            pc_state,
            [{"label": rt.config.name or rt.config.id, "status": pc_state, "detail": rt.config.id}],
        )
    )

    # 1 install: the server runs; the GPU (inference works on the CPU too, only slowly)
    ml = _ml()
    gpu = "ok" if ml.get("gpu_ok") else "warn"
    detail = ml.get("device") if ml.get("gpu_ok") else (ml.get("hint") or ml.get("error"))
    steps.append(
        _step(
            "install",
            gpu,
            [
                {"label": "AIKENSA", "status": "ok", "detail": None},
                {"label": "GPU", "status": gpu, "detail": detail},
            ],
        )
    )

    # 2 cameras: roles chosen, running, no problem reported
    st = rt.status()
    problems = st["camera_problems"]
    cams = []
    for c in st["cameras"]:
        mine = [p for p in problems if p["camera_id"] in (c["camera_id"], None)]
        running = c["state"] == "running"
        cams.append(
            {
                "label": c["camera_id"],
                "status": "ok" if running and not mine else "todo",
                "detail": "; ".join(p["detail"] for p in mine) or (None if running else c["state"]),
            }
        )
    if own and rt.camera_lock.locked is False and not rt.config.cameras_decided:
        # a new PC: how many cameras is a choice (設定 → カメラ), then it is locked
        cams.insert(
            0, {"label": "1-8", "status": "todo", "detail": str(len(rt.config.cameras)), "code": "count"}
        )
    steps.append(_step("cameras", _worst(cams), cams))

    # 3 lens calibration of every camera of a camera set
    cal = rt.calibration.status()
    merge = {c["camera_id"] for p in cal["profiles"] for c in p["cameras"]}
    lens = []
    for c in cal["cameras"]:
        if c["camera_id"] not in merge:
            continue
        if c["intrinsics"] is None:
            lens.append({"label": c["camera_id"], "status": "todo", "detail": None})
        else:
            prob = c["intrinsics_problem"]
            rms = c["intrinsics"]["rms_px"]
            lens.append(
                {
                    "label": c["camera_id"],
                    "status": "todo" if prob else "ok",
                    "detail": prob or (None if rms is None else f"RMS {rms:.2f} px"),
                }
            )
    steps.append(_step("lens", _worst(lens), lens))

    # 4 homography of the profiles the station's parts use (else every profile)
    parts = part_status(rt)
    used = {p["profile"] for p in parts if p["enabled"] and p["profile"]}
    homo = []
    for prof in cal["profiles"]:
        if used and prof["name"] not in used:
            continue
        bad = [c for c in prof["cameras"] if not c["present"] or c["problem"]]
        homo.append(
            {
                "label": prof["name"],
                "status": "ok" if prof["ready"] and not bad else "todo",
                "detail": "; ".join(f"{c['camera_id']}: {c['problem'] or 'missing'}" for c in bad) or None,
            }
        )
    have = {p["name"] for p in cal["profiles"]}
    homo += [
        {"label": n, "status": "todo", "detail": "camera set not on this station (Settings: cameras)"}
        for n in sorted(used - have)
    ]
    steps.append(_step("homography", _worst(homo), homo))

    # 5 parts: imported (enabled here), models ready, no crop values left on this PC (part file only). A draft
    # (new part being set up) is not counted: its own checklist is on the part page.
    mine = [p for p in parts if p["enabled"] and not p["draft"]]
    items = []
    for p in mine:
        if not p["valid"]:
            items.append({"label": p["recipe_id"], "status": "todo", "detail": p["error"]})
        elif not p["ready"]:  # short: the モデル page has the details
            ms = p["models"]
            items.append(
                {
                    "label": p["recipe_id"],
                    "status": "todo",
                    "detail": None,
                    "code": "models",
                    "missing": [m["name"] for m in ms if m["status"] == "not_registered"],
                    "broken": [m["name"] for m in ms if m["status"] == "error"],
                    "classes": p["class_problems"],
                }
            )
        elif p["camera_problem"]:
            items.append(
                {
                    "label": p["recipe_id"],
                    "status": "todo",
                    "detail": p["camera_problem"]["code"],
                    "code": "cameras",
                    "missing": p["camera_problem"]["cameras"],
                }
            )
        elif p["local_crop"]:
            items.append({"label": p["recipe_id"], "status": "warn", "detail": None, "code": "leftover"})
        else:
            items.append({"label": p["recipe_id"], "status": "ok", "detail": None})
    steps.append(
        _step(
            "parts",
            _worst(items),
            items,
            counts={
                "enabled": len(mine),
                "ready": sum(1 for p in mine if p["valid"] and p["ready"]),
                "crop": sum(1 for p in mine if p["local_crop"]),
            },
        )
    )

    # 6 a password in front of engineering: advised, inspecting works without
    lock_state = "ok" if locked else "warn"
    steps.append(_step("lock", lock_state, [{"label": "LOCK", "status": lock_state, "detail": None}]))
    return {"station": rt.config.id, "steps": steps, "done": all(s["status"] == "ok" for s in steps)}
