"""Request and response models for Sprint 0. The contract is docs/API_CONTRACT.yaml."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID
from zoneinfo import available_timezones

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, model_validator

type Role = Literal["OWNER", "ADMIN", "OPERATOR", "VIEWER"]
type AssignableRole = Literal["ADMIN", "OPERATOR", "VIEWER"]
type MemberStatus = Literal["ACTIVE", "REVOKED"]
type InvitationStatus = Literal["PENDING", "ACCEPTED", "CANCELLED", "EXPIRED"]


def _known_timezone(value: str) -> str:
    if value not in available_timezones():
        raise ValueError("unknown time zone")
    return value


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True, str_strip_whitespace=True)


class WorkspaceInput(Model):
    name: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=80)
    timezone: Annotated[str, AfterValidator(_known_timezone)]


class Workspace(Model):
    id: UUID
    name: str
    category: str
    timezone: str
    status: Literal["ACTIVE", "SUSPENDED"]
    role: Role


class MemberInput(Model):
    email: Annotated[EmailStr, AfterValidator(str.lower)]
    role: AssignableRole


class MemberUpdate(Model):
    role: AssignableRole | None = None
    status: MemberStatus | None = None

    @model_validator(mode="after")
    def has_change(self) -> Self:
        if not self.model_fields_set or any(
            getattr(self, name) is None for name in self.model_fields_set
        ):
            raise ValueError("provide role, status or both")
        return self


class Member(Model):
    user_id: UUID
    email: str
    display_name: str | None
    role: Role
    status: MemberStatus


class Invitation(Model):
    id: UUID
    email: str
    role: AssignableRole
    status: InvitationStatus
    expires_at: datetime
    created_at: datetime


class MyInvitation(Model):
    id: UUID
    workspace_name: str
    role: AssignableRole
    expires_at: datetime


class Me(Model):
    user_id: UUID
    email: str
    display_name: str | None
    messaging_mode: Literal["MOCK", "META_TEST"]


class Page[T](Model):
    items: list[T]
    next_cursor: str | None


class Health(Model):
    status: Literal["ok", "not_ready"]
