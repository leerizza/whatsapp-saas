"""Overview, campaign and usage metrics (Sprint 4 slice 4.1, D37, D40).

Every member reads them, viewers included: SECURITY allows aggregate reports to all
roles, and these answers hold counts and amounts, never a contact.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

from app.core import campaigns as rules
from app.core import metrics as definitions
from app.core.errors import ApiError, not_found
from app.core.security import Principal
from app.repositories.analytics import AnalyticsUnitOfWork
from app.repositories.workspaces import Row
from app.schemas.analytics import Metrics
from app.schemas.campaigns import QuietHours, Usage
from app.schemas.workspaces import Role
from app.services.workspaces import WorkspaceService

MEMBERS: frozenset[Role] = frozenset({"OWNER", "ADMIN", "OPERATOR", "VIEWER"})


def _period_error(exc: definitions.PeriodError) -> ApiError:
    return ApiError(422, "PERIOD_INVALID", str(exc))


class AnalyticsService:
    def __init__(
        self,
        uow: AnalyticsUnitOfWork,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._uow = uow
        self._clock = clock

    def metrics(
        self,
        principal: Principal,
        tenant_id: UUID,
        start: datetime | None,
        end: datetime | None,
        campaign_id: UUID | None = None,
    ) -> Metrics:
        now = self._clock()
        with self._uow.begin(principal, tenant_id) as (workspace, analytics):
            WorkspaceService._require(workspace, tenant_id, MEMBERS)
            try:
                first, last = definitions.period(start, end, now, analytics.timezone(tenant_id))
            except definitions.PeriodError as exc:
                raise _period_error(exc) from exc
            row = analytics.metrics(first, last, campaign_id)
            limit = analytics.usage(now)
        if row is None:  # the functions answer members only; membership was just checked
            raise not_found()
        return self._metrics(row, first, last, now, limit)

    @staticmethod
    def _metrics(
        row: Row, start: datetime, end: datetime, now: datetime, limit: Row | None
    ) -> Metrics:
        counts = definitions.Counts(
            accepted=row["accepted"],
            delivered=row["delivered"],
            read=row["read_count"],
            failed_attempted=row["failed_attempted"],
            attempted=row["attempted"],
            delivered_recipients=row["delivered_recipients"],
            unique_replies=row["unique_replies"],
        )
        found = definitions.rates(counts)
        currency = row["currency"] or (limit["currency"] if limit else None) or "IDR"
        return Metrics(
            as_of=now,
            period_start=start,
            period_end=end,
            contacts=row["contacts"],
            eligible=row["eligible"],
            active_campaigns=row["active_campaigns"],
            queued=row["queued"],
            accepted=row["accepted"],
            sent=row["sent"],
            delivered=row["delivered"],
            read=row["read_count"],
            failed=row["failed"],
            skipped=row["skipped"],
            unknown=row["unknown"],
            attempted=row["attempted"],
            delivered_recipients=row["delivered_recipients"],
            unique_replies=row["unique_replies"],
            delivery_rate=found.delivery,
            read_rate=found.read,
            reply_rate=found.reply,
            failure_rate=found.failure,
            estimated_minor=row["estimated_minor"],
            actual_minor=row["actual_minor"],
            currency=currency,
            attribution_rule=definitions.ATTRIBUTION_RULE,
        )

    def usage(self, principal: Principal, tenant_id: UUID, start: datetime | None) -> Usage:
        """The limit of the month that holds `start` (default now), for every member."""
        if start is not None and start.tzinfo is None:
            raise _period_error(definitions.PeriodError("Give the period with a time zone."))
        at = start or self._clock()
        with self._uow.begin(principal, tenant_id) as (workspace, analytics):
            WorkspaceService._require(workspace, tenant_id, MEMBERS)
            zone = analytics.timezone(tenant_id)
            current = analytics.usage(at)
        if current is None:
            first, last = rules.period_of(at, zone)
            return Usage(
                currency="IDR",
                reserved_minor=0,
                limit_minor=0,
                period_start=first,
                period_end=last,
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
