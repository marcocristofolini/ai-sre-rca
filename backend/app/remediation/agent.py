from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

import websockets

from app.config import get_settings
from app.observability import configure_logging
from app.remediation.agent_gateway import (
    ALLOWED_REMEDIATOR_METHODS,
    ApprovalAttestation,
    RemediatorRpcRequest,
    RemediatorRpcResponse,
    verify_attestation_signature,
)
from app.remediation.executor import (
    KubernetesScaleExecutor,
    RemediationDriftError,
    ScaleState,
)

logger = logging.getLogger(__name__)
REMEDIATOR_AGENT_VERSION = "0.8.0-rc.3"


class RemediatorAgentDispatcher:
    """In-cluster opt-in remediator dispatcher enforcing local namespace allow-list,
    replica bounds, four-eyes approval, TTL, and optional HMAC attestation signature
    before delegating to the narrow deployments/scale executor.
    """

    def __init__(
        self,
        local_executor: Any,
        *,
        allowed_namespaces: frozenset[str],
        min_replicas: int = 1,
        max_replicas: int = 20,
        max_replica_delta: int = 3,
        require_distinct_approver: bool = True,
        signing_secret: str | None = None,
    ) -> None:
        self.local_executor = local_executor
        self.allowed_namespaces = allowed_namespaces
        self.min_replicas = min_replicas
        self.max_replicas = max_replicas
        self.max_replica_delta = max_replica_delta
        self.require_distinct_approver = require_distinct_approver
        self.signing_secret = signing_secret

    def _validate_namespace(self, namespace: str) -> str | None:
        if not self.allowed_namespaces:
            return "no target namespaces are locally allow-listed on this remediator agent"
        if namespace not in self.allowed_namespaces:
            return f"namespace '{namespace}' is not locally allow-listed on this remediator agent"
        return None

    def _validate_replicas(self, target: int, current: int | None = None) -> str | None:
        if target < self.min_replicas or target > self.max_replicas:
            return f"target replicas {target} outside local bounds [{self.min_replicas}, {self.max_replicas}]"
        if current is not None and abs(target - current) > self.max_replica_delta:
            return f"replica delta {abs(target - current)} exceeds local max_replica_delta={self.max_replica_delta}"
        return None

    def _validate_attestation(
        self,
        att: ApprovalAttestation | None,
        *,
        expected_action: str,
        namespace: str,
        deployment: str,
    ) -> str | None:
        if att is None:
            return "mutating remediation requires a signed four-eyes ApprovalAttestation"
        if att.action != expected_action:
            return f"attestation action '{att.action}' does not match '{expected_action}'"
        if att.namespace != namespace or att.deployment != deployment:
            return "attestation target does not match requested namespace/deployment"
        if self.require_distinct_approver and att.approved_by == att.requested_by:
            return "four-eyes violation: approver must differ from requester"
        exp = att.expires_at if att.expires_at.tzinfo else att.expires_at.replace(tzinfo=timezone.utc)
        if exp <= datetime.now(timezone.utc):
            return "remediation approval attestation has expired"
        if self.signing_secret and not verify_attestation_signature(att, self.signing_secret):
            return "invalid remediation approval attestation signature"
        return None

    async def dispatch(self, request: RemediatorRpcRequest) -> RemediatorRpcResponse:
        if request.method not in ALLOWED_REMEDIATOR_METHODS:
            return RemediatorRpcResponse(
                request_id=request.request_id,
                ok=False,
                error=f"method '{request.method}' is not allowed on remediator agent",
                error_type="MethodNotAllowed",
            )

        kw = request.kwargs
        cluster = str(kw.get("cluster", ""))
        namespace = str(kw.get("namespace", ""))
        deployment = str(kw.get("deployment", ""))
        if not (cluster and namespace and deployment):
            return RemediatorRpcResponse(
                request_id=request.request_id,
                ok=False,
                error="cluster, namespace, and deployment are required",
                error_type="InvalidArguments",
            )

        ns_err = self._validate_namespace(namespace)
        if ns_err:
            return RemediatorRpcResponse(
                request_id=request.request_id,
                ok=False,
                error=ns_err,
                error_type="NamespacePolicyDenied",
            )

        try:
            if request.method == "inspect_scale":
                state = await self.local_executor.inspect_scale(cluster, namespace, deployment)
                return RemediatorRpcResponse(
                    request_id=request.request_id,
                    ok=True,
                    result={"replicas": state.replicas, "resource_version": state.resource_version},
                )

            if request.method == "dry_run_scale":
                desired = int(kw["desired_replicas"])
                cur_replicas = int(kw["current_replicas"])
                rep_err = self._validate_replicas(desired, cur_replicas)
                if rep_err:
                    return RemediatorRpcResponse(
                        request_id=request.request_id,
                        ok=False,
                        error=rep_err,
                        error_type="ReplicaPolicyDenied",
                    )
                state = ScaleState(
                    replicas=cur_replicas,
                    resource_version=str(kw["current_resource_version"]),
                )
                result = await self.local_executor.dry_run_scale(
                    cluster, namespace, deployment, desired, state
                )
                return RemediatorRpcResponse(request_id=request.request_id, ok=True, result=result)

            if request.method == "execute_scale":
                att_err = self._validate_attestation(
                    request.attestation,
                    expected_action="execute_scale",
                    namespace=namespace,
                    deployment=deployment,
                )
                if att_err:
                    return RemediatorRpcResponse(
                        request_id=request.request_id,
                        ok=False,
                        error=att_err,
                        error_type="AttestationRejected",
                    )
                desired = int(kw["desired_replicas"])
                expected = int(kw["expected_replicas"])
                rep_err = self._validate_replicas(desired, expected)
                if rep_err:
                    return RemediatorRpcResponse(
                        request_id=request.request_id,
                        ok=False,
                        error=rep_err,
                        error_type="ReplicaPolicyDenied",
                    )
                result = await self.local_executor.execute_scale(
                    cluster,
                    namespace,
                    deployment,
                    desired,
                    expected_replicas=expected,
                    expected_resource_version=str(kw["expected_resource_version"]),
                )
                return RemediatorRpcResponse(request_id=request.request_id, ok=True, result=result)

            if request.method == "rollback_scale":
                att_err = self._validate_attestation(
                    request.attestation,
                    expected_action="rollback_scale",
                    namespace=namespace,
                    deployment=deployment,
                )
                if att_err:
                    return RemediatorRpcResponse(
                        request_id=request.request_id,
                        ok=False,
                        error=att_err,
                        error_type="AttestationRejected",
                    )
                previous = int(kw["previous_replicas"])
                expected = int(kw["expected_replicas"])
                rep_err = self._validate_replicas(previous, expected)
                if rep_err:
                    return RemediatorRpcResponse(
                        request_id=request.request_id,
                        ok=False,
                        error=rep_err,
                        error_type="ReplicaPolicyDenied",
                    )
                result = await self.local_executor.rollback_scale(
                    cluster,
                    namespace,
                    deployment,
                    previous,
                    expected_replicas=expected,
                    expected_resource_version=str(kw["expected_resource_version"]),
                )
                return RemediatorRpcResponse(request_id=request.request_id, ok=True, result=result)

            return RemediatorRpcResponse(
                request_id=request.request_id,
                ok=False,
                error="unsupported method",
                error_type="MethodNotAllowed",
            )
        except RemediationDriftError as exc:
            return RemediatorRpcResponse(
                request_id=request.request_id,
                ok=False,
                error=str(exc),
                error_type="RemediationDriftError",
            )
        except Exception as exc:
            return RemediatorRpcResponse(
                request_id=request.request_id,
                ok=False,
                error=f"remediation action failed ({exc.__class__.__name__})",
                error_type=exc.__class__.__name__,
            )


