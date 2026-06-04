FROM python:3.11-slim AS builder

WORKDIR /build

COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt \
    && pip install --no-cache-dir --prefix=/install gunicorn==21.2.0

FROM python:3.11-slim

LABEL maintainer="steel-plant-dev"
LABEL description="Blast Furnace Condition Diagnosis System - FastAPI Backend"

RUN groupadd -r appuser && useradd -r -g appuser -d /app -s /sbin/nologin appuser

COPY --from=builder /install /usr/local

WORKDIR /app

COPY backend/ ./backend/
COPY config/ ./config/

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
ENV INFLUXDB_URL=http://influxdb:8086
ENV INFLUXDB_TOKEN=your-token-here
ENV INFLUXDB_ORG=steel-plant
ENV INFLUXDB_BUCKET=blast-furnace
ENV REDIS_HOST=redis
ENV REDIS_PORT=6379
ENV MODBUS_HOST=modbus-simulator
ENV FASTAPI_HOST=0.0.0.0
ENV FASTAPI_PORT=8000
ENV WECHAT_WEBHOOK_URL=https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=your-key-here

RUN mkdir -p /app/logs && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/api/health')" || exit 1

CMD ["gunicorn", "backend.main:app", \
     "--workers", "4", \
     "--worker-class", "uvicorn.workers.UvicornWorker", \
     "--bind", "0.0.0.0:8000", \
     "--timeout", "120", \
     "--graceful-timeout", "30", \
     "--keep-alive", "5", \
     "--access-logfile", "-", \
     "--error-logfile", "-", \
     "--log-level", "info"]
