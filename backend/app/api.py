import hashlib
import json
import logging
import os
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy.exc import IntegrityError

from . import auth, files
from .auth import current, lawyer, manager, platform
from .db import audit, month, one, rows, run, tx, uid

app = FastAPI(title="乾衍智法", version="1.0.0")
api = APIRouter(prefix="/api/v1")
api.include_router(auth.router)
mode = os.getenv("PARSER_MODE", os.getenv("AGENTLAW_MODE", "demo"))
log = logging.getLogger(__name__)
summary_fields = "id,title,category,state,version,error,owner,created_at,expires_at,completed_at"


@app.middleware("http")
async def protect_requests(request: Request, call_next):
    request_id = uid()
    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        origin = request.headers.get("origin")
        if origin and origin != auth.origin:
            return JSONResponse(status_code=403, content={"detail": "来源不受信任"})
    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    response.headers["Cache-Control"] = "no-store"
    return response


@app.get("/api/health")
def health():
    with tx() as db:
        run(db, "SELECT 1")
    return {"status": "ok", "mode": mode, "parser_mode": mode,
            "rag_mode": os.getenv("RAG_MODE", "demo"), "llm_mode": os.getenv("LLM_MODE", "demo")}


class TenantInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: EmailStr


class TenantUpdate(BaseModel):
    active: bool
    review_limit: int = Field(ge=0, le=1000)
    page_limit: int = Field(ge=0, le=2400)
    expires_at: date | None = None
    fee: int = Field(ge=0, le=100000)
    payment: str = Field(max_length=60)


class LawyerInput(BaseModel):
    email: EmailStr


class MemberInput(BaseModel):
    active: bool


def counts(db, tenant):
    items = rows(db, """SELECT kind, sum(units) units, sum(reserved) reserved,
                         sum(estimated) estimated, sum(actual) actual,
                         sum(tokens_in) tokens_in,sum(tokens_out) tokens_out
                         FROM usage WHERE tenant_id=:tenant AND period=:period GROUP BY kind""",
                 tenant=tenant, period=month())
    by_kind = {item["kind"]: item for item in items}
    review_usage = by_kind.get("review", {})
    parse_usage = by_kind.get("parse", {})
    return {"month": month(), "reviews": review_usage.get("units") or 0,
            "review_reserved": review_usage.get("reserved") or 0,
            "pages": parse_usage.get("units") or 0,
            "page_reserved": parse_usage.get("reserved") or 0, "details": items}


@api.get("/admin/tenants")
def tenants(user=Depends(platform)):
    with tx(platform=True) as db:
        result = rows(db, "SELECT * FROM tenants WHERE deleted_at IS NULL ORDER BY name LIMIT 100")
        for item in result:
            item["usage"] = counts(db, item["id"])
            item["member_count"] = one(db, "SELECT count(*) n FROM users WHERE tenant_id=:id AND active", id=item["id"])["n"]
        return result


@api.delete("/admin/tenants/{tenant}")
def delete_tenant(tenant: str, user=Depends(platform)):
    with tx(tenant) as db:
        deleted = one(db, """UPDATE tenants SET active=false,deleted_at=now()
                            WHERE id=:id AND deleted_at IS NULL RETURNING id""", id=tenant)
        if not deleted:
            raise HTTPException(404, "律所不存在或已删除")
        run(db, """UPDATE users SET active=false,email='deleted+' || id || '@invalid.agentlaw.local'
                   WHERE tenant_id=:id""", id=tenant)
        run(db, "DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE tenant_id=:id)", id=tenant)
        run(db, "UPDATE auth_links SET used_at=now() WHERE tenant_id=:id AND used_at IS NULL", id=tenant)
        run(db, "DELETE FROM knowledge WHERE tenant_id=:id", id=tenant)
        audit(db, tenant, user["id"], "delete_tenant", tenant)
        for item in rows(db, """UPDATE reviews SET state='deleting' WHERE tenant_id=:tenant
                                AND state NOT IN ('deleted','deleting') RETURNING id""", tenant=tenant):
            run(db, "UPDATE usage SET reserved=0 WHERE id=:id AND units=0", id=item["id"])
            run(db, "UPDATE usage SET reserved=0 WHERE target=:target AND kind='parse' AND units=0",
                target=item["id"])
            job(db, tenant, item["id"], "delete")
    return {"ok": True}


@api.get("/admin/usage")
def platform_usage(user=Depends(platform)):
    with tx(platform=True) as db:
        totals = one(db, """SELECT coalesce(sum(units),0) AS pages,
                           coalesce(sum(reserved),0) AS reserved
                           FROM usage WHERE kind='parse' AND period=:period""", period=month())
        return {"month": month(), **totals}


