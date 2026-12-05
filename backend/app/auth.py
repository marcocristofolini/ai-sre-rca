from __future__ import annotations

import asyncio
import hashlib
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

import httpx
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings
from app.observability import tenant_id_ctx


API_KEY_PREFIX = "tc_live_"


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Principal:
    subject: str
    tenant_id: str
    roles: frozenset[str] = field(default_factory=frozenset)
    clusters: frozenset[str] = field(default_factory=lambda: frozenset({"*"}))
    claims: dict[str, Any] = field(default_factory=dict, compare=False)

    def has_role(self, role: str, settings: Settings) -> bool:
        hierarchy = {
            settings.viewer_role: 1,
            settings.investigator_role: 2,
            settings.admin_role: 3,
        }
        semantic = {"viewer": 1, "investigator": 2, "admin": 3}
        required = semantic.get(role, hierarchy.get(role, 99))
        highest = max((hierarchy.get(item, 0) for item in self.roles), default=0)
        return highest >= required

    def can_access_cluster(self, cluster: str) -> bool:
        return "*" in self.clusters or cluster in self.clusters

    def can_access_tenant(self, tenant_id: str) -> bool:
        return self.tenant_id == "*" or self.tenant_id == tenant_id


class AuthManager:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._jwk_client = (
            jwt.PyJWKClient(settings.oidc_jwks_url)
            if settings.auth_enabled and settings.oidc_jwks_url
            else None
        )
        self._discovered_jwks_url: str | None = None
        self._discovery_expires_at: float = 0.0
        self._discovery_lock = asyncio.Lock()

    @staticmethod
    def _claim(payload: dict[str, Any], path: str) -> Any:
        value: Any = payload
        for part in path.split("."):
            if not isinstance(value, dict):
                return None
            value = value.get(part)
        return value

    @staticmethod
    def _as_set(value: Any) -> frozenset[str]:
        if value is None:
            return frozenset()
        if isinstance(value, str):
            return frozenset(item for item in value.replace(",", " ").split() if item)
        if isinstance(value, (list, tuple, set)):
            return frozenset(str(item) for item in value if str(item))
        return frozenset({str(value)})

    async def _discover_jwks_url(self) -> str | None:
        if not self.settings.oidc_issuer:
            return None
        now = time.monotonic()
        if self._discovered_jwks_url and now < self._discovery_expires_at:
            return self._discovered_jwks_url
        async with self._discovery_lock:
            now = time.monotonic()
            if self._discovered_jwks_url and now < self._discovery_expires_at:
                return self._discovered_jwks_url
            discovery_url = (
                f"{self.settings.oidc_issuer.rstrip('/')}/.well-known/openid-configuration"
            )
            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(discovery_url)
                    resp.raise_for_status()
                    doc = resp.json()
            except Exception as exc:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail=f"OIDC discovery failed: {exc.__class__.__name__}",
                ) from exc
            jwks_uri = doc.get("jwks_uri") if isinstance(doc, dict) else None
            if not isinstance(jwks_uri, str) or not jwks_uri.strip():
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="OIDC discovery document missing jwks_uri",
                )
            self._discovered_jwks_url = jwks_uri.strip()
            self._discovery_expires_at = now + self.settings.oidc_discovery_cache_seconds
            self._jwk_client = jwt.PyJWKClient(self._discovered_jwks_url)
            return self._discovered_jwks_url

    async def _get_jwk_client(self) -> jwt.PyJWKClient:
        if self._jwk_client is not None:
            return self._jwk_client
        if self.settings.oidc_jwks_url:
            self._jwk_client = jwt.PyJWKClient(self.settings.oidc_jwks_url)
            return self._jwk_client
        await self._discover_jwks_url()
        if self._jwk_client is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="OIDC authentication is enabled but not fully configured",
            )
        return self._jwk_client

    async def _authenticate_api_key(self, token: str, repo: Any) -> Principal:
        if repo is None or not hasattr(repo, "get_api_key_by_hash"):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="API key authentication unavailable",
                headers={"WWW-Authenticate": "Bearer"},
            )
        record = await repo.get_api_key_by_hash(hash_token(token))
        if record is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="invalid api key",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if record.get("revoked_at") is not None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="api key has been revoked",
                headers={"WWW-Authenticate": "Bearer"},
            )
        expires_at = record.get("expires_at")
        if expires_at is not None:
            if expires_at.tzinfo is None:
                expires_at = expires_at.replace(tzinfo=timezone.utc)
            if expires_at <= datetime.now(timezone.utc):
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="api key has expired",
                    headers={"WWW-Authenticate": "Bearer"},
                )
        if hasattr(repo, "touch_api_key"):
            await repo.touch_api_key(record["id"])
        return Principal(
            subject=f"apikey:{record['id']}",
            tenant_id=str(record["tenant_id"]),
            roles=frozenset(str(r) for r in record.get("roles") or []),
            clusters=frozenset(str(c) for c in record.get("allowed_clusters") or []),
            claims={"auth_type": "api_key", "key_id": record["id"], "key_name": record["name"]},
        )

    async def authenticate(self, token: str | None, *, repo: Any = None) -> Principal:
        if token and token.startswith(API_KEY_PREFIX):
            return await self._authenticate_api_key(token, repo)

        if not self.settings.auth_enabled:
            return Principal(
                subject="anonymous-demo",
                tenant_id=self.settings.default_tenant_id,
                roles=frozenset({
                    self.settings.viewer_role,
                    self.settings.investigator_role,
                    self.settings.admin_role,
                    self.settings.remediator_role,
                }),
                clusters=frozenset({"*"}),
                claims={"auth_disabled": True},
            )

        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="missing bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not (self.settings.oidc_issuer and self.settings.oidc_audience):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="OIDC authentication is enabled but not fully configured",
            )

        jwk_client = await self._get_jwk_client()

        try:
            signing_key = await asyncio.to_thread(
                jwk_client.get_signing_key_from_jwt,
                token,
            )
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=self.settings.oidc_algorithm_list,
                audience=self.settings.oidc_audience,
                issuer=self.settings.oidc_issuer,
                options={"require": ["exp", "iat", "sub"]},
            )
        except jwt.PyJWTError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=f"invalid bearer token: {exc.__class__.__name__}",
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

        subject = str(payload.get("sub"))
        tenant_id = str(
            self._claim(payload, self.settings.oidc_tenant_claim)
            or self.settings.default_tenant_id
        )
        roles = self._as_set(self._claim(payload, self.settings.oidc_roles_claim))
        clusters = self._as_set(self._claim(payload, self.settings.oidc_clusters_claim))

        if repo is not None and hasattr(repo, "get_tenant_member") and tenant_id != "*":
            membership = await repo.get_tenant_member(tenant_id, subject)
            if membership is not None:
                roles = frozenset(membership.roles)
                clusters = frozenset(membership.allowed_clusters)
            elif self.settings.tenant_membership_strict:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="subject is not an authorized member of this tenant",
                )

        return Principal(
            subject=subject,
            tenant_id=tenant_id,
            roles=roles,
            clusters=clusters or frozenset(),
            claims=dict(payload),
        )


