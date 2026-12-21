"""Import from the legacy AGC app (``..\\AIKENSA_AGC``): part files, checkpoints, the results DB.

Read-only on the legacy folder; never reads its ``mysql/id.yaml`` (AGENTS.md rule 9).

- :func:`legacy_parts` builds one :class:`AgcPart` per legacy widget (5..8) from
  ``cameraconfig/part_pos.yaml`` and ``parts_config/AGC/widget_inspection_config.yaml`` (the ``defaults``
  debug bypasses become ``enabled: false`` checks);
- :func:`legacy_models` lists the checkpoints the legacy app loaded (``initialize_model``) with the alias each
  gets in the model registry;
- the results DB: :meth:`aikensa.agc.store.AgcStore.import_legacy`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from aikensa.agc.parts import AgcPart, CenterCheck, PhaseCheck, Reinspection, SideCheck, TrayMarkers
from aikensa.domain.recipe import LocalizedText, ModelRef

PART_POS = Path("cameraconfig/part_pos.yaml")
WIDGETS = Path("parts_config/AGC/widget_inspection_config.yaml")
LEGACY_DB = Path("inspection_results/agc_database_results.db")

# legacy AIKensa.py _set_partNumberUI: PLC part number -> label on the screen
LEGACY_LABELS = {1: "AGC J59J RH", 2: "AGC J59J LH", 3: "AG 910930 RH", 4: "AG 910931 LH"}
SHARED_MODELS = {
    "exist": ("models/WS_ALL_DETECTION.pt", "AGC/exist@current", "classify"),
    "tray": ("models/ARUCO/aruco.pt", "AGC/tray@current", "classify"),
}
# per part (folder models/AGC<part>/): name in the part file -> (file, task)
PART_MODELS = {
    "set_left": ("SET/AGC{p}_SET_LEFT.pt", "pose"),
    "set_right": ("SET/AGC{p}_SET_RIGHT.pt", "pose"),
    "tape_left": ("TAPE/AGC{p}_TAPE_LEFT.pt", "pose"),
    "tape_right": ("TAPE/AGC{p}_TAPE_RIGHT.pt", "pose"),
    # a detection model (class "item"), not a classifier: the legacy classified with it, got no class and
    # so NG on every tile, which is why its centre check always ran "bypassed" (docs/AGC_LEGACY_NOTES.md §6)
    "tape_center": ("TAPE/AGC{p}_TAPE_CENTER_DETECTION.pt", "detect"),
}


def _truthy(v: Any) -> bool:
    """Legacy YAML values as Python saw them (``skip_expected_id_check: tue``: a non-empty string, True)."""
    return bool(v)


def _phase(check: dict[str, Any], cfg: dict[str, Any], bypass: dict[str, bool], prefix: str) -> PhaseCheck:
    has_center = "center" in (cfg.get("models") or {})
    center = None
    if has_center:
        center = CenterCheck(
            enabled=bool(check.get("enable_center", False)) and not bypass["center"],
            model=f"{prefix}_center",
            ok_class=int(check.get("center_ok_class", check.get("center_class_id", 0))),
            tile_width=int(check.get("center_tile_width", 128)),
            overlap_pct=float(check.get("center_overlap_pct", 0)),
            pad=tuple(check.get("center_pad", (0, 0, 0, 0))),  # type: ignore[arg-type]
        )
    return PhaseCheck(
        presence_imgsz=cfg.get("detection_imgsz"),
        crop_from_top=bool(check.get("crop_from_top", False)),
        crop_from_bottom=bool(check.get("crop_from_bottom", True)),
        crop_height=int(check.get("crop_height", 80)),
        trim_left=int(check.get("trim_left", 0)),
        trim_right=int(check.get("trim_right", 0)),
        left_width=int(check.get("left_width", 128)),
        right_width=int(check.get("right_width", 128)),
        yolo_conf=float(check.get("yolo_conf", 0.2)),
        yolo_iou=float(check.get("yolo_iou", 0.5)),
        imgsz_side=int(check.get("yolo_imgsz_side", 384)),
        imgsz_center=int(check.get("yolo_imgsz_center", 256)),
        left=SideCheck(
            enabled=not bypass["left"],
            model=f"{prefix}_left",
            dx_range=tuple(check.get("dx_range_left", (-15.0, 15.0))),  # type: ignore[arg-type]
            pad=tuple(check.get("left_pad", (0, 0, 0, 0))),  # type: ignore[arg-type]
        ),
        right=SideCheck(
            enabled=not bypass["right"],
            model=f"{prefix}_right",
            dx_range=tuple(check.get("dx_range_right", (-15.0, 15.0))),  # type: ignore[arg-type]
            pad=tuple(check.get("right_pad", (0, 0, 0, 0))),  # type: ignore[arg-type]
        ),
        center=center,
        persist_counts=bool(cfg.get("persist_counts", False)),
        iv4_bypass=bool(cfg.get("iv4_bypass", False)),
    )


def legacy_parts(root: Path) -> list[AgcPart]:
    crops = yaml.safe_load((root / PART_POS).read_text(encoding="utf-8")) or {}
    data = yaml.safe_load((root / WIDGETS).read_text(encoding="utf-8")) or {}
    d = data.get("defaults") or {}
    set_bypass = {
        "left": _truthy(d.get("debug_bypass_set_left")),
        "right": _truthy(d.get("debug_bypass_set_right")),
        "center": False,
    }
    tape_bypass = {
        "left": _truthy(d.get("debug_bypass_tape_left")),
        "right": _truthy(d.get("debug_bypass_tape_right")),
        "center": _truthy(d.get("debug_bypass_tape_center")),
    }
    parts = []
    for widget, cfg in sorted((data.get("widgets") or {}).items()):
        widget = int(widget)
        code = widget - 4  # legacy: part number 1..4 -> widget 5..8
        name = str(cfg["part_name"])
        tray = cfg.get("tray") or {}
        tnames = tray.get("crop_names") or {}
        models: dict[str, ModelRef] = {
            "exist": ModelRef(alias=SHARED_MODELS["exist"][1], task="classify"),
            "tray": ModelRef(alias=SHARED_MODELS["tray"][1], task="classify"),
        }
        for role, (_f, task) in PART_MODELS.items():
            models[role] = ModelRef(alias=f"AGC{name}/{role}@current", task=task)  # type: ignore[arg-type]
        disabled = [
            f"{ph}.{side}"
            for ph, b in (("set", set_bypass), ("tape", tape_bypass))
            for side, v in b.items()
            if v
        ]
        parts.append(
            AgcPart(
                id=f"AGC_{name}",
                plc_code=code,
                result_part=widget,
                name=LocalizedText(ja=LEGACY_LABELS.get(code, name), en=LEGACY_LABELS.get(code, name)),
                positions=[tuple(tuple(p) for p in crops[n]) for n in cfg["part_crop_names"]],  # type: ignore[misc]
                tray=TrayMarkers(
                    check=not _truthy(tray.get("skip_expected_id_check", False)),
                    left=tuple(tuple(p) for p in crops[tnames["left"]]),  # type: ignore[arg-type]
                    right=tuple(tuple(p) for p in crops[tnames["right"]]),  # type: ignore[arg-type]
                    expected_ids=tuple(tray.get("expected_ids", (0, 0))),  # type: ignore[arg-type]
                    mismatch_error={int(k): int(v) for k, v in (tray.get("mismatch_ng") or {}).items()},
                    error_on_tape=bool(cfg.get("emit_pallet_error_for_tape", True)),
                ),
                set=_phase(cfg["set"].get("check") or {}, cfg["set"], set_bypass, "set"),
                tape=_phase(cfg["tape"].get("check") or {}, cfg["tape"], tape_bypass, "tape"),
                # re-inspection = the tape checks exactly; its legacy copy is not taken (it had drifted)
                reinspection=Reinspection(
                    persist_counts=bool((cfg.get("reinspection") or {}).get("persist_counts", False))
                ),
                models=models,
                legacy={
                    "source": f"AIKENSA_AGC widget {widget} ({name})",
                    "bypassed_in_legacy": ", ".join(disabled) or "none",
                    "note": "legacy strips: 1771x121 warps resized to 1701x109 (crop_height >= 109: no cut)",
                },
            )
        )
    return parts


def legacy_models(root: Path, parts: list[AgcPart]) -> list[tuple[Path, str]]:
    """(checkpoint file, alias) for every model the parts use; files that do not exist are left out."""
    out: list[tuple[Path, str]] = [(root / f, alias) for f, alias, _t in SHARED_MODELS.values()]
    for p in parts:
        name = p.id.removeprefix("AGC_")
        for role, (f, _task) in PART_MODELS.items():
            out.append((root / "models" / f"AGC{name}" / f.format(p=name), f"AGC{name}/{role}@current"))
    return [(f, a) for f, a in out if f.is_file()]
