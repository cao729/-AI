"""Load reviewer-approved, versioned official sources into the shared knowledge base."""
import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlparse

import httpx
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import create_engine, text


class Law(BaseModel):
    id: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=250)
    content: str = Field(min_length=1, max_length=30000)
    version: str = Field(min_length=1, max_length=100)
    issuer: str = Field(min_length=1, max_length=200)
    reference: str = Field(min_length=1, max_length=200)
    url: HttpUrl
    replaces: str | None = None
    active: bool = True
    category: str = "all"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--embedding-url")
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    if not manifest.get("approved_by") or not manifest.get("approved_at"):
        parser.error("manifest must include approved_by and approved_at")
    records = [Law.model_validate(item) for item in manifest["items"]]
    engine = create_engine(os.environ["OWNER_URL"])
    with engine.begin() as db:
        for item in records:
            url = urlparse(str(item.url))
            if url.scheme != "https" or not url.hostname or not url.hostname.endswith((".gov.cn", ".npc.gov.cn")):
                parser.error(f"{item.id}: expected an official HTTPS source")
            if item.category not in {"all","nda","purchase"}:
                parser.error(f"{item.id}: invalid contract category")
            vector = None
            if args.embedding_url:
                result = httpx.post(args.embedding_url.rstrip("/") + "/embed",
                                    json={"text":item.content[:12000]}, timeout=120)
                result.raise_for_status()
                vector = json.dumps(result.json()["vector"])
            params = item.model_dump(mode="json")
            result = db.execute(text("""INSERT INTO knowledge(id,name,content,category,version,url,issuer,reference,
                                        replaces,active,created_by,embedding)
                                        VALUES (:id,:name,:content,:category,:version,:url,:issuer,:reference,:replaces,
                                        :active,:approver,CAST(:vector AS vector))
                                        ON CONFLICT(id) DO NOTHING"""),
                                {**params,"approver":manifest["approved_by"],"vector":vector})
            if result.rowcount and item.replaces and item.active:
                db.execute(text("UPDATE knowledge SET active=false WHERE id=:id AND tenant_id IS NULL"),
                           {"id":item.replaces})
    print(f"Processed {len(records)} approved sources")


if __name__ == "__main__":
    main()

