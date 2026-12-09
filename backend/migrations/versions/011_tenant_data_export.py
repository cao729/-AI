from alembic import op


revision = "011_tenant_data_export"
down_revision = "010_p1_batch_tasks"


def upgrade():
    op.execute("""CREATE TABLE tenant_data_exports (
        id text PRIMARY KEY,
        tenant_id text NOT NULL REFERENCES tenants,
        requested_by text NOT NULL REFERENCES users,
        state text NOT NULL DEFAULT 'queued' CHECK(state IN ('queued','ready','failed','expired')),
        object_key text,
        error text,
        created_at timestamptz NOT NULL DEFAULT now(),
        expires_at timestamptz NOT NULL DEFAULT now()+interval '24 hours'
    )""")
    op.execute("CREATE INDEX tenant_data_exports_owner ON tenant_data_exports(tenant_id,created_at DESC)")
    op.execute("ALTER TABLE tenant_data_exports ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY tenant_data_exports_scope ON tenant_data_exports
        USING (tenant_id = NULLIF(current_setting('app.tenant', true), '')
               OR current_setting('app.platform', true) = 'true')
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant', true), '')
                    OR current_setting('app.platform', true) = 'true')""")
    op.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON tenant_data_exports TO agentlaw")


def downgrade():
    op.execute("DROP TABLE IF EXISTS tenant_data_exports")
