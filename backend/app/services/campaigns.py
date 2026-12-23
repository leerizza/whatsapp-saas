"""Campaign drafts, preview and confirmation (FR-08, FR-13; Sprint 3 slice 3.1).

- Owner, admin and operator build and validate drafts; only owner and admin confirm,
  which approves the frozen scope and budget (contract x-roles, SECURITY). Viewers reach
  none of it.
- Only a DRAFT is edited. An edit raises the revision and clears the preview, so a scope
  that changed after the preview cannot be confirmed (TDD 6, UAT-023). READY goes back to
  DRAFT only through reopen, and only while no message exists for the campaign (D8).
- Validation resolves the audience now, with the reasons each contact is left out, takes
  a quote, and stores a preview hash over everything a send would use. Confirmation
  recomputes it: if anything moved in between (a contact opted out, a group changed), the
  hashes differ and the confirmation is refused.
- D29: the purpose fixes the template category, and consent is read for that purpose.
- D28: estimates use the rates of the current mode. MOCK has a labelled synthetic tariff;
  without a rate for every eligible recipient there is no estimate and no confirmation.
- Start, schedule, pause, resume and cancel (slice 3.2) only move the campaign and queue a
  RUN_CAMPAIGN job; the worker writes the messages, checks each one again and reserves
  money at dispatch (D32). A start needs the owner's limit for this month (D28).
"""

from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.exc import IntegrityError

from app.core import campaigns as rules
from app.core.campaigns import EXCLUSIONS, Exclusion
from app.core.errors import ApiError, not_found
from app.core.pagination import decode_cursor
from app.core.security import Principal
from app.repositories.campaigns import CampaignRepository, CampaignUnitOfWork
from app.repositories.workspaces import Row, WorkspaceRepository
from app.schemas.campaigns import (
    Campaign,
    CampaignConfirm,
    CampaignInput,
    CampaignPreview,
    ExcludedContact,
    LimitInput,
    Message,
    QuietHours,
    Quote,
    RenderedMessage,
    RevisionInput,
    ScheduleInput,
    Usage,
)
from app.schemas.workspaces import Page, Role
from app.services.idempotency import claim, remember
from app.services.workspaces import (
    IDEMPOTENCY_LIFETIME,
    OWNER_ONLY,
    WorkspaceService,
    _page,
    request_hash,
)

READERS: frozenset[Role] = frozenset({"OWNER", "ADMIN", "OPERATOR"})
MANAGERS: frozenset[Role] = frozenset({"OWNER", "ADMIN"})
CHECK_VIOLATION = "23514"
SHOWN_EXCLUSIONS = 100
SCHEDULE_LEAD = timedelta(minutes=1)
SCHEDULE_HORIZON = timedelta(days=30)
PAUSABLE = frozenset({"RUNNING", "SCHEDULED"})
CANCELLABLE = frozenset({"DRAFT", "READY", "SCHEDULED", "RUNNING", "PAUSED"})
SAMPLES = 3


def _campaign(row: Row) -> Campaign:
    return Campaign(
        id=row["id"],
        name=row["name"],
        account_id=row["account_id"],
        template_version_id=row["template_version_id"],
        purpose=row["purpose"],
        group_ids=list(row["group_ids"]),
        audience_filter=dict(row["audience_filter"]),
        variable_mapping=dict(row["variable_mapping"]),
        budget_minor=row["budget_minor"],
        currency=row["currency"],
        status=row["status"],
        revision=row["revision"],
        schedule_at=row["schedule_at"],
        preview_hash=row["preview_hash"],
        approved_at=row["approved_at"],
        created_at=row["created_at"],
        status_reason=row["status_reason"],
        launched_at=row["launched_at"],
        completed_at=row["completed_at"],
    )


def _message(row: Row) -> Message:
    return Message(**{name: row[name] for name in Message.model_fields})


def _quote(row: Row) -> Quote:
    return Quote(
        quote_id=row["id"],
        currency=row["currency"],
        estimated_minor=row["estimated_minor"],
        rate_version=row["rate_version"],
        expires_at=row["expires_at"],
        is_mock=row["is_mock"],
    )


def _conflict(code: str, message: str) -> ApiError:
    return ApiError(409, code, message)


