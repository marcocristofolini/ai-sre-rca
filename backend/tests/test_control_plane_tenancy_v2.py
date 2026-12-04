from __future__ import annotations

import asyncio
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import jwt
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.auth import AuthManager, hash_token
from app.config import Settings
from app.db.repository import MemoryRepository
from app.main import app
from app.notifications import NotificationManager
from app.schemas import IncidentInput, InvestigationResult, RootCause, TenantMember, TenantQuota


def _reset_repo() -> MemoryRepository:
    fresh = MemoryRepository()
    app.state.repo = fresh
    app.state.engine.memory = fresh
    app.state.rate_limiter.reset()
    return fresh


def test_alembic_0003_offline_sql_upgrade_and_downgrade():
    backend_dir = Path(__file__).resolve().parents[1]
    upgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head", "--sql"],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert upgrade.returncode == 0, upgrade.stderr
    for table in ("clusters", "cluster_tokens", "api_keys", "notification_routes"):
        assert f"CREATE TABLE {table}" in upgrade.stdout

    downgrade = subprocess.run(
        [sys.executable, "-m", "alembic", "downgrade", "0003_clusters_apikeys_notifications:0002_control_plane_core", "--sql"],
        cwd=backend_dir,
        capture_output=True,
        text=True,
        check=False,
    )
    assert downgrade.returncode == 0, downgrade.stderr
    assert "DROP TABLE notification_routes" in downgrade.stdout
    assert "DROP TABLE clusters" in downgrade.stdout


def test_tenant_profile_and_member_rbac_crud():
    _reset_repo()
    with TestClient(app) as client:
        me = client.get("/api/v1/tenants/me")
        assert me.status_code == 200
        assert me.json()["id"] == "default"

        updated = client.put("/api/v1/tenants/me", json={"name": "Acme Corp SRE"})
        assert updated.status_code == 200
        assert updated.json()["name"] == "Acme Corp SRE"

        # Unknown role rejected
        bad = client.post(
            "/api/v1/tenants/me/members",
            json={"subject": "alice", "roles": ["super_hacker"]},
        )
        assert bad.status_code == 422

        added = client.post(
            "/api/v1/tenants/me/members",
            json={
                "subject": "alice",
                "email": "alice@acme.io",
                "roles": ["investigator"],
                "allowed_clusters": ["prod-us"],
            },
        )
        assert added.status_code == 200
        assert added.json()["roles"] == ["investigator"]

        listed = client.get("/api/v1/tenants/me/members")
        assert listed.status_code == 200
        assert len(listed.json()) == 1

        assert client.delete("/api/v1/tenants/me/members/alice").status_code == 204
        assert client.delete("/api/v1/tenants/me/members/alice").status_code == 404


def test_cluster_enrollment_quotas_and_separated_agent_remediator_tokens():
    repo = _reset_repo()
    orig_quota = app.state.settings.quota_enforcement_enabled
    try:
        asyncio.run(
            repo.upsert_tenant_quota(
                TenantQuota(tenant_id="default", plan_tier="starter", max_clusters=1)
            )
        )
        app.state.settings.quota_enforcement_enabled = True
        with TestClient(app) as client:
            created = client.post(
                "/api/v1/clusters",
                json={"name": "prod-us-east-1", "mode": "agent", "telemetry_config": {"metrics_backend": "prometheus"}},
            )
            assert created.status_code == 201
            body = created.json()
            cluster_id = body["cluster"]["id"]
            assert body["cluster"]["agent_status"] == "pending"
            inv_tok = body["enrollment_token"]
            assert inv_tok["role"] == "investigator"
            assert inv_tok["token"].startswith("tc_agt_")
            assert "tracecroft-agent" in inv_tok["helm_install_command"]

            # Quota exceeded for second cluster -> 429
            over_quota = client.post("/api/v1/clusters", json={"name": "prod-eu-west-1"})
            assert over_quota.status_code == 429

            app.state.settings.quota_enforcement_enabled = False
            # Duplicate cluster name -> 409
            dup = client.post("/api/v1/clusters", json={"name": "prod-us-east-1"})
            assert dup.status_code == 409

            # Issue distinct opt-in remediator token
            rem_resp = client.post(
                f"/api/v1/clusters/{cluster_id}/tokens",
                json={"role": "remediator", "expires_in_days": 30},
            )
            assert rem_resp.status_code == 201
            rem_tok = rem_resp.json()
            assert rem_tok["role"] == "remediator"
            assert rem_tok["token"].startswith("tc_rem_")
            assert "tracecroft-remediator-agent" in rem_tok["helm_install_command"]

            # Listing never leaks plaintext tokens
            listed = client.get(f"/api/v1/clusters/{cluster_id}/tokens")
            assert listed.status_code == 200
            assert len(listed.json()) == 2
            assert all("token" not in item for item in listed.json())

            # Revoke token
            assert client.delete(f"/api/v1/clusters/{cluster_id}/tokens/{rem_tok['id']}").status_code == 204
            listed_after = client.get(f"/api/v1/clusters/{cluster_id}/tokens").json()
            revoked_item = next(t for t in listed_after if t["id"] == rem_tok["id"])
            assert revoked_item["revoked_at"] is not None

            # Delete cluster
            assert client.delete(f"/api/v1/clusters/{cluster_id}").status_code == 204
            assert client.get("/api/v1/clusters").json() == []
    finally:
        app.state.settings.quota_enforcement_enabled = orig_quota


