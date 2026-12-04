from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from fastapi import HTTPException, WebSocket, status

from app.agent_gateway.protocol import (
    ALLOWED_AGENT_METHODS,
    AgentRpcRequest,
    AgentRpcResponse,
    encode_rpc_value,
)
from app.auth import hash_token


class AgentDisconnectedError(RuntimeError):
    """Raised when a target cluster's outbound agent is not connected."""


class AgentMethodNotAllowedError(PermissionError):
    """Raised when an RPC call attempts a method outside ALLOWED_AGENT_METHODS."""


class AgentRpcError(RuntimeError):
    """Raised when a connected cluster agent returns an execution error."""


@dataclass(frozen=True)
class AuthenticatedAgent:
    token_id: str
    cluster_id: str
    cluster_name: str
    tenant_id: str
    role: str


@dataclass
class AgentConnection:
    tenant_id: str
    cluster_id: str
    cluster_name: str
    websocket: WebSocket
    agent_version: str = "unknown"
    connected_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_seen_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    pending: dict[str, asyncio.Future[Any]] = field(default_factory=dict)
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


async def authenticate_agent_token(
    repo: Any,
    raw_token: str | None,
    *,
    required_role: str = "investigator",
) -> AuthenticatedAgent:
    if not raw_token or not raw_token.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing agent bearer token",
        )
    token = raw_token.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()

    if repo is None or not hasattr(repo, "get_cluster_token_by_hash"):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="cluster token store unavailable",
        )
    record = await repo.get_cluster_token_by_hash(hash_token(token))
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="invalid agent token",
        )
    if record.get("revoked_at") is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="agent token has been revoked",
        )
    expires_at = record.get("expires_at")
    if expires_at is not None:
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at <= datetime.now(timezone.utc):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="agent token has expired",
            )
    if record.get("role") != required_role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"agent token role '{record.get('role')}' is not authorized for '{required_role}' channel",
        )

    cluster = await repo.get_cluster(record["cluster_id"], tenant_id=record["tenant_id"])
    if cluster is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="cluster associated with token no longer exists",
        )
    if hasattr(repo, "touch_cluster_token"):
        await repo.touch_cluster_token(record["id"])
    return AuthenticatedAgent(
        token_id=record["id"],
        cluster_id=cluster.id,
        cluster_name=cluster.name,
        tenant_id=cluster.tenant_id,
        role=record["role"],
    )


class AgentHub:
    """Tracks live outbound-only read-only cluster agents keyed by (tenant_id, cluster_name)."""

    def __init__(self, *, default_timeout_seconds: float = 20.0, max_pending_per_agent: int = 64) -> None:
        self.default_timeout_seconds = default_timeout_seconds
        self.max_pending_per_agent = max_pending_per_agent
        self._connections: dict[tuple[str, str], AgentConnection] = {}
        self._lock = asyncio.Lock()

    async def register(
        self,
        *,
        tenant_id: str,
        cluster_id: str,
        cluster_name: str,
        websocket: WebSocket,
        agent_version: str = "unknown",
    ) -> AgentConnection:
        key = (tenant_id, cluster_name)
        conn = AgentConnection(
            tenant_id=tenant_id,
            cluster_id=cluster_id,
            cluster_name=cluster_name,
            websocket=websocket,
            agent_version=agent_version,
        )
        async with self._lock:
            previous = self._connections.get(key)
            self._connections[key] = conn
        if previous is not None:
            for fut in previous.pending.values():
                if not fut.done():
                    fut.set_exception(AgentDisconnectedError("agent connection replaced"))
            previous.pending.clear()
        return conn

    async def unregister(self, tenant_id: str, cluster_name: str, conn: AgentConnection) -> None:
        key = (tenant_id, cluster_name)
        async with self._lock:
            if self._connections.get(key) is conn:
                self._connections.pop(key, None)
        for fut in conn.pending.values():
            if not fut.done():
                fut.set_exception(AgentDisconnectedError(f"agent disconnected: {cluster_name}"))
        conn.pending.clear()

    def is_connected(self, tenant_id: str, cluster_name: str) -> bool:
        return (tenant_id, cluster_name) in self._connections

    def connection_info(self, tenant_id: str, cluster_name: str) -> dict[str, Any] | None:
        conn = self._connections.get((tenant_id, cluster_name))
        if conn is None:
            return None
        return {
            "tenant_id": conn.tenant_id,
            "cluster_id": conn.cluster_id,
            "cluster_name": conn.cluster_name,
            "agent_version": conn.agent_version,
            "connected_at": conn.connected_at,
            "last_seen_at": conn.last_seen_at,
        }

    def handle_heartbeat(self, conn: AgentConnection) -> None:
        conn.last_seen_at = datetime.now(timezone.utc)

    def handle_response(self, conn: AgentConnection, response: AgentRpcResponse) -> None:
        conn.last_seen_at = datetime.now(timezone.utc)
        fut = conn.pending.pop(response.request_id, None)
        if fut is None or fut.done():
            return
        if response.ok:
            fut.set_result(response.result)
        else:
            fut.set_exception(
                AgentRpcError(
                    f"{response.error_type or 'AgentError'}: {response.error or 'remote execution failed'}"
                )
            )

    async def invoke(
        self,
        tenant_id: str,
        cluster_name: str,
        method: str,
        kwargs: dict[str, Any],
        *,
        timeout_seconds: float | None = None,
    ) -> Any:
        if method not in ALLOWED_AGENT_METHODS:
            raise AgentMethodNotAllowedError(f"agent method not allowed: {method}")

        conn = self._connections.get((tenant_id, cluster_name))
        if conn is None:
            raise AgentDisconnectedError(
                f"no read-only agent connected for tenant={tenant_id} cluster={cluster_name}"
            )
        if len(conn.pending) >= self.max_pending_per_agent:
            raise AgentRpcError(f"agent in-flight request limit reached for {cluster_name}")

        req = AgentRpcRequest(method=method, kwargs=encode_rpc_value(kwargs))
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        conn.pending[req.request_id] = fut

        try:
            async with conn.send_lock:
                await conn.websocket.send_json(req.model_dump(mode="json"))
            return await asyncio.wait_for(
                fut,
                timeout=timeout_seconds or self.default_timeout_seconds,
            )
        except asyncio.TimeoutError as exc:
            conn.pending.pop(req.request_id, None)
            raise TimeoutError(
                f"agent RPC '{method}' timed out for cluster={cluster_name}"
            ) from exc
        except Exception:
            conn.pending.pop(req.request_id, None)
            raise
