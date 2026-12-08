from uuid import uuid4

from alembic import op
from sqlalchemy import text

from app.passwords import INITIAL_LAWYER_PASSWORD, hasher

revision = "004_direct_lawyer_accounts"
down_revision = "003_knowledge_search"


def upgrade():
    op.execute("ALTER TABLE users ADD COLUMN must_change_password boolean NOT NULL DEFAULT false")
    db = op.get_bind()
    pending = db.execute(text("""
        SELECT DISTINCT ON (l.tenant_id) l.tenant_id, lower(l.email) AS email
        FROM auth_links l JOIN tenants t ON t.id=l.tenant_id
        WHERE l.kind='invite' AND l.tenant_admin AND l.used_at IS NULL AND l.expires_at>now()
          AND t.active AND (t.expires_at IS NULL OR t.expires_at >= (now() AT TIME ZONE 'Asia/Shanghai')::date)
          AND NOT EXISTS (SELECT 1 FROM users u WHERE u.tenant_id=l.tenant_id AND u.tenant_admin)
        ORDER BY l.tenant_id,l.expires_at DESC,l.id
    """)).mappings().all()
    for invitation in pending:
        account = db.execute(text("""
            INSERT INTO users(id,tenant_id,email,password,role,tenant_admin,must_change_password)
            VALUES (:id,:tenant_id,:email,:password,'LAW_FIRM_LAWYER',true,true)
            ON CONFLICT(email) DO NOTHING RETURNING id
        """), {**invitation, "id": str(uuid4()), "password": hasher.hash(INITIAL_LAWYER_PASSWORD)}).scalar()
        if account:
            db.execute(text("""
                INSERT INTO audit(tenant_id,action,target)
                VALUES (:tenant,'provision_pending_first_lawyer',:target)
            """), {"tenant": invitation["tenant_id"], "target": account})
    op.execute("UPDATE auth_links SET used_at=now() WHERE kind='invite' AND used_at IS NULL")
