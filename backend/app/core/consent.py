"""The one rule that decides consent, used by the API and by the outbox worker.

ERD integrity rules: the reducer orders by event timestamp and then stored sequence, a
revocation wins when the timestamps are equal, and the absence of a grant denies. Both
readers order by this expression and take the first row, so neither can drift from the
other. A revocation is always stored with scope ALL; a grant names one purpose.
"""


def latest_first(alias: str = "") -> str:
    """The ORDER BY that puts the event deciding consent first."""
    column = f"{alias}." if alias else ""
    return f"{column}occurred_at DESC, ({column}action = 'REVOKED') DESC, {column}created_at DESC"


LATEST_FIRST = latest_first()
