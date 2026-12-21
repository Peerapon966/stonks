"""Shared pooled httpx.AsyncClient per event loop (connection & TLS keep-alive reuse)."""

import asyncio
import weakref
from typing import Optional

import httpx

_LOOP_CLIENTS: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, httpx.AsyncClient]" = (
    weakref.WeakKeyDictionary()
)


def get_http_client() -> httpx.AsyncClient:
    """Return a shared pooled AsyncClient bound to the active event loop."""
    loop = asyncio.get_running_loop()
    client = _LOOP_CLIENTS.get(loop)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            timeout=httpx.Timeout(30.0, connect=10.0),
            limits=httpx.Limits(max_connections=40, max_keepalive_connections=20),
            follow_redirects=False,
        )
        _LOOP_CLIENTS[loop] = client
    return client


async def close_http_client() -> None:
    """Close the pooled AsyncClient for the current event loop (called during FastAPI shutdown)."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    client: Optional[httpx.AsyncClient] = _LOOP_CLIENTS.pop(loop, None)
    if client is not None and not client.is_closed:
        await client.aclose()
