"""Import calibration files of the legacy apps (``aikensa/core/param/camera`` in AIKENSA7GO).

Legacy file -> camera mapping (from the legacy calibration thread):
``Calibration_camera_0.yaml`` + ``homography_param_cam1.yaml`` -> first merged camera (cam1),
``Calibration_camera_1.yaml`` + ``homography_param_cam2.yaml`` -> second (cam2).
``*_high.yaml`` homographies go to the ``high`` profile. ``*_scaled*`` files are not needed (previews are
derived from the full-resolution homography).

Legacy homographies map *undistorted* px (undistorted with newCameraMatrix = K, exactly like here) to
the legacy canvas, so they are imported unchanged. They carry no raw corner points, so they cannot be
recomputed after a recalibration - recalibrate on the machine when possible.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import yaml

from aikensa.calibration.store import CalibrationStore, new_id
from aikensa.domain.calibration import HomographyCamera, HomographyProfile, IntrinsicsRecord
from aikensa.domain.station import StationConfig, camera_key


@dataclass
class ImportReport:
    imported: list[str]
    warnings: list[str]


def _load(path: Path) -> object:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def import_legacy(
    param_dir: Path,
    store: CalibrationStore,
    station: StationConfig,
    image_size: tuple[int, int],
    cameras: list[str] | None = None,
) -> ImportReport:
    cams = cameras or station.merge_camera_ids[:2]
    rep = ImportReport([], [])
    now = datetime.now()
    ids: dict[str, str] = {}
    w, h = image_size
    for idx, cam in enumerate(cams):
        f = param_dir / f"Calibration_camera_{idx}.yaml"
        if not f.is_file():
            rep.warnings.append(f"{f.name} missing - {cam} stays without lens calibration")
            continue
        raw = _load(f)
        if not isinstance(raw, dict) or "camera_matrix" not in raw:
            rep.warnings.append(f"{f.name}: no camera_matrix")
            continue
        k = np.asarray(raw["camera_matrix"], np.float64).reshape(3, 3)
        dist = np.asarray(raw["distortion_coefficients"], np.float64).reshape(-1)
        if not (0 <= k[0, 2] < w and 0 <= k[1, 2] < h):
            rep.warnings.append(
                f"{f.name}: principal point ({k[0, 2]:.0f}, {k[1, 2]:.0f}) is outside the "
                f"{w}x{h} image - this calibration is suspect, recalibrate {cam}"
            )
        rec = IntrinsicsRecord(
            id=new_id(now) + f"-legacy{idx}",
            camera_id=cam,
            created_at=datetime.fromtimestamp(f.stat().st_mtime),
            source="legacy-import",
            image_size=image_size,
            rotate_180=station.camera(cam).rotate_180,
            camera_key=camera_key(station.camera(cam)),
            camera_matrix=k.tolist(),
            dist_coeffs=dist.tolist(),
            n_views=len(raw.get("rotation_vectors") or []),
            note=f"imported from {f}",
        )
        store.save_intrinsics(rec)
        ids[cam] = rec.id
        rep.imported.append(f"intrinsics {cam} <- {f.name}")

    for profile, suffix in (("default", ""), ("high", "_high")):
        entries: dict[str, HomographyCamera] = {}
        for idx, cam in enumerate(cams):
            f = param_dir / f"homography_param_cam{idx + 1}{suffix}.yaml"
            if not f.is_file():
                continue
            m = np.asarray(_load(f), np.float64).reshape(3, 3)
            entries[cam] = HomographyCamera(
                camera_id=cam,
                created_at=datetime.fromtimestamp(f.stat().st_mtime),
                source="legacy-import",
                camera_key=camera_key(station.camera(cam)),
                image_size=image_size,
                homography=(m / m[2, 2]).tolist(),
                intrinsics_id=ids.get(cam),
            )
            rep.imported.append(f"homography {profile}/{cam} <- {f.name}")
        if entries:
            if profile not in station.calibration.profile_names:
                rep.warnings.append(f"profile '{profile}' is not in calibration.profiles of the station")
            store.save_profile(
                HomographyProfile(
                    name=profile,
                    canvas=station.calibration.canvas_of(profile),
                    template_board=station.calibration.board_of(profile),
                    updated_at=now,
                    cameras=entries,
                )
            )
    return rep
