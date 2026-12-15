"""Workspaces, members, invitations, audit and idempotency with forced RLS

Revision ID: 0001
Revises:
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TABLES = (
    "profiles",
    "tenants",
    "tenant_members",
    "workspace_invitations",
    "audit_logs",
    "idempotency_keys",
)

CONTEXT_FUNCTIONS = (
    """
    CREATE FUNCTION app.current_user_id() RETURNS uuid LANGUAGE sql STABLE SET search_path = ''
    AS $$ SELECT nullif(current_setting('app.user_id', true), '')::uuid $$
    """,
    """
    CREATE FUNCTION app.current_tenant_id() RETURNS uuid LANGUAGE sql STABLE SET search_path = ''
    AS $$ SELECT nullif(current_setting('app.tenant_id', true), '')::uuid $$
    """,
    """
    CREATE FUNCTION app.current_email() RETURNS text LANGUAGE sql STABLE SET search_path = ''
    AS $$ SELECT nullif(current_setting('app.user_email', true), '') $$
    """,
)

CREATE_TABLES = (
    """
    CREATE TABLE app.profiles (
        user_id uuid PRIMARY KEY,
        email text NOT NULL CHECK (email = lower(email)),
        display_name text CHECK (char_length(display_name) <= 120),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE app.tenants (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 120),
        category text NOT NULL CHECK (char_length(category) BETWEEN 1 AND 80),
        timezone text NOT NULL,
        status text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'SUSPENDED')),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE app.tenant_members (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        user_id uuid NOT NULL REFERENCES app.profiles (user_id),
        role text NOT NULL CHECK (role IN ('OWNER', 'ADMIN', 'OPERATOR', 'VIEWER')),
        status text NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE', 'REVOKED')),
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, user_id)
    )
    """,
    "CREATE INDEX tenant_members_user_idx ON app.tenant_members (user_id, status)",
    "CREATE INDEX tenant_members_page_idx ON app.tenant_members (tenant_id, created_at, id)",
    """
    CREATE TABLE app.workspace_invitations (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        email text NOT NULL CHECK (email = lower(email)),
        role text NOT NULL CHECK (role IN ('ADMIN', 'OPERATOR', 'VIEWER')),
        status text NOT NULL DEFAULT 'PENDING'
            CHECK (status IN ('PENDING', 'ACCEPTED', 'CANCELLED', 'EXPIRED')),
        invited_by uuid NOT NULL REFERENCES app.profiles (user_id),
        expires_at timestamptz NOT NULL,
        accepted_by uuid REFERENCES app.profiles (user_id),
        accepted_at timestamptz,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        CHECK ((status = 'ACCEPTED') = (accepted_by IS NOT NULL AND accepted_at IS NOT NULL))
    )
    """,
    """
    CREATE UNIQUE INDEX workspace_invitations_pending_idx
        ON app.workspace_invitations (tenant_id, email) WHERE status = 'PENDING'
    """,
    """
    CREATE INDEX workspace_invitations_email_idx
        ON app.workspace_invitations (email) WHERE status = 'PENDING'
    """,
    """
    CREATE TABLE app.audit_logs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        actor_user_id uuid,
        action text NOT NULL,
        resource_type text NOT NULL,
        resource_id uuid,
        correlation_id text,
        redacted_metadata jsonb NOT NULL DEFAULT '{}',
        occurred_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id)
    )
    """,
    "CREATE INDEX audit_logs_page_idx ON app.audit_logs (tenant_id, occurred_at, id)",
    """
    CREATE TABLE app.idempotency_keys (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        tenant_id uuid NOT NULL REFERENCES app.tenants (id),
        actor_user_id uuid NOT NULL,
        operation text NOT NULL,
        key text NOT NULL CHECK (char_length(key) BETWEEN 8 AND 128),
        request_hash text NOT NULL,
        response jsonb,
        expires_at timestamptz NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, id),
        UNIQUE (tenant_id, actor_user_id, operation, key)
    )
    """,
    "CREATE INDEX idempotency_keys_expiry_idx ON app.idempotency_keys (expires_at)",
)

# Guards against any code path, including direct SQL, removing the last active owner.
# Locking the tenant row makes simultaneous changes wait for each other.
LAST_OWNER_GUARD = (
    """
    CREATE FUNCTION app.keep_last_owner() RETURNS trigger LANGUAGE plpgsql SET search_path = ''
    AS $$
    BEGIN
        IF OLD.role = 'OWNER' AND OLD.status = 'ACTIVE'
            AND (TG_OP = 'DELETE' OR NEW.role <> 'OWNER' OR NEW.status <> 'ACTIVE') THEN
            PERFORM 1 FROM app.tenants t WHERE t.id = OLD.tenant_id FOR UPDATE;
            IF NOT EXISTS (
                SELECT 1 FROM app.tenant_members m
                WHERE m.tenant_id = OLD.tenant_id AND m.id <> OLD.id
                    AND m.role = 'OWNER' AND m.status = 'ACTIVE'
            ) THEN
                RAISE EXCEPTION 'workspace must keep an active owner' USING ERRCODE = 'AP001';
            END IF;
        END IF;
        IF TG_OP = 'DELETE' THEN
            RETURN OLD;
        END IF;
        RETURN NEW;
    END $$
    """,
    """
    CREATE TRIGGER keep_last_owner BEFORE UPDATE OR DELETE ON app.tenant_members
        FOR EACH ROW EXECUTE FUNCTION app.keep_last_owner()
    """,
)

# app_bootstrap has no login. It only lends these rights to the three functions below.
BOOTSTRAP_ACCESS = (
    "GRANT SELECT, INSERT ON app.tenants TO app_bootstrap",
    "GRANT SELECT, INSERT, UPDATE (role, status, updated_at) ON app.tenant_members"
    " TO app_bootstrap",
    "GRANT SELECT, UPDATE (status, accepted_by, accepted_at, updated_at)"
    " ON app.workspace_invitations TO app_bootstrap",
    "GRANT INSERT ON app.audit_logs TO app_bootstrap",
    "CREATE POLICY bootstrap_all ON app.tenants TO app_bootstrap USING (true) WITH CHECK (true)",
    "CREATE POLICY bootstrap_all ON app.tenant_members TO app_bootstrap"
    " USING (true) WITH CHECK (true)",
    "CREATE POLICY bootstrap_all ON app.workspace_invitations TO app_bootstrap"
    " USING (true) WITH CHECK (true)",
    "CREATE POLICY bootstrap_insert ON app.audit_logs FOR INSERT TO app_bootstrap"
    " WITH CHECK (true)",
)

BOOTSTRAP_FUNCTIONS = (
    # The caller's role, looked up without triggering the membership policy recursively.
    """
    CREATE FUNCTION app.member_role(p_tenant uuid) RETURNS text
    LANGUAGE sql STABLE SECURITY DEFINER SET search_path = ''
    AS $$
        SELECT m.role FROM app.tenant_members m
        WHERE m.tenant_id = p_tenant AND m.user_id = app.current_user_id()
            AND m.status = 'ACTIVE'
    $$
    """,
    """
    CREATE FUNCTION app.create_workspace(p_name text, p_category text, p_timezone text)
    RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
    AS $$
    DECLARE
        v_user uuid := app.current_user_id();
        v_tenant uuid := gen_random_uuid();
    BEGIN
        IF v_user IS NULL THEN
            RAISE EXCEPTION 'user context is required' USING ERRCODE = 'insufficient_privilege';
        END IF;
        INSERT INTO app.tenants (id, name, category, timezone)
            VALUES (v_tenant, p_name, p_category, p_timezone);
        INSERT INTO app.tenant_members (tenant_id, user_id, role)
            VALUES (v_tenant, v_user, 'OWNER');
        INSERT INTO app.audit_logs
            (tenant_id, actor_user_id, action, resource_type, resource_id, correlation_id)
            VALUES (v_tenant, v_user, 'workspace.created', 'workspace', v_tenant,
                current_setting('app.correlation_id', true));
        RETURN v_tenant;
    END $$
    """,
    # Returns NULL for anything the caller may not accept, so causes cannot be told apart.
    # An already active member keeps their current role.
    """
    CREATE FUNCTION app.accept_invitation(p_invitation uuid) RETURNS uuid
    LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
    AS $$
    DECLARE
        v_user uuid := app.current_user_id();
        v_invitation record;
    BEGIN
        IF v_user IS NULL THEN
            RETURN NULL;
        END IF;
        SELECT * INTO v_invitation FROM app.workspace_invitations i
            WHERE i.id = p_invitation AND i.email = app.current_email()
                AND i.status = 'PENDING' AND i.expires_at > now()
            FOR UPDATE;
        IF NOT FOUND THEN
            RETURN NULL;
        END IF;
        INSERT INTO app.tenant_members AS m (tenant_id, user_id, role)
            VALUES (v_invitation.tenant_id, v_user, v_invitation.role)
            ON CONFLICT (tenant_id, user_id) DO UPDATE
                SET role = excluded.role, status = 'ACTIVE', updated_at = now()
                WHERE m.status <> 'ACTIVE';
        UPDATE app.workspace_invitations
            SET status = 'ACCEPTED', accepted_by = v_user, accepted_at = now(),
                updated_at = now()
            WHERE id = p_invitation;
        INSERT INTO app.audit_logs
            (tenant_id, actor_user_id, action, resource_type, resource_id, correlation_id)
            VALUES (v_invitation.tenant_id, v_user, 'invitation.accepted', 'invitation',
                p_invitation, current_setting('app.correlation_id', true));
        RETURN v_invitation.tenant_id;
    END $$
    """,
)

# Unset context makes every comparison NULL, which denies access.
API_ACCESS = (
    "GRANT SELECT, INSERT (user_id, email), UPDATE (email, display_name, updated_at)"
    " ON app.profiles TO app_api",
    "GRANT SELECT, UPDATE (name, category, timezone, updated_at) ON app.tenants TO app_api",
    "GRANT SELECT, UPDATE (role, status, updated_at) ON app.tenant_members TO app_api",
    "GRANT SELECT, INSERT, UPDATE (status, updated_at) ON app.workspace_invitations TO app_api",
    "GRANT INSERT ON app.audit_logs TO app_api",
    "GRANT SELECT, INSERT, UPDATE (response, updated_at), DELETE ON app.idempotency_keys"
    " TO app_api",
    """
    CREATE POLICY read_self_or_colleague ON app.profiles FOR SELECT TO app_api USING (
        user_id = app.current_user_id()
        OR EXISTS (
            SELECT 1 FROM app.tenant_members m
            WHERE m.user_id = profiles.user_id AND m.tenant_id = app.current_tenant_id()
        )
    )
    """,
    """
    CREATE POLICY insert_self ON app.profiles FOR INSERT TO app_api
        WITH CHECK (user_id = app.current_user_id() AND email = app.current_email())
    """,
    """
    CREATE POLICY update_self ON app.profiles FOR UPDATE TO app_api
        USING (user_id = app.current_user_id())
        WITH CHECK (user_id = app.current_user_id() AND email = app.current_email())
    """,
    """
    CREATE POLICY read_member_or_invited ON app.tenants FOR SELECT TO app_api USING (
        app.member_role(id) IS NOT NULL
        OR EXISTS (
            SELECT 1 FROM app.workspace_invitations i
            WHERE i.tenant_id = tenants.id AND i.email = app.current_email()
                AND i.status = 'PENDING' AND i.expires_at > now()
        )
    )
    """,
    """
    CREATE POLICY update_owner ON app.tenants FOR UPDATE TO app_api
        USING (id = app.current_tenant_id() AND app.member_role(id) = 'OWNER')
        WITH CHECK (id = app.current_tenant_id() AND app.member_role(id) = 'OWNER')
    """,
    """
    CREATE POLICY read_self_or_workspace ON app.tenant_members FOR SELECT TO app_api USING (
        user_id = app.current_user_id()
        OR (tenant_id = app.current_tenant_id() AND app.member_role(tenant_id) IS NOT NULL)
    )
    """,
    """
    CREATE POLICY update_owner ON app.tenant_members FOR UPDATE TO app_api
        USING (tenant_id = app.current_tenant_id() AND app.member_role(tenant_id) = 'OWNER')
        WITH CHECK (tenant_id = app.current_tenant_id() AND app.member_role(tenant_id) = 'OWNER')
    """,
    """
    CREATE POLICY manage_owner ON app.workspace_invitations TO app_api
        USING (tenant_id = app.current_tenant_id() AND app.member_role(tenant_id) = 'OWNER')
        WITH CHECK (tenant_id = app.current_tenant_id() AND app.member_role(tenant_id) = 'OWNER')
    """,
    """
    CREATE POLICY read_invitee ON app.workspace_invitations FOR SELECT TO app_api USING (
        email = app.current_email() AND status = 'PENDING' AND expires_at > now()
    )
    """,
    """
    CREATE POLICY insert_member ON app.audit_logs FOR INSERT TO app_api WITH CHECK (
        tenant_id = app.current_tenant_id() AND actor_user_id = app.current_user_id()
        AND app.member_role(tenant_id) IS NOT NULL
    )
    """,
    """
    CREATE POLICY own_keys ON app.idempotency_keys TO app_api
        USING (tenant_id = app.current_tenant_id() AND actor_user_id = app.current_user_id()
            AND app.member_role(tenant_id) IS NOT NULL)
        WITH CHECK (tenant_id = app.current_tenant_id() AND actor_user_id = app.current_user_id()
            AND app.member_role(tenant_id) IS NOT NULL)
    """,
)

CONTEXT_SIGNATURES = ("current_user_id()", "current_tenant_id()", "current_email()")
BOOTSTRAP_SIGNATURES = (
    "member_role(uuid)",
    "create_workspace(text, text, text)",
    "accept_invitation(uuid)",
)


def _run(*statements: str) -> None:
    for statement in statements:
        op.execute(statement)


def upgrade() -> None:
    _run(*CONTEXT_FUNCTIONS)
    for signature in CONTEXT_SIGNATURES:
        _run(
            f"REVOKE ALL ON FUNCTION app.{signature} FROM PUBLIC",
            f"GRANT EXECUTE ON FUNCTION app.{signature} TO app_api, app_bootstrap",
        )
    _run(*CREATE_TABLES)
    for table in TABLES:
        _run(
            f"ALTER TABLE app.{table} ENABLE ROW LEVEL SECURITY",
            f"ALTER TABLE app.{table} FORCE ROW LEVEL SECURITY",
        )
    _run(*LAST_OWNER_GUARD)
    _run(*BOOTSTRAP_ACCESS)

    # Functions run with their owner's rights, so app_bootstrap must create them itself.
    # Its permission to create objects lasts only for these statements.
    _run("GRANT CREATE ON SCHEMA app TO app_bootstrap", "SET ROLE app_bootstrap")
    _run(*BOOTSTRAP_FUNCTIONS)
    for signature in BOOTSTRAP_SIGNATURES:
        _run(
            f"REVOKE ALL ON FUNCTION app.{signature} FROM PUBLIC",
            f"GRANT EXECUTE ON FUNCTION app.{signature} TO app_api",
        )
    _run("SET ROLE app_owner", "REVOKE CREATE ON SCHEMA app FROM app_bootstrap")
    _run(*API_ACCESS)


def downgrade() -> None:
    # These policies read other tables, so they must go before those tables.
    _run(
        "DROP POLICY read_member_or_invited ON app.tenants",
        "DROP POLICY read_self_or_colleague ON app.profiles",
    )
    for table in reversed(TABLES):
        _run(f"DROP TABLE app.{table}")
    _run("DROP FUNCTION app.keep_last_owner()", "SET ROLE app_bootstrap")
    for signature in reversed(BOOTSTRAP_SIGNATURES):
        _run(f"DROP FUNCTION app.{signature}")
    _run("SET ROLE app_owner")
    for signature in reversed(CONTEXT_SIGNATURES):
        _run(f"DROP FUNCTION app.{signature}")
