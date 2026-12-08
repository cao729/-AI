from alembic import op


revision = "007_rls_tenant_ops"
down_revision = "006_release_emails"


def upgrade():
    for table in ("jobs", "usage", "audit"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_scope ON {table}")
        op.execute(f"""CREATE POLICY {table}_tenant_scope ON {table}
            USING (tenant_id = NULLIF(current_setting('app.tenant', true), '')
                   OR current_setting('app.platform', true) = 'true')
            WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant', true), '')
                        OR current_setting('app.platform', true) = 'true')""")


def downgrade():
    for table in ("jobs", "usage", "audit"):
        op.execute(f"DROP POLICY IF EXISTS {table}_tenant_scope ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
