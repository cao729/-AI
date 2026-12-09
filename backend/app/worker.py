import json
import io
import logging
import os
import time
import zipfile
from datetime import datetime, timezone

import pika

from . import files, providers, reports
from .db import audit, month, one, rows, run, tx, uid

log = logging.getLogger("agentlaw.worker")
QUEUE = "agentlaw.jobs"
ACTIVE = {"parsing", "generating"}


class Stopped(Exception):
    pass


def locked_review(db, id_):
    return one(db, "SELECT * FROM reviews WHERE id=:id FOR UPDATE", id=id_)


def active(item):
    if not item or item["state"] not in ACTIVE:
        raise Stopped()


def reservation(item, job_id):
    tenant, target = item["tenant_id"], item["id"]
    with tx(tenant) as db:
        active(locked_review(db, target))
        carried = one(db, """SELECT * FROM usage WHERE target=:target AND kind='parse'
                             AND reserved>0 ORDER BY id LIMIT 1""", target=target)
        if carried:
            return carried["id"], carried["vendor_id"]
        if providers.MODE != "mineru":
            raise providers.ServiceError("文档解析模式配置无效")
        period, pages = month(), item["page_count"]
        run(db, "SELECT pg_advisory_xact_lock(hashtextextended(:period,3))", period=period)
        limit = one(db, "SELECT page_limit FROM tenants WHERE id=:id FOR UPDATE", id=tenant)["page_limit"]
        usage = one(db, """SELECT coalesce(sum(units+reserved),0) total,
                           coalesce(sum(units+reserved) FILTER(WHERE tenant_id=:tenant),0) local
                           FROM usage WHERE period=:period AND kind='parse'""", period=period, tenant=tenant)
        if usage["total"] + pages > 2400 or usage["local"] + pages > limit:
            raise providers.ServiceError("本月解析页额度不足，可粘贴关键条款")
        run(db, """INSERT INTO usage(id,tenant_id,target,period,kind,reserved,estimated)
                   VALUES (:id,:tenant,:target,:period,'parse',:pages,0)""",
            id=job_id, tenant=tenant, target=target, period=period, pages=pages)
        return job_id, None


def parse(item, job_id, still_active):
    data = files.get(item["object_key"])
    if providers.MODE == "demo":
        return providers.parse_local(item, data), None, None
    if providers.MODE != "mineru":
        raise providers.ServiceError("文档解析模式配置无效")
    tenant = item["tenant_id"]
    reservation_id, task_id = reservation(item, job_id)
    if not task_id:
        task_id = providers.submit_document(item, data)
        with tx(tenant) as db:
            run(db, "UPDATE usage SET vendor_id=:task WHERE id=:id", task=task_id, id=reservation_id)
    try:
        sections, pages = providers.read_document(task_id, still_active)
    except Stopped:
        providers.cancel_document(task_id)
        raise
    if isinstance(pages, int) and pages > 100:
        raise providers.ServiceError("DOCX 超过 100 页，请拆分后提交")
    # MinerU is self-hosted: charge quota by parsed pages, with no supplier invoice.
    actual_pages = pages if pages > 0 else item["page_count"]
    with tx(tenant) as db:
        run(db, "UPDATE usage SET reserved=0,units=:pages,estimated=0,actual=NULL WHERE id=:id",
            pages=actual_pages, id=reservation_id)
    return sections, actual_pages, reservation_id


