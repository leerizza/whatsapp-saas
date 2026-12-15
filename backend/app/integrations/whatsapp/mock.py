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
    Rejected,
    SendResult,
    TemplateMessage,
    Unknown,
    refuse_unless_sendable,
)

Outcome = Literal["ACCEPT", "REJECT", "RATE_LIMIT", "TIMEOUT"]


@dataclass
class MockScenario:
    """Outcome per recipient (phone or user ID) and account status per phone number ID."""

    outcomes: dict[str, Outcome] = field(default_factory=dict)
    account_status: dict[str, AccountStatus] = field(default_factory=dict)


@dataclass
class MockAdapter:
    scenario: MockScenario = field(default_factory=MockScenario)
    sent: list[TemplateMessage] = field(default_factory=list)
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
        target = message.recipient.phone_e164 or message.recipient.user_id or ""
        outcome = self.scenario.outcomes.get(target, "ACCEPT")
        if outcome == "REJECT":
            return Rejected(reason="simulated permanent rejection", retryable=False, code="MOCK")
        if outcome == "RATE_LIMIT":
            return Rejected(reason="simulated rate limit", retryable=True, code="429")
        if outcome == "TIMEOUT":
            return Unknown(reason="simulated timeout after sending")
        # The same message always gets the same ID, so replays are recognisable.
        digest = hashlib.sha256(message.message_id.encode()).hexdigest()[:32]
        return Accepted(provider_message_id=f"wamid.MOCK.{digest}")
