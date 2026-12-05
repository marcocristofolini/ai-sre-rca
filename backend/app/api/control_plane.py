from __future__ import annotations

from datetime import datetime, timedelta, timezone
import secrets
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.auth import API_KEY_PREFIX, Principal, hash_token, require_role
from app.core.secrets import encrypt_secret, secret_fingerprint
from app.operations import append_audit, get_effective_quota
from app.schemas import (
    ApiKeyCreate,
    ApiKeyCreated,
    ApiKeyPublic,
    ClusterCreate,
    ClusterEnrolled,
    ClusterPublic,
    ClusterTokenCreate,
    ClusterTokenCreated,
    ClusterTokenPublic,
    NotificationRouteCreate,
    NotificationRoutePublic,
    TenantInfo,
    TenantMember,
    TenantMemberUpsert,
    TenantUpdate,
)

router = APIRouter(prefix="/api/v1", tags=["control-plane"])


def _require_concrete_tenant(principal: Principal) -> str:
    if principal.tenant_id == "*":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="a concrete tenant_id is required for control-plane management",
        )
    return principal.tenant_id


def _helm_install_command(
    *,
    cluster_name: str,
    role: str,
    raw_token: str,
    gateway_url: str,
) -> str:
    if role == "remediator":
        return (
            "helm upgrade --install tracecroft-remediator oci://ghcr.io/marcocristofolini/charts/tracecroft-remediator-agent "
            f"--namespace tracecroft-remediator --create-namespace "
            f"--set clusterName={cluster_name} "
            f"--set controlPlaneUrl={gateway_url} "
            f"--set agentToken={raw_token}"
        )
    return (
        "helm upgrade --install tracecroft-agent oci://ghcr.io/marcocristofolini/charts/tracecroft-agent "
        f"--namespace tracecroft-agent --create-namespace "
        f"--set clusterName={cluster_name} "
        f"--set controlPlaneUrl={gateway_url} "
        f"--set agentToken={raw_token}"
    )


async def _issue_cluster_token(
    request: Request,
    *,
    cluster: ClusterPublic,
    role: str,
    expires_in_days: int | None,
    actor: str,
) -> ClusterTokenCreated:
    now = datetime.now(timezone.utc)
    prefix = "tc_rem_" if role == "remediator" else "tc_agt_"
    raw_token = f"{prefix}{secrets.token_urlsafe(32)}"
    expires_at = now + timedelta(days=expires_in_days) if expires_in_days else None
    record = {
        "id": f"ctok-{uuid4().hex[:14]}",
        "cluster_id": cluster.id,
        "tenant_id": cluster.tenant_id,
        "role": role,
        "token_prefix": raw_token[:14],
        "token_hash": hash_token(raw_token),
        "expires_at": expires_at,
        "revoked_at": None,
        "last_used_at": None,
        "created_by": actor,
        "created_at": now,
    }
    saved = await request.app.state.repo.create_cluster_token(record)
    gateway_url = (
        request.app.state.settings.agent_gateway_public_url
        or str(request.base_url).rstrip("/")
    )
    return ClusterTokenCreated(
        id=saved["id"],
        cluster_id=saved["cluster_id"],
        tenant_id=saved["tenant_id"],
        role=saved["role"],
        token_prefix=saved["token_prefix"],
        expires_at=saved.get("expires_at"),
        revoked_at=saved.get("revoked_at"),
        last_used_at=saved.get("last_used_at"),
        created_by=saved["created_by"],
        created_at=saved["created_at"],
        token=raw_token,
        helm_install_command=_helm_install_command(
            cluster_name=cluster.name,
            role=role,
            raw_token=raw_token,
            gateway_url=gateway_url,
        ),
    )


