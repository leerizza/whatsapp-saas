"""Import models. The contract is docs/API_CONTRACT.yaml (ImportMapping, ImportJob,
CommitPreview). The mapping says which column of the file holds which contact field."""

from datetime import datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import Field, model_validator

from app.schemas.workspaces import Model

type ImportState = Literal["UPLOADED", "PROCESSING", "PREVIEWED", "COMMITTED", "FAILED"]

# The contact fields a file may fill. phone_number is required: a contact entered from a
# file always has a number, because one without a number only comes from the provider (D14).
FIELDS = ("full_name", "phone_number", "external_reference", "email", "tags")
REQUIRED_FIELDS = ("full_name", "phone_number")

type Column = Annotated[str, Field(min_length=1, max_length=128)]
type Region = Annotated[str, Field(pattern=r"^[A-Z]{2}$")]


class ImportMapping(Model):
    """Which column fills which field, and the region a bare number is read with."""

    worksheet: Annotated[str, Field(min_length=1, max_length=128)] | None = None
    mapping: dict[str, Column]
    default_region: Region

    @model_validator(mode="after")
    def names_known_fields(self) -> Self:
        unknown = sorted(set(self.mapping) - set(FIELDS))
        if unknown:
            raise ValueError(f"unknown contact fields: {', '.join(unknown)}")
        missing = sorted(field for field in REQUIRED_FIELDS if field not in self.mapping)
        if missing:
            raise ValueError(f"these fields need a column: {', '.join(missing)}")
        return self


class CommitPreview(Model):
    """The preview a commit confirms. A stale version is refused (TDD section 4)."""

    preview_version: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class RowError(Model):
    """One rejected cell. `detail` carries a reason, never the value that was read."""

    row_number: int
    field: str
    error_code: str
    safe_detail: str | None = None


class Worksheet(Model):
    """A worksheet of the uploaded file and its header names. `name` is None for a CSV."""

    name: str | None
    columns: list[str]


class ImportJob(Model):
    id: UUID
    state: ImportState
    preview_version: str | None
    counts: dict[str, Any]
    errors: list[RowError]
    created_at: datetime
    committed_at: datetime | None
    # Null until the worker has read the header rows (INSPECT_IMPORT, migration 0006).
    worksheets: list[Worksheet] | None = None
