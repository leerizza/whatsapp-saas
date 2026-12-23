"""Inbox: conversations, history, notes and replies (Sprint 4 slice 4.2, D34 to D36, D39).

A reply is checked here so the person hears at once why it cannot go (D35, D36):
- an opt-out or a closed account refuses every reply;
- free text needs the 24-hour service window, read on the server clock;
- a template needs to be APPROVED, to fit its purpose and to have the contact's consent
  for that purpose (D29), inside the window or outside it;
- the month's limit must exist, a rate must be known, and the cost must fit.
It is then recorded with its one job in the same transaction, before any network call.
The worker repeats the checks at dispatch and reserves the cost then (workers/replies.py),
because the window can close and the consent can change while the job waits.
"""

import math
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from app.core import campaigns as rules
from app.core.errors import ApiError, not_found
from app.core.inbox import SERVICE_CATEGORY, window_expires, window_open
from app.core.pagination import Position, decode_cursor, encode_cursor
from app.core.security import Principal
from app.repositories.inbox import InboxRepository, InboxUnitOfWork
from app.repositories.workspaces import Row, WorkspaceRepository
from app.schemas.accounts import Ack
from app.schemas.inbox import (
    Conversation,
    ConversationPatch,
    HistoryMessage,
    Note,
    NoteInput,
    Reply,
    TextReply,
)
from app.schemas.workspaces import Page, Role
from app.services.idempotency import claim, remember
from app.services.workspaces import IDEMPOTENCY_LIFETIME, WorkspaceService, _page, request_hash

READERS: frozenset[Role] = frozenset({"OWNER", "ADMIN", "OPERATOR"})


def _refused(code: str, message: str) -> ApiError:
    return ApiError(422, code, message)


def _history(row: Row) -> HistoryMessage:
    return HistoryMessage(**{name: row[name] for name in HistoryMessage.model_fields})


def _note(row: Row) -> Note:
    return Note(**{name: row.get(name) for name in Note.model_fields})


