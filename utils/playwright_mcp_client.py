"""Playwright MCP client with persistent SSE session.

Why this matters
----------------
@playwright/mcp HTTP mode deletes the browser session the moment the SSE
connection closes.  If we send independent POST requests (one per tool call),
each call gets a brand-new blank browser tab — navigation is lost immediately.

Fix: open ONE SSE connection at the start of each scraping run and keep it
alive for the entire run.  All tool calls re-use the same sessionId, so the
browser stays on the navigated page between calls.

Usage
-----
    async with PlaywrightMCPSession() as pw:
        await pw.navigate("https://...")
        await pw.scroll(400)
        data = await pw.evaluate("return document.title")

Transport
---------
  GET  /sse                         → SSE stream; first event gives sessionId
  POST /messages?sessionId=<id>     → send JSON-RPC; result arrives on SSE
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from typing import Any

import httpx
from httpx_sse import aconnect_sse

logger = logging.getLogger(__name__)

PLAYWRIGHT_MCP_URL = os.environ.get("PLAYWRIGHT_MCP_URL", "http://localhost:8931")
JSONRPC = "2.0"


class PlaywrightMCPError(RuntimeError):
    pass


class PlaywrightMCPSession:
    """Async context manager that owns one persistent SSE session."""

    def __init__(self, base_url: str | None = None):
        self._base_url = base_url or PLAYWRIGHT_MCP_URL
        self._messages_path: str | None = None
        self._pending: dict[str, asyncio.Future] = {}
        self._client: httpx.AsyncClient | None = None
        self._sse_task: asyncio.Task | None = None
        self._ready = asyncio.Event()

    # ------------------------------------------------------------------
    # Session lifecycle
    # ------------------------------------------------------------------

    async def __aenter__(self) -> "PlaywrightMCPSession":
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            timeout=httpx.Timeout(connect=10.0, read=120.0, write=30.0, pool=10.0),
        )
        self._sse_task = asyncio.create_task(self._sse_listener())
        try:
            await asyncio.wait_for(self._ready.wait(), timeout=30.0)
        except asyncio.TimeoutError:
            raise PlaywrightMCPError(
                f"Playwright MCP server at {self._base_url} did not send a session endpoint "
                "within 15s. Is the sidecar running?"
            )
        await self._initialize()
        return self

    async def __aexit__(self, *_) -> None:
        if self._sse_task:
            self._sse_task.cancel()
            try:
                await self._sse_task
            except asyncio.CancelledError:
                pass
        if self._client:
            await self._client.aclose()

    # ------------------------------------------------------------------
    # SSE background listener
    # ------------------------------------------------------------------

    async def _sse_listener(self) -> None:
        max_attempts = 6
        retry_delay = 2.0
        for attempt in range(max_attempts):
            try:
                async with aconnect_sse(self._client, "GET", "/sse") as source:
                    async for event in source.aiter_sse():
                        if event.event == "endpoint":
                            # data: /messages?sessionId=abc123
                            self._messages_path = event.data.strip()
                            logger.debug("Playwright MCP session endpoint: %s", self._messages_path)
                            self._ready.set()
                        elif event.event == "message":
                            try:
                                msg = json.loads(event.data)
                            except json.JSONDecodeError:
                                continue
                            rid = msg.get("id")
                            if rid and rid in self._pending:
                                fut = self._pending.pop(rid)
                                if not fut.done():
                                    fut.set_result(msg)
                return  # clean disconnect
            except asyncio.CancelledError:
                return
            except Exception as e:
                if attempt < max_attempts - 1:
                    logger.warning(
                        "Playwright MCP SSE attempt %d/%d failed (%s) — retrying in %.0fs",
                        attempt + 1, max_attempts, e, retry_delay,
                    )
                    await asyncio.sleep(retry_delay)
                else:
                    logger.error("SSE listener error: %s", e)
                    if not self._ready.is_set():
                        self._ready.set()

    # ------------------------------------------------------------------
    # JSON-RPC helpers
    # ------------------------------------------------------------------

    async def _post(self, payload: dict) -> None:
        """Fire a JSON-RPC message; response arrives via SSE."""
        assert self._messages_path, "Session not established"
        await self._client.post(
            self._messages_path,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=30.0,
        )

    async def _request(self, method: str, params: dict, timeout: float = 60.0) -> dict:
        rid = str(uuid.uuid4())
        loop = asyncio.get_event_loop()
        fut: asyncio.Future = loop.create_future()
        self._pending[rid] = fut
        await self._post({"jsonrpc": JSONRPC, "id": rid, "method": method, "params": params})
        result = await asyncio.wait_for(fut, timeout=timeout)
        if "error" in result:
            raise PlaywrightMCPError(f"MCP error: {result['error']}")
        return result.get("result", {})

    async def _notify(self, method: str, params: dict | None = None) -> None:
        """Fire-and-forget JSON-RPC notification (no id)."""
        await self._post({"jsonrpc": JSONRPC, "method": method, "params": params or {}})

    async def _initialize(self) -> None:
        await self._request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "real-estate-agent", "version": "1.0"},
            },
        )
        await self._notify("notifications/initialized")

    # ------------------------------------------------------------------
    # Tool call helper
    # ------------------------------------------------------------------

    def _text(self, result: dict) -> str:
        content = result.get("content", [])
        if isinstance(content, list):
            return "\n".join(
                c.get("text", "") for c in content
                if isinstance(c, dict) and c.get("type") == "text"
            )
        return str(content)

    async def _tool(self, name: str, args: dict, timeout: float = 60.0) -> dict:
        return await self._request(
            "tools/call", {"name": name, "arguments": args}, timeout=timeout
        )

    # ------------------------------------------------------------------
    # High-level browser helpers
    # ------------------------------------------------------------------

    async def navigate(self, url: str) -> str:
        result = await self._tool("browser_navigate", {"url": url}, timeout=30.0)
        return self._text(result)

    async def snapshot(self) -> str:
        result = await self._tool("browser_snapshot", {})
        return self._text(result)

    async def evaluate(self, expression: str, timeout: float = 30.0) -> Any:
        result = await self._tool("browser_evaluate", {"function": expression}, timeout=timeout)
        text = self._text(result)
        # Strip trailing markdown sections ("### Ran Playwright code", "### Page", etc.)
        if "\n### " in text:
            text = text.split("\n### ")[0].strip()
        # Strip leading "### Result\n" header that browser_evaluate prepends
        if text.lstrip().startswith("#") and "\n" in text:
            text = text.split("\n", 1)[1].strip()
        try:
            return json.loads(text)
        except (json.JSONDecodeError, ValueError):
            return text

    async def scroll(self, delta_y: int = 600) -> None:
        await self._tool(
            "browser_scroll",
            {"x": 0, "y": delta_y, "deltaX": 0, "deltaY": delta_y},
            timeout=15.0,
        )

    async def click(self, selector: str) -> str:
        result = await self._tool("browser_click", {"selector": selector})
        return self._text(result)

    async def wait_for(self, selector: str, timeout_ms: int = 5000) -> bool:
        try:
            await self._tool("browser_wait_for", {"selector": selector, "timeout": timeout_ms})
            return True
        except PlaywrightMCPError:
            return False
