from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.agentic.models import PlannerGraphContext, SpecialistScope, SpecialistTask
from app.api.control_plane import router as control_plane_router
from app.api.incidents import router as incidents_router
from app.auth import Principal, get_principal
from app.config import Settings
from app.core.integrity import compute_evidence_hash
from app.db.repository import MemoryRepository
from app.llm import copilot, hypotheses as hypotheses_mod, planning as planning_mod
from app.llm.hypotheses import OpenAICompatibleHypothesisGenerator
from app.llm.planning import OpenAICompatiblePlanningAdvisor
from app.llm.redactor import RedactionStats, redact_for_llm, redact_text
from app.llm.tenant_resolver import resolve_tenant_llm
from app.schemas import (
    Evidence,
    Hypothesis,
    IncidentInput,
    InvestigationResult,
    RootCause,
    TenantQuota,
)


BACKEND_DIR = Path(__file__).resolve().parents[1]


def _make_evidence_with_secrets() -> Evidence:
    ev = Evidence(
        id="ev-secret-1",
        source="logs",
        category="log",
        summary=(
            "Connection failed for alice@acme.io cpf 123.456.789-00 card 4111-1111-1111-1111 "
            "using postgres://admin:SuperSecret99@db.internal:5432/orders and "
            "Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ1c2VyMTIzIn0.signaturetokenvalue123456 "
            "and agent token tc_agt_SecretAgentToken1234567890"
        ),
        facts={
            "authorization": "Bearer should-never-leak-token",
            "db_dsn": "postgresql://svc:rawpass@pg:5432/app",
            "pod": "checkout-api-7f8d9",
            "exit_code": 137,
            "timestamp_ms": "1700000000008",
            "error_line": "aws_key=AKIAIOSFODNN7EXAMPLE slack=https://hooks.slack.com/services/T000/B000/XXXXYYYY",
        },
        observed_at=datetime.now(timezone.utc),
    )
    return ev.model_copy(update={"integrity_sha256": compute_evidence_hash(ev)})


def _make_investigation_result(tenant_id: str = "tenant-a", cluster: str = "prod") -> InvestigationResult:
    ev = _make_evidence_with_secrets()
    return InvestigationResult(
        incident_id="inc-privacy-1",
        status="resolved",
        incident=IncidentInput(
            title="Checkout crash with user alice@acme.io",
            description="password=RawInlinePassword123 ssn 123-45-6789",
            tenant_id=tenant_id,
            cluster=cluster,
        ),
        entities=[],
        evidence=[ev],
        hypotheses=[
            Hypothesis(
                id="oom",
                statement="Container OOMKilled",
                status="confirmed",
                supporting_evidence=[ev.id],
            )
        ],
        timeline=[],
        root_cause=RootCause(
            title="OOMKilled",
            summary="Container exceeded memory limit",
            hypothesis_id="oom",
            evidence_strength="strong",
            supporting_signals=1,
            contradicting_signals=0,
        ),
        remediation=[],
        created_at=datetime.now(timezone.utc),
    )


def _make_control_plane_app(
    *,
    llm_enabled: bool = False,
    encryption_key: str | None = None,
):
    app = FastAPI()
    key = encryption_key or Fernet.generate_key().decode("ascii")
    app.state.settings = Settings(
        llm_enabled=llm_enabled,
        control_plane_encryption_key=key,
    )
    app.state.repo = MemoryRepository()
    principal = SimpleNamespace(
        value=Principal(
            subject="admin-a",
            tenant_id="tenant-a",
            roles=frozenset({"admin", "investigator", "viewer"}),
            clusters=frozenset({"*"}),
        )
    )
    app.dependency_overrides[get_principal] = lambda: principal.value
    app.include_router(control_plane_router)
    app.include_router(incidents_router)
    return app, principal


def test_alembic_0004_tenant_llm_configs_offline_sql():
    upgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "0003_clusters_apikeys_notifications:0004_tenant_llm_configs", "--sql"],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "CREATE TABLE tenant_llm_configs" in upgrade.stdout
    assert "api_key_stored" in upgrade.stdout
    assert "redact_pii" in upgrade.stdout

    downgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "0004_tenant_llm_configs:0003_clusters_apikeys_notifications", "--sql"],
        cwd=BACKEND_DIR,
        capture_output=True,
        text=True,
        check=True,
    )
    assert "DROP TABLE tenant_llm_configs" in downgrade.stdout


