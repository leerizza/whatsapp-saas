"""Campaign launch and dispatch against PostgreSQL with the MOCK adapter (slice 3.2, D32).

UAT-008b, 009, 010b, 013, 014, 015, 016, 017 (status events through the webhook
processor), 024 and 036. Contacts are synthetic and the
adapter is the in-process MOCK: nothing leaves the machine, and "sent" below means a call
to that fake. Quiet hours are switched off (equal start and end) except where tested, so
the tests do not depend on the time of day.
"""

import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

import psycopg
import pytest

from app.db.session import Database
from app.integrations.whatsapp.mock import MockAdapter, MockScenario
from app.workers.outbox import OutboxWorker
from tests.conftest import SigningKey
from tests.integration.campaign_world import (
    World,
    _consent,
    create,
    validate,
    world_fixture,  # noqa: F401 - offers the `world` fixture
)
from tests.integration.campaign_world import confirm as confirm_preview
from tests.integration.conftest import SUPPRESSION_KEY, Api, Urls, serve
from tests.integration.test_templates_api import drain
from tests.integration.test_webhooks import SECRET, VERIFY, post
from tests.integration.test_webhooks import statuses as status_events

NO_QUIET = {"start": "00:00", "end": "00:00"}
RATE = 30_000  # the synthetic MOCK tariff per UTILITY message, IDR minor units (D28)


@pytest.fixture
def scenario() -> MockScenario:
    return MockScenario()


@pytest.fixture
def adapter(scenario: MockScenario) -> MockAdapter:
    return MockAdapter(scenario)


@pytest.fixture
def worker(database: Database, adapter: MockAdapter) -> Iterator[OutboxWorker]:
    yield OutboxWorker(database, adapter, suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0)


def set_limit(
    api: Api,
    world: World,
    limit_minor: int = 100_000_000,
    quiet: dict[str, str] | None = None,
    cap: int = 1,
) -> None:
    response = api.call(
        "set_usage_limit",
        "owner",
        workspace=world.workspace,
        json={
            "limit_minor": limit_minor,
            "currency": "IDR",
            "frequency_cap": cap,
            "quiet_hours": quiet or NO_QUIET,
        },
        key=f"l-{uuid4()}",
    )
    assert response.status_code == 200, response.text


def ready(api: Api, world: World, **changes: Any) -> Any:
    """A confirmed campaign, its budget the estimate."""
    campaign = create(api, world, **changes)
    preview = validate(api, world, campaign).json()
    response = confirm_preview(api, world, campaign["id"], preview)
    assert response.status_code == 200, response.text
    return response.json()


def control(
    api: Api, world: World, operation: str, campaign: Any, role: str = "operator", **body: Any
) -> Any:
    return api.call(
        f"{operation}_campaign",
        role,
        workspace=world.workspace,
        path={"id": campaign["id"]},
        json={"revision": campaign["revision"], **body},
        key=f"{operation}-{uuid4()}",
    )


def fetch(api: Api, world: World, campaign: Any) -> Any:
    return api.call(
        "get_campaign", "operator", workspace=world.workspace, path={"id": campaign["id"]}
    ).json()


def statuses(admin: psycopg.Connection, campaign: Any) -> dict[str, str]:
    rows = admin.execute(
        "SELECT c.full_name, m.status FROM app.messages m JOIN app.contacts c"
        " ON c.id = m.contact_id WHERE m.campaign_id = %s",
        (campaign["id"],),
    ).fetchall()
    return {name: status for name, status in rows}


def sent(admin: psycopg.Connection, adapter: MockAdapter, campaign: Any) -> list[str]:
    """The numbers this campaign's messages were handed to the fake provider for. Other
    tests' workspaces share the database, and the worker serves them all."""
    ids = {
        str(row[0])
        for row in admin.execute(
            "SELECT id FROM app.messages WHERE campaign_id = %s", (campaign["id"],)
        ).fetchall()
    }
    return [m.recipient.phone_e164 or "" for m in adapter.sent if m.message_id in ids]


