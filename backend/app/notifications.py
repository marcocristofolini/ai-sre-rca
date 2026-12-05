from __future__ import annotations

import asyncio
from dataclasses import dataclass
from fnmatch import fnmatch
from typing import Any

import httpx

from app.config import Settings
from app.core.secrets import decrypt_secret
from app.schemas import InvestigationResult


_SEVERITY_ORDER = {
    "info": 0,
    "warning": 1,
    "error": 2,
    "critical": 3,
}


@dataclass
class NotificationOutcome:
    channel: str
    status: str
    detail: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "channel": self.channel,
            "status": self.status,
            "detail": self.detail,
        }


class NotificationManager:
    def __init__(self, settings: Settings):
        self.settings = settings

    @staticmethod
    def _meets_severity(incident_severity: str, min_severity: str) -> bool:
        current = _SEVERITY_ORDER.get(incident_severity.lower(), 1)
        minimum = _SEVERITY_ORDER.get(min_severity.lower(), 1)
        return current >= minimum

    def _should_send(self, result: InvestigationResult) -> bool:
        if not self.settings.notifications_enabled:
            return False
        return self._meets_severity(
            result.incident.severity,
            self.settings.notification_min_severity,
        )

    def _incident_url(self, result: InvestigationResult) -> str | None:
        base = (self.settings.public_ui_url or "").strip().rstrip("/")
        if not base:
            return None
        return f"{base}/incidents/{result.incident_id}"

    @staticmethod
    def _summary(result: InvestigationResult) -> str:
        return (
            f"[{result.incident.severity.upper()}] {result.incident.title} — "
            f"{result.root_cause.title} "
            f"(cluster={result.incident.cluster}, incident={result.incident_id})"
        )

    def slack_payload(self, result: InvestigationResult) -> dict[str, Any]:
        summary = self._summary(result)
        url = self._incident_url(result)
        blocks: list[dict[str, Any]] = [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": f"*Tracecroft AI*\n{summary}",
                },
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Status*\n{result.status}"},
                    {"type": "mrkdwn", "text": f"*Root cause*\n{result.root_cause.title}"},
                    {"type": "mrkdwn", "text": f"*Tenant*\n{result.incident.tenant_id}"},
                    {"type": "mrkdwn", "text": f"*Cluster*\n{result.incident.cluster}"},
                ],
            },
        ]
        if url:
            blocks.append(
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": f"<{url}|Open investigation in Tracecroft AI>"},
                }
            )
        return {"text": summary, "blocks": blocks}

    def pagerduty_payload(
        self,
        result: InvestigationResult,
        *,
        routing_key: str | None = None,
    ) -> dict[str, Any]:
        severity = result.incident.severity.lower()
        pd_severity = {
            "info": "info",
            "warning": "warning",
            "error": "error",
            "critical": "critical",
        }.get(severity, "warning")
        url = self._incident_url(result)
        body: dict[str, Any] = {
            "routing_key": routing_key or self.settings.pagerduty_routing_key,
            "event_action": "trigger",
            "dedup_key": result.incident_id,
            "payload": {
                "summary": self._summary(result),
                "source": result.incident.cluster,
                "severity": pd_severity,
                "component": result.incident.service or result.incident.namespace or "unknown",
                "group": result.incident.tenant_id,
                "class": "ai-sre-rca",
                "custom_details": {
                    "incident_id": result.incident_id,
                    "status": result.status,
                    "root_cause": result.root_cause.model_dump(mode="json"),
                    "alert_name": result.incident.alert_name,
                    **({"investigation_url": url} if url else {}),
                },
            },
        }
        if url:
            body["links"] = [{"href": url, "text": "Open in Tracecroft AI"}]
        return body

    def webhook_payload(self, result: InvestigationResult) -> dict[str, Any]:
        return {
            "event": "investigation.completed",
            "incident_id": result.incident_id,
            "tenant_id": result.incident.tenant_id,
            "cluster": result.incident.cluster,
            "severity": result.incident.severity,
            "status": result.status,
            "root_cause": result.root_cause.model_dump(mode="json"),
            "investigation_url": self._incident_url(result),
        }

    async def _send_slack(
        self,
        result: InvestigationResult,
        *,
        webhook_url: str | None = None,
        channel_label: str = "slack",
    ) -> NotificationOutcome:
        target = webhook_url or self.settings.slack_webhook_url
        if not target:
            return NotificationOutcome(channel_label, "skipped", "webhook not configured")
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.post(target, json=self.slack_payload(result))
                response.raise_for_status()
            return NotificationOutcome(channel_label, "sent")
        except Exception as exc:
            return NotificationOutcome(channel_label, "failed", exc.__class__.__name__)

    async def _send_pagerduty(
        self,
        result: InvestigationResult,
        *,
        routing_key: str | None = None,
        channel_label: str = "pagerduty",
    ) -> NotificationOutcome:
        key = routing_key or self.settings.pagerduty_routing_key
        if not key:
            return NotificationOutcome(channel_label, "skipped", "routing key not configured")
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.post(
                    self.settings.pagerduty_events_url,
                    json=self.pagerduty_payload(result, routing_key=key),
                )
                response.raise_for_status()
            return NotificationOutcome(channel_label, "sent")
        except Exception as exc:
            return NotificationOutcome(channel_label, "failed", exc.__class__.__name__)

    async def _send_webhook(
        self,
        result: InvestigationResult,
        *,
        url: str,
        channel_label: str = "webhook",
    ) -> NotificationOutcome:
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.post(url, json=self.webhook_payload(result))
                response.raise_for_status()
            return NotificationOutcome(channel_label, "sent")
        except Exception as exc:
            return NotificationOutcome(channel_label, "failed", exc.__class__.__name__)

    async def send_incident(
        self,
        result: InvestigationResult,
        *,
        routes: list[dict[str, Any]] | None = None,
    ) -> list[dict[str, str]]:
        if routes:
            tasks = []
            for route in routes:
                if not route.get("enabled", True):
                    continue
                if not fnmatch(result.incident.cluster, str(route.get("cluster_pattern", "*"))):
                    continue
                if not self._meets_severity(
                    result.incident.severity,
                    str(route.get("min_severity", "warning")),
                ):
                    continue
                target = decrypt_secret(
                    str(route["target_stored"]),
                    self.settings.control_plane_encryption_key,
                )
                channel = str(route["channel"])
                label = f"{channel}:{route['id']}"
                if channel == "slack":
                    tasks.append(self._send_slack(result, webhook_url=target, channel_label=label))
                elif channel == "pagerduty":
                    tasks.append(self._send_pagerduty(result, routing_key=target, channel_label=label))
                elif channel == "webhook":
                    tasks.append(self._send_webhook(result, url=target, channel_label=label))
            if tasks:
                outcomes = await asyncio.gather(*tasks)
                return [item.as_dict() for item in outcomes]
            return []

        if not self._should_send(result):
            return []

        outcomes = await asyncio.gather(
            self._send_slack(result),
            self._send_pagerduty(result),
        )
        return [item.as_dict() for item in outcomes]
