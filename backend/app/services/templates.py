"""Template rules (FR-07).

- Owner and admin manage templates; an operator reads them, because running an approved
  campaign needs to see which template is approved. Viewers reach none of it.
- The account, name and language identify a template at the provider, so an edit must
  repeat them unchanged.
- A version that the provider has seen is never edited. Changing its wording or category
  creates the next version as a draft; a draft is rewritten in place.
- While a draft is being submitted, or the outcome of that is unknown, it cannot change or
  be submitted again. A sync settles an unknown outcome.
- Submitting and syncing are queued for the outbox worker, so no provider call happens
  inside a request. Only the worker's answer moves a version out of DRAFT.
- Archiving hides the template from the list and from new campaigns. Nothing is deleted,
  because older versions may be referenced by a campaign that already ran.
"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from app.core.errors import ApiError, not_found
from app.core.pagination import decode_cursor
from app.core.security import Principal
from app.repositories.templates import (
    DuplicateTemplate,
    TemplateRepository,
    TemplateUnitOfWork,
    UnknownAccount,
)
from app.repositories.workspaces import Row, WorkspaceRepository
from app.schemas.accounts import Ack
from app.schemas.templates import SyncInput, Template, TemplateInput
from app.schemas.workspaces import Page, Role
from app.services.accounts import wrong_mode
from app.services.idempotency import claim, remember
from app.services.workspaces import (
    IDEMPOTENCY_LIFETIME,
    WorkspaceService,
    _page,
    request_hash,
)

READERS: frozenset[Role] = frozenset({"OWNER", "ADMIN", "OPERATOR"})
MANAGERS: frozenset[Role] = frozenset({"OWNER", "ADMIN"})


def _template(row: Row) -> Template:
    return Template(
        id=row["id"],
        account_id=row["account_id"],
        name=row["name"],
        language=row["language"],
        category=row["category"],
        components=list(row["components"]),
        version_id=row["version_id"],
        version=row["version"],
        # An archived template reports that, whatever its newest version last answered.
        status="ARCHIVED" if row["archived_at"] is not None else row["status"],
    )


def _outcome_unknown() -> ApiError:
    return ApiError(
        409,
        "SUBMISSION_UNKNOWN",
        "The provider did not confirm the last submission. Sync the templates first.",
    )


def _exists() -> ApiError:
    return ApiError(
        409, "TEMPLATE_EXISTS", "This account already has a template with that name and language."
    )


def _unknown_account() -> ApiError:
    return ApiError(422, "UNKNOWN_ACCOUNT", "That WhatsApp account is not in this workspace.")


class TemplateService:
    def __init__(
        self,
        uow: TemplateUnitOfWork,
        mode: Literal["MOCK", "META_TEST"],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow = uow
        self._mode = mode
        self._clock = clock

    @contextmanager
    def _authorized(
        self, principal: Principal, tenant_id: UUID, roles: frozenset[Role]
    ) -> Iterator[tuple[WorkspaceRepository, TemplateRepository]]:
        with self._uow.begin(principal, tenant_id) as (workspace, templates):
            WorkspaceService._require(workspace, tenant_id, roles)
            yield workspace, templates

    def _deadline(self) -> datetime:
        return self._clock() + IDEMPOTENCY_LIFETIME

    @staticmethod
    def _readable(templates: TemplateRepository, template_id: UUID) -> Row:
        row = templates.get_template(template_id)
        if row is None:
            raise not_found()
        return row

    @staticmethod
    def _locked(templates: TemplateRepository, template_id: UUID) -> Row:
        row = templates.lock_template(template_id)
        if row is None:
            raise not_found()
        return row

    def list_templates(
        self, principal: Principal, tenant_id: UUID, cursor: str | None, limit: int
    ) -> Page[Template]:
        after = decode_cursor(cursor)
        with self._authorized(principal, tenant_id, READERS) as (_, templates):
            return _page(templates.list_templates(after, limit + 1), limit, _template)

    def get_template(self, principal: Principal, tenant_id: UUID, template_id: UUID) -> Template:
        with self._authorized(principal, tenant_id, READERS) as (_, templates):
            return _template(self._readable(templates, template_id))

    def create_template(
        self, principal: Principal, tenant_id: UUID, data: TemplateInput, key: str
    ) -> Template:
        operation = "create_template"
        digest = request_hash(data.model_dump(mode="json"))
        with self._authorized(principal, tenant_id, MANAGERS) as (workspace, templates):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return Template.model_validate(earlier)
            try:
                row = templates.create_template(
                    tenant_id,
                    data.account_id,
                    data.name,
                    data.language,
                    data.category,
                    data.components,
                )
            except DuplicateTemplate as exc:
                raise _exists() from exc
            except UnknownAccount as exc:
                raise _unknown_account() from exc
            template = _template(row)
            workspace.audit(
                tenant_id,
                "template.created",
                "template",
                template.id,
                {"category": template.category},
            )
            remember(workspace, tenant_id, operation, key, template.model_dump(mode="json"))
            return template

    def update_template(
        self, principal: Principal, tenant_id: UUID, template_id: UUID, data: TemplateInput
    ) -> Template:
        with self._authorized(principal, tenant_id, MANAGERS) as (workspace, templates):
            current = self._locked(templates, template_id)
            if current["archived_at"] is not None:
                raise ApiError(409, "TEMPLATE_ARCHIVED", "An archived template cannot be changed.")
            identity = (current["account_id"], current["name"], current["language"])
            if identity != (data.account_id, data.name, data.language):
                raise ApiError(
                    422,
                    "TEMPLATE_IDENTITY_FIXED",
                    "The account, name and language identify this template and cannot change."
                    " Create a new template instead.",
                )
            if current["submission"] == "UNKNOWN":
                raise _outcome_unknown()
            if current["submission"] is not None:
                raise ApiError(
                    409, "SUBMISSION_IN_PROGRESS", "This version is being submitted. Try again."
                )
            reworded = list(current["components"]) != data.components
            changed = reworded or current["category"] != data.category
            if changed and current["status"] == "DRAFT":
                templates.replace_draft(current["version_id"], data.category, data.components)
            elif changed:
                # The provider has seen this version, so the change becomes a new draft.
                templates.add_version(tenant_id, template_id, data.category, data.components)
            row = self._readable(templates, template_id)
            template = _template(row)
            workspace.audit(
                tenant_id,
                "template.updated",
                "template",
                template_id,
                {"version": template.version, "wording_changed": reworded},
            )
            return template

    def submit_template(
        self, principal: Principal, tenant_id: UUID, template_id: UUID, key: str
    ) -> Ack:
        operation = "submit_template"
        digest = request_hash({"template_id": str(template_id)})
        with self._authorized(principal, tenant_id, MANAGERS) as (workspace, templates):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return Ack.model_validate(earlier)
            row = self._locked(templates, template_id)
            if row["archived_at"] is not None:
                raise ApiError(
                    409, "TEMPLATE_ARCHIVED", "An archived template cannot be submitted."
                )
            if row["status"] != "DRAFT":
                raise ApiError(
                    409,
                    "VERSION_NOT_DRAFT",
                    "This version is already with the provider. Change the wording first,"
                    " which creates a new draft.",
                )
            if row["submission"] == "UNKNOWN":
                raise _outcome_unknown()
            version_id = UUID(str(row["version_id"]))
            if row["submission"] is not None:
                # Already on its way: the same job, whatever the idempotency key.
                ack = Ack(id=templates.submit_job(version_id), status="QUEUED")
                remember(workspace, tenant_id, operation, key, ack.model_dump(mode="json"))
                return ack
            if templates.live_status(template_id) in ("PENDING", "DISABLED"):
                raise ApiError(
                    409,
                    "PROVIDER_VERSION_LOCKED",
                    "The provider does not accept changes to this template while it is under"
                    " review or disabled. Sync the templates to see its current status.",
                )
            account = templates.account_is_usable(row["account_id"])
            if account is not None and account["mode"] != self._mode:
                raise wrong_mode()
            if account is None or account["status"] != "CONNECTED":
                raise ApiError(
                    409,
                    "ACCOUNT_NOT_CONNECTED",
                    "Connect and validate the WhatsApp account before submitting a template.",
                )
            job = templates.enqueue_submit(tenant_id, version_id, f"submit:{version_id}:{key}")
            ack = Ack(id=job, status="QUEUED")
            workspace.audit(
                tenant_id,
                "template.submitted",
                "template",
                template_id,
                {"version": row["version"]},
            )
            remember(workspace, tenant_id, operation, key, ack.model_dump(mode="json"))
            return ack

    def archive_template(
        self, principal: Principal, tenant_id: UUID, template_id: UUID, key: str
    ) -> Ack:
        operation = "archive_template"
        digest = request_hash({"template_id": str(template_id)})
        with self._authorized(principal, tenant_id, MANAGERS) as (workspace, templates):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return Ack.model_validate(earlier)
            self._locked(templates, template_id)
            # Archiving again changes nothing and answers the same way.
            templates.archive_template(template_id)
            ack = Ack(id=template_id, status="ARCHIVED")
            workspace.audit(tenant_id, "template.archived", "template", template_id, {})
            remember(workspace, tenant_id, operation, key, ack.model_dump(mode="json"))
            return ack

    def sync_templates(
        self, principal: Principal, tenant_id: UUID, data: SyncInput, key: str
    ) -> Ack:
        operation = "sync_templates"
        digest = request_hash(data.model_dump(mode="json"))
        with self._authorized(principal, tenant_id, MANAGERS) as (workspace, templates):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return Ack.model_validate(earlier)
            account = templates.account_is_usable(data.account_id)
            if account is None:
                raise _unknown_account()
            if account["mode"] != self._mode:
                raise wrong_mode()
            if account["status"] == "DISCONNECTED":
                raise ApiError(
                    409, "ACCOUNT_DISCONNECTED", "Connect the account again before syncing."
                )
            job = templates.enqueue_sync(
                tenant_id, data.account_id, f"sync:{data.account_id}:{key}"
            )
            ack = Ack(id=job, status="QUEUED")
            workspace.audit(
                tenant_id, "template.sync_requested", "whatsapp_account", data.account_id, {}
            )
            remember(workspace, tenant_id, operation, key, ack.model_dump(mode="json"))
            return ack
