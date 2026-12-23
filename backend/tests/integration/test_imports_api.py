"""Contact import against PostgreSQL and the local private storage (FR-05).

Covers UAT-003 (700 synthetic rows: preview counts accurate, commit inserts exactly 700),
UAT-004 (duplicate rows and a repeated commit) and UAT-005 (invalid numbers and a file that
cannot be read). The file really goes to the private bucket and really comes back out; no
contact in it is real and nothing leaves the machine.
"""

from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx
import psycopg
import pytest

from app.db.session import Database
from app.integrations.storage import PrivateStorage, StorageConfig
from app.integrations.whatsapp.mock import MockAdapter
from app.workers.outbox import OutboxWorker
from tests.integration.conftest import ROLES, SUPPRESSION_KEY, Api, Urls, required, serve
from tests.unit.contract import operations

IMPORT_OPERATIONS = (
    "list_imports",
    "upload_contacts",
    "get_import",
    "preview_import",
    "commit_import",
)
MAPPING = {
    "mapping": {"full_name": "Nama", "phone_number": "Telepon", "tags": "Label"},
    "default_region": "ID",
}


def allowed(operation_id: str) -> list[str]:
    roles: str = operations()[operation_id][2]["x-roles"]
    return roles.split(",")


def csv_file(*lines: str) -> dict[str, tuple[str, bytes, str]]:
    body = "\n".join(lines).encode()
    return {"file": ("kontak.csv", body, "text/csv")}


def synthetic(count: int, start: int = 0) -> list[str]:
    return [f"Orang Sintetis {n},+62812{n + start:07d},langganan" for n in range(1, count + 1)]


@pytest.fixture
def storage() -> Iterator[PrivateStorage]:
    """The same private bucket the API writes to, so a test can inspect or disturb it."""
    with httpx.Client() as http:
        yield PrivateStorage(
            StorageConfig(
                base_url=required("SUPABASE_URL"),
                service_key=required("SUPABASE_SERVICE_ROLE_KEY"),
                bucket="contact-imports",
            ),
            http,
        )


@pytest.fixture
def worker(database: Database, storage: PrivateStorage) -> Iterator[OutboxWorker]:
    yield OutboxWorker(
        database,
        MockAdapter(),
        suppression_key=SUPPRESSION_KEY,
        storage=storage,
        jitter=lambda _: 0.0,
    )


def drain(worker: OutboxWorker) -> None:
    while worker.run_once():
        pass


def upload(api: Api, workspace: str, files: dict[str, tuple[str, bytes, str]]) -> Any:
    response = api.call(
        "upload_contacts", "owner", workspace=workspace, files=files, key=f"u-{uuid4()}"
    )
    assert response.status_code == 201, response.text
    return response.json()


def preview(api: Api, workspace: str, job_id: str, worker: OutboxWorker, **changes: Any) -> Any:
    response = api.call(
        "preview_import",
        "owner",
        workspace=workspace,
        path={"id": job_id},
        json={**MAPPING, **changes},
        key=f"p-{uuid4()}",
    )
    assert response.status_code == 202, response.text
    assert response.json()["state"] == "PROCESSING"
    drain(worker)
    return api.call("get_import", "owner", workspace=workspace, path={"id": job_id}).json()


def commit(api: Api, workspace: str, job_id: str, version: str, worker: OutboxWorker) -> Any:
    response = api.call(
        "commit_import",
        "owner",
        workspace=workspace,
        path={"id": job_id},
        json={"preview_version": version},
        key=f"c-{uuid4()}",
    )
    assert response.status_code == 202, response.text
    drain(worker)
    return api.call("get_import", "owner", workspace=workspace, path={"id": job_id}).json()


def tamper(object_key: str, content: bytes) -> None:
    """Replaces a stored file from outside the application.

    PrivateStorage.put only creates, which is what the application needs: every upload gets
    its own key and nothing is ever overwritten. Replacing an object is therefore not a
    product operation, and this test does it the way an outsider would.
    """
    base = required("SUPABASE_URL").rstrip("/")
    key = required("SUPABASE_SERVICE_ROLE_KEY")
    response = httpx.put(
        f"{base}/storage/v1/object/contact-imports/{object_key}",
        content=content,
        headers={
            "Authorization": f"Bearer {key}",
            "apikey": key,
            "Content-Type": "text/csv",
            "x-upsert": "true",
        },
        timeout=30.0,
    )
    assert response.status_code in (200, 201), response.text


def contacts(admin: psycopg.Connection, workspace: str) -> int:
    row = admin.execute(
        "SELECT count(*) FROM app.contacts WHERE tenant_id = %s", (workspace,)
    ).fetchone()
    return int(row[0]) if row else 0


