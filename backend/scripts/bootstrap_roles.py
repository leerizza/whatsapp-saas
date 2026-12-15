"""Creates the database roles and the private schema (decision D2). Safe to run again.

Roles are server-wide and need passwords, so they are kept out of migrations.
Needs ADMIN_DATABASE_URL, APP_MIGRATOR_DB_PASSWORD and APP_API_DB_PASSWORD.
"""

import os

import psycopg
from psycopg import sql

ATTRIBUTES = sql.SQL("NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOINHERIT")


def bootstrap(admin_url: str, migrator_password: str, api_password: str) -> None:
    logins = {"app_migrator": migrator_password, "app_api": api_password}
    with psycopg.connect(admin_url) as connection:
        for name in ("app_owner", "app_bootstrap", "app_migrator", "app_api"):
            exists = connection.execute(
                "SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)
            ).fetchone()
            if exists is None:
                connection.execute(
                    sql.SQL("CREATE ROLE {} {}").format(sql.Identifier(name), ATTRIBUTES)
                )
            if name in logins:
                connection.execute(
                    sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(
                        sql.Identifier(name), sql.Literal(logins[name])
                    )
                )
        unsafe = connection.execute(
            "SELECT rolname FROM pg_roles WHERE (rolsuper OR rolbypassrls)"
            " AND rolname IN ('app_owner', 'app_bootstrap', 'app_migrator', 'app_api')"
        ).fetchall()
        if unsafe:
            raise RuntimeError(f"roles must not bypass RLS: {unsafe}")

        # The migrator can act as these roles but does not inherit their rights.
        connection.execute(
            "GRANT app_owner, app_bootstrap TO app_migrator WITH INHERIT FALSE, SET TRUE"
        )
        # Creating a schema for another role requires being able to act as it.
        connection.execute("GRANT app_owner TO CURRENT_USER WITH SET TRUE")
        connection.execute("CREATE SCHEMA IF NOT EXISTS app AUTHORIZATION app_owner")
        connection.execute("SET ROLE app_owner")
        connection.execute("REVOKE ALL ON SCHEMA app FROM PUBLIC")
        connection.execute("GRANT USAGE ON SCHEMA app TO app_api, app_bootstrap")
        connection.execute("ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC")
        connection.execute("RESET ROLE")


if __name__ == "__main__":
    bootstrap(
        os.environ["ADMIN_DATABASE_URL"],
        os.environ["APP_MIGRATOR_DB_PASSWORD"],
        os.environ["APP_API_DB_PASSWORD"],
    )
    print("Database roles and schema are ready.")
