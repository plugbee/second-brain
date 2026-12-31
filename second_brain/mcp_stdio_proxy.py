"""
Thin stdio→HTTP MCP proxy for Claude Desktop.

Bridges MCP stdio transport (required by Claude Desktop) to the HTTP MCP server
already running at http://127.0.0.1:8000/mcp via launchd.

Does NOT open pyoxigraph — the HTTP server holds the sole RocksDB LOCK.

Launch via Claude Desktop claude_desktop_config.json:
  "command": ".venv/bin/python -m second_brain.mcp_stdio_proxy"
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import os

from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from mcp.client.streamable_http import streamablehttp_client
from mcp import ClientSession
import mcp.types as types

HTTP_URL = os.getenv("SECOND_BRAIN_HTTP_URL", "http://127.0.0.1:8000/mcp")
_MAX_RETRIES = 4
_RETRY_DELAY = 1.5  # seconds, doubled each attempt

app = Server("second-brain")


async def _http_session(coro_fn, *args, **kwargs):
    """Call coro_fn(session, *args, **kwargs) with retry on transient failures.

    Handles server restarts: the HTTP server rejects stale sessions with 400,
    which surfaces as an ExceptionGroup from streamablehttp_client's TaskGroup.
    """
    last_exc: BaseException | None = None
    for attempt in range(_MAX_RETRIES):
        try:
            async with streamablehttp_client(HTTP_URL) as (read, write, _):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await coro_fn(session, *args, **kwargs)
        except Exception as exc:
            last_exc = exc
            if attempt < _MAX_RETRIES - 1:
                await asyncio.sleep(_RETRY_DELAY * (2 ** attempt))
    raise RuntimeError(f"HTTP MCP server unreachable after {_MAX_RETRIES} attempts") from last_exc


@app.list_tools()
async def list_tools() -> list[types.Tool]:
    async def _call(session: ClientSession) -> list[types.Tool]:
        result = await session.list_tools()
        return result.tools
    return await _http_session(_call)


@app.call_tool()
async def call_tool(
    name: str,
    arguments: dict,
) -> list[types.TextContent | types.ImageContent | types.EmbeddedResource]:
    async def _call(session: ClientSession) -> list:
        result = await session.call_tool(name, arguments=arguments)
        return result.content
    return await _http_session(_call)


async def main() -> None:
    async with stdio_server() as (read_stream, write_stream):
        await app.run(
            read_stream,
            write_stream,
            app.create_initialization_options(),
        )


if __name__ == "__main__":
    asyncio.run(main())
