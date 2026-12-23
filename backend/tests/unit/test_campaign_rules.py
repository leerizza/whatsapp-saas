"""Campaign rules without a database (Sprint 3 slice 3.1, D27 to D30)."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.core import campaigns as rules

BODY = [{"type": "BODY", "text": "Halo {{1}}, pesanan {{2}} siap. Terima kasih, {{1}}."}]


def test_placeholders_are_read_once_in_provider_order() -> None:
    assert rules.placeholders(BODY) == ["1", "2"]
    reordered = [{"type": "BODY", "text": "{{10}} {{2}} {{nama}} {{1}}"}]
    assert rules.placeholders(reordered) == ["1", "2", "10", "nama"]
    assert rules.placeholders([{"type": "HEADER", "text": "{{1}}"}]) == []


def test_render_fills_the_body_and_the_provider_parameters_alike() -> None:
    rendered = rules.render(BODY, {"1": "Siti", "2": "A-17"})
    assert rendered.body == "Halo Siti, pesanan A-17 siap. Terima kasih, Siti."
    assert rendered.components == [
        {
            "type": "body",
            "parameters": [{"type": "text", "text": "Siti"}, {"type": "text", "text": "A-17"}],
        }
    ]
    assert rendered.missing == []


def test_a_missing_value_stays_visible_and_is_listed() -> None:
    rendered = rules.render(BODY, {"1": "Siti", "2": ""})
    assert rendered.body == "Halo Siti, pesanan {{2}} siap. Terima kasih, Siti."
    assert rendered.missing == ["2"]


def test_a_template_without_variables_sends_no_parameters() -> None:
    plain = [{"type": "BODY", "text": "Toko buka besok."}]
    assert rules.render(plain, {}).components == []


def test_sources_are_contact_fields_attributes_or_fixed_text() -> None:
    contact = {"full_name": " Siti ", "email": None, "custom_attributes": {"jam": "09.00"}}
    assert rules.resolve("full_name", contact) == "Siti"
    assert rules.resolve("email", contact) == ""
    assert rules.resolve("attr:jam", contact) == "09.00"
    assert rules.resolve("attr:tidak_ada", contact) == ""
    assert rules.resolve("text:Toko Maju", contact) == "Toko Maju"
    for bad in ("phone_e164", "attr:", "text:", "attr:a b", "custom_attributes"):
        assert not rules.valid_source(bad), bad


def test_a_mapping_must_cover_exactly_the_template_variables() -> None:
    assert rules.mapping_problem(["1", "2"], {"1": "full_name", "2": "attr:x"}) is None
    assert rules.mapping_problem(["1", "2"], {"1": "full_name"}) == "VARIABLE_UNMAPPED"
    assert rules.mapping_problem(["1"], {"1": "full_name", "2": "email"}) == "VARIABLE_UNMAPPED"
    assert rules.mapping_problem(["1"], {"1": "phone"}) == "VARIABLE_SOURCE_INVALID"


def test_purpose_fixes_the_template_category() -> None:
    assert rules.CATEGORY_FOR_PURPOSE == {
        "APPOINTMENT": "UTILITY",
        "ORDER_UPDATE": "UTILITY",
        "CUSTOMER_CARE": "UTILITY",
        "CONSENTED_MARKETING": "MARKETING",
    }


def test_an_estimate_rounds_up_and_is_unknown_when_any_rate_is() -> None:
    assert rules.estimate_minor([Decimal("0.4"), Decimal("0.4")]) == 1
    assert rules.estimate_minor([Decimal(30000)] * 3) == 90000
    assert rules.estimate_minor([]) == 0
    assert rules.estimate_minor([Decimal(1), None]) is None


def test_the_country_comes_from_the_number() -> None:
    assert rules.country_of("+628120000001") == "ID"
    assert rules.country_of("+6591234567") == "SG"
    assert rules.country_of(None) is None
    assert rules.country_of("+999123") is None


def test_the_period_is_the_calendar_month_in_the_workspace_timezone() -> None:
    # 31 December 20:00 UTC is already 1 January in Jakarta (UTC+7).
    start, end = rules.period_of(datetime(2026, 12, 31, 20, 0, tzinfo=UTC), "Asia/Jakarta")
    assert start == datetime(2026, 12, 31, 17, 0, tzinfo=UTC)
    assert end == datetime(2027, 1, 31, 17, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("utc_hour", "quiet"),
    [(13, False), (14, True), (23, True), (0, True), (1, False)],
)
def test_quiet_hours_can_cross_midnight(utc_hour: int, quiet: bool) -> None:
    # Jakarta is UTC+7: 21:00-08:00 local is 14:00-01:00 UTC.
    moment = datetime(2026, 12, 23, utc_hour, 0, tzinfo=UTC)
    assert rules.in_quiet_hours(moment, "Asia/Jakarta", rules.DEFAULT_QUIET_HOURS) is quiet


def test_equal_start_and_end_means_no_quiet_hours() -> None:
    moment = datetime(2026, 12, 23, 3, 0, tzinfo=UTC)
    assert not rules.in_quiet_hours(moment, "UTC", {"start": "03:00", "end": "03:00"})


def test_the_preview_hash_ignores_key_order() -> None:
    assert rules.preview_hash({"a": 1, "b": [2]}) == rules.preview_hash({"b": [2], "a": 1})
    assert rules.preview_hash({"a": 1}) != rules.preview_hash({"a": 2})


def test_a_quiet_send_waits_for_the_next_local_end() -> None:
    quiet = rules.DEFAULT_QUIET_HOURS  # 21:00-08:00 Jakarta, 14:00-01:00 UTC
    evening = datetime(2026, 12, 23, 15, 30, tzinfo=UTC)  # 22:30 local
    assert rules.quiet_until(evening, "Asia/Jakarta", quiet) == datetime(
        2026, 12, 24, 1, 0, tzinfo=UTC
    )
    early = datetime(2026, 12, 23, 0, 30, tzinfo=UTC)  # 07:30 local, same morning
    assert rules.quiet_until(early, "Asia/Jakarta", quiet) == datetime(
        2026, 12, 23, 1, 0, tzinfo=UTC
    )
    noon = datetime(2026, 12, 23, 5, 0, tzinfo=UTC)
    assert rules.quiet_until(noon, "Asia/Jakarta", quiet) is None


def test_due_means_no_schedule_or_a_past_one() -> None:
    now = datetime(2026, 12, 23, 5, 0, tzinfo=UTC)
    assert rules.is_due(None, now)
    assert rules.is_due(now, now)
    assert not rules.is_due(datetime(2026, 12, 23, 6, 0, tzinfo=UTC), now)
