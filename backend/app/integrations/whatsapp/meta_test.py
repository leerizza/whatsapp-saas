"""META_TEST adapter: the official Cloud API, test resources only (FR-16, D10, D12).

Only allowlisted phone numbers are reached, only on the configured Graph host, with a
timeout and no redirects. Anything not clearly understood fails closed: a response that
does not prove acceptance is never treated as acceptance, and a request that may have
reached Meta is Unknown, never retryable.
"""

from dataclasses import dataclass
from typing import Any, Literal

import httpx

from app.core.config import Settings
from app.integrations.whatsapp.base import (
    Accepted,
    Account,
    AccountCheck,
    Rejected,
    SendResult,
    TemplateMessage,
    Unknown,
    refuse_unless_sendable,
)

GRAPH_HOST = "https://graph.facebook.com"
TIMEOUT = httpx.Timeout(10.0, connect=5.0)


@dataclass(frozen=True)
class MetaTestConfig:
    graph_version: str
    access_token: str
    waba_id: str
    phone_number_id: str
    allowlist: frozenset[str]

    @classmethod
    def from_settings(cls, settings: Settings) -> MetaTestConfig:
        token = settings.meta_test_access_token
        if (
            settings.messaging_mode != "META_TEST"
            or token is None
            or not settings.meta_graph_api_version
            or not settings.meta_test_waba_id
            or not settings.meta_test_phone_number_id
        ):
            raise ValueError("META_TEST is not configured")
        return cls(
            graph_version=settings.meta_graph_api_version,
            access_token=token.get_secret_value(),
            waba_id=settings.meta_test_waba_id,
            phone_number_id=settings.meta_test_phone_number_id,
            allowlist=frozenset(settings.meta_test_recipient_allowlist),
        )


class MetaTestAdapter:
    mode: Literal["MOCK", "META_TEST"] = "META_TEST"

    def __init__(self, config: MetaTestConfig, http: httpx.Client) -> None:
        self._config = config
        self._http = http

    def _url(self, path: str) -> str:
        return f"{GRAPH_HOST}/{self._config.graph_version}/{path}"

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._config.access_token}"}

    def _is_test_account(self, account: Account) -> bool:
        return (account.waba_id, account.phone_number_id) == (
            self._config.waba_id,
            self._config.phone_number_id,
        )

    def validate_account(self, account: Account) -> AccountCheck:
        if not self._is_test_account(account):
            return AccountCheck(status="ERROR", reason="not the configured test account")
        try:
            response = self._http.get(
                self._url(account.phone_number_id),
                headers=self._headers(),
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except httpx.HTTPError:
            return AccountCheck(status="ERROR", reason="provider unreachable")
        if response.status_code == 200:
            return AccountCheck(status="CONNECTED")
        return AccountCheck(status="ERROR", reason=f"provider answered {response.status_code}")

    def send_template(self, account: Account, message: TemplateMessage) -> SendResult:
        refused = refuse_unless_sendable(account)
        if refused:
            return refused
        if not self._is_test_account(account):
            return Rejected(reason="not the configured test account", retryable=False, code="TEST")
        phone = message.recipient.phone_e164
        # The allowlist holds phone numbers, so a user-ID-only recipient is never reached here.
        if phone is None or phone not in self._config.allowlist:
            return Rejected(reason="recipient is not allowlisted", retryable=False, code="TEST")
        body: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "to": phone.removeprefix("+"),
            "type": "template",
            "template": {
                "name": message.template_name,
                "language": {"code": message.language},
                "components": message.components,
            },
            "biz_opaque_callback_data": message.message_id,
        }
        try:
            response = self._http.post(
                self._url(f"{account.phone_number_id}/messages"),
                headers=self._headers(),
                json=body,
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except httpx.ConnectError, httpx.ConnectTimeout:
            # The request never reached Meta.
            return Rejected(reason="provider unreachable", retryable=True, code="CONNECT")
        except httpx.HTTPError:
            return Unknown(reason="no answer after the request was sent")
        return _classify(response)


def _classify(response: httpx.Response) -> SendResult:
    status = response.status_code
    try:
        data: Any = response.json()
    except ValueError:
        data = None
    if status == 200 and isinstance(data, dict):
        messages = data.get("messages")
        if isinstance(messages, list) and messages and isinstance(messages[0], dict):
            provider_id = messages[0].get("id")
            if isinstance(provider_id, str) and provider_id:
                return Accepted(provider_message_id=provider_id)
        return Unknown(reason="success response without a message ID")
    code = None
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        raw = data["error"].get("code")
        code = str(raw) if raw is not None else None
    if status == 429:
        return Rejected(reason="rate limited", retryable=True, code=code or "429")
    if 400 <= status < 500:
        # Error codes are not mapped to retries until verified against the official docs.
        return Rejected(reason=f"provider refused ({status})", retryable=False, code=code)
    return Unknown(reason=f"provider answered {status}")
