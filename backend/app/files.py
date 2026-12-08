import io
import json
import os
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

import boto3
from botocore.exceptions import ClientError
from botocore.config import Config
from docx import Document
from pypdf import PdfReader

LIMIT = 50 * 1024 * 1024
BUCKET = os.getenv("S3_BUCKET", "agentlaw-private")
DELETION_JOURNAL_DIR = Path(os.getenv("DELETION_JOURNAL_DIR", "/deletion-journal"))


def client():
    return boto3.client("s3", endpoint_url=os.environ["S3_URL"],
                        aws_access_key_id=os.environ["S3_USER"],
                        aws_secret_access_key=os.environ["S3_PASSWORD"], region_name="us-east-1",
                        config=Config(s3={"addressing_style": "path"},
                                      request_checksum_calculation="when_required",
                                      response_checksum_validation="when_required"))


def put(key, value):
    storage = client()
    try:
        storage.head_bucket(Bucket=BUCKET)
    except ClientError as error:
        if error.response["Error"]["Code"] not in {"404", "NoSuchBucket"}:
            raise
        try:
            storage.create_bucket(Bucket=BUCKET)
        except storage.exceptions.BucketAlreadyOwnedByYou:
            pass
    storage.put_object(Bucket=BUCKET, Key=key, Body=value)


def get(key):
    with client().get_object(Bucket=BUCKET, Key=key)["Body"] as stream:
        return stream.read()


def delete(key):
    client().delete_object(Bucket=BUCKET, Key=key)


def record_deletion(tenant, target):
    # Keep an append-only copy outside PostgreSQL and outside the object-store
    # snapshot so restoring an older DB/object backup cannot resurrect a deleted
    # workspace. UUID validation also makes the mounted journal path safe.
    tenant_id, target_id = str(UUID(tenant)), str(UUID(target))
    key = f"deletion-journal/{tenant_id}/{target_id}"
    marker = json.dumps({"tenant_id": tenant_id, "target_id": target_id,
                         "deleted_at": datetime.now(timezone.utc).isoformat()}).encode()
    local_path = DELETION_JOURNAL_DIR / tenant_id / target_id
    local_path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".deletion-", dir=local_path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(marker)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, local_path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
    put(key, marker)


def deletion_markers():
    markers = set()
    if DELETION_JOURNAL_DIR.exists():
        for path in DELETION_JOURNAL_DIR.glob("*/*"):
            try:
                markers.add((str(UUID(path.parent.name)), str(UUID(path.name))))
            except ValueError:
                continue
    storage = client()
    for page in storage.get_paginator("list_objects_v2").paginate(
            Bucket=BUCKET, Prefix="deletion-journal/"):
        for item in page.get("Contents", []):
            parts = item["Key"].split("/")
            if len(parts) != 3:
                continue
            try:
                markers.add((str(UUID(parts[1])), str(UUID(parts[2]))))
            except ValueError:
                continue
    return markers


def inspect(filename, data):
    suffix = Path(filename).suffix.lower()
    if suffix not in (".pdf", ".docx") or not data or len(data) > LIMIT:
        raise ValueError("仅支持 50 MB 以内的文字版 PDF 或 DOCX")
    if suffix == ".pdf":
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted or not 1 <= len(reader.pages) <= 100:
            raise ValueError("请上传未加密、100 页以内的 PDF")
        sections = [{"page": i, "text": page.extract_text() or ""} for i, page in enumerate(reader.pages, 1)]
        if any(not item["text"].strip() for item in sections):
            raise ValueError("PDF 含无文本层页面，请上传文字版或粘贴关键条款")
        return len(sections), sections
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(item.file_size for item in archive.infolist()) > LIMIT * 2:
            raise ValueError("文件解压后体积超出限制")
    document = Document(io.BytesIO(data))
    sections = [{"page": None, "text": item.text} for item in document.paragraphs if item.text.strip()]
    for table in document.tables:
        sections.append({"page": None, "text": "\n".join(" | ".join(cell.text for cell in row.cells)
                                                          for row in table.rows)})
    if not any(item["text"].strip() for item in sections):
        raise ValueError("DOCX 无可复制正文，请上传文字版或粘贴关键条款")
    return 100, sections