def review_job(entry):
    tenant, target = entry["tenant_id"], entry["target"]
    stage = "parse"
    try:
        with tx(tenant) as db:
            item = locked_review(db, target)
            if not item or item["state"] not in {"queued", *ACTIVE}:
                return
            if item["source"] or item["sections"]:
                stage = "generate"
            run(db, "UPDATE reviews SET state=:state WHERE id=:id",
                state="parsing" if stage == "parse" else "generating", id=target)
        def still_active():
            with tx(tenant) as db:
                active(locked_review(db, target))

        if item["sections"]:
            sections = item["sections"]
        elif item["source"]:
            sections = providers.number_sections([{"text": item["source"],"page": None}])
        else:
            parsed, parsed_pages, parse_usage_id = parse(item, entry["id"], still_active)
            sections = providers.number_sections(parsed)
        with tx(tenant) as db:
            active(locked_review(db, target))
            run(db, "UPDATE reviews SET state='generating',sections=CAST(:data AS jsonb) WHERE id=:id",
                id=target, data=json.dumps(sections, default=str))
        stage = "generate"

        def record_usage(input_, output):
            with tx(tenant) as db:
                run(db, """INSERT INTO usage(id,tenant_id,target,period,kind,units,tokens_in,tokens_out)
                           VALUES (:id,:tenant,:target,:period,'model',1,:input,:output)""",
                    id=uid(), tenant=tenant, target=target, period=month(), input=input_, output=output)

        findings, metadata = providers.generate(item, sections, still_active, record_usage)
        with tx(tenant) as db:
            active(locked_review(db, target))
            run(db, """UPDATE reviews SET state='ready',findings=CAST(:findings AS jsonb),
                       analysis=CAST(:metadata AS jsonb),version=version+1 WHERE id=:id""",
                id=target, findings=json.dumps(findings), metadata=json.dumps(metadata))
            run(db, "UPDATE usage SET reserved=0,units=1 WHERE id=:id AND units=0", id=target)
            audit(db, tenant, item["owner"], "ai_result_saved", target)
    except Stopped:
        return
    except Exception as error:
        log.warning("review failed id=%s stage=%s exception=%s", target, stage, type(error).__name__)
        public = str(error) if isinstance(error, providers.ServiceError) else "服务请求未完成，请重试或联系管理员"
        with tx(tenant) as db:
            changed = one(db, """UPDATE reviews SET state=:state,error=:error,version=version+1
                                 WHERE id=:id AND state IN ('parsing','generating') RETURNING id""",
                          state="parse_failed" if stage == "parse" else "generation_failed", id=target, error=public)
            if changed:
                run(db, "UPDATE usage SET reserved=0 WHERE id=:id AND units=0", id=target)
                run(db, "UPDATE usage SET reserved=0 WHERE target=:target AND kind='parse' AND units=0",
                    target=target)


def export_job(entry):
    tenant, id_ = entry["tenant_id"], entry["target"]
    try:
        with tx(tenant) as db:
            export = one(db, "SELECT * FROM exports WHERE id=:id", id=id_)
            if not export or export["state"] != "queued":
                return
            item = locked_review(db, export["review_id"])
            if not item or item["state"] != "completed":
                return
            data = reports.render(item, export["format"])
            files.put(f"{tenant}/{item['id']}/{id_}", data)
            run(db, "UPDATE exports SET state='ready' WHERE id=:id", id=id_)
    except Exception as error:
        log.warning("export failed id=%s exception=%s", id_, type(error).__name__)
        with tx(tenant) as db:
            run(db, "UPDATE exports SET state='failed' WHERE id=:id", id=id_)


