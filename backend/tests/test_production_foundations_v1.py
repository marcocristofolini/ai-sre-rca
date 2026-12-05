from __future__ import annotations

import asyncio
import json
import logging
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.secrets import decrypt_secret, encrypt_secret, secret_fingerprint
from app.core.webhook_parsers import compute_hmac_signature, parse_inbound_incidents, verify_hmac_signature
from app.db.repository import MemoryRepository
from app.main import app
from app.observability import JsonLogFormatter, request_id_ctx, tenant_id_ctx
from app.retention_worker import run_incident_retention
from app.schemas import AuditEvent, IncidentInput, InvestigationResult, RootCause


def _reset_repo():
    fresh = MemoryRepository()
    app.state.repo = fresh
    app.state.engine.memory = fresh
    app.state.rate_limiter.reset()
    return fresh


def test_alembic_offline_sql_upgrade_and_downgrade():
    backend_dir = Path(__file__).resolve().parents[1]
    upgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert upgrade.returncode == 0, upgrade.stderr
    for table in (
        "investigations",
        "orchestration_jobs",
        "awareness_entities",
        "tenants",
        "tenant_memberships",
        "tenant_quotas",
        "usage_events",
        "webhook_endpoints",
        "investigation_feedback",
    ):
        assert f"CREATE TABLE {table}" in upgrade.stdout

    downgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "head:base", "--sql"],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert downgrade.returncode == 0, downgrade.stderr
    assert "DROP TABLE investigation_feedback" in downgrade.stdout
    assert "DROP TABLE investigations" in downgrade.stdout


def test_readyz_and_metrics_endpoints_and_request_id():
    _reset_repo()
    original_token = app.state.settings.metrics_auth_token
    original_enabled = app.state.settings.metrics_enabled
    try:
        with TestClient(app) as client:
            ready = client.get("/readyz", headers={"X-Request-ID": "req-custom-42"})
            assert ready.status_code == 200
            assert ready.headers["X-Request-ID"] == "req-custom-42"
            assert ready.json()["status"] == "ready"
            assert ready.json()["checks"]["database"] == "ok"

            metrics = client.get("/metrics")
            assert metrics.status_code == 200
            assert "tracecroft_http_requests_total" in metrics.text
            assert "tracecroft_http_request_duration_seconds_count" in metrics.text

            app.state.settings.metrics_auth_token = "prom-secret"
            assert client.get("/metrics").status_code == 401
            authed = client.get("/metrics", headers={"Authorization": "Bearer prom-secret"})
            assert authed.status_code == 200

            app.state.settings.metrics_enabled = False
            assert client.get("/metrics").status_code == 404

            async def failing_ping():
                return False

            app.state.repo.ping = failing_ping
            not_ready = client.get("/readyz")
            assert not_ready.status_code == 503
            assert not_ready.json()["status"] == "not_ready"
    finally:
        app.state.settings.metrics_auth_token = original_token
        app.state.settings.metrics_enabled = original_enabled


def test_json_log_formatter_includes_request_and_tenant_context():
    formatter = JsonLogFormatter()
    req_tok = request_id_ctx.set("req-abc")
    ten_tok = tenant_id_ctx.set("tenant-acme")
    try:
        record = logging.LogRecord("test.logger", logging.INFO, __file__, 10, "hello %s", ("world",), None)
        parsed = json.loads(formatter.format(record))
        assert parsed["message"] == "hello world"
        assert parsed["request_id"] == "req-abc"
        assert parsed["tenant_id"] == "tenant-acme"
    finally:
        request_id_ctx.reset(req_tok)
        tenant_id_ctx.reset(ten_tok)


def test_rate_limiter_enforces_limit_and_exempts_probes():
    _reset_repo()
    orig_enabled = app.state.settings.rate_limit_enabled
    orig_rpm = app.state.settings.rate_limit_requests_per_minute
    try:
        app.state.settings.rate_limit_enabled = True
        app.state.settings.rate_limit_requests_per_minute = 2
        with TestClient(app) as client:
            assert client.get("/api/v1/system/me").status_code == 200
            assert client.get("/api/v1/system/me").status_code == 200
            blocked = client.get("/api/v1/system/me")
            assert blocked.status_code == 429
            assert int(blocked.headers["Retry-After"]) >= 1
            # Health/readiness probes remain exempt
            assert client.get("/healthz").status_code == 200
            assert client.get("/readyz").status_code == 200
    finally:
        app.state.settings.rate_limit_enabled = orig_enabled
        app.state.settings.rate_limit_requests_per_minute = orig_rpm
        app.state.rate_limiter.reset()