def _ws_remediator_endpoint(control_plane_url: str) -> str:
    base = control_plane_url.strip().rstrip("/")
    if base.startswith("https://"):
        base = "wss://" + base[len("https://"):]
    elif base.startswith("http://"):
        base = "ws://" + base[len("http://"):]
    if base.endswith("/api/v1/remediation/agent/connect"):
        return base
    return f"{base}/api/v1/remediation/agent/connect"


async def run_remediator_agent_forever() -> int:
    settings = get_settings()
    configure_logging(settings.log_level, json_logs=settings.log_json)
    control_plane_url = os.getenv("TRACECROFT_REMEDIATOR_CONTROL_PLANE_URL", "").strip()
    token = os.getenv("TRACECROFT_REMEDIATOR_TOKEN", "").strip()
    if not control_plane_url or not token:
        raise RuntimeError(
            "TRACECROFT_REMEDIATOR_CONTROL_PLANE_URL and TRACECROFT_REMEDIATOR_TOKEN are required"
        )
    if not settings.remediation_allowed_namespace_set:
        raise RuntimeError(
            "REMEDIATION_ALLOWED_NAMESPACES must list at least one namespace for opt-in remediator agent"
        )

    dispatcher = RemediatorAgentDispatcher(
        KubernetesScaleExecutor(settings),
        allowed_namespaces=settings.remediation_allowed_namespace_set,
        min_replicas=settings.remediation_min_replicas,
        max_replicas=settings.remediation_max_replicas,
        max_replica_delta=settings.remediation_max_replica_delta,
        require_distinct_approver=settings.remediation_require_distinct_approver,
        signing_secret=settings.remediation_signing_secret,
    )
    url = _ws_remediator_endpoint(control_plane_url)
    headers = {
        "Authorization": f"Bearer {token}",
        "X-Agent-Version": REMEDIATOR_AGENT_VERSION,
    }
    backoff = 1.0
    while True:
        try:
            logger.info("Connecting opt-in Tracecroft remediator agent to %s", url)
            async with websockets.connect(url, additional_headers=headers, ping_interval=20, ping_timeout=20) as ws:
                await ws.send(json.dumps({"type": "hello", "agent_version": REMEDIATOR_AGENT_VERSION}))
                async for raw in ws:
                    if not isinstance(raw, str):
                        continue
                    msg = json.loads(raw)
                    if isinstance(msg, dict) and msg.get("type") == "remediator_rpc_request":
                        req = RemediatorRpcRequest.model_validate(msg)
                        resp = await dispatcher.dispatch(req)
                        await ws.send(resp.model_dump_json())
            backoff = 1.0
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Remediator agent disconnected (%s); retrying in %.1fs", exc.__class__.__name__, backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2.0, 30.0)


def main() -> None:
    raise SystemExit(asyncio.run(run_remediator_agent_forever()))


if __name__ == "__main__":
    main()