@api.post("/admin/tenants", status_code=201)
def create_tenant(body: TenantInput, user=Depends(platform)):
    with tx(platform=True) as db:
        tenant = uid()
        run(db, "INSERT INTO tenants(id,name) VALUES (:id,:name)", id=tenant, name=body.name)
        member = auth.provision_lawyer(db, tenant, body.email.lower(), first=True)
        audit(db, tenant, user["id"], "create_tenant", tenant)
        audit(db, tenant, user["id"], "create_first_lawyer", member["id"])
        return {"tenant_id": tenant, "member": member}


@api.patch("/admin/tenants/{tenant}")
def update_tenant(tenant: str, body: TenantUpdate, user=Depends(platform)):
    with tx(platform=True) as db:
        if not one(db, """UPDATE tenants SET active=:active,review_limit=:review_limit,page_limit=:page_limit,
                          expires_at=:expires_at,fee=:fee,payment=:payment WHERE id=:id RETURNING id""",
                   id=tenant, **body.model_dump()):
            raise HTTPException(404, "律所不存在")
        if not body.active:
            run(db, "DELETE FROM sessions WHERE user_id IN (SELECT id FROM users WHERE tenant_id=:id)", id=tenant)
        audit(db, tenant, user["id"], "update_tenant", tenant)
    return {"ok": True}


@api.get("/admin/tenants/{tenant}/members")
def admin_members(tenant: str, user=Depends(platform)):
    return member_rows(tenant, platform_user=True)


def member_rows(tenant, platform_user=False):
    with tx(None if platform_user else tenant, platform=platform_user) as db:
        return rows(db, """SELECT id,email,tenant_admin,active,must_change_password FROM users
                           WHERE tenant_id=:tenant ORDER BY email LIMIT 100""", tenant=tenant)


@api.get("/members")
def members(user=Depends(lawyer)):
    return member_rows(user["tenant_id"])


@api.patch("/members/{member_id}")
def set_member(member_id: str, body: MemberInput, user=Depends(manager)):
    if member_id == user["id"]:
        raise HTTPException(409, "不能停用自己的账号")
    with tx() as db:
        target = one(db, """UPDATE users SET active=:active WHERE id=:id AND tenant_id=:tenant RETURNING id""",
                     id=member_id, tenant=user["tenant_id"], active=body.active)
        if not target:
            raise HTTPException(404, "成员不存在")
        if not body.active:
            run(db, "DELETE FROM sessions WHERE user_id=:id", id=member_id)
        audit(db, user["tenant_id"], user["id"], "update_member", member_id)
    return {"ok": True}


@api.post("/members", status_code=201)
def create_member(body: LawyerInput, user=Depends(manager)):
    with tx() as db:
        member = auth.provision_lawyer(db, user["tenant_id"], body.email.lower())
        audit(db, user["tenant_id"], user["id"], "create_lawyer", member["id"])
        return member


@api.post("/admin/tenants/{tenant}/first-lawyer", status_code=201)
def create_first_lawyer(tenant: str, body: LawyerInput, user=Depends(platform)):
    with tx() as db:
        if not one(db, "SELECT id FROM tenants WHERE id=:id FOR UPDATE", id=tenant):
            raise HTTPException(404, "律所不存在")
        if one(db, "SELECT id FROM users WHERE tenant_id=:id AND tenant_admin", id=tenant):
            raise HTTPException(409, "律所已有管理员")
        member = auth.provision_lawyer(db, tenant, body.email.lower(), first=True)
        audit(db, tenant, user["id"], "create_first_lawyer", member["id"])
        return member


@api.get("/quota")
def quota(user=Depends(manager)):
    with tx() as db:
        tenant = one(db, "SELECT name,review_limit,page_limit,fee FROM tenants WHERE id=:id", id=user["tenant_id"])
        usage = counts(db, user["tenant_id"])
        return {**tenant, **usage,
                "review_remaining": max(0, tenant["review_limit"] - usage["reviews"] - usage["review_reserved"]),
                "page_remaining": max(0, tenant["page_limit"] - usage["pages"] - usage["page_reserved"]),
                "review_warning": usage["reviews"] + usage["review_reserved"] >= 40,
                "page_warning": usage["pages"] + usage["page_reserved"] >= 320}


@api.get("/audit-events")
def audits(user=Depends(current)):
    platform_user = user["role"] == "PLATFORM_ADMIN"
    if not platform_user and not user["tenant_admin"]:
        raise HTTPException(403, "需要律所管理权限")
    with tx(None if platform_user else user["tenant_id"], platform=platform_user) as db:
        if platform_user:
            events = rows(db, "SELECT * FROM audit ORDER BY id DESC LIMIT 100")
        else:
            events = rows(db, "SELECT * FROM audit WHERE tenant_id=:tenant ORDER BY id DESC LIMIT 100",
                          tenant=user["tenant_id"])
        return describe_audits(db, events, platform_user)


