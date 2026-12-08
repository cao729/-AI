from alembic import op

revision = "003_knowledge_search"
down_revision = "002_sessions"


def upgrade():
    op.execute("DROP INDEX knowledge_search")
    op.execute("ALTER TABLE knowledge DROP COLUMN search")
    op.execute(r"""ALTER TABLE knowledge ADD COLUMN search tsvector GENERATED ALWAYS AS
        (to_tsvector('simple', regexp_replace(name || ' ' || content, '([一-鿿])', ' \1 ', 'g'))) STORED""")
    op.execute("CREATE INDEX knowledge_search ON knowledge USING gin(search)")