def reserved(admin: psycopg.Connection, world: World) -> int:
    row = admin.execute(
        "SELECT coalesce(sum(reserved_minor), 0) FROM app.workspace_limits WHERE tenant_id = %s",
        (world.workspace,),
    ).fetchone()
    assert row is not None
    return int(row[0])


def make_due(admin: psycopg.Connection, campaign: Any) -> None:
    """Moves a schedule and its job into the past instead of waiting for it."""
    admin.execute(
        "UPDATE app.campaigns SET schedule_at = now() - interval '1 second' WHERE id = %s",
        (campaign["id"],),
    )
    admin.execute(
        "UPDATE app.outbox_jobs SET available_at = now() WHERE campaign_id = %s",
        (campaign["id"],),
    )


def job_campaign(admin: psycopg.Connection, job_id: Any) -> str | None:
    row = admin.execute(
        "SELECT m.campaign_id FROM app.outbox_jobs j JOIN app.messages m ON m.id = j.message_id"
        " WHERE j.id = %s",
        (job_id,),
    ).fetchone()
    return str(row[0]) if row else None


def drain_launch(worker: OutboxWorker, admin: psycopg.Connection, campaign: Any) -> None:
    """Runs jobs until this campaign has its messages, and no further."""
    while True:
        row = admin.execute(
            "SELECT launched_at IS NOT NULL FROM app.campaigns WHERE id = %s", (campaign["id"],)
        ).fetchone()
        if row and row[0]:
            return
        assert worker.run_once(limit=1) == 1


def crowd(admin: psycopg.Connection, world: World, size: int, first: int = 1) -> str:
    """A group of `size` synthetic contacts with appointment consent and every variable."""
    tag = uuid4().hex[:6]
    group = admin.execute(
        "INSERT INTO app.contact_groups (tenant_id, name) VALUES (%s, %s) RETURNING id",
        (world.workspace, f"Ramai {tag}"),
    ).fetchone()
    assert group is not None
    admin.execute(
        "WITH made AS ("
        " INSERT INTO app.contacts (tenant_id, full_name, phone_e164, custom_attributes)"
        " SELECT %(t)s, 'Sintetis ' || %(tag)s || '-' || n,"
        "  '+62821' || lpad(n::text, 7, '0'), '{\"jam\": \"10.00\"}'"
        " FROM generate_series(%(first)s, %(first)s + %(size)s - 1) AS n RETURNING id),"
        " consent AS (INSERT INTO app.contact_consents"
        "  (tenant_id, contact_id, channel, scope, action, source, occurred_at)"
        "  SELECT %(t)s, id, 'WHATSAPP', 'APPOINTMENT', 'GRANTED', 'uji sintetis', now()"
        "  FROM made)"
        " INSERT INTO app.contact_group_members (tenant_id, group_id, contact_id)"
        " SELECT %(t)s, %(g)s, id FROM made",
        {"t": world.workspace, "tag": tag, "size": size, "first": first, "g": group[0]},
    )
    return str(group[0])


def test_a_start_needs_the_owners_limit_and_a_confirmed_campaign(
    api: Api, world: World, admin: psycopg.Connection
) -> None:
    draft = create(api, world)
    assert control(api, world, "start", draft).json()["code"] == "CAMPAIGN_NOT_READY"
    campaign = ready(api, world)
    missing = control(api, world, "start", campaign)
    assert (missing.status_code, missing.json()["code"]) == (422, "BUDGET_LIMIT_MISSING")
    set_limit(api, world)
    assert control(api, world, "start", campaign, role="viewer").status_code == 403
    assert control(api, world, "start", {**campaign, "revision": 9}).json()["code"] == (
        "STALE_REVISION"
    )
    response = control(api, world, "start", campaign)
    assert response.status_code == 202, response.text
    assert (response.json()["status"], response.json()["launched_at"]) == ("RUNNING", None)
    # The API wrote no message: the worker does (D32).
    assert statuses(admin, campaign) == {}


