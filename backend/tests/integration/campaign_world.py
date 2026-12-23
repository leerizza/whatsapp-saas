"""Synthetic campaign fixtures shared by the campaign API and dispatch tests.

A test module imports `world_fixture` to offer the `world` fixture; it uses that module's
own `worker` and `scenario` fixtures.
"""

from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import psycopg
import pytest

from app.integrations.whatsapp.mock import MockScenario
from app.workers.outbox import OutboxWorker
from tests.integration.conftest import Api
from tests.integration.test_templates_api import connect_account, drain, template_input

BODY = [{"type": "BODY", "text": "Halo {{1}}, janji Anda pukul {{2}}."}]
MAPPING = {"1": "full_name", "2": "attr:jam"}


@dataclass
class World:
    workspace: str
    account: str
    template: str
    version: str
    groups: list[str]
    contacts: dict[str, str]


def _contact(
    admin: psycopg.Connection,
    workspace: str,
    name: str,
    phone: str | None,
    *,
    jam: str | None = "09.00",
    archived: bool = False,
) -> str:
    attributes = '{"jam": "%s"}' % jam if jam else "{}"  # noqa: UP031 - synthetic literal
    row = admin.execute(
        "INSERT INTO app.contacts (tenant_id, full_name, phone_e164, custom_attributes, status,"
        " archived_at) VALUES (%s, %s, %s, %s::jsonb, %s, CASE WHEN %s THEN now() END)"
        " RETURNING id",
        (workspace, name, phone, attributes, "ARCHIVED" if archived else "ACTIVE", archived),
    ).fetchone()
    assert row is not None
    return str(row[0])


def _consent(
    admin: psycopg.Connection, workspace: str, contact: str, scope: str, action: str
) -> None:
    admin.execute(
        "INSERT INTO app.contact_consents (tenant_id, contact_id, channel, scope, action, source,"
        " occurred_at) VALUES (%s, %s, 'WHATSAPP', %s, %s, 'uji sintetis', clock_timestamp())",
        (workspace, contact, scope, action),
    )


def _group(admin: psycopg.Connection, workspace: str, name: str, members: list[str]) -> str:
    row = admin.execute(
        "INSERT INTO app.contact_groups (tenant_id, name) VALUES (%s, %s) RETURNING id",
        (workspace, name),
    ).fetchone()
    assert row is not None
    for contact in members:
        admin.execute(
            "INSERT INTO app.contact_group_members (tenant_id, group_id, contact_id)"
            " VALUES (%s, %s, %s)",
            (workspace, row[0], contact),
        )
    return str(row[0])


@pytest.fixture(name="world")
def world_fixture(
    api: Api,
    workspace: str,
    worker: OutboxWorker,
    scenario: MockScenario,
    admin: psycopg.Connection,
) -> World:
    """Eight synthetic contacts, each standing for one outcome, in two overlapping groups."""
    account = connect_account(api, workspace, worker)
    name = f"pengingat_{uuid4().hex[:8]}"
    scenario.template_status[name] = "APPROVED"
    template = api.call(
        "create_template",
        "owner",
        workspace=workspace,
        json=template_input(account, name=name, components=BODY),
        key=f"t-{uuid4()}",
    ).json()
    api.call(
        "submit_template",
        "owner",
        workspace=workspace,
        path={"id": template["id"]},
        key=f"s-{uuid4()}",
    )
    drain(worker)
    version = api.call(
        "get_template", "owner", workspace=workspace, path={"id": template["id"]}
    ).json()
    assert version["status"] == "APPROVED"
    c = {
        "siti": _contact(admin, workspace, "Siti Sintetis", "+628120000001"),
        "budi": _contact(admin, workspace, "Budi Sintetis", "+628120000002"),
        "ani": _contact(admin, workspace, "Ani Sintetis", "+628120000003"),
        "dedi": _contact(admin, workspace, "Dedi Sintetis", "+628120000004"),
        "eka": _contact(admin, workspace, "Eka Sintetis", None),
        "fajar": _contact(admin, workspace, "Fajar Sintetis", "+628120000006", archived=True),
        "gita": _contact(admin, workspace, "Gita Sintetis", "+628120000007"),
        "hana": _contact(admin, workspace, "Hana Sintetis", "+628120000008", jam=None),
    }
    _consent(admin, workspace, c["siti"], "APPOINTMENT", "GRANTED")
    _consent(admin, workspace, c["budi"], "ALL", "GRANTED")
    _consent(admin, workspace, c["dedi"], "APPOINTMENT", "GRANTED")
    _consent(admin, workspace, c["dedi"], "ALL", "REVOKED")
    for key in ("eka", "fajar", "hana"):
        _consent(admin, workspace, c[key], "APPOINTMENT", "GRANTED")
    _consent(admin, workspace, c["gita"], "CONSENTED_MARKETING", "GRANTED")
    groups = [
        _group(admin, workspace, f"Semua {uuid4().hex[:6]}", list(c.values())),
        _group(admin, workspace, f"Langganan {uuid4().hex[:6]}", [c["siti"], c["budi"]]),
    ]
    return World(workspace, account, template["id"], version["version_id"], groups, c)


def draft(world: World, **changes: Any) -> dict[str, Any]:
    return {
        "name": "Pengingat janji Desember",
        "account_id": world.account,
        "template_version_id": world.version,
        "purpose": "APPOINTMENT",
        "group_ids": world.groups,
        "variable_mapping": MAPPING,
        "budget_minor": 0,
        "currency": "IDR",
        **changes,
    }


def create(api: Api, world: World, role: str = "operator", **changes: Any) -> Any:
    response = api.call(
        "create_campaign",
        role,
        workspace=world.workspace,
        json=draft(world, **changes),
        key=f"c-{uuid4()}",
    )
    assert response.status_code == 201, response.text
    return response.json()


def validate(api: Api, world: World, campaign: dict[str, Any], role: str = "operator") -> Any:
    return api.call(
        "validate_campaign",
        role,
        workspace=world.workspace,
        path={"id": campaign["id"]},
        json={"revision": campaign["revision"]},
        key=f"v-{uuid4()}",
    )


def confirm(
    api: Api,
    world: World,
    campaign_id: str,
    preview: dict[str, Any],
    *,
    role: str = "admin",
    budget: int | None = None,
    revision: int | None = None,
) -> Any:
    return api.call(
        "confirm_campaign",
        role,
        workspace=world.workspace,
        path={"id": campaign_id},
        json={
            "revision": revision if revision is not None else preview["revision"],
            "preview_hash": preview["preview_hash"],
            "quote_id": preview["quote"]["quote_id"],
            "approved_budget_minor": (
                budget if budget is not None else preview["quote"]["estimated_minor"]
            ),
        },
        key=f"k-{uuid4()}",
    )
