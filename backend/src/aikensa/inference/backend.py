"""Inference backend interface. Steps call these methods; tests use :class:`FakeBackend`.

Every image passed in is a BGR uint8 array (project rule). A backend converts at its own boundary:
ultralytics takes BGR numpy, SAHI takes RGB numpy. ``ModelHandle.swap_rb`` (legacy parity only) means the
model must see R and B swapped relative to that correct input.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Protocol

import numpy as np

from aikensa.engine.types import Detection


@dataclass(frozen=True)
class ModelHandle:
    name: str  # name inside the recipe ("clip", "katabu", ...)
    path: Path
    sha256: str
    task: str
    swap_rb: bool = False


@dataclass(frozen=True)
class PoseInstance:
    box: Detection
    keypoints: np.ndarray  # (K, 3): x, y, confidence (nan if the model has no keypoint confidence)


@dataclass(frozen=True)
class MaskInstance:
    polygon: np.ndarray  # (N, 2) float: the mask outline in px of the image given to the model
    conf: float


@dataclass(frozen=True)
class ClassProbs:
    names: list[str]
    probs: list[float]

    @property
    def top1(self) -> tuple[str, float]:
        i = int(np.argmax(self.probs))
        return self.names[i], float(self.probs[i])


@dataclass(frozen=True)
class SliceParams:
    slice_hw: tuple[int, int]
    overlap_hw: tuple[float, float]
    image_size: int | None = None
    postprocess: Literal["GREEDYNMM", "NMM", "NMS", "LSNMS"] = "GREEDYNMM"
    match_metric: Literal["IOS", "IOU"] = "IOS"
    match_threshold: float = 0.2
    class_agnostic: bool = True
    standard_pred: bool = False


class InferenceBackend(Protocol):
    name: str

    def detect(
        self, model: ModelHandle, image: np.ndarray, *, conf: float, iou: float | None, imgsz: int | None,
        max_det: int | None,
    ) -> list[Detection]: ...  # fmt: skip

    def detect_sliced(
        self, model: ModelHandle, image: np.ndarray, *, conf: float, params: SliceParams
    ) -> list[Detection]: ...

    def pose(
        self, model: ModelHandle, image: np.ndarray, *, conf: float, iou: float | None, imgsz: int | None,
        max_det: int | None = None,
    ) -> list[PoseInstance]: ...  # fmt: skip

    def segment_masks(
        self, model: ModelHandle, image: np.ndarray, *, conf: float, imgsz: int | None, retina_masks: bool
    ) -> list[MaskInstance]: ...  # one outline per instance found (ultralytics masks.xy)

    def classify(
        self, model: ModelHandle, images: list[np.ndarray], *, imgsz: int | None
    ) -> list[ClassProbs]: ...

    def segment_boxes(
        self, model: ModelHandle, image: np.ndarray, boxes: list[tuple[float, float, float, float]]
    ) -> list[np.ndarray | None]: ...  # SAM: one bool mask (image size) per box prompt (x1, y1, x2, y2)


class BackendUnavailable(RuntimeError):
    """The ML stack is not installed / usable on this PC."""


# ------------------------------------------------------------------------------------------------
# Test backend
# ------------------------------------------------------------------------------------------------
Responder = Callable[..., Any]


@dataclass
class FakeBackend:
    """Scripted outputs per recipe model name. A value is either the result itself or a callable
    ``f(image, **kwargs)`` returning it. ``calls`` records every call (model, method, image shape, kwargs)."""

    detections: dict[str, Any] = field(default_factory=dict)
    poses: dict[str, Any] = field(default_factory=dict)
    segments: dict[str, Any] = field(default_factory=dict)  # a count or a list of MaskInstance
    classes: dict[str, Any] = field(default_factory=dict)
    masks: dict[str, Any] = field(default_factory=dict)  # SAM: f(image, boxes=…) -> one mask per box
    calls: list[dict[str, Any]] = field(default_factory=list)
    name: str = "fake"

    def _get(self, table: dict[str, Any], method: str, model: ModelHandle, image: Any, **kw: Any) -> Any:
        shape = image.shape if isinstance(image, np.ndarray) else [i.shape for i in image]
        self.calls.append({"model": model.name, "method": method, "shape": shape, **kw})
        if model.name not in table:
            raise KeyError(f"FakeBackend has no {method} output for model '{model.name}'")
        v = table[model.name]
        return v(image, **kw) if callable(v) else v

    def detect(self, model, image, *, conf, iou, imgsz, max_det):  # type: ignore[no-untyped-def]
        return list(self._get(self.detections, "detect", model, image, conf=conf, iou=iou, imgsz=imgsz))

    def detect_sliced(self, model, image, *, conf, params):  # type: ignore[no-untyped-def]
        return list(self._get(self.detections, "detect_sliced", model, image, conf=conf, params=params))

    def pose(self, model, image, *, conf, iou, imgsz, max_det=None):  # type: ignore[no-untyped-def]
        kw = {"max_det": max_det} if max_det is not None else {}
        return list(self._get(self.poses, "pose", model, image, conf=conf, imgsz=imgsz, **kw))

    def segment_masks(self, model, image, *, conf, imgsz, retina_masks):  # type: ignore[no-untyped-def]
        out = self._get(self.segments, "segment", model, image, conf=conf, imgsz=imgsz)
        if isinstance(out, int):
            return [MaskInstance(np.zeros((0, 2)), 1.0) for _ in range(out)]
        return [m for m in out if m.conf >= conf]

    def classify(self, model, images, *, imgsz):  # type: ignore[no-untyped-def]
        out = self._get(self.classes, "classify", model, images, imgsz=imgsz)
        return [out] * len(images) if isinstance(out, ClassProbs) else list(out)

    def segment_boxes(self, model, image, boxes):  # type: ignore[no-untyped-def]
        return list(self._get(self.masks, "segment_boxes", model, image, boxes=list(boxes)))
