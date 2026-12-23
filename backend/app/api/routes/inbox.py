"""The inbox (Sprint 4 slice 4.2): conversations, history, replies and notes. A reply
answers 202: it is recorded and queued, and the worker sends it after checking again."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Body, Query

from app.api.deps import CurrentUser, Cursor, IdempotencyKey, Inbox, Limit, SelectedWorkspace
from app.schemas.accounts import Ack
from app.schemas.inbox import (
    Conversation,
    ConversationPatch,
    HistoryMessage,
    Note,
    NoteInput,
    Reply,
)
from app.schemas.workspaces import Page

router = APIRouter(prefix="/api/v1/conversations", tags=["inbox"])


@router.get("", operation_id="list_conversations")
def list_conversations(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Inbox,
    cursor: Cursor = None,
    limit: Limit = 25,
    q: Annotated[str | None, Query(min_length=1, max_length=120)] = None,
    status: Annotated[Literal["OPEN", "RESOLVED"] | None, Query()] = None,
    assigned: Annotated[Literal["me", "none", "anyone"], Query()] = "anyone",
    unread: Annotated[bool, Query()] = False,
) -> Page[Conversation]:
    filters = {"q": q, "status": status, "assigned": assigned, "unread": unread}
    return service.list_conversations(user, workspace, cursor, limit, filters)


@router.get("/{id}", operation_id="get_conversation")
def get_conversation(
    id: UUID, workspace: SelectedWorkspace, user: CurrentUser, service: Inbox
) -> Conversation:
    return service.get_conversation(user, workspace, id)


@router.patch("/{id}", operation_id="update_conversation")
def update_conversation(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Inbox,
    data: ConversationPatch,
) -> Conversation:
    return service.update_conversation(user, workspace, id, data)


@router.get("/{id}/messages", operation_id="list_messages")
def list_messages(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Inbox,
    cursor: Cursor = None,
    limit: Limit = 25,
) -> Page[HistoryMessage]:
    return service.list_messages(user, workspace, id, cursor, limit)


@router.post("/{id}/messages", operation_id="reply_message", status_code=202)
def reply_message(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Inbox,
    data: Annotated[Reply, Body()],
    idempotency_key: IdempotencyKey,
) -> HistoryMessage:
    return service.reply(user, workspace, id, data, idempotency_key)


@router.get("/{id}/notes", operation_id="list_notes")
def list_notes(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Inbox,
    cursor: Cursor = None,
    limit: Limit = 25,
) -> Page[Note]:
    return service.list_notes(user, workspace, id, cursor, limit)


@router.post("/{id}/notes", operation_id="create_note", status_code=201)
def create_note(
    id: UUID,
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Inbox,
    data: NoteInput,
    idempotency_key: IdempotencyKey,
) -> Ack:
    return service.create_note(user, workspace, id, data, idempotency_key)
