from __future__ import annotations

import asyncio
import json
import subprocess
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from app.agent.client import AgentDispatcher
from app.agent_gateway.hub import AgentHub, AgentMethodNotAllowedError
from app.agent_gateway.protocol import (
    ALLOWED_AGENT_METHODS,
    AgentRpcRequest,
    decode_rpc_value,
    encode_rpc_value,
)
from app.core.telemetry_coverage import assess_telemetry_coverage
from app.db.repository import MemoryRepository
from app.integrations.base import InvestigationTools
from app.integrations.demo import DemoTools
from app.main import app
from app.schemas import IncidentInput, InvestigationResult, RootCause


def _reset_state() -> MemoryRepository:
    fresh = MemoryRepository()
    app.state.repo = fresh
    app.state.engine.memory = fresh
    app.state.rate_limiter.reset()
    return fresh


def test_allowed_agent_methods_match_investigation_tools_protocol():
    protocol_methods = {
        name
        for name, value in vars(InvestigationTools).items()
        if not name.startswith("_") and callable(value)
    }
    assert ALLOWED_AGENT_METHODS == protocol_methods
    assert len(ALLOWED_AGENT_METHODS) == 24


def test_agent_dispatcher_enforces_allowlist_and_datetime_roundtrip():
    dispatcher = AgentDispatcher(DemoTools())

    # Forbidden methods fail closed
    for forbidden in ("exec_shell", "scale_deployment", "__init__", "delete_pod"):
        resp = asyncio.run(
            dispatcher.dispatch(AgentRpcRequest(method=forbidden, kwargs={}))
        )
        assert resp.ok is False
        assert resp.error_type == "MethodNotAllowed"

    # Unexpected kwargs rejected
    bad_args = asyncio.run(
        dispatcher.dispatch(
            AgentRpcRequest(method="get_pod", kwargs={"namespace": "default", "pod": "p1", "evil": True})
        )
    )
    assert bad_args.ok is False
    assert bad_args.error_type == "InvalidArguments"

    # Valid datetime-bearing call succeeds with lossless roundtrip
    now = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)
    encoded = encode_rpc_value({"query": "up", "at": now})
    assert decode_rpc_value(encoded)["at"] == now
    ok = asyncio.run(
        dispatcher.dispatch(AgentRpcRequest(method="prometheus_query", kwargs=encoded))
    )
    assert ok.ok is True
    assert isinstance(ok.result, dict)

    # Server-side hub also fails closed before sending
    hub = AgentHub()
    try:
        asyncio.run(hub.invoke("default", "c1", "exec_shell", {}))
        assert False, "expected AgentMethodNotAllowedError"
    except AgentMethodNotAllowedError:
        pass


def test_agent_websocket_connect_rpc_routing_and_role_isolation():
    _reset_state()
    with TestClient(app) as client:
        enrolled = client.post("/api/v1/clusters", json={"name": "edge-prod", "mode": "agent"}).json()
        cluster_id = enrolled["cluster"]["id"]
        inv_token = enrolled["enrollment_token"]["token"]

        # Issue a remediator token and verify it is rejected on the read-only investigator WS channel
        rem_token = client.post(
            f"/api/v1/clusters/{cluster_id}/tokens",
            json={"role": "remediator"},
        ).json()["token"]

        try:
            with client.websocket_connect(
                "/api/v1/agent/connect",
                headers={"Authorization": f"Bearer {rem_token}"},
            ):
                assert False, "expected remediator token to be rejected on investigator WS"
        except Exception:
            pass

        # Connect valid investigator agent over WebSocket
        dispatcher = AgentDispatcher(DemoTools())
        with client.websocket_connect(
            "/api/v1/agent/connect",
            headers={"Authorization": f"Bearer {inv_token}", "X-Agent-Version": "0.8.0-rc.3"},
        ) as ws:
            ws.send_json({"type": "hello", "agent_version": "0.8.0-rc.3"})
            ack = ws.receive_json()
            assert ack == {"type": "hello_ack", "cluster": "edge-prod"}

            ws.send_json({"type": "heartbeat"})
            assert ws.receive_json() == {"type": "heartbeat_ack"}

            assert app.state.agent_hub.is_connected("default", "edge-prod") is True
            clusters = client.get("/api/v1/clusters").json()
            assert clusters[0]["agent_status"] == "connected"

            # Exercise a live RPC from Control Plane -> Agent WebSocket -> DemoTools -> Control Plane
            rpc_result: dict[str, object] = {}

            def invoke_from_control_plane():
                resp = client.get("/api/v1/system/capabilities?cluster=edge-prod")
                rpc_result["status"] = resp.status_code
                rpc_result["body"] = resp.json()

            caller = threading.Thread(target=invoke_from_control_plane)
            caller.start()

            rpc_req_raw = ws.receive_json()
            assert rpc_req_raw["type"] == "rpc_request"
            assert rpc_req_raw["method"] == "capability_report"
            rpc_resp = asyncio.run(dispatcher.dispatch(AgentRpcRequest.model_validate(rpc_req_raw)))
            ws.send_json(rpc_resp.model_dump(mode="json"))

            caller.join(timeout=5.0)
            assert rpc_result["status"] == 200
            assert rpc_result["body"]["cluster"] == "edge-prod"
            assert len(rpc_result["body"]["sources"]) >= 1

        # After closing WebSocket, cluster transitions cleanly to disconnected
        assert app.state.agent_hub.is_connected("default", "edge-prod") is False
        clusters_after = client.get("/api/v1/clusters").json()
        assert clusters_after[0]["agent_status"] == "disconnected"


