from functools import lru_cache
import os

from fastapi import FastAPI
from pydantic import BaseModel, Field
from sentence_transformers import SentenceTransformer

app = FastAPI()


@lru_cache(maxsize=1)
def model():
    local_path = os.getenv("EMBEDDING_MODEL_PATH", "/model")
    if not os.path.isdir(local_path):
        raise RuntimeError(f"BGE-M3 本地模型目录未挂载：{local_path}")
    return SentenceTransformer(local_path, device=os.getenv("EMBEDDING_DEVICE", "cpu"),
                               local_files_only=True)


class Input(BaseModel):
    text: str = Field(min_length=1, max_length=12000)


@app.post("/embed")
def embed(body: Input):
    return {"vector": model().encode(body.text, normalize_embeddings=True).tolist()}

