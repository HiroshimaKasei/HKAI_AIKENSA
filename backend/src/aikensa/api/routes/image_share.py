"""設定 → 画像の共有 (``aikensa.image_share``): a share of the inspection images to one place, the collecting
PC takes them and deletes the old ones there. An access key goes in and never comes out."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from aikensa.api.deps import AppState, get_state, is_local
from aikensa.core.explorer import open_folder
from aikensa.image_share.settings import KEEP_DAYS_MAX, ShareError

router = APIRouter(prefix="/api/image-share", tags=["image-share"])


class ShareProblemOut(BaseModel):
    code: str = Field(description="i18n imageShare.err.<code>")
    message: str


class ShareSettingsOut(BaseModel):
    upload: bool
    percent: int
    always_ng: bool
    raw: bool
    result: bool
    keep_days: int
    target: str | None = Field(description="Set on this page; None = from モデル更新")
    collect: bool | None = Field(description="None = the publishing PC collects")
    auto_download: bool
    cleanup: bool


class ShareSendOut(BaseModel):
    state: Literal["off", "idle", "sending", "error"]
    error: ShareProblemOut | None
    last_sent_at: str | None
    today_files: int
    today_bytes: int
    waiting: int = Field(description="Inspections not looked at yet")


class ShareCleanupOut(BaseModel):
    ts: str
    deleted_files: int
    freed_bytes: int
    keep_days: int


class ShareDownloadOut(BaseModel):
    ts: str
    files: int
    bytes: int


class ShareStationOut(BaseModel):
    station: str
    files: int
    bytes: int
    here: int = Field(description="Of them on this PC")
    oldest_day: str | None
    newest_day: str | None


class ShareListingOut(BaseModel):
    listed_at: str
    files: int
    bytes: int
    stations: list[ShareStationOut]


class ShareCollectOut(BaseModel):
    state: Literal["off", "idle", "reading", "deleting", "downloading", "error"]
    error: ShareProblemOut | None
    folder: str
    last_cleanup: ShareCleanupOut | None
    last_download: ShareDownloadOut | None
    listing: ShareListingOut | None


class ImageShareOut(BaseModel):
    settings: ShareSettingsOut
    has_token: bool = Field(description="A key of its own is saved")
    models_has_token: bool = Field(description="設定 → モデル更新 has a key (used when none is set here)")
    target: str | None = Field(description="Where the images go now")
    target_from: Literal["own", "models", "none"]
    kind: Literal["hf", "folder"] | None
    station: str
    collector: bool = Field(description="This PC takes the images and deletes old ones there")
    publisher: bool
    here: bool = Field(description="This browser runs on the PC itself: it can open the folder there")
    send: ShareSendOut
    collect: ShareCollectOut


class ImageShareIn(BaseModel):
    upload: bool = True
    percent: int = Field(30, ge=0, le=100)
    always_ng: bool = True
    raw: bool = True
    result: bool = True
    keep_days: int = Field(14, ge=1, le=KEEP_DAYS_MAX)
    target: str | None = Field(None, max_length=500, description="None / empty = from モデル更新")
    collect: bool | None = None
    auto_download: bool = True
    cleanup: bool = True
    token: str | None = Field(None, max_length=500, description='None = keep, "" = remove')


class ShareTestOut(BaseModel):
    target: str
    kind: Literal["hf", "folder"]
    files: int = Field(description="Images of this station there now")
    bytes: int


async def _do(state: AppState, fn: Callable[[Any], Any]) -> Any:
    try:
        return await run_in_threadpool(fn, state.runtime.image_share)
    except ShareError as exc:
        raise HTTPException(409, {"code": exc.code, "message": str(exc)}) from None


async def _out(state: AppState, request: Request) -> ImageShareOut:
    data = await _do(state, lambda s: s.state())
    return ImageShareOut.model_validate({**data, "here": is_local(request)})


@router.get("", response_model=ImageShareOut)
async def get_share(request: Request, state: AppState = Depends(get_state)) -> ImageShareOut:
    return await _out(state, request)


@router.put("", response_model=ImageShareOut)
async def put_share(
    body: ImageShareIn, request: Request, state: AppState = Depends(get_state)
) -> ImageShareOut:
    """Save this PC's choice; sending (and collecting) tries again at once in the background."""
    data = body.model_dump()
    token = data.pop("token")
    await _do(state, lambda s: s.save_settings(data, token))
    return await _out(state, request)


@router.post("/test", response_model=ShareTestOut)
async def test_share(state: AppState = Depends(get_state)) -> ShareTestOut:
    """Can this PC write there? A missing bucket is made (private)."""
    return ShareTestOut.model_validate(await _do(state, lambda s: s.test()))


@router.post("/now", response_model=ImageShareOut)
async def share_now(request: Request, state: AppState = Depends(get_state)) -> ImageShareOut:
    """Send now; on the collecting PC also take the new images and delete the old ones (in the background)."""
    await _do(state, lambda s: s.now(collect=s.collector()))
    return await _out(state, request)


@router.post("/open-folder", status_code=204)
async def open_images(request: Request, state: AppState = Depends(get_state)) -> None:
    """Open the folder of the downloaded images in Windows Explorer, on this PC's own screen."""
    if not is_local(request):
        raise HTTPException(403, "the folder can only be opened on the PC itself")
    try:
        await run_in_threadpool(open_folder, state.runtime.paths.collected_images_dir)
    except OSError as exc:
        raise HTTPException(409, {"code": "no_explorer", "message": str(exc)}) from None
