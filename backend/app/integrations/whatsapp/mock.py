"""MOCK adapter: deterministic, offline and the default (FR-16).

It imports no HTTP client and opens no connection. Outcomes are chosen by configuration
so tests and demos can rehearse rejections, rate limits, timeouts and restrictions.
"""

import hashlib
from dataclasses import dataclass, field
from typing import Literal

from app.integrations.whatsapp.base import (
    Accepted,
    Account,
    AccountCheck,
    AccountStatus,
    ListResult,
    ProviderTemplate,
    Rejected,
    SendResult,
    SubmitResult,
    TemplateDraft,
    TemplateMessage,
    TemplateRefused,
    TemplateStatus,
    TemplateSubmitted,
    TextMessage,
    Unknown,
    refuse_unless_sendable,
)

Outcome = Literal["ACCEPT", "REJECT", "RATE_LIMIT", "TIMEOUT"]

# Simulated review verdicts by template name (D33), like a payment sandbox's test cards.
REVIEW_PREFIXES: dict[str, TemplateStatus] = {
    "mock_approved_": "APPROVED",
    "mock_rejected_": "REJECTED",
}


def simulated_review(name: str) -> TemplateStatus:
    for prefix, status in REVIEW_PREFIXES.items():
        if name.startswith(prefix):
            return status
    return "PENDING"


@dataclass
class MockScenario:
    """Outcome per recipient (phone or user ID) and account status per phone number ID.

    `template_status` is what a submitted template becomes, by name; the default is the
    PENDING that a real provider answers with. Without an entry, a name that starts with one
    of `REVIEW_PREFIXES` is decided at once, so the local stack and browser tests can reach an
    approved template (D33). This is the simulator only: no other adapter reads it.
    `refuse_templates` holds names the provider rejects outright. `provider_templates` is
    what a sync finds, by phone number ID.
    """

    outcomes: dict[str, Outcome] = field(default_factory=dict)
    account_status: dict[str, AccountStatus] = field(default_factory=dict)
    template_status: dict[str, TemplateStatus] = field(default_factory=dict)
    refuse_templates: dict[str, str] = field(default_factory=dict)
    provider_templates: dict[str, list[ProviderTemplate]] = field(default_factory=dict)
    # Outcomes taken in turn per recipient, then `outcomes` (e.g. 429 then accept, UAT-009).
    sequences: dict[str, list[Outcome]] = field(default_factory=dict)
    retry_after: float | None = None


@dataclass
class MockAdapter:
    scenario: MockScenario = field(default_factory=MockScenario)
    sent: list[TemplateMessage] = field(default_factory=list)
    texts: list[TextMessage] = field(default_factory=list)
    submitted: list[TemplateDraft] = field(default_factory=list)
    mode: Literal["MOCK", "META_TEST"] = "MOCK"

    def validate_account(self, account: Account) -> AccountCheck:
        status = self.scenario.account_status.get(account.phone_number_id, "CONNECTED")
        reason = None if status == "CONNECTED" else "simulated by the mock scenario"
        return AccountCheck(status=status, reason=reason)

    def send_template(self, account: Account, message: TemplateMessage) -> SendResult:
        refused = refuse_unless_sendable(account)
        if refused:
            return refused
        self.sent.append(message)
        return self._outcome(
            message.message_id, message.recipient.phone_e164, message.recipient.user_id
        )

    def send_text(self, account: Account, message: TextMessage) -> SendResult:
        refused = refuse_unless_sendable(account)
        if refused:
            return refused
        self.texts.append(message)
        return self._outcome(
            message.message_id, message.recipient.phone_e164, message.recipient.user_id
        )

    def _outcome(self, message_id: str, phone: str | None, user_id: str | None) -> SendResult:
        target = phone or user_id or ""
        queued = self.scenario.sequences.get(target)
        outcome = queued.pop(0) if queued else self.scenario.outcomes.get(target, "ACCEPT")
        if outcome == "REJECT":
            return Rejected(reason="simulated permanent rejection", retryable=False, code="MOCK")
        if outcome == "RATE_LIMIT":
            return Rejected(
                reason="simulated rate limit",
                retryable=True,
                code="429",
                retry_after=self.scenario.retry_after,
            )
        if outcome == "TIMEOUT":
            return Unknown(reason="simulated timeout after sending")
        # The same message always gets the same ID, so replays are recognisable.
        digest = hashlib.sha256(message_id.encode()).hexdigest()[:32]
        return Accepted(provider_message_id=f"wamid.MOCK.{digest}")

    def submit_template(self, account: Account, draft: TemplateDraft) -> SubmitResult:
        refused = refuse_unless_sendable(account)
        if refused:
            return TemplateRefused(
                reason=refused.reason, retryable=False, code="ACCOUNT", verdict=False
            )
        reason = self.scenario.refuse_templates.get(draft.name)
        if reason is not None:
            return TemplateRefused(reason=reason, retryable=False, code="MOCK")
        self.submitted.append(draft)
        status = self.scenario.template_status.get(draft.name, simulated_review(draft.name))
        digest = hashlib.sha256(f"{draft.name}:{draft.language}".encode()).hexdigest()[:24]
        return TemplateSubmitted(
            # An edit keeps the ID, as it does at the real provider.
            provider_template_id=draft.provider_template_id or f"mock-tpl-{digest}",
            status=status,
            provider_status_raw=f"MOCK_{status}",
        )

    def list_templates(self, account: Account) -> ListResult:
        return list(self.scenario.provider_templates.get(account.phone_number_id, []))