def test_redactor_scrubs_secrets_and_pii_while_preserving_operational_signals():
    pem = "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAtestkeymaterial\n-----END RSA PRIVATE KEY-----"
    sample = (
        f"{pem}\n"
        "jwt=eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3OCJ9.sigpart1234567890\n"
        "Authorization: Bearer super_secret_bearer_token_98765\n"
        "aws=AKIAIOSFODNN7EXAMPLE\n"
        "gh=ghp_1234567890abcdefghijklmnopQRST\n"
        "tc=tc_live_abc1234567890XYZ\n"
        "rem=tc_rem_rem1234567890XYZ\n"
        "wh=whsec_webhooksecret123456\n"
        "openai=sk-proj1234567890abcdefghij\n"
        "slack=https://hooks.slack.com/services/T12345/B67890/secretpath\n"
        "db=postgresql://appuser:MyDbPass99!@db.prod.local:5432/orders\n"
        "inline password=TopSecretValue42\n"
        "email=sre.lead@example.com cpf=123.456.789-00 ssn=123-45-6789 card=4111 1111 1111 1111\n"
        "safe_pod=payments-api-6d9c7f8b4-x9k2p exit_code=137 ts=1700000000008 non_luhn=4111-1111-1111-1112"
    )
    stats = RedactionStats()
    scrubbed = redact_text(sample, stats=stats, redact_pii=True)

    for leaked in [
        "MIIEowIBAAKCAQEAtestkeymaterial",
        "sigpart1234567890",
        "super_secret_bearer_token_98765",
        "AKIAIOSFODNN7EXAMPLE",
        "ghp_1234567890abcdefghijklmnopQRST",
        "tc_live_abc1234567890XYZ",
        "tc_rem_rem1234567890XYZ",
        "whsec_webhooksecret123456",
        "sk-proj1234567890abcdefghij",
        "hooks.slack.com/services/T12345",
        "MyDbPass99!",
        "TopSecretValue42",
        "sre.lead@example.com",
        "123.456.789-00",
        "123-45-6789",
        "4111 1111 1111 1111",
    ]:
        assert leaked not in scrubbed, f"secret/PII leaked: {leaked}"

    assert "[REDACTED_PRIVATE_KEY]" in scrubbed
    assert "[REDACTED_JWT]" in scrubbed
    assert "[REDACTED_AWS_KEY]" in scrubbed
    assert "[REDACTED_GITHUB_TOKEN]" in scrubbed
    assert "[REDACTED_TRACECROFT_TOKEN]" in scrubbed
    assert "[REDACTED_API_KEY]" in scrubbed
    assert "[REDACTED_SLACK_WEBHOOK]" in scrubbed
    assert "postgresql://appuser:[REDACTED_PASSWORD]@db.prod.local:5432/orders" in scrubbed
    assert "[REDACTED_EMAIL]" in scrubbed
    assert "[REDACTED_CPF]" in scrubbed
    assert "[REDACTED_SSN]" in scrubbed
    assert "[REDACTED_CARD]" in scrubbed

    # Operational signals and non-card numbers must remain intact.
    assert "safe_pod=payments-api-6d9c7f8b4-x9k2p" in scrubbed
    assert "exit_code=137" in scrubbed
    assert "ts=1700000000008" in scrubbed
    assert "non_luhn=4111-1111-1111-1112" in scrubbed
    assert stats.total_redactions >= 14

    # When redact_pii=False, PII is retained while secrets are STILL scrubbed.
    no_pii_scrub = redact_text(
        "email=ops@acme.io token=tc_agt_AlwaysScrubThis123456",
        redact_pii=False,
    )
    assert "ops@acme.io" in no_pii_scrub
    assert "tc_agt_AlwaysScrubThis123456" not in no_pii_scrub

    # Sensitive dict keys are always scrubbed.
    nested = redact_for_llm({"Authorization": "anything", "db_password": "plain", "pod": "api-1"})
    assert nested["Authorization"] == "[REDACTED]"
    assert nested["db_password"] == "[REDACTED]"
    assert nested["pod"] == "api-1"


