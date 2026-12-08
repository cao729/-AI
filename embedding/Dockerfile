FROM registry-1.docker.io/library/python:3.12-slim-bookworm
WORKDIR /app
ENV PIP_INDEX_URL=https://pypi.org/simple PIP_DEFAULT_TIMEOUT=600
RUN --mount=type=cache,target=/root/.cache/pip pip install torch --index-url https://download.pytorch.org/whl/cpu --timeout 600 --retries 8
COPY downloads/ /tmp/embedding-downloads/
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install 'sentence-transformers>=3,<6' 'fastapi>=0.115,<1' 'uvicorn>=0.34,<1' \
    "scipy @ file:///tmp/embedding-downloads/scipy-1.18.1-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl" \
    && rm -rf /tmp/embedding-downloads
COPY service.py .
CMD ["uvicorn", "service:app", "--host", "0.0.0.0"]

