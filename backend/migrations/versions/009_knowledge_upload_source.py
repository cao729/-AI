from alembic import op


revision = "009_knowledge_upload_source"
down_revision = "008_rls_users"


def upgrade():
    op.execute("ALTER TABLE knowledge ADD COLUMN source_key text")
    op.execute("ALTER TABLE knowledge ADD COLUMN source_filename text")
    op.execute("ALTER TABLE knowledge ADD COLUMN source_sha256 char(64)")


def downgrade():
    op.execute("ALTER TABLE knowledge DROP COLUMN source_sha256")
    op.execute("ALTER TABLE knowledge DROP COLUMN source_filename")
    op.execute("ALTER TABLE knowledge DROP COLUMN source_key")
