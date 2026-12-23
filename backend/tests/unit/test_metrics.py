"""Metric definitions (TDD section 9, D37, UAT-026 in part)."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.core.metrics import Counts, PeriodError, period, rate, rates

JAKARTA = "Asia/Jakarta"
NOW = datetime(2026, 12, 23, 7, 0, tzinfo=UTC)


def counts(**values: int) -> Counts:
    base = {
        "accepted": 0,
        "delivered": 0,
        "read": 0,
        "failed_attempted": 0,
        "attempted": 0,
        "delivered_recipients": 0,
        "unique_replies": 0,
    }
    return Counts(**(base | values))


def test_no_denominator_is_unknown_not_zero() -> None:
    """UAT-026: nothing accepted or delivered gives null rates, never 0%."""
    found = rates(counts())
    assert (found.delivery, found.read, found.reply, found.failure) == (None, None, None, None)
    assert rate(0, 0) is None
    assert rate(0, 5) == 0.0


def test_each_rate_has_its_own_denominator() -> None:
    found = rates(
        counts(
            accepted=10,
            delivered=8,
            read=2,
            failed_attempted=1,
            attempted=12,
            delivered_recipients=8,
            unique_replies=4,
        )
    )
    assert found.delivery == 8 / 10  # delivered of accepted
    assert found.read == 2 / 8  # read of delivered
    assert found.reply == 4 / 8  # repliers of delivered recipients
    assert found.failure == 1 / 12  # failed of attempted


def test_the_default_period_is_the_workspace_month() -> None:
    start, end = period(None, None, NOW, JAKARTA)
    # 1 December 00:00 in Jakarta (UTC+7) is 30 November 17:00 UTC.
    assert start == datetime(2026, 11, 30, 17, 0, tzinfo=UTC)
    assert end == datetime(2026, 12, 31, 17, 0, tzinfo=UTC)


def test_one_bound_fills_the_other_from_its_month() -> None:
    begin = datetime(2026, 12, 10, tzinfo=timezone(timedelta(hours=7)))
    assert period(begin, None, NOW, JAKARTA) == (
        begin.astimezone(UTC),
        datetime(2026, 12, 31, 17, 0, tzinfo=UTC),
    )
    finish = datetime(2026, 12, 31, 17, 0, tzinfo=UTC)
    assert period(None, finish, NOW, JAKARTA)[0] == datetime(2026, 11, 30, 17, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (datetime(2026, 12, 2, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC)),
        (datetime(2026, 12, 1, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC)),
        (datetime(2025, 1, 1, tzinfo=UTC), datetime(2026, 12, 1, tzinfo=UTC)),
        (datetime(2026, 12, 1), datetime(2026, 12, 2, tzinfo=UTC)),  # naive on purpose
    ],
)
def test_backward_empty_long_or_naive_periods_are_refused(start: datetime, end: datetime) -> None:
    with pytest.raises(PeriodError):
        period(start, end, NOW, JAKARTA)
