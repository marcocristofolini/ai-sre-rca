from __future__ import annotations

import asyncio
import logging

from app.config import Settings, get_settings
from app.db.repository import InvestigationRepository, SQLRepository
from app.observability import configure_logging
from app.schemas import AuditEvent

logger = logging.getLogger(__name__)
RETENTION_ACTOR = "system:incident-retention-worker"


async def run_incident_retention(
    repo: InvestigationRepository,
    settings: Settings,
) -> dict[str, int]:
    tenant_scope = settings.incident_retention_tenant_id or None
    if tenant_scope == "*":
        tenant_scope = None

    incident_days = settings.incident_retention_days
    audit_days = settings.audit_retention_days
    if tenant_scope is not None and hasattr(repo, "get_tenant_quota"):
        quota = await repo.get_tenant_quota(
            tenant_scope,
            default_retention_days=incident_days,
            default_audit_retention_days=audit_days,
        )
        incident_days = quota.retention_days
        audit_days = quota.audit_retention_days

    deleted = await repo.purge_expired(
        incident_days,
        audit_days,
        tenant_id=tenant_scope,
    )
    await repo.append_audit(
        AuditEvent(
            tenant_id=tenant_scope or "*",
            actor=RETENTION_ACTOR,
            action="retention.scheduled_purge",
            detail={
                **deleted,
                "incident_days": incident_days,
                "audit_days": audit_days,
                "scope": "all" if tenant_scope is None else tenant_scope,
            },
        )
    )
    return deleted


async def run_once() -> int:
    settings = get_settings()
    configure_logging(settings.log_level, json_logs=settings.log_json)
    if not settings.database_url:
        raise RuntimeError(
            "Scheduled incident retention requires persistent DATABASE_URL"
        )

    repo = SQLRepository(settings.database_url)
    try:
        await repo.initialize()
        deleted = await run_incident_retention(repo, settings)
    finally:
        await repo.close()

    logger.info(
        "Incident retention complete: incidents=%d audit_events=%d",
        deleted.get("incidents", 0),
        deleted.get("audit_events", 0),
    )
    return 0


def main() -> None:
    raise SystemExit(asyncio.run(run_once()))


if __name__ == "__main__":
    main()
