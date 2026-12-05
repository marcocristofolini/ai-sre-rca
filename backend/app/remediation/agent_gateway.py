from __future__ import annotations

import asyncio
import contextvars
import hashlib
import hmac
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field, ValidationError

from app.agent_gateway.hub import authenticate_agent_token
from app.config import Settings
from app.operations import append_audit
from app.remediation.executor import (
    KubernetesScaleExecutor,
    RemediationDriftError,
    RemediationExecutionError,
    ScaleState,
)
from app.schemas import RemediationPlan

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/remediation/agent", tags=["remediation-agent"])


# Narrowest possible set of remediation RPCs — strictly deployments/scale.
ALLOWED_REMEDIATOR_METHODS: frozenset[str] = frozenset({
    "inspect_scale",
    "dry_run_scale",
    "execute_scale",
    "rollback_scale",
})


class ApprovalAttestation(BaseModel):
    plan_id: str
    tenant_id: str
    cluster: str
    namespace: str
    deployment: str
    action: Literal["execute_scale", "rollback_scale"]
    requested_by: str
    approved_by: str
    expires_at: datetime
    signature: str | None = None


def _canonical_attestation_bytes(att: ApprovalAttestation) -> bytes:
    payload = att.model_dump(mode="json", exclude={"signature"})
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_attestation(att: ApprovalAttestation, secret: str | None) -> ApprovalAttestation:
    if not secret:
        return att
    sig = hmac.new(secret.encode("utf-8"), _canonical_attestation_bytes(att), hashlib.sha256).hexdigest()
    return att.model_copy(update={"signature": f"sha256={sig}"})


