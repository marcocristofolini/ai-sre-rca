from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from typing import Any

from app.config import Settings, get_settings
from app.db.repository import InvestigationRepository, MemoryRepository, SQLRepository
from app.integrations.base import InvestigationTools
from app.integrations.demo import DemoTools
from app.integrations.http_tools import ReadOnlyHTTPTools
from app.schemas import DoctorCheck, DoctorReport


_SOURCE_HINTS = {
    "kubernetes": "Verify read-only Kubernetes ServiceAccount RBAC (get/list/watch on pods, nodes, events, deployments) and API URL.",
    "prometheus": "Verify PROMETHEUS_URL or cluster telemetry_config.metrics_backend reachability.",
    "loki": "Verify LOKI_URL or cluster telemetry_config.logs_backend reachability.",
    "tempo": "Verify TEMPO_URL or cluster telemetry_config.traces_backend reachability and OTel service.name attributes.",
    "datadog_metrics": "Verify DATADOG_API_KEY, DATADOG_APP_KEY, and DATADOG_SITE.",
    "datadog_logs": "Verify Datadog Logs read permissions on DATADOG_APP_KEY.",
    "datadog_traces": "Verify Datadog APM traces read permissions on DATADOG_APP_KEY.",
    "cloudwatch_metrics": "Verify AWS IAM role (IRSA/Pod Identity) read-only CloudWatch permissions and AWS_REGION.",
    "cloudwatch_logs": "Verify AWS IAM role read-only CloudWatch Logs Insights permissions.",
    "argocd": "Verify ARGOCD_URL and read-only ARGOCD_TOKEN for deployment change correlation.",
    "github": "Verify GITHUB_TOKEN read-only commit access for change correlation.",
}


async def run_doctor(
    cluster: str,
    *,
    tenant_id: str,
    settings: Settings,
    repo: InvestigationRepository,
    tools: InvestigationTools,
    agent_hub: Any = None,
) -> DoctorReport:
    checks: list[DoctorCheck] = []
    persistence = "postgres+pgvector" if settings.database_url else "memory"

    # 1. Persistence connectivity
    t0 = time.perf_counter()
    ping_ok = await repo.ping() if hasattr(repo, "ping") else True
    ping_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    if not ping_ok:
        checks.append(
            DoctorCheck(
                name="database",
                category="persistence",
                status="fail",
                detail="Database connectivity check failed",
                hint="Verify DATABASE_URL, PostgreSQL network access, and Alembic migrations (`alembic upgrade head`).",
                latency_ms=ping_ms,
            )
        )
    elif persistence == "memory" and not settings.demo_mode:
        checks.append(
            DoctorCheck(
                name="database",
                category="persistence",
                status="warn",
                detail="Running with ephemeral in-memory repository",
                hint="Configure PostgreSQL + pgvector via DATABASE_URL for persistent Awareness Graph, audit trail, and HA jobs.",
                latency_ms=ping_ms,
            )
        )
    else:
        checks.append(
            DoctorCheck(
                name="database",
                category="persistence",
                status="pass",
                detail=f"Repository reachable ({persistence})",
                latency_ms=ping_ms,
            )
        )

    # 2. Cluster mode & outbound agent connectivity
    cluster_record = (
        await repo.get_cluster_by_name(tenant_id, cluster)
        if hasattr(repo, "get_cluster_by_name")
        else None
    )
    agent_connected = bool(
        agent_hub is not None and agent_hub.is_connected(tenant_id, cluster)
    )
    if settings.demo_mode and cluster_record is None and not agent_connected:
        cluster_mode = "demo"
    elif cluster_record is not None and cluster_record.mode == "agent":
        cluster_mode = "agent"
    elif agent_connected:
        cluster_mode = "agent"
    else:
        cluster_mode = "direct"

    if cluster_mode == "agent":
        if agent_connected:
            info = agent_hub.connection_info(tenant_id, cluster) or {}
            checks.append(
                DoctorCheck(
                    name="cluster_agent",
                    category="agent",
                    status="pass",
                    detail=f"Read-only agent connected (version={info.get('agent_version', 'unknown')})",
                )
            )
        else:
            checks.append(
                DoctorCheck(
                    name="cluster_agent",
                    category="agent",
                    status="fail",
                    detail=f"No outbound read-only agent connected for cluster '{cluster}'",
                    hint="Install or inspect the `tracecroft-agent` deployment in the target cluster and verify its cluster token.",
                )
            )
    else:
        checks.append(
            DoctorCheck(
                name="cluster_agent",
                category="agent",
                status="pass",
                detail=f"Operating in {cluster_mode} telemetry mode",
            )
        )

    # 3. Telemetry capabilities (automatically routed via connected agent when online)
    tenant_tok = tools.set_tenant(tenant_id) if hasattr(tools, "set_tenant") else None
    try:
        raw_sources = await tools.capability_report(cluster)
        for item in raw_sources:
            src_name = str(item.get("source", "unknown"))
            src_status = str(item.get("status", "unavailable")).lower()
            mapped = (
                "pass"
                if src_status == "healthy"
                else ("warn" if src_status in {"degraded", "disabled"} else "fail")
            )
            checks.append(
                DoctorCheck(
                    name=f"source:{src_name}",
                    category="telemetry",
                    status=mapped,  # type: ignore[arg-type]
                    detail=str(item.get("detail") or src_status),
                    hint="" if mapped == "pass" else _SOURCE_HINTS.get(src_name, f"Inspect {src_name} connectivity and credentials."),
                    latency_ms=item.get("latency_ms"),
                )
            )
    except Exception as exc:
        checks.append(
            DoctorCheck(
                name="telemetry_capabilities",
                category="telemetry",
                status="fail",
                detail=f"Capability probe failed: {exc.__class__.__name__}: {exc}",
                hint="Verify cluster registration, agent connectivity, or CLUSTER_CONFIG_JSON.",
            )
        )
    finally:
        if tenant_tok is not None and hasattr(tools, "reset_tenant"):
            tools.reset_tenant(tenant_tok)

    # 4. Awareness Graph inventory freshness
    try:
        health = await repo.get_awareness_health(
            tenant_id=tenant_id,
            cluster=cluster,
            stale_after_minutes=settings.awareness_stale_after_minutes,
            inventory_max_age_minutes=settings.awareness_inventory_max_age_minutes,
            authoritative_sources=settings.awareness_authoritative_inventory_source_set,
        )
        inv_sources = getattr(health, "inventory_sources", []) or []
        fresh = [s for s in inv_sources if getattr(s, "fresh", False)]
        if fresh:
            checks.append(
                DoctorCheck(
                    name="awareness_inventory",
                    category="awareness",
                    status="pass",
                    detail=f"Authoritative inventory fresh ({len(fresh)} source(s))",
                )
            )
        else:
            checks.append(
                DoctorCheck(
                    name="awareness_inventory",
                    category="awareness",
                    status="warn",
                    detail="No fresh authoritative inventory snapshot recorded for this cluster yet",
                    hint="Enable the read-only inventory collector CronJob or `tracecroft-agent` inventory sync for complete blast-radius topology.",
                )
            )
    except Exception as exc:
        checks.append(
            DoctorCheck(
                name="awareness_inventory",
                category="awareness",
                status="warn",
                detail=f"Awareness health check skipped: {exc.__class__.__name__}",
            )
        )

    if any(c.status == "fail" for c in checks):
        overall = "unhealthy"
    elif any(c.status == "warn" for c in checks):
        overall = "degraded"
    else:
        overall = "healthy"

    return DoctorReport(
        cluster=cluster,
        tenant_id=tenant_id,
        overall_status=overall,  # type: ignore[arg-type]
        persistence=persistence,
        cluster_mode=cluster_mode,  # type: ignore[arg-type]
        agent_connected=agent_connected,
        checks=checks,
    )


