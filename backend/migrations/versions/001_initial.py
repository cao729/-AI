from pathlib import Path
from alembic import op

revision = "001_initial"
down_revision = None


def upgrade():
    op.get_bind().exec_driver_sql(Path(__file__).with_name("schema.sql").read_text(encoding="utf-8"))

