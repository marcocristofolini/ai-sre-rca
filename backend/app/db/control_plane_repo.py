from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.db.models import (
    ApiKeyRecord,
    ClusterRecord,
    ClusterTokenRecord,
    NotificationRouteRecord,
    TenantLlmConfigRecord,
    TenantMembershipRecord,
    TenantRecord,
)
from app.schemas import (
    ApiKeyPublic,
    ClusterPublic,
    ClusterTokenPublic,
    TenantInfo,
    TenantMember,
)


class MemoryControlPlaneMixin:
    """In-memory control-plane persistence mixin with full SQL parity."""

    def _init_control_plane_state(self) -> None:
        self._tenants: dict[str, TenantInfo] = {}
        self._memberships: dict[tuple[str, str], TenantMember] = {}
        self._clusters: dict[str, ClusterPublic] = {}
        self._cluster_tokens: dict[str, dict[str, Any]] = {}
        self._api_keys: dict[str, dict[str, Any]] = {}
        self._notification_routes: dict[str, dict[str, Any]] = {}
        self._llm_configs: dict[str, dict[str, Any]] = {}

    async def get_or_create_tenant(self, tenant_id: str, *, default_name: str | None = None) -> TenantInfo:
        existing = self._tenants.get(tenant_id)
        if existing is not None:
            return existing.model_copy(deep=True)
        now = datetime.now(timezone.utc)
        slug = tenant_id.lower().replace(" ", "-")[:128]
        created = TenantInfo(
            id=tenant_id,
            slug=slug,
            name=default_name or tenant_id,
            created_at=now,
            updated_at=now,
        )
        self._tenants[tenant_id] = created
        return created.model_copy(deep=True)

    async def update_tenant_name(self, tenant_id: str, name: str) -> TenantInfo:
        tenant = await self.get_or_create_tenant(tenant_id, default_name=name)
        updated = tenant.model_copy(update={"name": name, "updated_at": datetime.now(timezone.utc)})
        self._tenants[tenant_id] = updated
        return updated.model_copy(deep=True)

    async def upsert_tenant_member(self, member: TenantMember) -> TenantMember:
        await self.get_or_create_tenant(member.tenant_id)
        key = (member.tenant_id, member.subject)
        now = datetime.now(timezone.utc)
        existing = self._memberships.get(key)
        if existing is not None:
            stored = existing.model_copy(
                update={
                    "email": member.email,
                    "roles": list(member.roles),
                    "allowed_clusters": list(member.allowed_clusters),
                    "updated_at": now,
                }
            )
        else:
            stored = member.model_copy(update={"created_at": now, "updated_at": now})
        self._memberships[key] = stored
        return stored.model_copy(deep=True)

    async def get_tenant_member(self, tenant_id: str, subject: str) -> TenantMember | None:
        found = self._memberships.get((tenant_id, subject))
        return found.model_copy(deep=True) if found is not None else None

    async def list_tenant_members(self, tenant_id: str) -> list[TenantMember]:
        items = [
            m.model_copy(deep=True)
            for (tid, _), m in self._memberships.items()
            if tid == tenant_id
        ]
        return sorted(items, key=lambda item: item.created_at)

    async def delete_tenant_member(self, tenant_id: str, subject: str) -> bool:
        return self._memberships.pop((tenant_id, subject), None) is not None

    async def create_cluster(self, cluster: ClusterPublic) -> ClusterPublic:
        for existing in self._clusters.values():
            if existing.tenant_id == cluster.tenant_id and existing.name == cluster.name:
                raise ValueError(f"cluster already exists: {cluster.name}")
        stored = cluster.model_copy(deep=True)
        self._clusters[stored.id] = stored
        return stored.model_copy(deep=True)

    async def get_cluster(self, cluster_id: str, tenant_id: str | None = None) -> ClusterPublic | None:
        found = self._clusters.get(cluster_id)
        if found is None:
            return None
        if tenant_id is not None and found.tenant_id != tenant_id:
            return None
        return found.model_copy(deep=True)

    async def get_cluster_by_name(self, tenant_id: str, name: str) -> ClusterPublic | None:
        for item in self._clusters.values():
            if item.tenant_id == tenant_id and item.name == name:
                return item.model_copy(deep=True)
        return None

    async def list_clusters(self, tenant_id: str) -> list[ClusterPublic]:
        items = [c.model_copy(deep=True) for c in self._clusters.values() if c.tenant_id == tenant_id]
        return sorted(items, key=lambda item: item.created_at, reverse=True)

    async def count_clusters(self, tenant_id: str) -> int:
        return sum(1 for c in self._clusters.values() if c.tenant_id == tenant_id)

    async def update_cluster_status(
        self,
        cluster_id: str,
        *,
        agent_status: str,
        agent_version: str | None = None,
        last_seen_at: datetime | None = None,
    ) -> ClusterPublic | None:
        found = self._clusters.get(cluster_id)
        if found is None:
            return None
        now = datetime.now(timezone.utc)
        updated = found.model_copy(
            update={
                "agent_status": agent_status,
                "agent_version": agent_version if agent_version is not None else found.agent_version,
                "last_seen_at": last_seen_at or now,
                "updated_at": now,
            }
        )
        self._clusters[cluster_id] = updated
        return updated.model_copy(deep=True)

    async def delete_cluster(self, cluster_id: str, tenant_id: str) -> bool:
        found = self._clusters.get(cluster_id)
        if found is None or found.tenant_id != tenant_id:
            return False
        self._clusters.pop(cluster_id, None)
        for token_id in [
            tid for tid, tok in self._cluster_tokens.items() if tok["cluster_id"] == cluster_id
        ]:
            self._cluster_tokens.pop(token_id, None)
        return True

    async def create_cluster_token(self, token_record: dict[str, Any]) -> dict[str, Any]:
        stored = dict(token_record)
        self._cluster_tokens[stored["id"]] = stored
        return dict(stored)

    async def get_cluster_token_by_hash(self, token_hash: str) -> dict[str, Any] | None:
        for item in self._cluster_tokens.values():
            if item["token_hash"] == token_hash:
                return dict(item)
        return None

    async def touch_cluster_token(self, token_id: str) -> None:
        if token_id in self._cluster_tokens:
            self._cluster_tokens[token_id]["last_used_at"] = datetime.now(timezone.utc)

    async def list_cluster_tokens(self, cluster_id: str, tenant_id: str) -> list[ClusterTokenPublic]:
        items = [
            ClusterTokenPublic(
                id=t["id"],
                cluster_id=t["cluster_id"],
                tenant_id=t["tenant_id"],
                role=t["role"],
                token_prefix=t["token_prefix"],
                expires_at=t.get("expires_at"),
                revoked_at=t.get("revoked_at"),
                last_used_at=t.get("last_used_at"),
                created_by=t["created_by"],
                created_at=t["created_at"],
            )
            for t in self._cluster_tokens.values()
            if t["cluster_id"] == cluster_id and t["tenant_id"] == tenant_id
        ]
        return sorted(items, key=lambda item: item.created_at, reverse=True)

    async def revoke_cluster_token(self, token_id: str, cluster_id: str, tenant_id: str) -> bool:
        found = self._cluster_tokens.get(token_id)
        if found is None or found["cluster_id"] != cluster_id or found["tenant_id"] != tenant_id:
            return False
        if found.get("revoked_at") is None:
            found["revoked_at"] = datetime.now(timezone.utc)
        return True

    async def create_api_key(self, record: dict[str, Any]) -> dict[str, Any]:
        stored = dict(record)
        self._api_keys[stored["id"]] = stored
        return dict(stored)

    async def get_api_key_by_hash(self, key_hash: str) -> dict[str, Any] | None:
        for item in self._api_keys.values():
            if item["key_hash"] == key_hash:
                return dict(item)
        return None

    async def touch_api_key(self, key_id: str) -> None:
        if key_id in self._api_keys:
            self._api_keys[key_id]["last_used_at"] = datetime.now(timezone.utc)

    async def list_api_keys(self, tenant_id: str) -> list[ApiKeyPublic]:
        items = [
            ApiKeyPublic(
                id=k["id"],
                tenant_id=k["tenant_id"],
                name=k["name"],
                key_prefix=k["key_prefix"],
                roles=list(k["roles"]),
                allowed_clusters=list(k["allowed_clusters"]),
                expires_at=k.get("expires_at"),
                revoked_at=k.get("revoked_at"),
                last_used_at=k.get("last_used_at"),
                created_by=k["created_by"],
                created_at=k["created_at"],
            )
            for k in self._api_keys.values()
            if k["tenant_id"] == tenant_id
        ]
        return sorted(items, key=lambda item: item.created_at, reverse=True)

    async def revoke_api_key(self, key_id: str, tenant_id: str) -> bool:
        found = self._api_keys.get(key_id)
        if found is None or found["tenant_id"] != tenant_id:
            return False
        if found.get("revoked_at") is None:
            found["revoked_at"] = datetime.now(timezone.utc)
        return True

    async def create_notification_route(self, route: dict[str, Any]) -> dict[str, Any]:
        stored = dict(route)
        self._notification_routes[stored["id"]] = stored
        return dict(stored)

    async def list_notification_routes(
        self,
        tenant_id: str,
        *,
        enabled_only: bool = False,
    ) -> list[dict[str, Any]]:
        items = [
            dict(item)
            for item in self._notification_routes.values()
            if item["tenant_id"] == tenant_id and (not enabled_only or item.get("enabled", True))
        ]
        return sorted(items, key=lambda item: item["created_at"], reverse=True)

    async def delete_notification_route(self, route_id: str, tenant_id: str) -> bool:
        found = self._notification_routes.get(route_id)
        if found is None or found["tenant_id"] != tenant_id:
            return False
        self._notification_routes.pop(route_id, None)
        return True

    async def get_tenant_llm_config(self, tenant_id: str) -> dict[str, Any] | None:
        found = self._llm_configs.get(tenant_id)
        return dict(found) if found is not None else None

    async def upsert_tenant_llm_config(self, record: dict[str, Any]) -> dict[str, Any]:
        stored = dict(record)
        stored["updated_at"] = datetime.now(timezone.utc)
        self._llm_configs[stored["tenant_id"]] = stored
        return dict(stored)