def test_secret_envelope_encryption_roundtrip_and_fail_closed():
    raw = "whsec_super_secret_token_123"
    encrypted = encrypt_secret(raw, "master-key-alpha")
    assert encrypted.startswith("enc:v1:")
    assert raw not in encrypted
    assert decrypt_secret(encrypted, "master-key-alpha") == raw
    assert len(secret_fingerprint(raw)) == 12

    try:
        decrypt_secret(encrypted, None)
        assert False, "expected fail-closed RuntimeError without key"
    except RuntimeError:
        pass

    try:
        decrypt_secret(encrypted, "wrong-key")
        assert False, "expected fail-closed RuntimeError with wrong key"
    except RuntimeError:
        pass


def test_alertmanager_webhook_async_mode_queues_and_deduplicates():
    _reset_repo()
    orig_async = app.state.settings.webhook_async_enabled
    try:
        app.state.settings.webhook_async_enabled = True
        starts = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        payload = {
            "status": "firing",
            "alerts": [{
                "status": "firing",
                "fingerprint": "fp-async-1",
                "labels": {
                    "alertname": "KubePodEvicted",
                    "cluster": "prod-india-exchange",
                    "namespace": "exchange",
                    "pod": "landing-page-7d8b6d9b-x9k2p",
                    "severity": "warning",
                },
                "annotations": {"summary": "Async disk pressure test"},
                "startsAt": starts,
            }],
        }
        with TestClient(app) as client:
            first = client.post("/api/v1/webhooks/alertmanager", json=payload)
            assert first.status_code == 202
            body = first.json()
            assert body["mode"] == "async"
            assert body["accepted"] == 1
            job_id = body["jobs"][0]["job_id"]
            assert body["jobs"][0]["deduplicated"] is False

            second = client.post("/api/v1/webhooks/alertmanager", json=payload)
            assert second.status_code == 202
            assert second.json()["jobs"][0]["job_id"] == job_id
            assert second.json()["jobs"][0]["deduplicated"] is True

            # Wait briefly for background orchestration worker to complete classic job
            deadline = time.time() + 5.0
            stored = None
            while time.time() < deadline:
                stored = asyncio.run(app.state.repo.get_orchestration_job(job_id))
                if stored and stored["status"] == "completed":
                    break
                time.sleep(0.1)
            assert stored is not None and stored["status"] == "completed"
            assert stored["result"]["incident_id"]
    finally:
        app.state.settings.webhook_async_enabled = orig_async


