"""The local AI assistant: the chat (every screen) and its settings page (station PC only)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response, StreamingResponse

from aikensa.api.deps import AppState, get_state, is_local
from aikensa.api.routes.assistant import station_pc
from aikensa.api.routes.uploads import take_upload
from aikensa.api.schemas import (
    HeardOut,
    HfFilesOut,
    HfModelOut,
    LocalAiAskIn,
    LocalAiIn,
    LocalAiInstallIn,
    LocalAiOut,
    LocalAiStatusOut,
    SpeakIn,
)
from aikensa.assistant.local import downloads
from aikensa.assistant.local.downloads import DownloadError
from aikensa.assistant.local.gguf import GgufError
from aikensa.assistant.local.llama import LlamaError
from aikensa.assistant.local.service import Refused
from aikensa.assistant.local.voice import MAX_SOUND

router = APIRouter(tags=["local-ai"])
HERE = [Depends(station_pc)]


def _out(state: AppState, request: Request) -> LocalAiOut:
    return LocalAiOut.model_validate({"here": is_local(request), **state.local_ai.overview()})


def _do(fn: Any, *args: Any) -> None:
    try:
        fn(*args)
    except Refused as exc:
        raise HTTPException(409, str(exc)) from None
    except (GgufError, DownloadError, ValueError) as exc:
        raise HTTPException(422, str(exc)) from None
    except KeyError as exc:
        raise HTTPException(404, str(exc.args[0])) from None


# -- chat ----------------------------------------------------------------------------------------
@router.get("/api/local-ai/status", response_model=LocalAiStatusOut)
def local_ai_status(state: AppState = Depends(get_state)) -> LocalAiStatusOut:
    return LocalAiStatusOut.model_validate(state.local_ai.status())


@router.post("/api/local-ai/ask", response_class=StreamingResponse)
async def ask(
    body: LocalAiAskIn, request: Request, state: AppState = Depends(get_state)
) -> StreamingResponse:
    """Ask the assistant. The answer is a stream of JSON lines: ``state`` (reading, looking, thinking,
    asking = the はい / いいえ question is open), ``text``, ``looked_up``, ``operated`` (what became of an
    operation), ``page``, ``waiting`` (an inspection runs), and at the end ``done``, ``stopped`` or ``error``.
    Closing the connection stops the answer. Only the station PC itself can give orders."""
    stream = state.local_ai.ask(
        body.conversation,
        body.question,
        body.language,
        body.page or None,
        body.think,
        is_local(request),
        body.spoken,
    )
    try:
        first = await anext(stream)  # a refusal is an HTTP error, not a stream
    except Refused as exc:
        raise HTTPException(409, exc.code) from None

    async def lines() -> AsyncIterator[bytes]:
        try:
            yield _line(first)
            async for ev in stream:
                yield _line(ev)
        finally:
            await stream.aclose()  # type: ignore[attr-defined]

    return StreamingResponse(
        lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"}
    )


def _line(ev: dict[str, Any]) -> bytes:
    return (json.dumps(ev, ensure_ascii=False) + "\n").encode()


@router.delete("/api/local-ai/conversations/{cid}", status_code=204)
def forget(cid: str, state: AppState = Depends(get_state)) -> None:
    state.local_ai.forget(cid)


@router.post("/api/local-ai/start", response_model=LocalAiStatusOut, dependencies=HERE)
def start(state: AppState = Depends(get_state)) -> LocalAiStatusOut:
    """Try again after an error."""
    if not state.local_ai.settings.enabled:
        raise HTTPException(409, "the assistant is switched off")
    _do(state.local_ai.launch)
    return LocalAiStatusOut.model_validate(state.local_ai.status())


# -- talking mode (the microphone is the one of the station PC) -------------------------------------
async def _voice(fn: Any, *args: Any) -> Any:
    try:
        return await run_in_threadpool(fn, *args)
    except Refused as exc:
        raise HTTPException(409, exc.code) from None
    except LlamaError as exc:
        raise HTTPException(503, str(exc)) from None


@router.post("/api/local-ai/listen", response_model=HeardOut, dependencies=HERE)
async def listen(
    request: Request,
    language: Literal["ja", "en", "id"] = "ja",
    expect: Literal["name", "question", "answer"] = "name",
    state: AppState = Depends(get_state),
) -> HeardOut:
    """One spoken sentence (body: 16 kHz, 16 bit, mono). ``expect`` name: only what is said with her name
    comes back; question: her name was said just before; answer: a はい / いいえ. The sound is not stored."""
    sound = await request.body()
    if not sound or len(sound) > MAX_SOUND or len(sound) % 2:
        raise HTTPException(422, "16 kHz, 16 bit, mono, at most 20 s")
    return HeardOut.model_validate(await _voice(state.local_ai.hear, sound, language, expect))


@router.post("/api/local-ai/speak", response_class=Response, dependencies=HERE)
async def speak(body: SpeakIn, state: AppState = Depends(get_state)) -> Response:
    """A sentence as sound (WAV)."""
    return Response(await _voice(state.local_ai.say, body.text, body.language), media_type="audio/wav")


@router.post("/api/local-ai/voice", response_model=LocalAiOut, dependencies=HERE)
def install_voice(request: Request, state: AppState = Depends(get_state)) -> LocalAiOut:
    """Download the voice pack (speech to text and voices) in the background."""
    _do(state.local_ai.install_voice)
    return _out(state, request)


@router.post("/api/local-ai/ears/{eid}", response_model=LocalAiOut, dependencies=HERE)
def install_ears(eid: str, request: Request, state: AppState = Depends(get_state)) -> LocalAiOut:
    """Download another size of the speech recognition (Whisper) in the background, and use it."""
    _do(state.local_ai.install_ears, eid)
    return _out(state, request)


# -- settings page -------------------------------------------------------------------------------
@router.get("/api/settings/local-ai", response_model=LocalAiOut)
def get_local_ai(request: Request, state: AppState = Depends(get_state)) -> LocalAiOut:
    return _out(state, request)


@router.put("/api/settings/local-ai", response_model=LocalAiOut, dependencies=HERE)
def put_local_ai(body: LocalAiIn, request: Request, state: AppState = Depends(get_state)) -> LocalAiOut:
    """On / off, reading memory, thinking. It applies at once and after every start of AIKENSA."""
    ai = state.local_ai
    if body.context != "auto" and body.context not in ai.overview()["contexts"]:
        raise HTTPException(422, "no such reading memory")
    _do(ai.switch, ai.settings.model_copy(update=body.model_dump()))
    return _out(state, request)


@router.post("/api/local-ai/models", response_model=LocalAiOut, dependencies=HERE)
def install(body: LocalAiInstallIn, request: Request, state: AppState = Depends(get_state)) -> LocalAiOut:
    """Download or take in a model, check it, and run its self-test (in the background)."""
    ai = state.local_ai
    if body.recommended:
        _do(ai.install_catalog, body.recommended)
    elif body.repo and body.path:
        _do(ai.install_hf, body.repo, body.path, body.with_pictures)
    elif body.upload and body.filename:
        folder = ai.store.root / "downloads"
        model = folder / f"{body.upload}.gguf"
        take_upload(ai.paths, body.upload, model)
        pic: Path | None = None
        if body.mmproj_upload:
            pic = folder / f"{body.mmproj_upload}.mmproj.gguf"
            try:
                take_upload(ai.paths, body.mmproj_upload, pic)
            except HTTPException:
                model.unlink(missing_ok=True)
                raise
        _do(ai.install_file, body.filename, model, pic)
    else:
        raise HTTPException(422, "name a model")
    return _out(state, request)


@router.post("/api/local-ai/models/{mid}/test", response_model=LocalAiOut, dependencies=HERE)
def test_model(mid: str, request: Request, state: AppState = Depends(get_state)) -> LocalAiOut:
    _do(state.local_ai.test, mid)
    return _out(state, request)


@router.post("/api/local-ai/models/{mid}/use", response_model=LocalAiOut, dependencies=HERE)
def use_model(mid: str, request: Request, state: AppState = Depends(get_state)) -> LocalAiOut:
    _do(state.local_ai.use, mid)
    return _out(state, request)


@router.post("/api/local-ai/undo", response_model=LocalAiOut, dependencies=HERE)
def undo(request: Request, state: AppState = Depends(get_state)) -> LocalAiOut:
    """Back to the model that was used before."""
    _do(state.local_ai.undo)
    return _out(state, request)


@router.delete("/api/local-ai/models/{mid}", response_model=LocalAiOut, dependencies=HERE)
def remove_model(mid: str, request: Request, state: AppState = Depends(get_state)) -> LocalAiOut:
    _do(state.local_ai.remove, mid)
    return _out(state, request)


@router.post("/api/local-ai/job/cancel", response_model=LocalAiOut, dependencies=HERE)
def cancel_job(request: Request, state: AppState = Depends(get_state)) -> LocalAiOut:
    state.local_ai.cancel_job()
    return _out(state, request)


@router.get("/api/local-ai/hf", response_model=list[HfModelOut], dependencies=HERE)
def hf_search(q: str = Query(min_length=2, max_length=200)) -> list[HfModelOut]:
    """GGUF models on Hugging Face: a search word, ``publisher/model`` or a link."""
    try:
        return [HfModelOut.model_validate(r) for r in downloads.search(q)]
    except DownloadError as exc:
        raise HTTPException(502, str(exc)) from None


@router.get("/api/local-ai/hf/files", response_model=HfFilesOut, dependencies=HERE)
def hf_files(repo: str = Query(max_length=200), state: AppState = Depends(get_state)) -> HfFilesOut:
    try:
        d = downloads.files(repo)
    except DownloadError as exc:
        raise HTTPException(502, str(exc)) from None
    for f in (*d["files"], *([d["mmproj"]] if d["mmproj"] else [])):
        f["fits"] = state.local_ai.fits_here(f["size"])
    return HfFilesOut.model_validate(d)
