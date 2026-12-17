"""Template persistence.

Every statement runs inside the caller's scoped transaction, so the policies from migration
0003 limit it to the selected workspace and the caller's role. A template is read together
with its newest version, which is the one a caller acts on; older versions stay as they
are, so a campaign can hold an immutable reference to the version it was built on.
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

# The newest version of each template, and the template's own columns.
_NEWEST = (
    "SELECT t.id, t.account_id, t.name, t.language, t.category, t.archived_at, t.created_at,"
    " v.id AS version_id, v.version, v.components, v.status, v.provider_template_id"
    " FROM app.templates t"
    " JOIN LATERAL ("
    "   SELECT id, version, components, status, provider_template_id"
    "   FROM app.template_versions w WHERE w.template_id = t.id"
    "   ORDER BY w.version DESC LIMIT 1"
    " ) v ON true"
)


class DuplicateTemplate(Exception):
    """This account already has a template with that name and language."""


class UnknownAccount(Exception):
    """The account does not exist in this workspace."""


class TemplateRepository(Protocol):
    def list_templates(self, after: Position | None, limit: int) -> Sequence[Row]: ...
    def get_template(self, template_id: UUID) -> Row | None: ...
    def find_template(self, account_id: UUID, name: str, language: str) -> Row | None: ...
    def create_template(
        self,
        tenant_id: UUID,
        account_id: UUID,
        name: str,
        language: str,
        category: str,
        components: list[dict[str, Any]],
    ) -> Row: ...
    def set_category(self, template_id: UUID, category: str) -> None: ...
    def replace_draft(self, version_id: UUID, components: list[dict[str, Any]]) -> None: ...
    def add_version(
        self, tenant_id: UUID, template_id: UUID, version: int, components: list[dict[str, Any]]
    ) -> Row: ...
    def archive_template(self, template_id: UUID) -> bool: ...
    def enqueue_submit(self, tenant_id: UUID, version_id: UUID, dedup_key: str) -> UUID: ...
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

    def find_template(self, account_id: UUID, name: str, language: str) -> Row | None:
        return self._row(
            f"{_NEWEST} WHERE t.account_id = :account AND t.name = :name"
            " AND t.language = :language",
            account=account_id,
            name=name,
            language=language,
        )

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
                    "INSERT INTO app.templates (tenant_id, account_id, name, language, category)"
                    " VALUES (:tenant_id, :account_id, :name, :language, :category)"
                    " RETURNING id",
                    tenant_id=tenant_id,
                    account_id=account_id,
                    name=name,
                    language=language,
                    category=category,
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
        self.add_version(tenant_id, template_id, 1, components)
        row = self.get_template(template_id)
        if row is None:
            raise RuntimeError("the new template is not readable in its own transaction")
        return row

    def add_version(
        self, tenant_id: UUID, template_id: UUID, version: int, components: list[dict[str, Any]]
    ) -> Row:
        row = self._row(
            "INSERT INTO app.template_versions"
            " (tenant_id, template_id, version, components)"
            " VALUES (:tenant_id, :template_id, :version, CAST(:components AS jsonb))"
            " RETURNING id, version",
            tenant_id=tenant_id,
            template_id=template_id,
            version=version,
            components=json.dumps(components),
        )
        if row is None:
            raise RuntimeError("INSERT ... RETURNING produced no row")
        return row

    def set_category(self, template_id: UUID, category: str) -> None:
        self._connection.execute(
            text(
                "UPDATE app.templates SET category = :category, updated_at = now()"
                " WHERE id = :id AND category <> :category"
            ),
            {"id": template_id, "category": category},
        )

    def replace_draft(self, version_id: UUID, components: list[dict[str, Any]]) -> None:
        """Only a draft is rewritten in place; a submitted version is never edited."""
        self._connection.execute(
            text(
                "UPDATE app.template_versions SET components = CAST(:components AS jsonb),"
                " updated_at = now() WHERE id = :id AND status = 'DRAFT'"
            ),
            {"id": version_id, "components": json.dumps(components)},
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
            "SELECT id, status FROM app.whatsapp_accounts WHERE id = :id", id=account_id
        )

    def _enqueue(self, sql: str, tenant_id: UUID, dedup_key: str, **params: Any) -> UUID:
        self._connection.execute(text(sql), {"tenant_id": tenant_id, "dedup": dedup_key, **params})
        job = self._connection.execute(
            text("SELECT id FROM app.outbox_jobs WHERE tenant_id = :t AND dedup_key = :d"),
            {"t": tenant_id, "d": dedup_key},
        ).scalar_one()
        return UUID(str(job))

    def enqueue_submit(self, tenant_id: UUID, version_id: UUID, dedup_key: str) -> UUID:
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
