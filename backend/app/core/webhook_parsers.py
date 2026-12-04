from __future__ import annotations

import hashlib
import hmac
import time
from datetime import datetime, timezone
from typing import Any

from app.schemas import IncidentInput


DEFAULT_REPLAY_WINDOW_SECONDS = 300


def compute_hmac_signature(secret: str, raw_body: bytes, timestamp: str | None = None) -> str:
    """Compute canonical Tracecroft HMAC-SHA256 webhook signature."""
    payload = f"{timestamp}.".encode("utf-8") + raw_body if timestamp else raw_body
    digest = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def verify_hmac_signature(
    secret: str,
    raw_body: bytes,
    signature_header: str | None,
    *,
    timestamp_header: str | None = None,
    replay_window_seconds: int = DEFAULT_REPLAY_WINDOW_SECONDS,
    now: float | None = None,
) -> bool:
    """Verify HMAC-SHA256 signature with optional timestamp replay protection."""
    if not secret or not signature_header:
        return False
    provided = signature_header.strip()
    if not provided.startswith("sha256="):
        provided = f"sha256={provided}"

    if timestamp_header is not None:
        try:
            ts = int(timestamp_header.strip())
        except ValueError:
            return False
        current = time.time() if now is None else now
        if abs(current - ts) > replay_window_seconds:
            return False
        expected = compute_hmac_signature(secret, raw_body, timestamp=str(ts))
        return hmac.compare_digest(provided, expected)

    expected = compute_hmac_signature(secret, raw_body)
    return hmac.compare_digest(provided, expected)