ACTION_LABELS = {
    "login": "登录系统", "change_initial_password": "完成首次改密", "issue_reset": "生成密码重置链接",
    "accept_reset": "完成密码重置", "create_tenant": "开通律所", "update_tenant": "修改律所配置",
    "delete_tenant": "删除律所", "restore_after_ui_verification": "恢复律所",
    "create_first_lawyer": "开通首位律师", "create_lawyer": "添加律师账号", "update_member": "修改律师账号状态",
    "create_review": "创建合同审查", "view_review": "查看合同审查", "download_original": "下载合同原件",
    "submit_review": "提交 AI 审查", "cancel_review": "取消审查任务", "grant_member": "共享审查给律师",
    "revoke_member": "取消律师共享", "complete_review": "完成律师复核", "delete_requested": "发起合同删除",
    "delete_completed": "完成合同删除", "create_export": "生成审查报告", "download_report": "下载审查报告",
    "ai_result_saved": "保存 AI 审查结果", "create_rule": "添加律所规则", "update_rule": "修改律所规则状态",
    "settle_parser": "调整文档解析页数",
}


def lookup_rows(db, table, columns, ids):
    ids = list(dict.fromkeys(value for value in ids if value))
    if not ids:
        return {}
    params = {f"id_{index}": value for index, value in enumerate(ids)}
    placeholders = ",".join(f":id_{index}" for index in range(len(ids)))
    result = rows(db, f"SELECT id,{columns} FROM {table} WHERE id IN ({placeholders})", **params)
    return {item["id"]: item for item in result}


def audit_object(name, identifier, prefix=""):
    short_id = str(identifier).split("-")[0][:8] if identifier else ""
    label = name or prefix or "记录已清理"
    return f"{label}（{short_id}）" if short_id else label


def describe_audits(db, events, platform_user):
    tenant_actions = {"create_tenant", "update_tenant", "delete_tenant", "restore_after_ui_verification"}
    user_actions = {"create_first_lawyer", "create_lawyer", "update_member", "issue_reset",
                    "accept_reset", "change_initial_password", "login"}
    review_actions = {"create_review", "view_review", "download_original", "submit_review", "cancel_review",
                      "grant_member", "revoke_member", "complete_review", "delete_requested", "delete_completed",
                      "create_export", "ai_result_saved"}
    actor_map = lookup_rows(db, "users", "email,role,active", [event["actor"] for event in events])
    tenants = lookup_rows(db, "tenants", "name", [event["target"] for event in events
                                                      if event["action"] in tenant_actions])
    members = lookup_rows(db, "users", "email,role,active", [event["target"] for event in events
                                                               if event["action"] in user_actions])
    usages = lookup_rows(db, "usage", "target", [event["target"] for event in events
                                                    if event["action"] == "settle_parser"])
    exports, reviews, rules = {}, {}, {}
    by_tenant = {}
    for event in events:
        tenant = event["tenant_id"]
        if not tenant:
            continue
        group = by_tenant.setdefault(tenant, {"exports": [], "reviews": [], "rules": [], "usage": []})
        if event["action"] == "download_report":
            group["exports"].append(event["target"])
        elif event["action"] == "settle_parser":
            group["usage"].append(event["target"])
        elif event["action"] in review_actions:
            group["reviews"].append(event["target"])
        elif event["action"] in {"create_rule", "update_rule"}:
            group["rules"].append(event["target"])

    for tenant, group in by_tenant.items():
        def collect(scoped):
            tenant_exports = lookup_rows(scoped, "exports", "review_id", group["exports"])
            exports.update(tenant_exports)
            review_ids = group["reviews"] + [item["review_id"] for item in tenant_exports.values()]
            review_ids += [usages[item]["target"] for item in group["usage"] if item in usages]
            reviews.update(lookup_rows(scoped, "reviews", "title,state", review_ids))
            rules.update(lookup_rows(scoped, "knowledge", "name", group["rules"]))
        if platform_user:
            with tx(tenant) as scoped:
                collect(scoped)
        else:
            collect(db)

    for event in events:
        action = event["action"]
        actor = actor_map.get(event["actor"])
        if event["actor"] == "system":
            event["actor_label"] = "系统任务"
        elif actor and actor["email"].startswith("deleted+"):
            event["actor_label"] = "已删除成员（" + str(event["actor"])[:8] + "）"
        elif actor:
            role = "平台管理员" if actor["role"] == "PLATFORM_ADMIN" else "律师"
            event["actor_label"] = f"{role} · {actor['email']}"
        else:
            event["actor_label"] = "系统 / 已离职账号"

        event["action_label"] = ACTION_LABELS.get(action)
        if not event["action_label"] and action.startswith("decision_"):
            event["action_label"] = {"decision_accepted": "采纳 AI 建议", "decision_modified": "修改后采纳 AI 建议",
                                     "decision_rejected": "驳回 AI 建议"}.get(action, "处理 AI 审查建议")
        if not event["action_label"]:
            event["action_label"] = action.replace("_", " ")

        identifier = event["target"]
        if action in tenant_actions:
            event["target_label"] = audit_object(tenants.get(identifier, {}).get("name"), identifier, "律所记录")
        elif action in user_actions:
            member = members.get(identifier) or actor_map.get(identifier)
            name = member["email"] if member and not member["email"].startswith("deleted+") else None
            event["target_label"] = audit_object(name, identifier, "律师账号")
        elif action in {"create_rule", "update_rule"}:
            event["target_label"] = audit_object(rules.get(identifier, {}).get("name"), identifier, "律所规则")
        elif action == "download_report":
            export = exports.get(identifier)
            review_item = reviews.get(export["review_id"]) if export else None
            event["target_label"] = audit_object(review_item["title"] if review_item else None, identifier, "审查报告")
        elif action == "settle_parser":
            usage = usages.get(identifier)
            review_item = reviews.get(usage["target"]) if usage else None
            event["target_label"] = audit_object(review_item["title"] if review_item else None, identifier, "解析账单")
        elif action.startswith("decision_"):
            event["target_label"] = audit_object(None, identifier, "审查建议")
        elif action in review_actions:
            review_item = reviews.get(identifier)
            event["target_label"] = audit_object(review_item["title"] if review_item else None,
                                                   identifier, "合同审查记录")
        else:
            event["target_label"] = audit_object(None, identifier, "记录")
    return events


