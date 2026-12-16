"""Contact, group and consent models.

The contract is docs/API_CONTRACT.yaml: ContactInput, Contact, GroupInput, Group,
GroupMembers, ConsentInput, OptOutInput and ConsentEvent. Limits that the contract leaves
open are set here and enforced again by the database (migrations 0002 and 0003).
"""

from datetime import datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import AfterValidator, EmailStr, Field, model_validator

from app.schemas.workspaces import Model

type ContactStatus = Literal["ACTIVE", "ARCHIVED"]
type ConsentPurpose = Literal["APPOINTMENT", "ORDER_UPDATE", "CUSTOMER_CARE", "CONSENTED_MARKETING"]
type ConsentScope = Literal["ALL"] | ConsentPurpose
type ConsentAction = Literal["GRANTED", "REVOKED"]
type ConsentState = Literal["UNKNOWN", "GRANTED", "REVOKED"]

PHONE_E164 = r"^\+[1-9][0-9]{6,14}$"

type Phone = Annotated[str, Field(pattern=PHONE_E164)]
type FullName = Annotated[str, Field(min_length=1, max_length=150)]
type Reference = Annotated[str, Field(min_length=1, max_length=128)]
type Email = Annotated[EmailStr, AfterValidator(str.lower)]
type Tag = Annotated[str, Field(min_length=1, max_length=40)]
type Tags = Annotated[list[Tag], Field(max_length=32)]
type Source = Annotated[str, Field(min_length=1, max_length=80)]
type Evidence = Annotated[str, Field(min_length=1, max_length=256)]
type GroupName = Annotated[str, Field(min_length=1, max_length=120)]
type Description = Annotated[str, Field(min_length=1, max_length=500)]


def _plain_attributes(value: dict[str, Any]) -> dict[str, Any]:
    """Custom fields are labels, not documents: no nesting and a bounded size."""
    if len(value) > 50:
        raise ValueError("at most 50 custom attributes")
    for name, item in value.items():
        if not 1 <= len(name) <= 64:
            raise ValueError("custom attribute names are 1 to 64 characters")
        if isinstance(item, dict | list):
            raise ValueError("custom attribute values cannot be nested")
        if isinstance(item, str) and len(item) > 500:
            raise ValueError("custom attribute values are at most 500 characters")
    return value


type Attributes = Annotated[dict[str, Any], AfterValidator(_plain_attributes)]


class ContactInput(Model):
    """A person entered by hand always has a phone number. A contact without one exists
    only when the provider identified someone without it (D14), and arrives by webhook."""

    full_name: FullName
    phone_number: Phone
    external_reference: Reference | None = None
    email: Email | None = None
    status: ContactStatus = "ACTIVE"
    custom_attributes: Attributes = Field(default_factory=dict)
    tags: Tags = Field(default_factory=list)


class ContactUpdate(Model):
    """Every field is optional; only the ones sent are changed. A contact identified
    without a phone number keeps that, because phone_number simply stays unsent."""

    full_name: FullName | None = None
    phone_number: Phone | None = None
    external_reference: Reference | None = None
    email: Email | None = None
    status: ContactStatus | None = None
    custom_attributes: Attributes | None = None
    tags: Tags | None = None

    @model_validator(mode="after")
    def has_a_change(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("send at least one field to change")
        return self


class Contact(Model):
    id: UUID
    full_name: str
    phone_number: str | None
    external_reference: str | None
    email: str | None
    status: ContactStatus
    custom_attributes: dict[str, Any]
    tags: list[str]
    consent_status: ConsentState
    updated_at: datetime


class GroupInput(Model):
    name: GroupName
    description: Description | None = None


class Group(Model):
    id: UUID
    name: str
    description: str | None


class GroupMembers(Model):
    """The complete membership after the call: ids not listed are removed."""

    contact_ids: Annotated[list[UUID], Field(max_length=1000)]


class ConsentInput(Model):
    """Evidence is required: upload is not consent, and a purpose label alone is not
    enough (SECURITY). occurred_at is when the person agreed, not when it was recorded."""

    scope: ConsentPurpose
    source: Source
    occurred_at: datetime
    evidence_ref: Evidence


class OptOutInput(Model):
    source: Source
    occurred_at: datetime


class ConsentEvent(Model):
    id: UUID
    action: ConsentAction
    scope: ConsentScope
    source: str
    evidence_ref: str | None
    occurred_at: datetime
    recorded_at: datetime
