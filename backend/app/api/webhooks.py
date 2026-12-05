from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import secrets
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse

from app.api.planner import enqueue_investigation_job
from app.auth import Principal, require_role
from app.core.alert_grouping import occurrence_from_alert
from app.core.secrets import decrypt_secret, encrypt_secret, secret_fingerprint
from app.core.webhook_parsers import parse_inbound_incidents, verify_hmac_signature
from app.operations import (
    append_audit,
    enforce_investigation_quota,
    persist_investigation,
    record_usage,
)
from app.schemas import (
    AlertmanagerWebhook,
    IncidentInput,
    WebhookEndpointCreate,
    WebhookEndpointCreated,
    WebhookEndpointPublic,
)

router = APIRouter(prefix="/api/v1/webhooks", tags=["webhooks"])
logger = logging.getLogger(__name__)


def _authorize_webhook(request: Request, token: str | None) -> None:
    expected = request.app.state.settings.alertmanager_webhook_token
    if not expected:
        return
    if not token or not hmac.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="invalid webhook token")


def _to_public_endpoint(record: dict) -> WebhookEndpointPublic:
    return WebhookEndpointPublic(
        id=record["id"],
        tenant_id=record["tenant_id"],
        name=record["name"],
        source_type=record["source_type"],
        default_cluster=record["default_cluster"],
        secret_fingerprint=record["secret_fingerprint"],
        enabled=bool(record["enabled"]),
        created_at=record["created_at"],
        updated_at=record["updated_at"],
    )


def _webhook_idempotency_key(
    tenant_id: str,
    cluster: str,
    alert_name: str,
    fingerprint: str | None,
    starts_at: datetime,
) -> str:
    basis = f"{tenant_id}|{cluster}|{alert_name}|{fingerprint or ''}|{starts_at.isoformat()}"
    return "wh-" + hashlib.sha256(basis.encode("utf-8")).hexdigest()[:48]