def job(db, tenant, target, kind):
    id_ = uid()
    run(db, "INSERT INTO jobs(id,tenant_id,target,kind) VALUES (:id,:tenant,:target,:kind)",
        id=id_, tenant=tenant, target=target, kind=kind)
    return id_


def review(db, review_id, user, *, owner=False, lock=False, include_deleted=False):
    query = "SELECT * FROM reviews WHERE id=:id AND (owner=:user OR :user=ANY(members))"
    if not include_deleted:
        query += " AND state NOT IN ('deleting','deleted') AND expires_at>now()"
    if lock:
        query += " FOR UPDATE"
    item = one(db, query, id=review_id, user=user["id"])
    if not item or (owner and item["owner"] != user["id"]):
        raise HTTPException(404, "任务不存在或无权限")
    return item


def view(item):
    return {key: value for key, value in item.items() if key not in {"object_key","fingerprint","idempotency_key"}}


@api.get("/reviews")
def list_reviews(state: str | None = None, created_by: str | None = None,
                 created_from: date | None = None, created_to: date | None = None,
                 offset: int = 0, user=Depends(lawyer)):
    if created_from and created_to and created_from > created_to:
        raise HTTPException(422, "开始日期不能晚于结束日期")
    with tx(user["tenant_id"]) as db:
        owner_id = None
        if created_by:
            member = one(db, "SELECT id FROM users WHERE tenant_id=:tenant AND lower(email)=lower(:email) AND active",
                         tenant=user["tenant_id"], email=created_by)
            if not member:
                return []
            owner_id = member["id"]
        return rows(db, f"""SELECT {summary_fields} FROM reviews WHERE (owner=:user OR :user=ANY(members))
                            AND (expires_at>now() OR state IN ('deleting','deleted'))
                            AND (CAST(:state AS text) IS NULL OR state=:state)
                            AND (CAST(:owner AS text) IS NULL OR owner=:owner)
                            AND (CAST(:from_date AS date) IS NULL OR created_at>=CAST(:from_date AS date))
                            AND (CAST(:to_date AS date) IS NULL OR created_at<CAST(:to_date AS date)+interval '1 day')
                            ORDER BY created_at DESC LIMIT 50 OFFSET :offset""",
                    user=user["id"], state=state, owner=owner_id, from_date=created_from,
                    to_date=created_to, offset=max(0, offset))


