"""WhatsApp account models. The contract is docs/API_CONTRACT.yaml (Account, AccountInput, Ack)."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import Field

from app.schemas.workspaces import Model

type AccountMode = Literal["MOCK", "META_TEST"]
type AccountState = Literal["PENDING", "CONNECTED", "DISCONNECTED", "RESTRICTED", "ERROR"]


class AccountInput(Model):
    """No token or secret: credentials are server configuration (D10, D15)."""

    waba_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    phone_number_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_.-]+$")
    label: str = Field(min_length=1, max_length=120)


class Account(Model):
    id: UUID
    label: str
    waba_id: str
    phone_number_id: str
    mode: AccountMode
    status: AccountState
    webhook_status: str
    last_verified_at: datetime | None


class Ack(Model):
    """Accepted for processing. Says nothing about the outcome."""

    id: UUID
    status: str