def test_signed_multi_source_inbound_webhooks_and_endpoint_crud():
    _reset_repo()
    orig_key = app.state.settings.control_plane_encryption_key
    try:
        app.state.settings.control_plane_encryption_key = "test-control-plane-key"
        with TestClient(app) as client:
            created = client.post(
                "/api/v1/webhooks/endpoints",
                json={
                    "name": "Datadog prod monitors",
                    "source_type": "datadog",
                    "default_cluster": "prod-india-exchange",
                },
            )
            assert created.status_code == 201
            ep = created.json()
            endpoint_id = ep["id"]
            secret = ep["signing_secret"]
            assert secret.startswith("whsec_")

            listed = client.get("/api/v1/webhooks/endpoints")
            assert listed.status_code == 200
            assert len(listed.json()) == 1
            assert "signing_secret" not in listed.json()[0]

            dd_payload = json.dumps({
                "title": "High error rate on checkout",
                "alert_transition": "Triggered",
                "alert_status": "Alert",
                "tags": ["kube_cluster_name:prod-india-exchange", "kube_namespace:exchange", "service:checkout"],
            }).encode("utf-8")

            # Missing signature -> 401
            assert client.post(f"/api/v1/webhooks/inbound/{endpoint_id}", content=dd_payload).status_code == 401

            # Expired replay timestamp -> 401
            old_ts = str(int(time.time()) - 900)
            old_sig = compute_hmac_signature(secret, dd_payload, timestamp=old_ts)
            assert client.post(
                f"/api/v1/webhooks/inbound/{endpoint_id}",
                content=dd_payload,
                headers={"X-Tracecroft-Signature": old_sig, "X-Tracecroft-Timestamp": old_ts},
            ).status_code == 401

            # Valid signed request -> 202 Accepted
            now_ts = str(int(time.time()))
            valid_sig = compute_hmac_signature(secret, dd_payload, timestamp=now_ts)
            ok = client.post(
                f"/api/v1/webhooks/inbound/{endpoint_id}",
                content=dd_payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Tracecroft-Signature": valid_sig,
                    "X-Tracecroft-Timestamp": now_ts,
                },
            )
            assert ok.status_code == 202
            assert ok.json()["accepted"] == 1
            assert ok.json()["source_type"] == "datadog"

            # Delete endpoint -> 204, subsequent inbound -> 404
            assert client.delete(f"/api/v1/webhooks/endpoints/{endpoint_id}").status_code == 204
            assert client.post(
                f"/api/v1/webhooks/inbound/{endpoint_id}",
                content=dd_payload,
                headers={"X-Tracecroft-Signature": valid_sig, "X-Tracecroft-Timestamp": now_ts},
            ).status_code == 404
    finally:
        app.state.settings.control_plane_encryption_key = orig_key


def test_webhook_parsers_normalize_pagerduty_grafana_and_resolved():
    pd = parse_inbound_incidents(
        "pagerduty",
        {
            "event": {
                "event_type": "incident.triggered",
                "data": {
                    "id": "PD-123",
                    "title": "Orders DB saturation",
                    "urgency": "high",
                    "service": {"summary": "orders-api"},
                    "custom_details": {"cluster": "prod-us", "namespace": "orders"},
                },
            }
        },
        tenant_id="acme",
    )
    assert len(pd) == 1
    assert pd[0].severity == "critical"
    assert pd[0].cluster == "prod-us"
    assert pd[0].service == "orders-api"

    pd_resolved = parse_inbound_incidents(
        "pagerduty",
        {"event": {"event_type": "incident.resolved", "data": {"title": "Resolved"}}},
        tenant_id="acme",
    )
    assert pd_resolved == []

    grafana = parse_inbound_incidents(
        "grafana",
        {"state": "alerting", "ruleName": "HighLatency", "tags": {"cluster": "prod-eu", "service": "api"}},
        tenant_id="acme",
    )
    assert len(grafana) == 1
    assert grafana[0].cluster == "prod-eu"

    assert verify_hmac_signature("s", b"abc", compute_hmac_signature("s", b"abc"))
    assert not verify_hmac_signature("s", b"abc", "sha256=deadbeef")


def test_usage_metering_quota_enforcement_and_feedback_loop():
    _reset_repo()
    orig_enforce = app.state.settings.quota_enforcement_enabled
    try:
        with TestClient(app) as client:
            # Set tight quota of 1 investigation/month
            quota_resp = client.put(
                "/api/v1/system/quota",
                json={
                    "tenant_id": "default",
                    "plan_tier": "pilot",
                    "max_clusters": 5,
                    "max_investigations_per_month": 1,
                    "retention_days": 30,
                    "audit_retention_days": 90,
                    "llm_enabled_allowed": True,
                },
            )
            assert quota_resp.status_code == 200
            assert quota_resp.json()["plan_tier"] == "pilot"

            app.state.settings.quota_enforcement_enabled = True
            inc_payload = {
                "title": "Pod evicted",
                "cluster": "prod-india-exchange",
                "namespace": "exchange",
                "pod": "landing-page-7d8b6d9b-x9k2p",
                "alert_name": "KubePodEvicted",
            }
            first = client.post("/api/v1/incidents/investigate", json=inc_payload)
            assert first.status_code == 200
            incident_id = first.json()["incident_id"]

            # Second investigation blocked by quota (429)
            second = client.post("/api/v1/incidents/investigate", json=inc_payload)
            assert second.status_code == 429

            usage = client.get("/api/v1/system/usage")
            assert usage.status_code == 200
            assert usage.json()["investigations_this_month"] == 1
            assert usage.json()["quota"]["max_investigations_per_month"] == 1

            # Submit and upsert SRE feedback on incident
            fb1 = client.post(
                f"/api/v1/incidents/{incident_id}/feedback",
                json={"verdict": "partially_accurate", "note": "Good direction"},
            )
            assert fb1.status_code == 200
            fb2 = client.post(
                f"/api/v1/incidents/{incident_id}/feedback",
                json={"verdict": "accurate", "note": "Confirmed on node disk check"},
            )
            assert fb2.status_code == 200
            fb_list = client.get(f"/api/v1/incidents/{incident_id}/feedback")
            assert fb_list.status_code == 200
            assert len(fb_list.json()) == 1
            assert fb_list.json()[0]["verdict"] == "accurate"
    finally:
        app.state.settings.quota_enforcement_enabled = orig_enforce


