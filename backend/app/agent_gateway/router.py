from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from app.agent_gateway.hub import AuthenticatedAgent, authenticate_agent_token
from app.agent_gateway.protocol import AgentHello, AgentRpcResponse
from app.awareness.inventory import (
    AuthoritativeInventoryRequest,
    AuthoritativeInventorySnapshot,
    InventorySnapshotConflictError,
)
from app.operations import append_audit

router = APIRouter(prefix="/api/v1/agent", tags=["agent-gateway"])
logger = logging.getLogger(__name__)


async def _require_investigator_agent(
    request: Request,
    authorization: str | None = Header(default=None),
) -> AuthenticatedAgent:
    return await authenticate_agent_token(
        request.app.state.repo,
        authorization,
        required_role="investigator",
    )


@router.websocket("/connect")
async def agent_connect(websocket: WebSocket):
    raw_token = websocket.headers.get("authorization") or websocket.headers.get("x-agent-token")
    repo = websocket.app.state.repo
    hub = websocket.app.state.agent_hub

    try:
        identity = await authenticate_agent_token(repo, raw_token, required_role="investigator")
    except HTTPException as exc:
        await websocket.close(code=4401 if exc.status_code == 401 else 4403, reason=str(exc.detail))
        return

    await websocket.accept()
    agent_version = websocket.headers.get("x-agent-version", "0.8.0-rc.3")
    conn = await hub.register(
        tenant_id=identity.tenant_id,
        cluster_id=identity.cluster_id,
        cluster_name=identity.cluster_name,
        websocket=websocket,
        agent_version=agent_version,
    )
    if hasattr(repo, "update_cluster_status"):
        await repo.update_cluster_status(
            identity.cluster_id,
            agent_status="connected",
            agent_version=agent_version,
            last_seen_at=datetime.now(timezone.utc),
        )
    await append_audit(
        websocket.app,
        tenant_id=identity.tenant_id,
        actor=f"agent:{identity.token_id}",
        action="agent.connected",
        detail={"cluster_id": identity.cluster_id, "cluster": identity.cluster_name, "version": agent_version},
    )

    try:
        while True:
            raw = await websocket.receive_json()
            if not isinstance(raw, dict):
                continue
            msg_type = raw.get("type")
            if msg_type == "hello":
                try:
                    hello = AgentHello.model_validate(raw)
                    conn.agent_version = hello.agent_version
                    if hasattr(repo, "update_cluster_status"):
                        await repo.update_cluster_status(
                            identity.cluster_id,
                            agent_status="connected",
                            agent_version=hello.agent_version,
                            last_seen_at=datetime.now(timezone.utc),
                        )
                except ValidationError:
                    pass
                await websocket.send_json({"type": "hello_ack", "cluster": identity.cluster_name})
            elif msg_type == "heartbeat":
                hub.handle_heartbeat(conn)
                if hasattr(repo, "update_cluster_status"):
                    await repo.update_cluster_status(
                        identity.cluster_id,
                        agent_status="connected",
                        last_seen_at=datetime.now(timezone.utc),
                    )
                await websocket.send_json({"type": "heartbeat_ack"})
            elif msg_type == "rpc_response":
                try:
                    response = AgentRpcResponse.model_validate(raw)
                    hub.handle_response(conn, response)
                except ValidationError:
                    logger.warning("discarded malformed agent rpc_response from cluster=%s", identity.cluster_name)
    except WebSocketDisconnect:
        pass
    finally:
        await hub.unregister(identity.tenant_id, identity.cluster_name, conn)
        if hasattr(repo, "update_cluster_status"):
            await repo.update_cluster_status(
                identity.cluster_id,
                agent_status="disconnected",
                last_seen_at=datetime.now(timezone.utc),
            )
        try:
            await append_audit(
                websocket.app,
                tenant_id=identity.tenant_id,
                actor=f"agent:{identity.token_id}",
                action="agent.disconnected",
                detail={"cluster_id": identity.cluster_id, "cluster": identity.cluster_name},
            )
        except Exception:
            pass


@router.post("/inventory")
async def push_agent_inventory(
    payload: AuthoritativeInventoryRequest,
    request: Request,
    identity: AuthenticatedAgent = Depends(_require_investigator_agent),
):
    scoped = AuthoritativeInventorySnapshot(
        tenant_id=identity.tenant_id,
        cluster=identity.cluster_name,
        **payload.model_dump(),
    )
    try:
        result = await request.app.state.repo.reconcile_authoritative_inventory(
            scoped,
            actor=f"agent:{identity.token_id}",
        )
    except InventorySnapshotConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if hasattr(request.app.state.repo, "update_cluster_status"):
        await request.app.state.repo.update_cluster_status(
            identity.cluster_id,
            agent_status="connected",
            last_seen_at=datetime.now(timezone.utc),
        )
    return result.model_dump(mode="json")
