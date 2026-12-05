import json
from functools import lru_cache
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_name: str = "Tracecroft AI"
    demo_mode: bool = True
    log_level: str = "INFO"
    log_json: bool = False
    database_url: str | None = None
    auto_migrate_on_startup: bool = False
    control_plane_encryption_key: str | None = None

    # Observability & traffic protection
    metrics_enabled: bool = True
    metrics_auth_token: str | None = None
    rate_limit_enabled: bool = False
    rate_limit_requests_per_minute: int = Field(default=120, ge=1, le=100000)
    rate_limit_webhook_requests_per_minute: int = Field(default=300, ge=1, le=100000)

    # Metering & plan quotas (Open-Core control plane foundation)
    quota_enforcement_enabled: bool = False
    default_max_clusters: int = Field(default=3, ge=1, le=10000)
    default_max_investigations_per_month: int = Field(default=500, ge=1, le=10000000)

    # Operational productization
    auth_enabled: bool = False
    oidc_issuer: str | None = None
    oidc_audience: str | None = None
    oidc_jwks_url: str | None = None
    oidc_discovery_cache_seconds: int = Field(default=3600, ge=60, le=86400)
    oidc_algorithms: str = "RS256,ES256"
    oidc_roles_claim: str = "roles"
    oidc_tenant_claim: str = "tenant"
    oidc_clusters_claim: str = "clusters"
    tenant_membership_strict: bool = False
    default_tenant_id: str = "default"
    public_ui_url: str | None = None
    agent_gateway_public_url: str | None = None
    viewer_role: str = "viewer"
    investigator_role: str = "investigator"
    admin_role: str = "admin"
    remediator_role: str = "remediator"
    alertmanager_webhook_token: str | None = None
    alertmanager_tenant_id: str = "default"
    webhook_async_enabled: bool = False
    webhook_replay_window_seconds: int = Field(default=300, ge=30, le=3600)
    # Records and groups incoming alerts for the noise report; never changes what is investigated.
    alert_grouping_enabled: bool = False
    alert_group_window_seconds: int = Field(default=900, ge=60, le=86400)
    alert_noise_resolve_seconds: int = Field(default=300, ge=30, le=3600)

    slack_webhook_url: str | None = None
    pagerduty_routing_key: str | None = None
    pagerduty_events_url: str = "https://events.pagerduty.com/v2/enqueue"
    notifications_enabled: bool = False
    notification_min_severity: str = "warning"

    incident_retention_days: int = 30
    audit_retention_days: int = 90
    incident_retention_tenant_id: str | None = None

    query_budget_enabled: bool = True
    query_budget_max_calls: int = 80
    query_budget_max_calls_per_source: int = 30
    query_budget_max_wall_seconds: float = 45.0

    # Persistent Awareness Graph. Traversal is intentionally bounded so
    # topology and blast-radius queries cannot expand without server limits.
    awareness_stale_after_minutes: int = Field(default=1440, ge=1, le=10080)
    awareness_inventory_max_age_minutes: int = Field(
        default=15,
        ge=1,
        le=10080,
    )
    awareness_observation_retention_days: int = Field(
        default=90,
        ge=1,
        le=3650,
    )
    awareness_tombstone_retention_days: int = Field(
        default=30,
        ge=1,
        le=3650,
    )
    awareness_retention_tenant_id: str = "default"
    awareness_retention_clusters: str = ""
    awareness_authoritative_inventory_sources: str = "kubernetes"
    awareness_inventory_tenant_id: str = "default"
    awareness_inventory_clusters: str = ""
    awareness_inventory_namespaces: str = ""
    awareness_inventory_kinds: str = (
        "Service,Deployment,StatefulSet,DaemonSet,ReplicaSet,Pod,Node"
    )
    awareness_inventory_page_size: int = Field(default=500, ge=50, le=5000)
    awareness_max_traversal_depth: int = Field(default=4, ge=1, le=8)
    awareness_max_traversal_nodes: int = Field(default=200, ge=10, le=2000)
    awareness_max_traversal_edges: int = Field(default=800, ge=10, le=8000)

    # Agentic investigation planning. The planner can only emit tasks from a
    # fixed specialist allow-list and has no mutation or arbitrary tool path.
    agentic_planner_enabled: bool = True
    agentic_execution_enabled: bool = False
    agentic_model_planner_enabled: bool = False
    agentic_model_planner_timeout_seconds: float = Field(
        default=10.0,
        ge=1.0,
        le=30.0,
    )
    agentic_model_planner_max_specialists: int = Field(
        default=6,
        ge=1,
        le=6,
    )
    agentic_max_tasks: int = Field(default=6, ge=1, le=12)
    agentic_max_parallel_tasks: int = Field(default=4, ge=1, le=8)
    orchestration_max_concurrent_jobs: int = Field(default=2, ge=1, le=16)
    orchestration_max_queued_jobs: int = Field(default=100, ge=1, le=10000)
    orchestration_max_retained_jobs: int = Field(default=500, ge=10, le=10000)
    orchestration_job_retention_seconds: int = Field(default=86400, ge=60, le=2592000)
    orchestration_job_lease_seconds: int = Field(default=120, ge=10, le=3600)
    orchestration_progress_events_per_job: int = Field(default=200, ge=20, le=2000)
    agentic_max_context_nodes: int = Field(default=50, ge=1, le=500)
    agentic_context_depth: int = Field(default=3, ge=1, le=4)
    agentic_context_max_history_targets: int = Field(
        default=12,
        ge=1,
        le=50,
    )
    agentic_context_history_per_target: int = Field(
        default=2,
        ge=1,
        le=10,
    )
    agentic_context_change_limit: int = Field(
        default=20,
        ge=1,
        le=100,
    )
    agentic_specialist_max_queries: int = Field(default=12, ge=1, le=50)
    agentic_kubernetes_max_queries: int = Field(default=30, ge=1, le=80)

    # Guarded remediation plane. Disabled by default and intentionally uses
    # a separate cluster credential registry from the read-only investigator.
    remediation_enabled: bool = False
    remediation_require_distinct_approver: bool = True
    remediation_plan_ttl_minutes: int = 30
    remediation_max_incident_age_minutes: int = 120
    remediation_allowed_actions: str = "scale_deployment"
    remediation_allowed_namespaces: str = ""
    # Exact deterministic hypothesis IDs allowed to justify Deployment scaling.
    # Empty by default so enabling the remediator alone never authorizes scale.
    remediation_scale_hypothesis_allowlist: str = ""
    remediation_min_replicas: int = 1
    remediation_max_replicas: int = 20
    remediation_max_replica_delta: int = 3
    remediation_cluster_config_json: str = "{}"
    remediation_signing_secret: str | None = None

    # Optional JSON map keyed by logical cluster name. Each entry can override
    # kubernetes_api_url/token_file/ca_file and Prometheus/Loki/Tempo/Argo CD URLs.
    cluster_config_json: str = "{}"

    kubernetes_api_url: str = "https://kubernetes.default.svc"
    kubernetes_token_file: str = "/var/run/secrets/kubernetes.io/serviceaccount/token"
    kubernetes_ca_file: str = "/var/run/secrets/kubernetes.io/serviceaccount/ca.crt"

    prometheus_url: str = "http://prometheus-operated.monitoring.svc:9090"
    loki_url: str = "http://loki-gateway.logging.svc:3100"
    tempo_url: str = "http://tempo-query-frontend.tracing.svc:3200"
    tempo_tenant_id: str | None = None
    trace_analysis_enabled: bool = True
    trace_window_minutes: int = 15
    trace_search_limit: int = 8
    trace_fetch_limit: int = 4
    trace_slow_span_min_ms: float = 500.0
    trace_slow_span_root_fraction: float = 0.5

    stateful_dependency_analysis_enabled: bool = True
    stateful_dependency_max_targets: int = 4
    dependency_window_minutes: int = 15

    postgres_connection_utilization_critical: float = 0.90
    postgres_locks_critical: float = 50.0
    postgres_access_exclusive_locks_critical: float = 1.0
    postgres_deadlocks_delta_critical: float = 1.0
    postgres_replication_lag_bytes_critical: float = 16 * 1024 * 1024
    postgres_long_tx_seconds_critical: float = 60.0

    kafka_consumer_lag_critical: float = 10000.0
    kafka_under_replicated_partitions_critical: float = 1.0
    kafka_offline_partitions_critical: float = 1.0
    kafka_consumer_group_members_min: float = 1.0

    redis_memory_utilization_critical: float = 0.90
    redis_evictions_delta_critical: float = 1.0
    redis_blocked_clients_critical: float = 1.0
    redis_client_utilization_critical: float = 0.90
    redis_command_latency_seconds_critical: float = 0.05

    argocd_url: str = "http://argocd-server.argocd.svc"
    argocd_token: str | None = None

    github_api_url: str = "https://api.github.com"
    github_token: str | None = None
    # CloudWatch read-only adapter. Credentials come from the AWS default chain (IRSA,
    # Pod Identity, instance role); nothing secret is stored in settings.
    aws_region: str | None = None
    cloudwatch_query_timeout_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    # Datadog read-only adapter (metrics_backend / logs_backend = "datadog"); keys only via env.
    datadog_site: str = "datadoghq.com"
    datadog_api_key: str | None = None
    datadog_app_key: str | None = None
    datadog_timeout_seconds: float = Field(default=10.0, ge=1.0, le=60.0)

    change_correlation_window_minutes: int = 180
    service_graph_window_minutes: int = 15

    llm_enabled: bool = False
    llm_base_url: str = "http://localhost:11434/v1"
    llm_api_key: str | None = None
    llm_model: str = "local-model"
    llm_max_hypotheses: int = 4

    cors_origins: str = "http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [v.strip() for v in self.cors_origins.split(",") if v.strip()]

    @property
    def oidc_algorithm_list(self) -> list[str]:
        return [v.strip() for v in self.oidc_algorithms.split(",") if v.strip()]

    @staticmethod
    def _validate_cluster_registry(raw: str, name: str) -> str:
        value = (raw or "{}").strip() or "{}"
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{name} must be valid JSON") from exc
        if not isinstance(parsed, dict):
            raise ValueError(f"{name} must be a JSON object")
        if any(not isinstance(config, dict) for config in parsed.values()):
            raise ValueError(f"each {name} cluster entry must be a JSON object")
        return value

    @field_validator("cluster_config_json")
    @classmethod
    def validate_cluster_config_json(cls, raw: str) -> str:
        return cls._validate_cluster_registry(raw, "CLUSTER_CONFIG_JSON")

    @field_validator("remediation_cluster_config_json")
    @classmethod
    def validate_remediation_cluster_config_json(cls, raw: str) -> str:
        return cls._validate_cluster_registry(raw, "REMEDIATION_CLUSTER_CONFIG_JSON")

    @property
    def cluster_config(self) -> dict[str, dict[str, Any]]:
        value = json.loads(self.cluster_config_json or "{}")
        return {
            str(name): dict(config)
            for name, config in value.items()
        }

    @property
    def remediation_cluster_config(self) -> dict[str, dict[str, Any]]:
        value = json.loads(self.remediation_cluster_config_json or "{}")
        return {
            str(name): dict(config)
            for name, config in value.items()
        }

    @property
    def awareness_authoritative_inventory_source_set(self) -> frozenset[str]:
        return frozenset(
            item.strip()
            for item in self.awareness_authoritative_inventory_sources.split(",")
            if item.strip()
        )

    @property
    def awareness_retention_cluster_list(self) -> list[str]:
        return list(dict.fromkeys(
            item.strip()
            for item in self.awareness_retention_clusters.split(",")
            if item.strip()
        ))

    @property
    def awareness_inventory_cluster_list(self) -> list[str]:
        return list(dict.fromkeys(
            item.strip()
            for item in self.awareness_inventory_clusters.split(",")
            if item.strip()
        ))

    @property
    def awareness_inventory_namespace_list(self) -> list[str] | None:
        values = list(dict.fromkeys(
            item.strip()
            for item in self.awareness_inventory_namespaces.split(",")
            if item.strip()
        ))
        return values or None

    @property
    def awareness_inventory_kind_list(self) -> list[str]:
        return list(dict.fromkeys(
            item.strip()
            for item in self.awareness_inventory_kinds.split(",")
            if item.strip()
        ))

    @property
    def remediation_allowed_action_set(self) -> frozenset[str]:
        return frozenset(
            item.strip()
            for item in self.remediation_allowed_actions.split(",")
            if item.strip()
        )

    @property
    def remediation_allowed_namespace_set(self) -> frozenset[str]:
        return frozenset(
            item.strip()
            for item in self.remediation_allowed_namespaces.split(",")
            if item.strip()
        )

    @property
    def remediation_scale_hypothesis_set(self) -> frozenset[str]:
        return frozenset(
            item.strip()
            for item in self.remediation_scale_hypothesis_allowlist.split(",")
            if item.strip()
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