def test_uat_008b_a_full_campaign_to_700_synthetic_recipients(
    api: Api,
    world: World,
    worker: OutboxWorker,
    adapter: MockAdapter,
    scenario: MockScenario,
    admin: psycopg.Connection,
) -> None:
    group = crowd(admin, world, 700)
    scenario.outcomes["+628210000007"] = "REJECT"
    scenario.outcomes["+628210000009"] = "TIMEOUT"
    set_limit(api, world)
    campaign = ready(api, world, group_ids=[group])
    assert campaign["budget_minor"] == 700 * RATE
    control(api, world, "start", campaign)
    drain(worker)

    final = fetch(api, world, campaign)
    assert final["status"] == "COMPLETED_WITH_ERRORS"
    assert final["completed_at"] is not None
    assert final["message_counts"] == {"ACCEPTED": 698, "FAILED": 1, "UNKNOWN": 1}
    numbers = sent(admin, adapter, campaign)
    assert len(numbers) == 700  # one call each, the refused and the timed-out included
    assert len(set(numbers)) == 700
    # The refused message gave its money back; the UNKNOWN one may be billed, so it keeps it.
    assert reserved(admin, world) == 699 * RATE
    first = next(m for m in adapter.sent if m.recipient.phone_e164 == "+628210000001")
    assert first.components[0]["parameters"][1] == {"type": "text", "text": "10.00"}

    page = api.call(
        "campaign_results",
        "operator",
        workspace=world.workspace,
        path={"id": campaign["id"]},
        params={"limit": 100},
    ).json()
    assert len(page["items"]) == 100 and page["next_cursor"]
    item = page["items"][0]
    assert item["contact_name"].startswith("Sintetis ")
    assert item["body"].startswith("Halo Sintetis")
    assert "+62" not in str(page)  # results name the contact, never the number


def test_uat_009_a_rate_limit_backs_off_and_a_policy_refusal_is_final(
    api: Api,
    world: World,
    worker: OutboxWorker,
    adapter: MockAdapter,
    scenario: MockScenario,
    admin: psycopg.Connection,
) -> None:
    scenario.sequences["+628120000001"] = ["RATE_LIMIT", "RATE_LIMIT", "ACCEPT"]
    scenario.retry_after = 120.0
    scenario.outcomes["+628120000002"] = "REJECT"
    set_limit(api, world)
    campaign = ready(api, world)
    control(api, world, "start", campaign)
    drain(worker)
    waiting = admin.execute(
        "SELECT j.attempts, j.available_at > now() + interval '110 seconds'"
        " FROM app.outbox_jobs j JOIN app.messages m ON m.id = j.message_id"
        " WHERE m.campaign_id = %s AND j.state = 'PENDING'",
        (campaign["id"],),
    ).fetchall()
    assert waiting == [(1, True)]  # the provider's hint, not the 10 second base delay
    for _ in range(2):
        admin.execute(
            "UPDATE app.outbox_jobs SET available_at = now() WHERE state = 'PENDING'"
            " AND tenant_id = %s",
            (world.workspace,),
        )
        drain(worker)
    assert statuses(admin, campaign) == {"Siti Sintetis": "ACCEPTED", "Budi Sintetis": "FAILED"}
    attempts = admin.execute(
        "SELECT c.full_name, count(*) FROM app.message_attempts a"
        " JOIN app.messages m ON m.id = a.message_id JOIN app.contacts c ON c.id = m.contact_id"
        " WHERE m.campaign_id = %s GROUP BY c.full_name",
        (campaign["id"],),
    ).fetchall()
    assert dict(attempts) == {"Siti Sintetis": 3, "Budi Sintetis": 1}
    # Three attempts, one reservation; the refusal released its own.
    assert reserved(admin, world) == RATE
    assert fetch(api, world, campaign)["status"] == "COMPLETED_WITH_ERRORS"


