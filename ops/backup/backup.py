"""Local scheduled PostgreSQL + MinIO backup and guarded restore commands."""

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path, PurePosixPath

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError


LOG = logging.getLogger("agentlaw.backup")
BACKUP_DIR = Path(os.getenv("BACKUP_DIR", "/backups"))
JOURNAL_DIR = Path(os.getenv("DELETION_JOURNAL_DIR", "/deletion-journal"))
BUCKET = os.getenv("S3_BUCKET", "agentlaw-private")
RETENTION_DAYS = int(os.getenv("BACKUP_RETENTION_DAYS", "30"))
INTERVAL_SECONDS = int(os.getenv("BACKUP_INTERVAL_SECONDS", "86400"))
SNAPSHOT_RE = re.compile(r"^\d{8}T\d{6}Z$")


def storage_client():
    return boto3.client(
        "s3", endpoint_url=os.environ["S3_URL"],
        aws_access_key_id=os.environ["S3_USER"],
        aws_secret_access_key=os.environ["S3_PASSWORD"],
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}),
    )


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def object_path(root, key):
    relative = PurePosixPath(key)
    if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
        raise ValueError("对象存储包含不安全的对象键")
    root = root.resolve()
    path = (root / Path(*relative.parts)).resolve()
    if not path.is_relative_to(root):
        raise ValueError("对象键超出备份目录")
    return path


def ensure_bucket(storage):
    try:
        storage.head_bucket(Bucket=BUCKET)
    except ClientError as error:
        if error.response.get("ResponseMetadata", {}).get("HTTPStatusCode") != 404:
            raise
        storage.create_bucket(Bucket=BUCKET)


def copy_objects_to_backup(storage, target):
    records = []
    paginator = storage.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=BUCKET):
        for item in page.get("Contents", []):
            key = item["Key"]
            path = object_path(target, key)
            path.parent.mkdir(parents=True, exist_ok=True)
            with storage.get_object(Bucket=BUCKET, Key=key)["Body"] as source, path.open("wb") as output:
                shutil.copyfileobj(source, output, 1024 * 1024)
            records.append({"key": key, "size": path.stat().st_size, "sha256": digest(path)})
    return records


def copy_local_journal(target):
    files = []
    if not JOURNAL_DIR.exists():
        return files
    for source in JOURNAL_DIR.glob("*/*"):
        if not source.is_file():
            continue
        tenant, workspace = source.parent.name, source.name
        if not re.fullmatch(r"[0-9a-fA-F-]{36}", tenant) or not re.fullmatch(r"[0-9a-fA-F-]{36}", workspace):
            continue
        destination = target / tenant / workspace
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, destination)
        files.append({"tenant_id": tenant, "target_id": workspace, "sha256": digest(destination)})
    return files