@api.post("/reviews", status_code=201)
def create_review(title: str = Form(min_length=1, max_length=150),
                  category: Literal["nda", "purchase"] = Form(),
                  goal: str = Form(default="", max_length=2000),
                  counterparty: str = Form(default="", max_length=200),
                  background: str = Form(default="", max_length=4000),
                  source: str = Form(default="", max_length=120000),
                  prior_id: str | None = Form(default=None),
                  upload: UploadFile | None = File(default=None),
                  request_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=128),
                  user=Depends(lawyer)):
    if bool(upload) == bool(source.strip()):
        raise HTTPException(422, "请选择一份文件或粘贴文本")
    tenant, id_ = user["tenant_id"], uid()
    key = None
    data = None
    filename = None
    pages = 0
    if upload:
        data = upload.file.read(files.LIMIT + 1)
        filename = Path((upload.filename or "").replace("\\", "/")).name
        try:
            pages, _ = files.inspect(filename, data)
        except ValueError as error:
            raise HTTPException(422, str(error))
        except Exception:
            raise HTTPException(422, "无法读取文档，请检查文件格式")
        key = f"{tenant}/{id_}/original"
    try:
        with tx(tenant) as db:
            if request_key:
                run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:key,2))",
                    key=f"{tenant}:{user['id']}:{request_key}")
                existing = one(db, """SELECT id FROM reviews WHERE tenant_id=:tenant AND owner=:owner
                                      AND idempotency_key=:key""", tenant=tenant, owner=user["id"], key=request_key)
                if existing:
                    return existing
            if prior_id:
                prior = review(db, prior_id, user, owner=True)
                if prior["state"] != "completed":
                    raise HTTPException(409, "仅已完成任务可提交新版本")
            if key:
                files.put(key, data)
            run(db, """INSERT INTO reviews(id,tenant_id,owner,title,category,goal,counterparty,background,scope,
                       source,filename,object_key,page_count,fingerprint,prior_id,idempotency_key)
                       VALUES (:id,:tenant,:owner,:title,:category,:goal,:counterparty,:background,:scope,
                       :source,:filename,:key,:pages,:fingerprint,:prior,:request_key)""",
                id=id_, tenant=tenant, owner=user["id"], title=title, category=category, goal=goal,
                counterparty=counterparty, background=background, scope="文档全文" if upload else "仅粘贴条款",
                source=source or None, filename=filename, key=key, pages=pages, prior=prior_id,
                fingerprint=hashlib.sha256(data if data else source.encode()).hexdigest(), request_key=request_key)
            audit(db, tenant, user["id"], "create_review", id_)
    except Exception:
        if key:
            # The key is unique to this attempt. A failed DB transaction must not leak a file.
            try:
                files.delete(key)
            except Exception:
                log.warning("object cleanup failed review=%s", id_)
        raise
    return {"id": id_}


@api.get("/reviews/{review_id}")
def detail(review_id: str, user=Depends(lawyer)):
    with tx(user["tenant_id"]) as db:
        item = review(db, review_id, user, include_deleted=True)
        if item["state"] in {"deleting", "deleted"} or item["expires_at"] <= datetime.now(timezone.utc):
            return {"id": review_id, "state": item["state"] if item["state"] in {"deleting","deleted"} else "deleting"}
        audit(db, user["tenant_id"], user["id"], "view_review", review_id)
        return view(item)


@api.get("/reviews/{review_id}/original")
def original(review_id: str, user=Depends(lawyer)):
    with tx(user["tenant_id"]) as db:
        item = review(db, review_id, user, lock=True)
        if not item["object_key"]:
            raise HTTPException(404, "没有原始文件")
        data = files.get(item["object_key"])
        audit(db, user["tenant_id"], user["id"], "download_original", review_id)
        suffix = ".pdf" if item["filename"].lower().endswith(".pdf") else ".docx"
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="contract{suffix}"'})


def enqueue(db, item, user):
    if item["state"] not in {"draft", "parse_failed", "generation_failed"}:
        raise HTTPException(409, "当前任务状态不可提交")
    tenant = user["tenant_id"]
    run(db, "SELECT id FROM tenants WHERE id=:id FOR UPDATE", id=tenant)
    limit = one(db, "SELECT review_limit FROM tenants WHERE id=:id", id=tenant)["review_limit"]
    used = one(db, """SELECT coalesce(sum(units+reserved),0) n FROM usage
                     WHERE tenant_id=:tenant AND period=:period AND kind='review'""",
               tenant=tenant, period=month())["n"]
    if used >= limit:
        raise HTTPException(409, "本月审查额度不足")
    run(db, """INSERT INTO usage(id,tenant_id,target,period,kind,reserved)
               VALUES (:id,:tenant,:id,:period,'review',1)
               ON CONFLICT (id) DO UPDATE SET period=excluded.period,reserved=1 WHERE usage.units=0""",
        id=item["id"], tenant=tenant, period=month())
    run(db, "UPDATE reviews SET state='queued',error=NULL,version=version+1 WHERE id=:id", id=item["id"])
    job(db, tenant, item["id"], "review")
    audit(db, tenant, user["id"], "submit_review", item["id"])