def test_zero_llm_mode_guarantees_zero_outbound_http_even_when_global_llm_enabled(monkeypatch):
    repo = MemoryRepository()
    asyncio.run(
        repo.upsert_tenant_llm_config(
            {
                "tenant_id": "tenant-zero",
                "mode": "disabled",
                "redact_pii": True,
                "max_hypotheses": 4,
                "updated_by": "admin",
            }
        )
    )
    settings = Settings(
        llm_enabled=True,
        llm_base_url="https://managed.example/v1",
        llm_model="gpt-4o-mini",
        agentic_model_planner_enabled=True,
    )

    class FailOnHttpClient:
        def __init__(self, *args, **kwargs):
            raise AssertionError("Zero-LLM tenant must never open an outbound HTTP client")

    monkeypatch.setattr(hypotheses_mod.httpx, "AsyncClient", FailOnHttpClient)
    monkeypatch.setattr(planning_mod.httpx, "AsyncClient", FailOnHttpClient)
    monkeypatch.setattr(copilot.httpx, "AsyncClient", FailOnHttpClient)

    result = _make_investigation_result(tenant_id="tenant-zero")

    hyp_gen = OpenAICompatibleHypothesisGenerator(settings, repo=repo)
    assert asyncio.run(hyp_gen.propose(result.incident, [], result.evidence, result.hypotheses)) == []

    advisor = OpenAICompatiblePlanningAdvisor(settings, repo=repo)
    task = SpecialistTask(
        id="t1",
        specialist="metrics",
        objective="Check pod memory",
        rationale="OOM signal",
        scope=SpecialistScope(namespace="prod"),
        max_queries=5,
    )
    assert asyncio.run(advisor.advise(result.incident, PlannerGraphContext(), [task])) is None

    ans = asyncio.run(copilot.answer_question("Summarize supporting evidence", result, settings, repo=repo))
    assert ans.mode == "deterministic"