def _route_to_public(record: dict) -> NotificationRoutePublic:
    return NotificationRoutePublic(
        id=record["id"],
        tenant_id=record["tenant_id"],
        name=record["name"],
        channel=record["channel"],
        cluster_pattern=record["cluster_pattern"],
        min_severity=record["min_severity"],
        target_fingerprint=record["target_fingerprint"],
        enabled=bool(record["enabled"]),
        created_at=record["created_at"],
        updated_at=record["updated_at"],
    )


# --- Tenant & Members ---


@router.get("/tenants/me", response_model=TenantInfo)
async def get_my_tenant(
    request: Request,
    principal: Principal = Depends(require_role("viewer")),
):
    tenant_id = _require_concrete_tenant(principal)
    return await request.app.state.repo.get_or_create_tenant(tenant_id)


@router.put("/tenants/me", response_model=TenantInfo)
async def update_my_tenant(
    payload: TenantUpdate,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    updated = await request.app.state.repo.update_tenant_name(tenant_id, payload.name.strip())
    await append_audit(
        request.app,
        tenant_id=tenant_id,
        actor=principal.subject,
        action="tenant.updated",
        detail={"name": updated.name},
    )
    return updated


@router.get("/tenants/me/members", response_model=list[TenantMember])
async def list_members(
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    return await request.app.state.repo.list_tenant_members(tenant_id)


@router.post("/tenants/me/members", response_model=TenantMember)
async def upsert_member(
    payload: TenantMemberUpsert,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    settings = request.app.state.settings
    valid_roles = {
        settings.viewer_role,
        settings.investigator_role,
        settings.admin_role,
        settings.remediator_role,
    }
    invalid = [r for r in payload.roles if r not in valid_roles]
    if invalid:
        raise HTTPException(
            status_code=422,
            detail=f"unknown roles: {', '.join(sorted(invalid))}",
        )
    saved = await request.app.state.repo.upsert_tenant_member(
        TenantMember(
            tenant_id=tenant_id,
            subject=payload.subject.strip(),
            email=payload.email.strip() if payload.email else None,
            roles=list(dict.fromkeys(payload.roles)),
            allowed_clusters=list(dict.fromkeys(payload.allowed_clusters or ["*"])),
        )
    )
    await append_audit(
        request.app,
        tenant_id=tenant_id,
        actor=principal.subject,
        action="tenant.member_upserted",
        detail={"subject": saved.subject, "roles": saved.roles},
    )
    return saved


@router.delete("/tenants/me/members/{subject}", status_code=204)
async def delete_member(
    subject: str,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    deleted = await request.app.state.repo.delete_tenant_member(tenant_id, subject)
    if not deleted:
        raise HTTPException(status_code=404, detail="tenant member not found")
    await append_audit(
        request.app,
        tenant_id=tenant_id,
        actor=principal.subject,
        action="tenant.member_deleted",
        detail={"subject": subject},
    )
    return Response(status_code=204)


# --- Clusters & Enrollment Tokens ---


@router.get("/clusters", response_model=list[ClusterPublic])
async def list_clusters(
    request: Request,
    principal: Principal = Depends(require_role("viewer")),
):
    tenant_id = _require_concrete_tenant(principal)
    items = await request.app.state.repo.list_clusters(tenant_id)
    return [c for c in items if principal.can_access_cluster(c.name)]


@router.post("/clusters", response_model=ClusterEnrolled, status_code=201)
async def create_cluster(
    payload: ClusterCreate,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    settings = request.app.state.settings
    if settings.quota_enforcement_enabled:
        quota = await get_effective_quota(request.app, tenant_id)
        current_count = await request.app.state.repo.count_clusters(tenant_id)
        if current_count >= quota.max_clusters:
            metrics = getattr(request.app.state, "metrics", None)
            if metrics is not None:
                metrics.inc(
                    "tracecroft_quota_denied_total",
                    labels={"metric": "cluster.active"},
                )
            raise HTTPException(
                status_code=429,
                detail=f"cluster quota exceeded ({current_count}/{quota.max_clusters})",
            )

    now = datetime.now(timezone.utc)
    cluster = ClusterPublic(
        id=f"cls-{uuid4().hex[:14]}",
        tenant_id=tenant_id,
        name=payload.name.strip(),
        mode=payload.mode,
        telemetry_config=dict(payload.telemetry_config),
        agent_status="pending" if payload.mode == "agent" else "connected",
        created_at=now,
        updated_at=now,
    )
    try:
        saved = await request.app.state.repo.create_cluster(cluster)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    token = await _issue_cluster_token(
        request,
        cluster=saved,
        role="investigator",
        expires_in_days=None,
        actor=principal.subject,
    )
    await append_audit(
        request.app,
        tenant_id=tenant_id,
        actor=principal.subject,
        action="cluster.created",
        detail={"cluster_id": saved.id, "cluster_name": saved.name, "mode": saved.mode},
    )
    return ClusterEnrolled(cluster=saved, enrollment_token=token)


@router.delete("/clusters/{cluster_id}", status_code=204)
async def delete_cluster(
    cluster_id: str,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    deleted = await request.app.state.repo.delete_cluster(cluster_id, tenant_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="cluster not found")
    await append_audit(
        request.app,
        tenant_id=tenant_id,
        actor=principal.subject,
        action="cluster.deleted",
        detail={"cluster_id": cluster_id},
    )
    return Response(status_code=204)


@router.get("/clusters/{cluster_id}/tokens", response_model=list[ClusterTokenPublic])
async def list_cluster_tokens(
    cluster_id: str,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    cluster = await request.app.state.repo.get_cluster(cluster_id, tenant_id=tenant_id)
    if cluster is None:
        raise HTTPException(status_code=404, detail="cluster not found")
    return await request.app.state.repo.list_cluster_tokens(cluster_id, tenant_id)


@router.post("/clusters/{cluster_id}/tokens", response_model=ClusterTokenCreated, status_code=201)
async def create_cluster_token(
    cluster_id: str,
    payload: ClusterTokenCreate,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    cluster = await request.app.state.repo.get_cluster(cluster_id, tenant_id=tenant_id)
    if cluster is None:
        raise HTTPException(status_code=404, detail="cluster not found")
    created = await _issue_cluster_token(
        request,
        cluster=cluster,
        role=payload.role,
        expires_in_days=payload.expires_in_days,
        actor=principal.subject,
    )
    await append_audit(
        request.app,
        tenant_id=tenant_id,
        actor=principal.subject,
        action="cluster.token_created",
        detail={"cluster_id": cluster_id, "token_id": created.id, "role": created.role},
    )
    return created


@router.delete("/clusters/{cluster_id}/tokens/{token_id}", status_code=204)
async def revoke_cluster_token(
    cluster_id: str,
    token_id: str,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    revoked = await request.app.state.repo.revoke_cluster_token(token_id, cluster_id, tenant_id)
    if not revoked:
        raise HTTPException(status_code=404, detail="cluster token not found")
    await append_audit(
        request.app,
        tenant_id=tenant_id,
        actor=principal.subject,
        action="cluster.token_revoked",
        detail={"cluster_id": cluster_id, "token_id": token_id},
    )
    return Response(status_code=204)


# --- Tenant API Keys ---


@router.get("/api-keys", response_model=list[ApiKeyPublic])
async def list_api_keys(
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    return await request.app.state.repo.list_api_keys(tenant_id)


@router.post("/api-keys", response_model=ApiKeyCreated, status_code=201)
async def create_api_key(
    payload: ApiKeyCreate,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    settings = request.app.state.settings
    valid_roles = {
        settings.viewer_role,
        settings.investigator_role,
        settings.admin_role,
        settings.remediator_role,
    }
    invalid = [r for r in payload.roles if r not in valid_roles]
    if invalid:
        raise HTTPException(status_code=422, detail=f"unknown roles: {', '.join(sorted(invalid))}")

    now = datetime.now(timezone.utc)
    raw_key = f"{API_KEY_PREFIX}{secrets.token_urlsafe(32)}"
    expires_at = now + timedelta(days=payload.expires_in_days) if payload.expires_in_days else None
    record = {
        "id": f"key-{uuid4().hex[:14]}",
        "tenant_id": tenant_id,
        "name": payload.name.strip(),
        "key_prefix": raw_key[:14],
        "key_hash": hash_token(raw_key),
        "roles": list(dict.fromkeys(payload.roles)),
        "allowed_clusters": list(dict.fromkeys(payload.allowed_clusters or ["*"])),
        "expires_at": expires_at,
        "revoked_at": None,
        "last_used_at": None,
        "created_by": principal.subject,
        "created_at": now,
    }
    saved = await request.app.state.repo.create_api_key(record)
    await append_audit(
        request.app,
        tenant_id=tenant_id,
        actor=principal.subject,
        action="apikey.created",
        detail={"key_id": saved["id"], "name": saved["name"], "roles": saved["roles"]},
    )
    return ApiKeyCreated(
        id=saved["id"],
        tenant_id=saved["tenant_id"],
        name=saved["name"],
        key_prefix=saved["key_prefix"],
        roles=saved["roles"],
        allowed_clusters=saved["allowed_clusters"],
        expires_at=saved["expires_at"],
        revoked_at=saved["revoked_at"],
        last_used_at=saved["last_used_at"],
        created_by=saved["created_by"],
        created_at=saved["created_at"],
        api_key=raw_key,
    )


@router.delete("/api-keys/{key_id}", status_code=204)
async def revoke_api_key(
    key_id: str,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    revoked = await request.app.state.repo.revoke_api_key(key_id, tenant_id)
    if not revoked:
        raise HTTPException(status_code=404, detail="api key not found")
    await append_audit(
        request.app,
        tenant_id=tenant_id,
        actor=principal.subject,
        action="apikey.revoked",
        detail={"key_id": key_id},
    )
    return Response(status_code=204)


# --- Per-Tenant Notification Routes ---


@router.get("/notifications/routes", response_model=list[NotificationRoutePublic])
async def list_notification_routes(
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    rows = await request.app.state.repo.list_notification_routes(tenant_id)
    return [_route_to_public(row) for row in rows]


@router.post("/notifications/routes", response_model=NotificationRoutePublic, status_code=201)
async def create_notification_route(
    payload: NotificationRouteCreate,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    now = datetime.now(timezone.utc)
    target = payload.target.strip()
    record = {
        "id": f"nrt-{uuid4().hex[:14]}",
        "tenant_id": tenant_id,
        "name": payload.name.strip(),
        "channel": payload.channel,
        "cluster_pattern": payload.cluster_pattern.strip(),
        "min_severity": payload.min_severity,
        "target_fingerprint": secret_fingerprint(target),
        "target_stored": encrypt_secret(
            target,
            request.app.state.settings.control_plane_encryption_key,
        ),
        "enabled": payload.enabled,
        "created_at": now,
        "updated_at": now,
    }
    saved = await request.app.state.repo.create_notification_route(record)
    await append_audit(
        request.app,
        tenant_id=tenant_id,
        actor=principal.subject,
        action="notification.route_created",
        detail={
            "route_id": saved["id"],
            "channel": saved["channel"],
            "cluster_pattern": saved["cluster_pattern"],
        },
    )
    return _route_to_public(saved)


@router.delete("/notifications/routes/{route_id}", status_code=204)
async def delete_notification_route(
    route_id: str,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    tenant_id = _require_concrete_tenant(principal)
    deleted = await request.app.state.repo.delete_notification_route(route_id, tenant_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="notification route not found")
    await append_audit(
        request.app,
        tenant_id=tenant_id,
        actor=principal.subject,
        action="notification.route_deleted",
        detail={"route_id": route_id},
    )
    return Response(status_code=204)
