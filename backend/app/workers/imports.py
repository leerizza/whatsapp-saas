"""Reading and committing an uploaded contact file (FR-05, TDD section 4).

The worker does the reading, never a request. A preview reports what a commit would do and
binds that report to the file digest, the mapping and the worksheet. A commit re-reads the
same stored file, refuses to continue if its digest no longer matches, and writes rows in
the transaction the caller's job already holds.

What this never does: record consent, overwrite a consent record, delete a contact, or
guess a country code. A row it cannot store becomes a row error with a reason, and the rest
of the file still goes in.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from app.core.phone import UnreadablePhone, to_e164
from app.core.spreadsheet import Row, UnreadableFile, inspect, read

MAX_STORED_ERRORS = 1_000


def columns(job: dict[str, Any]) -> dict[str, str]:
    """Which column of the file fills which contact field."""
    stored: dict[str, Any] = dict(job["mapping"])
    found: dict[str, str] = dict(stored.get("columns", {}))
    return found


def region(job: dict[str, Any]) -> str:
    """The region a number without a country code was read with. Never guessed."""
    stored: dict[str, Any] = dict(job["mapping"])
    value = stored.get("default_region")
    return str(value) if isinstance(value, str) else ""


CONFLICT = "EXTERNAL_REFERENCE_TAKEN"
DUPLICATE = "DUPLICATE_IN_FILE"
NAME_MISSING = "NAME_MISSING"
UNKNOWN_COLUMN = "UNKNOWN_COLUMN"
TAG_LIMIT = 32


@dataclass
class Prepared:
    """What one file becomes after mapping, with every reason it could not all be stored."""

    rows: int = 0
    contacts: dict[str, dict[str, Any]] = field(default_factory=dict)
    errors: list[tuple[int, str, str]] = field(default_factory=list)
    duplicates: int = 0

    def fail(self, row_number: int, column: str, code: str) -> None:
        if len(self.errors) < MAX_STORED_ERRORS:
            self.errors.append((row_number, column, code))


def prepare(rows: Sequence[Row], mapping: dict[str, str], default_region: str) -> Prepared:
    """Maps the file onto contact fields. The last row wins a repeated number, and the
    repeat is counted rather than written twice."""
    found = Prepared()
    for row in rows:
        found.rows += 1
        raw_name = row.values.get(mapping["full_name"], "").strip()
        raw_phone = row.values.get(mapping["phone_number"], "")
        if not raw_name:
            found.fail(row.number, "full_name", NAME_MISSING)
            continue
        try:
            phone = to_e164(raw_phone, default_region)
        except UnreadablePhone as exc:
            found.fail(row.number, "phone_number", exc.code)
            continue
        if phone in found.contacts:
            found.duplicates += 1
        contact: dict[str, Any] = {
            "row": row.number,
            "full_name": raw_name[:150],
            "phone_e164": phone,
            "external_reference": None,
            "email": None,
            "tags": [],
        }
        reference = row.values.get(mapping.get("external_reference", ""), "").strip()
        if reference:
            contact["external_reference"] = reference[:128]
        email = row.values.get(mapping.get("email", ""), "").strip().lower()
        if email:
            contact["email"] = email[:254]
        tags = row.values.get(mapping.get("tags", ""), "")
        if tags:
            contact["tags"] = [tag.strip()[:40] for tag in tags.split(",") if tag.strip()][
                :TAG_LIMIT
            ]
        found.contacts[phone] = contact
    return found


def _existing(connection: Connection, tenant_id: UUID, phones: Sequence[str]) -> dict[str, UUID]:
    if not phones:
        return {}
    rows = connection.execute(
        text(
            "SELECT id, phone_e164 FROM app.contacts"
            " WHERE tenant_id = :tenant AND phone_e164 = ANY(CAST(:phones AS text[]))"
        ),
        {"tenant": tenant_id, "phones": list(phones)},
    ).mappings()
    return {row["phone_e164"]: row["id"] for row in rows}


def _references(
    connection: Connection, tenant_id: UUID, references: Sequence[str]
) -> dict[str, UUID]:
    if not references:
        return {}
    rows = connection.execute(
        text(
            "SELECT id, external_reference FROM app.contacts"
            " WHERE tenant_id = :tenant AND external_reference = ANY(CAST(:refs AS text[]))"
        ),
        {"tenant": tenant_id, "refs": list(references)},
    ).mappings()
    return {row["external_reference"]: row["id"] for row in rows}


def _conflicts(
    connection: Connection, tenant_id: UUID, prepared: Prepared, known: dict[str, UUID]
) -> set[str]:
    """A reference that already belongs to another contact goes to review, never over it."""
    wanted = {
        contact["external_reference"]: phone
        for phone, contact in prepared.contacts.items()
        if contact["external_reference"]
    }
    taken = _references(connection, tenant_id, list(wanted))
    blocked: set[str] = set()
    for reference, owner in taken.items():
        phone = wanted[reference]
        if known.get(phone) != owner:
            blocked.add(phone)
    return blocked


def _store_errors(
    connection: Connection, tenant_id: UUID, job_id: UUID, errors: Sequence[tuple[int, str, str]]
) -> None:
    connection.execute(
        text("DELETE FROM app.import_job_errors WHERE job_id = :job"), {"job": job_id}
    )
    for row_number, column, code in errors:
        connection.execute(
            text(
                "INSERT INTO app.import_job_errors"
                " (tenant_id, job_id, row_number, field, error_code)"
                " VALUES (:tenant, :job, :row, :field, :code)"
            ),
            {"tenant": tenant_id, "job": job_id, "row": row_number, "field": column, "code": code},
        )


def _finish(
    connection: Connection,
    job_id: UUID,
    state: str,
    counts: dict[str, Any],
    committed: bool = False,
) -> None:
    committed_at = ", committed_at = now()" if committed else ""
    connection.execute(
        text(
            f"UPDATE app.import_jobs SET state = :state{committed_at},"  # noqa: S608 - fixed
            " counts = CAST(:counts AS jsonb), updated_at = now() WHERE id = :id"
        ),
        {"state": state, "counts": json.dumps(counts), "id": job_id},
    )


def run_inspect(connection: Connection, job: dict[str, Any], content: bytes) -> None:
    """Stores the header row of each worksheet, and nothing else of the file. A file that
    cannot be read fails now, before anyone maps it. Only an import nobody has started to
    preview is failed."""
    try:
        sheets = inspect(content)
    except UnreadableFile as exc:
        connection.execute(
            text(
                "UPDATE app.import_jobs SET state = 'FAILED', counts = CAST(:counts AS jsonb),"
                " updated_at = now() WHERE id = :id AND state = 'UPLOADED'"
            ),
            {"counts": json.dumps({"error": exc.code}), "id": job["id"]},
        )
        return
    connection.execute(
        text(
            "UPDATE app.import_jobs SET sheets = CAST(:sheets AS jsonb), updated_at = now()"
            " WHERE id = :id"
        ),
        {
            "sheets": json.dumps([{"name": s.name, "columns": s.columns} for s in sheets]),
            "id": job["id"],
        },
    )


def fail_job(connection: Connection, job_id: UUID, code: str) -> None:
    """A file that cannot be read at all. The reason is a code, never its content."""
    _finish(connection, job_id, "FAILED", {"error": code})


def run_preview(
    connection: Connection,
    tenant_id: UUID,
    job: dict[str, Any],
    content: bytes,
    version: str,
) -> None:
    """Reports what a commit would do, and binds that report to this exact preview."""
    try:
        header, rows = read(content, job["worksheet"])
    except UnreadableFile as exc:
        fail_job(connection, job["id"], exc.code)
        return
    # A column the file does not have would leave every row empty; say so instead.
    if any(column not in header for column in columns(job).values()):
        fail_job(connection, job["id"], UNKNOWN_COLUMN)
        return
    prepared = prepare(rows, columns(job), region(job))
    known = _existing(connection, tenant_id, list(prepared.contacts))
    blocked = _conflicts(connection, tenant_id, prepared, known)
    for phone in sorted(blocked):
        prepared.fail(prepared.contacts[phone]["row"], "external_reference", CONFLICT)
    counts = {
        "rows": prepared.rows,
        "valid": len(prepared.contacts) - len(blocked),
        "invalid": len(prepared.errors),
        "duplicate_in_file": prepared.duplicates,
        "new": sum(1 for phone in prepared.contacts if phone not in known and phone not in blocked),
        "updated": sum(1 for phone in prepared.contacts if phone in known and phone not in blocked),
        "conflict": len(blocked),
    }
    _store_errors(connection, tenant_id, job["id"], prepared.errors)
    connection.execute(
        text(
            "UPDATE app.import_jobs SET state = 'PREVIEWED', preview_version = :version,"
            " counts = CAST(:counts AS jsonb), updated_at = now() WHERE id = :id"
        ),
        {"version": version, "counts": json.dumps(counts), "id": job["id"]},
    )


def run_commit(
    connection: Connection, tenant_id: UUID, job: dict[str, Any], content: bytes
) -> None:
    """Writes the rows the preview described. Consent is never written here (FR-04)."""
    try:
        _, rows = read(content, job["worksheet"])
    except UnreadableFile as exc:
        fail_job(connection, job["id"], exc.code)
        return
    prepared = prepare(rows, columns(job), region(job))
    known = _existing(connection, tenant_id, list(prepared.contacts))
    blocked = _conflicts(connection, tenant_id, prepared, known)
    for phone in sorted(blocked):
        prepared.fail(prepared.contacts[phone]["row"], "external_reference", CONFLICT)
    inserted = updated = 0
    for phone, contact in prepared.contacts.items():
        if phone in blocked:
            continue
        values = {
            "full_name": contact["full_name"],
            "phone_e164": contact["phone_e164"],
            "external_reference": contact["external_reference"],
            "email": contact["email"],
            "tags": contact["tags"],
        }
        if phone in known:
            connection.execute(
                text(
                    "UPDATE app.contacts SET full_name = :full_name, email = :email,"
                    " external_reference = :external_reference, tags = CAST(:tags AS text[]),"
                    " updated_at = now() WHERE id = :id"
                ),
                {**values, "id": known[phone]},
            )
            updated += 1
            continue
        connection.execute(
            text(
                "INSERT INTO app.contacts (tenant_id, full_name, phone_e164,"
                " external_reference, email, tags)"
                " VALUES (:tenant, :full_name, :phone_e164, :external_reference, :email,"
                " CAST(:tags AS text[]))"
            ),
            {"tenant": tenant_id, **values},
        )
        inserted += 1
    counts = {
        **dict(job["counts"]),
        "inserted": inserted,
        "updated": updated,
        "skipped": len(prepared.errors) + len(blocked),
    }
    _store_errors(connection, tenant_id, job["id"], prepared.errors)
    _finish(connection, job["id"], "COMMITTED", counts, committed=True)
