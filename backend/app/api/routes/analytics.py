"""Aggregate metrics for every member, viewers included (Sprint 4 slice 4.1, D37, D40)."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from app.api.deps import Analytics, CurrentUser, SelectedWorkspace
from app.schemas.analytics import Metrics
from app.schemas.campaigns import Usage

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])

PeriodStart = Annotated[datetime | None, Query()]
PeriodEnd = Annotated[datetime | None, Query()]


@router.get("/overview", operation_id="overview_metrics")
def overview_metrics(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Analytics,
    period_start: PeriodStart = None,
    period_end: PeriodEnd = None,
) -> Metrics:
    return service.metrics(user, workspace, period_start, period_end)


@router.get("/campaigns", operation_id="campaign_metrics")
def campaign_metrics(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Analytics,
    period_start: PeriodStart = None,
    period_end: PeriodEnd = None,
    campaign_id: Annotated[UUID | None, Query()] = None,
) -> Metrics:
    """One campaign, or every campaign of the period when none is named."""
    return service.metrics(user, workspace, period_start, period_end, campaign_id)


@router.get("/usage", operation_id="usage_metrics")
def usage_metrics(
    workspace: SelectedWorkspace,
    user: CurrentUser,
    service: Analytics,
    period_start: PeriodStart = None,
    period_end: PeriodEnd = None,
) -> Usage:
    """The monthly limit of the month holding `period_start` (default: now)."""
    del period_end  # the limit is monthly; the contract accepts the bound for symmetry
    return service.usage(user, workspace, period_start)
