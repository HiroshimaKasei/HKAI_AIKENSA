"""Reading ultralytics checkpoints without running them: metadata (class ids / names, task, keypoints,
training size) and a loadable copy of checkpoints that pickled training-only objects.

Some legacy checkpoints (ultralytics 8.4 with custom ``augmentations``) contain pickled ``albumentations``
objects in ``model.args["augmentations"]``; ultralytics then refuses to load them unless that training
library is installed. :func:`compat_copy` writes a copy with only that training setting removed - the
weights are not touched - to ``data/models/compat/<sha>.pt`` (derived data, keyed by the original SHA-256
that every trace records). Any other missing module is an error: the checkpoint needs code we lack.
"""

from __future__ import annotations

import os
import pickle
import types
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# modules that only matter while training; their objects can be dropped from a checkpoint
TRAINING_ONLY = ("albumentations",)
# A class switched off by hand (:func:`class_copy`): its name in the copy starts with this. Nothing finds it.
UNUSED = "unused:"


class CheckpointError(RuntimeError):
    pass


class _Missing:
    """Stands in for an object whose class cannot be imported (only its attributes are kept)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        pass

    def __setstate__(self, state: Any) -> None:
        if isinstance(state, dict):
            self.__dict__.update(state)

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return lambda *a, **k: None


@dataclass
class Checkpoint:
    data: dict[str, Any]
    missing: set[str] = field(default_factory=set)  # "module.Class" that could not be imported

    @property
    def model(self) -> Any:
        ema = self.data.get("ema")
        return ema if ema is not None else self.data.get("model")

    @property
    def needs_compat(self) -> bool:
        return bool(self.missing)

    def blocking(self) -> list[str]:
        return sorted(m for m in self.missing if not m.startswith(TRAINING_ONLY))


def read_checkpoint(path: Path) -> Checkpoint:
    """torch.load on CPU; classes that cannot be imported become placeholders (listed in ``missing``)."""
    import torch
    import ultralytics  # noqa: F401  (its classes must be importable for the model objects)

    missing: set[str] = set()

    class _Unpickler(pickle.Unpickler):
        def find_class(self, module: str, name: str) -> Any:
            try:
                return super().find_class(module, name)
            except (ModuleNotFoundError, AttributeError):
                missing.add(f"{module}.{name}")
                return type(name, (_Missing,), {"__module__": module})

    pm = types.SimpleNamespace(Unpickler=_Unpickler, load=pickle.load, __name__="pickle")
    try:
        data = torch.load(path, map_location="cpu", weights_only=False, pickle_module=pm)
    except Exception as exc:
        raise CheckpointError(f"cannot read {path.name}: {exc}") from exc
    if not isinstance(data, dict) or (data.get("model") is None and data.get("ema") is None):
        raise CheckpointError(f"{path.name} is not an ultralytics checkpoint")
    return Checkpoint(data, missing)


def _strip_training_objects(ck: Checkpoint) -> None:
    for key in ("model", "ema"):
        m = ck.data.get(key)
        args = getattr(m, "args", None)
        if isinstance(args, dict) and args.get("augmentations") is not None:
            args["augmentations"] = None
    ta = ck.data.get("train_args")
    if isinstance(ta, dict) and ta.get("augmentations") is not None:
        ta["augmentations"] = None
    ck.data["optimizer"] = None  # optimizer state is training-only too


def compat_copy(path: Path, sha256: str, cache_dir: Path) -> Path:
    """A loadable copy of a checkpoint that pickled training-only objects (weights unchanged)."""
    import torch

    dest = cache_dir / f"{sha256}.pt"
    if dest.is_file():
        return dest
    ck = read_checkpoint(path)
    if ck.blocking():
        raise CheckpointError(f"{path.name} needs modules that are not installed: {', '.join(ck.blocking())}")
    _strip_training_objects(ck)
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    torch.save(ck.data, tmp)
    again = read_checkpoint(tmp)  # the copy must load without placeholders, or it is not used
    if again.missing:
        tmp.unlink()
        raise CheckpointError(f"{path.name}: could not remove {', '.join(sorted(again.missing))}")
    os.replace(tmp, dest)
    return dest


def class_copy(path: Path, sha256: str, names: dict[int, str | None], dest: Path) -> None:
    """A copy of a checkpoint whose classes have other names (id -> name; None = not used: its detections are
    left out). The weights are the same; the names it was trained with stay in it (``aikensa``)."""
    import torch

    ck = read_checkpoint(path)
    if ck.blocking():
        raise CheckpointError(f"{path.name} needs modules that are not installed: {', '.join(ck.blocking())}")
    if ck.needs_compat:
        _strip_training_objects(ck)
    was = {int(k): str(v) for k, v in ck.model.names.items()}
    first = ck.data.get("aikensa") or {"from": sha256, "names": was}
    new = {i: UNUSED + first["names"][i] if n is None else n for i, n in names.items()}
    if set(new) != set(was):
        raise CheckpointError(f"{path.name}: a name for every class is needed")
    for key in ("model", "ema"):
        if ck.data.get(key) is not None:
            ck.data[key].names = dict(sorted(new.items()))
    ck.data["aikensa"] = first
    dest.parent.mkdir(parents=True, exist_ok=True)
    torch.save(ck.data, dest)
    again = read_checkpoint(dest)  # never use a copy that differs in anything but the names
    a, b = ck.model.state_dict(), again.model.state_dict()
    if (
        again.missing
        or dict(again.model.names) != new
        or a.keys() != b.keys()
        or not all(torch.equal(a[k], b[k]) for k in a)
    ):
        dest.unlink()
        raise CheckpointError(f"{path.name}: the copy with other class names is not the same model")


def _jsonable(v: Any) -> Any:
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    return v if isinstance(v, (int, float, str, bool, type(None))) else str(v)


def checkpoint_info(path: Path) -> dict[str, Any]:
    """What a recipe author needs: task, class id -> name, keypoints, training image size and date. A SAM /
    SAM 2 checkpoint (weights only, no ultralytics model object) is task ``sam``."""
    from ultralytics.nn.tasks import guess_model_task

    from aikensa.inference.sam import sam_info

    try:
        ck = read_checkpoint(path)
    except CheckpointError:
        info = sam_info(path)
        if info is None:
            raise
        return info
    model = ck.model
    if isinstance(model, dict):  # {"model": state dict}: guess_model_task would call it a detect model
        info = sam_info(path)
        if info is not None:
            return info
        raise CheckpointError(f"{path.name} holds only weights (no model): not a model AIKENSA can run")
    every = {int(k): str(v) for k, v in (getattr(model, "names", None) or {}).items()}
    edited = ck.data.get("aikensa") or {}  # class names changed by hand (class_copy)
    yaml_cfg = getattr(model, "yaml", None) or {}
    train = ck.data.get("train_args") or {}
    try:
        task = str(guess_model_task(model))
    except Exception:
        task = str(train.get("task") or "unknown")
    return {
        "task": task,
        "names": {k: v for k, v in every.items() if not v.startswith(UNUSED)},
        "trained_names": {str(k): str(v) for k, v in (edited.get("names") or {}).items()} or None,
        "names_from": edited.get("from"),
        "kpt_shape": _jsonable(yaml_cfg.get("kpt_shape")),
        "imgsz": _jsonable(train.get("imgsz")),
        "epochs": _jsonable(train.get("epochs")),
        "trained_at": _jsonable(ck.data.get("date")),
        "ultralytics_version": _jsonable(ck.data.get("version")),
        "needs_compat": ck.needs_compat,
        "missing_modules": sorted({m.rsplit(".", 1)[0] for m in ck.missing}),
        "blocking": ck.blocking(),
    }
