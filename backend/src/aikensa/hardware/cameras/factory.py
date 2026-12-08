"""Create a camera driver from its station config entry."""

from __future__ import annotations

from aikensa.core.paths import AppPaths
from aikensa.domain.station import (
    CameraConfig,
    CameraRequirements,
    FileCameraConfig,
    IC4CameraConfig,
    OpenCVCameraConfig,
    SyntheticCameraConfig,
)
from aikensa.hardware.cameras.base import CameraDriver
from aikensa.hardware.errors import DriverUnavailableError


def create_camera(cfg: CameraConfig, paths: AppPaths, req: CameraRequirements | None = None) -> CameraDriver:
    """``req``: what a real camera must be (simulators are exempt)."""
    req = req or CameraRequirements()
    if isinstance(cfg, FileCameraConfig):
        from aikensa.hardware.cameras.sim import FileCamera

        return FileCamera(cfg.id, paths.resolve_data(cfg.path), cfg.pattern, cfg.loop)
    if isinstance(cfg, SyntheticCameraConfig):
        from aikensa.hardware.cameras.sim import SyntheticCamera

        return SyntheticCamera(cfg.id, cfg.resolution)
    if isinstance(cfg, OpenCVCameraConfig):
        from aikensa.hardware.cameras.opencv_cam import OpenCVCamera

        return OpenCVCamera(cfg.id, cfg.index, cfg.backend, cfg.fourcc, cfg.resolution, cfg.fps, req)
    if isinstance(cfg, IC4CameraConfig):
        from aikensa.hardware.cameras.ic4_cam import IC4Camera

        return IC4Camera(cfg, req)
    raise DriverUnavailableError(f"unknown camera driver for {cfg!r}")
