"""エンジニアモード: unlock / lock this browser, and the password (設定 → ロック)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from aikensa.api.deps import AppState, get_state, is_local
from aikensa.api.lock_gate import COOKIE, token_of
from aikensa.api.schemas import (
    EngineeringOut,
    EngineeringPasswordIn,
    EngineeringRemoveIn,
    EngineeringTimeIn,
    EngineeringUnlockIn,
)
from aikensa.runtime.engineering_lock import MIN_LENGTH, LockError

router = APIRouter(prefix="/api/engineering", tags=["engineering"])


def _out(state: AppState, request: Request, token: str | None) -> EngineeringOut:
    lock = state.lock
    return EngineeringOut(
        password_set=lock.password_set,
        unlocked=lock.unlocked(token),
        lock_after_min=lock.lock_after_min,
        min_length=MIN_LENGTH,
        damaged=lock.damaged,
        here=is_local(request),
    )


def _host(request: Request) -> str:
    return request.client.host if request.client else "?"


def _refused(exc: LockError) -> HTTPException:
    status = {"wrong": 403, "wait": 429, "short": 422}.get(exc.code, 409)
    detail = {"code": f"lock_{exc.code}", "message": exc.message, "wait_s": exc.wait_s}
    return HTTPException(status, detail)


def _keep(response: Response, token: str) -> None:
    """A session cookie: gone with the browser. Page scripts cannot read it, other sites cannot use it."""
    response.set_cookie(COOKIE, token, httponly=True, samesite="strict", path="/")


@router.get("", response_model=EngineeringOut)
def get_lock(request: Request, state: AppState = Depends(get_state)) -> EngineeringOut:
    """Is a password set, and is this browser unlocked?"""
    return _out(state, request, token_of(request.scope))


@router.post("/unlock", response_model=EngineeringOut)
def unlock(
    body: EngineeringUnlockIn, request: Request, response: Response, state: AppState = Depends(get_state)
) -> EngineeringOut:
    """Unlock engineering for this browser."""
    if not state.lock.password_set:
        return _out(state, request, None)
    try:
        token = state.lock.unlock(body.password, _host(request), here=is_local(request))
    except LockError as exc:
        raise _refused(exc) from None
    _keep(response, token)
    return _out(state, request, token)


@router.post("/lock", response_model=EngineeringOut)
def lock(request: Request, response: Response, state: AppState = Depends(get_state)) -> EngineeringOut:
    """Lock engineering again for this browser."""
    state.lock.lock(token_of(request.scope))
    response.delete_cookie(COOKIE, path="/")
    return _out(state, request, None)


@router.post("/touch", response_model=EngineeringOut)
def touch(request: Request, state: AppState = Depends(get_state)) -> EngineeringOut:
    """Somebody is using the mouse or keyboard: the time until it locks starts again."""
    token = token_of(request.scope)
    state.lock.touch(token)
    return _out(state, request, token)


@router.put("/password", response_model=EngineeringOut)
def put_password(
    body: EngineeringPasswordIn, request: Request, response: Response, state: AppState = Depends(get_state)
) -> EngineeringOut:
    """Set the first password (only on the station PC itself) or change it (needs the current one). Every
    other browser is locked."""
    if not state.lock.password_set and not is_local(request):
        raise HTTPException(403, "the first password can only be set on the station PC itself")
    try:
        token = state.lock.set_password(body.new, body.current, _host(request), here=is_local(request))
    except LockError as exc:
        raise _refused(exc) from None
    _keep(response, token)
    return _out(state, request, token)


@router.post("/password/remove", response_model=EngineeringOut)
def remove_password(
    body: EngineeringRemoveIn, request: Request, response: Response, state: AppState = Depends(get_state)
) -> EngineeringOut:
    """Remove the password (needs it): engineering is open again for everybody."""
    try:
        state.lock.remove_password(body.current, _host(request))
    except LockError as exc:
        raise _refused(exc) from None
    response.delete_cookie(COOKIE, path="/")
    return _out(state, request, None)


@router.put("/lock-after", response_model=EngineeringOut)
def put_lock_after(
    body: EngineeringTimeIn, request: Request, state: AppState = Depends(get_state)
) -> EngineeringOut:
    """After how many minutes without mouse / keyboard it locks by itself (0 = never)."""
    try:
        state.lock.set_lock_after(body.lock_after_min)
    except LockError as exc:
        raise _refused(exc) from None
    return _out(state, request, token_of(request.scope))
