from __future__ import annotations

import asyncio
import threading
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.auth import hash_token
from app.config import Settings
from app.db.repository import MemoryRepository
from app.main import app as investigator_app
from app.remediation.agent import RemediatorAgentDispatcher
from app.remediation.agent_gateway import (
    ApprovalAttestation,
    HybridScaleExecutor,
    RemediatorRpcRequest,
    sign_attestation,
)
from app.remediation.executor import (
    KubernetesScaleExecutor,
    RemediationDriftError,
    ScaleState,
)
from app.remediation.main import app as remediator_app
from app.remediation.service import GuardedRemediationService
from app.schemas import (
    ClusterPublic,
    Evidence,
    Hypothesis,
    HypothesisStatus,
    IncidentInput,
    InvestigationResult,
    RemediationPlanStatus,
    RootCause,
    ScaleDeploymentPlanRequest,
)


class _FakeLocalScaleExecutor:
    def __init__(self, replicas: int = 2, rv: str = "100"):
        self.replicas = replicas
        self.rv = rv
        self.calls: list[str] = []

    async def inspect_scale(self, cluster: str, namespace: str, deployment: str) -> ScaleState:
        self.calls.append(f"inspect:{cluster}/{namespace}/{deployment}")
        return ScaleState(replicas=self.replicas, resource_version=self.rv)

    async def dry_run_scale(self, cluster: str, namespace: str, deployment: str, desired_replicas: int, current: ScaleState):
        self.calls.append(f"dry_run:{desired_replicas}")
        return {
            "current_replicas": current.replicas,
            "desired_replicas": desired_replicas,
            "resource_version": current.resource_version,
            "dry_run": "All",
            "returned_replicas": desired_replicas,
        }

    async def execute_scale(
        self,
        cluster: str,
        namespace: str,
        deployment: str,
        desired_replicas: int,
        *,
        expected_replicas: int,
        expected_resource_version: str,
    ):
        if self.replicas != expected_replicas or self.rv != expected_resource_version:
            raise RemediationDriftError("target drifted before execute")
        prev_r, prev_rv = self.replicas, self.rv
        self.replicas = desired_replicas
        self.rv = str(int(self.rv) + 1)
        self.calls.append(f"execute:{prev_r}->{desired_replicas}")
        return {
            "previous_replicas": prev_r,
            "desired_replicas": desired_replicas,
            "previous_resource_version": prev_rv,
            "resource_version": self.rv,
            "returned_replicas": desired_replicas,
        }

    async def rollback_scale(
        self,
        cluster: str,
        namespace: str,
        deployment: str,
        previous_replicas: int,
        *,
        expected_replicas: int,
        expected_resource_version: str,
    ):
        if self.replicas != expected_replicas or self.rv != expected_resource_version:
            raise RemediationDriftError("target drifted before rollback")
        from_r, prev_rv = self.replicas, self.rv
        self.replicas = previous_replicas
        self.rv = str(int(self.rv) + 1)
        self.calls.append(f"rollback:{from_r}->{previous_replicas}")
        return {
            "from_replicas": from_r,
            "restored_replicas": previous_replicas,
            "previous_resource_version": prev_rv,
            "resource_version": self.rv,
            "returned_replicas": previous_replicas,
        }


def test_investigator_app_never_exposes_remediation_paths():
    paths = set(investigator_app.openapi()["paths"].keys())
    assert not any(p.startswith("/api/v1/remediation") for p in paths)


