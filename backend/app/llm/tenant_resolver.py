from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from app.config import Settings
from app.core.secrets import decrypt_secret


@dataclass(frozen=True)
class ResolvedLlmRuntime:
    enabled: bool
    mode: str
    base_url: str
    model: str
    api_key: str | None
    redact_pii: bool
    max_hypotheses: int


def validate_llm_base_url(url: str) -> str:
    cleaned = url.strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("LLM base_url must be a valid http:// or https:// URL")
    return cleaned


async def resolve_tenant_llm(
    tenant_id: str,
    *,
    settings: Settings,
    repo: Any = None,
) -> ResolvedLlmRuntime:
    """Resolve effective LLM runtime for a tenant, honoring Zero-LLM, quotas, and BYOK."""
    # 1. Quota gate: if the tenant's plan disallows LLM, force Zero-LLM deterministically.
    if repo is not None and tenant_id != "*" and hasattr(repo, "get_tenant_quota"):
        quota = await repo.get_tenant_quota(
            tenant_id,
            default_max_clusters=settings.default_max_clusters,
            default_max_investigations_per_month=settings.default_max_investigations_per_month,
            default_retention_days=settings.incident_retention_days,
            default_audit_retention_days=settings.audit_retention_days,
        )
        if not quota.llm_enabled_allowed:
            return ResolvedLlmRuntime(
                enabled=False,
                mode="disabled",
                base_url=settings.llm_base_url,
                model=settings.llm_model,
                api_key=None,
                redact_pii=True,
                max_hypotheses=settings.llm_max_hypotheses,
            )

    # 2. Explicit per-tenant LLM config takes precedence over global defaults.
    stored = (
        await repo.get_tenant_llm_config(tenant_id)
        if repo is not None and tenant_id != "*" and hasattr(repo, "get_tenant_llm_config")
        else None
    )
    if stored is not None:
        mode = str(stored.get("mode", "disabled"))
        redact_pii = bool(stored.get("redact_pii", True))
        max_hypotheses = int(stored.get("max_hypotheses", settings.llm_max_hypotheses))

        if mode == "disabled":
            return ResolvedLlmRuntime(
                enabled=False,
                mode="disabled",
                base_url=settings.llm_base_url,
                model=settings.llm_model,
                api_key=None,
                redact_pii=redact_pii,
                max_hypotheses=max_hypotheses,
            )

        if mode == "byok":
            base_url = str(stored.get("base_url") or "").strip()
            model = str(stored.get("model") or "").strip()
            if not base_url or not model:
                return ResolvedLlmRuntime(
                    enabled=False,
                    mode="disabled",
                    base_url=settings.llm_base_url,
                    model=settings.llm_model,
                    api_key=None,
                    redact_pii=redact_pii,
                    max_hypotheses=max_hypotheses,
                )
            raw_key: str | None = None
            if stored.get("api_key_stored"):
                raw_key = decrypt_secret(
                    str(stored["api_key_stored"]),
                    settings.control_plane_encryption_key,
                )
            return ResolvedLlmRuntime(
                enabled=True,
                mode="byok",
                base_url=base_url,
                model=model,
                api_key=raw_key,
                redact_pii=redact_pii,
                max_hypotheses=max_hypotheses,
            )

        if mode == "managed":
            return ResolvedLlmRuntime(
                enabled=bool(settings.llm_enabled),
                mode="managed" if settings.llm_enabled else "disabled",
                base_url=settings.llm_base_url,
                model=str(stored.get("model") or settings.llm_model),
                api_key=settings.llm_api_key,
                redact_pii=redact_pii,
                max_hypotheses=max_hypotheses,
            )

    # 3. Default fallback when tenant has no explicit override: follow global settings.
    return ResolvedLlmRuntime(
        enabled=bool(settings.llm_enabled),
        mode="managed" if settings.llm_enabled else "disabled",
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        api_key=settings.llm_api_key,
        redact_pii=True,
        max_hypotheses=settings.llm_max_hypotheses,
    )
