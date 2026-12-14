FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
        libwebp7 \
        libjpeg62-turbo \
        zlib1g \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system --gid 10001 appgroup \
    && useradd --system --uid 10001 --gid appgroup --create-home appuser

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ ./src/

RUN chown -R appuser:appgroup /app

USER 10001:10001

STOPSIGNAL SIGTERM

CMD ["python", "-m", "src.worker"]

FROM base AS thumbnail
ENV WORKER_STAGE=THUMBNAIL \
    RUN_MODE=POLL

FROM base AS grayscale
ENV WORKER_STAGE=GRAYSCALE \
    RUN_MODE=ONESHOT

FROM base AS compress
ENV WORKER_STAGE=COMPRESS \
    RUN_MODE=ONESHOT
