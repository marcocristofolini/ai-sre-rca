from __future__ import annotations

import asyncio
import json
import logging
import os

import websockets

from app.agent.client import AgentDispatcher
from app.agent_gateway.protocol import AgentHeartbeat, AgentHello, AgentRpcRequest
from app.config import get_settings
from app.integrations.demo import DemoTools
from app.integrations.http_tools import ReadOnlyHTTPTools
from app.observability import configure_logging

logger = logging.getLogger(__name__)
AGENT_VERSION = "0.8.0-rc.3"


def _ws_endpoint(control_plane_url: str) -> str:
    base = control_plane_url.strip().rstrip("/")
    if base.startswith("https://"):
        base = "wss://" + base[len("https://"):]
    elif base.startswith("http://"):
        base = "ws://" + base[len("http://"):]
    if base.endswith("/api/v1/agent/connect"):
        return base
    return f"{base}/api/v1/agent/connect"


async def _heartbeat_loop(ws, interval_seconds: float) -> None:
    while True:
        await asyncio.sleep(interval_seconds)
        await ws.send(AgentHeartbeat().model_dump_json())


async def run_agent_once(
    *,
    control_plane_url: str,
    agent_token: str,
    dispatcher: AgentDispatcher,
    heartbeat_interval_seconds: float = 20.0,
) -> None:
    url = _ws_endpoint(control_plane_url)
    headers = {
        "Authorization": f"Bearer {agent_token}",
        "X-Agent-Version": AGENT_VERSION,
    }
    async with websockets.connect(url, additional_headers=headers, ping_interval=20, ping_timeout=20) as ws:
        await ws.send(AgentHello(agent_version=AGENT_VERSION).model_dump_json())
        hb_task = asyncio.create_task(_heartbeat_loop(ws, heartbeat_interval_seconds))
        try:
            async for raw in ws:
                if not isinstance(raw, str):
                    continue
                msg = json.loads(raw)
                if not isinstance(msg, dict):
                    continue
                if msg.get("type") == "rpc_request":
                    req = AgentRpcRequest.model_validate(msg)
                    resp = await dispatcher.dispatch(req)
                    await ws.send(resp.model_dump_json())
        finally:
            hb_task.cancel()
            try:
                await hb_task
            except asyncio.CancelledError:
                pass


async def run_agent_forever() -> int:
    settings = get_settings()
    configure_logging(settings.log_level, json_logs=settings.log_json)
    control_plane_url = os.getenv("TRACECROFT_CONTROL_PLANE_URL", "").strip()
    agent_token = os.getenv("TRACECROFT_AGENT_TOKEN", "").strip()
    cluster_name = os.getenv("TRACECROFT_CLUSTER_NAME", "").strip() or None
    if not control_plane_url or not agent_token:
        raise RuntimeError(
            "TRACECROFT_CONTROL_PLANE_URL and TRACECROFT_AGENT_TOKEN are required"
        )

    tools = DemoTools() if settings.demo_mode else ReadOnlyHTTPTools(settings)
    dispatcher = AgentDispatcher(tools, cluster_name=cluster_name)
    backoff = 1.0
    while True:
        try:
            logger.info("Connecting read-only Tracecroft agent to %s", _ws_endpoint(control_plane_url))
            await run_agent_once(
                control_plane_url=control_plane_url,
                agent_token=agent_token,
                dispatcher=dispatcher,
            )
            backoff = 1.0
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Agent connection dropped (%s); retrying in %.1fs", exc.__class__.__name__, backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2.0, 30.0)


def main() -> None:
    raise SystemExit(asyncio.run(run_agent_forever()))


if __name__ == "__main__":
    main()
