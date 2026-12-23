"""Inbox persistence (Sprint 4 slice 4.2).

Every statement runs inside the caller's scoped transaction, so the policies of migration
0010 limit it to the selected workspace and to owners, admins and operators. A
conversation's history is every message between its account and its contact, campaign
messages included; the read mark and unread counts use the time a message was recorded.
"""

import json
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import Connection, text

from app.core.consent import latest_first
from app.core.pagination import Position
from app.core.security import Principal
from app.db.session import Database
from app.repositories.workspaces import Row, SqlWorkspaceRepository, WorkspaceRepository

_SAME_PAIR = (
    "m.tenant_id = v.tenant_id AND m.account_id = v.account_id AND m.contact_id = v.contact_id"
)
_UNREAD = (
    f"{_SAME_PAIR} AND m.direction = 'INBOUND'"
    " AND m.created_at > coalesce(v.last_read_at, '-infinity'::timestamptz)"
)
_CONVERSATION = (  # constant fragments only
    "v.id, v.contact_id, v.account_id, v.status, v.last_inbound_at, v.assigned_user_id,"  # noqa: S608
    " v.tags, v.last_read_at, v.created_at, k.full_name AS contact_name,"
    " coalesce(v.last_inbound_at, v.created_at) AS sort_at,"
    f" (SELECT count(*) FROM app.messages m WHERE {_UNREAD}) AS unread_count,"
    " (SELECT max(coalesce(m.received_at, m.created_at)) FROM app.messages m"
    f"   WHERE {_SAME_PAIR}) AS last_message_at"
)
_FROM = (
    "FROM app.conversations v"
    " JOIN app.contacts k ON k.tenant_id = v.tenant_id AND k.id = v.contact_id"
)
_MESSAGE = (
    "m.id, m.direction, m.status, m.provider_message_id, m.created_at, m.last_error_code,"
    " m.contact_id, k.full_name AS contact_name,"
    " coalesce(m.payload ->> 'body', m.payload ->> 'text') AS body"
)


def _literal(q: str) -> str:
    """A literal search: the person's % and _ match themselves."""
    return q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")


class InboxRepository(Protocol):
    def list_conversations(
        self,
        user_id: UUID,
        after: Position | None,
        limit: int,
        filters: dict[str, Any],
    ) -> Sequence[Row]: ...
    def get_conversation(self, conversation_id: UUID, lock: bool = False) -> Row | None: ...
    def update_conversation(self, conversation_id: UUID, values: dict[str, Any]) -> None: ...
    def mark_read(self, conversation_id: UUID) -> None: ...
    def member_role(self, user_id: UUID) -> str | None: ...
    def history(self, conversation: Row, after: Position | None, limit: int) -> Sequence[Row]: ...
    def notes(self, conversation_id: UUID, after: Position | None, limit: int) -> Sequence[Row]: ...
    def add_note(self, tenant_id: UUID, conversation_id: UUID, author: UUID, body: str) -> Row: ...
    def account(self, account_id: UUID) -> Row | None: ...
    def latest_consent(self, contact_id: UUID, scopes: Sequence[str]) -> str | None: ...
    def template_version(self, version_id: UUID) -> Row | None: ...
    def current_limit(self, at: datetime) -> Row | None: ...
    def rate(
        self, mode: str, category: str, currency: str, country: str | None, at: datetime
    ) -> Row | None: ...
    def add_reply(self, tenant_id: UUID, conversation: Row, payload: dict[str, Any]) -> Row: ...


class SqlInboxRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def _row(self, sql: str, **params: Any) -> Row | None:
        row = self._connection.execute(text(sql), params).mappings().first()
        return None if row is None else dict(row)

    def _rows(self, sql: str, **params: Any) -> Sequence[Row]:
        return [dict(row) for row in self._connection.execute(text(sql), params).mappings()]

    def list_conversations(
        self,
        user_id: UUID,
        after: Position | None,
        limit: int,
        filters: dict[str, Any],
    ) -> Sequence[Row]:
        clauses = ["true"]
        params: dict[str, Any] = {"limit": limit}
        if after is not None:
            clauses.append(
                "(coalesce(v.last_inbound_at, v.created_at), v.id) < (:after_at, :after_id)"
            )
            params |= {"after_at": after[0], "after_id": after[1]}
        if filters.get("status") is not None:
            clauses.append("v.status = :status")
            params["status"] = filters["status"]
        if filters.get("assigned") == "me":
            clauses.append("v.assigned_user_id = :user_id")
            params["user_id"] = user_id
        elif filters.get("assigned") == "none":
            clauses.append("v.assigned_user_id IS NULL")
        if filters.get("unread"):
            clauses.append(f"EXISTS (SELECT 1 FROM app.messages m WHERE {_UNREAD})")  # noqa: S608
        if filters.get("q") is not None:
            clauses.append(r"k.full_name ILIKE '%' || :q || '%' ESCAPE '\'")
            params["q"] = _literal(filters["q"])
        return self._rows(
            f"SELECT {_CONVERSATION} {_FROM} WHERE {' AND '.join(clauses)}"
            " ORDER BY coalesce(v.last_inbound_at, v.created_at) DESC, v.id DESC LIMIT :limit",
            **params,
        )

    def get_conversation(self, conversation_id: UUID, lock: bool = False) -> Row | None:
        return self._row(
            f"SELECT {_CONVERSATION}, k.phone_e164 {_FROM} WHERE v.id = :id"
            + (" FOR UPDATE OF v" if lock else ""),
            id=conversation_id,
        )

    def update_conversation(self, conversation_id: UUID, values: dict[str, Any]) -> None:
        # Column names come from the service's fixed list, never from the request.
        assignments = ", ".join(f"{name} = :{name}" for name in values)
        self._connection.execute(
            text(
                f"UPDATE app.conversations SET {assignments}, updated_at = now()"  # noqa: S608
                " WHERE id = :id"
            ),
            {**values, "id": conversation_id},
        )

    def mark_read(self, conversation_id: UUID) -> None:
        self._connection.execute(
            text(
                "UPDATE app.conversations SET last_read_at = now(), updated_at = now()"
                " WHERE id = :id"
            ),
            {"id": conversation_id},
        )

    def member_role(self, user_id: UUID) -> str | None:
        role = self._connection.execute(
            text(
                "SELECT role FROM app.tenant_members WHERE tenant_id = app.current_tenant_id()"
                " AND user_id = :user_id AND status = 'ACTIVE'"
            ),
            {"user_id": user_id},
        ).scalar()
        return None if role is None else str(role)

    def history(self, conversation: Row, after: Position | None, limit: int) -> Sequence[Row]:
        params: dict[str, Any] = {
            "account": conversation["account_id"],
            "contact": conversation["contact_id"],
            "limit": limit,
        }
        clause = ""
        if after is not None:
            clause = " AND (m.created_at, m.id) < (:after_at, :after_id)"
            params |= {"after_at": after[0], "after_id": after[1]}
        # Newest first; a page shows the latest messages, and older ones follow the cursor.
        return self._rows(
            f"SELECT {_MESSAGE} FROM app.messages m"  # noqa: S608 - constant columns
            " JOIN app.contacts k ON k.tenant_id = m.tenant_id AND k.id = m.contact_id"
            f" WHERE m.account_id = :account AND m.contact_id = :contact{clause}"
            " ORDER BY m.created_at DESC, m.id DESC LIMIT :limit",
            **params,
        )

    def notes(self, conversation_id: UUID, after: Position | None, limit: int) -> Sequence[Row]:
        params: dict[str, Any] = {"id": conversation_id, "limit": limit}
        clause = ""
        if after is not None:
            clause = " AND (n.created_at, n.id) > (:after_at, :after_id)"
            params |= {"after_at": after[0], "after_id": after[1]}
        return self._rows(
            "SELECT n.id, n.body, n.author_user_id, n.created_at,"  # noqa: S608
            " p.display_name AS author_name FROM app.conversation_notes n"
            " LEFT JOIN app.profiles p ON p.user_id = n.author_user_id"
            f" WHERE n.conversation_id = :id{clause} ORDER BY n.created_at, n.id LIMIT :limit",
            **params,
        )

    def add_note(self, tenant_id: UUID, conversation_id: UUID, author: UUID, body: str) -> Row:
        row = self._row(
            "INSERT INTO app.conversation_notes (tenant_id, conversation_id, author_user_id, body)"
            " VALUES (:tenant_id, :conversation_id, :author, :body)"
            " RETURNING id, body, author_user_id, created_at",
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            author=author,
            body=body,
        )
        if row is None:
            raise RuntimeError("the note was not stored")
        return row

    def account(self, account_id: UUID) -> Row | None:
        return self._row(
            "SELECT id, status, mode FROM app.whatsapp_accounts WHERE id = :id", id=account_id
        )

    def latest_consent(self, contact_id: UUID, scopes: Sequence[str]) -> str | None:
        action = self._connection.execute(
            text(
                "SELECT k.action FROM app.contact_consents k"  # noqa: S608 - constant order
                f" WHERE k.contact_id = :id AND k.scope = ANY(:scopes)"
                f" ORDER BY {latest_first('k')} LIMIT 1"
            ),
            {"id": contact_id, "scopes": list(scopes)},
        ).scalar()
        return None if action is None else str(action)

    def template_version(self, version_id: UUID) -> Row | None:
        return self._row(
            "SELECT v.id, v.status, v.components, v.category, t.account_id, t.name, t.language,"
            " t.archived_at FROM app.template_versions v"
            " JOIN app.templates t ON t.tenant_id = v.tenant_id AND t.id = v.template_id"
            " WHERE v.id = :id",
            id=version_id,
        )

    def current_limit(self, at: datetime) -> Row | None:
        return self._row(
            "SELECT id, currency, limit_minor, reserved_minor, settled_minor"
            " FROM app.workspace_limits WHERE period_start <= :at AND :at < period_end"
            " ORDER BY period_start DESC LIMIT 1",
            at=at,
        )

    def rate(
        self, mode: str, category: str, currency: str, country: str | None, at: datetime
    ) -> Row | None:
        return self._row(
            "SELECT id, amount FROM app.pricing_rates"
            " WHERE mode = :mode AND category = :category AND currency = :currency"
            " AND country IN (:country, '*') AND effective_from <= :at"
            " AND (effective_to IS NULL OR effective_to > :at)"
            " ORDER BY (country = '*') LIMIT 1",
            mode=mode,
            category=category,
            currency=currency,
            country=country or "",
            at=at,
        )

    def add_reply(self, tenant_id: UUID, conversation: Row, payload: dict[str, Any]) -> Row:
        """The reply and its one job, in the caller's transaction, before any network call."""
        row = self._row(
            "INSERT INTO app.messages AS m (tenant_id, account_id, contact_id, conversation_id,"
            " direction, status, payload) VALUES (:tenant_id, :account_id, :contact_id, :id,"
            " 'OUTBOUND', 'PENDING', CAST(:payload AS jsonb))"
            " RETURNING m.id, m.direction, m.status, m.provider_message_id, m.created_at,"
            " m.last_error_code, m.contact_id, coalesce(m.payload ->> 'body', '') AS body",
            tenant_id=tenant_id,
            account_id=conversation["account_id"],
            contact_id=conversation["contact_id"],
            id=conversation["id"],
            payload=json.dumps(payload),
        )
        if row is None:
            raise RuntimeError("the reply was not stored")
        self._connection.execute(
            text(
                "INSERT INTO app.outbox_jobs (tenant_id, kind, message_id, dedup_key)"
                " VALUES (:tenant_id, 'SEND_MESSAGE', :id, 'reply:' || CAST(:id AS text))"
            ),
            {"tenant_id": tenant_id, "id": row["id"]},
        )
        return {**row, "contact_name": conversation["contact_name"]}


class InboxUnitOfWork(Protocol):
    def begin(
        self, principal: Principal, tenant_id: UUID
    ) -> AbstractContextManager[tuple[WorkspaceRepository, InboxRepository]]: ...


class SqlInboxUnitOfWork:
    """One transaction for membership, idempotency, audit and the inbox itself."""

    def __init__(self, database: Database) -> None:
        self._database = database

    @contextmanager
    def begin(
        self, principal: Principal, tenant_id: UUID
    ) -> Iterator[tuple[WorkspaceRepository, InboxRepository]]:
        with self._database.transaction(principal, tenant_id) as connection:
            yield SqlWorkspaceRepository(connection, principal), SqlInboxRepository(connection)
