"""``aikensa mcp connect | tools | call``: the client side, talking to the running AIKENSA of this PC."""

from __future__ import annotations

import base64
import contextlib
import json
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

import anyio
import mcp_types as types
from mcp import Client

from aikensa import __version__

T = TypeVar("T")

OFF = (
    "AIKENSA does not answer at {url}: it is not running, or its MCP server is switched off "
    "(設定 → エージェント). / AIKENSA が起動していないか、MCP サーバーがオフです。"
)


class McpUnavailable(Exception):
    pass


async def _with(url: str, name: str, fn: Callable[[Client], Awaitable[T]]) -> T:
    """One short connection per request: AIKENSA may restart or be switched off in between."""
    who = types.Implementation(name=name, version=__version__)
    try:
        async with Client(url, client_info=who) as client:
            return await fn(client)
    except Exception as exc:  # connection refused / 404 (also inside an exception group)
        raise McpUnavailable(OFF.format(url=url.partition("?")[0])) from exc


def _input(name: str, schema: dict[str, Any], required: bool) -> str:
    """``group_by=reason|hour|...``; ``[name]`` = may be left out."""
    values = next((s["enum"] for s in (schema, *schema.get("anyOf", ())) if "enum" in s), None)
    text = name + (f"={'|'.join(map(str, values))}" if values else "")
    return text if required else f"[{text}]"


def list_tools(url: str, name: str = "aikensa-cli") -> tuple[list[dict[str, Any]], str | None]:
    """(the commands that are on, what else exists but is switched off)."""

    async def get(c: Client) -> types.ListToolsResult:
        return await c.list_tools()

    res = anyio.run(_with, url, name, get)
    rows = [
        {
            "name": t.name,
            "area": (t.meta or {}).get("aikensa/area"),
            "type": (t.meta or {}).get("aikensa/type"),
            "inputs": [
                _input(k, v, k in (t.input_schema.get("required") or []))
                for k, v in (t.input_schema.get("properties") or {}).items()
            ],
            "description": t.description,
        }
        for t in res.tools
    ]
    return rows, (res.meta or {}).get("aikensa/switched_off")


def pretty(v: Any, pad: str = "") -> str:
    """Readable JSON: what fits on one line stays on one line (a pitch, a list of numbers)."""
    line = json.dumps(v, ensure_ascii=False)
    if not isinstance(v, (dict, list)) or not v or len(pad) + len(line) <= 150:
        return line
    inner = pad + "  "
    if isinstance(v, dict):
        rows = [f"{inner}{json.dumps(k, ensure_ascii=False)}: {pretty(x, inner)}" for k, x in v.items()]
    else:
        rows = [inner + pretty(x, inner) for x in v]
    a, b = "{}" if isinstance(v, dict) else "[]"
    return f"{a}\n" + ",\n".join(rows) + f"\n{pad}{b}"


def call_tool(
    url: str, tool: str, args: dict[str, Any], name: str = "aikensa-cli"
) -> tuple[bool, str, bytes | None]:
    """(done, answer as readable JSON, picture)."""
    r = anyio.run(_with, url, name, lambda c: c.call_tool(tool, args))
    text, jpg = "", None
    for c in r.content:
        if isinstance(c, types.TextContent):
            text += c.text
        elif isinstance(c, types.ImageContent):
            jpg = base64.b64decode(c.data)
    with contextlib.suppress(ValueError):
        text = pretty(json.loads(text))
    return not r.is_error, text, jpg


def bridge(url: str) -> None:
    """Serve MCP over stdin / stdout and pass everything on to the running AIKENSA. The agent's own name goes
    along, so the question on the screen and the log name it."""
    from mcp.server.lowlevel import Server
    from mcp.server.stdio import stdio_server

    from aikensa.assistant.mcp_server import INSTRUCTIONS

    def who(ctx: Any) -> str:
        params = ctx.session.client_params
        return params.client_info.name if params else "agent"

    async def on_list(ctx: Any, params: Any) -> types.ListToolsResult:
        return await _with(url, who(ctx), lambda c: c.list_tools())

    async def on_call(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        try:
            return await _with(url, who(ctx), lambda c: c.call_tool(params.name, params.arguments or {}))
        except McpUnavailable as exc:
            return types.CallToolResult(
                content=[types.TextContent(type="text", text=str(exc))], is_error=True
            )

    server = Server(
        "aikensa",
        version=__version__,
        title="AIKENSA",
        instructions=INSTRUCTIONS,
        on_list_tools=on_list,
        on_call_tool=on_call,
    )

    async def main() -> None:
        async with stdio_server() as (read, write):
            await server.run(read, write, server.create_initialization_options())

    anyio.run(main)