def tenant_export_job(entry):
    tenant, export_id = entry["tenant_id"], entry["target"]
    try:
        with tx(tenant) as db:
            request = one(db, "SELECT * FROM tenant_data_exports WHERE id=:id FOR UPDATE", id=export_id)
            if not request or request["state"] != "queued":
                return
            if request["expires_at"] <= datetime.now(timezone.utc):
                run(db, "UPDATE tenant_data_exports SET state='expired' WHERE id=:id", id=export_id)
                return
            tenant_record = one(db, "SELECT id,name FROM tenants WHERE id=:id", id=tenant)
            members = rows(db, """SELECT id,email,role,tenant_admin,active
                                  FROM users WHERE tenant_id=:tenant ORDER BY email""", tenant=tenant)
            reviews = rows(db, """SELECT id,owner,title,category,state,goal,counterparty,background,scope,
                                filename,object_key,fingerprint,page_count,source,sections,findings,analysis,prior_id,
                                created_at,completed_at,expires_at
                                FROM reviews WHERE tenant_id=:tenant ORDER BY created_at""", tenant=tenant)
            rules = rows(db, """SELECT id,name,content,category,version,url,issuer,reference,replaces,
                              active,created_by,source_filename,source_sha256
                              FROM knowledge WHERE tenant_id=:tenant ORDER BY created_by,name""", tenant=tenant)
            usage = rows(db, """SELECT target,period,kind,reserved,units,estimated,actual,tokens_in,tokens_out
                               FROM usage WHERE tenant_id=:tenant ORDER BY period,kind""", tenant=tenant)
            audit_rows = rows(db, """SELECT actor,action,target,created_at FROM audit
                                    WHERE tenant_id=:tenant ORDER BY id""", tenant=tenant)
            reports_rows = rows(db, """SELECT id,review_id,format,state FROM exports
                                     WHERE tenant_id=:tenant AND state='ready'""", tenant=tenant)
            originals = [(item["id"], item["filename"] or "contract", files.get(item["object_key"]))
                         for item in reviews if item["object_key"]]
            reports_data = [(f"{item['review_id']}/{item['id']}.{item['format']}",
                             files.get(f"{tenant}/{item['review_id']}/{item['id']}"))
                            for item in reports_rows]

        manifest_reviews = []
        for item in reviews:
            record = {key: value for key, value in item.items() if key != "object_key"}
            if item["object_key"]:
                suffix = ".pdf" if (item["filename"] or "").lower().endswith(".pdf") else ".docx"
                record["original_export_path"] = f"originals/{item['id']}{suffix}"
            manifest_reviews.append(record)
        manifest = {"tenant": tenant_record, "members": members, "reviews": manifest_reviews,
                    "internal_rules": rules, "usage": usage, "audit_events": audit_rows,
                    "generated_at": datetime.now(timezone.utc).isoformat(),
                    "scope": "tenant metadata, contract originals and derived data, reports, rules, usage and audit metadata"}
        archive_buffer = io.BytesIO()
        with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("data.json", json.dumps(manifest, ensure_ascii=False, default=str, indent=2))
            for review_id, filename, data in originals:
                suffix = ".pdf" if filename.lower().endswith(".pdf") else ".docx"
                archive.writestr(f"originals/{review_id}{suffix}", data)
            for filename, data in reports_data:
                archive.writestr(f"reports/{filename}", data)
        object_key = f"{tenant}/tenant-exports/{export_id}.zip"
        files.put(object_key, archive_buffer.getvalue())
        with tx(tenant) as db:
            updated = run(db, """UPDATE tenant_data_exports SET state='ready',object_key=:key
                                WHERE id=:id AND state='queued' AND expires_at>now()""",
                          key=object_key, id=export_id).rowcount
        if not updated:
            files.delete(object_key)
    except Exception as error:
        log.warning("tenant export failed id=%s exception=%s", export_id, type(error).__name__)
        with tx(tenant) as db:
            run(db, """UPDATE tenant_data_exports SET state='failed',error='导出生成失败，请重试'
                       WHERE id=:id AND state='queued'""", id=export_id)


def delete_job(entry):
    tenant, target = entry["tenant_id"], entry["target"]
    with tx(tenant) as db:
        item = locked_review(db, target)
        if not item or item["state"] != "deleting":
            return
        files.record_deletion(tenant, target)
        if item["object_key"]:
            files.delete(item["object_key"])
        for export in rows(db, "SELECT id FROM exports WHERE review_id=:id", id=target):
            files.delete(f"{tenant}/{target}/{export['id']}")
        run(db, "DELETE FROM exports WHERE review_id=:id", id=target)
        run(db, """UPDATE reviews SET title='已删除',goal='',counterparty='',background='',scope='',
                   filename=NULL,object_key=NULL,fingerprint=NULL,source=NULL,sections=NULL,
                   findings='[]',analysis='{}',state='deleted',error=NULL WHERE id=:id""", id=target)
        audit(db, tenant, item["owner"], "delete_completed", target)


def index_job(entry):
    tenant = entry["tenant_id"]
    with tx(tenant) as db:
        item = one(db, "SELECT content FROM knowledge WHERE tenant_id=:tenant AND id=:id",
                   tenant=tenant, id=entry["target"])
    if item:
        providers.index_knowledge(tenant, entry["target"], item["content"])


handlers = {"review": review_job, "export": export_job, "tenant_export": tenant_export_job,
            "delete": delete_job, "index": index_job}


