from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.api.incidents import router as incidents_router
from app.auth import Principal, get_principal
from app.config import Settings
from app.core.integrity import compute_evidence_hash
from app.db.repository import MemoryRepository
from app.llm import copilot
from app.main import app as main_app
from app.remediation.main import app as remediator_app
from app.schemas import (
    Evidence,
    Hypothesis,
    IncidentInput,
    InvestigationResult,
    Remediation,
    RootCause,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
HELM_CHART_DIR = REPO_ROOT / "helm" / "ai-sre-rca"


def _sample_result() -> InvestigationResult:
    ev = Evidence(
        id="ev-1",
        source="metrics",
        category="oom",
        summary="Container killed with exit code 137",
        facts={"exit_code": 137},
        observed_at=datetime.now(timezone.utc),
    )
    ev = ev.model_copy(update={"integrity_sha256": compute_evidence_hash(ev)})
    return InvestigationResult(
        incident_id="inc-i18n-1",
        status="resolved",
        incident=IncidentInput(title="OOMKill", tenant_id="tenant-a", cluster="prod"),
        entities=[],
        evidence=[ev],
        hypotheses=[
            Hypothesis(
                id="oom",
                statement="Memory limit exceeded",
                status="confirmed",
                supporting_evidence=["ev-1"],
            )
        ],
        timeline=[],
        root_cause=RootCause(
            title="Container OOMKilled",
            summary="Pod exceeded memory limit",
            hypothesis_id="oom",
            evidence_strength="strong",
            supporting_signals=1,
            contradicting_signals=0,
        ),
        remediation=[
            Remediation(
                priority="P1",
                action="Increase memory limit",
                reason="Prevent repeated OOMKill restarts",
            )
        ],
        created_at=datetime.now(timezone.utc),
    )


def test_unified_tracecroft_branding_and_remediator_readyz():
    assert main_app.title == "Tracecroft AI"
    assert remediator_app.title == "Tracecroft AI Remediator"

    with TestClient(remediator_app) as client:
        res = client.get("/readyz")
        assert res.status_code == 200
        assert res.json()["status"] == "ready"


def test_copilot_deterministic_fallback_supports_en_default_and_pt_br():
    result = _sample_result()

    en_ans = copilot.deterministic_answer("What is the root cause?", result, locale="en")
    assert en_ans.answer.startswith("Deterministic engine verified causes:")
    assert "Primary:" in en_ans.answer
    assert en_ans.evidence_ids == ["ev-1"]

    pt_ans = copilot.deterministic_answer("Qual é a causa raiz?", result, locale="pt-BR")
    assert pt_ans.answer.startswith("Causas verificadas pelo motor determinístico:")
    assert "Principal:" in pt_ans.answer
    assert pt_ans.evidence_ids == ["ev-1"]

    app = FastAPI()
    app.state.settings = Settings(llm_enabled=False)
    app.state.repo = MemoryRepository()
    app.state.repo._items[result.incident_id] = result
    principal = SimpleNamespace(
        value=Principal(
            subject="sre",
            tenant_id="tenant-a",
            roles=frozenset({"viewer"}),
            clusters=frozenset({"prod"}),
        )
    )
    app.dependency_overrides[get_principal] = lambda: principal.value
    app.include_router(incidents_router)

    with TestClient(app) as client:
        r_en = client.post(
            f"/api/v1/incidents/{result.incident_id}/copilot",
            json={"question": "What are the next steps?", "locale": "en"},
        )
        assert r_en.status_code == 200
        assert "Recorded next steps (human approval required):" in r_en.json()["answer"]

        r_pt = client.post(
            f"/api/v1/incidents/{result.incident_id}/copilot",
            json={"question": "What are the next steps?"},
            headers={"Accept-Language": "pt-BR,pt;q=0.9"},
        )
        assert r_pt.status_code == 200
        assert "Próximos passos registrados (exigem aprovação humana):" in r_pt.json()["answer"]


def test_control_plane_helm_chart_hardening():
    helm_bin = shutil.which("helm") or str(Path.home() / ".local" / "bin" / "helm")
    if not Path(helm_bin).exists():
        pytest.skip("helm binary not available in test environment")

    # 1. Default values lint
    subprocess.run(
        [helm_bin, "lint", "--strict", str(HELM_CHART_DIR)],
        check=True,
        capture_output=True,
        text=True,
    )

    # 2. values-test.yaml lint
    subprocess.run(
        [
            helm_bin,
            "lint",
            "--strict",
            str(HELM_CHART_DIR),
            "-f",
            str(HELM_CHART_DIR / "values-test.yaml"),
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    # 3. Full production hardening template render
    rendered = subprocess.run(
        [
            helm_bin,
            "template",
            "tracecroft",
            str(HELM_CHART_DIR),
            "--set",
            "migrations.enabled=true",
            "--set",
            "incidentRetention.enabled=true",
            "--set",
            "ingress.enabled=true",
            "--set",
            "autoscaling.backend.enabled=true",
            "--set",
            "autoscaling.frontend.enabled=true",
            "--set",
            "podDisruptionBudget.enabled=true",
            "--set",
            "serviceMonitor.enabled=true",
            "--set",
            "remediator.enabled=true",
            "--set",
            "remediator.targetNamespaces={prod}",
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout

    assert "path: /readyz" in rendered
    assert "runAsNonRoot: true" in rendered
    assert "allowPrivilegeEscalation: false" in rendered
    assert "kind: HorizontalPodAutoscaler" in rendered
    assert "kind: PodDisruptionBudget" in rendered
    assert "kind: ServiceMonitor" in rendered
    assert "kind: Ingress" in rendered
    assert '"helm.sh/hook": pre-install,pre-upgrade' in rendered
    assert "alembic" in rendered
    assert "app.retention_worker" in rendered
    assert "REMEDIATOR_API_URL" in rendered
