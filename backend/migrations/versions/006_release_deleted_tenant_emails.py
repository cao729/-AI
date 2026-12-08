from alembic import op

revision = "006_release_emails"
down_revision = "005_tenant_soft_delete"


def upgrade():
    op.execute("""UPDATE users u
                 SET active=false,email='deleted+' || u.id || '@invalid.agentlaw.local'
                 FROM tenants t
                 WHERE u.tenant_id=t.id AND t.deleted_at IS NOT NULL""")
    op.execute("""DELETE FROM sessions WHERE user_id IN (
                 SELECT u.id FROM users u JOIN tenants t ON t.id=u.tenant_id
                 WHERE t.deleted_at IS NOT NULL)""")


def downgrade():
    # Original addresses cannot be reconstructed after release.
    pass