def test_uat_010b_a_restricted_account_pauses_the_campaign(
    api: Api,
    world: World,
    worker: OutboxWorker,
    adapter: MockAdapter,
    admin: psycopg.Connection,
) -> None:
    set_limit(api, world)
    campaign = ready(api, world)
    control(api, world, "start", campaign)
    admin.execute(
        "UPDATE app.whatsapp_accounts SET status = 'RESTRICTED' WHERE id = %s", (world.account,)
    )
    drain(worker)
    paused = fetch(api, world, campaign)
    assert (paused["status"], paused["status_reason"]) == ("PAUSED", "ACCOUNT_NOT_CONNECTED")
    assert sent(admin, adapter, campaign) == []
    assert set(statuses(admin, campaign).values()) == {"PENDING"}
    assert reserved(admin, world) == 0
    refused = control(api, world, "resume", paused)
    assert refused.json()["code"] == "ACCOUNT_NOT_CONNECTED"


def test_uat_013_an_opt_out_after_scheduling_is_skipped_without_a_call(
    api: Api,
    world: World,
    worker: OutboxWorker,
    adapter: MockAdapter,
    admin: psycopg.Connection,
) -> None:
    set_limit(api, world)
    campaign = ready(api, world)
    early = control(api, world, "schedule", campaign, schedule_at=datetime.now(UTC).isoformat())
    assert early.json()["code"] == "SCHEDULE_OUT_OF_RANGE"
    at = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    scheduled = control(api, world, "schedule", campaign, schedule_at=at).json()
    assert scheduled["status"] == "SCHEDULED"
    drain(worker)
    assert fetch(api, world, campaign)["status"] == "SCHEDULED"  # not due yet
    _consent(admin, world.workspace, world.contacts["siti"], "ALL", "REVOKED")
    make_due(admin, campaign)
    drain(worker)
    assert statuses(admin, campaign) == {"Siti Sintetis": "SKIPPED", "Budi Sintetis": "ACCEPTED"}
    assert sent(admin, adapter, campaign) == ["+628120000002"]
    skipped = admin.execute(
        "SELECT last_error_code FROM app.messages WHERE contact_id = %s AND campaign_id = %s",
        (world.contacts["siti"], campaign["id"]),
    ).fetchone()
    assert skipped == ("NO_CONSENT_FOR_PURPOSE",)
    assert fetch(api, world, campaign)["status"] == "COMPLETED"


def test_uat_014_cancel_while_running_keeps_what_was_sent(
    api: Api,
    world: World,
    worker: OutboxWorker,
    adapter: MockAdapter,
    admin: psycopg.Connection,
) -> None:
    set_limit(api, world)
    campaign = ready(api, world)
    started = control(api, world, "start", campaign).json()
    assert worker.run_once(limit=1) == 1  # the launch
    assert worker.run_once(limit=1) == 1  # one send
    cancelled = control(api, world, "cancel", started)
    assert cancelled.status_code == 202, cancelled.text
    assert cancelled.json()["status"] == "CANCELLED"
    drain(worker)
    assert sorted(statuses(admin, campaign).values()) == ["ACCEPTED", "CANCELLED"]
    assert len(sent(admin, adapter, campaign)) == 1
    assert reserved(admin, world) == RATE  # only the accepted message holds money
    final = fetch(api, world, campaign)
    assert final["status"] == "CANCELLED"
    assert control(api, world, "cancel", final).json()["code"] == "CAMPAIGN_NOT_CANCELLABLE"