class SQLControlPlaneMixin:
    """Async PostgreSQL control-plane persistence mixin for SQLRepository."""

    sessions: Any

    @staticmethod
    def _cluster_row_to_model(row: ClusterRecord) -> ClusterPublic:
        return ClusterPublic(
            id=row.id,
            tenant_id=row.tenant_id,
            name=row.name,
            mode=row.mode,  # type: ignore[arg-type]
            telemetry_config=dict(row.telemetry_config or {}),
            agent_status=row.agent_status,  # type: ignore[arg-type]
            agent_version=row.agent_version,
            last_seen_at=row.last_seen_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def get_or_create_tenant(self, tenant_id: str, *, default_name: str | None = None) -> TenantInfo:
        now = datetime.now(timezone.utc)
        slug = tenant_id.lower().replace(" ", "-")[:128]
        stmt = insert(TenantRecord).values(
            id=tenant_id,
            slug=slug,
            name=default_name or tenant_id,
            plan_tier="free",
            status="active",
            created_at=now,
            updated_at=now,
        ).on_conflict_do_nothing(index_elements=[TenantRecord.id])
        async with self.sessions() as session:
            await session.execute(stmt)
            await session.commit()
            row = await session.get(TenantRecord, tenant_id)
        return TenantInfo(
            id=row.id,
            slug=row.slug,
            name=row.name,
            plan_tier=row.plan_tier,
            status=row.status,  # type: ignore[arg-type]
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def update_tenant_name(self, tenant_id: str, name: str) -> TenantInfo:
        await self.get_or_create_tenant(tenant_id, default_name=name)
        now = datetime.now(timezone.utc)
        async with self.sessions() as session:
            await session.execute(
                update(TenantRecord)
                .where(TenantRecord.id == tenant_id)
                .values(name=name, updated_at=now)
            )
            await session.commit()
            row = await session.get(TenantRecord, tenant_id)
        return TenantInfo(
            id=row.id,
            slug=row.slug,
            name=row.name,
            plan_tier=row.plan_tier,
            status=row.status,  # type: ignore[arg-type]
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def upsert_tenant_member(self, member: TenantMember) -> TenantMember:
        await self.get_or_create_tenant(member.tenant_id)
        now = datetime.now(timezone.utc)
        stmt = insert(TenantMembershipRecord).values(
            id=member.id,
            tenant_id=member.tenant_id,
            subject=member.subject,
            email=member.email,
            roles=list(member.roles),
            allowed_clusters=list(member.allowed_clusters),
            created_at=now,
            updated_at=now,
        ).on_conflict_do_update(
            constraint="uq_tenant_membership_subject",
            set_={
                "email": member.email,
                "roles": list(member.roles),
                "allowed_clusters": list(member.allowed_clusters),
                "updated_at": now,
            },
        )
        async with self.sessions() as session:
            await session.execute(stmt)
            await session.commit()
            row = await session.scalar(
                select(TenantMembershipRecord).where(
                    TenantMembershipRecord.tenant_id == member.tenant_id,
                    TenantMembershipRecord.subject == member.subject,
                )
            )
        return TenantMember(
            id=row.id,
            tenant_id=row.tenant_id,
            subject=row.subject,
            email=row.email,
            roles=list(row.roles or []),
            allowed_clusters=list(row.allowed_clusters or []),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def get_tenant_member(self, tenant_id: str, subject: str) -> TenantMember | None:
        async with self.sessions() as session:
            row = await session.scalar(
                select(TenantMembershipRecord).where(
                    TenantMembershipRecord.tenant_id == tenant_id,
                    TenantMembershipRecord.subject == subject,
                )
            )
        if row is None:
            return None
        return TenantMember(
            id=row.id,
            tenant_id=row.tenant_id,
            subject=row.subject,
            email=row.email,
            roles=list(row.roles or []),
            allowed_clusters=list(row.allowed_clusters or []),
            created_at=row.created_at,
            updated_at=row.updated_at,
        )

    async def list_tenant_members(self, tenant_id: str) -> list[TenantMember]:
        stmt = (
            select(TenantMembershipRecord)
            .where(TenantMembershipRecord.tenant_id == tenant_id)
            .order_by(TenantMembershipRecord.created_at.asc())
        )
        async with self.sessions() as session:
            rows = (await session.scalars(stmt)).all()
        return [
            TenantMember(
                id=row.id,
                tenant_id=row.tenant_id,
                subject=row.subject,
                email=row.email,
                roles=list(row.roles or []),
                allowed_clusters=list(row.allowed_clusters or []),
                created_at=row.created_at,
                updated_at=row.updated_at,
            )
            for row in rows
        ]

    async def delete_tenant_member(self, tenant_id: str, subject: str) -> bool:
        stmt = delete(TenantMembershipRecord).where(
            TenantMembershipRecord.tenant_id == tenant_id,
            TenantMembershipRecord.subject == subject,
        )
        async with self.sessions() as session:
            res = await session.execute(stmt)
            await session.commit()
        return bool(res.rowcount)

    async def create_cluster(self, cluster: ClusterPublic) -> ClusterPublic:
        existing = await self.get_cluster_by_name(cluster.tenant_id, cluster.name)
        if existing is not None:
            raise ValueError(f"cluster already exists: {cluster.name}")
        row = ClusterRecord(
            id=cluster.id,
            tenant_id=cluster.tenant_id,
            name=cluster.name,
            mode=cluster.mode,
            telemetry_config=dict(cluster.telemetry_config),
            agent_status=cluster.agent_status,
            agent_version=cluster.agent_version,
            last_seen_at=cluster.last_seen_at,
            created_at=cluster.created_at,
            updated_at=cluster.updated_at,
        )
        async with self.sessions() as session:
            session.add(row)
            await session.commit()
        return self._cluster_row_to_model(row)

    async def get_cluster(self, cluster_id: str, tenant_id: str | None = None) -> ClusterPublic | None:
        async with self.sessions() as session:
            row = await session.get(ClusterRecord, cluster_id)
        if row is None or (tenant_id is not None and row.tenant_id != tenant_id):
            return None
        return self._cluster_row_to_model(row)

    async def get_cluster_by_name(self, tenant_id: str, name: str) -> ClusterPublic | None:
        stmt = select(ClusterRecord).where(
            ClusterRecord.tenant_id == tenant_id,
            ClusterRecord.name == name,
        )
        async with self.sessions() as session:
            row = await session.scalar(stmt)
        return self._cluster_row_to_model(row) if row is not None else None

    async def list_clusters(self, tenant_id: str) -> list[ClusterPublic]:
        stmt = (
            select(ClusterRecord)
            .where(ClusterRecord.tenant_id == tenant_id)
            .order_by(ClusterRecord.created_at.desc())
        )
        async with self.sessions() as session:
            rows = (await session.scalars(stmt)).all()
        return [self._cluster_row_to_model(row) for row in rows]

    async def count_clusters(self, tenant_id: str) -> int:
        stmt = select(func.count(ClusterRecord.id)).where(ClusterRecord.tenant_id == tenant_id)
        async with self.sessions() as session:
            return int((await session.scalar(stmt)) or 0)

    async def update_cluster_status(
        self,
        cluster_id: str,
        *,
        agent_status: str,
        agent_version: str | None = None,
        last_seen_at: datetime | None = None,
    ) -> ClusterPublic | None:
        now = datetime.now(timezone.utc)
        values: dict[str, Any] = {
            "agent_status": agent_status,
            "last_seen_at": last_seen_at or now,
            "updated_at": now,
        }
        if agent_version is not None:
            values["agent_version"] = agent_version
        async with self.sessions() as session:
            await session.execute(
                update(ClusterRecord).where(ClusterRecord.id == cluster_id).values(**values)
            )
            await session.commit()
            row = await session.get(ClusterRecord, cluster_id)
        return self._cluster_row_to_model(row) if row is not None else None

    async def delete_cluster(self, cluster_id: str, tenant_id: str) -> bool:
        stmt = delete(ClusterRecord).where(
            ClusterRecord.id == cluster_id,
            ClusterRecord.tenant_id == tenant_id,
        )
        async with self.sessions() as session:
            res = await session.execute(stmt)
            await session.commit()
        return bool(res.rowcount)

    @staticmethod
    def _cluster_token_row_to_dict(row: ClusterTokenRecord) -> dict[str, Any]:
        return {
            "id": row.id,
            "cluster_id": row.cluster_id,
            "tenant_id": row.tenant_id,
            "role": row.role,
            "token_prefix": row.token_prefix,
            "token_hash": row.token_hash,
            "expires_at": row.expires_at,
            "revoked_at": row.revoked_at,
            "last_used_at": row.last_used_at,
            "created_by": row.created_by,
            "created_at": row.created_at,
        }

    async def create_cluster_token(self, token_record: dict[str, Any]) -> dict[str, Any]:
        row = ClusterTokenRecord(
            id=token_record["id"],
            cluster_id=token_record["cluster_id"],
            tenant_id=token_record["tenant_id"],
            role=token_record["role"],
            token_prefix=token_record["token_prefix"],
            token_hash=token_record["token_hash"],
            expires_at=token_record.get("expires_at"),
            revoked_at=token_record.get("revoked_at"),
            last_used_at=token_record.get("last_used_at"),
            created_by=token_record["created_by"],
            created_at=token_record["created_at"],
        )
        async with self.sessions() as session:
            session.add(row)
            await session.commit()
        return self._cluster_token_row_to_dict(row)

    async def get_cluster_token_by_hash(self, token_hash: str) -> dict[str, Any] | None:
        stmt = select(ClusterTokenRecord).where(ClusterTokenRecord.token_hash == token_hash)
        async with self.sessions() as session:
            row = await session.scalar(stmt)
        return self._cluster_token_row_to_dict(row) if row is not None else None

    async def touch_cluster_token(self, token_id: str) -> None:
        async with self.sessions() as session:
            await session.execute(
                update(ClusterTokenRecord)
                .where(ClusterTokenRecord.id == token_id)
                .values(last_used_at=datetime.now(timezone.utc))
            )
            await session.commit()

    async def list_cluster_tokens(self, cluster_id: str, tenant_id: str) -> list[ClusterTokenPublic]:
        stmt = (
            select(ClusterTokenRecord)
            .where(
                ClusterTokenRecord.cluster_id == cluster_id,
                ClusterTokenRecord.tenant_id == tenant_id,
            )
            .order_by(ClusterTokenRecord.created_at.desc())
        )
        async with self.sessions() as session:
            rows = (await session.scalars(stmt)).all()
        return [
            ClusterTokenPublic(
                id=row.id,
                cluster_id=row.cluster_id,
                tenant_id=row.tenant_id,
                role=row.role,  # type: ignore[arg-type]
                token_prefix=row.token_prefix,
                expires_at=row.expires_at,
                revoked_at=row.revoked_at,
                last_used_at=row.last_used_at,
                created_by=row.created_by,
                created_at=row.created_at,
            )
            for row in rows
        ]

    async def revoke_cluster_token(self, token_id: str, cluster_id: str, tenant_id: str) -> bool:
        stmt = (
            update(ClusterTokenRecord)
            .where(
                ClusterTokenRecord.id == token_id,
                ClusterTokenRecord.cluster_id == cluster_id,
                ClusterTokenRecord.tenant_id == tenant_id,
            )
            .values(revoked_at=datetime.now(timezone.utc))
        )
        async with self.sessions() as session:
            res = await session.execute(stmt)
            await session.commit()
        return bool(res.rowcount)

    @staticmethod
    def _api_key_row_to_dict(row: ApiKeyRecord) -> dict[str, Any]:
        return {
            "id": row.id,
            "tenant_id": row.tenant_id,
            "name": row.name,
            "key_prefix": row.key_prefix,
            "key_hash": row.key_hash,
            "roles": list(row.roles or []),
            "allowed_clusters": list(row.allowed_clusters or []),
            "expires_at": row.expires_at,
            "revoked_at": row.revoked_at,
            "last_used_at": row.last_used_at,
            "created_by": row.created_by,
            "created_at": row.created_at,
        }

    async def create_api_key(self, record: dict[str, Any]) -> dict[str, Any]:
        row = ApiKeyRecord(
            id=record["id"],
            tenant_id=record["tenant_id"],
            name=record["name"],
            key_prefix=record["key_prefix"],
            key_hash=record["key_hash"],
            roles=list(record["roles"]),
            allowed_clusters=list(record["allowed_clusters"]),
            expires_at=record.get("expires_at"),
            revoked_at=record.get("revoked_at"),
            last_used_at=record.get("last_used_at"),
            created_by=record["created_by"],
            created_at=record["created_at"],
        )
        async with self.sessions() as session:
            session.add(row)
            await session.commit()
        return self._api_key_row_to_dict(row)

    async def get_api_key_by_hash(self, key_hash: str) -> dict[str, Any] | None:
        stmt = select(ApiKeyRecord).where(ApiKeyRecord.key_hash == key_hash)
        async with self.sessions() as session:
            row = await session.scalar(stmt)
        return self._api_key_row_to_dict(row) if row is not None else None

    async def touch_api_key(self, key_id: str) -> None:
        async with self.sessions() as session:
            await session.execute(
                update(ApiKeyRecord)
                .where(ApiKeyRecord.id == key_id)
                .values(last_used_at=datetime.now(timezone.utc))
            )
            await session.commit()

    async def list_api_keys(self, tenant_id: str) -> list[ApiKeyPublic]:
        stmt = (
            select(ApiKeyRecord)
            .where(ApiKeyRecord.tenant_id == tenant_id)
            .order_by(ApiKeyRecord.created_at.desc())
        )
        async with self.sessions() as session:
            rows = (await session.scalars(stmt)).all()
        return [
            ApiKeyPublic(
                id=row.id,
                tenant_id=row.tenant_id,
                name=row.name,
                key_prefix=row.key_prefix,
                roles=list(row.roles or []),
                allowed_clusters=list(row.allowed_clusters or []),
                expires_at=row.expires_at,
                revoked_at=row.revoked_at,
                last_used_at=row.last_used_at,
                created_by=row.created_by,
                created_at=row.created_at,
            )
            for row in rows
        ]

    async def revoke_api_key(self, key_id: str, tenant_id: str) -> bool:
        stmt = (
            update(ApiKeyRecord)
            .where(ApiKeyRecord.id == key_id, ApiKeyRecord.tenant_id == tenant_id)
            .values(revoked_at=datetime.now(timezone.utc))
        )
        async with self.sessions() as session:
            res = await session.execute(stmt)
            await session.commit()
        return bool(res.rowcount)

    @staticmethod
    def _route_row_to_dict(row: NotificationRouteRecord) -> dict[str, Any]:
        return {
            "id": row.id,
            "tenant_id": row.tenant_id,
            "name": row.name,
            "channel": row.channel,
            "cluster_pattern": row.cluster_pattern,
            "min_severity": row.min_severity,
            "target_fingerprint": row.target_fingerprint,
            "target_stored": row.target_stored,
            "enabled": bool(row.enabled),
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    async def create_notification_route(self, route: dict[str, Any]) -> dict[str, Any]:
        row = NotificationRouteRecord(
            id=route["id"],
            tenant_id=route["tenant_id"],
            name=route["name"],
            channel=route["channel"],
            cluster_pattern=route["cluster_pattern"],
            min_severity=route["min_severity"],
            target_fingerprint=route["target_fingerprint"],
            target_stored=route["target_stored"],
            enabled=1 if route.get("enabled", True) else 0,
            created_at=route["created_at"],
            updated_at=route["updated_at"],
        )
        async with self.sessions() as session:
            session.add(row)
            await session.commit()
        return self._route_row_to_dict(row)

    async def list_notification_routes(
        self,
        tenant_id: str,
        *,
        enabled_only: bool = False,
    ) -> list[dict[str, Any]]:
        stmt = select(NotificationRouteRecord).where(
            NotificationRouteRecord.tenant_id == tenant_id
        )
        if enabled_only:
            stmt = stmt.where(NotificationRouteRecord.enabled == 1)
        stmt = stmt.order_by(NotificationRouteRecord.created_at.desc())
        async with self.sessions() as session:
            rows = (await session.scalars(stmt)).all()
        return [self._route_row_to_dict(row) for row in rows]

    async def delete_notification_route(self, route_id: str, tenant_id: str) -> bool:
        stmt = delete(NotificationRouteRecord).where(
            NotificationRouteRecord.id == route_id,
            NotificationRouteRecord.tenant_id == tenant_id,
        )
        async with self.sessions() as session:
            res = await session.execute(stmt)
            await session.commit()
        return bool(res.rowcount)

    @staticmethod
    def _llm_row_to_dict(row: TenantLlmConfigRecord) -> dict[str, Any]:
        return {
            "tenant_id": row.tenant_id,
            "mode": row.mode,
            "base_url": row.base_url,
            "model": row.model,
            "api_key_fingerprint": row.api_key_fingerprint,
            "api_key_stored": row.api_key_stored,
            "redact_pii": bool(row.redact_pii),
            "max_hypotheses": row.max_hypotheses,
            "updated_by": row.updated_by,
            "updated_at": row.updated_at,
        }

    async def get_tenant_llm_config(self, tenant_id: str) -> dict[str, Any] | None:
        async with self.sessions() as session:
            row = await session.get(TenantLlmConfigRecord, tenant_id)
        return self._llm_row_to_dict(row) if row is not None else None

    async def upsert_tenant_llm_config(self, record: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        stmt = insert(TenantLlmConfigRecord).values(
            tenant_id=record["tenant_id"],
            mode=record["mode"],
            base_url=record.get("base_url"),
            model=record.get("model"),
            api_key_fingerprint=record.get("api_key_fingerprint"),
            api_key_stored=record.get("api_key_stored"),
            redact_pii=1 if record.get("redact_pii", True) else 0,
            max_hypotheses=int(record.get("max_hypotheses", 4)),
            updated_by=record.get("updated_by", "system"),
            updated_at=now,
        ).on_conflict_do_update(
            index_elements=[TenantLlmConfigRecord.tenant_id],
            set_={
                "mode": record["mode"],
                "base_url": record.get("base_url"),
                "model": record.get("model"),
                "api_key_fingerprint": record.get("api_key_fingerprint"),
                "api_key_stored": record.get("api_key_stored"),
                "redact_pii": 1 if record.get("redact_pii", True) else 0,
                "max_hypotheses": int(record.get("max_hypotheses", 4)),
                "updated_by": record.get("updated_by", "system"),
                "updated_at": now,
            },
        )
        async with self.sessions() as session:
            await session.execute(stmt)
            await session.commit()
            row = await session.get(TenantLlmConfigRecord, record["tenant_id"])
        return self._llm_row_to_dict(row)
