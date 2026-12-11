"""Large files sent in pieces (part packages, model checkpoints).

The station window (pywebview / WebView2) passes every request through the host process, and WebView2 then
holds a request's whole body in memory: one 1 GB POST can take the window down (blank screen, no error).
So the UI sends big files as several small requests:

    POST   /api/uploads                      -> {id}
    PUT    /api/uploads/{id}?offset=<bytes>  body = the next piece (at most MAX_CHUNK)
    ...
    then the endpoint that uses the file gets ``?upload=<id>`` instead of a body (it takes the file over)
    DELETE /api/uploads/{id}                 to give up

Pieces must arrive in order (``offset`` = bytes received so far), so a repeated or lost piece is refused,
never written twice. Uploads left for a day are removed.
"""

from __future__ import annotations

import re
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from aikensa.api.deps import AppState, get_state
from aikensa.core.paths import AppPaths

router = APIRouter(tags=["system"])

MAX_CHUNK = 64 * 1024 * 1024  # the UI sends 8 MB
MAX_TOTAL = 16 * 1024**3
STALE_S = 24 * 3600
_ID = re.compile(r"^[0-9a-f]{32}$")


class UploadOut(BaseModel):
    id: str
    size: int


def _file(paths: AppPaths, upload_id: str) -> Path:
    if not _ID.match(upload_id):
        raise HTTPException(404, "unknown upload")
    return paths.uploads_dir / f"{upload_id}.part"


def _cleanup(paths: AppPaths) -> None:
    d = paths.uploads_dir
    if not d.is_dir():
        return
    now = time.time()
    for p in d.glob("*.part"):
        try:
            if now - p.stat().st_mtime > STALE_S:
                p.unlink()
        except OSError:
            pass


def take_upload(paths: AppPaths, upload_id: str, dest: Path) -> int:
    """Move a finished upload to ``dest`` (for the endpoint that uses it); returns its size."""
    f = _file(paths, upload_id)
    if not f.is_file():
        raise HTTPException(404, "unknown upload (expired or already used)")
    size = f.stat().st_size
    if size == 0:
        f.unlink(missing_ok=True)
        raise HTTPException(422, "empty upload")
    dest.parent.mkdir(parents=True, exist_ok=True)
    f.replace(dest)
    return size


@router.post("/api/uploads", response_model=UploadOut)
def start_upload(state: AppState = Depends(get_state)) -> UploadOut:
    paths = state.runtime.paths
    _cleanup(paths)
    uid = uuid.uuid4().hex
    f = _file(paths, uid)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"")
    return UploadOut(id=uid, size=0)


@router.put("/api/uploads/{upload_id}", response_model=UploadOut)
async def add_chunk(
    upload_id: str,
    request: Request,
    state: AppState = Depends(get_state),
    offset: int = Query(..., ge=0, description="Bytes received so far (pieces arrive in order)"),
) -> UploadOut:
    f = _file(state.runtime.paths, upload_id)
    if not f.is_file():
        raise HTTPException(404, "unknown upload (expired or already used)")
    have = f.stat().st_size
    if offset != have:
        raise HTTPException(409, f"expected offset {have}, got {offset}")
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_CHUNK:
            raise HTTPException(413, "piece larger than 64 MB")
    if have + len(data) > MAX_TOTAL:
        raise HTTPException(413, "file larger than 16 GB")

    def append() -> None:
        with f.open("ab") as out:
            out.write(data)

    await run_in_threadpool(append)
    return UploadOut(id=upload_id, size=have + len(data))


@router.delete("/api/uploads/{upload_id}", status_code=204)
def drop_upload(upload_id: str, state: AppState = Depends(get_state)) -> None:
    _file(state.runtime.paths, upload_id).unlink(missing_ok=True)