@api.post("/reviews/{review_id}/submit", status_code=202)
@api.post("/reviews/{review_id}/retry", status_code=202)
def submit(review_id: str, user=Depends(lawyer)):
    with tx(user["tenant_id"]) as db:
        item = review(db, review_id, user, owner=True, lock=True)
        if item["state"] not in {"queued","parsing","generating"}:
            enqueue(db, item, user)
        return {"review_id": review_id}


@api.post("/reviews/{review_id}/cancel")
def cancel(review_id: str, user=Depends(lawyer)):
    with tx(user["tenant_id"]) as db:
        item = review(db, review_id, user, owner=True, lock=True)
        if item["state"] == "cancelled":
            return {"ok": True}
        if item["state"] not in {"draft","queued","parsing","generating","parse_failed","generation_failed"}:
            raise HTTPException(409, "AI 结果已生成，不能取消")
        run(db, "UPDATE reviews SET state='cancelled',version=version+1 WHERE id=:id", id=review_id)
        run(db, "UPDATE usage SET reserved=0 WHERE id=:id AND units=0", id=review_id)
        run(db, "UPDATE usage SET reserved=0 WHERE target=:target AND kind='parse' AND units=0",
            target=review_id)
        audit(db, user["tenant_id"], user["id"], "cancel_review", review_id)
    return {"ok": True}


@api.post("/reviews/{review_id}/members/{member_id}")
@api.delete("/reviews/{review_id}/members/{member_id}")
def share(review_id: str, member_id: str, request: Request, user=Depends(lawyer)):
    with tx(user["tenant_id"]) as db:
        item = review(db, review_id, user, owner=True, lock=True)
        if request.method == "POST":
            if not one(db, """SELECT id FROM users WHERE id=:id AND tenant_id=:tenant
                              AND active AND role='LAW_FIRM_LAWYER'""", id=member_id, tenant=user["tenant_id"]):
                raise HTTPException(404, "律师不存在")
            members_ = sorted(set(item["members"]) | {member_id})
        else:
            members_ = [member for member in item["members"] if member != member_id]
        run(db, "UPDATE reviews SET members=:members WHERE id=:id", id=review_id, members=members_)
        audit(db, user["tenant_id"], user["id"], "grant_member" if request.method == "POST" else "revoke_member", review_id)
    return {"ok": True}


class Decision(BaseModel):
    status: Literal["accepted","modified","rejected","pending"]
    note: str = Field(default="", max_length=20000)
    version: int = Field(ge=0)


class Version(BaseModel):
    version: int = Field(ge=0)


def check_edit(item, version):
    if item["state"] not in {"ready","reviewing"} or item["version"] != version:
        raise HTTPException(409, "任务已变化，请刷新后重试")


@api.post("/reviews/{review_id}/findings/{finding_id}/decision")
def decide(review_id: str, finding_id: str, body: Decision, user=Depends(lawyer)):
    with tx(user["tenant_id"]) as db:
        item = review(db, review_id, user, lock=True)
        check_edit(item, body.version)
        finding = next((f for f in item["findings"] if f["id"] == finding_id), None)
        if not finding:
            raise HTTPException(404, "建议不存在")
        if body.status == "modified" and not body.note.strip():
            raise HTTPException(422, "请填写修改后的意见")
        finding.setdefault("decisions", []).append({"status": body.status, "note": body.note, "by": user["email"]})
        run(db, """UPDATE reviews SET findings=CAST(:findings AS jsonb),version=version+1,state='reviewing'
                   WHERE id=:id""", findings=json.dumps(item["findings"]), id=review_id)
        audit(db, user["tenant_id"], user["id"], f"decision_{body.status}", finding_id)
    return {"ok": True}


@api.post("/reviews/{review_id}/complete")
def complete(review_id: str, body: Version, user=Depends(lawyer)):
    with tx(user["tenant_id"]) as db:
        item = review(db, review_id, user, lock=True)
        check_edit(item, body.version)
        if any(not f.get("decisions") for f in item["findings"]):
            raise HTTPException(409, "请先记录每条建议的处理状态")
        run(db, "UPDATE reviews SET state='completed',completed_at=now(),version=version+1 WHERE id=:id", id=review_id)
        audit(db, user["tenant_id"], user["id"], "complete_review", review_id)
    return {"ok": True}


