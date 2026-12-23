"""What works while engineering is locked (設定 → ロック): one check in front of the whole API.

Everything is refused with 423 ``locked`` except what the worker screens need (:data:`WORKER`): a new route is
locked until somebody puts it on this list. ``tests/test_engineering_lock.py`` goes through every route.
"""

from __future__ import annotations

import json
import re
from http.cookies import CookieError, SimpleCookie

from starlette.types import ASGIApp, Receive, Scope, Send

from aikensa.runtime.engineering_lock import EngineeringLock

COOKIE = "aikensa_engineering"

_ID = r"[^/]+"
WORKER: tuple[tuple[str, str], ...] = (
    # every page: header, banners, events, 終了, the lock itself
    ("GET", r"/api/health"),
    ("GET", r"/api/status"),
    ("GET", r"/api/events/recent"),
    ("WS", r"/ws/events"),
    ("GET", r"/api/system/quit"),
    ("POST", r"/api/system/quit"),
    ("GET", r"/api/this-pc"),
    ("GET", r"/api/engineering"),
    ("POST", r"/api/engineering/(unlock|lock|touch)"),
    # 品番選択, 検査, 日常点検 (measuring; the crop and zone are read, never changed)
    ("GET", r"/api/production(/summary|/parts|/last\.jpg)?"),
    ("PUT", r"/api/production/(part|operator)"),
    ("POST", r"/api/production/(trigger|prompt-done|counters)"),
    ("WS", r"/ws/production/live"),
    ("WS", rf"/ws/cameras/{_ID}/preview"),
    ("GET", r"/api/cameras"),
    ("GET", r"/api/calibration"),
    ("GET", r"/api/parts"),
    ("GET", r"/api/parts/.+/(geometry|regions|image\.jpg|thumbnail)"),
    ("GET", r"/api/part-status"),
    ("GET", r"/api/daily-check(/status)?"),
    ("GET", rf"/api/sounds(/{_ID})?"),
    # 検査結果, and the notices on the dashboard
    ("GET", r"/api/results(\.csv)?"),
    ("GET", rf"/api/results/{_ID}(/{_ID}\.jpg)?"),
    ("GET", r"/api/reasons"),
    ("GET", r"/api/image-export(\.zip)?"),
    ("GET", r"/api/model-updates"),
    ("GET", r"/api/part-updates"),
    # AGC machine (branch agc): 検査, 品番選択 and 検査結果 (the PLC cycle itself never comes through the API)
    ("GET", r"/api/agc/status"),
    ("GET", rf"/api/agc/(strips|markers)/{_ID}\.jpg"),
    ("POST", r"/api/agc/(inspect|counters|counters/reset)"),
    ("GET", r"/api/agc/results(\.csv)?"),
    ("GET", rf"/api/agc/results/{_ID}/images/{_ID}\.jpg"),
    # あい-ちゃん and the はい / いいえ card
    ("GET", r"/api/local-ai/status"),
    ("POST", r"/api/local-ai/(ask|start|listen|speak)"),
    ("DELETE", rf"/api/local-ai/conversations/{_ID}"),
    ("GET", r"/api/settings/assistant"),
    ("GET", r"/api/assistant/pending"),
    ("POST", r"/api/assistant/(answer|screen)"),
)
_WORKER = [(m, re.compile(p)) for m, p in WORKER]


def worker_may(method: str, path: str) -> bool:
    """Is this call open while engineering is locked? (``method`` "WS" = a websocket)"""
    if not path.startswith(("/api/", "/ws/")):
        return True  # the web UI itself; /mcp has its own switches (assistant/service.py checks the lock)
    return any(m == method and p.fullmatch(path) for m, p in _WORKER)


def token_of(scope: Scope) -> str | None:
    """The unlock token in the request's cookies."""
    for name, value in scope.get("headers", []):
        if name == b"cookie":
            try:
                morsel = SimpleCookie(value.decode("latin-1")).get(COOKIE)
            except CookieError:
                continue
            if morsel:
                return morsel.value
    return None


class LockGate:
    """ASGI middleware (not BaseHTTPMiddleware: streams and websockets pass through untouched)."""

    def __init__(self, app: ASGIApp, lock: EngineeringLock) -> None:
        self.app, self.lock = app, lock

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        kind = scope["type"]
        if kind in ("http", "websocket"):
            method = "WS" if kind == "websocket" else scope["method"]
            if not worker_may(method, scope["path"]) and not self.lock.unlocked(token_of(scope)):
                await (_refuse_ws(send) if kind == "websocket" else _refuse(send))
                return
        await self.app(scope, receive, send)


async def _refuse(send: Send) -> None:
    detail = {"code": "locked", "message": "engineering is locked: enter the password (エンジニアモード)"}
    body = json.dumps({"detail": detail}, ensure_ascii=False).encode("utf-8")
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]
    await send({"type": "http.response.start", "status": 423, "headers": headers})
    await send({"type": "http.response.body", "body": body})


async def _refuse_ws(send: Send) -> None:
    await send({"type": "websocket.close", "code": 4423, "reason": "locked"})
