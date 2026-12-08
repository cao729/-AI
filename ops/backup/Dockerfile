FROM registry-1.docker.io/pgvector/pgvector:0.8.2-pg16

RUN apt-get update \
    && apt-get install -y --no-install-recommends python3 python3-boto3 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY ops/backup/backup.py /app/backup.py
CMD ["python3", "/app/backup.py", "schedule"]
