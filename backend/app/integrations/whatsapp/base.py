"""The messaging adapter contract (TDD section 5).

Every send ends in exactly one of three results. Only Accepted carries a provider ID, and
acceptance is never delivery. Unknown means the provider may have the message: the caller
must not send it again automatically (D8).
"""

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

AccountStatus = Literal["PENDING", "CONNECTED", "DISCONNECTED", "RESTRICTED", "ERROR"]


@dataclass(frozen=True)
class Account:
    """What an adapter needs to know about a connected account. Never a credential."""

    waba_id: str
    phone_number_id: str
    status: AccountStatus


@dataclass(frozen=True)
class Recipient:
    """A phone number when known, else the business-scoped user ID (D14)."""

    phone_e164: str | None = None
    user_id: str | None = None

    def __post_init__(self) -> None:
        if not (self.phone_e164 or self.user_id):
            raise ValueError("a recipient needs a phone number or a user ID")


@dataclass(frozen=True)
class TemplateMessage:
    """One outbound template message. message_id is ours and travels with the request."""

    message_id: str
    recipient: Recipient
    template_name: str
    language: str
    components: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class Accepted:
    provider_message_id: str


@dataclass(frozen=True)
class Rejected:
    """The provider definitely did not take the message."""

    reason: str
    retryable: bool
    code: str | None = None


@dataclass(frozen=True)
class Unknown:
    """The outcome cannot be known, e.g. a timeout after the request was sent."""

    reason: str


SendResult = Accepted | Rejected | Unknown


@dataclass(frozen=True)
class AccountCheck:
    status: AccountStatus
    reason: str | None = None


class MessagingAdapter(Protocol):
    mode: Literal["MOCK", "META_TEST"]

    def validate_account(self, account: Account) -> AccountCheck: ...

    def send_template(self, account: Account, message: TemplateMessage) -> SendResult: ...


def refuse_unless_sendable(account: Account) -> Rejected | None:
    """Any account that is not CONNECTED stops dispatch before the adapter is reached
    (UAT-010a). A restricted account is never swapped for another one."""
    if account.status != "CONNECTED":
        return Rejected(reason=f"account is {account.status}", retryable=False, code="ACCOUNT")
    return None
