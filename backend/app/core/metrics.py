"""Metric definitions (TDD section 9, D37), kept apart from SQL so each is tested alone.

The database counts unique messages; these functions turn counts into rates. A rate with
no denominator is unknown, never zero, so an empty period cannot pass for a bad one.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.core import campaigns as rules

# Returned with every answer, so a reader knows what a "reply" is (D37).
ATTRIBUTION_RULE = "REPLY_WITHIN_24H_OF_DELIVERY"
MAX_PERIOD = timedelta(days=366)


@dataclass(frozen=True)
class Counts:
    accepted: int
    delivered: int
    read: int
    failed_attempted: int
    attempted: int
    delivered_recipients: int
    unique_replies: int


@dataclass(frozen=True)
class Rates:
    delivery: float | None
    read: float | None
    reply: float | None
    failure: float | None


def rate(part: int, whole: int) -> float | None:
    """`part` of `whole`, or None when there is nothing to divide by."""
    if whole <= 0:
        return None
    return part / whole


def rates(counts: Counts) -> Rates:
    return Rates(
        delivery=rate(counts.delivered, counts.accepted),
        read=rate(counts.read, counts.delivered),
        reply=rate(counts.unique_replies, counts.delivered_recipients),
        # Only messages that reached an attempt: one closed unsent never tried to fail.
        failure=rate(counts.failed_attempted, counts.attempted),
    )


class PeriodError(ValueError):
    pass


def period(
    start: datetime | None, end: datetime | None, now: datetime, timezone: str
) -> tuple[datetime, datetime]:
    """The period asked for, or the workspace's current month (D37).

    With only one bound, the other is the edge of that bound's month. Both must carry a
    time zone; the period must be forward and at most a year long.
    """
    for bound in (start, end):
        if bound is not None and bound.tzinfo is None:
            raise PeriodError("Give the period with a time zone.")
    if start is None:
        if end is None:
            return rules.period_of(now, timezone)
        start = rules.period_of(end - timedelta(microseconds=1), timezone)[0]
    if end is None:
        end = rules.period_of(start, timezone)[1]
    start, end = start.astimezone(UTC), end.astimezone(UTC)
    if end <= start:
        raise PeriodError("The period must end after it starts.")
    if end - start > MAX_PERIOD:
        raise PeriodError("The period can be at most one year.")
    return start, end
