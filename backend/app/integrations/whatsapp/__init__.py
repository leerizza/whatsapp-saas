"""WhatsApp adapters. The server's MESSAGING_MODE chooses one; a request never can."""

import httpx

from app.core.config import Settings
from app.integrations.whatsapp.base import MessagingAdapter
from app.integrations.whatsapp.meta_test import MetaTestAdapter, MetaTestConfig
from app.integrations.whatsapp.mock import MockAdapter


def build_adapter(settings: Settings, http: httpx.Client) -> MessagingAdapter:
    if settings.messaging_mode == "META_TEST":
        return MetaTestAdapter(MetaTestConfig.from_settings(settings), http)
    return MockAdapter()
