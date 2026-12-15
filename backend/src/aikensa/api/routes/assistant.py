"""Commands for agents (MCP server): switches, the はい / いいえ card, the log.

The commands themselves are reached through ``/mcp`` only (:mod:`aikensa.assistant.mcp_server`).
"""

from __future__ import annotations

import sys
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool

from aikensa.api.deps import AppState, get_state, is_local
from aikensa.api.schemas import (
    AssistantAnswerIn,
    AssistantAreaOut,
    AssistantCardOut,
    AssistantCommandOut,
    AssistantLogOut,
    AssistantScreenIn,
    AssistantSettingsIn,
    AssistantSettingsOut,
)
from aikensa.assistant.core import COMMANDS
from aikensa.assistant.service import CONFIRM_S
from aikensa.domain.assistant import AREAS, AssistantFile

router = APIRouter(tags=["assistant"])


def station_pc(request: Request) -> None:
    """Switches and answers come from the person at the machine, not from a PC on the LAN."""
    if not is_local(request):
        raise HTTPException(403, "only on the station PC itself")


def _out(state: AppState, request: Request) -> AssistantSettingsOut:
    s = state.assistant.settings
    url = f"http://127.0.0.1:{(request.scope.get('server') or ('', 0))[1] or state.settings.port}/mcp"
    return AssistantSettingsOut(
        enabled=s.enabled,
        test=s.test,
        operate=s.operate,
        confirm_s=CONFIRM_S,
        here=is_local(request),
        url=url,
        connect=f'"{sys.executable}" -m aikensa mcp connect --url {url}',
        areas=[
            AssistantAreaOut(
                id=a,
                on=a not in s.areas_off,
                commands=[
                    AssistantCommandOut(
                        name=c.name, kind=c.kind, confirm=c.confirm, description=c.description
                    )
                    for c in COMMANDS.values()
                    if c.area == a
                ],
            )
            for a in AREAS
        ],
    )


@router.get("/api/settings/assistant", response_model=AssistantSettingsOut)
def get_assistant_settings(request: Request, state: AppState = Depends(get_state)) -> AssistantSettingsOut:
    """The switches of the MCP server on this PC, and every command per area."""
    return _out(state, request)


@router.put(
    "/api/settings/assistant", response_model=AssistantSettingsOut, dependencies=[Depends(station_pc)]
)
async def put_assistant_settings(
    body: AssistantSettingsIn, request: Request, state: AppState = Depends(get_state)
) -> AssistantSettingsOut:
    """Save the switches on this PC; they apply at once. An open question is withdrawn."""
    state.assistant.save(AssistantFile(**body.model_dump()))
    if not body.enabled:
        await state.mcp.stop()
    return _out(state, request)


@router.get("/api/assistant/pending", response_model=AssistantCardOut | None)
async def pending(state: AppState = Depends(get_state)) -> AssistantCardOut | None:
    """The question an agent's command waits for (null = none)."""
    card = state.assistant.pending()
    return AssistantCardOut.model_validate(card) if card else None


@router.post("/api/assistant/answer", status_code=204, dependencies=[Depends(station_pc)])
async def answer(body: AssistantAnswerIn, state: AppState = Depends(get_state)) -> None:
    """はい / いいえ on the confirmation card."""
    if not state.assistant.answer(body.id, body.yes):
        raise HTTPException(409, "this question is no longer open")


@router.get("/api/assistant/log", response_model=list[AssistantLogOut])
async def command_log(
    limit: int = Query(50, ge=1, le=500), state: AppState = Depends(get_state)
) -> list[AssistantLogOut]:
    """The last commands agents asked for, newest first, done or not."""
    rows = await run_in_threadpool(state.assistant.log.recent, limit)
    return [AssistantLogOut.model_validate(r) for r in rows]


@router.post("/api/assistant/screen", status_code=204, dependencies=[Depends(station_pc)])
async def screen(body: AssistantScreenIn, state: AppState = Depends(get_state)) -> None:
    """The open page, sent by the screen while the MCP server is on (for ``get_screen_context``)."""
    now = datetime.now().isoformat(timespec="seconds")
    state.assistant.screen = {**body.model_dump(), "since": now}
