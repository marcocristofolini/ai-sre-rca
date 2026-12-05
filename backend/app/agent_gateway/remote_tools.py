from __future__ import annotations

import contextvars
from datetime import datetime
from typing import Any

from app.agent_gateway.hub import AgentHub
from app.integrations.base import InvestigationTools
from app.observability import tenant_id_ctx


class RemoteAgentTools:
    """InvestigationTools implementation backed by a connected outbound cluster agent."""

    def __init__(self, hub: AgentHub, tenant_id: str, cluster: str) -> None:
        self._hub = hub
        self._tenant_id = tenant_id
        self._cluster = cluster

    async def _call(self, method: str, **kwargs: Any) -> Any:
        return await self._hub.invoke(self._tenant_id, self._cluster, method, kwargs)

    async def capability_report(self, cluster: str) -> list[dict[str, Any]]:
        return await self._call("capability_report", cluster=cluster)

    async def get_pod(self, namespace: str, pod: str) -> dict[str, Any]:
        return await self._call("get_pod", namespace=namespace, pod=pod)

    async def get_node(self, node: str) -> dict[str, Any]:
        return await self._call("get_node", node=node)

    async def get_events(self, namespace: str, object_name: str) -> list[dict[str, Any]]:
        return await self._call("get_events", namespace=namespace, object_name=object_name)

    async def get_cluster_events(self, object_name: str) -> list[dict[str, Any]]:
        return await self._call("get_cluster_events", object_name=object_name)

    async def get_replicaset(self, namespace: str, name: str) -> dict[str, Any]:
        return await self._call("get_replicaset", namespace=namespace, name=name)

    async def get_deployment(self, namespace: str, name: str) -> dict[str, Any]:
        return await self._call("get_deployment", namespace=namespace, name=name)

    async def get_statefulset(self, namespace: str, name: str) -> dict[str, Any]:
        return await self._call("get_statefulset", namespace=namespace, name=name)

    async def list_pods_on_node(self, node: str) -> list[dict[str, Any]]:
        return await self._call("list_pods_on_node", node=node)

    async def get_hpa_for_target(self, namespace: str, kind: str, name: str) -> dict[str, Any]:
        return await self._call("get_hpa_for_target", namespace=namespace, kind=kind, name=name)

    async def get_scaledobject_for_target(self, namespace: str, kind: str, name: str) -> dict[str, Any]:
        return await self._call("get_scaledobject_for_target", namespace=namespace, kind=kind, name=name)

    async def prometheus_query(self, query: str, at: datetime | None = None) -> dict[str, Any]:
        return await self._call("prometheus_query", query=query, at=at)

    async def prometheus_query_range(self, query: str, start: datetime, end: datetime, step: str = "60s") -> dict[str, Any]:
        return await self._call("prometheus_query_range", query=query, start=start, end=end, step=step)

    async def service_graph(self, service: str, at: datetime) -> list[dict[str, Any]]:
        return await self._call("service_graph", service=service, at=at)

    async def tempo_search_traces(self, service: str, start: datetime, end: datetime, limit: int = 8) -> list[dict[str, Any]]:
        return await self._call("tempo_search_traces", service=service, start=start, end=end, limit=limit)

    async def tempo_get_trace(self, trace_id: str, start: datetime | None = None, end: datetime | None = None) -> dict[str, Any]:
        return await self._call("tempo_get_trace", trace_id=trace_id, start=start, end=end)

    async def tempo_metrics_query(self, query: str, start: datetime, end: datetime, step: str = "30s") -> dict[str, Any]:
        return await self._call("tempo_metrics_query", query=query, start=start, end=end, step=step)

    async def postgres_dependency_metrics(self, database: str, at: datetime, window_minutes: int = 15, instance_hint: str | None = None) -> dict[str, Any]:
        return await self._call("postgres_dependency_metrics", database=database, at=at, window_minutes=window_minutes, instance_hint=instance_hint)

    async def kafka_dependency_metrics(self, topic: str | None, consumer_group: str | None, at: datetime, window_minutes: int = 15, instance_hint: str | None = None) -> dict[str, Any]:
        return await self._call("kafka_dependency_metrics", topic=topic, consumer_group=consumer_group, at=at, window_minutes=window_minutes, instance_hint=instance_hint)

    async def redis_dependency_metrics(self, instance_hint: str | None, at: datetime, window_minutes: int = 15) -> dict[str, Any]:
        return await self._call("redis_dependency_metrics", instance_hint=instance_hint, at=at, window_minutes=window_minutes)

    async def loki_query_range(self, query: str, start: datetime, end: datetime, limit: int = 100) -> dict[str, Any]:
        return await self._call("loki_query_range", query=query, start=start, end=end, limit=limit)

    async def argocd_application(self, app_name: str) -> dict[str, Any]:
        return await self._call("argocd_application", app_name=app_name)

    async def github_commit(self, repo_url: str, revision: str) -> dict[str, Any]:
        return await self._call("github_commit", repo_url=repo_url, revision=revision)

    async def karpenter_nodeclaim_for_node(self, node: str) -> dict[str, Any]:
        return await self._call("karpenter_nodeclaim_for_node", node=node)


