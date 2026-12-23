"""設定 → モデル更新 and モデル管理 → 公開: released AI models (``aikensa.model_updates``).

An access key goes in and never comes out: answers only say whether there is one."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from aikensa.api.deps import AppState, get_state
from aikensa.model_updates.release import UpdateError
from aikensa.model_updates.settings import Connection

router = APIRouter(prefix="/api/model-updates", tags=["model-updates"])


class ProblemOut(BaseModel):
    code: str = Field(description="i18n modelUpdates.err.<code>")
    message: str


class ReleaseOut(BaseModel):
    number: int
    created_at: str
    publisher: str
    note: str


class LastUpdateOut(BaseModel):
    at: str
    number: int = Field(description="Newest release at that time")
    note: str
    aliases: list[str] = Field(description="Model slots that got another model")


class UpdateJobOut(BaseModel):
    state: Literal["idle", "running", "done", "cancelled", "error"]
    kind: Literal["check", "install", "publish"] | None = None
    bytes: int = 0
    total: int | None = None
    done: list[str] = Field([], description="Model slots updated / published by the job")
    started_at: str | None = None
    finished_at: str | None = None


class ModelSlotOut(BaseModel):
    alias: str
    task: str
    files: list[str] = Field(description="Part files that use the slot")
    state: Literal["unpublished", "new", "same", "kept", "update", "local"]
    local_name: str | None
    local_sha256: str | None
    released_name: str | None
    released_sha256: str | None
    size: int | None
    number: int | None = Field(description="Release the checkpoint came with")
    note: str
    problem: ProblemOut | None = Field(description="Why the released model is not used here")
    can_go_back: bool


class ModelUpdatesOut(BaseModel):
    source: str | None
    kind: Literal["hf", "folder"] | None
    configured: bool
    auto_update: bool
    has_token: bool
    publisher: str | None = Field(description="Name of this PC when it may publish")
    connection_code: str | None = Field(description="For another PC: where the models are, whom to trust")
    release: ReleaseOut | None
    checked_at: str | None
    updated_at: str | None
    last_update: LastUpdateOut | None
    problem: ProblemOut | None
    job: UpdateJobOut
    slots: list[ModelSlotOut]


class PublishRowOut(ModelSlotOut):
    changed: bool = Field(description="Differs from the newest release")
    keep_earlier: list[str] = Field(
        [], description="Part files this model does not fit that can keep the earlier one (own-slot)"
    )


class UpdateSettingsIn(BaseModel):
    source: str | None = Field(None, max_length=500)
    auto_update: bool = True
    token: str | None = Field(None, max_length=500, description='None = keep, "" = remove')


class CodeIn(BaseModel):
    code: str = Field(max_length=4000)


class PublisherIn(BaseModel):
    name: str = Field(max_length=80)


class AliasesIn(BaseModel):
    aliases: list[str] = []


class PublishIn(AliasesIn):
    note: str = Field("", max_length=500)


class TestOut(BaseModel):
    number: int | None = Field(description="Newest release (None = nothing published yet)")
    can_publish: bool


async def _do(state: AppState, fn: Callable[[Any], Any]) -> Any:
    try:
        return await run_in_threadpool(fn, state.runtime.model_updates)
    except UpdateError as exc:
        raise HTTPException(409, {"code": exc.code, "message": str(exc)}) from None


async def _then_state(state: AppState, fn: Callable[[Any], Any]) -> ModelUpdatesOut:
    await _do(state, fn)
    return ModelUpdatesOut.model_validate(await _do(state, lambda u: u.state()))


@router.get("", response_model=ModelUpdatesOut)
async def get_updates(state: AppState = Depends(get_state)) -> ModelUpdatesOut:
    """This PC's model repository, the newest release seen and every model slot compared with it."""
    return await _then_state(state, lambda u: None)


@router.put("/settings", response_model=ModelUpdatesOut)
async def put_settings(body: UpdateSettingsIn, state: AppState = Depends(get_state)) -> ModelUpdatesOut:
    """Save the repository, 自動更新 and the access key (encrypted, this PC only)."""
    return await _then_state(state, lambda u: u.save_settings(body.source, body.auto_update, body.token))


@router.post("/connect", response_model=ModelUpdatesOut)
async def connect(body: CodeIn, state: AppState = Depends(get_state)) -> ModelUpdatesOut:
    """Take over the connection code of the publishing PC."""
    return await _then_state(state, lambda u: u.connect(Connection.from_code(body.code)))


@router.post("/publisher", response_model=ModelUpdatesOut)
async def make_publisher(body: PublisherIn, state: AppState = Depends(get_state)) -> ModelUpdatesOut:
    """This PC may publish: make its signing key (once) and name it."""
    return await _then_state(state, lambda u: u.become_publisher(body.name))


@router.post("/test", response_model=TestOut)
async def test_connection(state: AppState = Depends(get_state)) -> TestOut:
    """Read the newest release once (a publishing PC: also the right to write). Changes nothing."""
    return TestOut.model_validate(await _do(state, lambda u: u.test()))


@router.post("/check", response_model=ModelUpdatesOut)
async def check(state: AppState = Depends(get_state)) -> ModelUpdatesOut:
    """Look for a new release now (with 自動更新 also install it)."""
    return await _then_state(state, lambda u: u.check())


@router.post("/install", response_model=ModelUpdatesOut)
async def install(body: AliasesIn, state: AppState = Depends(get_state)) -> ModelUpdatesOut:
    """Install what is waiting. ``aliases``: take the released model there too (another was chosen)."""
    return await _then_state(state, lambda u: u.install(body.aliases))


@router.post("/cancel", response_model=ModelUpdatesOut)
async def cancel(state: AppState = Depends(get_state)) -> ModelUpdatesOut:
    return await _then_state(state, lambda u: u.cancel())


@router.post("/back", response_model=ModelUpdatesOut)
async def go_back(body: AliasesIn, state: AppState = Depends(get_state)) -> ModelUpdatesOut:
    """Link the models from before the last update again (kept until a newer release)."""
    return await _then_state(state, lambda u: u.go_back(body.aliases))


@router.get("/publishable", response_model=list[PublishRowOut])
async def publishable(state: AppState = Depends(get_state)) -> list[PublishRowOut]:
    """This PC's models compared with the newest release, for the 公開 page."""
    return [PublishRowOut.model_validate(r) for r in await _do(state, lambda u: u.publishable())]


@router.post("/publish", response_model=ModelUpdatesOut)
async def publish(body: PublishIn, state: AppState = Depends(get_state)) -> ModelUpdatesOut:
    """Publish these slots' models as a new release. Every station gets them within 30 minutes."""
    return await _then_state(state, lambda u: u.publish(body.aliases, body.note))