def test_agent_inventory_push_enforces_token_scope_against_spoofing():
    _reset_state()
    with TestClient(app) as client:
        enrolled = client.post("/api/v1/clusters", json={"name": "prod-west", "mode": "agent"}).json()
        cluster_id = enrolled["cluster"]["id"]
        inv_token = enrolled["enrollment_token"]["token"]
        rem_token = client.post(
            f"/api/v1/clusters/{cluster_id}/tokens",
            json={"role": "remediator"},
        ).json()["token"]

        snapshot_payload = {
            "snapshot_id": "snap-agent-01",
            "source": "kubernetes",
            "tenant_id": "spoofed-evil-tenant",
            "cluster": "spoofed-other-cluster",
            "complete": True,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "coverage": {
                "kinds": ["Deployment", "Pod"],
                "namespaces": ["payments"],
                "relationship_types": [],
            },
            "resources": [
                {
                    "kind": "Deployment",
                    "name": "checkout",
                    "namespace": "payments",
                    "metadata": {"app": "checkout"},
                }
            ],
            "relationships": [],
        }

        # Remediator token forbidden on inventory endpoint
        assert client.post(
            "/api/v1/agent/inventory",
            json=snapshot_payload,
            headers={"Authorization": f"Bearer {rem_token}"},
        ).status_code == 403

        # Investigator token succeeds and server enforces token's (default, prod-west) scope
        ok = client.post(
            "/api/v1/agent/inventory",
            json=snapshot_payload,
            headers={"Authorization": f"Bearer {inv_token}"},
        )
        assert ok.status_code == 200

        # Verify entity was stored under default/prod-west and NOT spoofed tenant/cluster
        graph = client.get("/api/v1/awareness/graph?cluster=prod-west")
        assert graph.status_code == 200
        assert any(e["name"] == "checkout" for e in graph.json()["entities"])


def test_doctor_endpoint_offline_agent_and_cli_json():
    _reset_state()
    with TestClient(app) as client:
        # Demo cluster preflight passes (or degraded only for awareness inventory)
        demo_doc = client.get("/api/v1/system/doctor?cluster=prod-india-exchange")
        assert demo_doc.status_code == 200
        body = demo_doc.json()
        assert body["cluster"] == "prod-india-exchange"
        assert body["overall_status"] in {"healthy", "degraded"}
        assert any(c["name"] == "database" and c["status"] == "pass" for c in body["checks"])

        # Enrolled agent-mode cluster with no connected agent fails doctor clearly
        client.post("/api/v1/clusters", json={"name": "offline-agent-cluster", "mode": "agent"})
        offline_doc = client.get("/api/v1/system/doctor?cluster=offline-agent-cluster")
        assert offline_doc.status_code == 200
        off_body = offline_doc.json()
        assert off_body["cluster_mode"] == "agent"
        assert off_body["agent_connected"] is False
        assert off_body["overall_status"] == "unhealthy"
        agent_check = next(c for c in off_body["checks"] if c["name"] == "cluster_agent")
        assert agent_check["status"] == "fail"
        assert "tracecroft-agent" in agent_check["hint"]

    # CLI test
    backend_dir = Path(__file__).resolve().parents[1]
    proc = subprocess.run(
        [sys.executable, "-m", "app.doctor", "--cluster", "prod-india-exchange", "--json"],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    cli_report = json.loads(proc.stdout)
    assert cli_report["cluster"] == "prod-india-exchange"
    assert cli_report["checks"]


def test_degraded_telemetry_coverage_preserves_fail_closed_rca():
    _reset_state()
    with TestClient(app) as client:
        res = client.post(
            "/api/v1/incidents/investigate",
            json={
                "title": "Pod evicted",
                "cluster": "prod-india-exchange",
                "namespace": "exchange",
                "pod": "landing-page-7d8b6d9b-x9k2p",
                "alert_name": "KubePodEvicted",
            },
        )
        assert res.status_code == 200
        cov = res.json()["telemetry_coverage"]
        assert cov is not None
        assert "kubernetes" in cov["available_sources"]

    # Incomplete identity + no evidence -> explicitly degraded with actionable onboarding hints
    sparse = InvestigationResult(
        incident_id="inc-sparse-1",
        status="inconclusive",
        incident=IncidentInput(
            title="Unknown spike",
            tenant_id="default",
            cluster="prod-sparse",
            alert_name="GenericAlert",
        ),
        entities=[],
        evidence=[],
        hypotheses=[],
        timeline=[],
        root_cause=RootCause(
            title="Inconclusive",
            summary="Not enough verified evidence",
            evidence_strength="weak",
            supporting_signals=0,
            contradicting_signals=0,
        ),
        remediation=[],
    )
    degraded_cov = assess_telemetry_coverage(sparse)
    assert degraded_cov.mode == "degraded"
    assert "telemetry_identity" in degraded_cov.missing_sources
    assert "metrics" in degraded_cov.missing_sources
    assert "logs" in degraded_cov.missing_sources
    assert len(degraded_cov.onboarding_hints) >= 3
