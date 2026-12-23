"""Adapter contract: UAT-008a (700 MOCK sends, zero network), UAT-010a (restricted account)
and the META_TEST guards, with Meta replaced by an in-process transport. Nothing here can
reach Meta or a real recipient."""

import json
import socket
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

from app.core.config import Settings
from app.integrations.whatsapp import build_adapter
from app.integrations.whatsapp.base import (
    Accepted,
    Account,
    ProviderTemplate,
    Recipient,
    Rejected,
    TemplateDraft,
    TemplateListFailed,
    TemplateMessage,
    TemplateRefused,
    TemplateSubmitted,
    TemplateUnknown,
    TextMessage,
    Unknown,
    normalize_template_status,
)
from app.integrations.whatsapp.meta_test import PROVIDERS, MetaTestAdapter, MetaTestConfig
from app.integrations.whatsapp.mock import MockAdapter, MockScenario
from tests.unit.test_settings import BASE

ACCOUNT = Account(waba_id="waba-test", phone_number_id="pn-test", status="CONNECTED")
ALLOWED = "+6281200000001"
META = {
    **BASE,
    "messaging_mode": "META_TEST",
    "meta_app_secret": "app-secret-value",
    "meta_webhook_verify_token": "verify-token-value",
    "meta_graph_api_version": "v99.0",
    "meta_test_waba_id": "waba-test",
    "meta_test_phone_number_id": "pn-test",
    "meta_test_access_token": "token-value-not-real",
    "meta_test_recipient_allowlist": ALLOWED,
}


def message(n: int, phone: str | None = ALLOWED, user_id: str | None = None) -> TemplateMessage:
    return TemplateMessage(
        message_id=f"msg-{n:04d}",
        recipient=Recipient(phone_e164=phone, user_id=user_id),
        template_name="pengingat_janji",
        language="id",
    )