class HybridToolsRouter:
    """Routes InvestigationTools calls to a connected outbound cluster agent when present,
    and cleanly falls back to local direct/demo tools for self-hosted deployments.
    """

    def __init__(
        self,
        base_tools: InvestigationTools,
        hub: AgentHub,
        *,
        default_tenant_id: str = "default",
    ) -> None:
        self.base_tools = base_tools
        self.hub = hub
        self.default_tenant_id = default_tenant_id
        self._cluster_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar(
            "hybrid_tools_cluster", default=None
        )
        self._tenant_ctx: contextvars.ContextVar[str | None] = contextvars.ContextVar(
            "hybrid_tools_tenant", default=None
        )

    def set_cluster(self, cluster: str):
        local_tok = self._cluster_ctx.set(cluster)
        base_tok = (
            self.base_tools.set_cluster(cluster)
            if hasattr(self.base_tools, "set_cluster")
            else None
        )
        return (local_tok, base_tok)

    def reset_cluster(self, token) -> None:
        local_tok, base_tok = token
        self._cluster_ctx.reset(local_tok)
        if base_tok is not None and hasattr(self.base_tools, "reset_cluster"):
            self.base_tools.reset_cluster(base_tok)

    def set_tenant(self, tenant_id: str):
        return self._tenant_ctx.set(tenant_id)

    def reset_tenant(self, token) -> None:
        self._tenant_ctx.reset(token)

    def _active_tenant(self) -> str:
        return self._tenant_ctx.get() or tenant_id_ctx.get() or self.default_tenant_id

    def _resolve(self, cluster: str | None = None) -> InvestigationTools:
        target_cluster = cluster or self._cluster_ctx.get()
        tenant_id = self._active_tenant()
        if target_cluster and self.hub.is_connected(tenant_id, target_cluster):
            return RemoteAgentTools(self.hub, tenant_id, target_cluster)
        return self.base_tools

    async def capability_report(self, cluster: str) -> list[dict[str, Any]]:
        return await self._resolve(cluster).capability_report(cluster)

    async def get_pod(self, namespace: str, pod: str) -> dict[str, Any]:
        return await self._resolve().get_pod(namespace, pod)

    async def get_node(self, node: str) -> dict[str, Any]:
        return await self._resolve().get_node(node)

    async def get_events(self, namespace: str, object_name: str) -> list[dict[str, Any]]:
        return await self._resolve().get_events(namespace, object_name)

    async def get_cluster_events(self, object_name: str) -> list[dict[str, Any]]:
        return await self._resolve().get_cluster_events(object_name)

    async def get_replicaset(self, namespace: str, name: str) -> dict[str, Any]:
        return await self._resolve().get_replicaset(namespace, name)

    async def get_deployment(self, namespace: str, name: str) -> dict[str, Any]:
        return await self._resolve().get_deployment(namespace, name)

    async def get_statefulset(self, namespace: str, name: str) -> dict[str, Any]:
        return await self._resolve().get_statefulset(namespace, name)

    async def list_pods_on_node(self, node: str) -> list[dict[str, Any]]:
        return await self._resolve().list_pods_on_node(node)

    async def get_hpa_for_target(self, namespace: str, kind: str, name: str) -> dict[str, Any]:
        return await self._resolve().get_hpa_for_target(namespace, kind, name)

    async def get_scaledobject_for_target(self, namespace: str, kind: str, name: str) -> dict[str, Any]:
        return await self._resolve().get_scaledobject_for_target(namespace, kind, name)

    async def prometheus_query(self, query: str, at: datetime | None = None) -> dict[str, Any]:
        return await self._resolve().prometheus_query(query, at)

    async def prometheus_query_range(self, query: str, start: datetime, end: datetime, step: str = "60s") -> dict[str, Any]:
        return await self._resolve().prometheus_query_range(query, start, end, step)

    async def service_graph(self, service: str, at: datetime) -> list[dict[str, Any]]:
        return await self._resolve().service_graph(service, at)

    async def tempo_search_traces(self, service: str, start: datetime, end: datetime, limit: int = 8) -> list[dict[str, Any]]:
        return await self._resolve().tempo_search_traces(service, start, end, limit)

    async def tempo_get_trace(self, trace_id: str, start: datetime | None = None, end: datetime | None = None) -> dict[str, Any]:
        return await self._resolve().tempo_get_trace(trace_id, start, end)

    async def tempo_metrics_query(self, query: str, start: datetime, end: datetime, step: str = "30s") -> dict[str, Any]:
        return await self._resolve().tempo_metrics_query(query, start, end, step)

    async def postgres_dependency_metrics(self, database: str, at: datetime, window_minutes: int = 15, instance_hint: str | None = None) -> dict[str, Any]:
        return await self._resolve().postgres_dependency_metrics(database, at, window_minutes, instance_hint)

    async def kafka_dependency_metrics(self, topic: str | None, consumer_group: str | None, at: datetime, window_minutes: int = 15, instance_hint: str | None = None) -> dict[str, Any]:
        return await self._resolve().kafka_dependency_metrics(topic, consumer_group, at, window_minutes, instance_hint)

    async def redis_dependency_metrics(self, instance_hint: str | None, at: datetime, window_minutes: int = 15) -> dict[str, Any]:
        return await self._resolve().redis_dependency_metrics(instance_hint, at, window_minutes)

    async def loki_query_range(self, query: str, start: datetime, end: datetime, limit: int = 100) -> dict[str, Any]:
        return await self._resolve().loki_query_range(query, start, end, limit)

    async def argocd_application(self, app_name: str) -> dict[str, Any]:
        return await self._resolve().argocd_application(app_name)

    async def github_commit(self, repo_url: str, revision: str) -> dict[str, Any]:
        return await self._resolve().github_commit(repo_url, revision)

    async def karpenter_nodeclaim_for_node(self, node: str) -> dict[str, Any]:
        return await self._resolve().karpenter_nodeclaim_for_node(node)

    def __getattr__(self, name: str) -> Any:
        # Delegate any non-RPC helper methods (e.g., telemetry registry helpers) to base_tools.
        return getattr(self.base_tools, name)
