"""Inbox schemas (contract v1.8.0: `Conversation`, `ConversationPatch`, replies, notes)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints

from app.core.campaigns import Purpose
from app.schemas.campaigns import MessageStatus
from app.schemas.workspaces import Model

Tag = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]


class Conversation(Model):
    id: UUID
    contact_id: UUID
    account_id: UUID
    status: Literal["OPEN", "RESOLVED"]
    last_inbound_at: datetime | None
    service_window_expires_at: datetime | None
    unread_count: Annotated[int, Field(ge=0)]
    assigned_user_id: UUID | None
    contact_name: str | None
    tags: list[str]
    last_message_at: datetime | None
    window_open: bool


class ConversationPatch(Model):
    read: Literal[True] | None = None
    status: Literal["OPEN", "RESOLVED"] | None = None
    assigned_user_id: UUID | None = None
    tags: Annotated[list[Tag], Field(max_length=20)] | None = None


class HistoryMessage(Model):
    """One message of a conversation (contract `Message`); inbound ones are RECEIVED."""

    id: UUID
    direction: Literal["INBOUND", "OUTBOUND"]
    status: MessageStatus | Literal["RECEIVED"]
    provider_message_id: str | None
    body: str | None
    created_at: datetime
    last_error_code: str | None
    contact_id: UUID | None
    contact_name: str | None


class TextReply(Model):
    type: Literal["TEXT"]
    text: Annotated[str, StringConstraints(min_length=1, max_length=4096)]


class TemplateReply(Model):
    type: Literal["TEMPLATE"]
    template_version_id: UUID
    variables: dict[str, str]
    purpose: Purpose


type Reply = Annotated[TextReply | TemplateReply, Field(discriminator="type")]


class NoteInput(Model):
    body: Annotated[str, StringConstraints(min_length=1, max_length=2000)]


class Note(Model):
    id: UUID
    body: str
    author_user_id: UUID
    author_name: str | None
    created_at: datetime
