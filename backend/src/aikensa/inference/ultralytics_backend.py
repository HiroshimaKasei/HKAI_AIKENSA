"""Ultralytics (YOLO) + SAHI backend. Imported lazily: needs the ``ml`` extra and a ``torch-*`` build."""

from __future__ import annotations

import functools
import logging
import os
import shutil
import threading
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from aikensa.engine.types import Detection
from aikensa.inference.backend import (
    BackendUnavailable,
    ClassProbs,
    MaskInstance,
    ModelHandle,
    PoseInstance,
    SliceParams,
)
from aikensa.inference.checkpoint import TRAINING_ONLY, UNUSED, compat_copy
from aikensa.inference.environment import prepare_ultralytics

log = logging.getLogger(__name__)


def _bgr_for_model(image: np.ndarray, model: ModelHandle) -> np.ndarray:
    """ultralytics expects BGR numpy; ``swap_rb`` reproduces legacy callers that passed RGB."""
    return np.ascontiguousarray(image[:, :, ::-1]) if model.swap_rb else image


def _switched_off(names: Any) -> list[str]:
    """The classes of a loaded model that are not used (checkpoint.class_copy)."""
    every = names.values() if isinstance(names, dict) else names or []
    return [str(n) for n in every if str(n).startswith(UNUSED)]


def _missing_module(exc: BaseException) -> str | None:
    """Top-level name of the module a load failed on (also when wrapped by another exception)."""
    seen: list[BaseException] = [exc]
    while seen:
        e = seen.pop()
        if isinstance(e, ModuleNotFoundError):
            return (e.name or "").split(".")[0]
        seen += [x for x in (*e.args, e.__cause__, e.__context__) if isinstance(x, BaseException)]
    return None


def _retry_out_of_memory(fn: Any) -> Any:
    """Out of GPU memory: whoever else uses the GPU (the local AI assistant) is closed and the same step runs
    once more. Without the assistant, or a second time, the error stays what it is."""

    @functools.wraps(fn)
    def run(self: UltralyticsBackend, *args: Any, **kw: Any) -> Any:
        try:
            return fn(self, *args, **kw)
        except Exception as exc:
            if type(exc).__name__ != "OutOfMemoryError" or self.on_out_of_memory is None:
                raise
            log.warning("out of GPU memory: %s", exc)
            if not self.on_out_of_memory():
                raise
        self.free_cache()  # outside the except block: the traceback holds the failed step's memory
        return fn(self, *args, **kw)

    return run


