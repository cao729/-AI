import os
from contextlib import contextmanager
from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, text

engine = create_engine(os.environ["DATABASE_URL"], pool_pre_ping=True)


def uid():
    return str(uuid4())


def month():
    return datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m")


@contextmanager
def tx(tenant=None, *, platform=False):
    with engine.begin() as db:
        # Set both values on every transaction so a pooled connection can never
        # inherit the previous request's tenant/platform scope.
        run(db, "SELECT set_config('app.tenant', :tenant, true)", tenant=tenant or "")
        run(db, "SELECT set_config('app.platform', :platform, true)", platform="true" if platform else "false")
        yield db


def run(db, sql, **params):
    return db.execute(text(sql), params)


def one(db, sql, **params):
    result = run(db, sql, **params).mappings().first()
    return dict(result) if result else None


def rows(db, sql, **params):
    return [dict(row) for row in run(db, sql, **params).mappings()]


def audit(db, tenant, actor, action, target):
    run(db, """INSERT INTO audit(tenant_id,actor,action,target)
             VALUES (:tenant,:actor,:action,:target)""",
        tenant=tenant, actor=actor, action=action, target=target)

