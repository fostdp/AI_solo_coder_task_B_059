FROM python:3.11-slim AS builder

WORKDIR /build
RUN pip install --no-cache-dir --prefix=/install pyyaml==6.0.1

FROM python:3.11-slim

LABEL maintainer="steel-plant-dev"
LABEL description="Modbus TCP Simulator for 4 Blast Furnaces"

COPY --from=builder /install /usr/local

WORKDIR /app

COPY scripts/modbus_simulator.py ./modbus_simulator.py
COPY config/simulator_config.yaml ./config/simulator_config.yaml

ENV FURNACE_COUNT=4
ENV SENSORS_PER_FURNACE=80
ENV POLL_INTERVAL=10
ENV BASE_PORT=502
ENV CONFIG_FILE=config/simulator_config.yaml

RUN groupadd -r simuser && useradd -r -g simuser -d /app -s /sbin/nologin simuser \
    && chown -R simuser:simuser /app

USER simuser

EXPOSE 502 503 504 505

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import socket; s=socket.socket(); s.settimeout(2); s.connect(('localhost',502)); s.close()" || exit 1

CMD ["python", "modbus_simulator.py"]
