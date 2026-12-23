"""Campaign persistence (Sprint 3 slice 3.1).

Every statement runs inside the caller's scoped transaction, so the policies of migration
0007 limit it to the selected workspace and the caller's role.
"""

import json
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID, uuid4

from sqlalchemy import Connection, text

from app.core.consent import latest_first
from app.core.pagination import Position
from app.core.security import Principal
from app.db.session import Database
from app.repositories.workspaces import Row, SqlWorkspaceRepository, WorkspaceRepository

_CAMPAIGN = (
    "c.id, c.name, c.account_id, c.template_version_id, c.purpose, c.audience_filter,"
    " c.variable_mapping, c.budget_minor, c.currency, c.status, c.revision, c.schedule_at,"
    " c.preview_hash, c.approved_at, c.created_at, c.status_reason, c.launched_at,"
    " c.completed_at,"
    " coalesce((SELECT array_agg(g.group_id ORDER BY g.created_at, g.group_id)"
    "   FROM app.campaign_groups g WHERE g.campaign_id = c.id), '{}') AS group_ids"
)
_LIMIT = (
    "id, period_start, period_end, currency, limit_minor, reserved_minor, settled_minor,"
    " frequency_cap, timezone, quiet_hours"
)


class CampaignRepository(Protocol):
    def timezone(self, tenant_id: UUID) -> str: ...
    def list_campaigns(
        self, after: Position | None, limit: int, status: str | None, q: str | None
    ) -> Sequence[Row]: ...
    def get_campaign(self, campaign_id: UUID, lock: bool = False) -> Row | None: ...
    def create_campaign(self, tenant_id: UUID, values: dict[str, Any], user_id: UUID) -> UUID: ...
    def update_campaign(self, campaign_id: UUID, values: dict[str, Any]) -> None: ...
    def set_groups(self, tenant_id: UUID, campaign_id: UUID, group_ids: list[UUID]) -> None: ...
    def count_groups(self, group_ids: list[UUID]) -> int: ...
    def account(self, account_id: UUID) -> Row | None: ...
    def template_version(self, version_id: UUID) -> Row | None: ...
    def audience(
        self, campaign_id: UUID, account_id: UUID, purpose: str, since: datetime, limit: int
    ) -> Sequence[Row]: ...
    def rates(self, mode: str, category: str, currency: str, at: datetime) -> Sequence[Row]: ...
    def add_quote(self, tenant_id: UUID, campaign_id: UUID, values: dict[str, Any]) -> Row: ...
    def get_quote(self, quote_id: UUID) -> Row | None: ...
    def set_preview(self, campaign_id: UUID, preview_hash: str | None) -> None: ...
    def freeze_recipients(
        self, tenant_id: UUID, campaign_id: UUID, revision: int, rows: list[dict[str, Any]]
    ) -> None: ...
    def confirm(self, campaign_id: UUID, budget_minor: int, user_id: UUID) -> None: ...
    def reopen(self, campaign_id: UUID) -> None: ...
    def has_messages(self, campaign_id: UUID) -> bool: ...
    def current_limit(self, period_start: datetime) -> Row | None: ...
    def save_limit(self, tenant_id: UUID, values: dict[str, Any], user_id: UUID) -> Row: ...
    def transition(
        self, campaign_id: UUID, status: str, reason: str | None, schedule_at: datetime | None
    ) -> None: ...
    def enqueue_run(
        self, tenant_id: UUID, campaign_id: UUID, available_at: datetime | None
    ) -> None: ...
    def message_counts(self, campaign_id: UUID) -> dict[str, int]: ...
    def results(self, campaign_id: UUID, after: Position | None, limit: int) -> Sequence[Row]: ...


class SqlCampaignRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    def _row(self, sql: str, **params: Any) -> Row | None:
        row = self._connection.execute(text(sql), params).mappings().first()
        return None if row is None else dict(row)

    def _rows(self, sql: str, **params: Any) -> Sequence[Row]:
        return [dict(row) for row in self._connection.execute(text(sql), params).mappings()]

    def timezone(self, tenant_id: UUID) -> str:
        return str(
            self._connection.execute(
                text("SELECT timezone FROM app.tenants WHERE id = :id"), {"id": tenant_id}
            ).scalar_one()
        )

    def list_campaigns(
        self, after: Position | None, limit: int, status: str | None, q: str | None
    ) -> Sequence[Row]:
        clauses = ["true"]
        params: dict[str, Any] = {"limit": limit}
        if after is not None:
            clauses.append("(c.created_at, c.id) < (:after_at, :after_id)")
            params |= {"after_at": after[0], "after_id": after[1]}
        if status is not None:
            clauses.append("c.status = :status")
            params["status"] = status
        if q is not None:
            # A literal search: the person's % and _ match themselves.
            clauses.append(r"c.name ILIKE '%' || :q || '%' ESCAPE '\'")
            params["q"] = q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
        return self._rows(
            f"SELECT {_CAMPAIGN} FROM app.campaigns c WHERE {' AND '.join(clauses)}"  # noqa: S608
            " ORDER BY c.created_at DESC, c.id DESC LIMIT :limit",
            **params,
        )

    def get_campaign(self, campaign_id: UUID, lock: bool = False) -> Row | None:
        suffix = " FOR UPDATE OF c" if lock else ""
        return self._row(
            f"SELECT {_CAMPAIGN} FROM app.campaigns c WHERE c.id = :id{suffix}",  # noqa: S608
            id=campaign_id,
        )

    def create_campaign(self, tenant_id: UUID, values: dict[str, Any], user_id: UUID) -> UUID:
        return UUID(
            str(
                self._connection.execute(
                    text(
                        "INSERT INTO app.campaigns (tenant_id, account_id, template_version_id,"
                        " name, purpose, audience_filter, variable_mapping, currency,"
                        " budget_minor, created_by) VALUES (:tenant_id, :account_id,"
                        " :template_version_id, :name, :purpose,"
                        " CAST(:audience_filter AS jsonb), CAST(:variable_mapping AS jsonb),"
                        " :currency, :budget_minor, :user_id) RETURNING id"
                    ),
                    {**_encoded(values), "tenant_id": tenant_id, "user_id": user_id},
                ).scalar_one()
            )
        )

    def update_campaign(self, campaign_id: UUID, values: dict[str, Any]) -> None:
        self._connection.execute(
            text(
                "UPDATE app.campaigns SET account_id = :account_id,"
                " template_version_id = :template_version_id, name = :name, purpose = :purpose,"
                " audience_filter = CAST(:audience_filter AS jsonb),"
                " variable_mapping = CAST(:variable_mapping AS jsonb), currency = :currency,"
                " budget_minor = :budget_minor, revision = revision + 1, preview_hash = NULL,"
                " updated_at = now() WHERE id = :id"
            ),
            {**_encoded(values), "id": campaign_id},
        )

    def set_groups(self, tenant_id: UUID, campaign_id: UUID, group_ids: list[UUID]) -> None:
        self._connection.execute(
            text("DELETE FROM app.campaign_groups WHERE campaign_id = :id"), {"id": campaign_id}
        )
        for group_id in dict.fromkeys(group_ids):
            self._connection.execute(
                text(
                    "INSERT INTO app.campaign_groups (tenant_id, campaign_id, group_id)"
                    " VALUES (:tenant_id, :campaign_id, :group_id)"
                ),
                {"tenant_id": tenant_id, "campaign_id": campaign_id, "group_id": group_id},
            )

    def count_groups(self, group_ids: list[UUID]) -> int:
        if not group_ids:
            return 0
        return int(
            self._connection.execute(
                text("SELECT count(*) FROM app.contact_groups WHERE id = ANY(:ids)"),
                {"ids": list(dict.fromkeys(group_ids))},
            ).scalar_one()
        )

    def account(self, account_id: UUID) -> Row | None:
        return self._row(
            "SELECT id, status, mode FROM app.whatsapp_accounts WHERE id = :id", id=account_id
        )

    def template_version(self, version_id: UUID) -> Row | None:
        return self._row(
            "SELECT v.id, v.status, v.category, v.components, t.account_id, t.archived_at"
            " FROM app.template_versions v"
            " JOIN app.templates t ON t.tenant_id = v.tenant_id AND t.id = v.template_id"
            " WHERE v.id = :id",
            id=version_id,
        )

    def audience(
        self, campaign_id: UUID, account_id: UUID, purpose: str, since: datetime, limit: int
    ) -> Sequence[Row]:
        """Each contact of the chosen groups once, with what eligibility needs: its latest
        consent event for this purpose or ALL (the consent reducer's order), whether the
        provider knows it by a user ID, and its recent campaign messages."""
        return self._rows(
            "WITH members AS ("  # noqa: S608 - the ORDER BY is a constant from consent.py
            "  SELECT gm.contact_id, count(*) AS memberships"
            "  FROM app.campaign_groups cg"
            "  JOIN app.contact_group_members gm"
            "    ON gm.tenant_id = cg.tenant_id AND gm.group_id = cg.group_id"
            "  WHERE cg.campaign_id = :campaign GROUP BY gm.contact_id"
            ")"
            " SELECT c.id, c.full_name, c.email, c.external_reference, c.custom_attributes,"
            " c.phone_e164, c.status, m.memberships,"
            " EXISTS (SELECT 1 FROM app.contact_identities i WHERE i.tenant_id = c.tenant_id"
            "   AND i.contact_id = c.id AND i.account_id = :account"
            "   AND i.kind = 'PROVIDER_USER_ID') AS has_user_id,"
            " (SELECT k.action FROM app.contact_consents k WHERE k.tenant_id = c.tenant_id"
            "   AND k.contact_id = c.id AND k.scope IN ('ALL', :purpose)"
            f"   ORDER BY {latest_first('k')} LIMIT 1) AS consent,"
            # The frequency cap counts what dispatch counts (D27): messages of other
            # campaigns that reached a send attempt in the window, whatever came of it.
            " (SELECT count(DISTINCT x.id) FROM app.messages x"
            "   JOIN app.message_attempts a ON a.tenant_id = x.tenant_id AND a.message_id = x.id"
            "   WHERE x.tenant_id = c.tenant_id AND x.contact_id = c.id"
            "   AND x.campaign_id IS NOT NULL AND x.campaign_id <> :campaign"
            "   AND a.attempt_no = 1 AND a.started_at > :since) AS recent"
            " FROM members m JOIN app.contacts c ON c.id = m.contact_id"
            " ORDER BY c.created_at, c.id LIMIT :limit",
            campaign=campaign_id,
            account=account_id,
            purpose=purpose,
            since=since,
            limit=limit,
        )

    def rates(self, mode: str, category: str, currency: str, at: datetime) -> Sequence[Row]:
        return self._rows(
            "SELECT id, country, amount, version FROM app.pricing_rates"
            " WHERE mode = :mode AND category = :category AND currency = :currency"
            " AND effective_from <= :at AND (effective_to IS NULL OR effective_to > :at)",
            mode=mode,
            category=category,
            currency=currency,
            at=at,
        )

    def add_quote(self, tenant_id: UUID, campaign_id: UUID, values: dict[str, Any]) -> Row:
        row = self._row(
            "INSERT INTO app.campaign_quotes (tenant_id, campaign_id, revision, currency,"
            " estimated_minor, rate_version, recipient_count, expires_at, is_mock)"
            " VALUES (:tenant_id, :campaign_id, :revision, :currency, :estimated_minor,"
            " :rate_version, :recipient_count, :expires_at, :is_mock)"
            " RETURNING id, campaign_id, revision, currency, estimated_minor, rate_version,"
            " recipient_count, expires_at, is_mock",
            **values,
            tenant_id=tenant_id,
            campaign_id=campaign_id,
        )
        if row is None:
            raise RuntimeError("the new row is not readable in its own transaction")
        return row

    def get_quote(self, quote_id: UUID) -> Row | None:
        return self._row(
            "SELECT id, campaign_id, revision, currency, estimated_minor, rate_version,"
            " recipient_count, expires_at, is_mock FROM app.campaign_quotes WHERE id = :id",
            id=quote_id,
        )

    def set_preview(self, campaign_id: UUID, preview_hash: str | None) -> None:
        self._connection.execute(
            text(
                "UPDATE app.campaigns SET preview_hash = :hash, updated_at = now() WHERE id = :id"
            ),
            {"hash": preview_hash, "id": campaign_id},
        )

    def freeze_recipients(
        self, tenant_id: UUID, campaign_id: UUID, revision: int, rows: list[dict[str, Any]]
    ) -> None:
        if not rows:
            return
        self._connection.execute(
            text(
                "INSERT INTO app.campaign_recipients (tenant_id, campaign_id, contact_id,"
                " snapshot_revision, variables, eligibility, skip_reason)"
                " VALUES (:tenant_id, :campaign_id, :contact_id, :revision,"
                " CAST(:variables AS jsonb), :eligibility, :skip_reason)"
            ),
            [
                {
                    "tenant_id": tenant_id,
                    "campaign_id": campaign_id,
                    "revision": revision,
                    "contact_id": row["contact_id"],
                    "variables": json.dumps(row["variables"]),
                    "eligibility": "EXCLUDED" if row["reason"] else "ELIGIBLE",
                    "skip_reason": row["reason"],
                }
                for row in rows
            ],
        )

    def confirm(self, campaign_id: UUID, budget_minor: int, user_id: UUID) -> None:
        self._connection.execute(
            text(
                "UPDATE app.campaigns SET status = 'READY', budget_minor = :budget,"
                " approved_by = :user_id, approved_at = now(), updated_at = now()"
                " WHERE id = :id"
            ),
            {"budget": budget_minor, "user_id": user_id, "id": campaign_id},
        )

    def reopen(self, campaign_id: UUID) -> None:
        self._connection.execute(
            text(
                "UPDATE app.campaigns SET status = 'DRAFT', revision = revision + 1,"
                " preview_hash = NULL, approved_by = NULL, approved_at = NULL,"
                " schedule_at = NULL, updated_at = now() WHERE id = :id"
            ),
            {"id": campaign_id},
        )

    def has_messages(self, campaign_id: UUID) -> bool:
        return bool(
            self._connection.execute(
                text("SELECT EXISTS (SELECT 1 FROM app.messages WHERE campaign_id = :id)"),
                {"id": campaign_id},
            ).scalar_one()
        )

    def current_limit(self, period_start: datetime) -> Row | None:
        return self._row(
            f"SELECT {_LIMIT} FROM app.workspace_limits WHERE period_start = :start"  # noqa: S608
            " ORDER BY updated_at DESC LIMIT 1",
            start=period_start,
        )

    def save_limit(self, tenant_id: UUID, values: dict[str, Any], user_id: UUID) -> Row:
        row = self._row(
            "INSERT INTO app.workspace_limits"  # noqa: S608 - constant column list
            " (tenant_id, period_start, period_end, currency,"
            " limit_minor, frequency_cap, timezone, quiet_hours, updated_by)"
            " VALUES (:tenant_id, :period_start, :period_end, :currency, :limit_minor,"
            " :frequency_cap, :timezone, CAST(:quiet_hours AS jsonb), :user_id)"
            " ON CONFLICT (tenant_id, period_start, currency) DO UPDATE SET"
            " limit_minor = EXCLUDED.limit_minor, frequency_cap = EXCLUDED.frequency_cap,"
            " quiet_hours = EXCLUDED.quiet_hours, updated_by = EXCLUDED.updated_by,"
            f" updated_at = now() RETURNING {_LIMIT}",
            **{**values, "quiet_hours": json.dumps(values["quiet_hours"])},
            tenant_id=tenant_id,
            user_id=user_id,
        )
        if row is None:
            raise RuntimeError("the new row is not readable in its own transaction")
        return row

    def transition(
        self, campaign_id: UUID, status: str, reason: str | None, schedule_at: datetime | None
    ) -> None:
        """Moves a campaign; the final statuses also stamp completed_at (migration 0008)."""
        self._connection.execute(
            text(
                "UPDATE app.campaigns SET status = CAST(:status AS text),"
                " status_reason = :reason, schedule_at = :schedule_at, updated_at = now(),"
                " completed_at = CASE WHEN CAST(:status AS text) IN"
                " ('COMPLETED', 'COMPLETED_WITH_ERRORS', 'CANCELLED', 'FAILED')"
                " THEN now() END WHERE id = :id"
            ),
            {"status": status, "reason": reason, "schedule_at": schedule_at, "id": campaign_id},
        )

    def enqueue_run(
        self, tenant_id: UUID, campaign_id: UUID, available_at: datetime | None
    ) -> None:
        """The worker writes the messages (D32); every transition that needs it gets a job
        of its own, and the worker reads the campaign's state when it runs. No time means
        now by the database's clock, which is the one the queue is claimed by."""
        self._connection.execute(
            text(
                "INSERT INTO app.outbox_jobs (tenant_id, kind, campaign_id, dedup_key,"
                " available_at) VALUES (:tenant_id, 'RUN_CAMPAIGN', :campaign_id, :dedup,"
                " coalesce(CAST(:at AS timestamptz), now()))"
            ),
            {
                "tenant_id": tenant_id,
                "campaign_id": campaign_id,
                "dedup": f"run:{campaign_id}:{uuid4()}",
                "at": available_at,
            },
        )

    def message_counts(self, campaign_id: UUID) -> dict[str, int]:
        rows = self._connection.execute(
            text(
                "SELECT status, count(*) FROM app.messages WHERE campaign_id = :id GROUP BY status"
            ),
            {"id": campaign_id},
        )
        return {str(status): int(count) for status, count in rows}

    def results(self, campaign_id: UUID, after: Position | None, limit: int) -> Sequence[Row]:
        """Oldest first, as the messages were written; the name, never the number (D30)."""
        where = " AND (m.created_at, m.id) > (:after_at, :after_id)" if after else ""
        return self._rows(
            "SELECT m.id, m.direction, m.status, m.provider_message_id,"  # noqa: S608 - fixed
            " m.payload ->> 'body' AS body, m.created_at, m.last_error_code,"
            " m.contact_id, c.full_name AS contact_name"
            " FROM app.messages m"
            " JOIN app.contacts c ON c.tenant_id = m.tenant_id AND c.id = m.contact_id"
            f" WHERE m.campaign_id = :id{where} ORDER BY m.created_at, m.id LIMIT :limit",
            id=campaign_id,
            after_at=after[0] if after else None,
            after_id=after[1] if after else None,
            limit=limit,
        )


def _encoded(values: dict[str, Any]) -> dict[str, Any]:
    return {
        **values,
        "audience_filter": json.dumps(values.get("audience_filter") or {}),
        "variable_mapping": json.dumps(values["variable_mapping"]),
    }


class CampaignUnitOfWork(Protocol):
    def begin(
        self, principal: Principal, tenant_id: UUID
    ) -> AbstractContextManager[tuple[WorkspaceRepository, CampaignRepository]]: ...


class SqlCampaignUnitOfWork:
    """One transaction for membership, idempotency, audit and the campaign itself."""

    def __init__(self, database: Database) -> None:
        self._database = database

    @contextmanager
    def begin(
        self, principal: Principal, tenant_id: UUID
    ) -> Iterator[tuple[WorkspaceRepository, CampaignRepository]]:
        with self._database.transaction(principal, tenant_id) as connection:
            yield SqlWorkspaceRepository(connection, principal), SqlCampaignRepository(connection)
