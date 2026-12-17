"""How the worker records template submissions and syncs (FR-07, D20).

The provider holds one template per name and language and keeps its ID across edits, so
several of our versions can carry that ID. The live version is the newest one that has an ID
and is not ARCHIVED; a version replaced by an accepted edit becomes ARCHIVED.
"""

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any, get_args
from uuid import UUID

from sqlalchemy import Connection, text
from sqlalchemy.exc import DataError, IntegrityError

from app.integrations.whatsapp.base import ProviderTemplate
from app.schemas.templates import TemplateCategory

CATEGORIES = frozenset(get_args(TemplateCategory.__value__))

_LIVE = (
    "SELECT id, provider_template_id, category FROM app.template_versions"
    " WHERE template_id = :template AND provider_template_id IS NOT NULL"
    " AND status <> 'ARCHIVED' ORDER BY version DESC LIMIT 1"
)


def _row(connection: Connection, sql: str, **params: Any) -> dict[str, Any] | None:
    row = connection.execute(text(sql), params).mappings().first()
    return None if row is None else dict(row)


def live_version(connection: Connection, template_id: UUID) -> dict[str, Any] | None:
    return _row(connection, _LIVE, template=template_id)


def set_submission(connection: Connection, version_id: UUID, value: str | None) -> None:
    connection.execute(
        text(
            "UPDATE app.template_versions SET submission = :value, updated_at = now()"
            " WHERE id = :id AND status = 'DRAFT'"
        ),
        {"value": value, "id": version_id},
    )


def abandon_submission(connection: Connection, job_id: UUID) -> None:
    """The job gave up. A version that was never sent is a plain draft again; one that may
    have been sent stays UNKNOWN until a sync settles it."""
    connection.execute(
        text(
            "UPDATE app.template_versions v SET updated_at = now(), submission ="
            " CASE WHEN v.submission IN ('SENDING', 'UNKNOWN') THEN 'UNKNOWN' END"
            " FROM app.outbox_jobs j WHERE j.id = :job AND v.tenant_id = j.tenant_id"
            " AND v.id = j.template_version_id AND v.submission IS NOT NULL"
        ),
        {"job": job_id},
    )


def record_taken(
    connection: Connection,
    template_id: UUID,
    version_id: UUID,
    provider_template_id: str,
    status: str,
    raw: str,
) -> bool:
    """The provider has this version, which replaces the live one. False if the version is no
    longer waiting for an answer, in which case nothing changes."""
    taken = connection.execute(
        text(
            "UPDATE app.template_versions SET provider_template_id = :provider,"
            " status = :status, provider_status_raw = :raw, submission = NULL,"
            " synced_at = now(), updated_at = now()"
            " WHERE id = :id AND submission IN ('SENDING', 'UNKNOWN')"
        ),
        {"provider": provider_template_id, "status": status, "raw": raw, "id": version_id},
    ).rowcount
    if taken:
        connection.execute(
            text(
                "UPDATE app.template_versions SET status = 'ARCHIVED', updated_at = now()"
                " WHERE template_id = :template AND id <> :id"
                " AND provider_template_id IS NOT NULL AND status <> 'ARCHIVED'"
            ),
            {"template": template_id, "id": version_id},
        )
    return bool(taken)


def _without_examples(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _without_examples(v) for k, v in value.items() if k != "example"}
    if isinstance(value, list):
        return [_without_examples(item) for item in value]
    return value


def same_wording(ours: Sequence[Any], theirs: Sequence[Any]) -> bool:
    """Ignores component order and samples, which are for the reviewer and not the recipient."""

    def canonical(components: Sequence[Any]) -> list[str]:
        return sorted(json.dumps(_without_examples(item), sort_keys=True) for item in components)

    return canonical(ours) == canonical(theirs)


