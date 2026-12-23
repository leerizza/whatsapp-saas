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
    ListResult,
    ProviderTemplate,
    Rejected,
    SendResult,
    SubmitResult,
    TemplateDraft,
    TemplateListFailed,
    TemplateMessage,
    TemplateRefused,
    TemplateSubmitted,
    TemplateUnknown,
    TextMessage,
    Unknown,
    normalize_template_status,
    refuse_unless_sendable,
)

Provider = Literal["META", "KAPSO"]

# The only hosts META_TEST may call, and how each expects the credential (D25). A setting
# picks a row; no setting can name another host.
PROVIDERS: dict[Provider, tuple[str, str]] = {
    "META": ("https://graph.facebook.com", "Authorization"),
    "KAPSO": ("https://api.kapso.ai/meta/whatsapp", "X-API-Key"),
}
TIMEOUT = httpx.Timeout(10.0, connect=5.0)
MAX_TEMPLATE_PAGES = 100


@dataclass(frozen=True)
class MetaTestConfig:
    graph_version: str
    access_token: str
    waba_id: str
    phone_number_id: str
    allowlist: frozenset[str]
    provider: Provider = "META"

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
            provider=settings.meta_test_provider,
        )


class MetaTestAdapter:
    mode: Literal["MOCK", "META_TEST"] = "META_TEST"

    def __init__(self, config: MetaTestConfig, http: httpx.Client) -> None:
        self._config = config
        self._http = http

    def _url(self, path: str) -> str:
        host, _ = PROVIDERS[self._config.provider]
        return f"{host}/{self._config.graph_version}/{path}"

    def _headers(self) -> dict[str, str]:
        _, header = PROVIDERS[self._config.provider]
        token = self._config.access_token
        return {header: f"Bearer {token}" if header == "Authorization" else token}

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
        return self._send(
            account,
            message.recipient.phone_e164,
            {
                "type": "template",
                "template": {
                    "name": message.template_name,
                    "language": {"code": message.language},
                    "components": message.components,
                },
                "biz_opaque_callback_data": message.message_id,
            },
        )

    def send_text(self, account: Account, message: TextMessage) -> SendResult:
        """Free text, for the Kapso sandbox only (D25). Never sent to a Meta number: D12
        approves one template send, not free text."""
        if self._config.provider != "KAPSO":
            return Rejected(
                reason="free text is only for the Kapso sandbox", retryable=False, code="TEST"
            )
        return self._send(
            account,
            message.recipient.phone_e164,
            {
                "type": "text",
                "text": {"body": message.body, "preview_url": False},
                "biz_opaque_callback_data": message.message_id,
            },
        )

    def _send(self, account: Account, phone: str | None, content: dict[str, Any]) -> SendResult:
        refused = refuse_unless_sendable(account)
        if refused:
            return refused
        if not self._is_test_account(account):
            return Rejected(reason="not the configured test account", retryable=False, code="TEST")
        # The allowlist holds phone numbers, so a user-ID-only recipient is never reached here.
        if phone is None or phone not in self._config.allowlist:
            return Rejected(reason="recipient is not allowlisted", retryable=False, code="TEST")
        body: dict[str, Any] = {
            "messaging_product": "whatsapp",
            "to": phone.removeprefix("+"),
            **content,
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
        """Creates the template on the test WABA, or edits the one it already has: creating
        the same name and language again is refused. Approval is Meta's to give, later.

        Unverified against the live API while the test WABA is blocked (D20).
        """
        if not self._is_test_account(account):
            return TemplateRefused(
                reason="not the configured test account",
                retryable=False,
                code="TEST",
                verdict=False,
            )
        existing = draft.provider_template_id
        body: dict[str, Any] = {"components": draft.components}
        if existing is None:
            path = f"{self._config.waba_id}/message_templates"
            body |= {"name": draft.name, "language": draft.language, "category": draft.category}
        elif existing.isascii() and existing.isdigit():
            path = existing
            if draft.category_changed:
                body["category"] = draft.category
        else:
            return TemplateRefused(
                reason="not a Meta template ID", retryable=False, code="TEST", verdict=False
            )
        try:
            response = self._http.post(
                self._url(path),
                headers=self._headers(),
                json=body,
                timeout=TIMEOUT,
                follow_redirects=False,
            )
        except httpx.ConnectError, httpx.ConnectTimeout:
            # The request never reached Meta.
            return TemplateRefused(reason="provider unreachable", retryable=True, code="CONNECT")
        except httpx.HTTPError:
            return TemplateUnknown(reason="no answer after the request was sent")
        return _classify_submission(response, existing)

    def list_templates(self, account: Account) -> ListResult:
        """Reads every page, or reports a failure: a partial list must not look complete."""
        if not self._is_test_account(account):
            return TemplateListFailed(reason="not the configured test account", retryable=False)
        found: list[ProviderTemplate] = []
        params = {"fields": "id,name,language,category,status,components", "limit": "100"}
        for _ in range(MAX_TEMPLATE_PAGES):
            try:
                response = self._http.get(
                    self._url(f"{self._config.waba_id}/message_templates"),
                    params=params,
                    headers=self._headers(),
                    timeout=TIMEOUT,
                    follow_redirects=False,
                )
            except httpx.HTTPError:
                return TemplateListFailed(reason="provider unreachable", retryable=True)
            status = response.status_code
            if status != 200:
                return TemplateListFailed(
                    reason=f"provider answered {status}", retryable=status == 429 or status >= 500
                )
            page = _template_page(response)
            if page is None:
                return TemplateListFailed(reason="unreadable template list", retryable=True)
            entries, after = page
            found += entries
            if after is None:
                return found
            # Only the cursor is used. The `next` URL is never followed: it would receive
            # the token.
            params = {**params, "after": after}
        return TemplateListFailed(reason="too many template pages", retryable=False)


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


def _retry_after(response: httpx.Response) -> float | None:
    """The Retry-After header in seconds, if the provider sent one (UAT-009)."""
    value = response.headers.get("Retry-After", "")
    return float(value) if value.isdigit() else None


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
        return Rejected(
            reason="rate limited",
            retryable=True,
            code=code or "429",
            retry_after=_retry_after(response),
        )
    if 400 <= status < 500:
        # Error codes are not mapped to retries until verified against the official docs.
        return Rejected(reason=f"provider refused ({status})", retryable=False, code=code)
    return Unknown(reason=f"provider answered {status}")


def _classify_submission(response: httpx.Response, existing: str | None) -> SubmitResult:
    """A creation answers with the template ID; an edit confirms the ID it was sent to."""
    try:
        data: Any = response.json()
    except ValueError:
        data = None
    status = response.status_code
    if status in (200, 201):
        answer = data if isinstance(data, dict) else {}
        provider_id = answer.get("id")
        if existing is not None:
            provider_id = existing if answer.get("success") is True else None
        if isinstance(provider_id, str) and provider_id:
            raw = answer.get("status")
            raw_status = raw if isinstance(raw, str) else "PENDING"
            return TemplateSubmitted(
                provider_template_id=provider_id,
                status=normalize_template_status(raw_status),
                provider_status_raw=raw_status[:128],
            )
        return TemplateUnknown(reason="success response without a confirmation")
    code = None
    if isinstance(data, dict) and isinstance(data.get("error"), dict):
        value = data["error"].get("code")
        code = str(value) if value is not None else None
    if status == 429:
        return TemplateRefused(reason="rate limited", retryable=True, code=code or "429")
    if 400 <= status < 500:
        return TemplateRefused(
            reason=f"provider refused ({status})",
            retryable=False,
            code=code,
            verdict=status not in (401, 403),
        )
    return TemplateUnknown(reason=f"provider answered {status}")


def _template_page(response: httpx.Response) -> tuple[list[ProviderTemplate], str | None] | None:
    """The templates of one page and the cursor of the next; None if it cannot be read."""
    try:
        data: Any = response.json()
    except ValueError:
        return None
    entries = data.get("data") if isinstance(data, dict) else None
    if not isinstance(entries, list):
        return None
    found: list[ProviderTemplate] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        provider_id, name = entry.get("id"), entry.get("name")
        language, raw_status = entry.get("language"), entry.get("status")
        if not (isinstance(provider_id, str) and isinstance(name, str)):
            continue
        if not (isinstance(language, str) and isinstance(raw_status, str)):
            continue
        category, components = entry.get("category"), entry.get("components")
        found.append(
            ProviderTemplate(
                provider_template_id=provider_id,
                name=name,
                language=language,
                category=category if isinstance(category, str) else "UNKNOWN",
                status=normalize_template_status(raw_status),
                provider_status_raw=raw_status[:128],
                components=[item for item in components if isinstance(item, dict)]
                if isinstance(components, list)
                else [],
            )
        )
    paging = data.get("paging")
    if not isinstance(paging, dict) or not paging.get("next"):
        return found, None
    cursors = paging.get("cursors")
    after = cursors.get("after") if isinstance(cursors, dict) else None
    # More pages exist but cannot be reached: the list is not complete.
    return (found, after) if isinstance(after, str) and after else None
