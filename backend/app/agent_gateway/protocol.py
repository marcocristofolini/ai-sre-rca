from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field


# Strict allow-list matching every read-only method on app.integrations.base.InvestigationTools.
# No arbitrary URLs, shell commands, or mutating actions may ever cross the investigator channel.
ALLOWED_AGENT_METHODS: frozenset[str] = frozenset({
    "capability_report",
    "get_pod",
    "get_node",
    "get_events",
    "get_cluster_events",
    "get_replicaset",
    "get_deployment",
    "get_statefulset",
    "list_pods_on_node",
    "get_hpa_for_target",
    "get_scaledobject_for_target",
    "prometheus_query",
    "prometheus_query_range",
    "service_graph",
    "tempo_search_traces",
    "tempo_get_trace",
    "tempo_metrics_query",
    "postgres_dependency_metrics",
    "kafka_dependency_metrics",
    "redis_dependency_metrics",
    "loki_query_range",
    "argocd_application",
    "github_commit",
    "karpenter_nodeclaim_for_node",
})


def encode_rpc_value(value: Any) -> Any:
    if isinstance(value, datetime):
        dt = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
        return {"__dt__": dt.isoformat()}
    if isinstance(value, dict):
        return {str(k): encode_rpc_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode_rpc_value(item) for item in value]
    return value


def decode_rpc_value(value: Any) -> Any:
    if isinstance(value, dict):
        if len(value) == 1 and "__dt__" in value and isinstance(value["__dt__"], str):
            parsed = datetime.fromisoformat(value["__dt__"].replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        return {k: decode_rpc_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [decode_rpc_value(item) for item in value]
    return value


class AgentHello(BaseModel):
    type: Literal["hello"] = "hello"
    agent_version: str = Field(default="0.8.0-rc.3", max_length=64)
    capabilities: list[str] = Field(default_factory=list)


class AgentHeartbeat(BaseModel):
    type: Literal["heartbeat"] = "heartbeat"
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class AgentRpcRequest(BaseModel):
    type: Literal["rpc_request"] = "rpc_request"
    request_id: str = Field(default_factory=lambda: f"rpc-{uuid4().hex[:16]}")
    method: str
    kwargs: dict[str, Any] = Field(default_factory=dict)


class AgentRpcResponse(BaseModel):
    type: Literal["rpc_response"] = "rpc_response"
    request_id: str
    ok: bool
    result: Any = None
    error: str | None = None
    error_type: str | None = None