@api.delete("/workspaces/{review_id}", status_code=202)
def delete_workspace(review_id: str, user=Depends(lawyer)):
    with tx(user["tenant_id"]) as db:
        item = review(db, review_id, user, owner=True, lock=True, include_deleted=True)
        if item["state"] not in {"deleting","deleted"}:
            files.record_deletion(user["tenant_id"], review_id)
            run(db, "UPDATE reviews SET state='deleting' WHERE id=:id", id=review_id)
            run(db, "UPDATE usage SET reserved=0 WHERE id=:id AND units=0", id=review_id)
            run(db, "UPDATE usage SET reserved=0 WHERE target=:target AND kind='parse' AND units=0",
                target=review_id)
            job(db, user["tenant_id"], review_id, "delete")
            audit(db, user["tenant_id"], user["id"], "delete_requested", review_id)
        return {"deletion_task_id": review_id}


@api.get("/deletions/{review_id}")
def deletion(review_id: str, user=Depends(lawyer)):
    with tx(user["tenant_id"]) as db:
        item = review(db, review_id, user, owner=True, include_deleted=True)
        return {"state": item["state"], "error": item["error"]}


class ExportInput(BaseModel):
    format: Literal["docx","pdf"]


@api.post("/reviews/{review_id}/exports", status_code=202)
def export(review_id: str, body: ExportInput, user=Depends(lawyer)):
    with tx(user["tenant_id"]) as db:
        item = review(db, review_id, user, lock=True)
        if item["state"] != "completed":
            raise HTTPException(409, "请先完成律师复核")
        existing = one(db, """SELECT id FROM exports WHERE review_id=:review AND format=:format
                              AND state IN ('queued','ready')""", review=review_id, format=body.format)
        if existing:
            return existing
        id_ = uid()
        run(db, """INSERT INTO exports(id,tenant_id,review_id,format,state)
                   VALUES (:id,:tenant,:review,:format,'queued')""",
            id=id_, tenant=user["tenant_id"], review=review_id, format=body.format)
        job(db, user["tenant_id"], id_, "export")
        audit(db, user["tenant_id"], user["id"], "create_export", review_id)
        return {"id": id_}


@api.get("/exports/{export_id}")
def export_status(export_id: str, download: bool = False, user=Depends(lawyer)):
    with tx(user["tenant_id"]) as db:
        item = one(db, "SELECT * FROM exports WHERE id=:id", id=export_id)
        if not item:
            raise HTTPException(404, "报告不存在")
        review(db, item["review_id"], user, lock=download)
        if not download:
            return item
        if item["state"] != "ready":
            raise HTTPException(409, "报告尚未生成")
        data = files.get(f"{user['tenant_id']}/{item['review_id']}/{export_id}")
        audit(db, user["tenant_id"], user["id"], "download_report", export_id)
    ext = item["format"]
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="review.{ext}"'})