def _invalid(code: str, message: str) -> ApiError:
    return ApiError(422, code, message)


def _stale() -> ApiError:
    return _conflict("STALE_REVISION", "This campaign changed. Load it again.")


@dataclass
class Recipient:
    contact_id: UUID
    full_name: str
    country: str | None
    variables: dict[str, str]
    reason: Exclusion | None


@dataclass
class Audience:
    """Everything a validation found, in a form the hash and the snapshot both use."""

    recipients: list[Recipient]
    duplicates: int
    components: list[dict[str, Any]]
    estimate: int | None = None
    rate_version: str | None = None
    counts: Counter[Exclusion] = field(default_factory=Counter)

    @property
    def eligible(self) -> list[Recipient]:
        return [recipient for recipient in self.recipients if recipient.reason is None]


class CampaignService:
    def __init__(
        self,
        uow: CampaignUnitOfWork,
        mode: Literal["MOCK", "META_TEST"],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow = uow
        self._mode = mode
        self._clock = clock

    @contextmanager
    def _authorized(
        self, principal: Principal, tenant_id: UUID, roles: frozenset[Role]
    ) -> Iterator[tuple[WorkspaceRepository, CampaignRepository]]:
        with self._uow.begin(principal, tenant_id) as (workspace, campaigns):
            WorkspaceService._require(workspace, tenant_id, roles)
            yield workspace, campaigns

    def _deadline(self) -> datetime:
        return self._clock() + IDEMPOTENCY_LIFETIME

    @staticmethod
    def _found(campaigns: CampaignRepository, campaign_id: UUID, lock: bool = False) -> Row:
        row = campaigns.get_campaign(campaign_id, lock)
        if row is None:
            raise not_found()
        return row

    @staticmethod
    def _references(campaigns: CampaignRepository, data: CampaignInput) -> None:
        """The account, template version and groups must be in this workspace."""
        if data.audience_filter:
            raise _invalid(
                "FILTER_UNSUPPORTED", "Audience filters are not available yet; choose groups."
            )
        if campaigns.account(data.account_id) is None:
            raise _invalid("UNKNOWN_ACCOUNT", "That WhatsApp account is not in this workspace.")
        if campaigns.template_version(data.template_version_id) is None:
            raise _invalid("UNKNOWN_TEMPLATE", "That template version is not in this workspace.")
        if campaigns.count_groups(data.group_ids) != len(set(data.group_ids)):
            raise _invalid("UNKNOWN_GROUP", "A chosen group is not in this workspace.")
        if any(not rules.valid_source(source) for source in data.variable_mapping.values()):
            raise _invalid("VARIABLE_SOURCE_INVALID", "A variable has an unknown source.")

    # Reading ----------------------------------------------------------------------------

    def list_campaigns(
        self,
        principal: Principal,
        tenant_id: UUID,
        cursor: str | None,
        limit: int,
        status: str | None,
        q: str | None,
    ) -> Page[Campaign]:
        after = decode_cursor(cursor)
        with self._authorized(principal, tenant_id, READERS) as (_, campaigns):
            return _page(campaigns.list_campaigns(after, limit + 1, status, q), limit, _campaign)

    def get_campaign(self, principal: Principal, tenant_id: UUID, campaign_id: UUID) -> Campaign:
        with self._authorized(principal, tenant_id, READERS) as (_, campaigns):
            row = self._found(campaigns, campaign_id)
            campaign = _campaign(row)
            if row["launched_at"] is not None:
                campaign.message_counts = campaigns.message_counts(campaign_id)
            return campaign

    def campaign_results(
        self,
        principal: Principal,
        tenant_id: UUID,
        campaign_id: UUID,
        cursor: str | None,
        limit: int,
    ) -> Page[Message]:
        after = decode_cursor(cursor)
        with self._authorized(principal, tenant_id, READERS) as (_, campaigns):
            self._found(campaigns, campaign_id)
            return _page(campaigns.results(campaign_id, after, limit + 1), limit, _message)

    # Drafts -----------------------------------------------------------------------------

    def create_campaign(
        self, principal: Principal, tenant_id: UUID, data: CampaignInput, key: str
    ) -> Campaign:
        operation = "create_campaign"
        digest = request_hash(data.model_dump(mode="json"))
        with self._authorized(principal, tenant_id, READERS) as (workspace, campaigns):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return Campaign.model_validate(earlier)
            self._references(campaigns, data)
            values = data.model_dump(exclude={"group_ids"})
            campaign_id = campaigns.create_campaign(tenant_id, values, principal.user_id)
            campaigns.set_groups(tenant_id, campaign_id, data.group_ids)
            campaign = _campaign(self._found(campaigns, campaign_id))
            workspace.audit(tenant_id, "campaign.created", "campaign", campaign_id, {})
            remember(workspace, tenant_id, operation, key, campaign.model_dump(mode="json"))
            return campaign

    def update_campaign(
        self, principal: Principal, tenant_id: UUID, campaign_id: UUID, data: CampaignInput
    ) -> Campaign:
        with self._authorized(principal, tenant_id, READERS) as (workspace, campaigns):
            row = self._found(campaigns, campaign_id, lock=True)
            if row["status"] != "DRAFT":
                raise _conflict(
                    "CAMPAIGN_NOT_EDITABLE", "Only a draft can change. Reopen it first."
                )
            self._references(campaigns, data)
            campaigns.update_campaign(campaign_id, data.model_dump(exclude={"group_ids"}))
            campaigns.set_groups(tenant_id, campaign_id, data.group_ids)
            workspace.audit(tenant_id, "campaign.updated", "campaign", campaign_id, {})
            return _campaign(self._found(campaigns, campaign_id))

    def reopen_campaign(
        self,
        principal: Principal,
        tenant_id: UUID,
        campaign_id: UUID,
        data: RevisionInput,
        key: str,
    ) -> Campaign:
        operation = f"reopen_campaign:{campaign_id}"
        digest = request_hash(data.model_dump(mode="json"))
        with self._authorized(principal, tenant_id, READERS) as (workspace, campaigns):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return Campaign.model_validate(earlier)
            row = self._found(campaigns, campaign_id, lock=True)
            if row["status"] not in ("READY", "SCHEDULED"):
                raise _conflict("CAMPAIGN_NOT_REOPENABLE", "Only a confirmed campaign reopens.")
            if row["revision"] != data.revision:
                raise _stale()
            if campaigns.has_messages(campaign_id):
                raise _conflict(
                    "CAMPAIGN_HAS_MESSAGES", "Messages exist for this campaign; it cannot reopen."
                )
            campaigns.reopen(campaign_id)
            campaign = _campaign(self._found(campaigns, campaign_id))
            workspace.audit(tenant_id, "campaign.reopened", "campaign", campaign_id, {})
            remember(workspace, tenant_id, operation, key, campaign.model_dump(mode="json"))
            return campaign

    # Launch and its controls (slice 3.2) ------------------------------------------------

    def _launchable(self, campaigns: CampaignRepository, tenant_id: UUID, row: Row) -> None:
        """What start, schedule and resume need now; the worker checks again at dispatch."""
        start, _ = rules.period_of(self._clock(), campaigns.timezone(tenant_id))
        limit = campaigns.current_limit(start)
        if limit is None or limit["currency"] != row["currency"]:
            raise _invalid(
                "BUDGET_LIMIT_MISSING",
                f"The owner sets this month's {row['currency']} limit before a campaign starts.",
            )
        account = campaigns.account(row["account_id"])
        if account is None or account["status"] != "CONNECTED":
            raise _invalid(
                "ACCOUNT_NOT_CONNECTED", "Connect and validate the WhatsApp account first."
            )
        if account["mode"] != self._mode:
            raise _conflict(
                "ACCOUNT_MODE_MISMATCH", "This account belongs to another messaging mode."
            )
        version = campaigns.template_version(row["template_version_id"])
        if version is None or version["status"] != "APPROVED" or version["archived_at"]:
            raise _invalid("TEMPLATE_NOT_APPROVED", "Only an approved template can be sent.")

    def _control(
        self,
        principal: Principal,
        tenant_id: UUID,
        campaign_id: UUID,
        revision: int,
        key: str,
        operation: str,
        payload: dict[str, Any],
        act: Callable[[CampaignRepository, Row], str],
    ) -> Campaign:
        """One idempotent, revision-checked transition; `act` moves it and names the audit
        action. Nothing here writes a message: the worker does, from the queued job."""
        digest = request_hash(payload)
        with self._authorized(principal, tenant_id, READERS) as (workspace, campaigns):
            earlier = claim(
                workspace, tenant_id, f"{operation}:{campaign_id}", key, digest, self._deadline()
            )
            if earlier is not None:
                return Campaign.model_validate(earlier)
            row = self._found(campaigns, campaign_id, lock=True)
            if row["revision"] != revision:
                raise _stale()
            action = act(campaigns, row)
            campaign = _campaign(self._found(campaigns, campaign_id))
            workspace.audit(tenant_id, action, "campaign", campaign_id, {"from": row["status"]})
            remember(
                workspace,
                tenant_id,
                f"{operation}:{campaign_id}",
                key,
                campaign.model_dump(mode="json"),
            )
            return campaign

    def start_campaign(
        self,
        principal: Principal,
        tenant_id: UUID,
        campaign_id: UUID,
        data: RevisionInput,
        key: str,
    ) -> Campaign:
        def act(campaigns: CampaignRepository, row: Row) -> str:
            if row["status"] != "READY":
                raise _conflict("CAMPAIGN_NOT_READY", "Only a confirmed campaign starts.")
            self._launchable(campaigns, tenant_id, row)
            campaigns.transition(campaign_id, "RUNNING", None, None)
            campaigns.enqueue_run(tenant_id, campaign_id, None)
            return "campaign.started"

        return self._control(
            principal,
            tenant_id,
            campaign_id,
            data.revision,
            key,
            "start_campaign",
            data.model_dump(mode="json"),
            act,
        )

    def schedule_campaign(
        self,
        principal: Principal,
        tenant_id: UUID,
        campaign_id: UUID,
        data: ScheduleInput,
        key: str,
    ) -> Campaign:
        def act(campaigns: CampaignRepository, row: Row) -> str:
            if row["status"] != "READY":
                raise _conflict("CAMPAIGN_NOT_READY", "Only a confirmed campaign is scheduled.")
            now = self._clock()
            if not now + SCHEDULE_LEAD <= data.schedule_at <= now + SCHEDULE_HORIZON:
                raise _invalid(
                    "SCHEDULE_OUT_OF_RANGE",
                    "Choose a time at least a minute from now and within 30 days.",
                )
            self._launchable(campaigns, tenant_id, row)
            campaigns.transition(campaign_id, "SCHEDULED", None, data.schedule_at)
            campaigns.enqueue_run(tenant_id, campaign_id, data.schedule_at)
            return "campaign.scheduled"

        return self._control(
            principal,
            tenant_id,
            campaign_id,
            data.revision,
            key,
            "schedule_campaign",
            data.model_dump(mode="json"),
            act,
        )

    def pause_campaign(
        self,
        principal: Principal,
        tenant_id: UUID,
        campaign_id: UUID,
        data: RevisionInput,
        key: str,
    ) -> Campaign:
        def act(campaigns: CampaignRepository, row: Row) -> str:
            if row["status"] not in PAUSABLE:
                raise _conflict(
                    "CAMPAIGN_NOT_PAUSABLE", "Only a running or scheduled campaign pauses."
                )
            # Sends already handed to the provider finish; no new attempt starts (D32).
            campaigns.transition(campaign_id, "PAUSED", "MANUAL", row["schedule_at"])
            return "campaign.paused"

        return self._control(
            principal,
            tenant_id,
            campaign_id,
            data.revision,
            key,
            "pause_campaign",
            data.model_dump(mode="json"),
            act,
        )

    def resume_campaign(
        self,
        principal: Principal,
        tenant_id: UUID,
        campaign_id: UUID,
        data: RevisionInput,
        key: str,
    ) -> Campaign:
        def act(campaigns: CampaignRepository, row: Row) -> str:
            if row["status"] != "PAUSED":
                raise _conflict("CAMPAIGN_NOT_PAUSED", "Only a paused campaign resumes.")
            self._launchable(campaigns, tenant_id, row)
            now = self._clock()
            due = row["launched_at"] is not None or rules.is_due(row["schedule_at"], now)
            # TDD 7: back to RUNNING if due, else SCHEDULED.
            status = "RUNNING" if due else "SCHEDULED"
            campaigns.transition(campaign_id, status, None, row["schedule_at"])
            campaigns.enqueue_run(tenant_id, campaign_id, None if due else row["schedule_at"])
            return "campaign.resumed"

        return self._control(
            principal,
            tenant_id,
            campaign_id,
            data.revision,
            key,
            "resume_campaign",
            data.model_dump(mode="json"),
            act,
        )

    def cancel_campaign(
        self,
        principal: Principal,
        tenant_id: UUID,
        campaign_id: UUID,
        data: RevisionInput,
        key: str,
    ) -> Campaign:
        def act(campaigns: CampaignRepository, row: Row) -> str:
            if row["status"] not in CANCELLABLE:
                raise _conflict("CAMPAIGN_NOT_CANCELLABLE", "This campaign has already ended.")
            campaigns.transition(campaign_id, "CANCELLED", None, row["schedule_at"])
            if row["launched_at"] is not None:
                # The worker cancels what was not handed to the provider; an accepted or
                # in-flight message cannot be recalled and keeps its true status.
                campaigns.enqueue_run(tenant_id, campaign_id, None)
            return "campaign.cancelled"

        return self._control(
            principal,
            tenant_id,
            campaign_id,
            data.revision,
            key,
            "cancel_campaign",
            data.model_dump(mode="json"),
            act,
        )

    # Audience ---------------------------------------------------------------------------

    def _audience(
        self, campaigns: CampaignRepository, tenant_id: UUID, row: Row, strict: bool
    ) -> Audience:
        """Resolves who would receive this draft and why others would not. The strict path
        (validate, confirm) also refuses anything that would make a send impossible."""
        version = campaigns.template_version(row["template_version_id"])
        if version is None:
            raise _invalid("UNKNOWN_TEMPLATE", "That template version is not in this workspace.")
        components = list(version["components"])
        mapping: dict[str, str] = dict(row["variable_mapping"])
        if strict:
            self._sendable(campaigns, row, version, components, mapping)
        now = self._clock()
        found = campaigns.audience(
            row["id"],
            row["account_id"],
            row["purpose"],
            now - rules.FREQUENCY_WINDOW,
            rules.MAX_AUDIENCE + 1,
        )
        if len(found) > rules.MAX_AUDIENCE:
            raise _invalid(
                "AUDIENCE_TOO_LARGE", f"A campaign reaches at most {rules.MAX_AUDIENCE} contacts."
            )
        cap = self._limit(campaigns, tenant_id)[1]
        names = rules.placeholders(components)
        audience = Audience(recipients=[], duplicates=0, components=components)
        for contact in found:
            audience.duplicates += int(contact["memberships"]) - 1
            values = {name: rules.resolve(mapping.get(name, ""), contact) for name in names}
            reason = self._reason(contact, values, cap)
            audience.recipients.append(
                Recipient(
                    contact["id"],
                    contact["full_name"],
                    rules.country_of(contact["phone_e164"]),
                    values,
                    reason,
                )
            )
            if reason is not None:
                audience.counts[reason] += 1
        self._estimate(campaigns, row, version["category"], audience)
        return audience

    def _limit(self, campaigns: CampaignRepository, tenant_id: UUID) -> tuple[Row | None, int]:
        """The current period's limit row, if the owner set one, and the frequency cap."""
        period = rules.period_of(self._clock(), campaigns.timezone(tenant_id))
        current = campaigns.current_limit(period[0])
        cap = int(current["frequency_cap"]) if current else rules.DEFAULT_FREQUENCY_CAP
        return current, cap

    @staticmethod
    def _reason(contact: Row, values: dict[str, str], cap: int) -> Exclusion | None:
        checks: dict[Exclusion, bool] = {
            "ARCHIVED": contact["status"] == "ARCHIVED",
            "INVALID_NUMBER": not (contact["phone_e164"] or contact["has_user_id"]),
            "OPTED_OUT": contact["consent"] == "REVOKED",
            "NO_CONSENT_FOR_PURPOSE": contact["consent"] != "GRANTED",
            "MISSING_VARIABLE": any(not value for value in values.values()),
            "FREQUENCY_CAP": int(contact["recent"]) >= cap,
        }
        return next((reason for reason in EXCLUSIONS if checks[reason]), None)

    def _sendable(
        self,
        campaigns: CampaignRepository,
        row: Row,
        version: Row,
        components: list[dict[str, Any]],
        mapping: dict[str, str],
    ) -> None:
        if row["audience_filter"]:
            raise _invalid(
                "FILTER_UNSUPPORTED", "Audience filters are not available yet; choose groups."
            )
        if not row["group_ids"]:
            raise _invalid("NO_AUDIENCE", "Choose at least one group.")
        if version["account_id"] != row["account_id"]:
            raise _invalid(
                "TEMPLATE_ACCOUNT_MISMATCH", "The template belongs to another WhatsApp account."
            )
        if version["status"] != "APPROVED" or version["archived_at"] is not None:
            raise _invalid("TEMPLATE_NOT_APPROVED", "Only an approved template can be sent.")
        needed = rules.CATEGORY_FOR_PURPOSE[row["purpose"]]
        if needed != version["category"]:
            raise _invalid("PURPOSE_CATEGORY_MISMATCH", f"This purpose needs a {needed} template.")
        problem = rules.mapping_problem(rules.placeholders(components), mapping)
        if problem is not None:
            raise _invalid(problem, "Map every template variable, and only those, to a source.")
        account = campaigns.account(row["account_id"])
        if account is None or account["status"] != "CONNECTED":
            raise _invalid(
                "ACCOUNT_NOT_CONNECTED", "Connect and validate the WhatsApp account first."
            )
        if account["mode"] != self._mode:
            raise _conflict(
                "ACCOUNT_MODE_MISMATCH", "This account belongs to another messaging mode."
            )

    def _estimate(
        self, campaigns: CampaignRepository, row: Row, category: str, audience: Audience
    ) -> None:
        """An upper estimate for the eligible recipients in the campaign's currency. MOCK
        reads its synthetic tariff only; any other mode reads real rates only (D28)."""
        mode = "MOCK" if self._mode == "MOCK" else "META"
        rates = campaigns.rates(mode, category, row["currency"], self._clock())
        by_country = {rate["country"]: rate for rate in rates}
        amounts: list[Decimal | None] = []
        versions: set[str] = set()
        for recipient in audience.eligible:
            rate = by_country.get(recipient.country or "") or by_country.get("*")
            amounts.append(None if rate is None else Decimal(rate["amount"]))
            if rate is not None:
                versions.add(str(rate["version"]))
        audience.estimate = rules.estimate_minor(amounts)
        if audience.estimate is not None:
            audience.rate_version = ",".join(sorted(versions))[:64] or "none"

    @staticmethod
    def _hash(row: Row, audience: Audience) -> str:
        return rules.preview_hash(
            {
                "campaign": row["id"],
                "revision": row["revision"],
                "account": row["account_id"],
                "template_version": row["template_version_id"],
                "purpose": row["purpose"],
                "mapping": row["variable_mapping"],
                "currency": row["currency"],
                "estimate": audience.estimate,
                "rate_version": audience.rate_version,
                "recipients": sorted(
                    [str(r.contact_id), r.reason or "", r.variables] for r in audience.recipients
                ),
            }
        )

    # Preview and confirmation ---------------------------------------------------------

    def validate_campaign(
        self,
        principal: Principal,
        tenant_id: UUID,
        campaign_id: UUID,
        data: RevisionInput,
        key: str,
    ) -> CampaignPreview:
        operation = f"validate_campaign:{campaign_id}"
        digest = request_hash(data.model_dump(mode="json"))
        with self._authorized(principal, tenant_id, READERS) as (workspace, campaigns):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return CampaignPreview.model_validate(earlier)
            row = self._found(campaigns, campaign_id, lock=True)
            if row["status"] != "DRAFT":
                raise _conflict("CAMPAIGN_NOT_DRAFT", "Only a draft is validated.")
            if row["revision"] != data.revision:
                raise _stale()
            audience = self._audience(campaigns, tenant_id, row, strict=True)
            preview_hash = self._hash(row, audience)
            quote = campaigns.add_quote(
                tenant_id,
                campaign_id,
                {
                    "revision": row["revision"],
                    "currency": row["currency"],
                    "estimated_minor": audience.estimate,
                    "rate_version": audience.rate_version,
                    "recipient_count": len(audience.eligible),
                    "expires_at": self._clock() + rules.QUOTE_LIFETIME,
                    "is_mock": self._mode == "MOCK",
                },
            )
            campaigns.set_preview(campaign_id, preview_hash)
            preview = self._preview(row, audience, preview_hash, quote)
            remember(workspace, tenant_id, operation, key, preview.model_dump(mode="json"))
            return preview

    @staticmethod
    def _preview(row: Row, audience: Audience, preview_hash: str, quote: Row) -> CampaignPreview:
        excluded = [r for r in audience.recipients if r.reason is not None]
        samples = [
            rules.render(audience.components, recipient.variables).body
            for recipient in audience.eligible[:SAMPLES]
        ]
        return CampaignPreview(
            revision=row["revision"],
            preview_hash=preview_hash,
            eligible_count=len(audience.eligible),
            excluded_count=len(excluded),
            exclusions=[
                ExcludedContact(
                    contact_id=recipient.contact_id,
                    full_name=recipient.full_name,
                    reason=recipient.reason,
                )
                for recipient in excluded[:SHOWN_EXCLUSIONS]
                if recipient.reason is not None
            ],
            sample_messages=samples,
            quote=_quote(quote),
            recipient_count=len(audience.recipients),
            duplicate_count=audience.duplicates,
            exclusion_counts={reason: audience.counts[reason] for reason in EXCLUSIONS},
        )

    def render_message(
        self, principal: Principal, tenant_id: UUID, campaign_id: UUID, contact_id: UUID | None
    ) -> RenderedMessage:
        with self._authorized(principal, tenant_id, READERS) as (_, campaigns):
            row = self._found(campaigns, campaign_id)
            audience = self._audience(campaigns, tenant_id, row, strict=False)
            if contact_id is None:
                chosen = next(iter(audience.eligible), None) or next(
                    iter(audience.recipients), None
                )
            else:
                chosen = next((r for r in audience.recipients if r.contact_id == contact_id), None)
            if chosen is None:
                raise not_found()
            rendered = rules.render(audience.components, chosen.variables)
            return RenderedMessage(
                contact_id=chosen.contact_id,
                body=rendered.body,
                components=rendered.components,
                missing_variables=rendered.missing,
                exclusion_reason=chosen.reason,
            )

    def confirm_campaign(
        self,
        principal: Principal,
        tenant_id: UUID,
        campaign_id: UUID,
        data: CampaignConfirm,
        key: str,
    ) -> Campaign:
        operation = f"confirm_campaign:{campaign_id}"
        digest = request_hash(data.model_dump(mode="json"))
        with self._authorized(principal, tenant_id, MANAGERS) as (workspace, campaigns):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return Campaign.model_validate(earlier)
            row = self._found(campaigns, campaign_id, lock=True)
            if row["status"] != "DRAFT":
                raise _conflict("CAMPAIGN_NOT_DRAFT", "Only a draft is confirmed.")
            if row["revision"] != data.revision:
                raise _stale()
            if row["preview_hash"] is None or row["preview_hash"] != data.preview_hash:
                raise _conflict("PREVIEW_STALE", "Validate the campaign again before confirming.")
            quote = campaigns.get_quote(data.quote_id)
            if (
                quote is None
                or quote["campaign_id"] != campaign_id
                or quote["revision"] != row["revision"]
            ):
                raise _invalid("UNKNOWN_QUOTE", "That quote is not for this revision.")
            if quote["expires_at"] <= self._clock():
                raise _conflict("QUOTE_EXPIRED", "The estimate expired. Validate again.")
            # Anything that moved since the preview (consent, groups, rates) changes the hash.
            audience = self._audience(campaigns, tenant_id, row, strict=True)
            if self._hash(row, audience) != row["preview_hash"]:
                campaigns.set_preview(campaign_id, None)
                raise _conflict(
                    "PREVIEW_STALE", "The audience changed since the preview. Validate again."
                )
            if not audience.eligible:
                raise _invalid("NO_ELIGIBLE_RECIPIENTS", "No contact can receive this campaign.")
            if audience.estimate is None:
                raise _invalid(
                    "RATE_MISSING", "There is no rate for every recipient, so no estimate."
                )
            if data.approved_budget_minor < audience.estimate:
                raise _invalid("BUDGET_TOO_LOW", "The approved budget is below the estimate.")
            campaigns.freeze_recipients(
                tenant_id,
                campaign_id,
                row["revision"],
                [
                    {"contact_id": r.contact_id, "variables": r.variables, "reason": r.reason}
                    for r in audience.recipients
                ],
            )
            campaigns.confirm(campaign_id, data.approved_budget_minor, principal.user_id)
            campaign = _campaign(self._found(campaigns, campaign_id))
            workspace.audit(
                tenant_id,
                "campaign.confirmed",
                "campaign",
                campaign_id,
                {
                    "revision": row["revision"],
                    "eligible": len(audience.eligible),
                    "budget_minor": data.approved_budget_minor,
                    "currency": row["currency"],
                },
            )
            remember(workspace, tenant_id, operation, key, campaign.model_dump(mode="json"))
            return campaign

    # Limits ---------------------------------------------------------------------------

    def _usage(self, campaigns: CampaignRepository, tenant_id: UUID) -> Usage:
        zone = campaigns.timezone(tenant_id)
        start, end = rules.period_of(self._clock(), zone)
        current = campaigns.current_limit(start)
        if current is None:
            return Usage(
                currency="IDR",
                reserved_minor=0,
                limit_minor=0,
                period_start=start,
                period_end=end,
                frequency_cap=rules.DEFAULT_FREQUENCY_CAP,
                quiet_hours=QuietHours(**rules.DEFAULT_QUIET_HOURS),
                configured=False,
            )
        return Usage(
            currency=current["currency"],
            reserved_minor=current["reserved_minor"],
            limit_minor=current["limit_minor"],
            period_start=current["period_start"],
            period_end=current["period_end"],
            frequency_cap=current["frequency_cap"],
            quiet_hours=QuietHours(**current["quiet_hours"]),
            configured=True,
        )

    def get_limit(self, principal: Principal, tenant_id: UUID) -> Usage:
        with self._authorized(principal, tenant_id, READERS) as (_, campaigns):
            return self._usage(campaigns, tenant_id)

    def set_limit(self, principal: Principal, tenant_id: UUID, data: LimitInput, key: str) -> Usage:
        operation = "set_usage_limit"
        digest = request_hash(data.model_dump(mode="json"))
        with self._authorized(principal, tenant_id, OWNER_ONLY) as (workspace, campaigns):
            earlier = claim(workspace, tenant_id, operation, key, digest, self._deadline())
            if earlier is not None:
                return Usage.model_validate(earlier)
            zone = campaigns.timezone(tenant_id)
            start, end = rules.period_of(self._clock(), zone)
            quiet = (data.quiet_hours or QuietHours(**rules.DEFAULT_QUIET_HOURS)).model_dump()
            try:
                campaigns.save_limit(
                    tenant_id,
                    {
                        "period_start": start,
                        "period_end": end,
                        "currency": data.currency,
                        "limit_minor": data.limit_minor,
                        "frequency_cap": data.frequency_cap,
                        "timezone": zone,
                        "quiet_hours": quiet,
                    },
                    principal.user_id,
                )
            except IntegrityError as exc:
                if getattr(exc.orig, "sqlstate", None) == CHECK_VIOLATION:
                    raise _invalid(
                        "LIMIT_BELOW_RESERVED",
                        "The limit cannot be below what is already reserved or spent.",
                    ) from exc
                raise
            usage = self._usage(campaigns, tenant_id)
            workspace.audit(
                tenant_id,
                "usage.limit_set",
                "workspace",
                tenant_id,
                {
                    "limit_minor": data.limit_minor,
                    "currency": data.currency,
                    "frequency_cap": data.frequency_cap,
                    "quiet_hours": quiet,
                },
            )
            remember(workspace, tenant_id, operation, key, usage.model_dump(mode="json"))
            return usage
