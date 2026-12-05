from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from app.auth import Principal, authorize_cluster, require_role
from app.doctor import run_doctor
from app.operations import get_effective_quota, month_start_utc
from app.schemas import (
    AuditEvent,
    CapabilityReport,
    DoctorReport,
    SourceCapability,
    TenantQuota,
    TenantUsageSummary,
)

router = APIRouter(prefix="/api/v1/system", tags=["system"])


@router.get("/me")
async def me(
    request: Request,
    principal: Principal = Depends(require_role("viewer")),
):
    return {
        "subject": principal.subject,
        "tenant_id": principal.tenant_id,
        "roles": sorted(principal.roles),
        "clusters": sorted(principal.clusters),
        "auth_enabled": request.app.state.settings.auth_enabled,
        "can_investigate": principal.has_role("investigator", request.app.state.settings),
        "agentic_execution_enabled": request.app.state.settings.agentic_planner_enabled and request.app.state.settings.agentic_execution_enabled,
        "demo_mode": request.app.state.settings.demo_mode,
    }


@router.get("/doctor", response_model=DoctorReport)
async def doctor_preflight(
    cluster: str,
    request: Request,
    principal: Principal = Depends(require_role("investigator")),
):
    authorize_cluster(principal, cluster)
    tenant_id = (
        request.app.state.settings.default_tenant_id
        if principal.tenant_id == "*"
        else principal.tenant_id
    )
    return await run_doctor(
        cluster,
        tenant_id=tenant_id,
        settings=request.app.state.settings,
        repo=request.app.state.repo,
        tools=request.app.state.tools,
        agent_hub=getattr(request.app.state, "agent_hub", None),
    )


@router.get("/usage", response_model=TenantUsageSummary)
async def usage_summary(
    request: Request,
    principal: Principal = Depends(require_role("viewer")),
):
    if principal.tenant_id == "*":
        raise HTTPException(status_code=400, detail="usage summary requires an explicit tenant")
    period_start = month_start_utc()
    quota = await get_effective_quota(request.app, principal.tenant_id)
    repo = request.app.state.repo
    inv_count = await repo.get_usage_count(principal.tenant_id, "investigation.completed", period_start)
    wh_count = await repo.get_usage_count(principal.tenant_id, "webhook.accepted", period_start)
    llm_count = await repo.get_usage_count(principal.tenant_id, "llm.request", period_start)
    return TenantUsageSummary(
        tenant_id=principal.tenant_id,
        period_start=period_start,
        quota=quota,
        investigations_this_month=inv_count,
        webhooks_this_month=wh_count,
        llm_requests_this_month=llm_count,
        quota_enforcement_enabled=request.app.state.settings.quota_enforcement_enabled,
    )


@router.put("/quota", response_model=TenantQuota)
async def update_quota(
    payload: TenantQuota,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    target_tenant = payload.tenant_id if principal.tenant_id == "*" else principal.tenant_id
    if target_tenant == "*":
        raise HTTPException(status_code=422, detail="a concrete tenant_id is required")
    scoped = payload.model_copy(update={"tenant_id": target_tenant})
    saved = await request.app.state.repo.upsert_tenant_quota(scoped)
    await request.app.state.repo.append_audit(
        AuditEvent(
            tenant_id=target_tenant,
            actor=principal.subject,
            action="quota.updated",
            detail={
                "plan_tier": saved.plan_tier,
                "max_clusters": saved.max_clusters,
                "max_investigations_per_month": saved.max_investigations_per_month,
                "retention_days": saved.retention_days,
            },
        )
    )
    return saved


@router.get("/capabilities", response_model=CapabilityReport)
async def capabilities(
    cluster: str,
    request: Request,
    principal: Principal = Depends(require_role("viewer")),
):
    authorize_cluster(principal, cluster)
    raw = await request.app.state.tools.capability_report(cluster)
    sources = [SourceCapability.model_validate(item) for item in raw]
    return CapabilityReport(
        cluster=cluster,
        tenant_id=principal.tenant_id,
        auth_enabled=request.app.state.settings.auth_enabled,
        notifications_enabled=request.app.state.settings.notifications_enabled,
        persistence=(
            "postgres+pgvector"
            if request.app.state.settings.database_url
            else "memory"
        ),
        sources=sources,
    )


@router.post("/retention/purge")
async def purge_retention(
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    settings = request.app.state.settings
    tenant_scope = None if principal.tenant_id == "*" else principal.tenant_id
    deleted = await request.app.state.repo.purge_expired(
        settings.incident_retention_days,
        settings.audit_retention_days,
        tenant_id=tenant_scope,
    )
    await request.app.state.repo.append_audit(
        AuditEvent(
            tenant_id=principal.tenant_id,
            actor=principal.subject,
            action="retention.purge",
            detail={
                **deleted,
                "scope": "all" if tenant_scope is None else tenant_scope,
            },
        )
    )
    return {
        "retention": {
            "incident_days": settings.incident_retention_days,
            "audit_days": settings.audit_retention_days,
        },
        "deleted": deleted,
    }