def verify_attestation_signature(att: ApprovalAttestation, secret: str) -> bool:
    if not att.signature:
        return False
    expected = "sha256=" + hmac.new(
        secret.encode("utf-8"),
        _canonical_attestation_bytes(att),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(att.signature, expected)


class RemediatorRpcRequest(BaseModel):
    type: Literal["remediator_rpc_request"] = "remediator_rpc_request"
    request_id: str = Field(default_factory=lambda: f"remrpc-{uuid4().hex[:16]}")
    method: str
    kwargs: dict[str, Any] = Field(default_factory=dict)
    attestation: ApprovalAttestation | None = None


class RemediatorRpcResponse(BaseModel):
    type: Literal["remediator_rpc_response"] = "remediator_rpc_response"
    request_id: str
    ok: bool
    result: Any = None
    error: str | None = None
    error_type: str | None = None


@dataclass
class RemediatorConnection:
    tenant_id: str
    cluster_id: str
    cluster_name: str
    websocket: WebSocket
    agent_version: str = "0.8.0-rc.3"
    connected_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_seen_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    pending: dict[str, asyncio.Future[Any]] = field(default_factory=dict)
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class RemediatorAgentHub:
    """Manages opt-in outbound-only remediator agents keyed by (tenant_id, cluster_name)."""

    def __init__(self, *, default_timeout_seconds: float = 25.0) -> None:
        self.default_timeout_seconds = default_timeout_seconds
        self._connections: dict[tuple[str, str], RemediatorConnection] = {}
        self._lock = asyncio.Lock()

    async def register(
        self,
        *,
        tenant_id: str,
        cluster_id: str,
        cluster_name: str,
        websocket: WebSocket,
        agent_version: str = "0.8.0-rc.3",
    ) -> RemediatorConnection:
        key = (tenant_id, cluster_name)
        conn = RemediatorConnection(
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
                    fut.set_exception(RemediationExecutionError("remediator agent connection replaced"))
            previous.pending.clear()
        return conn

    async def unregister(self, tenant_id: str, cluster_name: str, conn: RemediatorConnection) -> None:
        key = (tenant_id, cluster_name)
        async with self._lock:
            if self._connections.get(key) is conn:
                self._connections.pop(key, None)
        for fut in conn.pending.values():
            if not fut.done():
                fut.set_exception(RemediationExecutionError(f"remediator agent disconnected: {cluster_name}"))
        conn.pending.clear()

    def is_connected(self, tenant_id: str, cluster_name: str) -> bool:
        return (tenant_id, cluster_name) in self._connections

    def handle_heartbeat(self, conn: RemediatorConnection) -> None:
        conn.last_seen_at = datetime.now(timezone.utc)

    def handle_response(self, conn: RemediatorConnection, response: RemediatorRpcResponse) -> None:
        conn.last_seen_at = datetime.now(timezone.utc)
        fut = conn.pending.pop(response.request_id, None)
        if fut is None or fut.done():
            return
        if response.ok:
            fut.set_result(response.result)
        elif response.error_type == "RemediationDriftError":
            fut.set_exception(RemediationDriftError(response.error or "scale drift detected"))
        else:
            fut.set_exception(
                RemediationExecutionError(
                    f"{response.error_type or 'RemediatorAgentError'}: {response.error or 'remote execution failed'}"
                )
            )

    async def invoke(
        self,
        tenant_id: str,
        cluster_name: str,
        method: str,
        kwargs: dict[str, Any],
        *,
        attestation: ApprovalAttestation | None = None,
    ) -> Any:
        if method not in ALLOWED_REMEDIATOR_METHODS:
            raise RemediationExecutionError(f"remediator method not allowed: {method}")
        conn = self._connections.get((tenant_id, cluster_name))
        if conn is None:
            raise RemediationExecutionError(
                f"no opt-in remediator agent connected for tenant={tenant_id} cluster={cluster_name}"
            )

        req = RemediatorRpcRequest(method=method, kwargs=kwargs, attestation=attestation)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[Any] = loop.create_future()
        conn.pending[req.request_id] = fut
        try:
            async with conn.send_lock:
                await conn.websocket.send_json(req.model_dump(mode="json"))
            return await asyncio.wait_for(fut, timeout=self.default_timeout_seconds)
        except asyncio.TimeoutError as exc:
            conn.pending.pop(req.request_id, None)
            raise RemediationExecutionError(
                f"remediator agent RPC '{method}' timed out for cluster={cluster_name}"
            ) from exc
        except Exception:
            conn.pending.pop(req.request_id, None)
            raise


@dataclass(frozen=True)
class _ExecutionContext:
    tenant_id: str
    plan: RemediationPlan | None = None


class HybridScaleExecutor:
    """Routes narrow deployments/scale operations to an opt-in outbound remediator agent
    when connected for (tenant_id, cluster), falling back to local KubernetesScaleExecutor
    for self-hosted in-cluster deployments.
    """

    def __init__(
        self,
        local_executor: KubernetesScaleExecutor,
        hub: RemediatorAgentHub,
        settings: Settings,
    ) -> None:
        self.local_executor = local_executor
        self.hub = hub
        self.settings = settings
        self._ctx: contextvars.ContextVar[_ExecutionContext | None] = contextvars.ContextVar(
            "remediation_exec_ctx", default=None
        )

    def set_execution_context(self, tenant_id: str, plan: RemediationPlan | None = None):
        return self._ctx.set(_ExecutionContext(tenant_id=tenant_id, plan=plan))

    def reset_execution_context(self, token) -> None:
        self._ctx.reset(token)

    def has_connected_agent(self, tenant_id: str, cluster: str) -> bool:
        return self.hub.is_connected(tenant_id, cluster)

    def _active_tenant(self) -> str:
        ctx = self._ctx.get()
        return ctx.tenant_id if ctx else self.settings.default_tenant_id

    def _build_attestation(
        self,
        action: Literal["execute_scale", "rollback_scale"],
        cluster: str,
        namespace: str,
        deployment: str,
    ) -> ApprovalAttestation:
        ctx = self._ctx.get()
        plan = ctx.plan if ctx else None
        if plan is None or not plan.approved_by:
            raise RemediationExecutionError(
                "remote remediation execution requires an approved RemediationPlan context"
            )
        att = ApprovalAttestation(
            plan_id=plan.id,
            tenant_id=plan.tenant_id,
            cluster=cluster,
            namespace=namespace,
            deployment=deployment,
            action=action,
            requested_by=plan.requested_by,
            approved_by=plan.approved_by,
            expires_at=plan.expires_at,
        )
        return sign_attestation(att, self.settings.remediation_signing_secret)

    async def inspect_scale(
        self,
        cluster: str,
        namespace: str,
        deployment: str,
    ) -> ScaleState:
        tenant_id = self._active_tenant()
        if self.hub.is_connected(tenant_id, cluster):
            raw = await self.hub.invoke(
                tenant_id,
                cluster,
                "inspect_scale",
                {"cluster": cluster, "namespace": namespace, "deployment": deployment},
            )
            return ScaleState(
                replicas=int(raw["replicas"]),
                resource_version=str(raw["resource_version"]),
            )
        return await self.local_executor.inspect_scale(cluster, namespace, deployment)

    async def dry_run_scale(
        self,
        cluster: str,
        namespace: str,
        deployment: str,
        desired_replicas: int,
        current: ScaleState,
    ) -> dict[str, Any]:
        tenant_id = self._active_tenant()
        if self.hub.is_connected(tenant_id, cluster):
            return await self.hub.invoke(
                tenant_id,
                cluster,
                "dry_run_scale",
                {
                    "cluster": cluster,
                    "namespace": namespace,
                    "deployment": deployment,
                    "desired_replicas": desired_replicas,
                    "current_replicas": current.replicas,
                    "current_resource_version": current.resource_version,
                },
            )
        return await self.local_executor.dry_run_scale(
            cluster, namespace, deployment, desired_replicas, current
        )

    async def execute_scale(
        self,
        cluster: str,
        namespace: str,
        deployment: str,
        desired_replicas: int,
        *,
        expected_replicas: int,
        expected_resource_version: str,
    ) -> dict[str, Any]:
        tenant_id = self._active_tenant()
        if self.hub.is_connected(tenant_id, cluster):
            att = self._build_attestation("execute_scale", cluster, namespace, deployment)
            return await self.hub.invoke(
                tenant_id,
                cluster,
                "execute_scale",
                {
                    "cluster": cluster,
                    "namespace": namespace,
                    "deployment": deployment,
                    "desired_replicas": desired_replicas,
                    "expected_replicas": expected_replicas,
                    "expected_resource_version": expected_resource_version,
                },
                attestation=att,
            )
        return await self.local_executor.execute_scale(
            cluster,
            namespace,
            deployment,
            desired_replicas,
            expected_replicas=expected_replicas,
            expected_resource_version=expected_resource_version,
        )

    async def rollback_scale(
        self,
        cluster: str,
        namespace: str,
        deployment: str,
        previous_replicas: int,
        *,
        expected_replicas: int,
        expected_resource_version: str,
    ) -> dict[str, Any]:
        tenant_id = self._active_tenant()
        if self.hub.is_connected(tenant_id, cluster):
            att = self._build_attestation("rollback_scale", cluster, namespace, deployment)
            return await self.hub.invoke(
                tenant_id,
                cluster,
                "rollback_scale",
                {
                    "cluster": cluster,
                    "namespace": namespace,
                    "deployment": deployment,
                    "previous_replicas": previous_replicas,
                    "expected_replicas": expected_replicas,
                    "expected_resource_version": expected_resource_version,
                },
                attestation=att,
            )
        return await self.local_executor.rollback_scale(
            cluster,
            namespace,
            deployment,
            previous_replicas,
            expected_replicas=expected_replicas,
            expected_resource_version=expected_resource_version,
        )


@router.websocket("/connect")
async def remediator_agent_connect(websocket: WebSocket):
    raw_token = websocket.headers.get("authorization") or websocket.headers.get("x-agent-token")
    repo = websocket.app.state.repo
    hub: RemediatorAgentHub = websocket.app.state.remediator_hub

    try:
        # Strictly requires role="remediator" (rejects read-only investigator tokens!).
        identity = await authenticate_agent_token(repo, raw_token, required_role="remediator")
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
    await append_audit(
        websocket.app,
        tenant_id=identity.tenant_id,
        actor=f"remediator-agent:{identity.token_id}",
        action="remediation.agent_connected",
        detail={"cluster_id": identity.cluster_id, "cluster": identity.cluster_name, "version": agent_version},
    )

    try:
        while True:
            raw = await websocket.receive_json()
            if not isinstance(raw, dict):
                continue
            msg_type = raw.get("type")
            if msg_type == "hello":
                await websocket.send_json({"type": "hello_ack", "cluster": identity.cluster_name, "role": "remediator"})
            elif msg_type == "heartbeat":
                hub.handle_heartbeat(conn)
                await websocket.send_json({"type": "heartbeat_ack"})
            elif msg_type == "remediator_rpc_response":
                try:
                    response = RemediatorRpcResponse.model_validate(raw)
                    hub.handle_response(conn, response)
                except ValidationError:
                    logger.warning("discarded malformed remediator rpc_response from cluster=%s", identity.cluster_name)
    except WebSocketDisconnect:
        pass
    finally:
        await hub.unregister(identity.tenant_id, identity.cluster_name, conn)
        try:
            await append_audit(
                websocket.app,
                tenant_id=identity.tenant_id,
                actor=f"remediator-agent:{identity.token_id}",
                action="remediation.agent_disconnected",
                detail={"cluster_id": identity.cluster_id, "cluster": identity.cluster_name},
            )
        except Exception:
            pass
