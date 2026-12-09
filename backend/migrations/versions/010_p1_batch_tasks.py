from alembic import op


revision = "010_p1_batch_tasks"
down_revision = "009_knowledge_upload_source"


def upgrade():
    op.execute("""CREATE TABLE review_batches (
        id text PRIMARY KEY,
        tenant_id text NOT NULL REFERENCES tenants,
        owner text NOT NULL REFERENCES users,
        request_key text,
        errors jsonb NOT NULL DEFAULT '[]',
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (tenant_id, owner, request_key)
    )""")
    op.execute("ALTER TABLE review_batches ENABLE ROW LEVEL SECURITY")
    op.execute("GRANT SELECT,INSERT,UPDATE,DELETE ON review_batches TO agentlaw")
    op.execute("""CREATE POLICY review_batches_tenant_scope ON review_batches
        USING (tenant_id = NULLIF(current_setting('app.tenant', true), '')
               OR current_setting('app.platform', true) = 'true')
        WITH CHECK (tenant_id = NULLIF(current_setting('app.tenant', true), '')
                    OR current_setting('app.platform', true) = 'true')""")
    op.execute("ALTER TABLE reviews ADD COLUMN batch_id text REFERENCES review_batches ON DELETE SET NULL")
    op.execute("CREATE INDEX reviews_batch_id ON reviews(batch_id)")


def downgrade():
    op.execute("DROP INDEX IF EXISTS reviews_batch_id")
    op.execute("ALTER TABLE reviews DROP COLUMN IF EXISTS batch_id")
    op.execute("DROP TABLE IF EXISTS review_batches")