def test_uat_015_parallel_workers_never_pass_the_limit(
    api: Api,
    world: World,
    database: Database,
    admin: psycopg.Connection,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Two campaigns race for one monthly limit worth 7.5 messages. The limit row's lock
    makes the reservations take turns; the table's check would refuse an overrun anyway."""
    set_limit(api, world, limit_minor=7 * RATE + RATE // 2, cap=100)
    campaigns = [
        ready(api, world, name=f"Balapan {n}", group_ids=[crowd(admin, world, 20, first=100 * n)])
        for n in (1, 2)
    ]
    for campaign in campaigns:
        control(api, world, "start", campaign)
    adapters = [MockAdapter(MockScenario()) for _ in range(6)]
    workers = [
        OutboxWorker(database, item, suppression_key=SUPPRESSION_KEY, jitter=lambda _: 0.0)
        for item in adapters
    ]

    def launched() -> bool:
        row = admin.execute(
            "SELECT bool_and(launched_at IS NOT NULL) FROM app.campaigns WHERE id = ANY(%s)",
            ([c["id"] for c in campaigns],),
        ).fetchone()
        return bool(row and row[0])

    while not launched():  # the launches, after anything older in the queue
        workers[0].run_once(limit=1)
    threads = [threading.Thread(target=drain, args=(item,)) for item in workers]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    # Taking turns, no reservation ever hit the table's check and failed a job.
    assert [r for r in caplog.records if r.getMessage() == "outbox job failed"] == []
    total = sum(len(sent(admin, item, c)) for item in adapters for c in campaigns)
    assert total == 7
    assert reserved(admin, world) == 7 * RATE
    for campaign in campaigns:
        paused = fetch(api, world, campaign)
        assert (paused["status"], paused["status_reason"]) == ("PAUSED", "BUDGET_EXHAUSTED")


def test_uat_015_a_reservation_reads_the_limit_after_the_lock(
    api: Api,
    world: World,
    worker: OutboxWorker,
    adapter: MockAdapter,
    admin: psycopg.Connection,
) -> None:
    """Another transaction fills the limit while holding its row. The reservation waits
    for the lock, then sees the full limit and pauses; it never acts on the stale value."""
    set_limit(api, world, limit_minor=2 * RATE)
    campaign = ready(api, world)
    control(api, world, "start", campaign)
    drain_launch(worker, admin, campaign)
    jobs = worker.claim(limit=100)
    ours = [job for job in jobs if job_campaign(admin, job.id) == campaign["id"]]
    for job in jobs:
        if job not in ours:
            worker.process(job)
    with admin.transaction():
        admin.execute(
            "SELECT 1 FROM app.workspace_limits WHERE tenant_id = %s FOR UPDATE",
            (world.workspace,),
        )
        admin.execute(
            "UPDATE app.workspace_limits SET reserved_minor = %s WHERE tenant_id = %s",
            (2 * RATE, world.workspace),
        )
        thread = threading.Thread(target=worker.process, args=(ours[0],))
        thread.start()
        thread.join(timeout=1.0)
        assert thread.is_alive()  # waiting for the limit row
    thread.join()
    assert sent(admin, adapter, campaign) == []
    paused = fetch(api, world, campaign)
    assert (paused["status"], paused["status_reason"]) == ("PAUSED", "BUDGET_EXHAUSTED")
    state = admin.execute(
        "SELECT state, last_error FROM app.outbox_jobs WHERE id = %s", (ours[0].id,)
    ).fetchone()
    assert state == ("DONE", None)  # a clean pause, not a refused write and a retry


def test_uat_016_and_024_an_uncertain_send_is_never_replayed(
    api: Api,
    world: World,
    worker: OutboxWorker,
    adapter: MockAdapter,
    scenario: MockScenario,
    admin: psycopg.Connection,
) -> None:
    scenario.outcomes["+628120000001"] = "TIMEOUT"
    set_limit(api, world)
    campaign = ready(api, world)
    control(api, world, "start", campaign)
    assert worker.run_once(limit=1) == 1  # the launch
    # A worker records Budi's attempt, then dies before calling the provider.
    jobs = worker.claim(limit=10)
    budi = next(
        job
        for job in jobs
        if admin.execute(
            "SELECT c.full_name FROM app.outbox_jobs j JOIN app.messages m ON m.id = j.message_id"
            " JOIN app.contacts c ON c.id = m.contact_id WHERE j.id = %s",
            (job.id,),
        ).fetchone()
        == ("Budi Sintetis",)
    )
    assert worker._prepare_send(budi) is not None
    others = [job for job in jobs if job.id != budi.id]
    for job in others:
        worker.process(job)
    admin.execute(
        "UPDATE app.outbox_jobs SET lease_until = now() - interval '1 second' WHERE id = %s",
        (budi.id,),
    )
    # The same send delivered twice by the queue changes nothing either.
    admin.execute(
        "INSERT INTO app.outbox_jobs (tenant_id, kind, message_id, dedup_key)"
        " SELECT tenant_id, 'SEND_MESSAGE', message_id, 'duplicate:' || message_id"
        " FROM app.outbox_jobs WHERE id = %s",
        (budi.id,),
    )
    drain(worker)
    assert statuses(admin, campaign) == {"Siti Sintetis": "UNKNOWN", "Budi Sintetis": "UNKNOWN"}
    assert sent(admin, adapter, campaign) == ["+628120000001"]
    # Both may have reached the provider, so both keep their reservation.
    assert reserved(admin, world) == 2 * RATE
    assert fetch(api, world, campaign)["status"] == "COMPLETED_WITH_ERRORS"


def test_uat_024_pause_and_resume_send_each_message_once(
    api: Api,
    world: World,
    worker: OutboxWorker,
    adapter: MockAdapter,
    admin: psycopg.Connection,
) -> None:
    set_limit(api, world)
    campaign = ready(api, world)
    started = control(api, world, "start", campaign).json()
    assert worker.run_once(limit=1) == 1  # the launch
    paused = control(api, world, "pause", started).json()
    assert (paused["status"], paused["status_reason"]) == ("PAUSED", "MANUAL")
    drain(worker)
    assert sent(admin, adapter, campaign) == []
    assert set(statuses(admin, campaign).values()) == {"PENDING"}
    resumed = control(api, world, "resume", paused).json()
    assert (resumed["status"], resumed["status_reason"]) == ("RUNNING", None)
    control(api, world, "resume", resumed)  # refused: it is running
    drain(worker)
    assert sorted(sent(admin, adapter, campaign)) == ["+628120000001", "+628120000002"]
    assert fetch(api, world, campaign)["status"] == "COMPLETED"


def test_uat_017_late_events_change_counts_not_the_final_status(
    api: Api,
    world: World,
    worker: OutboxWorker,
    admin: psycopg.Connection,
    urls: Urls,
    signing_key: SigningKey,
) -> None:
    set_limit(api, world)
    campaign = ready(api, world)
    control(api, world, "start", campaign)
    drain(worker)
    assert fetch(api, world, campaign)["status"] == "COMPLETED"
    row = admin.execute(
        "SELECT m.id, m.provider_message_id, a.phone_number_id FROM app.messages m"
        " JOIN app.whatsapp_accounts a ON a.id = m.account_id"
        " WHERE m.campaign_id = %s AND m.contact_id = %s",
        (campaign["id"], world.contacts["siti"]),
    ).fetchone()
    assert row is not None
    message_id, provider_id, phone_number_id = row

    # Through the real webhook processor, after completion: READ before SENT, then the
    # delivery, a duplicate of an old event, and a failure that comes too late to count.
    def event(status: str, at: int) -> dict[str, Any]:
        return {"id": provider_id, "status": status, "timestamp": str(1765800000 + at)}

    with serve(urls, signing_key, meta_app_secret=SECRET, meta_webhook_verify_token=VERIFY) as hook:
        for status, at in (("read", 300), ("sent", 100), ("delivered", 200), ("sent", 100)):
            assert post(hook.client, status_events(phone_number_id, event(status, at))) == 200
            drain(worker)
        assert post(hook.client, status_events(phone_number_id, event("failed", 400))) == 200
        drain(worker)

    assert admin.execute(
        "SELECT status FROM app.messages WHERE id = %s", (message_id,)
    ).fetchone() == ("READ",)
    events = admin.execute(
        "SELECT type, extract(epoch FROM occurred_at)::bigint FROM app.message_events"
        " WHERE message_id = %s AND type IN ('SENT', 'DELIVERED', 'READ', 'FAILED')"
        " ORDER BY occurred_at",
        (message_id,),
    ).fetchall()
    # Each event once, at the provider's own time (none invented); the late failure stays
    # in the history only.
    assert events == [
        ("SENT", 1765800100),
        ("DELIVERED", 1765800200),
        ("READ", 1765800300),
        ("FAILED", 1765800400),
    ]
    later = fetch(api, world, campaign)
    assert later["status"] == "COMPLETED"
    assert later["message_counts"] == {"ACCEPTED": 1, "READ": 1}


def test_uat_036_quiet_hours_defer_and_the_cap_skips(
    api: Api,
    world: World,
    worker: OutboxWorker,
    adapter: MockAdapter,
    admin: psycopg.Connection,
) -> None:
    local = datetime.now(ZoneInfo("Asia/Jakarta"))
    quiet = {
        "start": (local - timedelta(hours=1)).strftime("%H:%M"),
        "end": (local + timedelta(hours=1)).strftime("%H:%M"),
    }
    set_limit(api, world, quiet=quiet)
    first = ready(api, world, name="Kampanye pertama")
    second = ready(api, world, name="Kampanye kedua")
    control(api, world, "start", first)
    control(api, world, "start", second)
    drain(worker)
    assert sent(admin, adapter, first) + sent(admin, adapter, second) == []
    held = admin.execute(
        "SELECT j.attempts, j.last_error, j.available_at > now() + interval '50 minutes'"
        " FROM app.outbox_jobs j JOIN app.messages m ON m.id = j.message_id"
        " WHERE m.campaign_id = %s",
        (first["id"],),
    ).fetchall()
    assert held == [(0, "QUIET_HOURS", True)] * 2  # deferred, no attempt spent
    assert reserved(admin, world) == 0

    set_limit(api, world)  # the owner ends the quiet hours
    admin.execute(
        "UPDATE app.outbox_jobs SET available_at = now() WHERE state = 'PENDING'"
        " AND tenant_id = %s",
        (world.workspace,),
    )
    drain(worker)
    # One campaign message per contact per 24 hours (D27): each contact got exactly one.
    both = sent(admin, adapter, first) + sent(admin, adapter, second)
    assert sorted(both) == ["+628120000001", "+628120000002"]
    capped = admin.execute(
        "SELECT count(*) FROM app.messages WHERE campaign_id IN (%s, %s)"
        " AND status = 'SKIPPED' AND last_error_code = 'FREQUENCY_CAP'",
        (first["id"], second["id"]),
    ).fetchone()
    assert capped == (2,)


def test_controls_follow_the_state_machine(api: Api, world: World) -> None:
    set_limit(api, world)
    campaign = ready(api, world)
    assert control(api, world, "pause", campaign).json()["code"] == "CAMPAIGN_NOT_PAUSABLE"
    assert control(api, world, "resume", campaign).json()["code"] == "CAMPAIGN_NOT_PAUSED"
    at = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    scheduled = control(api, world, "schedule", campaign, schedule_at=at).json()
    paused = control(api, world, "pause", scheduled).json()
    assert paused["status"] == "PAUSED"
    # Not due yet, so resuming returns it to SCHEDULED (TDD 7).
    assert control(api, world, "resume", paused).json()["status"] == "SCHEDULED"
    results = api.call(
        "campaign_results", "viewer", workspace=world.workspace, path={"id": campaign["id"]}
    )
    assert results.status_code == 403
