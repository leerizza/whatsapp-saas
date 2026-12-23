"""The 24-hour service window on its edges (D35, UAT-022)."""

from datetime import UTC, datetime, timedelta

from app.core.inbox import SERVICE_WINDOW, window_expires, window_open

INBOUND = datetime(2026, 12, 23, 8, 0, tzinfo=UTC)


def test_the_window_runs_24_hours_from_the_latest_inbound_message() -> None:
    assert window_expires(INBOUND) == INBOUND + timedelta(hours=24)
    assert window_open(INBOUND, INBOUND + timedelta(hours=23, minutes=59))
    assert not window_open(INBOUND, INBOUND + timedelta(hours=24, minutes=1))


def test_the_window_closes_at_its_edge_and_is_closed_without_inbound() -> None:
    assert not window_open(INBOUND, INBOUND + SERVICE_WINDOW)
    assert window_expires(None) is None
    assert not window_open(None, INBOUND)