def test_remediator_agent_dispatcher_enforces_local_policy_four_eyes_ttl_and_signature():
    local = _FakeLocalScaleExecutor(replicas=2, rv="42")
    secret = "shared-attestation-secret"
    dispatcher = RemediatorAgentDispatcher(
        local,
        allowed_namespaces=frozenset({"payments"}),
        min_replicas=1,
        max_replicas=10,
        max_replica_delta=3,
        require_distinct_approver=True,
        signing_secret=secret,
    )

    # Disallowed method rejected
    bad_method = asyncio.run(
        dispatcher.dispatch(RemediatorRpcRequest(method="exec_shell", kwargs={"cluster": "c", "namespace": "payments", "deployment": "api"}))
    )
    assert bad_method.ok is False and bad_method.error_type == "MethodNotAllowed"

    # Namespace outside local allow-list rejected
    bad_ns = asyncio.run(
        dispatcher.dispatch(RemediatorRpcRequest(method="inspect_scale", kwargs={"cluster": "c", "namespace": "kube-system", "deployment": "coredns"}))
    )
    assert bad_ns.ok is False and bad_ns.error_type == "NamespacePolicyDenied"

    # Missing attestation on execute_scale rejected
    no_att = asyncio.run(
        dispatcher.dispatch(
            RemediatorRpcRequest(
                method="execute_scale",
                kwargs={
                    "cluster": "c", "namespace": "payments", "deployment": "api",
                    "desired_replicas": 4, "expected_replicas": 2, "expected_resource_version": "42",
                },
            )
        )
    )
    assert no_att.ok is False and no_att.error_type == "AttestationRejected"

    # Self-approval (four-eyes violation) rejected locally
    self_att = sign_attestation(
        ApprovalAttestation(
            plan_id="rem-1", tenant_id="default", cluster="c", namespace="payments", deployment="api",
            action="execute_scale", requested_by="alice", approved_by="alice",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        ),
        secret,
    )
    self_resp = asyncio.run(
        dispatcher.dispatch(
            RemediatorRpcRequest(
                method="execute_scale",
                kwargs={
                    "cluster": "c", "namespace": "payments", "deployment": "api",
                    "desired_replicas": 4, "expected_replicas": 2, "expected_resource_version": "42",
                },
                attestation=self_att,
            )
        )
    )
    assert self_resp.ok is False and "four-eyes" in (self_resp.error or "")

    # Expired TTL rejected locally
    expired_att = sign_attestation(
        ApprovalAttestation(
            plan_id="rem-2", tenant_id="default", cluster="c", namespace="payments", deployment="api",
            action="execute_scale", requested_by="alice", approved_by="bob",
            expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        ),
        secret,
    )
    exp_resp = asyncio.run(
        dispatcher.dispatch(
            RemediatorRpcRequest(
                method="execute_scale",
                kwargs={
                    "cluster": "c", "namespace": "payments", "deployment": "api",
                    "desired_replicas": 4, "expected_replicas": 2, "expected_resource_version": "42",
                },
                attestation=expired_att,
            )
        )
    )
    assert exp_resp.ok is False and "expired" in (exp_resp.error or "")

    # Forged signature rejected locally
    forged_att = ApprovalAttestation(
        plan_id="rem-3", tenant_id="default", cluster="c", namespace="payments", deployment="api",
        action="execute_scale", requested_by="alice", approved_by="bob",
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        signature="sha256=0000deadbeef",
    )
    forged_resp = asyncio.run(
        dispatcher.dispatch(
            RemediatorRpcRequest(
                method="execute_scale",
                kwargs={
                    "cluster": "c", "namespace": "payments", "deployment": "api",
                    "desired_replicas": 4, "expected_replicas": 2, "expected_resource_version": "42",
                },
                attestation=forged_att,
            )
        )
    )
    assert forged_resp.ok is False and "signature" in (forged_resp.error or "")

    # Replica delta exceeding local max_replica_delta rejected
    valid_att = sign_attestation(
        ApprovalAttestation(
            plan_id="rem-4", tenant_id="default", cluster="c", namespace="payments", deployment="api",
            action="execute_scale", requested_by="alice", approved_by="bob",
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=15),
        ),
        secret,
    )
    delta_resp = asyncio.run(
        dispatcher.dispatch(
            RemediatorRpcRequest(
                method="execute_scale",
                kwargs={
                    "cluster": "c", "namespace": "payments", "deployment": "api",
                    "desired_replicas": 8, "expected_replicas": 2, "expected_resource_version": "42",
                },
                attestation=valid_att,
            )
        )
    )
    assert delta_resp.ok is False and delta_resp.error_type == "ReplicaPolicyDenied"

    # Drift error propagates exact error_type
    drift_resp = asyncio.run(
        dispatcher.dispatch(
            RemediatorRpcRequest(
                method="execute_scale",
                kwargs={
                    "cluster": "c", "namespace": "payments", "deployment": "api",
                    "desired_replicas": 4, "expected_replicas": 2, "expected_resource_version": "999",
                },
                attestation=valid_att,
            )
        )
    )
    assert drift_resp.ok is False and drift_resp.error_type == "RemediationDriftError"


