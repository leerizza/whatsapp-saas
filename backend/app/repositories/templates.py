"""Template persistence.

Every statement runs inside the caller's scoped transaction, so the policies from migration
0003 limit it to the selected workspace and the caller's role. A template is read together
with the version a caller acts on: the open draft, or else the newest one in use. The
wording of older versions stays as it is, so a campaign can hold an immutable reference to
the version it was built on.
"""

import json
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import Connection, text
from sqlalchemy.exc import IntegrityError

from app.core.pagination import Position
from app.core.security import Principal
from app.db.session import Database
from app.repositories.workspaces import Row, SqlWorkspaceRepository, WorkspaceRepository

UNIQUE_VIOLATION = "23505"
FOREIGN_KEY_VIOLATION = "23503"

# Each template with the version a caller acts on. An open draft comes first, so a version
# found by a sync never hides it, and a replaced version comes last.
_NEWEST = (
    "SELECT t.id, t.account_id, t.name, t.language, t.archived_at, t.created_at,"
    " v.id AS version_id, v.version, v.components, v.category, v.status, v.submission"
    " FROM app.templates t"
    " JOIN LATERAL ("
    "   SELECT id, version, components, category, status, submission"
    "   FROM app.template_versions w WHERE w.template_id = t.id"
    "   ORDER BY w.status = 'DRAFT' DESC, w.status = 'ARCHIVED', w.version DESC LIMIT 1"
    " ) v ON true"
)


class DuplicateTemplate(Exception):
    """This account already has a template with that name and language."""


class UnknownAccount(Exception):
    """The account does not exist in this workspace."""


class TemplateRepository(Protocol):
    def list_templates(self, after: Position | None, limit: int) -> Sequence[Row]: ...
    def get_template(self, template_id: UUID) -> Row | None: ...
    def lock_template(self, template_id: UUID) -> Row | None: ...
    def live_status(self, template_id: UUID) -> str | None: ...
    def create_template(
        self,
        tenant_id: UUID,
        account_id: UUID,
        name: str,
        language: str,
        category: str,
        components: list[dict[str, Any]],
    ) -> Row: ...
    def replace_draft(
        self, version_id: UUID, category: str, components: list[dict[str, Any]]
    ) -> None: ...
    def add_version(
        self, tenant_id: UUID, template_id: UUID, category: str, components: list[dict[str, Any]]
    ) -> None: ...
    def archive_template(self, template_id: UUID) -> bool: ...
    def enqueue_submit(self, tenant_id: UUID, version_id: UUID, dedup_key: str) -> UUID: ...
    def submit_job(self, version_id: UUID) -> UUID: ...
    def enqueue_sync(self, tenant_id: UUID, account_id: UUID, dedup_key: str) -> UUID: ...
    def account_is_usable(self, account_id: UUID) -> Row | None: ...


class SqlTemplateRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def _row(self, sql: str, **params: Any) -> Row | None:
        row = self._connection.execute(text(sql), params).mappings().first()
        return None if row is None else dict(row)

    def list_templates(self, after: Position | None, limit: int) -> Sequence[Row]:
        clauses = ["t.archived_at IS NULL"]
        params: dict[str, Any] = {}
        if after is not None:
            clauses.append("(t.created_at, t.id) > (:after_at, :after_id)")
            params |= {"after_at": after[0], "after_id": after[1]}
        rows = self._connection.execute(
            text(
                f"{_NEWEST} WHERE {' AND '.join(clauses)} ORDER BY t.created_at, t.id LIMIT :limit"
            ),
            {**params, "limit": limit},
        ).mappings()
        return [dict(row) for row in rows]

    def get_template(self, template_id: UUID) -> Row | None:
        return self._row(f"{_NEWEST} WHERE t.id = :id", id=template_id)

    def lock_template(self, template_id: UUID) -> Row | None:
        """Serializes changes to one template with each other and with the worker."""
        self._connection.execute(
            text("SELECT id FROM app.templates WHERE id = :id FOR UPDATE"), {"id": template_id}
        )
        return self.get_template(template_id)

    def live_status(self, template_id: UUID) -> str | None:
        """The status of the version the provider has, if it has one."""
        row = self._row(
            "SELECT status FROM app.template_versions WHERE template_id = :id"
            " AND provider_template_id IS NOT NULL AND status <> 'ARCHIVED'"
            " ORDER BY version DESC LIMIT 1",
            id=template_id,
        )
        return None if row is None else str(row["status"])

    def create_template(
        self,
        tenant_id: UUID,
        account_id: UUID,
        name: str,
        language: str,
        category: str,
        components: list[dict[str, Any]],
    ) -> Row:
        try:
            with self._connection.begin_nested():
                created = self._row(
                    "INSERT INTO app.templates (tenant_id, account_id, name, language)"
                    " VALUES (:tenant_id, :account_id, :name, :language)"
                    " RETURNING id",
                    tenant_id=tenant_id,
                    account_id=account_id,
                    name=name,
                    language=language,
                )
        except IntegrityError as exc:
            state = getattr(exc.orig, "sqlstate", None)
            if state == UNIQUE_VIOLATION:
                raise DuplicateTemplate from exc
            if state == FOREIGN_KEY_VIOLATION:
                raise UnknownAccount from exc
            raise
        if created is None:
            raise RuntimeError("INSERT ... RETURNING produced no row")
        template_id = UUID(str(created["id"]))
        self.add_version(tenant_id, template_id, category, components)
        row = self.get_template(template_id)
        if row is None:
            raise RuntimeError("the new template is not readable in its own transaction")
        return row

    def add_version(
        self, tenant_id: UUID, template_id: UUID, category: str, components: list[dict[str, Any]]
    ) -> None:
        self._connection.execute(
            text(
                "INSERT INTO app.template_versions"
                " (tenant_id, template_id, version, category, components)"
                " SELECT :tenant_id, :template_id, coalesce(max(version), 0) + 1, :category,"
                " CAST(:components AS jsonb)"
                " FROM app.template_versions WHERE template_id = :template_id"
            ),
            {
                "tenant_id": tenant_id,
                "template_id": template_id,
                "category": category,
                "components": json.dumps(components),
            },
        )

    def replace_draft(
        self, version_id: UUID, category: str, components: list[dict[str, Any]]
    ) -> None:
        """Only a draft that is not being submitted is rewritten in place."""
        self._connection.execute(
            text(
                "UPDATE app.template_versions SET components = CAST(:components AS jsonb),"
                " category = :category, updated_at = now()"
                " WHERE id = :id AND status = 'DRAFT' AND submission IS NULL"
            ),
            {"id": version_id, "category": category, "components": json.dumps(components)},
        )

    def archive_template(self, template_id: UUID) -> bool:
        changed = self._connection.execute(
            text(
                "UPDATE app.templates SET archived_at = now(), updated_at = now()"
                " WHERE id = :id AND archived_at IS NULL"
            ),
            {"id": template_id},
        ).rowcount
        return bool(changed)

    def account_is_usable(self, account_id: UUID) -> Row | None:
        return self._row(
            "SELECT id, status, mode FROM app.whatsapp_accounts WHERE id = :id", id=account_id
        )

    def _enqueue(self, sql: str, tenant_id: UUID, dedup_key: str, **params: Any) -> UUID:
        self._connection.execute(text(sql), {"tenant_id": tenant_id, "dedup": dedup_key, **params})
        job = self._connection.execute(
            text("SELECT id FROM app.outbox_jobs WHERE tenant_id = :t AND dedup_key = :d"),
            {"t": tenant_id, "d": dedup_key},
        ).scalar_one()
        return UUID(str(job))

    def submit_job(self, version_id: UUID) -> UUID:
        """The job that is already submitting this version."""
        job = self._connection.execute(
            text(
                "SELECT id FROM app.outbox_jobs WHERE template_version_id = :id"
                " ORDER BY created_at DESC LIMIT 1"
            ),
            {"id": version_id},
        ).scalar_one()
        return UUID(str(job))

    def enqueue_submit(self, tenant_id: UUID, version_id: UUID, dedup_key: str) -> UUID:
        self._connection.execute(
            text(
                "UPDATE app.template_versions SET submission = 'QUEUED', updated_at = now()"
                " WHERE id = :id AND status = 'DRAFT'"
            ),
            {"id": version_id},
        )
        return self._enqueue(
            "INSERT INTO app.outbox_jobs (tenant_id, kind, template_version_id, dedup_key)"
            " VALUES (:tenant_id, 'SUBMIT_TEMPLATE', :version_id, :dedup)"
            " ON CONFLICT (tenant_id, dedup_key) DO NOTHING",
            tenant_id,
            dedup_key,
            version_id=version_id,
        )

    def enqueue_sync(self, tenant_id: UUID, account_id: UUID, dedup_key: str) -> UUID:
        return self._enqueue(
            "INSERT INTO app.outbox_jobs (tenant_id, kind, account_id, dedup_key)"
            " VALUES (:tenant_id, 'SYNC_TEMPLATES', :account_id, :dedup)"
            " ON CONFLICT (tenant_id, dedup_key) DO NOTHING",
            tenant_id,
            dedup_key,
            account_id=account_id,
        )


class TemplateUnitOfWork(Protocol):
    def begin(
        self, principal: Principal, tenant_id: UUID
    ) -> AbstractContextManager[tuple[WorkspaceRepository, TemplateRepository]]: ...


class SqlTemplateUnitOfWork:
    """One transaction for membership, idempotency, audit and the template itself."""

    def __init__(self, database: Database) -> None:
        self._database = database

    @contextmanager
    def begin(
        self, principal: Principal, tenant_id: UUID
    ) -> Iterator[tuple[WorkspaceRepository, TemplateRepository]]:
        with self._database.transaction(principal, tenant_id) as connection:
            yield SqlWorkspaceRepository(connection, principal), SqlTemplateRepository(connection)
