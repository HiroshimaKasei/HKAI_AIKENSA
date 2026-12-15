"""The MCP server at ``/mcp`` (Streamable HTTP), a thin layer over :class:`AssistantService`.

* Off by default: then ``/mcp`` answers 404 and the ``mcp`` package is not even imported.
* Only programs on this PC: other PCs, and web pages in a browser (an ``Origin`` header), are refused.
* ``/mcp?access=read`` limits a connection to R commands.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import Receive, Scope, Send

from aikensa import __version__
from aikensa.api.deps import is_local
from aikensa.assistant.core import Caller, Command, CommandError
from aikensa.domain.assistant import Kind

if TYPE_CHECKING:
    from mcp.server.lowlevel import Server
    from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

    from aikensa.assistant.service import AssistantService

log = logging.getLogger(__name__)

_HOSTS = ["127.0.0.1:*", "localhost:*", "[::1]:*", "127.0.0.1", "localhost", "[::1]"]
MAX_SESSIONS = 32
OFF_NOTE = "aikensa/switched_off"  # _meta of the tool list: what exists but is switched off

INSTRUCTIONS = """\
AIKENSA is an inspection system on a production line. These commands read its state and, when switched on,
operate it. Operating commands open a question on the AIKENSA screen; a person there answers はい / いいえ
within 20 seconds. If a command answers "not done", nothing happened: say so, and do not repeat it unless the
person asks. Never guess a part: when several match, ask which one. Verdicts and measured values come from the
stored results, never from looking at a picture.
Commands can be missing from the list because they are switched off: get_status says which kinds exist and
where a person switches them on. 日常点検 (daily check of the gauge) is not production: result commands leave
it out and say how many. "ok": null means not measured, never out of tolerance.
PLC outputs, changing a calibration, logins and deleting are not available."""


def tool_text(data: dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


def caller_of(request: Request | None, client_name: str | None) -> Caller:
    name = "".join(c for c in (client_name or "") if c.isprintable()).strip()[:40] or "agent"
    read_only = request is not None and request.query_params.get("access") == "read"
    kinds: frozenset[Kind] = frozenset({"R"}) if read_only else frozenset({"R", "T", "O"})
    return Caller(name, kinds)


def build_server(service: AssistantService) -> Server[Any]:
    import mcp_types as types
    from mcp.server.lowlevel import Server

    def caller(ctx: Any) -> Caller:
        params = ctx.session.client_params
        request = ctx.request if isinstance(ctx.request, Request) else None
        return caller_of(request, params.client_info.name if params else None)

    def tool(c: Command) -> types.Tool:
        ask = " A person must confirm it on the screen." if c.confirm else ""
        return types.Tool(
            name=c.name,
            description=c.description + ask,
            input_schema=c.schema(),
            annotations=types.ToolAnnotations(
                read_only_hint=c.kind != "O", destructive_hint=False, open_world_hint=False
            ),
            _meta={"aikensa/area": c.area, "aikensa/type": c.kind},
        )

    async def list_tools(ctx: Any, params: Any) -> types.ListToolsResult:
        who = caller(ctx)
        return types.ListToolsResult(
            tools=[tool(c) for c in service.available(who)], _meta={OFF_NOTE: service.off_note(who)}
        )

    async def call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        try:
            res = await service.run(params.name, params.arguments, caller(ctx))
        except CommandError as exc:
            body = {"done": False, "code": exc.code, "message": exc.message, **exc.data}
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=tool_text(body))], is_error=True
            )
        content: list[Any] = [types.TextContent(type="text", text=tool_text(res.data))]
        if res.image is not None:
            data = base64.b64encode(res.image).decode("ascii")
            content.append(types.ImageContent(type="image", data=data, mime_type="image/jpeg"))
        return types.CallToolResult(content=content)

    return Server(
        "aikensa",
        version=__version__,
        title="AIKENSA",
        instructions=INSTRUCTIONS,
        on_list_tools=list_tools,
        on_call_tool=call_tool,
    )


class McpEndpoint:
    """ASGI app of the route ``/mcp``. The session manager starts with the first request while the server is
    switched on, in a task of its own, and ends when it is switched off or AIKENSA stops."""

    def __init__(self, service: AssistantService) -> None:
        self.service = service
        self._manager: StreamableHTTPSessionManager | None = None
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        refusal = self._refuse(Request(scope))
        if refusal is not None:
            await refusal(scope, receive, send)
            return
        manager = await self._start()
        await manager.handle_request(scope, receive, send)

    def _refuse(self, request: Request) -> JSONResponse | None:
        if not self.service.settings.enabled:
            return JSONResponse({"detail": "the MCP server is switched off on this PC"}, 404)
        if not is_local(request):
            return JSONResponse({"detail": "the MCP server only answers programs on this PC"}, 403)
        if request.method == "GET":
            # no stream for messages from the server: there are none, and an open stream would delay 終了
            return JSONResponse({"detail": "POST only"}, 405, headers={"Allow": "POST, DELETE"})
        return None

    async def _start(self) -> StreamableHTTPSessionManager:
        async with self._lock:
            if self._manager is None:
                from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
                from mcp.server.transport_security import TransportSecuritySettings

                manager = StreamableHTTPSessionManager(
                    build_server(self.service),
                    security_settings=TransportSecuritySettings(allowed_hosts=_HOSTS, allowed_origins=[]),
                    max_sessions=MAX_SESSIONS,
                )
                ready = asyncio.Event()

                async def serve() -> None:
                    async with manager.run():
                        ready.set()
                        await asyncio.Event().wait()  # until cancelled by stop()

                self._task = asyncio.create_task(serve(), name="mcp-server")
                await ready.wait()
                self._manager = manager
                log.info("MCP server started at /mcp")
            return self._manager

    async def stop(self) -> None:
        async with self._lock:
            task, self._task, self._manager = self._task, None, None
            if task is not None:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await task
                log.info("MCP server stopped")