class RuleInput(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    content: str = Field(min_length=1, max_length=30000)
    category: Literal["nda","purchase","all"]
    version: str = Field(min_length=1, max_length=50)
    authorized: Literal[True]


@api.get("/knowledge-sources")
def knowledge(user=Depends(lawyer)):
    with tx(user["tenant_id"]) as db:
        return rows(db, """SELECT id,tenant_id,name,content,category,version,url,issuer,reference,replaces,active,
                                  source_filename,source_sha256
                           FROM knowledge ORDER BY active DESC,name LIMIT 100""") 


@api.post("/rule-sets", status_code=201)
def create_rule(body: RuleInput, user=Depends(manager)):
    tenant, id_ = user["tenant_id"], uid()
    with tx(tenant) as db:
        run(db, """INSERT INTO knowledge(id,tenant_id,name,content,category,version,created_by)
                   VALUES (:id,:tenant,:name,:content,:category,:version,:actor)""",
            id=id_, tenant=tenant, actor=user["id"], **body.model_dump(exclude={"authorized"}))
        job(db, tenant, id_, "index")
        audit(db, tenant, user["id"], "create_rule", id_)
    return {"id": id_}


@api.post("/rule-sets/upload", status_code=201)
async def upload_rule(name: str = Form(min_length=1, max_length=150),
                      version: str = Form(min_length=1, max_length=50),
                      category: Literal["nda", "purchase", "all"] = Form(),
                      authorized: bool = Form(),
                      file: UploadFile = File(), user=Depends(manager)):
    if not authorized:
        raise HTTPException(400, "请确认已获授权上传和处理此规则")
    filename = Path((file.filename or "").replace("\\", "/")).name
    if not filename or Path(filename).suffix.lower() not in {".pdf", ".docx"}:
        raise HTTPException(400, "仅支持文字版 PDF 或 DOCX 规则文件")
    data = await file.read(files.LIMIT + 1)
    if len(data) > files.LIMIT:
        raise HTTPException(413, "规则文件不能超过 50 MB")
    try:
        _, sections = files.inspect(filename, data)
    except ValueError as error:
        raise HTTPException(400, str(error) or "规则文件无法读取") from error
    except Exception as error:
        raise HTTPException(400, "规则文件无法读取，请确认文件未损坏") from error
    content = "\n\n".join(
        (f"[第 {section['page']} 页]\n" if section.get("page") else "") + section["text"]
        for section in sections if section["text"].strip()
    )
    if not content.strip() or len(content) > 30000:
        raise HTTPException(400, "规则正文为空或超过 3 万字符，请拆分文件后上传")

    tenant, id_ = user["tenant_id"], uid()
    digest = hashlib.sha256(data).hexdigest()
    suffix = Path(filename).suffix.lower()
    source_key = f"{tenant}/knowledge/{id_}/source{suffix}"
    try:
        files.put(source_key, data)
        with tx(tenant) as db:
            run(db, """INSERT INTO knowledge(id,tenant_id,name,content,category,version,created_by,
                          source_key,source_filename,source_sha256)
                       VALUES (:id,:tenant,:name,:content,:category,:version,:actor,:source_key,:filename,:sha256)""",
                id=id_, tenant=tenant, name=name.strip(), content=content, category=category,
                version=version.strip(), actor=user["id"], source_key=source_key,
                filename=filename[:255], sha256=digest)
            job(db, tenant, id_, "index")
            audit(db, tenant, user["id"], "upload_rule", id_)
    except Exception:
        try:
            files.delete(source_key)
        except Exception:
            log.exception("Unable to remove orphan rule source %s", id_)
        raise
    return {"id": id_, "source_filename": filename, "source_sha256": digest}


@api.get("/knowledge-sources/{knowledge_id}/source")
def download_rule_source(knowledge_id: str, user=Depends(lawyer)):
    with tx(user["tenant_id"]) as db:
        item = one(db, """SELECT source_key,source_filename FROM knowledge
                         WHERE id=:id AND tenant_id=:tenant AND source_key IS NOT NULL""",
                   id=knowledge_id, tenant=user["tenant_id"])
        if not item:
            raise HTTPException(404, "规则原文件不存在")
        data = files.get(item["source_key"])
        audit(db, user["tenant_id"], user["id"], "download_rule_source", knowledge_id)
    safe_name = quote(item["source_filename"] or "rule.docx", safe="")
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{safe_name}"})


@api.patch("/rule-sets/{rule_id}")
def toggle_rule(rule_id: str, body: MemberInput, user=Depends(manager)):
    with tx(user["tenant_id"]) as db:
        if not one(db, """UPDATE knowledge SET active=:active WHERE id=:id AND tenant_id=:tenant RETURNING id""",
                   active=body.active, id=rule_id, tenant=user["tenant_id"]):
            raise HTTPException(404, "规则不存在")
        audit(db, user["tenant_id"], user["id"], "update_rule", rule_id)
    return {"ok": True}


class ParseSettlement(BaseModel):
    pages: int = Field(ge=0, le=100000)
    actual: Decimal = Field(ge=0, le=1000000, decimal_places=4)


@api.get("/admin/parser-ledger")
def parser_ledger(user=Depends(platform)):
    with tx(platform=True) as db:
        return rows(db, """SELECT u.id,u.tenant_id,t.name,u.target,u.period,u.reserved,u.units,
                           u.estimated,u.actual,u.vendor_id AS task_id
                           FROM usage u JOIN tenants t ON t.id=u.tenant_id
                           WHERE u.kind='parse' ORDER BY u.period DESC,u.id LIMIT 300""")


@api.patch("/admin/parser-ledger/{entry_id}")
def settle_parser(entry_id: str, body: ParseSettlement, user=Depends(platform)):
    with tx(platform=True) as db:
        entry = one(db, "SELECT tenant_id,period FROM usage WHERE id=:id AND kind='parse'", id=entry_id)
        if not entry:
            raise HTTPException(404, "解析记录不存在")
        run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:period,3))", period=entry["period"])
        run(db, """UPDATE usage SET units=:pages,reserved=0,estimated=0,actual=:actual
                   WHERE id=:id""", id=entry_id, pages=body.pages, actual=body.actual)
        audit(db, entry["tenant_id"], user["id"], "settle_parser", entry_id)
    return {"ok": True}


@app.exception_handler(IntegrityError)
async def conflict(request, error):
    return JSONResponse(status_code=409, content={"detail": "数据冲突，请刷新后重试"})


@app.exception_handler(RequestValidationError)
async def invalid_input(request, error):
    return JSONResponse(status_code=422, content={"detail": "输入格式不正确，请检查必填字段和长度限制"})


app.include_router(api)