class UltralyticsBackend:
    name = "ultralytics"
    on_out_of_memory: Callable[[], bool] | None = None  # frees GPU memory; True = something was freed

    def __init__(
        self,
        device: str = "cuda:0",
        half: bool = False,
        config_dir: Path | None = None,
        compat_dir: Path | None = None,
    ) -> None:
        self.compat_dir = compat_dir
        if config_dir is not None:
            prepare_ultralytics(config_dir)
        try:
            import torch
            import ultralytics  # noqa: F401
        except ImportError as exc:
            raise BackendUnavailable(
                "ultralytics / torch are not installed (run scripts\\setup.ps1, which installs the ml extra)"
            ) from exc
        if device.startswith("cuda") and not torch.cuda.is_available():
            raise BackendUnavailable(
                f"device '{device}' requested but CUDA is not available (aikensa ml check)"
            )
        self.device = device
        self.half = half and device.startswith("cuda")
        self._models: dict[tuple[str, str], Any] = {}
        self._sahi: dict[tuple[str, float, int | None], Any] = {}
        self._lock = threading.Lock()  # models are not thread-safe; one inference at a time

    # -- loading ---------------------------------------------------------------------------------
    def _load(self, model: ModelHandle, load: Any) -> Any:
        """load(path); a checkpoint that pickled training-only objects is loaded from its compat copy."""
        try:
            return load(model.path)
        except Exception as exc:  # SAHI wraps the ModuleNotFoundError in a TypeError
            root = _missing_module(exc)
            if root not in TRAINING_ONLY or self.compat_dir is None:
                raise
            path = compat_copy(model.path, model.sha256, self.compat_dir)
            log.warning(
                "%s pickled %s objects (training only): loading the compat copy", model.path.name, root
            )
            return load(path)

    def _yolo(self, model: ModelHandle) -> Any:
        key = (model.sha256, model.task)
        m = self._models.get(key)
        if m is None:
            from ultralytics import YOLO

            log.info("loading %s model %s (%s)", model.task, model.path.name, model.sha256[:12])
            m = self._load(model, lambda p: YOLO(str(p), task=model.task))
            self._models[key] = m
        return m

    def _sahi_model(self, model: ModelHandle, conf: float, image_size: int | None) -> Any:
        key = (model.sha256, conf, image_size)
        m = self._sahi.get(key)
        if m is None:
            from sahi import AutoDetectionModel

            log.info("loading SAHI model %s conf=%s imgsz=%s", model.path.name, conf, image_size)
            m = self._load(
                model,
                lambda p: AutoDetectionModel.from_pretrained(
                    model_type="ultralytics",
                    model_path=str(p),
                    confidence_threshold=conf,
                    device=self.device,
                    image_size=image_size,
                ),
            )
            self._sahi[key] = m
        return m

    def _predict(self, model: ModelHandle, source: Any, **kw: Any) -> list[Any]:
        kw = {k: v for k, v in kw.items() if v is not None}
        yolo = self._yolo(model)
        if off := _switched_off(yolo.names):  # left out before overlapping boxes are merged, not after
            kw["classes"] = [int(i) for i, n in yolo.names.items() if n not in off]
        return list(yolo.predict(source, device=self.device, half=self.half, verbose=False, **kw))

    def release(self, keep: Collection[str]) -> int:
        """Forget the loaded models except those with these SHA-256; returns how many. They load again when
        a part needs them."""
        with self._lock:
            old = [k for k in self._models if k[0] not in keep]
            sliced = [k for k in self._sahi if k[0] not in keep]
            for k in old:
                del self._models[k]
            for k3 in sliced:
                del self._sahi[k3]
        if old or sliced:
            self.free_cache()
        return len(old) + len(sliced)

    def free_cache(self) -> None:
        """Give GPU memory that torch keeps for itself back to the other programs."""
        import gc

        import torch

        with self._lock:
            gc.collect()
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

    # -- tasks -----------------------------------------------------------------------------------
    @staticmethod
    def _boxes(result: Any) -> list[Detection]:
        boxes = result.boxes
        if boxes is None or len(boxes) == 0:
            return []
        xyxy = boxes.xyxy.cpu().numpy().tolist()
        xywh = boxes.xywh.cpu().numpy().tolist()
        cls = boxes.cls.cpu().numpy().astype(int).tolist()
        conf = boxes.conf.cpu().numpy().tolist()
        names = result.names
        return [
            Detection(b[0], b[1], b[2], b[3], c, str(names.get(c, c)), s, w[0], w[1])
            for b, w, c, s in zip(xyxy, xywh, cls, conf, strict=True)
        ]

    @_retry_out_of_memory
    def detect(self, model, image, *, conf, iou, imgsz, max_det):  # type: ignore[no-untyped-def]
        with self._lock:
            res = self._predict(
                model, _bgr_for_model(image, model), conf=conf, iou=iou, imgsz=imgsz, max_det=max_det
            )
        return self._boxes(res[0]) if res else []

    @_retry_out_of_memory
    def detect_sliced(self, model: ModelHandle, image: np.ndarray, *, conf: float, params: SliceParams):  # type: ignore[no-untyped-def]
        from sahi.predict import get_sliced_prediction

        # SAHI takes RGB (and flips back to BGR for ultralytics); swap_rb = legacy fed BGR instead
        rgb = image if model.swap_rb else cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        with self._lock:
            det_model = self._sahi_model(model, conf, params.image_size)
            res = get_sliced_prediction(
                rgb,
                det_model,
                slice_height=params.slice_hw[0],
                slice_width=params.slice_hw[1],
                overlap_height_ratio=params.overlap_hw[0],
                overlap_width_ratio=params.overlap_hw[1],
                perform_standard_pred=params.standard_pred,
                postprocess_type=params.postprocess,
                postprocess_match_metric=params.match_metric,
                postprocess_match_threshold=params.match_threshold,
                postprocess_class_agnostic=params.class_agnostic,
                exclude_classes_by_name=_switched_off(det_model.model.names) or None,
                verbose=0,
            )
        out = []
        for p in res.object_prediction_list:
            b = p.bbox
            # legacy get_center(): minx + (maxx - minx) / 2
            out.append(
                Detection(
                    float(b.minx),
                    float(b.miny),
                    float(b.maxx),
                    float(b.maxy),
                    int(p.category.id),
                    str(p.category.name),
                    float(p.score.value),
                    b.minx + (b.maxx - b.minx) / 2,
                    b.miny + (b.maxy - b.miny) / 2,
                )
            )
        return out

    @_retry_out_of_memory
    def pose(self, model, image, *, conf, iou, imgsz, max_det=None):  # type: ignore[no-untyped-def]
        with self._lock:
            res = self._predict(
                model, _bgr_for_model(image, model), conf=conf, iou=iou, imgsz=imgsz, max_det=max_det
            )
        if not res or res[0].keypoints is None or res[0].keypoints.xy is None:
            return []
        r = res[0]
        boxes = self._boxes(r)
        xy = r.keypoints.xy.cpu().numpy()
        kc = r.keypoints.conf
        kconf = kc.cpu().numpy() if kc is not None else np.full(xy.shape[:2], np.nan)
        return [
            PoseInstance(box, np.concatenate([xy[i], kconf[i][:, None]], axis=1))
            for i, box in enumerate(boxes)
            if i < len(xy) and xy.shape[1] > 0
        ]

    @_retry_out_of_memory
    def segment_masks(self, model, image, *, conf, imgsz, retina_masks):  # type: ignore[no-untyped-def]
        with self._lock:
            res = self._predict(
                model, _bgr_for_model(image, model), conf=conf, imgsz=imgsz, retina_masks=retina_masks
            )
        if not res or res[0].masks is None:
            return []
        r = res[0]
        confs = r.boxes.conf.cpu().numpy() if r.boxes is not None else np.ones(len(r.masks))
        out = []
        for i, poly in enumerate(r.masks.xy):
            c = float(confs[i]) if i < len(confs) else 1.0
            out.append(MaskInstance(np.asarray(poly, np.float64).reshape(-1, 2), c))
        return out

    @_retry_out_of_memory
    def classify(self, model, images, *, imgsz):  # type: ignore[no-untyped-def]
        if not images:
            return []
        with self._lock:
            res = self._predict(model, [_bgr_for_model(i, model) for i in images], imgsz=imgsz)
        out = []
        for r in res:
            names = [str(r.names[i]) for i in range(len(r.names))]
            out.append(ClassProbs(names, r.probs.data.cpu().numpy().astype(float).tolist()))
        return out

    # -- SAM / SAM 2 (box prompts) -----------------------------------------------------------------
    def _sam(self, model: ModelHandle) -> Any:
        """A SAM model; ultralytics picks the architecture from the file name, so a checkpoint stored under
        another name is loaded through a link named for its architecture (inference/sam.py)."""
        key = (model.sha256, "sam")
        m = self._models.get(key)
        if m is None:
            from ultralytics import SAM

            from aikensa.inference.sam import arch_of

            arch = arch_of(model.path)
            if arch is None:
                raise RuntimeError(f"{model.path.name} is not a SAM / SAM 2 checkpoint")
            path = model.path
            if not path.name.endswith(arch):
                folder = self.compat_dir or path.parent / "compat"
                folder.mkdir(parents=True, exist_ok=True)
                path = folder / f"{model.sha256[:12]}-{arch}"
                if not path.is_file():
                    try:
                        os.link(model.path, path)
                    except OSError:
                        shutil.copy2(model.path, path)
            log.info("loading SAM model %s (%s, %s)", model.path.name, arch, model.sha256[:12])
            m = SAM(str(path))
            self._models[key] = m
        return m

    @_retry_out_of_memory
    def segment_boxes(self, model, image, boxes):  # type: ignore[no-untyped-def]
        """One bool mask (image size) per box prompt; None when SAM returned nothing for that box. The image
        is BGR numpy, which ultralytics expects (it converts for the model itself)."""
        if not boxes:
            return []
        with self._lock:
            sam = self._sam(model)
            res = sam.predict(
                _bgr_for_model(image, model), bboxes=[list(map(float, b)) for b in boxes],
                device=self.device, verbose=False,
            )  # fmt: skip
        masks = res[0].masks if res else None
        if masks is None or len(masks) == 0:
            return [None] * len(boxes)
        data = masks.data.cpu().numpy() > 0.5
        out: list[np.ndarray | None] = [data[i] for i in range(min(len(data), len(boxes)))]
        return out + [None] * (len(boxes) - len(out))
