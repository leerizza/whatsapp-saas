"""Campaign and usage models. The contract is docs/API_CONTRACT.yaml (v1.5.0, D30)."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import Field

from app.core.campaigns import Exclusion, Purpose
from app.schemas.workspaces import Model

type CampaignStatus = Literal[
    "DRAFT",
    "VALIDATING",
    "READY",
    "SCHEDULED",
    "RUNNING",
    "PAUSED",
    "CANCELLED",
    "FAILED",
    "COMPLETED",
    "COMPLETED_WITH_ERRORS",
]
type Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
type Minor = Annotated[int, Field(ge=0)]
type HourMinute = Annotated[str, Field(pattern=r"^([01][0-9]|2[0-3]):[0-5][0-9]$")]


class CampaignInput(Model):
    name: Annotated[str, Field(min_length=1, max_length=120)]
    account_id: UUID
    template_version_id: UUID
    purpose: Purpose
    group_ids: Annotated[list[UUID], Field(max_length=50)]
    audience_filter: dict[str, Any] | None = None
    variable_mapping: Annotated[dict[str, str], Field(max_length=32)]
    budget_minor: Minor
    currency: Currency


StatusReason = Literal[
    "MANUAL",
    "ACCOUNT_NOT_CONNECTED",
    "TEMPLATE_NOT_APPROVED",
    "BUDGET_LIMIT_MISSING",
    "BUDGET_EXHAUSTED",
    "CAMPAIGN_BUDGET_EXHAUSTED",
    "RATE_MISSING",
]


class Campaign(Model):
    id: UUID
    name: str
    account_id: UUID
    template_version_id: UUID
    purpose: Purpose
    group_ids: list[UUID]
    audience_filter: dict[str, Any]
    variable_mapping: dict[str, str]
    budget_minor: int
    currency: str
    status: CampaignStatus
    revision: int
    schedule_at: datetime | None
    preview_hash: str | None
    approved_at: datetime | None
    created_at: datetime
    status_reason: StatusReason | None = None
    launched_at: datetime | None = None
    completed_at: datetime | None = None
    message_counts: dict[str, int] | None = None


class Quote(Model):
    quote_id: UUID
    currency: str
    estimated_minor: int | None
    rate_version: str | None
    expires_at: datetime
    is_mock: bool


class ExcludedContact(Model):
    contact_id: UUID
    full_name: str
    reason: Exclusion


class CampaignPreview(Model):
    revision: int
    preview_hash: str
    eligible_count: int
    excluded_count: int
    exclusions: list[ExcludedContact]
    sample_messages: list[str]
    quote: Quote
    recipient_count: int
    duplicate_count: int
    exclusion_counts: dict[Exclusion, int]


class RevisionInput(Model):
    revision: int


class ScheduleInput(Model):
    schedule_at: datetime
    revision: int


MessageStatus = Literal[
    "PENDING",
    "QUEUED",
    "ACCEPTED",
    "SENT",
    "DELIVERED",
    "READ",
    "FAILED",
    "SKIPPED",
    "CANCELLED",
    "UNKNOWN",
]


class Message(Model):
    """One campaign result row (contract `Message`), with the contact's name (D30)."""

    id: UUID
    direction: Literal["INBOUND", "OUTBOUND"]
    status: MessageStatus
    provider_message_id: str | None
    body: str | None
    created_at: datetime
    last_error_code: str | None
    contact_id: UUID | None
    contact_name: str | None


class CampaignConfirm(Model):
    revision: int
    preview_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    quote_id: UUID
    approved_budget_minor: Minor


class RenderedMessage(Model):
    contact_id: UUID
    body: str
    components: list[dict[str, Any]]
    missing_variables: list[str]
    exclusion_reason: Exclusion | None


class QuietHours(Model):
    start: HourMinute
    end: HourMinute


class LimitInput(Model):
    limit_minor: Minor
    currency: Currency
    frequency_cap: Annotated[int, Field(ge=1, le=100)]
    quiet_hours: QuietHours | None = None


class Usage(Model):
    currency: str
    reserved_minor: int
    limit_minor: int
    period_start: datetime
    period_end: datetime
    frequency_cap: int
    quiet_hours: QuietHours
    configured: bool