@pytest.fixture
def no_network(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Records, and blocks, every attempt to open a connection."""
    attempts: list[str] = []

    def blocked(*args: Any, **kwargs: Any) -> Any:
        attempts.append(repr(args[:2]))
        raise AssertionError("network access attempted")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", blocked)
    yield attempts


def test_uat_008a_700_mock_sends_make_no_network_request(no_network: list[str]) -> None:
    adapter = MockAdapter()
    results = [adapter.send_template(ACCOUNT, message(n, f"+62812{n:07d}")) for n in range(700)]
    assert all(isinstance(result, Accepted) for result in results)
    ids = {result.provider_message_id for result in results if isinstance(result, Accepted)}
    assert len(ids) == 700
    assert len(adapter.sent) == 700
    assert no_network == []
    # Deterministic: the same message gets the same provider ID.
    assert adapter.send_template(ACCOUNT, message(0, "+628120000000")) == results[0]


def test_mock_scenarios_cover_every_outcome(no_network: list[str]) -> None:
    scenario = MockScenario(
        outcomes={"+6281111111111": "REJECT", "+6282222222222": "RATE_LIMIT", "ID.1": "TIMEOUT"}
    )
    adapter = MockAdapter(scenario)
    assert adapter.send_template(ACCOUNT, message(1, "+6281111111111")) == Rejected(
        "simulated permanent rejection", retryable=False, code="MOCK"
    )
    rate_limited = adapter.send_template(ACCOUNT, message(2, "+6282222222222"))
    assert isinstance(rate_limited, Rejected) and rate_limited.retryable
    assert isinstance(adapter.send_template(ACCOUNT, message(3, None, "ID.1")), Unknown)
    assert no_network == []


@pytest.mark.parametrize("status", ["RESTRICTED", "DISCONNECTED", "PENDING", "ERROR"])
def test_uat_010a_unsendable_account_is_refused_before_the_adapter_acts(status: str) -> None:
    account = Account(waba_id="waba-test", phone_number_id="pn-test", status=status)  # type: ignore[arg-type]
    mock = MockAdapter()
    result = mock.send_template(account, message(1))
    assert isinstance(result, Rejected) and not result.retryable and result.code == "ACCOUNT"
    assert mock.sent == []
    calls: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200)

    meta = meta_adapter(record)
    assert isinstance(meta.send_template(account, message(1)), Rejected)
    assert calls == []


def test_mock_reports_a_simulated_restriction() -> None:
    adapter = MockAdapter(MockScenario(account_status={"pn-test": "RESTRICTED"}))
    check = adapter.validate_account(ACCOUNT)
    assert check.status == "RESTRICTED"


def test_mode_is_chosen_by_the_server() -> None:
    with httpx.Client() as http:
        assert isinstance(build_adapter(Settings.model_validate(BASE), http), MockAdapter)
        assert isinstance(build_adapter(Settings.model_validate(META), http), MetaTestAdapter)


def meta_adapter(handler: Callable[[httpx.Request], Any]) -> MetaTestAdapter:
    def respond(request: httpx.Request) -> httpx.Response:
        response = handler(request)
        if isinstance(response, Exception):
            raise response
        assert isinstance(response, httpx.Response)
        return response

    http = httpx.Client(transport=httpx.MockTransport(respond))
    return MetaTestAdapter(MetaTestConfig.from_settings(Settings.model_validate(META)), http)


def test_meta_test_sends_only_to_allowlisted_numbers_on_the_test_account() -> None:
    calls: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.TEST1"}]})

    adapter = meta_adapter(record)
    for refused in (
        adapter.send_template(ACCOUNT, message(1, "+6289999999999")),
        adapter.send_template(ACCOUNT, message(2, None, "ID.123")),
        adapter.send_template(
            Account(waba_id="other", phone_number_id="pn-other", status="CONNECTED"), message(3)
        ),
    ):
        assert isinstance(refused, Rejected) and refused.code == "TEST"
    assert calls == []

    assert adapter.send_template(ACCOUNT, message(4)) == Accepted("wamid.TEST1")
    (request,) = calls
    assert str(request.url) == "https://graph.facebook.com/v99.0/pn-test/messages"
    assert request.headers["authorization"] == "Bearer token-value-not-real"
    body = json.loads(request.content)
    assert body["to"] == ALLOWED.removeprefix("+")
    assert body["type"] == "template"
    assert body["biz_opaque_callback_data"] == "msg-0004"


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (httpx.Response(200, json={"messages": []}), Unknown),
        (httpx.Response(200, text="not json"), Unknown),
        (httpx.Response(500), Unknown),
        (httpx.Response(302, headers={"location": "https://example.com/"}), Unknown),
        (httpx.ReadTimeout("slow"), Unknown),
        (httpx.ConnectError("down"), Rejected),
        (httpx.Response(429, json={"error": {"code": 130429}}), Rejected),
        (httpx.Response(400, json={"error": {"code": 131026}}), Rejected),
    ],
)
def test_meta_test_never_mistakes_doubt_for_acceptance(answer: Any, expected: type) -> None:
    result = meta_adapter(lambda _: answer).send_template(ACCOUNT, message(1))
    assert isinstance(result, expected)
    if isinstance(answer, httpx.Response) and answer.status_code == 429:
        assert isinstance(result, Rejected) and result.retryable and result.code == "130429"
    if isinstance(answer, httpx.Response) and answer.status_code == 400:
        assert isinstance(result, Rejected) and not result.retryable
    if isinstance(answer, httpx.ConnectError):
        assert isinstance(result, Rejected) and result.retryable


def health(verdict: object, *entities: dict[str, Any]) -> httpx.Response:
    status = {"can_send_message": verdict, "entities": list(entities)}
    return httpx.Response(200, json={"id": "pn-test", "health_status": status})


def test_meta_test_validation_follows_the_provider_health() -> None:
    """D17: a readable number on a blocked WABA is RESTRICTED, not CONNECTED."""
    calls: list[httpx.Request] = []

    def blocked(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return health(
            "BLOCKED",
            {"entity_type": "PHONE_NUMBER", "can_send_message": "AVAILABLE"},
            {
                "entity_type": "WABA",
                "id": "private-waba",
                "can_send_message": "BLOCKED",
                "errors": [{"error_code": 141006, "error_description": "provider text"}],
            },
            {
                "entity_type": "BUSINESS",
                "can_send_message": "BLOCKED",
                "errors": [{"error_code": 141010}, {"error_code": 131000}],
            },
        )

    check = meta_adapter(blocked).validate_account(ACCOUNT)
    assert check.status == "RESTRICTED"
    assert check.reason == "blocked: WABA 141006; BUSINESS 141010 131000"
    assert calls[0].method == "GET" and calls[0].url.params["fields"] == "health_status"

    limited = meta_adapter(lambda _: health("LIMITED")).validate_account(ACCOUNT)
    assert (limited.status, limited.reason) == ("CONNECTED", "limited: no detail given")


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, json={"id": "pn-test"}),
        httpx.Response(200, json={"health_status": "AVAILABLE"}),
        httpx.Response(200, json=[]),
        httpx.Response(200, text="not json"),
        health("SOMETHING_NEW"),
        health(None),
    ],
)
def test_unclear_provider_health_is_an_error(response: httpx.Response) -> None:
    assert meta_adapter(lambda _: response).validate_account(ACCOUNT).status == "ERROR"


def test_meta_test_validates_only_the_configured_account() -> None:
    adapter = meta_adapter(lambda _: health("AVAILABLE"))
    assert adapter.validate_account(ACCOUNT).status == "CONNECTED"
    other = Account(waba_id="other", phone_number_id="pn-other", status="PENDING")
    assert adapter.validate_account(other).status == "ERROR"
    failing = meta_adapter(lambda _: httpx.ConnectError("down"))
    assert failing.validate_account(ACCOUNT).status == "ERROR"


# Templates (FR-07) ----------------------------------------------------------------

DRAFT = TemplateDraft(
    name="pengingat_janji",
    language="id",
    category="UTILITY",
    components=[{"type": "BODY", "text": "Halo {{1}}"}],
)


def test_an_unknown_provider_status_is_never_approved() -> None:
    """Failing closed for a template means it cannot be sent, not that it is approved."""
    assert normalize_template_status("APPROVED") == "APPROVED"
    assert normalize_template_status("in_appeal") == "PENDING"
    for raw in ("PENDING_DELETION", "DELETED", "SOMETHING_NEW", ""):
        assert normalize_template_status(raw) == "DISABLED", raw


def test_mock_submit_is_pending_deterministic_and_offline(no_network: list[str]) -> None:
    adapter = MockAdapter()
    first = adapter.submit_template(ACCOUNT, DRAFT)
    second = adapter.submit_template(ACCOUNT, DRAFT)
    assert isinstance(first, TemplateSubmitted) and isinstance(second, TemplateSubmitted)
    # A submission is never an approval, and the same draft always gets the same ID.
    assert first.status == "PENDING"
    assert first.provider_template_id == second.provider_template_id
    assert adapter.submitted == [DRAFT, DRAFT]
    assert not no_network


def test_mock_submit_follows_the_scenario_and_refuses_an_unsendable_account() -> None:
    scenario = MockScenario(
        template_status={"pengingat_janji": "APPROVED"},
        refuse_templates={"promo_akhir_tahun": "wording not allowed"},
    )
    adapter = MockAdapter(scenario)
    approved = adapter.submit_template(ACCOUNT, DRAFT)
    assert isinstance(approved, TemplateSubmitted) and approved.status == "APPROVED"

    refused = adapter.submit_template(
        ACCOUNT,
        TemplateDraft(name="promo_akhir_tahun", language="id", category="MARKETING"),
    )
    assert isinstance(refused, TemplateRefused) and not refused.retryable

    restricted = Account(waba_id="waba-test", phone_number_id="pn-test", status="RESTRICTED")
    blocked = adapter.submit_template(restricted, DRAFT)
    assert isinstance(blocked, TemplateRefused) and blocked.code == "ACCOUNT"
    # The refused drafts never reached the provider.
    assert [draft.name for draft in adapter.submitted] == ["pengingat_janji"]


def test_mock_decides_review_by_name_prefix_only_in_the_simulator() -> None:
    """D33: browser tests reach an approved template without a webhook or a real review."""
    adapter = MockAdapter()
    verdicts = {
        name: adapter.submit_template(
            ACCOUNT, TemplateDraft(name=name, language="id", category="UTILITY")
        )
        for name in ("mock_approved_janji", "mock_rejected_janji", "janji_mock_approved_")
    }
    assert {
        name: result.status if isinstance(result, TemplateSubmitted) else None
        for name, result in verdicts.items()
    } == {
        "mock_approved_janji": "APPROVED",
        "mock_rejected_janji": "REJECTED",
        # Only a prefix counts; anything else stays the realistic PENDING.
        "janji_mock_approved_": "PENDING",
    }
    # An explicit scenario entry still wins over the name.
    pinned = MockAdapter(MockScenario(template_status={"mock_approved_janji": "PENDING"}))
    result = pinned.submit_template(
        ACCOUNT, TemplateDraft(name="mock_approved_janji", language="id", category="UTILITY")
    )
    assert isinstance(result, TemplateSubmitted) and result.status == "PENDING"


def test_mock_lists_the_templates_of_its_scenario() -> None:
    found = ProviderTemplate(
        provider_template_id="mock-tpl-1",
        name="pengingat_janji",
        language="id",
        category="UTILITY",
        status="APPROVED",
        provider_status_raw="MOCK_APPROVED",
    )
    adapter = MockAdapter(MockScenario(provider_templates={"pn-test": [found]}))
    assert adapter.list_templates(ACCOUNT) == [found]
    other = Account(waba_id="waba-test", phone_number_id="pn-other", status="CONNECTED")
    assert adapter.list_templates(other) == []


def test_meta_test_submits_only_on_the_test_waba() -> None:
    calls: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"id": "123456", "status": "PENDING"})

    adapter = meta_adapter(record)
    taken = adapter.submit_template(ACCOUNT, DRAFT)
    assert isinstance(taken, TemplateSubmitted)
    assert (taken.provider_template_id, taken.status) == ("123456", "PENDING")
    assert calls[0].url.path.endswith("/waba-test/message_templates")
    assert json.loads(calls[0].content)["name"] == "pengingat_janji"

    other = Account(waba_id="waba-other", phone_number_id="pn-other", status="CONNECTED")
    refused = adapter.submit_template(other, DRAFT)
    assert isinstance(refused, TemplateRefused) and refused.code == "TEST"
    assert len(calls) == 1


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, json={"status": "PENDING"}),
        httpx.Response(500, text="boom"),
        httpx.Response(302, headers={"location": "https://example.com"}),
        httpx.ReadTimeout("slow"),
    ],
)
def test_meta_test_unconfirmed_submission_is_unknown(answer: Any) -> None:
    result = meta_adapter(lambda _: answer).submit_template(ACCOUNT, DRAFT)
    assert isinstance(result, TemplateUnknown)


def test_meta_test_refusals_say_whether_they_are_about_the_wording() -> None:
    for status, verdict in ((400, True), (401, False), (403, False)):
        answer = httpx.Response(status, json={"error": {"code": 100}})
        result = meta_adapter(MagicMock(return_value=answer)).submit_template(ACCOUNT, DRAFT)
        assert isinstance(result, TemplateRefused)
        assert (result.retryable, result.verdict) == (False, verdict)


def test_meta_test_edits_an_existing_template_by_its_id() -> None:
    calls: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"success": True})

    adapter = meta_adapter(record)
    same = replace(DRAFT, provider_template_id="123456", category_changed=False)
    taken = adapter.submit_template(ACCOUNT, same)
    assert taken == TemplateSubmitted("123456", "PENDING", "PENDING")
    assert calls[0].url.path == "/v99.0/123456"
    assert json.loads(calls[0].content) == {"components": DRAFT.components}
    adapter.submit_template(ACCOUNT, replace(same, category_changed=True))
    assert json.loads(calls[1].content)["category"] == DRAFT.category

    odd = adapter.submit_template(ACCOUNT, replace(same, provider_template_id="../other"))
    assert isinstance(odd, TemplateRefused) and not odd.verdict
    assert len(calls) == 2


def test_meta_test_submission_rate_limit_is_retryable() -> None:
    adapter = meta_adapter(lambda _: httpx.Response(429, json={"error": {"code": 80007}}))
    result = adapter.submit_template(ACCOUNT, DRAFT)
    assert isinstance(result, TemplateRefused)
    assert (result.retryable, result.code) == (True, "80007")


def test_meta_test_sync_reads_what_it_understands_and_skips_the_rest() -> None:
    body = {
        "data": [
            {
                "id": "1",
                "name": "pengingat_janji",
                "language": "id",
                "category": "UTILITY",
                "status": "APPROVED",
                "components": [{"type": "BODY", "text": "Halo"}],
            },
            {"id": "2", "name": "tanpa_status", "language": "id"},
            {
                "id": "3",
                "name": "aneh",
                "language": "id",
                "category": "UTILITY",
                "status": "SOMETHING_NEW",
            },
        ]
    }
    adapter = meta_adapter(lambda _: httpx.Response(200, json=body))
    found = adapter.list_templates(ACCOUNT)
    assert isinstance(found, list)
    assert [(item.name, item.status) for item in found] == [
        ("pengingat_janji", "APPROVED"),
        ("aneh", "DISABLED"),
    ]
    assert found[0].components == [{"type": "BODY", "text": "Halo"}]


def test_meta_test_sync_reads_every_page_by_cursor() -> None:
    calls: list[httpx.Request] = []

    def entry(number: int) -> dict[str, str]:
        return {
            "id": str(number),
            "name": f"t_{number}",
            "language": "id",
            "category": "UTILITY",
            "status": "APPROVED",
        }

    def pages(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if "after" in request.url.params:
            return httpx.Response(200, json={"data": [entry(2)], "paging": {"cursors": {}}})
        paging = {"cursors": {"after": "CURSOR"}, "next": "https://evil.example/steal"}
        return httpx.Response(200, json={"data": [entry(1)], "paging": paging})

    found = meta_adapter(pages).list_templates(ACCOUNT)
    assert isinstance(found, list) and [item.name for item in found] == ["t_1", "t_2"]
    assert {call.url.host for call in calls} == {"graph.facebook.com"}
    assert calls[1].url.params["after"] == "CURSOR"


@pytest.mark.parametrize(
    ("answer", "retryable"),
    [
        (httpx.Response(500, text="boom"), True),
        (httpx.Response(429, json={}), True),
        (httpx.Response(401, json={"error": {"code": 190}}), False),
        (httpx.Response(200, text="not json"), True),
        (httpx.Response(200, json={"data": [], "paging": {"next": "https://x"}}), True),
        (httpx.ConnectError("down"), True),
    ],
)
def test_meta_test_sync_reports_a_failure(answer: Any, retryable: bool) -> None:
    """An unread list must not look like an account without templates."""
    result = meta_adapter(lambda _: answer).list_templates(ACCOUNT)
    assert isinstance(result, TemplateListFailed) and result.retryable == retryable


def test_meta_test_submission_that_never_left_is_retryable() -> None:
    result = meta_adapter(lambda _: httpx.ConnectError("down")).submit_template(ACCOUNT, DRAFT)
    assert isinstance(result, TemplateRefused) and result.retryable


# Kapso sandbox (D25) ------------------------------------------------------------------

KAPSO = {**META, "meta_test_provider": "KAPSO", "meta_test_access_token": "kapso-key-not-real"}


def kapso_adapter(handler: Callable[[httpx.Request], httpx.Response]) -> MetaTestAdapter:
    http = httpx.Client(transport=httpx.MockTransport(handler))
    return MetaTestAdapter(MetaTestConfig.from_settings(Settings.model_validate(KAPSO)), http)


def text_message(n: int, phone: str | None = ALLOWED) -> TextMessage:
    return TextMessage(f"msg-{n:04d}", Recipient(phone_e164=phone), "Pesan uji sistem, abaikan.")


def test_kapso_sends_free_text_to_its_own_host_with_its_own_header() -> None:
    calls: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.KAPSO1"}]})

    adapter = kapso_adapter(record)
    assert adapter.send_text(ACCOUNT, text_message(1)) == Accepted("wamid.KAPSO1")
    (request,) = calls
    assert str(request.url) == "https://api.kapso.ai/meta/whatsapp/v99.0/pn-test/messages"
    assert request.headers["x-api-key"] == "kapso-key-not-real"
    assert "authorization" not in request.headers  # the key is never sent as a Meta token
    body = json.loads(request.content)
    assert body == {
        "messaging_product": "whatsapp",
        "to": ALLOWED.removeprefix("+"),
        "type": "text",
        "text": {"body": "Pesan uji sistem, abaikan.", "preview_url": False},
        "biz_opaque_callback_data": "msg-0001",
    }


def test_kapso_text_keeps_every_guard_of_a_template_send() -> None:
    calls: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.KAPSO1"}]})

    adapter = kapso_adapter(record)
    other = Account(waba_id="other", phone_number_id="pn-other", status="CONNECTED")
    restricted = Account(waba_id="waba-test", phone_number_id="pn-test", status="RESTRICTED")
    for refused in (
        adapter.send_text(ACCOUNT, text_message(1, "+6289999999999")),
        adapter.send_text(other, text_message(2)),
        adapter.send_text(restricted, text_message(3)),
    ):
        assert isinstance(refused, Rejected) and not refused.retryable
    assert calls == []


def test_free_text_is_never_sent_through_meta() -> None:
    calls: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200)

    adapter = meta_adapter(record)
    result = adapter.send_text(ACCOUNT, text_message(1))
    assert isinstance(result, Rejected) and result.code == "TEST" and not result.retryable
    assert calls == []


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (httpx.Response(200, json={}), Unknown),
        (httpx.Response(502), Unknown),
        (httpx.ReadTimeout("slow"), Unknown),
        (httpx.ConnectError("down"), Rejected),
        (httpx.Response(401, json={"error": {"code": 190}}), Rejected),
    ],
)
def test_kapso_doubt_is_unknown_never_acceptance(answer: Any, expected: type) -> None:
    def respond(_: httpx.Request) -> httpx.Response:
        if isinstance(answer, Exception):
            raise answer
        assert isinstance(answer, httpx.Response)
        return answer

    assert isinstance(kapso_adapter(respond).send_text(ACCOUNT, text_message(1)), expected)


def test_only_two_hosts_can_ever_be_called() -> None:
    assert {host for host, _ in PROVIDERS.values()} == {
        "https://graph.facebook.com",
        "https://api.kapso.ai/meta/whatsapp",
    }


def test_mock_text_is_offline_and_follows_the_scenario(no_network: list[str]) -> None:
    adapter = MockAdapter(MockScenario(outcomes={"+6281200000009": "TIMEOUT"}))
    assert isinstance(adapter.send_text(ACCOUNT, text_message(1)), Accepted)
    assert isinstance(adapter.send_text(ACCOUNT, text_message(2, "+6281200000009")), Unknown)
    assert [m.message_id for m in adapter.texts] == ["msg-0001", "msg-0002"]
    assert no_network == []


@pytest.mark.parametrize("body", ["", "x" * 4097])
def test_a_text_message_has_a_bounded_body(body: str) -> None:
    with pytest.raises(ValueError, match="1 to 4096"):
        TextMessage("msg-1", Recipient(phone_e164=ALLOWED), body)
