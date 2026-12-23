"""Aggregate metrics (contract `Metrics`, v1.7.0). Numbers only: nothing names a contact."""

from datetime import datetime

from pydantic import Field

from app.schemas.workspaces import Model

Count = int


class Metrics(Model):
    as_of: datetime
    period_start: datetime
    period_end: datetime
    contacts: Count
    eligible: Count
    active_campaigns: Count
    queued: Count
    accepted: Count
    sent: Count
    delivered: Count
    read: Count
    failed: Count
    skipped: Count
    unknown: Count
    attempted: Count
    delivered_recipients: Count
    unique_replies: Count
    delivery_rate: float | None = Field(ge=0, le=1)
    read_rate: float | None = Field(ge=0, le=1)
    reply_rate: float | None = Field(ge=0, le=1)
    failure_rate: float | None = Field(ge=0, le=1)
    estimated_minor: int | None = Field(ge=0)
    # Null until the provider reports a charge; MOCK never does (TDD section 9).
    actual_minor: int | None = Field(ge=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    attribution_rule: str