def test_standalone_incident_retention_worker():
    repo = MemoryRepository()
    old_time = datetime.now(timezone.utc) - timedelta(days=45)
    old_result = InvestigationResult(
        incident_id="inc-old-01",
        status="resolved",
        incident=IncidentInput(
            title="Old incident",
            tenant_id="tenant-a",
            cluster="prod-a",
            alert_name="OldAlert",
        ),
        root_cause=RootCause(
            title="Old root",
            summary="Old summary",
            evidence_strength="strong",
            supporting_signals=2,
            contradicting_signals=0,
        ),
        entities=[],
        evidence=[],
        hypotheses=[],
        timeline=[],
        remediation=[],
        created_at=old_time,
    )
    asyncio.run(repo.save(old_result))
    asyncio.run(
        repo.append_audit(
            AuditEvent(
                tenant_id="tenant-a",
                actor="system",
                action="old.event",
                created_at=old_time,
            )
        )
    )

    from app.config import Settings

    cfg = Settings(
        incident_retention_days=30,
        audit_retention_days=30,
        incident_retention_tenant_id="tenant-a",
    )
    deleted = asyncio.run(run_incident_retention(repo, cfg))
    assert deleted == {"incidents": 1, "audit_events": 1}
    assert asyncio.run(repo.get("inc-old-01")) is None


def test_cross_tenant_isolation_for_feedback_and_webhook_endpoints():
    repo = _reset_repo()
    now = datetime.now(timezone.utc)
    asyncio.run(
        repo.save(
            InvestigationResult(
                incident_id="inc-tenant-b",
                status="resolved",
                incident=IncidentInput(
                    title="Tenant B incident",
                    tenant_id="tenant-b",
                    cluster="prod-b",
                    alert_name="PodOOM",
                ),
                root_cause=RootCause(
                    title="OOM",
                    summary="OOMKilled",
                    evidence_strength="strong",
                    supporting_signals=1,
                    contradicting_signals=0,
                ),
                entities=[],
                evidence=[],
                hypotheses=[],
                timeline=[],
                remediation=[],
                created_at=now,
            )
        )
    )
    asyncio.run(
        repo.create_webhook_endpoint({
            "id": "whep-tenant-b",
            "tenant_id": "tenant-b",
            "name": "B webhook",
            "source_type": "generic",
            "default_cluster": "prod-b",
            "secret_fingerprint": "1234567890ab",
            "signing_secret_stored": "whsec_b",
            "enabled": True,
            "created_at": now,
            "updated_at": now,
        })
    )
    # Default anonymous demo principal is scoped to tenant_id="default"
    with TestClient(app) as client:
        assert client.get("/api/v1/incidents/inc-tenant-b/feedback").status_code == 404
        assert client.post(
            "/api/v1/incidents/inc-tenant-b/feedback",
            json={"verdict": "accurate"},
        ).status_code == 404
        assert client.get("/api/v1/webhooks/endpoints").json() == []
        assert client.delete("/api/v1/webhooks/endpoints/whep-tenant-b").status_code == 404

