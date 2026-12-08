FROM registry-1.docker.io/library/python:3.12-slim-bookworm
ENV PIP_INDEX_URL=https://pypi.org/simple \
    PIP_DEFAULT_TIMEOUT=600 \
    MINERU_HOME=/models \
    MINERU_MODEL_SOURCE=modelscope \
    MINERU_MODEL_SMALL_BACKEND=onnx \
    MINERU_MODEL_ONNX_DEVICE=cpu
COPY downloads/ /tmp/mineru-downloads/
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --retries 8 "mineru==4.1.2" \
    "gradio @ file:///tmp/mineru-downloads/gradio-6.33.0-py3-none-any.whl" \
    "jieba @ file:///tmp/mineru-downloads/jieba-0.42.1.tar.gz" \
    "onnxruntime @ file:///tmp/mineru-downloads/onnxruntime-1.32.0-cp312-cp312-manylinux_2_28_x86_64.whl" \
    && rm -rf /tmp/mineru-downloads
EXPOSE 8000
CMD ["mineru-kit", "api-server", "--host", "0.0.0.0", "--port", "8000", "--tier", "basic"]
