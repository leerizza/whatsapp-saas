"""Runs against a disposable database on the local Supabase server (make test-integration).

The database is dropped and recreated for every run; the development database is untouched.
A missing server or variable is an error, never a skip: a skipped isolation test must not
look like a pass.
"""

import os
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from sqlalchemy import make_url

from app.core.security import Principal
from app.db.session import Database, build_engine
from app.repositories.workspaces import SqlUnitOfWork
from app.schemas.workspaces import WorkspaceInput
from app.services.workspaces import WorkspaceService
from scripts.bootstrap_roles import bootstrap

BACKEND = Path(__file__).parents[2]
TEST_DATABASE = "whatsapp_saas_test"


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