def prune_backups(now=None):
    cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=RETENTION_DAYS)
    for path in BACKUP_DIR.iterdir():
        if not path.is_dir() or not SNAPSHOT_RE.fullmatch(path.name):
            continue
        created = datetime.strptime(path.name, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        if created < cutoff:
            shutil.rmtree(path)
            LOG.info("expired backup removed name=%s", path.name)


def create_backup():
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    final = BACKUP_DIR / stamp
    partial = BACKUP_DIR / ("." + stamp + ".partial")
    partial.mkdir()
    try:
        dump_path = partial / "database.dump"
        subprocess.run([
            "pg_dump", "--format=custom", "--no-owner", "--no-acl",
            "--file", str(dump_path),
        ], check=True)
        storage = storage_client()
        ensure_bucket(storage)
        objects = copy_objects_to_backup(storage, partial / "objects")
        journal = copy_local_journal(partial / "deletion-journal")
        manifest = {
            "format": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "database_file": "database.dump",
            "database_sha256": digest(dump_path),
            "object_count": len(objects),
            "objects": objects,
            "local_deletion_marker_count": len(journal),
            "local_deletion_markers": journal,
        }
        manifest_path = partial / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(partial, final)
        prune_backups()
        LOG.info("backup completed name=%s objects=%s", stamp, len(objects))
        print(stamp, flush=True)
        return stamp
    except Exception:
        shutil.rmtree(partial, ignore_errors=True)
        raise


def validate_snapshot(snapshot):
    if not SNAPSHOT_RE.fullmatch(snapshot):
        raise ValueError("快照名称格式无效")
    root = BACKUP_DIR / snapshot
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise ValueError("快照不存在或未完整生成")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("format") != 1:
        raise ValueError("不支持的备份格式")
    dump_path = root / manifest["database_file"]
    if not dump_path.is_file() or digest(dump_path) != manifest["database_sha256"]:
        raise ValueError("数据库备份文件校验失败")
    for item in manifest["objects"]:
        path = object_path(root / "objects", item["key"])
        if not path.is_file() or path.stat().st_size != item["size"] or digest(path) != item["sha256"]:
            raise ValueError(f"对象文件校验失败：{item['key']}")
    for item in manifest["local_deletion_markers"]:
        key = f"{item['tenant_id']}/{item['target_id']}"
        path = object_path(root / "deletion-journal", key)
        if not path.is_file() or digest(path) != item["sha256"]:
            raise ValueError(f"删除日志校验失败：{key}")
    return root, manifest


def restore_snapshot(snapshot, confirmed):
    if not confirmed:
        raise ValueError("恢复会覆盖当前数据库和对象桶；确认后添加 --confirm")
    root, manifest = validate_snapshot(snapshot)
    LOG.warning("destructive restore started snapshot=%s", snapshot)

    subprocess.run([
        "pg_restore", "--clean", "--if-exists", "--no-owner", "--no-acl",
        "--exit-on-error", "--dbname", os.getenv("PGDATABASE", "agentlaw"),
        str(root / manifest["database_file"]),
    ], check=True)

    storage = storage_client()
    ensure_bucket(storage)
    paginator = storage.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=BUCKET):
        keys = [{"Key": item["Key"]} for item in page.get("Contents", [])]
        for start in range(0, len(keys), 1000):
            storage.delete_objects(Bucket=BUCKET, Delete={"Objects": keys[start:start + 1000], "Quiet": True})
    for item in manifest["objects"]:
        source = object_path(root / "objects", item["key"])
        storage.upload_file(str(source), BUCKET, item["key"])

    for item in manifest["local_deletion_markers"]:
        tenant, target = item["tenant_id"], item["target_id"]
        source = object_path(root / "deletion-journal", f"{tenant}/{target}")
        destination = JOURNAL_DIR / tenant / target
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            shutil.copyfile(source, destination)
        storage.upload_file(str(destination), BUCKET, f"deletion-journal/{tenant}/{target}")

    # Restore the newest local deletion journal after object-store rollback.
    # The separate volume is intentionally not replaced by this snapshot.
    if JOURNAL_DIR.exists():
        for source in JOURNAL_DIR.glob("*/*"):
            if source.is_file():
                tenant, target = source.parent.name, source.name
                if re.fullmatch(r"[0-9a-fA-F-]{36}", tenant) and re.fullmatch(r"[0-9a-fA-F-]{36}", target):
                    storage.upload_file(str(source), BUCKET, f"deletion-journal/{tenant}/{target}")
    LOG.warning("backup restore data loaded; replay deletion journal before serving traffic")
    print(f"Restored {snapshot}. Keep API and Worker stopped; run app.replay_deletions before restarting them.", flush=True)


def verify_snapshot(snapshot):
    _, manifest = validate_snapshot(snapshot)
    print(json.dumps({"snapshot": snapshot, "valid": True,
                      "created_at": manifest["created_at"],
                      "object_count": manifest["object_count"],
                      "deletion_markers": manifest["local_deletion_marker_count"]}, ensure_ascii=False))


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("create")
    commands.add_parser("schedule")
    verify = commands.add_parser("verify")
    verify.add_argument("snapshot")
    restore = commands.add_parser("restore")
    restore.add_argument("snapshot")
    restore.add_argument("--confirm", action="store_true")
    args = parser.parse_args()
    if args.command == "create":
        create_backup()
    elif args.command == "verify":
        verify_snapshot(args.snapshot)
    elif args.command == "restore":
        restore_snapshot(args.snapshot, args.confirm)
    else:
        while True:
            try:
                create_backup()
                time.sleep(max(60, INTERVAL_SECONDS))
            except Exception as error:
                LOG.error("scheduled backup failed exception=%s", type(error).__name__)
                time.sleep(max(60, min(3600, INTERVAL_SECONDS)))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        LOG.error("backup operation failed exception=%s", type(error).__name__)
        sys.exit(1)