_bearer = HTTPBearer(auto_error=False)


async def get_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
) -> Principal:
    token = credentials.credentials if credentials else None
    principal = await request.app.state.auth.authenticate(
        token,
        repo=getattr(request.app.state, "repo", None),
    )
    tenant_id_ctx.set(principal.tenant_id)
    return principal


def require_role(role: str) -> Callable[..., Any]:
    async def dependency(
        request: Request,
        principal: Principal = Depends(get_principal),
    ) -> Principal:
        if not principal.has_role(role, request.app.state.settings):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"role {role} is required",
            )
        return principal

    return dependency


def require_any_exact_configured_role(*setting_names: str) -> Callable[..., Any]:
    async def dependency(
        request: Request,
        principal: Principal = Depends(get_principal),
    ) -> Principal:
        roles = {
            str(getattr(request.app.state.settings, name))
            for name in setting_names
        }
        if not principal.roles.intersection(roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"one of roles {sorted(roles)} is required",
            )
        return principal

    return dependency


def authorize_cluster(principal: Principal, cluster: str) -> None:
    if not principal.can_access_cluster(cluster):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"cluster access denied: {cluster}",
        )


def authorize_tenant(principal: Principal, tenant_id: str) -> None:
    if not principal.can_access_tenant(tenant_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="tenant access denied",
        )
