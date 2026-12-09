from alembic import op


revision = "012_tenant_closure_request"
down_revision = "011_tenant_data_export"


def upgrade():
    op.execute("""CREATE TABLE tenant_closure_requests (
        id text PRIMARY KEY,
        tenant_id text NOT NULL REFERENCES tenants,
        requested_by text NOT NULL REFERENCES users,
        state text NOT NULL DEFAULT 'requested' CHECK(state IN ('requested','approved','rejected')),
        admin_note text NOT NULL DEFAULT '',
        created_at timestamptz NOT NULL DEFAULT now(),
        resolved_at timestamptz,
        resolved_by text REFERENCES users
    )""")
    op.execute("CREATE INDEX tenant_closure_requests_state ON tenant_closure_requests(state,created_at DESC)")
    op.execute("ALTER TABLE tenant_closure_requests ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_closure_requests_scope ON tenant_closure_requests
        USING (tenant_id = NULLIF(current_setting('app.tenant', true), '')
               OR current_setting('app.platform', true) = 'true')
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant', true), '')
                    OR current_setting('app.platform', true) = 'true')""")
    op.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON tenant_closure_requests TO agentlaw")


def downgrade():
    op.execute("DROP TABLE IF EXISTS tenant_closure_requests")