async def _run_cli(cluster: str, tenant_id: str, as_json: bool) -> int:
    settings = get_settings()
    repo: InvestigationRepository = (
        SQLRepository(settings.database_url) if settings.database_url else MemoryRepository()
    )
    tools: InvestigationTools = (
        DemoTools() if settings.demo_mode else ReadOnlyHTTPTools(settings)
    )
    try:
        await repo.initialize()
        report = await run_doctor(
            cluster,
            tenant_id=tenant_id or settings.default_tenant_id,
            settings=settings,
            repo=repo,
            tools=tools,
        )
    finally:
        await repo.close()

    if as_json:
        print(report.model_dump_json(indent=2))
    else:
        print(f"Tracecroft Doctor — cluster={report.cluster} tenant={report.tenant_id} status={report.overall_status.upper()}")
        for chk in report.checks:
            tag = {"pass": "PASS", "warn": "WARN", "fail": "FAIL"}[chk.status]
            latency = f" ({chk.latency_ms:.1f}ms)" if chk.latency_ms is not None else ""
            print(f"  [{tag}] {chk.name}: {chk.detail}{latency}")
            if chk.hint:
                print(f"         hint: {chk.hint}")
    return 0 if report.overall_status != "unhealthy" else 1


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Tracecroft AI preflight onboarding doctor")
    parser.add_argument("--cluster", default="prod-india-exchange", help="Logical cluster name to validate")
    parser.add_argument("--tenant", default="", help="Tenant ID (defaults to DEFAULT_TENANT_ID)")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit machine-readable JSON report")
    args = parser.parse_args(argv)
    raise SystemExit(asyncio.run(_run_cli(args.cluster, args.tenant, args.as_json)))


if __name__ == "__main__":
    main()
