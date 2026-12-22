"""データ収集 (data acquisition) settings of one PC: ``data/settings/<station>/acquisition.yaml``."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

AcquisitionSource = Literal["cameras", "merged", "part", "layout"]


class AcquisitionSettings(BaseModel):
    """Where and what the データ収集 page saves. Missing file = these defaults."""

    model_config = ConfigDict(extra="ignore")

    root: str | None = Field(None, description="Base folder (full path); None = data/datasets")
    folder: str = Field("dataset", description="Sub-folder of root the images go to (may contain '/')")
    source: AcquisitionSource = Field(
        "part",
        description="part (default) = the canvas cut to a part's image region (what its models see, not the "
        "whole canvas); cameras = raw frame of each camera; merged = the calibrated canvas; "
        "layout = the part image of every position of the inspection layout that is selected",
    )
    cameras: list[str] = Field([], description="Cameras saved for source 'cameras'; empty = all")
    profile: str = Field("default", description="Calibration profile for source 'merged'")
    part: str | None = Field(None, description="Recipe id for source 'part'")
    format: Literal["png", "jpg"] = Field("png", description="png = lossless (recommended for training)")
    jpeg_quality: int = Field(95, ge=50, le=100)
    prefix: str = Field("", description="Put in front of every file name (e.g. OK_, NG_HANIRE_)")