class InboxService:
    def __init__(
        self,
        uow: InboxUnitOfWork,
        mode: Literal["MOCK", "META_TEST"],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow = uow
        self._rates = "MOCK" if mode == "MOCK" else "META"
        self._clock = clock

    @contextmanager
    def _authorized(
        self, principal: Principal, tenant_id: UUID
    ) -> Iterator[tuple[WorkspaceRepository, InboxRepository]]:
        with self._uow.begin(principal, tenant_id) as (workspace, inbox):
            WorkspaceService._require(workspace, tenant_id, READERS)
            yield workspace, inbox

    def _conversation(self, row: Row) -> Conversation:
        last = row["last_inbound_at"]
        return Conversation(
            id=row["id"],
            contact_id=row["contact_id"],
            account_id=row["account_id"],
            status=row["status"],
            last_inbound_at=last,
            service_window_expires_at=window_expires(last),
            unread_count=row["unread_count"],
            assigned_user_id=row["assigned_user_id"],
            contact_name=row["contact_name"],
            tags=list(row["tags"]),
            last_message_at=row["last_message_at"],
            window_open=window_open(last, self._clock()),
        )

    @staticmethod
    def _found(inbox: InboxRepository, conversation_id: UUID, lock: bool = False) -> Row:
        row = inbox.get_conversation(conversation_id, lock)
        if row is None:
            raise not_found()
        return row

    # Conversations ------------------------------------------------------------------

    def list_conversations(
        self,
        principal: Principal,
        tenant_id: UUID,
        cursor: str | None,
        limit: int,
        filters: dict[str, Any],
    ) -> Page[Conversation]:
        after = decode_cursor(cursor)
        with self._authorized(principal, tenant_id) as (_, inbox):
            rows = inbox.list_conversations(principal.user_id, after, limit + 1, filters)
        shown = rows[:limit]
        more = len(rows) > limit
        position: Position | None = (shown[-1]["sort_at"], shown[-1]["id"]) if more else None
        return Page(
            items=[self._conversation(row) for row in shown],
            next_cursor=encode_cursor(position) if position else None,
        )

    def get_conversation(
        self, principal: Principal, tenant_id: UUID, conversation_id: UUID
    ) -> Conversation:
        with self._authorized(principal, tenant_id) as (_, inbox):
            return self._conversation(self._found(inbox, conversation_id))

    def update_conversation(
        self, principal: Principal, tenant_id: UUID, conversation_id: UUID, data: ConversationPatch
    ) -> Conversation:
        given = data.model_fields_set
        with self._authorized(principal, tenant_id) as (workspace, inbox):
            self._found(inbox, conversation_id, lock=True)
            values: dict[str, Any] = {}
            if "status" in given and data.status is not None:
                values["status"] = data.status
            if "tags" in given and data.tags is not None:
                values["tags"] = list(dict.fromkeys(data.tags))  # once each, in given order
            if "assigned_user_id" in given:
                user = data.assigned_user_id
                # Only someone who can open the inbox can be given a conversation.
                if user is not None and inbox.member_role(user) not in READERS:
                    raise _refused("UNKNOWN_MEMBER", "That person cannot work in the inbox.")
                values["assigned_user_id"] = user
            if values:
                inbox.update_conversation(conversation_id, values)
                workspace.audit(
                    tenant_id,
                    "conversation.updated",
                    "conversation",
                    conversation_id,
                    {"fields": sorted(values)},
                )
            if data.read:
                inbox.mark_read(conversation_id)
            return self._conversation(self._found(inbox, conversation_id))

    # History and notes --------------------------------------------------------------

    def list_messages(
        self,
        principal: Principal,
        tenant_id: UUID,
        conversation_id: UUID,
        cursor: str | None,
        limit: int,
    ) -> Page[HistoryMessage]:
        after = decode_cursor(cursor)
        with self._authorized(principal, tenant_id) as (_, inbox):
            conversation = self._found(inbox, conversation_id)
            return _page(inbox.history(conversation, after, limit + 1), limit, _history)

    def list_notes(
        self,
        principal: Principal,
        tenant_id: UUID,
        conversation_id: UUID,
        cursor: str | None,
        limit: int,
    ) -> Page[Note]:
        after = decode_cursor(cursor)
        with self._authorized(principal, tenant_id) as (_, inbox):
            self._found(inbox, conversation_id)
            return _page(inbox.notes(conversation_id, after, limit + 1), limit, _note)

    def create_note(
        self,
        principal: Principal,
        tenant_id: UUID,
        conversation_id: UUID,
        data: NoteInput,
        key: str,
    ) -> Ack:
        operation = f"create_note:{conversation_id}"
        digest = request_hash(data.model_dump(mode="json"))
        with self._authorized(principal, tenant_id) as (workspace, inbox):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return Ack.model_validate(earlier)
            self._found(inbox, conversation_id)
            row = inbox.add_note(tenant_id, conversation_id, principal.user_id, data.body)
            ack = Ack(id=row["id"], status="CREATED")
            remember(workspace, tenant_id, operation, key, ack.model_dump(mode="json"))
            return ack

    # Replies ------------------------------------------------------------------------

    def reply(
        self,
        principal: Principal,
        tenant_id: UUID,
        conversation_id: UUID,
        data: Reply,
        key: str,
    ) -> HistoryMessage:
        operation = f"reply_message:{conversation_id}"
        digest = request_hash(data.model_dump(mode="json"))
        with self._authorized(principal, tenant_id) as (workspace, inbox):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return HistoryMessage.model_validate(earlier)
            conversation = self._found(inbox, conversation_id, lock=True)
            now = self._clock()
            payload, category = self._checked(inbox, conversation, data, now)
            payload["reply"] = self._priced(inbox, conversation, category, now) | {
                "by": str(principal.user_id)
            }
            row = inbox.add_reply(tenant_id, conversation, payload)
            workspace.audit(
                tenant_id,
                "conversation.replied",
                "conversation",
                conversation_id,
                {"message_id": str(row["id"]), "type": data.type},
            )
            message = _history(row)
            remember(workspace, tenant_id, operation, key, message.model_dump(mode="json"))
            return message

    @staticmethod
    def _checked(
        inbox: InboxRepository, conversation: Row, data: Reply, now: datetime
    ) -> tuple[dict[str, Any], str]:
        """What is sent and the price category, or the reason it cannot be sent."""
        account = inbox.account(conversation["account_id"])
        if account is None or account["status"] != "CONNECTED":
            raise _refused("ACCOUNT_NOT_CONNECTED", "This WhatsApp number cannot send now.")
        # An opt-out is a revocation for every purpose (D13); it blocks every reply.
        if inbox.latest_consent(conversation["contact_id"], ["ALL"]) == "REVOKED":
            raise _refused("CONTACT_SUPPRESSED", "This contact stopped receiving messages.")
        if isinstance(data, TextReply):
            if not window_open(conversation["last_inbound_at"], now):
                raise _refused(
                    "WINDOW_CLOSED",
                    "More than 24 hours passed since the contact wrote. Send an approved template.",
                )
            return {"type": "text", "body": data.text}, SERVICE_CATEGORY
        version = inbox.template_version(data.template_version_id)
        if version is None or version["account_id"] != conversation["account_id"]:
            raise _refused(
                "UNKNOWN_TEMPLATE", "That template is not on this conversation's number."
            )
        if version["status"] != "APPROVED" or version["archived_at"] is not None:
            raise _refused("TEMPLATE_NOT_APPROVED", "Only an approved template can be sent.")
        needed = rules.CATEGORY_FOR_PURPOSE[data.purpose]
        if version["category"] != needed:
            raise _refused("PURPOSE_CATEGORY_MISMATCH", f"This purpose needs a {needed} template.")
        scopes: Sequence[str] = ["ALL", data.purpose]
        if inbox.latest_consent(conversation["contact_id"], scopes) != "GRANTED":
            raise _refused(
                "NO_CONSENT_FOR_PURPOSE", "The contact has not agreed to messages for this purpose."
            )
        rendered = rules.render(version["components"], data.variables)
        if rendered.missing:
            raise _refused("MISSING_VARIABLE", f"Fill in: {', '.join(rendered.missing)}.")
        payload = {
            "template_name": version["name"],
            "language": version["language"],
            "components": rendered.components,
            "body": rendered.body,
            "purpose": data.purpose,
            "template_version_id": str(version["id"]),
        }
        return payload, str(version["category"])

    def _priced(
        self, inbox: InboxRepository, conversation: Row, category: str, now: datetime
    ) -> dict[str, Any]:
        """D36: a reply needs this month's limit and a known rate, like a launch (D28)."""
        limit = inbox.current_limit(now)
        if limit is None:
            raise _refused(
                "BUDGET_LIMIT_MISSING", "The owner has not set this month's usage limit."
            )
        rate = inbox.rate(
            self._rates,
            category,
            limit["currency"],
            rules.country_of(conversation.get("phone_e164")),
            now,
        )
        if rate is None:
            raise _refused("RATE_MISSING", "No verified price is recorded for this message.")
        cost = math.ceil(rate["amount"])
        if limit["reserved_minor"] + limit["settled_minor"] + cost > limit["limit_minor"]:
            raise _refused("BUDGET_EXCEEDED", "This month's usage limit has been reached.")
        return {"category": category, "currency": limit["currency"]}

    def _deadline(self) -> datetime:
        return self._clock() + IDEMPOTENCY_LIFETIME
