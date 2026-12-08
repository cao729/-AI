from alembic import op

revision = "005_tenant_soft_delete"
down_revision = "004_direct_lawyer_accounts"


def upgrade():
    op.execute("ALTER TABLE tenants ADD COLUMN deleted_at timestamptz")
    op.execute("CREATE INDEX tenants_active_name ON tenants(name) WHERE deleted_at IS NULL")


def downgrade():
    op.execute("DROP INDEX tenants_active_name")
    op.execute("ALTER TABLE tenants DROP COLUMN deleted_at")