def test_scoped_tenant_api_key_auth_isolation_and_revocation():
    repo = _reset_repo()
    with TestClient(app) as client:
        # Create two clusters in default tenant
        c_a = client.post("/api/v1/clusters", json={"name": "prod-a"}).json()["cluster"]
        c_b = client.post("/api/v1/clusters", json={"name": "prod-b"}).json()["cluster"]
        assert c_a["name"] == "prod-a" and c_b["name"] == "prod-b"

        # Create viewer API key scoped ONLY to prod-a
        key_resp = client.post(
            "/api/v1/api-keys",
            json={
                "name": "CI reader",
                "roles": ["viewer"],
                "allowed_clusters": ["prod-a"],
                "expires_in_days": 30,
            },
        )
        assert key_resp.status_code == 201
        key_data = key_resp.json()
        raw_key = key_data["api_key"]
        assert raw_key.startswith("tc_live_")

        # API key listing never leaks plaintext key
        listed_keys = client.get("/api/v1/api-keys").json()
        assert len(listed_keys) == 1 and "api_key" not in listed_keys[0]

        headers = {"Authorization": f"Bearer {raw_key}"}
        me = client.get("/api/v1/system/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["subject"] == f"apikey:{key_data['id']}"
        assert me.json()["roles"] == ["viewer"]
        assert me.json()["clusters"] == ["prod-a"]

        # Filtered cluster list only exposes prod-a
        visible = client.get("/api/v1/clusters", headers=headers)
        assert visible.status_code == 200
        assert [item["name"] for item in visible.json()] == ["prod-a"]

        # Admin operation rejected with 403
        assert client.post("/api/v1/clusters", json={"name": "prod-c"}, headers=headers).status_code == 403

        # Revoke key -> subsequent call rejected with 401
        assert client.delete(f"/api/v1/api-keys/{key_data['id']}").status_code == 204
        assert client.get("/api/v1/system/me", headers=headers).status_code == 401

        # Expired key rejected with 401
        expired_raw = "tc_live_expired_test_token_12345"
        asyncio.run(
            repo.create_api_key({
                "id": "key-expired",
                "tenant_id": "default",
                "name": "Expired",
                "key_prefix": expired_raw[:14],
                "key_hash": hash_token(expired_raw),
                "roles": ["viewer"],
                "allowed_clusters": ["*"],
                "expires_at": datetime.now(timezone.utc) - timedelta(minutes=5),
                "revoked_at": None,
                "last_used_at": None,
                "created_by": "admin",
                "created_at": datetime.now(timezone.utc) - timedelta(days=1),
            })
        )
        assert client.get("/api/v1/system/me", headers={"Authorization": f"Bearer {expired_raw}"}).status_code == 401


def test_oidc_discovery_and_db_membership_enforcement():
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()
    now = datetime.now(timezone.utc)
    token = jwt.encode(
        {
            "sub": "user-42",
            "iss": "https://idp.example.com",
            "aud": "tracecroft-api",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
            "tenant": "acme",
            "roles": ["viewer"],
            "clusters": ["staging"],
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "k1"},
    )

    cfg = Settings(
        auth_enabled=True,
        oidc_issuer="https://idp.example.com",
        oidc_audience="tracecroft-api",
        oidc_jwks_url=None,
        tenant_membership_strict=True,
    )
    manager = AuthManager(cfg)
    repo = MemoryRepository()

    discovery_response = MagicMock()
    discovery_response.raise_for_status.return_value = None
    discovery_response.json.return_value = {"jwks_uri": "https://idp.example.com/.well-known/jwks.json"}

    mock_http = AsyncMock()
    mock_http.__aenter__.return_value.get.return_value = discovery_response

    signing_key = MagicMock()
    signing_key.key = public_key

    with patch("app.auth.httpx.AsyncClient", return_value=mock_http), patch(
        "app.auth.jwt.PyJWKClient"
    ) as mock_jwk_cls:
        mock_jwk_cls.return_value.get_signing_key_from_jwt.return_value = signing_key

        # Strict mode rejects user not in tenant_memberships
        try:
            asyncio.run(manager.authenticate(token, repo=repo))
            assert False, "expected 403 for missing tenant membership"
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 403

        # Add DB membership overriding roles/clusters
        asyncio.run(
            repo.upsert_tenant_member(
                TenantMember(
                    tenant_id="acme",
                    subject="user-42",
                    email="u42@acme.io",
                    roles=["admin"],
                    allowed_clusters=["prod-acme"],
                )
            )
        )
        principal = asyncio.run(manager.authenticate(token, repo=repo))
        assert principal.tenant_id == "acme"
        assert principal.roles == frozenset({"admin"})
        assert principal.clusters == frozenset({"prod-acme"})
        # Discovery was cached (only 1 HTTP call across both authenticate calls)
        assert mock_http.__aenter__.return_value.get.call_count == 1


def test_per_tenant_notification_routes_and_deep_link():
    _reset_repo()
    orig_key = app.state.settings.control_plane_encryption_key
    try:
        app.state.settings.control_plane_encryption_key = "notif-test-key"
        with TestClient(app) as client:
            created = client.post(
                "/api/v1/notifications/routes",
                json={
                    "name": "Prod Slack",
                    "channel": "slack",
                    "cluster_pattern": "prod-*",
                    "min_severity": "error",
                    "target": "https://hooks.slack.com/services/T00/B00/SECRET",
                },
            )
            assert created.status_code == 201
            route_pub = created.json()
            assert "target" not in route_pub
            assert len(route_pub["target_fingerprint"]) == 12

            listed = client.get("/api/v1/notifications/routes").json()
            assert len(listed) == 1

            routes = asyncio.run(app.state.repo.list_notification_routes("default", enabled_only=True))
            mgr = NotificationManager(
                Settings(
                    control_plane_encryption_key="notif-test-key",
                    public_ui_url="https://app.tracecroft.ai",
                )
            )
            result = InvestigationResult(
                incident_id="inc-notify-1",
                status="resolved",
                incident=IncidentInput(
                    title="Orders outage",
                    tenant_id="default",
                    cluster="prod-us",
                    severity="critical",
                    alert_name="High5xx",
                ),
                root_cause=RootCause(
                    title="DB exhaustion",
                    summary="Postgres pool saturated",
                    evidence_strength="strong",
                    supporting_signals=2,
                    contradicting_signals=0,
                ),
                entities=[],
                evidence=[],
                hypotheses=[],
                timeline=[],
                remediation=[],
            )
            slack_body = mgr.slack_payload(result)
            assert "https://app.tracecroft.ai/incidents/inc-notify-1" in str(slack_body)

            post_resp = MagicMock()
            post_resp.raise_for_status.return_value = None
            mock_client = AsyncMock()
            mock_client.__aenter__.return_value.post.return_value = post_resp
            with patch("app.notifications.httpx.AsyncClient", return_value=mock_client):
                outcomes = asyncio.run(mgr.send_incident(result, routes=routes))
            assert len(outcomes) == 1
            assert outcomes[0]["status"] == "sent"
            assert outcomes[0]["channel"].startswith("slack:")

            # Non-matching cluster skipped cleanly
            staging_result = result.model_copy(
                update={"incident": result.incident.model_copy(update={"cluster": "staging-1"})}
            )
            assert asyncio.run(mgr.send_incident(staging_result, routes=routes)) == []

            assert client.delete(f"/api/v1/notifications/routes/{route_pub['id']}").status_code == 204
    finally:
        app.state.settings.control_plane_encryption_key = orig_key


def test_cross_tenant_control_plane_isolation():
    repo = _reset_repo()
    now = datetime.now(timezone.utc)
    # Seed a cluster and API key in tenant-b
    from app.schemas import ClusterPublic

    asyncio.run(
        repo.create_cluster(
            ClusterPublic(
                id="cls-tenant-b",
                tenant_id="tenant-b",
                name="prod-b",
                mode="agent",
                created_at=now,
                updated_at=now,
            )
        )
    )
    key_a_raw = "tc_live_tenant_a_admin_key_0001"
    asyncio.run(
        repo.create_api_key({
            "id": "key-a",
            "tenant_id": "tenant-a",
            "name": "Tenant A admin",
            "key_prefix": key_a_raw[:14],
            "key_hash": hash_token(key_a_raw),
            "roles": ["admin"],
            "allowed_clusters": ["*"],
            "expires_at": None,
            "revoked_at": None,
            "last_used_at": None,
            "created_by": "seed",
            "created_at": now,
        })
    )
    headers_a = {"Authorization": f"Bearer {key_a_raw}"}
    with TestClient(app) as client:
        assert client.get("/api/v1/clusters", headers=headers_a).json() == []
        assert client.delete("/api/v1/clusters/cls-tenant-b", headers=headers_a).status_code == 404
        assert client.post(
            "/api/v1/clusters/cls-tenant-b/tokens",
            json={"role": "investigator"},
            headers=headers_a,
        ).status_code == 404
