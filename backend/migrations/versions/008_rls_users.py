from alembic import op


revision = "008_rls_users"
down_revision = "007_rls_tenant_ops"


def upgrade():
    op.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY users_tenant_scope ON users
        USING (tenant_id = NULLIF(current_setting('app.tenant', true), '')
               OR current_setting('app.platform', true) = 'true')
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant', true), '')
                    OR current_setting('app.platform', true) = 'true')""")


def downgrade():
    op.execute("DROP POLICY IF EXISTS users_tenant_scope ON users")
    op.execute("ALTER TABLE users DISABLE ROW LEVEL SECURITY")
