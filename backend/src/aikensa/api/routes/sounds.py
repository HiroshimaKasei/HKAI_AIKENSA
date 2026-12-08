"""Sound library (``config/sounds/``): list the files and their default roles, serve one file."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from aikensa.api.deps import AppState, get_state
from aikensa.domain.sounds import (
    MEDIA_TYPES,
    ROLES,
    is_sound_name,
    load_sound_library,
    sound_files,
    sound_path,
)

router = APIRouter(tags=["sounds"])


class SoundFileOut(BaseModel):
    name: str
    size: int
    default_for: list[str]  # roles (ok / ng / bundle / pack) that play this file by default


class SoundsOut(BaseModel):
    sounds: list[SoundFileOut]
    defaults: dict[str, str]  # role -> file name (config/sounds/sounds.yaml)
    problem: str | None = None  # sounds.yaml missing / invalid, or a default file is missing


@router.get("/api/sounds", response_model=SoundsOut)
def list_sounds(state: AppState = Depends(get_state)) -> SoundsOut:
    root = state.settings.paths.sounds_dir
    defaults: dict[str, str] = {}
    problem = None
    try:
        lib = load_sound_library(root)
        defaults = {r: getattr(lib.defaults, r) for r in ROLES}
        missing = [f"{r}: {n}" for r, n in defaults.items() if lib.path(n) is None]
        problem = f"default sound files missing ({', '.join(missing)})" if missing else None
    except (FileNotFoundError, ValueError) as exc:
        problem = str(exc)
    return SoundsOut(
        sounds=[
            SoundFileOut(
                name=n,
                size=(root / n).stat().st_size,
                default_for=[r for r, d in defaults.items() if d == n],
            )
            for n in sound_files(root)
        ],
        defaults=defaults,
        problem=problem,
    )


@router.get(
    "/api/sounds/{name}",
    response_class=FileResponse,
    responses={200: {"content": {t: {} for t in sorted(set(MEDIA_TYPES.values()))}}},
)
def get_sound(name: str, state: AppState = Depends(get_state)) -> FileResponse:
    if not is_sound_name(name):
        raise HTTPException(400, f"invalid sound name '{name}'")
    path = sound_path(state.settings.paths.sounds_dir, name)
    if path is None:
        raise HTTPException(404, f"sound '{name}' not found")
    return FileResponse(path, media_type=MEDIA_TYPES[path.suffix.lower()])
