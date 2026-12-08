import hashlib
import os
import secrets

from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from redis import Redis

from .db import audit, one, run, tx, uid
from .passwords import INITIAL_LAWYER_PASSWORD, hasher

router = APIRouter()
cache = Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
dummy_hash = hasher.hash(secrets.token_urlsafe(32))
origin = os.environ["APP_ORIGIN"]
secure = origin.startswith("https://")
cookie = "agentlaw_session"


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def authenticated(request: Request):
    token = request.cookies.get(cookie)
    with tx(platform=True) as db:
        user = one(db, """SELECT u.id,u.email,u.role,u.tenant_id,u.tenant_admin,u.must_change_password
                          FROM sessions s JOIN users u ON u.id=s.user_id
                          LEFT JOIN tenants t ON t.id=u.tenant_id
                          WHERE s.digest=:digest AND s.expires_at>now() AND u.active
                          AND (u.tenant_id IS NULL OR (t.active AND (t.expires_at IS NULL
                          OR t.expires_at >= (now() AT TIME ZONE 'Asia/Shanghai')::date)))""",
                   digest=digest(token)) if token else None
    if not user:
        raise HTTPException(401, "请登录")
    return user


def current(user=Depends(authenticated)):
    if user["must_change_password"]:
        raise HTTPException(403, "请先修改初始密码")
    return user


def platform(user=Depends(current)):
    if user["role"] != "PLATFORM_ADMIN":
        raise HTTPException(403, "需要平台管理员权限")
    return user


def lawyer(user=Depends(current)):
    if user["role"] != "LAW_FIRM_LAWYER" or not user["tenant_id"]:
        raise HTTPException(403, "需要律所律师权限")
    return user


def manager(user=Depends(lawyer)):
    if not user["tenant_admin"]:
        raise HTTPException(403, "需要律所管理权限")
    return user


class Credentials(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class LinkInput(BaseModel):
    token: str = Field(min_length=32, max_length=128)
    password: str = Field(min_length=6, max_length=128)


class InitialPasswordChange(BaseModel):
    password: str = Field(min_length=6, max_length=128)


def issue_reset(db, tenant, email):
    token = secrets.token_urlsafe(32)
    link_id = uid()
    run(db, """UPDATE auth_links SET used_at=now()
               WHERE email=:email AND kind='reset' AND used_at IS NULL
                 AND tenant_id IS NOT DISTINCT FROM :tenant""", email=email, tenant=tenant)
    run(db, """INSERT INTO auth_links(digest,id,tenant_id,email,kind,expires_at)
               VALUES (:digest,:id,:tenant,:email,'reset',now()+interval '30 minutes')""",
        digest=digest(token), id=link_id, tenant=tenant, email=email)
    return {"id": link_id, "link": f"{origin}/#reset/{token}"}


def provision_lawyer(db, tenant, email, *, first=False):
    run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:email,1))", email=email)
    if one(db, "SELECT id FROM users WHERE email=:email", email=email):
        raise HTTPException(409, "该邮箱已开通账号")
    user_id = uid()
    run(db, """INSERT INTO users(id,tenant_id,email,password,role,tenant_admin,must_change_password)
               VALUES (:id,:tenant,:email,:password,'LAW_FIRM_LAWYER',:admin,true)""",
        id=user_id, tenant=tenant, email=email, password=hasher.hash(INITIAL_LAWYER_PASSWORD), admin=first)
    return {"id": user_id, "email": email, "tenant_admin": first, "must_change_password": True}


@router.post("/auth/login")
def login(body: Credentials, request: Request, response: Response):
    email = body.email.lower()
    key = f"login:{digest(request.client.host + ':' + email)}"
    with cache.pipeline() as pipe:
        pipe.incr(key).expire(key, 300, nx=True)
        count, _ = pipe.execute()
    if count > 10:
        raise HTTPException(429, "尝试次数过多，请稍后再试")
    with tx(platform=True) as db:
        user = one(db, """SELECT u.*, t.active AS tenant_active, (t.expires_at IS NULL OR
                   t.expires_at >= (now() AT TIME ZONE 'Asia/Shanghai')::date) AS tenant_valid
                   FROM users u LEFT JOIN tenants t ON t.id=u.tenant_id WHERE email=:email FOR UPDATE OF u""", email=email)
        try:
            hasher.verify(user["password"] if user else dummy_hash, body.password)
        except VerificationError:
            raise HTTPException(401, "账号或密码错误")
        if not user or not user["active"] or (user["tenant_id"] and not (user["tenant_active"] and user["tenant_valid"])):
            raise HTTPException(401, "账号不可用")
        token = secrets.token_urlsafe(32)
        run(db, """INSERT INTO sessions(digest,user_id,expires_at)
                   VALUES (:digest,:id,now()+interval '8 hours')""", digest=digest(token), id=user["id"])
        audit(db, user["tenant_id"], user["id"], "login", user["id"])
    cache.delete(key)
    response.set_cookie(cookie, token, max_age=28800, httponly=True, secure=secure, samesite="strict")
    return {"ok": True}