def _record(
    connection: Connection,
    tenant_id: UUID,
    account_id: UUID,
    found: ProviderTemplate,
    read_at: datetime,
) -> None:
    category = found.category if found.category in CATEGORIES else None
    template = _row(
        connection,
        "SELECT id FROM app.templates WHERE account_id = :account AND name = :name"
        " AND language = :language FOR UPDATE",
        account=account_id,
        name=found.name,
        language=found.language,
    )
    if template is None:
        template = _row(
            connection,
            "INSERT INTO app.templates (tenant_id, account_id, name, language)"
            " VALUES (:tenant, :account, :name, :language) RETURNING id",
            tenant=tenant_id,
            account=account_id,
            name=found.name,
            language=found.language,
        )
        if template is None:
            raise RuntimeError("INSERT ... RETURNING produced no row")

    open_version = _row(
        connection,
        "SELECT id, submission, components, updated_at >= :read_at AS recent"
        " FROM app.template_versions WHERE template_id = :template"
        " AND submission IN ('SENDING', 'UNKNOWN')",
        template=template["id"],
        read_at=read_at,
    )
    if open_version is not None:
        if open_version["submission"] == "SENDING" or open_version["recent"]:
            return  # The submission is newer than this list; the next sync settles it.
        if same_wording(open_version["components"], found.components):
            record_taken(
                connection,
                template["id"],
                open_version["id"],
                found.provider_template_id,
                found.status,
                found.provider_status_raw,
            )
        else:
            # The provider has other wording, so this one was not taken: a draft again.
            set_submission(connection, open_version["id"], None)

    live = live_version(connection, template["id"])
    if live is not None and live["provider_template_id"] == found.provider_template_id:
        # An unknown category never holds back a status such as PAUSED.
        connection.execute(
            text(
                "UPDATE app.template_versions SET status = :status, provider_status_raw = :raw,"
                " category = coalesce(:category, category), synced_at = now(),"
                " updated_at = now() WHERE id = :id"
            ),
            {
                "status": found.status,
                "raw": found.provider_status_raw,
                "category": category,
                "id": live["id"],
            },
        )
        return
    # Not known here yet, or deleted and created again at the provider under a new ID.
    added = connection.execute(
        text(
            "INSERT INTO app.template_versions (tenant_id, template_id, version, components,"
            " category, status, provider_template_id, provider_status_raw, synced_at)"
            " SELECT :tenant, :template, coalesce(max(version), 0) + 1,"
            " CAST(:components AS jsonb), :category, :status, :provider, :raw, now()"
            " FROM app.template_versions WHERE template_id = :template RETURNING id"
        ),
        {
            "tenant": tenant_id,
            "template": template["id"],
            "components": json.dumps(found.components),
            "category": category,
            "status": found.status,
            "provider": found.provider_template_id,
            "raw": found.provider_status_raw,
        },
    ).scalar_one()
    if live is not None:
        connection.execute(
            text(
                "UPDATE app.template_versions SET status = 'ARCHIVED', updated_at = now()"
                " WHERE id = :id AND id <> :added"
            ),
            {"id": live["id"], "added": added},
        )


def record_sync(
    connection: Connection,
    tenant_id: UUID,
    account_id: UUID,
    found: Sequence[ProviderTemplate],
    read_at: datetime,
) -> int:
    """Records a complete list that was requested at `read_at`. Returns how many templates
    could not be stored; one of those never holds back the others."""
    # One sync per account at a time.
    connection.execute(
        text("SELECT id FROM app.whatsapp_accounts WHERE id = :id FOR UPDATE"), {"id": account_id}
    )
    skipped = 0
    for template in found:
        try:
            with connection.begin_nested():
                _record(connection, tenant_id, account_id, template, read_at)
        except IntegrityError, DataError:
            skipped += 1
    # The list is complete, so an unknown submission it does not contain was not taken.
    listed = {(template.name, template.language) for template in found}
    unknown = connection.execute(
        text(
            "SELECT v.id, t.name, t.language FROM app.template_versions v"
            " JOIN app.templates t ON t.tenant_id = v.tenant_id AND t.id = v.template_id"
            " WHERE t.account_id = :account AND v.submission = 'UNKNOWN'"
            " AND v.updated_at < :read_at"
        ),
        {"account": account_id, "read_at": read_at},
    ).mappings()
    for version in unknown.all():
        if (version["name"], version["language"]) not in listed:
            set_submission(connection, version["id"], None)
    return skipped
