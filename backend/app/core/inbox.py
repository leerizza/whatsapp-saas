"""The 24-hour service window (D35, TDD section 8, UAT-022).

The window is open until 24 hours after the latest inbound message's provider timestamp,
read on the server clock. Nothing outbound opens it: only the contact writing does.
"""

from datetime import datetime, timedelta

SERVICE_WINDOW = timedelta(hours=24)
# D36: the price category of a free-text reply; a template reply pays its own category.
SERVICE_CATEGORY = "SERVICE"


def window_expires(last_inbound_at: datetime | None) -> datetime | None:
    return None if last_inbound_at is None else last_inbound_at + SERVICE_WINDOW


def window_open(last_inbound_at: datetime | None, now: datetime) -> bool:
    expires = window_expires(last_inbound_at)
    return expires is not None and now < expires
