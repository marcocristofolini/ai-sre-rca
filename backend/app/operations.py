from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, HTTPException, status

from app.schemas import AuditEvent, InvestigationResult, TenantQuota, UsageEvent


def month_start_utc(now: datetime | None = None) -> datetime:
    current = now or datetime.now(timezone.utc)
    return current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


async def get_effective_quota(app: FastAPI, tenant_id: str) -> TenantQuota:
    settings = app.state.settings
    repo = app.state.repo
    if hasattr(repo, "get_tenant_quota"):
        return await repo.get_tenant_quota(
            tenant_id,
            default_max_clusters=settings.default_max_clusters,
            default_max_investigations_per_month=settings.default_max_investigations_per_month,
            default_retention_days=settings.incident_retention_days,
            default_audit_retention_days=settings.audit_retention_days,
        )
    return TenantQuota(
        tenant_id=tenant_id,
        max_clusters=settings.default_max_clusters,
        max_investigations_per_month=settings.default_max_investigations_per_month,
        retention_days=settings.incident_retention_days,
        audit_retention_days=settings.audit_retention_days,
    )


async def enforce_investigation_quota(app: FastAPI, tenant_id: str) -> None:
    """Enforce monthly investigation quota when enabled in control plane settings."""
    settings = app.state.settings
    if not settings.quota_enforcement_enabled or tenant_id == "*":
        return
    repo = app.state.repo
    if not hasattr(repo, "get_usage_count"):
        return
    quota = await get_effective_quota(app, tenant_id)
    used = await repo.get_usage_count(
        tenant_id,
        "investigation.completed",
        month_start_utc(),
    )
    if used >= quota.max_investigations_per_month:
        metrics = getattr(app.state, "metrics", None)
        if metrics is not None:
            metrics.inc(
                "tracecroft_quota_denied_total",
                labels={"metric": "investigation.completed"},
                help_text="Total requests denied by tenant quota limits",
            )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=(
                f"monthly investigation quota exceeded "
                f"({used}/{quota.max_investigations_per_month})"
            ),
        )


async def record_usage(
    app: FastAPI,
    *,
    tenant_id: str,
    metric: str,
    quantity: int = 1,
    cluster: str | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    repo = app.state.repo
    if not hasattr(repo, "record_usage_event"):
        return
    try:
        await repo.record_usage_event(
            UsageEvent(
                tenant_id=tenant_id,
                metric=metric,  # type: ignore[arg-type]
                quantity=quantity,
                cluster=cluster,
                detail=detail or {},
            )
        )
    except Exception:
        # Metering bookkeeping must never fail an already-completed diagnosis.
        pass


async def append_audit(
    app: FastAPI,
    *,
    tenant_id: str,
    actor: str,
    action: str,
    incident_id: str | None = None,
    detail: dict[str, Any] | None = None,
) -> AuditEvent:
    event = AuditEvent(
        incident_id=incident_id,
        tenant_id=tenant_id,
        actor=actor,
        action=action,
        detail=detail or {},
    )
    await app.state.repo.append_audit(event)
    return event


async def persist_investigation(
    app: FastAPI,
    result: InvestigationResult,
    *,
    actor: str,
    notify: bool = True,
) -> list[dict[str, str]]:
    await app.state.repo.save(result)
    await append_audit(
        app,
        tenant_id=result.incident.tenant_id,
        actor=actor,
        action="investigation.completed",
        incident_id=result.incident_id,
        detail={
            "status": result.status,
            "cluster": result.incident.cluster,
            "root_cause": result.root_cause.title,
            "evidence_count": len(result.evidence),
            "query_budget": result.query_budget,
        },
    )
    await record_usage(
        app,
        tenant_id=result.incident.tenant_id,
        metric="investigation.completed",
        cluster=result.incident.cluster,
        detail={
            "incident_id": result.incident_id,
            "status": result.status,
            "mode": "agentic" if result.agentic else "classic",
        },
    )
    metrics = getattr(app.state, "metrics", None)
    if metrics is not None:
        metrics.inc(
            "tracecroft_investigations_total",
            labels={
                "status": result.status,
                "mode": "agentic" if result.agentic else "classic",
                "cluster": result.incident.cluster,
            },
            help_text="Total persisted Tracecroft investigations",
        )

    outcomes: list[dict[str, str]] = []
    if notify:
        routes = None
        if hasattr(app.state.repo, "list_notification_routes"):
            tenant_routes = await app.state.repo.list_notification_routes(
                result.incident.tenant_id,
                enabled_only=True,
            )
            if tenant_routes:
                routes = tenant_routes
        outcomes = await app.state.notifications.send_incident(result, routes=routes)
        for outcome in outcomes:
            await append_audit(
                app,
                tenant_id=result.incident.tenant_id,
                actor="notification-manager",
                action=f"notification.{outcome['status']}",
                incident_id=result.incident_id,
                detail={
                    "channel": outcome["channel"],
                    "detail": outcome["detail"],
                },
            )
    return outcomes