def test_outbound_remediator_agent_end_to_end_four_eyes_lifecycle():
    repo = MemoryRepository()
    now = datetime.now(timezone.utc)
    cluster = ClusterPublic(
        id="cls-rem-1",
        tenant_id="default",
        name="prod-scale",
        mode="agent",
        created_at=now,
        updated_at=now,
    )
    asyncio.run(repo.create_cluster(cluster))

    inv_raw = "tc_agt_readonly_token_12345"
    rem_raw = "tc_rem_optin_token_98765"
    asyncio.run(
        repo.create_cluster_token({
            "id": "ctok-inv", "cluster_id": cluster.id, "tenant_id": "default", "role": "investigator",
            "token_prefix": inv_raw[:14], "token_hash": hash_token(inv_raw),
            "expires_at": None, "revoked_at": None, "last_used_at": None, "created_by": "admin", "created_at": now,
        })
    )
    asyncio.run(
        repo.create_cluster_token({
            "id": "ctok-rem", "cluster_id": cluster.id, "tenant_id": "default", "role": "remediator",
            "token_prefix": rem_raw[:14], "token_hash": hash_token(rem_raw),
            "expires_at": None, "revoked_at": None, "last_used_at": None, "created_by": "admin", "created_at": now,
        })
    )

    from app.auth import AuthManager
    from app.core.integrity import compute_evidence_hash
    from app.schemas import Entity

    secret = "e2e-signing-secret"
    cfg = Settings(
        remediation_enabled=True,
        auth_enabled=True,
        remediation_allowed_namespaces="payments",
        remediation_scale_hypothesis_allowlist="hpa-max-replicas",
        remediation_signing_secret=secret,
        remediation_require_distinct_approver=True,
    )
    orig_repo = remediator_app.state.repo
    orig_settings = remediator_app.state.settings
    orig_auth = remediator_app.state.auth
    orig_service = remediator_app.state.remediation_service
    remediator_app.state.repo = repo
    remediator_app.state.settings = cfg
    remediator_app.state.auth = AuthManager(cfg)

    hybrid_exec = HybridScaleExecutor(
        KubernetesScaleExecutor(cfg),
        remediator_app.state.remediator_hub,
        cfg,
    )
    service = GuardedRemediationService(repo, hybrid_exec, cfg)
    remediator_app.state.remediation_service = service

    ev = Evidence(
        id="ev-1",
        source="kubernetes",
        category="autoscaling",
        summary="HPA at maxReplicas",
        strength="strong",
    )
    ev = ev.model_copy(update={"integrity_sha256": compute_evidence_hash(ev)})

    incident = InvestigationResult(
        incident_id="inc-scale-01",
        status="resolved",
        incident=IncidentInput(
            title="HPA maxed on payments/checkout",
            tenant_id="default",
            cluster="prod-scale",
            namespace="payments",
            alert_name="HPAMaxed",
        ),
        entities=[
            Entity(
                id="dep-checkout",
                kind="Deployment",
                name="checkout",
                namespace="payments",
            )
        ],
        evidence=[ev],
        hypotheses=[
            Hypothesis(
                id="hpa-max-replicas",
                statement="Deployment saturated at HPA maxReplicas",
                status=HypothesisStatus.CONFIRMED,
                origin="playbook",
                score=0.95,
                rationale="Verified HPA saturation",
                supporting_evidence=["ev-1"],
            )
        ],
        timeline=[],
        root_cause=RootCause(
            hypothesis_id="hpa-max-replicas",
            title="HPA saturated",
            summary="Confirmed HPA saturation",
            evidence_strength="strong",
            supporting_signals=1,
            contradicting_signals=0,
        ),
        remediation=[],
        created_at=now,
    )

    asyncio.run(repo.save(incident))

    # Issue two distinct API keys to test real HTTP four-eyes approval end-to-end
    req_key = "tc_live_req_alice_remediation_key_01"
    app_key = "tc_live_app_bob_remediation_key_02"
    asyncio.run(
        repo.create_api_key({
            "id": "key-alice", "tenant_id": "default", "name": "Alice investigator",
            "key_prefix": req_key[:14], "key_hash": hash_token(req_key),
            "roles": ["investigator"], "allowed_clusters": ["prod-scale"],
            "expires_at": None, "revoked_at": None, "last_used_at": None, "created_by": "seed", "created_at": now,
        })
    )
    asyncio.run(
        repo.create_api_key({
            "id": "key-bob", "tenant_id": "default", "name": "Bob remediator",
            "key_prefix": app_key[:14], "key_hash": hash_token(app_key),
            "roles": ["remediator"], "allowed_clusters": ["prod-scale"],
            "expires_at": None, "revoked_at": None, "last_used_at": None, "created_by": "seed", "created_at": now,
        })
    )

    local_fake = _FakeLocalScaleExecutor(replicas=2, rv="100")
    dispatcher = RemediatorAgentDispatcher(
        local_fake,
        allowed_namespaces=frozenset({"payments"}),
        signing_secret=secret,
    )

    try:
        with TestClient(remediator_app) as client:
            # Read-only investigator token must be rejected on remediator channel
            try:
                with client.websocket_connect(
                    "/api/v1/remediation/agent/connect",
                    headers={"Authorization": f"Bearer {inv_raw}"},
                ):
                    assert False, "investigator token must be rejected on remediator WS"
            except Exception:
                pass

            # Connect opt-in remediator agent and drive full HTTP lifecycle over live WebSocket
            with client.websocket_connect(
                "/api/v1/remediation/agent/connect",
                headers={"Authorization": f"Bearer {rem_raw}"},
            ) as ws:
                ws.send_json({"type": "hello", "agent_version": "0.8.0-rc.3"})
                assert ws.receive_json()["role"] == "remediator"
                assert remediator_app.state.remediator_hub.is_connected("default", "prod-scale")

                results: dict[str, object] = {}

                def run_lifecycle():
                    alice_h = {"Authorization": f"Bearer {req_key}"}
                    bob_h = {"Authorization": f"Bearer {app_key}"}
                    created = client.post(
                        "/api/v1/remediation/plans",
                        headers=alice_h,
                        json={
                            "incident_id": "inc-scale-01",
                            "namespace": "payments",
                            "deployment": "checkout",
                            "desired_replicas": 4,
                            "rationale": "HPA saturation verified by ev-1",
                        },
                    )
                    results["created_status"] = created.status_code
                    plan = created.json()
                    results["plan"] = plan
                    plan_id = plan["id"]

                    approved = client.post(
                        f"/api/v1/remediation/plans/{plan_id}/approve",
                        headers=bob_h,
                        json={"note": "LGTM"},
                    )
                    results["approved_status"] = approved.status_code

                    executed = client.post(
                        f"/api/v1/remediation/plans/{plan_id}/execute",
                        headers=bob_h,
                    )
                    results["executed_status"] = executed.status_code
                    results["executed"] = executed.json()

                    rolled = client.post(
                        f"/api/v1/remediation/plans/{plan_id}/rollback",
                        headers=bob_h,
                        json={"note": "Restore"},
                    )
                    results["rolled_status"] = rolled.status_code
                    results["rolled"] = rolled.json()

                worker = threading.Thread(target=run_lifecycle)
                worker.start()

                # Expect exactly 4 RPCs: inspect_scale, dry_run_scale, execute_scale, rollback_scale
                seen_methods: list[str] = []
                for _ in range(4):
                    raw_req = ws.receive_json()
                    rpc = RemediatorRpcRequest.model_validate(raw_req)
                    seen_methods.append(rpc.method)
                    resp = asyncio.run(dispatcher.dispatch(rpc))
                    ws.send_json(resp.model_dump(mode="json"))

                worker.join(timeout=5.0)
                assert seen_methods == ["inspect_scale", "dry_run_scale", "execute_scale", "rollback_scale"]
                assert results["created_status"] == 200
                assert results["approved_status"] == 200
                assert results["executed_status"] == 200
                assert results["rolled_status"] == 200
                assert results["plan"]["status"] == RemediationPlanStatus.AWAITING_APPROVAL.value
                assert results["executed"]["status"] == RemediationPlanStatus.EXECUTED.value
                assert results["rolled"]["status"] == RemediationPlanStatus.ROLLED_BACK.value
                assert local_fake.replicas == 2
                assert local_fake.calls == [
                    "inspect:prod-scale/payments/checkout",
                    "dry_run:4",
                    "execute:2->4",
                    "rollback:4->2",
                ]
    finally:
        remediator_app.state.repo = orig_repo
        remediator_app.state.settings = orig_settings
        remediator_app.state.auth = orig_auth
        remediator_app.state.remediation_service = orig_service