def _parse_iso_dt(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value.strip():
        try:
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
            return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.now(timezone.utc)


def _norm_severity(value: Any) -> str:
    raw = str(value or "warning").strip().lower()
    mapping = {
        "p1": "critical",
        "sev1": "critical",
        "high": "critical",
        "critical": "critical",
        "alert": "critical",
        "error": "error",
        "p2": "error",
        "sev2": "error",
        "warn": "warning",
        "warning": "warning",
        "medium": "warning",
        "low": "info",
        "info": "info",
    }
    return mapping.get(raw, "warning")


def parse_inbound_incidents(
    source_type: str,
    payload: dict[str, Any],
    *,
    tenant_id: str,
    default_cluster: str = "unknown",
) -> list[IncidentInput]:
    """Normalize supported monitoring/alerting payloads into typed IncidentInput items."""
    kind = source_type.strip().lower()
    if kind == "alertmanager":
        return _parse_alertmanager(payload, tenant_id=tenant_id, default_cluster=default_cluster)
    if kind == "pagerduty":
        return _parse_pagerduty(payload, tenant_id=tenant_id, default_cluster=default_cluster)
    if kind == "datadog":
        return _parse_datadog(payload, tenant_id=tenant_id, default_cluster=default_cluster)
    if kind == "grafana":
        return _parse_grafana(payload, tenant_id=tenant_id, default_cluster=default_cluster)
    return _parse_generic(payload, tenant_id=tenant_id, default_cluster=default_cluster)


def _parse_alertmanager(
    payload: dict[str, Any],
    *,
    tenant_id: str,
    default_cluster: str,
) -> list[IncidentInput]:
    common_labels = dict(payload.get("commonLabels") or {})
    common_annotations = dict(payload.get("commonAnnotations") or {})
    incidents: list[IncidentInput] = []
    for alert in payload.get("alerts") or []:
        if str(alert.get("status", "firing")).lower() == "resolved":
            continue
        labels = {**common_labels, **(alert.get("labels") or {})}
        annotations = {**common_annotations, **(alert.get("annotations") or {})}
        incidents.append(
            IncidentInput(
                title=annotations.get("summary") or labels.get("alertname") or "Alertmanager alert",
                tenant_id=tenant_id,
                alert_name=labels.get("alertname", "AlertmanagerAlert"),
                severity=_norm_severity(labels.get("severity")),
                cluster=labels.get("cluster") or default_cluster,
                namespace=labels.get("namespace"),
                pod=labels.get("pod"),
                node=labels.get("node"),
                service=labels.get("service") or labels.get("service_name") or labels.get("service.name") or labels.get("app"),
                starts_at=_parse_iso_dt(alert.get("startsAt")),
                labels={str(k): str(v) for k, v in labels.items()},
                annotations={str(k): str(v) for k, v in annotations.items()},
            )
        )
    return incidents


def _parse_pagerduty(
    payload: dict[str, Any],
    *,
    tenant_id: str,
    default_cluster: str,
) -> list[IncidentInput]:
    event = payload.get("event") if isinstance(payload.get("event"), dict) else payload
    event_type = str(event.get("event_type", "incident.triggered")).lower()
    if "resolved" in event_type:
        return []
    data = event.get("data") if isinstance(event.get("data"), dict) else event
    service_obj = data.get("service") if isinstance(data.get("service"), dict) else {}
    custom = data.get("custom_details") if isinstance(data.get("custom_details"), dict) else {}
    title = str(data.get("title") or data.get("summary") or "PagerDuty incident")
    cluster = str(custom.get("cluster") or data.get("cluster") or default_cluster)
    namespace = custom.get("namespace") or data.get("namespace")
    service = custom.get("service") or service_obj.get("summary") or service_obj.get("name")
    return [
        IncidentInput(
            title=title,
            tenant_id=tenant_id,
            alert_name=str(custom.get("alert_name") or data.get("id") or "PagerDutyIncident"),
            severity=_norm_severity(data.get("urgency") or data.get("severity")),
            cluster=cluster,
            namespace=str(namespace) if namespace else None,
            pod=str(custom["pod"]) if custom.get("pod") else None,
            node=str(custom["node"]) if custom.get("node") else None,
            service=str(service) if service else None,
            starts_at=_parse_iso_dt(event.get("occurred_at") or data.get("created_at")),
            labels={
                "source": "pagerduty",
                **{str(k): str(v) for k, v in custom.items() if isinstance(v, (str, int, float, bool))},
            },
            annotations={"pagerduty_id": str(data.get("id", ""))},
        )
    ]


def _parse_datadog(
    payload: dict[str, Any],
    *,
    tenant_id: str,
    default_cluster: str,
) -> list[IncidentInput]:
    transition = str(payload.get("alert_transition") or payload.get("event_type") or "Triggered").lower()
    if transition in {"recovered", "ok", "resolved"}:
        return []
    raw_tags = payload.get("tags") or []
    if isinstance(raw_tags, str):
        raw_tags = [item.strip() for item in raw_tags.split(",") if item.strip()]
    tags: dict[str, str] = {}
    for item in raw_tags:
        if ":" in str(item):
            k, v = str(item).split(":", 1)
            tags[k.strip()] = v.strip()
    cluster = tags.get("kube_cluster_name") or tags.get("cluster") or str(payload.get("cluster") or default_cluster)
    namespace = tags.get("kube_namespace") or tags.get("namespace")
    pod = tags.get("pod_name") or tags.get("pod")
    service = tags.get("service") or tags.get("kube_deployment") or payload.get("service")
    return [
        IncidentInput(
            title=str(payload.get("title") or payload.get("alert_title") or "Datadog monitor alert"),
            tenant_id=tenant_id,
            alert_name=str(payload.get("alert_metric") or payload.get("alert_id") or "DatadogMonitor"),
            severity=_norm_severity(payload.get("alert_status") or payload.get("priority")),
            cluster=cluster,
            namespace=namespace,
            pod=pod,
            node=tags.get("host") or tags.get("node"),
            service=str(service) if service else None,
            starts_at=_parse_iso_dt(payload.get("date") or payload.get("last_updated")),
            labels={"source": "datadog", **tags},
            annotations={"body": str(payload.get("body", ""))[:1000]},
        )
    ]


def _parse_grafana(
    payload: dict[str, Any],
    *,
    tenant_id: str,
    default_cluster: str,
) -> list[IncidentInput]:
    # Grafana Unified Alerting uses Alertmanager-compatible alert arrays.
    if isinstance(payload.get("alerts"), list):
        return _parse_alertmanager(payload, tenant_id=tenant_id, default_cluster=default_cluster)
    if str(payload.get("state", "alerting")).lower() in {"ok", "resolved"}:
        return []
    tags = payload.get("tags") if isinstance(payload.get("tags"), dict) else {}
    return [
        IncidentInput(
            title=str(payload.get("title") or payload.get("ruleName") or "Grafana alert"),
            tenant_id=tenant_id,
            alert_name=str(payload.get("ruleName") or "GrafanaAlert"),
            severity=_norm_severity(tags.get("severity") or payload.get("state")),
            cluster=str(tags.get("cluster") or default_cluster),
            namespace=tags.get("namespace"),
            pod=tags.get("pod"),
            node=tags.get("node"),
            service=tags.get("service") or tags.get("app"),
            starts_at=_parse_iso_dt(payload.get("startsAt")),
            labels={"source": "grafana", **{str(k): str(v) for k, v in tags.items()}},
            annotations={"message": str(payload.get("message", ""))[:1000]},
        )
    ]


def _parse_generic(
    payload: dict[str, Any],
    *,
    tenant_id: str,
    default_cluster: str,
) -> list[IncidentInput]:
    if str(payload.get("status", "firing")).lower() == "resolved":
        return []
    labels = payload.get("labels") if isinstance(payload.get("labels"), dict) else {}
    annotations = payload.get("annotations") if isinstance(payload.get("annotations"), dict) else {}
    return [
        IncidentInput(
            title=str(payload.get("title") or payload.get("alert_name") or "Inbound incident"),
            tenant_id=tenant_id,
            alert_name=str(payload.get("alert_name") or labels.get("alertname") or "InboundAlert"),
            severity=_norm_severity(payload.get("severity") or labels.get("severity")),
            cluster=str(payload.get("cluster") or labels.get("cluster") or default_cluster),
            namespace=payload.get("namespace") or labels.get("namespace"),
            pod=payload.get("pod") or labels.get("pod"),
            node=payload.get("node") or labels.get("node"),
            service=payload.get("service") or labels.get("service"),
            starts_at=_parse_iso_dt(payload.get("starts_at")),
            labels={str(k): str(v) for k, v in labels.items()},
            annotations={str(k): str(v) for k, v in annotations.items()},
        )
    ]
