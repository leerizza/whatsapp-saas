"""Opaque keyset cursors ordered by (created_at, id)."""

import base64
import json
from datetime import datetime
from uuid import UUID

from app.core.errors import ApiError

type Position = tuple[datetime, UUID]


def encode_cursor(position: Position) -> str:
    raw = json.dumps([position[0].isoformat(), str(position[1])])
    return base64.urlsafe_b64encode(raw.encode()).decode()


def decode_cursor(cursor: str | None) -> Position | None:
    if cursor is None:
        return None
    try:
        created_at, row_id = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        position = datetime.fromisoformat(created_at), UUID(row_id)
        if position[0].tzinfo is None:
            raise ValueError
        return position
    except (ValueError, TypeError, AttributeError) as exc:
        raise ApiError(400, "INVALID_CURSOR", "The page cursor is invalid.") from exc
