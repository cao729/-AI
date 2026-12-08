import os

from alembic import command
from alembic.config import Config
from argon2 import PasswordHasher
from psycopg import sql
from sqlalchemy import create_engine, text
from uuid import uuid4

engine = create_engine(os.environ["OWNER_URL"])
with engine.begin() as db:
    cursor = db.connection.driver_connection.cursor()
    if not cursor.execute("SELECT 1 FROM pg_roles WHERE rolname='agentlaw'").fetchone():
        cursor.execute("CREATE ROLE agentlaw LOGIN NOSUPERUSER NOBYPASSRLS")
    cursor.execute(sql.SQL("ALTER ROLE agentlaw PASSWORD {}").format(sql.Literal(os.environ["APP_DB_PASSWORD"])))
command.upgrade(Config("alembic.ini"), "head")

email = os.getenv("ADMIN_EMAIL", "").strip().lower()
password = os.getenv("ADMIN_PASSWORD", "")
if bool(email) != bool(password) or (password and len(password) < 12):
    raise SystemExit("Set ADMIN_EMAIL and ADMIN_PASSWORD (at least 12 characters) together.")
if email:
    with engine.begin() as db:
        db.execute(text("""INSERT INTO users(id,email,password,role)
                           VALUES (:id,:email,:password,'PLATFORM_ADMIN') ON CONFLICT(email) DO NOTHING"""),
                   {"id": str(uuid4()), "email": email, "password": PasswordHasher().hash(password)})