def test_tenant_llm_api_byok_encryption_quota_and_cross_tenant_isolation():
    app, principal = _make_control_plane_app(llm_enabled=False)

    with TestClient(app) as client:
        # Default GET returns disabled / zero_llm_enforced=True
        res = client.get("/api/v1/tenants/me/llm")
        assert res.status_code == 200
        data = res.json()
        assert data["mode"] == "disabled"
        assert data["zero_llm_enforced"] is True
        assert data["has_api_key"] is False

        # Viewer cannot PUT
        principal.value = Principal(
            subject="viewer-a",
            tenant_id="tenant-a",
            roles=frozenset({"viewer"}),
            clusters=frozenset({"*"}),
        )
        assert client.put("/api/v1/tenants/me/llm", json={"mode": "disabled"}).status_code == 403

        # Admin configuring BYOK with invalid URL is rejected (422)
        principal.value = Principal(
            subject="admin-a",
            tenant_id="tenant-a",
            roles=frozenset({"admin", "viewer"}),
            clusters=frozenset({"*"}),
        )
        bad_url = client.put(
            "/api/v1/tenants/me/llm",
            json={
                "mode": "byok",
                "base_url": "file:///etc/passwd",
                "model": "llama-3.3",
                "api_key": "sk-secret-key-1234567890abcdef",
            },
        )
        assert bad_url.status_code == 422

        # Admin configures valid BYOK
        raw_secret = "sk-tenantA-byok-secret-1234567890"
        ok = client.put(
            "/api/v1/tenants/me/llm",
            json={
                "mode": "byok",
                "base_url": "https://llm.tenant-a.internal/v1/",
                "model": "llama-3.3-70b",
                "api_key": raw_secret,
                "redact_pii": True,
                "max_hypotheses": 3,
            },
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["mode"] == "byok"
        assert body["base_url"] == "https://llm.tenant-a.internal/v1"
        assert body["model"] == "llama-3.3-70b"
        assert body["has_api_key"] is True
        assert body["api_key_fingerprint"]
        assert body["zero_llm_enforced"] is False
        assert raw_secret not in json.dumps(body)

        # Stored secret in repository must be Fernet-encrypted, never plaintext
        stored = asyncio.run(app.state.repo.get_tenant_llm_config("tenant-a"))
        assert stored is not None
        assert stored["api_key_stored"].startswith("enc:v1:")
        assert raw_secret not in stored["api_key_stored"]

        # Partial BYOK update without api_key preserves encrypted key
        updated = client.put(
            "/api/v1/tenants/me/llm",
            json={
                "mode": "byok",
                "model": "qwen-2.5-72b",
                "redact_pii": True,
                "max_hypotheses": 5,
            },
        )
        assert updated.status_code == 200
        assert updated.json()["model"] == "qwen-2.5-72b"
        assert updated.json()["has_api_key"] is True
        stored_after = asyncio.run(app.state.repo.get_tenant_llm_config("tenant-a"))
        assert stored_after["api_key_stored"] == stored["api_key_stored"]

        # Audit trail logs config update without leaking api_key
        audits = asyncio.run(app.state.repo.list_audit(None, "tenant-a"))
        llm_audits = [a for a in audits if a.action == "tenant.llm_config_updated"]
        assert len(llm_audits) == 2
        assert raw_secret not in json.dumps([a.model_dump(mode="json") for a in llm_audits])

        # Cross-tenant isolation: tenant-b stays Zero-LLM
        principal.value = Principal(
            subject="admin-b",
            tenant_id="tenant-b",
            roles=frozenset({"admin", "viewer"}),
            clusters=frozenset({"*"}),
        )
        tb = client.get("/api/v1/tenants/me/llm")
        assert tb.status_code == 200
        assert tb.json()["mode"] == "disabled"
        assert tb.json()["zero_llm_enforced"] is True

        # Quota gate: tenant-b with llm_enabled_allowed=False cannot enable managed/byok
        asyncio.run(
            app.state.repo.upsert_tenant_quota(
                TenantQuota(
                    tenant_id="tenant-b",
                    plan="free",
                    llm_enabled_allowed=False,
                )
            )
        )
        denied = client.put(
            "/api/v1/tenants/me/llm",
            json={
                "mode": "byok",
                "base_url": "https://llm.tenant-b.internal/v1",
                "model": "gpt-4o-mini",
            },
        )
        assert denied.status_code == 403
        resolved_b = asyncio.run(
            resolve_tenant_llm(
                "tenant-b",
                settings=Settings(llm_enabled=True),
                repo=app.state.repo,
            )
        )
        assert resolved_b.enabled is False
        assert resolved_b.mode == "disabled"

        # Disabling tenant-a clears stored credentials
        principal.value = Principal(
            subject="admin-a",
            tenant_id="tenant-a",
            roles=frozenset({"admin", "viewer"}),
            clusters=frozenset({"*"}),
        )
        disabled = client.put("/api/v1/tenants/me/llm", json={"mode": "disabled"})
        assert disabled.status_code == 200
        assert disabled.json()["zero_llm_enforced"] is True
        assert disabled.json()["has_api_key"] is False
        stored_disabled = asyncio.run(app.state.repo.get_tenant_llm_config("tenant-a"))
        assert stored_disabled["api_key_stored"] is None


def test_byok_end_to_end_routing_redaction_and_usage_metering(monkeypatch):
    app, _ = _make_control_plane_app(llm_enabled=False)
    raw_byok_key = "sk-byok-routing-secret-9988776655"

    with TestClient(app) as client:
        res = client.put(
            "/api/v1/tenants/me/llm",
            json={
                "mode": "byok",
                "base_url": "https://byok.acme.internal/v1",
                "model": "acme-sre-70b",
                "api_key": raw_byok_key,
                "redact_pii": True,
                "max_hypotheses": 3,
            },
        )
        assert res.status_code == 200

    captured: list[dict] = []

    class FakeResponse:
        def __init__(self, body: dict):
            self._body = body

        def raise_for_status(self):
            return None

        def json(self):
            return self._body

    class CapturingAsyncClient:
        def __init__(self, *, base_url, headers, timeout):
            self.base_url = base_url
            self.headers = headers
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, path, json):
            captured.append(
                {
                    "base_url": self.base_url,
                    "headers": dict(self.headers),
                    "path": path,
                    "payload": json,
                }
            )
            system_msg = json["messages"][0]["content"]
            if "hypothesis generator" in system_msg:
                content = '{"hypotheses":[{"id":"mem-leak","statement":"Memory leak in worker","required_checks":["check RSS slope"]}]}'
            elif "investigation planner" in system_msg:
                content = '{"specialists":[{"kind":"metrics","reason":"inspect memory trend"}],"rationale":"check metrics first"}'
            else:
                content = '{"answer":"Memory pressure evidence ev-secret-1 shows container pressure.","insufficient_evidence":false,"evidence_ids":["ev-secret-1"]}'
            return FakeResponse({"choices": [{"message": {"content": content}}]})

    monkeypatch.setattr(hypotheses_mod.httpx, "AsyncClient", CapturingAsyncClient)
    monkeypatch.setattr(planning_mod.httpx, "AsyncClient", CapturingAsyncClient)
    monkeypatch.setattr(copilot.httpx, "AsyncClient", CapturingAsyncClient)

    result = _make_investigation_result(tenant_id="tenant-a", cluster="prod")
    app.state.repo._items[result.incident_id] = result

    # 1. Hypothesis generator
    hyp_gen = OpenAICompatibleHypothesisGenerator(app.state.settings, repo=app.state.repo)
    proposed = asyncio.run(hyp_gen.propose(result.incident, [], result.evidence, result.hypotheses))
    assert len(proposed) == 1
    assert proposed[0].status == "proposed"

    # 2. Planning advisor
    advisor = OpenAICompatiblePlanningAdvisor(app.state.settings, repo=app.state.repo)
    task = SpecialistTask(
        id="t1",
        specialist="metrics",
        objective="Check memory trend",
        rationale="OOM signal",
        scope=SpecialistScope(namespace="prod"),
        max_queries=5,
    )
    advice = asyncio.run(advisor.advise(result.incident, PlannerGraphContext(), [task]))
    assert advice is not None
    assert advice.requested_specialists == ["metrics"]

    # 3. Copilot via HTTP endpoint (verifies incidents.py passes repo)
    with TestClient(app) as client:
        cop_res = client.post(
            f"/api/v1/incidents/{result.incident_id}/copilot",
            json={"question": "Summarize supporting evidence"},
        )
        assert cop_res.status_code == 200
        assert cop_res.json()["mode"] == "model"
        assert cop_res.json()["evidence_ids"] == ["ev-secret-1"]

    assert len(captured) == 3
    forbidden_leaks = [
        "alice@acme.io",
        "123.456.789-00",
        "123-45-6789",
        "4111-1111-1111-1111",
        "SuperSecret99",
        "signaturetokenvalue123456",
        "tc_agt_SecretAgentToken1234567890",
        "should-never-leak-token",
        "rawpass",
        "AKIAIOSFODNN7EXAMPLE",
        "hooks.slack.com/services",
        "RawInlinePassword123",
    ]
    for call in captured:
        assert call["base_url"] == "https://byok.acme.internal/v1"
        assert call["headers"].get("Authorization") == f"Bearer {raw_byok_key}"
        assert call["payload"]["model"] == "acme-sre-70b"
        serialized = json.dumps(call["payload"])
        for secret in forbidden_leaks:
            assert secret not in serialized, f"Leaked {secret} to BYOK endpoint!"

    # Verify usage metering recorded llm.request for all 3 purposes with redactions > 0
    usage_events = [
        e for e in app.state.repo._usage_events
        if e.tenant_id == "tenant-a" and e.metric == "llm.request"
    ]
    purposes = {e.detail.get("purpose") for e in usage_events}
    assert purposes == {"hypotheses", "planning", "copilot"}
    assert all(e.detail.get("mode") == "byok" for e in usage_events)
    assert all(e.detail.get("redactions_applied", 0) > 0 for e in usage_events)
