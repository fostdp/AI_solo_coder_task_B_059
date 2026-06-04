#!/bin/bash
set -e

echo "[INIT] Starting InfluxDB post-setup initialization..."

INFLUX_CMD="influx"

echo "[INIT] Waiting for InfluxDB to be ready..."
for i in $(seq 1 30); do
    if $INFLUX_CMD ping > /dev/null 2>&1; then
        echo "[INIT] InfluxDB is ready."
        break
    fi
    echo "[INIT] Waiting for InfluxDB... ($i/30)"
    sleep 2
done

ORG="${DOCKER_INFLUXDB_INIT_ORG:-steel-plant}"
BUCKET="${DOCKER_INFLUXDB_INIT_BUCKET:-blast-furnace}"
TOKEN="${DOCKER_INFLUXDB_INIT_ADMIN_TOKEN}"

echo "[INIT] Creating retention policy and downsampling tasks..."

$INFLUX_CMD task create \
    --org "$ORG" \
    --name "downsample-5m" \
    --every 5m \
    --cron "*/5 * * * *" \
    'from(bucket: "'"$BUCKET"'")
  |> range(start: -10m)
  |> filter(fn: (r) => r._measurement == "sensor_data")
  |> aggregateWindow(every: 5m, fn: mean, createEmpty: false)
  |> to(bucket: "blast-furnace-5m", org: "'"$ORG"'")' 2>/dev/null || echo "[INIT] Task downsample-5m may already exist"

$INFLUX_CMD task create \
    --org "$ORG" \
    --name "downsample-1h" \
    --every 1h \
    --cron "0 * * * *" \
    'from(bucket: "'"$BUCKET"'")
  |> range(start: -2h)
  |> filter(fn: (r) => r._measurement == "sensor_data")
  |> aggregateWindow(every: 1h, fn: mean, createEmpty: false)
  |> to(bucket: "blast-furnace-1h", org: "'"$ORG"'")' 2>/dev/null || echo "[INIT] Task downsample-1h may already exist"

$INFLUX_CMD task create \
    --org "$ORG" \
    --name "downsample-1d" \
    --every 1d \
    --cron "0 0 * * *" \
    'from(bucket: "'"$BUCKET"'")
  |> range(start: -2d)
  |> filter(fn: (r) => r._measurement == "sensor_data")
  |> aggregateWindow(every: 1d, fn: mean, createEmpty: false)
  |> to(bucket: "blast-furnace-1d", org: "'"$ORG"'")' 2>/dev/null || echo "[INIT] Task downsample-1d may already exist"

echo "[INIT] Creating downsampling buckets..."

$INFLUX_CMD bucket create \
    --name "blast-furnace-5m" \
    --org "$ORG" \
    --retention 7d 2>/dev/null || echo "[INIT] Bucket blast-furnace-5m may already exist"

$INFLUX_CMD bucket create \
    --name "blast-furnace-1h" \
    --org "$ORG" \
    --retention 90d 2>/dev/null || echo "[INIT] Bucket blast-furnace-1h may already exist"

$INFLUX_CMD bucket create \
    --name "blast-furnace-1d" \
    --org "$ORG" \
    --retention 365d 2>/dev/null || echo "[INIT] Bucket blast-furnace-1d may already exist"

echo "[INIT] InfluxDB initialization completed."
echo "[INIT]   Raw data retention:      30 days (blast-furnace)"
echo "[INIT]   5-min aggregation:        7 days (blast-furnace-5m)"
echo "[INIT]   1-hour aggregation:       90 days (blast-furnace-1h)"
echo "[INIT]   1-day aggregation:        365 days (blast-furnace-1d)"
