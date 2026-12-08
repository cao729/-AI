from alembic import op

revision = "002_sessions"
down_revision = "001_initial"


def upgrade():
    op.execute("""CREATE TABLE sessions (
                    digest text PRIMARY KEY,user_id text NOT NULL REFERENCES users,
                    expires_at timestamptz NOT NULL
                  )""")
    op.execute("CREATE INDEX sessions_user ON sessions(user_id)")
    op.execute("GRANT SELECT,INSERT,DELETE ON sessions TO agentlaw")