def maintenance():
    expired_exports = []
    with tx(platform=True) as db:
        tenants = rows(db, "SELECT id FROM tenants")
        expired_exports = rows(db, """SELECT id,tenant_id,object_key FROM tenant_data_exports
                                      WHERE expires_at<=now() AND state IN ('queued','ready')""")
        run(db, "DELETE FROM sessions WHERE expires_at<=now()")
        run(db, "DELETE FROM auth_links WHERE expires_at<now()-interval '7 days'")
        run(db, "DELETE FROM audit WHERE created_at<now()-interval '180 days'")
        run(db, """DELETE FROM usage WHERE reserved=0 AND period <
                   to_char(now() AT TIME ZONE 'Asia/Shanghai'-interval '180 days','YYYY-MM')""")
        run(db, "DELETE FROM tenant_data_exports WHERE expires_at<now()-interval '180 days'")
    for export in expired_exports:
        if export["object_key"]:
            try:
                files.delete(export["object_key"])
            except Exception:
                log.warning("expired tenant export cleanup failed id=%s", export["id"])
        with tx(export["tenant_id"]) as db:
            run(db, """UPDATE tenant_data_exports SET state='expired',object_key=NULL
                       WHERE id=:id""", id=export["id"])
    for tenant in tenants:
        with tx(tenant["id"]) as db:
            for item in rows(db, """UPDATE reviews SET state='deleting' WHERE expires_at<=now()
                               AND state NOT IN ('deleted','deleting') RETURNING id"""):
                run(db, "UPDATE usage SET reserved=0 WHERE id=:id AND units=0", id=item["id"])
                run(db, "UPDATE usage SET reserved=0 WHERE target=:target AND kind='parse' AND units=0",
                    target=item["id"])
                run(db, """INSERT INTO jobs(id,tenant_id,target,kind)
                           VALUES (:id,:tenant,:target,'delete')""", id=uid(), tenant=tenant["id"], target=item["id"])


def dispatch(channel):
    with tx(platform=True) as db:
        pending = rows(db, """SELECT id FROM jobs WHERE state='ready' OR
                          (state='published' AND updated_at < now()-interval '2 minutes') OR
                          (state='working' AND updated_at < now()-interval '1 hour')
                          ORDER BY updated_at LIMIT 25 FOR UPDATE SKIP LOCKED""")
        for item in pending:
            channel.basic_publish("", QUEUE, item["id"].encode(), mandatory=True,
                                  properties=pika.BasicProperties(delivery_mode=2))
            run(db, "UPDATE jobs SET state='published',updated_at=now() WHERE id=:id", id=item["id"])


def consume(channel):
    method, _, body = channel.basic_get(QUEUE)
    if not method:
        return False
    id_ = body.decode()
    with tx(platform=True) as db:
        entry = one(db, """UPDATE jobs SET state='working',updated_at=now()
                           WHERE id=:id AND state IN ('ready','published') RETURNING *""", id=id_)
    if entry:
        try:
            handlers[entry["kind"]](entry)
            state = "done"
        except Exception as error:
            log.error("job failed id=%s kind=%s exception=%s", id_, entry["kind"], type(error).__name__)
            state = "working" if entry["kind"] in {"delete","index"} else "failed"
        with tx(platform=True) as db:
            run(db, """UPDATE jobs SET state=:state,updated_at=CASE WHEN :state='working'
                       THEN now()-interval '59 minutes' ELSE now() END WHERE id=:id""", id=id_, state=state)
    channel.basic_ack(method.delivery_tag)
    return True


def main():
    logging.basicConfig(level=logging.INFO)
    last_maintenance = 0
    while True:
        connection = None
        try:
            parameters = pika.URLParameters(os.environ["AMQP_URL"])
            parameters.heartbeat = 0
            connection = pika.BlockingConnection(parameters)
            channel = connection.channel()
            channel.queue_declare(queue=QUEUE, durable=True)
            channel.confirm_delivery()
            while True:
                now = time.monotonic()
                if now - last_maintenance > 60:
                    maintenance()
                    last_maintenance = now
                dispatch(channel)
                if not consume(channel):
                    connection.sleep(1)
        except Exception as error:
            log.warning("worker reconnecting: %s", type(error).__name__)
            time.sleep(3)
        finally:
            if connection and connection.is_open:
                connection.close()


if __name__ == "__main__":
    main()