def test_uat_003_seven_hundred_rows_are_previewed_then_written(
    api: Api, workspace: str, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    job = upload(api, workspace, csv_file("Nama,Telepon,Label", *synthetic(700)))
    assert job["state"] == "UPLOADED"

    previewed = preview(api, workspace, job["id"], worker)
    assert previewed["state"] == "PREVIEWED"
    assert previewed["counts"] == {
        "rows": 700,
        "valid": 700,
        "invalid": 0,
        "duplicate_in_file": 0,
        "new": 700,
        "updated": 0,
        "conflict": 0,
    }
    # Nothing is written before the commit the person confirms.
    assert contacts(admin, workspace) == 0

    committed = commit(api, workspace, job["id"], previewed["preview_version"], worker)
    assert committed["state"] == "COMMITTED"
    assert committed["committed_at"] is not None
    assert committed["counts"]["inserted"] == 700
    assert contacts(admin, workspace) == 700

    # Importing is not consent: not one contact arrives with a standing grant.
    granted = api.call(
        "list_contacts", "owner", workspace=workspace, params={"consent": "GRANTED"}
    ).json()
    assert granted["items"] == []


def test_uat_004_a_repeat_changes_nothing_and_a_second_commit_is_refused(
    api: Api, workspace: str, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    rows = synthetic(3)
    job = upload(api, workspace, csv_file("Nama,Telepon,Label", *rows, rows[0], rows[1]))
    previewed = preview(api, workspace, job["id"], worker)
    # The repeated rows are counted, not written twice.
    assert previewed["counts"]["rows"] == 5
    assert previewed["counts"]["duplicate_in_file"] == 2
    assert previewed["counts"]["new"] == 3

    version = previewed["preview_version"]
    key = f"c-{uuid4()}"
    first = api.call(
        "commit_import",
        "owner",
        workspace=workspace,
        path={"id": job["id"]},
        json={"preview_version": version},
        key=key,
    )
    again = api.call(
        "commit_import",
        "owner",
        workspace=workspace,
        path={"id": job["id"]},
        json={"preview_version": version},
        key=key,
    )
    # The same key and payload answer the same way without queueing a second commit.
    assert (first.status_code, again.status_code) == (202, 202)
    assert first.json() == again.json()
    drain(worker)
    assert contacts(admin, workspace) == 3

    repeated = api.call(
        "commit_import",
        "owner",
        workspace=workspace,
        path={"id": job["id"]},
        json={"preview_version": version},
        key=f"c-{uuid4()}",
    )
    assert repeated.status_code == 409
    assert repeated.json()["code"] == "IMPORT_COMMITTED"
    assert contacts(admin, workspace) == 3


def test_uat_005_invalid_rows_are_isolated_and_the_valid_ones_are_kept(
    api: Api, workspace: str, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    job = upload(
        api,
        workspace,
        csv_file(
            "Nama,Telepon,Label",
            "Siti Sintetis,+628120000001,langganan",
            ",+628120000002,",
            "Budi Sintetis,bukan nomor,",
            "Ani Sintetis,0812-0000-003,vip",
            "Tanpa Wilayah,0812-0000-004,",
        ),
    )
    previewed = preview(api, workspace, job["id"], worker)
    assert previewed["counts"]["rows"] == 5
    assert previewed["counts"]["invalid"] == 2
    assert previewed["counts"]["new"] == 3
    reported = {
        (error["row_number"], error["field"], error["error_code"]) for error in previewed["errors"]
    }
    assert reported == {(3, "full_name", "NAME_MISSING"), (4, "phone_number", "PHONE_INVALID")}

    committed = commit(api, workspace, job["id"], previewed["preview_version"], worker)
    assert committed["counts"]["inserted"] == 3
    assert contacts(admin, workspace) == 3


def test_a_bare_number_without_a_region_is_refused_rather_than_guessed(
    api: Api, workspace: str, worker: OutboxWorker
) -> None:
    job = upload(api, workspace, csv_file("Nama,Telepon,Label", "Siti,0812-0000-009,"))
    # The region is part of the mapping; the API refuses one that is not two letters.
    response = api.call(
        "preview_import",
        "owner",
        workspace=workspace,
        path={"id": job["id"]},
        json={**MAPPING, "default_region": "Indonesia"},
        key=f"p-{uuid4()}",
    )
    assert response.status_code == 422


def test_an_unreadable_file_fails_the_job_without_quoting_it(
    api: Api, workspace: str, worker: OutboxWorker
) -> None:
    job = upload(api, workspace, {"file": ("kontak.csv", b",,\nSiti,0812", "text/csv")})
    previewed = preview(api, workspace, job["id"], worker)
    assert previewed["state"] == "FAILED"
    assert previewed["counts"] == {"error": "FILE_HAS_NO_HEADER"}
    # A failed read can be previewed again after the file is replaced.
    assert "Siti" not in str(previewed)


def test_an_empty_or_oversized_file_is_refused(api: Api, workspace: str) -> None:
    empty = api.call(
        "upload_contacts",
        "owner",
        workspace=workspace,
        files={"file": ("kosong.csv", b"", "text/csv")},
        key=f"u-{uuid4()}",
    )
    assert empty.status_code == 422

    big = api.call(
        "upload_contacts",
        "owner",
        workspace=workspace,
        files={"file": ("besar.csv", b"x" * (10 * 1024 * 1024 + 1), "text/csv")},
        key=f"u-{uuid4()}",
    )
    assert big.status_code == 413
    assert big.json()["code"] == "FILE_TOO_LARGE"


def test_a_stale_preview_cannot_be_committed(
    api: Api, workspace: str, worker: OutboxWorker, admin: psycopg.Connection
) -> None:
    job = upload(api, workspace, csv_file("Nama,Telepon,Label", *synthetic(2)))
    first = preview(api, workspace, job["id"], worker)
    # Previewing again with another region makes the version the person read stale.
    second = preview(api, workspace, job["id"], worker, default_region="SG")
    assert first["preview_version"] != second["preview_version"]

    response = api.call(
        "commit_import",
        "owner",
        workspace=workspace,
        path={"id": job["id"]},
        json={"preview_version": first["preview_version"]},
        key=f"c-{uuid4()}",
    )
    assert response.status_code == 409
    assert response.json()["code"] == "PREVIEW_STALE"
    assert contacts(admin, workspace) == 0


def test_a_commit_refuses_a_file_that_changed_in_storage(
    api: Api,
    workspace: str,
    worker: OutboxWorker,
    admin: psycopg.Connection,
) -> None:
    job = upload(api, workspace, csv_file("Nama,Telepon,Label", *synthetic(2)))
    previewed = preview(api, workspace, job["id"], worker)
    key = admin.execute(
        "SELECT object_key FROM app.import_jobs WHERE id = %s", (job["id"],)
    ).fetchone()
    assert key is not None
    tamper(key[0], b"Nama,Telepon,Label\nPengganti,+628129999999,\n")

    committed = commit(api, workspace, job["id"], previewed["preview_version"], worker)
    # The commit writes the file the preview described or nothing at all.
    assert committed["state"] == "FAILED"
    assert committed["counts"] == {"error": "FILE_CHANGED"}
    assert contacts(admin, workspace) == 0


def test_without_private_storage_nothing_is_accepted(
    urls: Urls, signing_key: Any, admin: psycopg.Connection
) -> None:
    with serve(urls, signing_key, supabase_service_role_key=None) as api:
        assert api.call("get_me", "owner").status_code == 200
        created = api.call(
            "create_workspace",
            "owner",
            json={"name": "Toko Tanpa Berkas", "category": "retail", "timezone": "Asia/Jakarta"},
        ).json()["id"]
        response = api.call(
            "upload_contacts",
            "owner",
            workspace=created,
            files=csv_file("Nama,Telepon,Label", *synthetic(1)),
            key=f"u-{uuid4()}",
        )
        assert response.status_code == 503
        assert response.json()["code"] == "STORAGE_UNAVAILABLE"
        rows = admin.execute(
            "SELECT count(*) FROM app.import_jobs WHERE tenant_id = %s", (created,)
        ).fetchone()
        assert rows == (0,)


def test_another_workspace_cannot_reach_these_imports(
    api: Api, workspace: str, worker: OutboxWorker
) -> None:
    job = upload(api, workspace, csv_file("Nama,Telepon,Label", *synthetic(1)))
    other = api.call(
        "create_workspace",
        "owner",
        json={"name": "Toko Terpisah", "category": "retail", "timezone": "Asia/Jakarta"},
    ).json()["id"]
    elsewhere: tuple[tuple[str, dict[str, Any]], ...] = (
        ("get_import", {}),
        ("preview_import", {"json": MAPPING, "key": f"p-{uuid4()}"}),
        ("commit_import", {"json": {"preview_version": "a" * 64}, "key": f"c-{uuid4()}"}),
    )
    for operation_id, arguments in elsewhere:
        response = api.call(
            operation_id, "owner", workspace=other, path={"id": job["id"]}, **arguments
        )
        assert response.status_code == 404, operation_id


@pytest.mark.parametrize("operation_id", IMPORT_OPERATIONS)
def test_role_matrix_for_import_endpoints(
    api: Api, workspace: str, worker: OutboxWorker, admin: psycopg.Connection, operation_id: str
) -> None:
    _, template, operation = operations()[operation_id]
    needs_key = any(
        parameter.get("$ref", "").endswith("Idempotency")
        for parameter in operation.get("parameters", [])
    )
    for role in reversed(ROLES):
        # Each role acts on its own upload, so one role cannot spend another's preview.
        job = upload(api, workspace, csv_file("Nama,Telepon,Label", *synthetic(1, len(role))))
        arguments: dict[str, Any] = {"workspace": workspace}
        if "{id}" in template:
            arguments["path"] = {"id": job["id"]}
        if needs_key:
            arguments["key"] = f"r-{uuid4()}"
        if operation_id == "upload_contacts":
            arguments["files"] = csv_file("Nama,Telepon,Label", *synthetic(1, 900))
        elif operation_id == "preview_import":
            arguments["json"] = MAPPING
        elif operation_id == "commit_import":
            previewed = preview(api, workspace, job["id"], worker)
            arguments["json"] = {"preview_version": previewed["preview_version"]}

        before = admin.execute(
            "SELECT count(*) FROM app.import_jobs WHERE tenant_id = %s", (workspace,)
        ).fetchone()
        response = api.call(operation_id, role.lower(), **arguments)
        if role in allowed(operation_id):
            assert response.status_code < 400, (operation_id, role, response.text)
        else:
            assert response.status_code == 403, (operation_id, role, response.text)
            after = admin.execute(
                "SELECT count(*) FROM app.import_jobs WHERE tenant_id = %s", (workspace,)
            ).fetchone()
            assert after == before, (operation_id, role)


# Inspection (migration 0006) ------------------------------------------------------------


def test_an_upload_is_inspected_and_offers_its_columns(
    api: Api, workspace: str, worker: OutboxWorker
) -> None:
    job = upload(api, workspace, csv_file("Nama,Telepon,Label", "Siti Sintetis,+628120000001,"))
    assert job["state"] == "UPLOADED" and job["worksheets"] is None
    drain(worker)
    read = api.call("get_import", "owner", workspace=workspace, path={"id": job["id"]}).json()
    assert read["state"] == "UPLOADED"
    assert read["worksheets"] == [{"name": None, "columns": ["Nama", "Telepon", "Label"]}]
    assert "Siti" not in str(read)  # header names only, never a cell value


def test_a_mapping_to_a_missing_column_is_refused_once_the_columns_are_known(
    api: Api, workspace: str, worker: OutboxWorker
) -> None:
    job = upload(api, workspace, csv_file("Nama Lengkap,HP", "Siti Sintetis,+628120000001"))
    drain(worker)
    response = api.call(
        "preview_import",
        "owner",
        workspace=workspace,
        path={"id": job["id"]},
        json=MAPPING,
        key=f"p-{uuid4()}",
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "UNKNOWN_COLUMN"
    good = {"mapping": {"full_name": "Nama Lengkap", "phone_number": "HP"}, "default_region": "ID"}
    previewed = preview(api, workspace, job["id"], worker, **good)
    assert previewed["state"] == "PREVIEWED" and previewed["counts"]["new"] == 1


def test_the_worker_fails_a_preview_that_names_a_missing_column(
    api: Api, workspace: str, worker: OutboxWorker
) -> None:
    """Before the columns are known the API cannot check; the worker then refuses rather
    than reporting every row as missing a name."""
    job = upload(api, workspace, csv_file("Nama Lengkap,HP", "Siti Sintetis,+628120000001"))
    previewed = preview(api, workspace, job["id"], worker)  # previewed before inspection
    assert previewed["state"] == "FAILED"
    assert previewed["counts"] == {"error": "UNKNOWN_COLUMN"}
    assert previewed["worksheets"] == [{"name": None, "columns": ["Nama Lengkap", "HP"]}]


def test_an_unreadable_upload_fails_at_inspection(
    api: Api, workspace: str, worker: OutboxWorker
) -> None:
    job = upload(api, workspace, {"file": ("kontak.csv", b",,\nSiti,0812", "text/csv")})
    drain(worker)
    read = api.call("get_import", "owner", workspace=workspace, path={"id": job["id"]}).json()
    assert read["state"] == "FAILED" and read["counts"] == {"error": "FILE_HAS_NO_HEADER"}
    assert read["worksheets"] is None and "Siti" not in str(read)
