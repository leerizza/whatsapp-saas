"""Webhook intake (TDD 8, D11): authenticate, split, store durably, then acknowledge.

Nothing here reads tenant data. `ingest_webhook` routes each event by phone number ID and
answers only STORED, DUPLICATE or QUARANTINED; processing happens later in the worker.
"""

import hmac
import json
import logging
from collections import Counter
from dataclasses import dataclass
from typing import Literal

from sqlalchemy import text

from app.db.session import Database
from app.integrations.whatsapp.webhooks import (
    InvalidPayload,
    RoutedEvent,
    signature_is_valid,
    split_events,
)

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 1024 * 1024  # proposed limit; Meta's deliveries are far smaller

Outcome = Literal["OK", "UNAUTHORIZED", "INVALID"]


@dataclass(frozen=True)
class WebhookConfig:
    mode: Literal["MOCK", "META_TEST"]
    app_secret: bytes | None
    verify_token: bytes | None


class WebhookReceiver:
    def __init__(self, database: Database, config: WebhookConfig) -> None:
        self._database = database
        self._config = config

    def verify(self, mode: str | None, token: str | None) -> bool:
        """GET handshake. Without a configured token, every attempt fails."""
        expected = self._config.verify_token
        if expected is None or mode != "subscribe" or token is None:
            return False
        return hmac.compare_digest(expected, token.encode())

    def authenticate(self, body: bytes, signature: str | None) -> bool:
        secret = self._config.app_secret
        return secret is not None and signature_is_valid(secret, body, signature)

    @staticmethod
    def parse(body: bytes) -> list[RoutedEvent]:
        """Only called after authenticate() succeeded."""
        try:
            return split_events(json.loads(body))
        except (ValueError, UnicodeDecodeError) as exc:
            raise InvalidPayload("body is not valid JSON") from exc

    def store(self, events: list[RoutedEvent]) -> None:
        """One transaction: either every event of the delivery is stored or none is, and
        the provider retries. Raises on database failure."""
        results: Counter[str] = Counter()
        with self._database.unscoped_transaction() as connection:
            for event in events:
                result = connection.execute(
                    text("SELECT app.ingest_webhook(:mode, :phone, :key, CAST(:payload AS jsonb))"),
                    {
                        "mode": self._config.mode,
                        "phone": event.phone_number_id,
                        "key": event.event_key,
                        "payload": json.dumps(event.payload),
                    },
                ).scalar_one()
                results[str(result)] += 1
        logger.info("webhook stored", extra={"results": dict(results)})
