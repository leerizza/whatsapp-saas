"""Runs against a disposable database on the local Supabase server (make test-integration).

The database is dropped and recreated for every run; the development database is untouched.
A missing server or variable is an error, never a skip: a skipped isolation test must not
look like a pass.
"""

import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import psycopg
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import make_url

from app.core.config import Settings
from app.core.security import JwksCache, Principal, TokenVerifier
from app.db.session import Database, build_engine
from app.main import create_app
from app.repositories.workspaces import SqlUnitOfWork
from app.schemas.workspaces import WorkspaceInput
from app.services.workspaces import WorkspaceService
from scripts.bootstrap_roles import bootstrap
from tests.conftest import AUDIENCE, ISSUER, SigningKey
from tests.unit.contract import assert_matches, operations
from tests.unit.test_settings import BASE

BACKEND = Path(__file__).parents[2]
TEST_DATABASE = "whatsapp_saas_test"
ROLES = ("OWNER", "ADMIN", "OPERATOR", "VIEWER")
WORKSPACE = {"name": "Toko Matriks", "category": "retail", "timezone": "Asia/Jakarta"}
SUPPRESSION_KEY = b"test-suppression-key-0123456789abcdef"


def required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise RuntimeError(f"{name} is required. Run `make up`, then `make test-integration`.")
    return value


def for_test_database(url: str) -> str:
    return make_url(url).set(database=TEST_DATABASE).render_as_string(hide_password=False)


@dataclass(frozen=True)
class Urls:
    admin: str
    migrator: str
    api: str


def alembic(urls: Urls, *arguments: str) -> None:
    result = subprocess.run(  # noqa: S603 - fixed command
        [sys.executable, "-m", "alembic", *arguments],
        cwd=BACKEND,
        env={**os.environ, "MIGRATION_DATABASE_URL": urls.migrator},
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.fixture(scope="session")
def urls() -> Iterator[Urls]:
    server = required("ADMIN_DATABASE_URL")
    result = Urls(
        admin=for_test_database(server),
        migrator=for_test_database(required("MIGRATION_DATABASE_URL")),
        api=for_test_database(required("DATABASE_URL")),
    )
    drop = f"DROP DATABASE IF EXISTS {TEST_DATABASE} WITH (FORCE)"
    with psycopg.connect(server, autocommit=True) as connection:
        connection.execute(drop.encode())
        connection.execute(f"CREATE DATABASE {TEST_DATABASE}".encode())
    bootstrap(result.admin, required("APP_MIGRATOR_DB_PASSWORD"), required("APP_API_DB_PASSWORD"))
    alembic(result, "upgrade", "head")
    yield result
    with psycopg.connect(server, autocommit=True) as connection:
        connection.execute(drop.encode())


@pytest.fixture
def admin(urls: Urls) -> Iterator[psycopg.Connection]:
    with psycopg.connect(urls.admin, autocommit=True) as connection:
        yield connection


@pytest.fixture
def database(urls: Urls) -> Iterator[Database]:
    instance = Database(build_engine(urls.api))
    yield instance
    instance.dispose()


@pytest.fixture
def service(database: Database) -> WorkspaceService:
    return WorkspaceService(SqlUnitOfWork(database))


def person(name: str) -> Principal:
    user_id = uuid4()
    return Principal(user_id, f"{name}-{user_id.hex[:8]}@example.com")


@dataclass(frozen=True)
class World:
    """Two unrelated tenants, each with its owner."""

    ani: Principal
    ani_tenant: UUID
    budi: Principal
    budi_tenant: UUID


@pytest.fixture
def world(service: WorkspaceService) -> World:
    ani, budi = person("ani"), person("budi")
    data = WorkspaceInput(name="Toko", category="retail", timezone="Asia/Jakarta")
    return World(
        ani=ani,
        ani_tenant=service.create_workspace(ani, data).id,
        budi=budi,
        budi_tenant=service.create_workspace(budi, data).id,
    )


class Api:
    """Calls the API as named people, each with a token from the local test key."""

    def __init__(self, client: TestClient, key: SigningKey) -> None:
        self.client = client
        self.key = key
        self.users: dict[str, tuple[str, str]] = {}

    def user(self, name: str) -> tuple[str, str]:
        user_id = uuid4()
        return self.users.setdefault(name, (str(user_id), f"{name}-{user_id.hex[:8]}@example.com"))

    def email(self, name: str) -> str:
        return self.user(name)[1]

    def call(
        self,
        operation_id: str,
        name: str,
        *,
        path: dict[str, Any] | None = None,
        key: str | None = None,
        json: Any = None,
        workspace: str | None = None,
        params: dict[str, Any] | None = None,
        extra: dict[str, str] | None = None,
        files: dict[str, tuple[str, bytes, str]] | None = None,
    ) -> httpx.Response:
        method, template, _ = operations()[operation_id]
        path = path or {}
        user_id, email = self.user(name)
        headers = {"Authorization": f"Bearer {self.key.token(user_id, email)}"}
        if "/workspaces/{id}" in template:
            headers["X-Workspace-ID"] = str(path["id"])
        elif workspace is not None:
            headers["X-Workspace-ID"] = workspace
        if key:
            headers["Idempotency-Key"] = key
        headers |= extra or {}
        response: httpx.Response = self.client.request(
            method,
            template.format(**path),
            headers=headers,
            json=json,
            params=params,
            files=files,
        )
        assert_matches(operation_id, response)
        return response

    def join(self, workspace_id: str, name: str, role: str) -> None:
        """The owner invites; the person signs in and accepts, as in the app."""
        invite = {"email": self.email(name), "role": role}
        response = self.call(
            "invite_member", "owner", path={"id": workspace_id}, json=invite, key=f"join-{name}"
        )
        assert response.status_code == 201, response.text
        assert self.call("get_me", name).status_code == 200
        mine = self.call("list_my_invitations", name).json()["items"]
        assert len(mine) == 1
        response = self.call("accept_invitation", name, path={"id": mine[0]["id"]})
        assert response.status_code == 200, response.text


@pytest.fixture
def api(urls: Urls, signing_key: SigningKey) -> Iterator[Api]:
    with serve(urls, signing_key) as instance:
        yield instance


@contextmanager
def serve(urls: Urls, signing_key: SigningKey, **settings: Any) -> Iterator[Api]:
    """The real app on the disposable database, trusting the local test key."""
    app = create_app(
        Settings.model_validate(
            {
                **BASE,
                "suppression_hash_key": SUPPRESSION_KEY.decode(),
                "supabase_url": os.environ.get("SUPABASE_URL"),
                "supabase_service_role_key": os.environ.get("SUPABASE_SERVICE_ROLE_KEY"),
                **settings,
                "database_url": urls.api,
            }
        )
    )
    jwks = httpx.Client(
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, json={"keys": [signing_key.jwk()]})
        )
    )
    app.state.verifier = TokenVerifier(JwksCache("http://jwks.test", jwks), ISSUER, AUDIENCE)
    with TestClient(app, raise_server_exceptions=False) as client:
        yield Api(client, signing_key)


@pytest.fixture
def workspace(api: Api) -> str:
    assert api.call("get_me", "owner").status_code == 200
    response = api.call("create_workspace", "owner", json=WORKSPACE)
    assert response.status_code == 201, response.text
    workspace_id: str = response.json()["id"]
    for role in ROLES[1:]:
        api.join(workspace_id, role.lower(), role)
    api.join(workspace_id, "target", "VIEWER")
    return workspace_id