@router.post("/endpoints", response_model=WebhookEndpointCreated, status_code=201)
async def create_webhook_endpoint(
    payload: WebhookEndpointCreate,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    if principal.tenant_id == "*":
        raise HTTPException(status_code=422, detail="a concrete tenant_id is required")
    now = datetime.now(timezone.utc)
    raw_secret = f"whsec_{secrets.token_urlsafe(32)}"
    stored_secret = encrypt_secret(
        raw_secret,
        request.app.state.settings.control_plane_encryption_key,
    )
    record = {
        "id": f"whep-{uuid4().hex[:14]}",
        "tenant_id": principal.tenant_id,
        "name": payload.name.strip(),
        "source_type": payload.source_type,
        "default_cluster": payload.default_cluster.strip(),
        "secret_fingerprint": secret_fingerprint(raw_secret),
        "signing_secret_stored": stored_secret,
        "enabled": payload.enabled,
        "created_at": now,
        "updated_at": now,
    }
    saved = await request.app.state.repo.create_webhook_endpoint(record)
    await append_audit(
        request.app,
        tenant_id=principal.tenant_id,
        actor=principal.subject,
        action="webhook.endpoint_created",
        detail={
            "endpoint_id": saved["id"],
            "source_type": saved["source_type"],
            "default_cluster": saved["default_cluster"],
        },
    )
    public = _to_public_endpoint(saved)
    return WebhookEndpointCreated(**public.model_dump(), signing_secret=raw_secret)


@router.get("/endpoints", response_model=list[WebhookEndpointPublic])
async def list_webhook_endpoints(
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    if principal.tenant_id == "*":
        raise HTTPException(status_code=400, detail="listing webhook endpoints requires an explicit tenant")
    rows = await request.app.state.repo.list_webhook_endpoints(principal.tenant_id)
    return [_to_public_endpoint(row) for row in rows]


@router.delete("/endpoints/{endpoint_id}", status_code=204)
async def delete_webhook_endpoint(
    endpoint_id: str,
    request: Request,
    principal: Principal = Depends(require_role("admin")),
):
    if principal.tenant_id == "*":
        raise HTTPException(status_code=400, detail="deleting webhook endpoints requires an explicit tenant")
    deleted = await request.app.state.repo.delete_webhook_endpoint(endpoint_id, principal.tenant_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="webhook endpoint not found")
    await append_audit(
        request.app,
        tenant_id=principal.tenant_id,
        actor=principal.subject,
        action="webhook.endpoint_deleted",
        detail={"endpoint_id": endpoint_id},
    )
    return Response(status_code=204)


@router.post("/inbound/{endpoint_id}", status_code=202)
async def generic_signed_inbound_webhook(
    endpoint_id: str,
    request: Request,
    x_tracecroft_signature: str | None = Header(default=None, alias="X-Tracecroft-Signature"),
    x_tracecroft_timestamp: str | None = Header(default=None, alias="X-Tracecroft-Timestamp"),
):
    metrics = getattr(request.app.state, "metrics", None)
    endpoint = await request.app.state.repo.get_webhook_endpoint(endpoint_id)
    if endpoint is None or not endpoint.get("enabled"):
        if metrics is not None:
            metrics.inc("tracecroft_webhooks_total", labels={"source": "inbound", "outcome": "not_found"})
        raise HTTPException(status_code=404, detail="webhook endpoint not found")

    raw_body = await request.body()
    signing_secret = decrypt_secret(
        endpoint["signing_secret_stored"],
        request.app.state.settings.control_plane_encryption_key,
    )
    if not verify_hmac_signature(
        signing_secret,
        raw_body,
        x_tracecroft_signature,
        timestamp_header=x_tracecroft_timestamp,
        replay_window_seconds=request.app.state.settings.webhook_replay_window_seconds,
    ):
        if metrics is not None:
            metrics.inc(
                "tracecroft_webhooks_total",
                labels={"source": endpoint["source_type"], "outcome": "unauthorized"},
            )
        raise HTTPException(status_code=401, detail="invalid webhook signature")

    try:
        body = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=400, detail="invalid JSON payload") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="webhook payload must be a JSON object")

    tenant_id = endpoint["tenant_id"]
    source_type = endpoint["source_type"]
    incidents = parse_inbound_incidents(
        source_type,
        body,
        tenant_id=tenant_id,
        default_cluster=endpoint["default_cluster"],
    )

    jobs: list[dict[str, object]] = []
    settings = request.app.state.settings
    execution_mode = (
        "agentic"
        if settings.agentic_planner_enabled and settings.agentic_execution_enabled
        else "classic"
    )

    for incident in incidents:
        await enforce_investigation_quota(request.app, tenant_id)
        await append_audit(
            request.app,
            tenant_id=tenant_id,
            actor=f"webhook:{source_type}:{endpoint_id}",
            action="alert.received",
            detail={
                "cluster": incident.cluster,
                "alert_name": incident.alert_name,
                "severity": incident.severity,
                "source_type": source_type,
                "endpoint_id": endpoint_id,
            },
        )
        idem = _webhook_idempotency_key(
            tenant_id,
            incident.cluster,
            incident.alert_name,
            incident.labels.get("fingerprint"),
            incident.starts_at,
        )
        job, created = await enqueue_investigation_job(
            request.app,
            incident,
            actor=f"webhook:{source_type}:{endpoint_id}",
            idempotency_key=idem,
            execution_mode=execution_mode,
            notify=True,
        )
        await record_usage(
            request.app,
            tenant_id=tenant_id,
            metric="webhook.accepted",
            cluster=incident.cluster,
            detail={"source_type": source_type, "endpoint_id": endpoint_id, "job_id": job.id},
        )
        jobs.append({
            "job_id": job.id,
            "incident_id": job.incident_id,
            "status": job.status,
            "deduplicated": not created,
        })

    if metrics is not None:
        metrics.inc(
            "tracecroft_webhooks_total",
            labels={"source": source_type, "outcome": "accepted"},
            help_text="Total inbound webhook requests processed",
        )
    return {
        "accepted": len(jobs),
        "mode": "async",
        "source_type": source_type,
        "jobs": jobs,
    }


