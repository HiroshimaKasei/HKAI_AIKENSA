"""SAM / SAM 2 checkpoints (Segment Anything): which architecture a file is, without building it.

ultralytics picks the architecture of a SAM checkpoint from the END of its file name (``…sam2_t.pt``). The
model store keeps the uploaded name (``store/<sha>-sam2_t.pt``), so that usually works; a checkpoint uploaded
under another name is recognised from its weights instead (SAM 2: width and depth of the Hiera image encoder)
and the backend loads it through a link named for its architecture (``data/models/compat/<sha>-sam2_t.pt``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

# file names ultralytics knows (ultralytics.models.sam.build.sam_model_map)
ARCH_FILES = (
    "sam_h.pt", "sam_l.pt", "sam_b.pt", "mobile_sam.pt",
    "sam2_t.pt", "sam2_s.pt", "sam2_b.pt", "sam2_l.pt",
    "sam2.1_t.pt", "sam2.1_s.pt", "sam2.1_b.pt", "sam2.1_l.pt",
)  # fmt: skip
# SAM 2 Hiera trunk: (embedding width, number of blocks) -> size
# (blocks per stage: tiny 1-2-7-2, small 1-2-11-2, base+ 2-3-16-3, large 2-6-36-4)
SAM2_SIZES = {(96, 12): "t", (96, 16): "s", (112, 24): "b", (144, 48): "l"}
TRUNK = "image_encoder.trunk."
SAM21_KEY = "no_obj_embed_spatial"  # only in SAM 2.1 weights


def weights_arch(path: Path) -> str | None:
    """The architecture from the weights only (never from the file name); None = not SAM 2."""
    import torch

    try:
        data = torch.load(path, map_location="cpu", weights_only=True)  # a YOLO checkpoint stops here at once
    except Exception:
        return None
    sd = _state_dict(data)
    return arch_from_state_dict(sd) if sd is not None else None


def arch_from_name(name: str) -> str | None:
    return next((k for k in ARCH_FILES if name.endswith(k)), None)


def _state_dict(data: Any) -> dict[str, Any] | None:
    if isinstance(data, dict) and isinstance(data.get("model"), dict):
        data = data["model"]
    return data if isinstance(data, dict) and all(isinstance(k, str) for k in data) else None


def arch_from_state_dict(sd: dict[str, Any]) -> str | None:
    """``sam2_t.pt`` / ``sam2.1_t.pt`` … for a SAM 2 / 2.1 state dict, None for anything else."""
    w = sd.get(TRUNK + "patch_embed.proj.weight")
    if w is None or not hasattr(w, "shape"):
        return None
    blocks = {k.split(".")[3] for k in sd if k.startswith(TRUNK + "blocks.")}
    size = SAM2_SIZES.get((int(w.shape[0]), len(blocks)))
    version = "sam2.1" if SAM21_KEY in sd else "sam2"  # SAM 2.1 added the object-pointer position weights
    return f"{version}_{size}.pt" if size else None


def arch_of(path: Path) -> str | None:
    """The architecture file name of a SAM checkpoint (by name, else by its weights); None = not SAM."""
    return arch_from_name(path.name) or weights_arch(path)


def sam_info(path: Path) -> dict[str, Any] | None:
    """checkpoint_info for a SAM checkpoint (task ``sam``, no classes), None when it is not one."""
    arch = arch_of(path)
    if arch is None:
        return None
    return {
        "task": "sam",
        "names": {},
        "kpt_shape": None,
        "imgsz": 1024,
        "epochs": None,
        "trained_at": None,
        "ultralytics_version": None,
        "needs_compat": False,
        "missing_modules": [],
        "blocking": [],
    }
