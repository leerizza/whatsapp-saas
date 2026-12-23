"""The messaging adapter contract (TDD section 5).

Every send ends in exactly one of three results. Only Accepted carries a provider ID, and
acceptance is never delivery. Unknown means the provider may have the message: the caller
must not send it again automatically (D8).
"""

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

AccountStatus = Literal["PENDING", "CONNECTED", "DISCONNECTED", "RESTRICTED", "ERROR"]
TemplateStatus = Literal[
    "DRAFT", "PENDING", "APPROVED", "REJECTED", "PAUSED", "DISABLED", "ARCHIVED"
]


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
class TextMessage:
    """One outbound free-text message. Only the Kapso sandbox test send uses it (D25): free
    text needs an open service window, and campaigns always send templates."""

    message_id: str
    recipient: Recipient
    body: str

    def __post_init__(self) -> None:
        if not 1 <= len(self.body) <= TEXT_MAX:
            raise ValueError(f"a text message has 1 to {TEXT_MAX} characters")


TEXT_MAX = 4096  # the Cloud API's limit for a text body

OutboundMessage = TemplateMessage | TextMessage


@dataclass(frozen=True)
class Accepted:
    provider_message_id: str


@dataclass(frozen=True)
class Rejected:
    """The provider definitely did not take the message."""

    reason: str
    retryable: bool
    code: str | None = None
    retry_after: float | None = None  # seconds, when the provider says how long to wait


@dataclass(frozen=True)
class Unknown:
    """The outcome cannot be known, e.g. a timeout after the request was sent."""

    reason: str


SendResult = Accepted | Rejected | Unknown


@dataclass(frozen=True)
class AccountCheck:
    status: AccountStatus
    reason: str | None = None


@dataclass(frozen=True)
class TemplateDraft:
    """A template as we hold it before the provider has seen this version."""

    name: str
    language: str
    category: str
    components: list[dict[str, Any]] = field(default_factory=list)
    # Set when the provider already has this name and language: the draft edits it.
    provider_template_id: str | None = None
    category_changed: bool = True


@dataclass(frozen=True)
class ProviderTemplate:
    """One template as the provider reports it. `status` is already normalized; `category`
    is the provider's own word and may be one we do not know."""

    provider_template_id: str
    name: str
    language: str
    category: str
    status: TemplateStatus
    provider_status_raw: str
    components: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class TemplateSubmitted:
    """The provider took the version. It is not approved until it says so."""

    provider_template_id: str
    status: TemplateStatus
    provider_status_raw: str


@dataclass(frozen=True)
class TemplateRefused:
    """The provider definitely did not take the version. `verdict` is False when that says
    nothing about the wording, such as an expired token, so the draft stays a draft."""

    reason: str
    retryable: bool
    code: str | None = None
    verdict: bool = True


@dataclass(frozen=True)
class TemplateUnknown:
    """The request may have been taken. Never sent again automatically; a sync settles it."""

    reason: str


@dataclass(frozen=True)
class TemplateListFailed:
    """The list could not be read completely, so nothing may be concluded from it."""

    reason: str
    retryable: bool


SubmitResult = TemplateSubmitted | TemplateRefused | TemplateUnknown
ListResult = list[ProviderTemplate] | TemplateListFailed

# Only these provider statuses are understood. Anything else is not sendable, which is
# what failing closed means for a template (TDD section 5).
_KNOWN_STATUSES: dict[str, TemplateStatus] = {
    "APPROVED": "APPROVED",
    "PENDING": "PENDING",
    "IN_APPEAL": "PENDING",
    "REJECTED": "REJECTED",
    "PAUSED": "PAUSED",
    "DISABLED": "DISABLED",
}


def normalize_template_status(raw: str) -> TemplateStatus:
    """Maps a provider status to ours. An unknown one becomes DISABLED, never APPROVED."""
    return _KNOWN_STATUSES.get(raw.strip().upper(), "DISABLED")


class MessagingAdapter(Protocol):
    mode: Literal["MOCK", "META_TEST"]

    def validate_account(self, account: Account) -> AccountCheck: ...

    def send_template(self, account: Account, message: TemplateMessage) -> SendResult: ...

    def send_text(self, account: Account, message: TextMessage) -> SendResult: ...

    def submit_template(self, account: Account, draft: TemplateDraft) -> SubmitResult: ...

    def list_templates(self, account: Account) -> ListResult: ...


def refuse_unless_sendable(account: Account) -> Rejected | None:
    """Any account that is not CONNECTED stops dispatch before the adapter is reached
    (UAT-010a). A restricted account is never swapped for another one."""
    if account.status != "CONNECTED":
        return Rejected(reason=f"account is {account.status}", retryable=False, code="ACCOUNT")
    return None