@router.post("/alertmanager")
async def alertmanager(
    payload: AlertmanagerWebhook,
    request: Request,
    async_mode: bool = Query(default=False),
    x_webhook_token: str | None = Header(default=None, alias="X-Webhook-Token"),
):
    _authorize_webhook(request, x_webhook_token)

    settings = request.app.state.settings
    use_async = async_mode or settings.webhook_async_enabled
    metrics = getattr(request.app.state, "metrics", None)
    results = []
    recorded = 0
    received_at = datetime.now(timezone.utc)
    execution_mode = (
        "agentic"
        if settings.agentic_planner_enabled and settings.agentic_execution_enabled
        else "classic"
    )

    for alert in payload.alerts:
        labels = {**payload.commonLabels, **alert.labels}
        annotations = {**payload.commonAnnotations, **alert.annotations}
        group_id = None
        if settings.alert_grouping_enabled:
            # Recording is bookkeeping for the noise report: resolved alerts are kept,
            # and a storage failure must not stop the investigation below.
            try:
                stored = await request.app.state.repo.record_alert_occurrence(
                    occurrence_from_alert(
                        tenant_id=settings.alertmanager_tenant_id, labels=labels,
                        status=alert.status, starts_at=alert.startsAt, ends_at=alert.endsAt,
                        fingerprint=alert.fingerprint, received_at=received_at,
                    ),
                    settings.alert_group_window_seconds,
                )
                group_id = stored.group_id
                recorded += 1
            except Exception:
                logger.exception("alert occurrence could not be recorded")
        if alert.status == "resolved":
            continue

        incident = IncidentInput(
            title=annotations.get("summary") or labels.get("alertname", "Prometheus alert"),
            tenant_id=settings.alertmanager_tenant_id,
            alert_name=labels.get("alertname", "PrometheusAlert"),
            severity=labels.get("severity", "warning"),
            cluster=labels.get("cluster", "unknown"),
            namespace=labels.get("namespace"),
            pod=labels.get("pod"),
            node=labels.get("node"),
            service=labels.get("service") or labels.get("service_name") or labels.get("service.name") or labels.get("app"),
            starts_at=alert.startsAt or IncidentInput.model_fields["starts_at"].default_factory(),
            labels=labels,
            annotations=annotations,
        )
        await enforce_investigation_quota(request.app, incident.tenant_id)
        await append_audit(
            request.app,
            tenant_id=incident.tenant_id,
            actor="alertmanager",
            action="alert.received",
            detail={
                "cluster": incident.cluster,
                "alert_name": incident.alert_name,
                "severity": incident.severity,
            },
        )
        await record_usage(
            request.app,
            tenant_id=incident.tenant_id,
            metric="webhook.accepted",
            cluster=incident.cluster,
            detail={"source_type": "alertmanager"},
        )

        if use_async:
            idem = _webhook_idempotency_key(
                incident.tenant_id,
                incident.cluster,
                incident.alert_name,
                alert.fingerprint,
                incident.starts_at,
            )
            job, created = await enqueue_investigation_job(
                request.app,
                incident,
                actor="alertmanager",
                idempotency_key=idem,
                execution_mode=execution_mode,
                notify=True,
            )
            results.append({
                "job_id": job.id,
                "incident_id": job.incident_id,
                "status": job.status,
                "deduplicated": not created,
                **({"group_id": group_id} if group_id else {}),
            })
        else:
            result = await request.app.state.engine.investigate(incident)
            await persist_investigation(
                request.app,
                result,
                actor="alertmanager",
                notify=True,
            )
            results.append({
                "incident_id": result.incident_id,
                "status": result.status,
                "root_cause": result.root_cause.title,
                **({"group_id": group_id} if group_id else {}),
            })

    if metrics is not None:
        metrics.inc(
            "tracecroft_webhooks_total",
            labels={"source": "alertmanager", "outcome": "accepted"},
            help_text="Total inbound webhook requests processed",
        )

    if use_async:
        body: dict[str, object] = {"accepted": len(results), "mode": "async", "jobs": results}
        if settings.alert_grouping_enabled:
            body["recorded"] = recorded
        return JSONResponse(status_code=202, content=body)

    response: dict[str, object] = {"accepted": len(results), "investigations": results}
    if settings.alert_grouping_enabled:
        response["recorded"] = recorded
    return response