@router.post("/auth/logout")
def logout(request: Request, response: Response):
    if token := request.cookies.get(cookie):
        with tx() as db:
            run(db, "DELETE FROM sessions WHERE digest=:digest", digest=digest(token))
    response.delete_cookie(cookie, secure=secure, httponly=True, samesite="strict")
    return {"ok": True}


@router.get("/auth/me")
def me(user=Depends(authenticated)):
    return user


@router.post("/auth/change-initial-password")
def change_initial_password(body: InitialPasswordChange, request: Request, response: Response,
                            user=Depends(authenticated)):
    with tx(user["tenant_id"]) as db:
        run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:email,1))", email=user["email"])
        account = one(db, """SELECT u.must_change_password FROM users u
                             JOIN sessions s ON s.user_id=u.id
                             WHERE u.id=:id AND u.active AND s.digest=:digest AND s.expires_at>now()
                             FOR UPDATE OF u""", id=user["id"], digest=digest(request.cookies[cookie]))
        if not account or not account["must_change_password"]:
            raise HTTPException(409, "初始密码已处理，请重新登录")
        run(db, "UPDATE users SET password=:password,must_change_password=false WHERE id=:id",
            password=hasher.hash(body.password), id=user["id"])
        run(db, "DELETE FROM sessions WHERE user_id=:id", id=user["id"])
        run(db, "UPDATE auth_links SET used_at=now() WHERE email=:email AND kind='reset' AND used_at IS NULL",
            email=user["email"])
        audit(db, user["tenant_id"], user["id"], "change_initial_password", user["id"])
    response.delete_cookie(cookie, secure=secure, httponly=True, samesite="strict")
    return {"ok": True}


@router.post("/auth/refresh")
def refresh(request: Request, response: Response, user=Depends(current)):
    token = secrets.token_urlsafe(32)
    with tx() as db:
        previous = digest(request.cookies[cookie])
        if not one(db, """DELETE FROM sessions WHERE digest=:digest AND user_id=:id
                          AND expires_at>now() RETURNING user_id""", digest=previous, id=user["id"]):
            raise HTTPException(401, "请重新登录")
        run(db, """INSERT INTO sessions(digest,user_id,expires_at)
                   VALUES (:digest,:id,now()+interval '8 hours')""",
            digest=digest(token), id=user["id"])
    response.set_cookie(cookie, token, max_age=28800, httponly=True, secure=secure, samesite="strict")
    return {"ok": True}


@router.post("/auth/accept-password-reset")
def accept_reset(body: LinkInput):
    with tx(platform=True) as db:
        token = digest(body.token)
        link = one(db, "SELECT * FROM auth_links WHERE digest=:digest AND kind='reset'", digest=token)
        if not link:
            raise HTTPException(400, "链接无效或已过期")
        run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:email,1))", email=link["email"])
        link = one(db, """UPDATE auth_links SET used_at=now() WHERE digest=:digest
                          AND used_at IS NULL AND expires_at>now() RETURNING *""", digest=token)
        if not link:
            raise HTTPException(400, "链接无效或已过期")
        user = one(db, """UPDATE users SET password=:password,must_change_password=false
                          WHERE email=:email AND tenant_id=:tenant AND active RETURNING id""",
                   email=link["email"], tenant=link["tenant_id"], password=hasher.hash(body.password))
        if not user:
            raise HTTPException(400, "账号不可用")
        run(db, "DELETE FROM sessions WHERE user_id=:id", id=user["id"])
        audit(db, link["tenant_id"], user["id"], "accept_reset", user["id"])
    return {"ok": True}

@router.post("/admin/users/{user_id}/password-reset-link")
def password_reset(user_id: str, user=Depends(platform)):
    with tx(platform=True) as db:
        target = one(db, """SELECT id,email,tenant_id FROM users
                            WHERE id=:id AND tenant_id IS NOT NULL AND active""", id=user_id)
        if not target:
            raise HTTPException(404, "用户不存在")
        run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:email,1))", email=target["email"])
        result = issue_reset(db, target["tenant_id"], target["email"])
        audit(db, target["tenant_id"], user["id"], "issue_reset", user_id)
        return result

