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
    ProviderTemplate,
    Rejected,
    SendResult,
    SubmitResult,
    TemplateDraft,
    TemplateMessage,
    TemplateRefused,
    TemplateSubmitted,
    Unknown,
    normalize_template_status,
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
                params={"fields": "health_status"},
                headers=self._headers(),
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except httpx.HTTPError:
            return AccountCheck(status="ERROR", reason="provider unreachable")
        if response.status_code != 200:
            return AccountCheck(status="ERROR", reason=f"provider answered {response.status_code}")
        return _health(response)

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

    def submit_template(self, account: Account, draft: TemplateDraft) -> SubmitResult:
        """Creates the template on the test WABA. Approval is Meta's to give, later.

        Unverified against the live API: the test WABA is blocked, so UAT-021 covers this
        path only in MOCK (D20).
        """
        if not self._is_test_account(account):
            return TemplateRefused(
                reason="not the configured test account", retryable=False, code="TEST"
            )
        body: dict[str, Any] = {
            "name": draft.name,
            "language": draft.language,
            "category": draft.category,
            "components": draft.components,
        }
        try:
            response = self._http.post(
                self._url(f"{self._config.waba_id}/message_templates"),
                headers=self._headers(),
                json=body,
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except httpx.HTTPError:
            # A template may exist at the provider after a failed read, so this is not
            # retried automatically; a sync reconciles it.
            return TemplateRefused(reason="provider unreachable", retryable=False, code="CONNECT")
        return _classify_submission(response)

    def list_templates(self, account: Account) -> list[ProviderTemplate]:
        """Reads the templates of the test WABA. A response that cannot be read is empty,
        so a sync never invents or removes anything."""
        if not self._is_test_account(account):
            return []
        try:
            response = self._http.get(
                self._url(f"{self._config.waba_id}/message_templates"),
                params={"fields": "id,name,language,category,status,components", "limit": "100"},
                headers=self._headers(),
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except httpx.HTTPError:
            return []
        if response.status_code != 200:
            return []
        return _provider_templates(response)


def _health(response: httpx.Response) -> AccountCheck:
    """Meta's overall verdict on sending (D17). A readable number is not enough: its WABA or
    business can be blocked while Meta still answers sends with a message ID."""
    try:
        data: Any = response.json()
    except ValueError:
        data = None
    health = data.get("health_status") if isinstance(data, dict) else None
    verdict = health.get("can_send_message") if isinstance(health, dict) else None
    if verdict == "AVAILABLE":
        return AccountCheck(status="CONNECTED")
    if verdict == "LIMITED":
        return AccountCheck(status="CONNECTED", reason=f"limited: {_blockers(health, verdict)}")
    if verdict == "BLOCKED":
        return AccountCheck(status="RESTRICTED", reason=f"blocked: {_blockers(health, verdict)}")
    return AccountCheck(status="ERROR", reason="provider did not report its health status")


def _blockers(health: Any, verdict: str) -> str:
    """Entity types and error codes only, e.g. "WABA 141006". No IDs, no provider text."""
    found: list[str] = []
    entities = health.get("entities")
    for entity in entities if isinstance(entities, list) else []:
        if not isinstance(entity, dict) or entity.get("can_send_message") != verdict:
            continue
        errors = entity.get("errors")
        codes = [
            str(error["error_code"])
            for error in (errors if isinstance(errors, list) else [])
            if isinstance(error, dict) and isinstance(error.get("error_code"), int)
        ]
        kind = entity.get("entity_type")
        name = kind if kind in ("PHONE_NUMBER", "WABA", "BUSINESS", "APP") else "OTHER"
        found.append(" ".join([name, *codes]))
    return "; ".join(found) or "no detail given"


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


def _classify_submission(response: httpx.Response) -> SubmitResult:
    """Only a response carrying a template ID counts as taken."""
    try:
        data: Any = response.json()
    except ValueError:
        data = None
    if response.status_code in (200, 201) and isinstance(data, dict):
        provider_id = data.get("id")
        if isinstance(provider_id, str) and provider_id:
            raw = data.get("status")
            raw_status = raw if isinstance(raw, str) else "PENDING"
            return TemplateSubmitted(
                provider_template_id=provider_id,
                status=normalize_template_status(raw_status),
                provider_status_raw=raw_status[:128],
            )
        return TemplateRefused(
            reason="success response without a template ID", retryable=False, code=None
        )
    code = None
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        value = data["error"].get("code")
        code = str(value) if value is not None else None
    if response.status_code == 429:
        return TemplateRefused(reason="rate limited", retryable=True, code=code or "429")
    return TemplateRefused(
        reason=f"provider refused ({response.status_code})", retryable=False, code=code
    )


def _provider_templates(response: httpx.Response) -> list[ProviderTemplate]:
    try:
        data: Any = response.json()
    except ValueError:
        return []
    entries = data.get("data") if isinstance(data, dict) else None
    found: list[ProviderTemplate] = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        provider_id, name = entry.get("id"), entry.get("name")
        language, raw_status = entry.get("language"), entry.get("status")
        category = entry.get("category")
        if not (isinstance(provider_id, str) and isinstance(name, str)):
            continue
        if not (isinstance(language, str) and isinstance(raw_status, str)):
            continue
        components = entry.get("components")
        found.append(
            ProviderTemplate(
                provider_template_id=provider_id,
                name=name,
                language=language,
                category=category if isinstance(category, str) else "UTILITY",
                status=normalize_template_status(raw_status),
                provider_status_raw=raw_status[:128],
                components=[item for item in components if isinstance(item, dict)]
                if isinstance(components, list)
                else [],
            )
        )
    return found
