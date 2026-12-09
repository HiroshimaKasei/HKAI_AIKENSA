"""``CameraStream``: one capture thread per camera that always holds the latest frame.

* The driver is only ever touched by this thread (open / read / close).
* Readers get an immutable ``Frame`` (read-only numpy array) - never a shared mutable buffer.
* Failures are retried with exponential backoff; the status is visible in the API / UI.
"""

from __future__ import annotations

import contextlib
import logging
import queue
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass
from typing import Any

import cv2

from aikensa.core.events import EventBus
from aikensa.hardware.cameras.base import CameraDriver, CameraError, Frame, UnsupportedCameraError
from aikensa.hardware.errors import DriverUnavailableError

log = logging.getLogger(__name__)
UNSUPPORTED_RETRY_S = 10.0
_Call = tuple[Callable[[CameraDriver], Any], Future[Any]]  # work for the capture thread + its result


@dataclass
class CameraStatus:
    camera_id: str
    driver: str
    state: str = "stopped"  # stopped | opening | running | error | unsupported
    frames: int = 0
    fps: float = 0.0  # measured capture rate (frames actually delivered per second)
    max_fps: float = 0.0  # configured limit
    last_error: str | None = None
    # what kind of problem last_error is (operator advice): driver | none_connected | not_found |
    # not_chosen | unsupported | lost (stopped while running) | error
    error_kind: str | None = None
    width: int | None = None
    height: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def _error_kind(exc: BaseException) -> str:
    if isinstance(exc, DriverUnavailableError):
        return "driver"
    return str(getattr(exc, "kind", "error"))


class CameraStream:
    def __init__(
        self,
        driver: CameraDriver,
        driver_name: str,
        max_fps: float,
        rotate_180: bool = False,
        bus: EventBus | None = None,
    ) -> None:
        self.driver = driver
        self.max_fps = max_fps
        self.rotate_180 = rotate_180  # applied in software unless the driver did it after open()
        self.bus = bus
        self.status = CameraStatus(camera_id=driver.camera_id, driver=driver_name, max_fps=max_fps)
        self._latest: Frame | None = None
        self._cond = threading.Condition()
        self._stop = threading.Event()
        self._wake = threading.Event()  # stop or a pending call ends the wait between frames
        self._calls: queue.SimpleQueue[_Call] = queue.SimpleQueue()
        self._thread: threading.Thread | None = None

    @property
    def camera_id(self) -> str:
        return self.driver.camera_id

    # -- lifecycle -------------------------------------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name=f"cam-{self.camera_id}", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._wake.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread:
            self._thread.join(timeout)
            if self._thread.is_alive():
                log.error("camera %s thread did not stop within %.1fs", self.camera_id, timeout)
        self._thread = None

    # -- readers ---------------------------------------------------------------------------------
    def latest(self) -> Frame | None:
        with self._cond:
            return self._latest

    def wait_next(self, after_seq: int, timeout: float = 2.0) -> Frame | None:
        """Block until a frame newer than ``after_seq`` exists (or timeout)."""
        deadline = time.monotonic() + timeout
        with self._cond:
            while not self._stop.is_set():
                if self._latest is not None and self._latest.seq > after_seq:
                    return self._latest
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(remaining)
        return None

    def call(self, fn: Callable[[CameraDriver], Any], timeout: float = 5.0) -> Any:
        """Run ``fn(driver)`` on the capture thread (the only thread that may touch the driver)."""
        if self.status.state != "running":
            raise CameraError(f"camera {self.camera_id} is not running ({self.status.state})")
        fut: Future[Any] = Future()
        self._calls.put((fn, fut))
        self._wake.set()
        return fut.result(timeout)

    def _run_calls(self) -> None:
        while True:
            try:
                fn, fut = self._calls.get_nowait()
            except queue.Empty:
                return
            if not fut.set_running_or_notify_cancel():
                continue
            try:
                fut.set_result(fn(self.driver))
            except Exception as exc:
                fut.set_exception(exc)

    def _fail_calls(self, why: str) -> None:
        while True:
            try:
                _fn, fut = self._calls.get_nowait()
            except queue.Empty:
                return
            if fut.set_running_or_notify_cancel():
                fut.set_exception(CameraError(why))

    def describe(self) -> dict[str, Any]:
        d = self.status.to_dict()
        try:
            d["driver_info"] = self.driver.describe()
        except Exception as exc:  # describe must never break the status endpoint
            d["driver_info"] = {"error": str(exc)}
        return d

    # -- capture thread --------------------------------------------------------------------------
    def _set_state(self, state: str, error: str | None = None, kind: str | None = None) -> None:
        changed = state != self.status.state or error != self.status.last_error
        self.status.state = state
        self.status.last_error = error
        self.status.error_kind = (kind or "error") if error else None
        if changed and self.bus:
            self.bus.publish("camera.state", camera_id=self.camera_id, state=state, error=error)

    def _run(self) -> None:
        backoff = 0.5
        period = 1.0 / self.max_fps
        seq = 0
        fps_t0, fps_n = time.monotonic(), 0
        while not self._stop.is_set():
            self._set_state("opening")
            try:
                self.driver.open()
            except UnsupportedCameraError as exc:
                log.error("camera %s: %s", self.camera_id, exc)
                self._set_state("unsupported", str(exc), "unsupported")
                with contextlib.suppress(Exception):
                    self.driver.close()
                self._stop.wait(UNSUPPORTED_RETRY_S)  # check again later: the camera may be replaced
                continue
            except Exception as exc:
                log.warning("camera %s open failed: %s", self.camera_id, exc)
                self._set_state("error", str(exc), _error_kind(exc))
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 10.0)
                continue

            self._set_state("running")
            soft_rotate = self.rotate_180 and not self.driver.handles_rotation
            try:
                while not self._stop.is_set():
                    self._run_calls()
                    t_start = time.monotonic()
                    img = self.driver.read()
                    if soft_rotate:
                        img = cv2.rotate(img, cv2.ROTATE_180)
                    img.flags.writeable = False
                    seq += 1
                    frame = Frame(camera_id=self.camera_id, image=img, seq=seq)
                    with self._cond:
                        self._latest = frame
                        self._cond.notify_all()
                    self.status.frames = seq
                    self.status.width, self.status.height = frame.width, frame.height
                    backoff = 0.5
                    fps_n += 1
                    now = time.monotonic()
                    if now - fps_t0 >= 1.0:
                        self.status.fps = round(fps_n / (now - fps_t0), 2)
                        fps_t0, fps_n = now, 0
                    self._wake.wait(max(period - (now - t_start), 0.0))
                    self._wake.clear()
            except Exception as exc:
                log.warning("camera %s capture error: %s", self.camera_id, exc)
                self._set_state("error", str(exc), "lost")  # it was running: unplugged, cable, power
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 10.0)
            finally:
                self._fail_calls(f"camera {self.camera_id} stopped")
                try:
                    self.driver.close()
                except Exception:
                    log.exception("camera %s close failed", self.camera_id)
        self.status.fps = 0.0
        self._set_state("stopped")
