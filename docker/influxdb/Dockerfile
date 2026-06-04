FROM influxdb:2.7-alpine

LABEL maintainer="steel-plant-dev"
LABEL description="InfluxDB for Blast Furnace Monitoring"

ENV DOCKER_INFLUXDB_INIT_MODE=setup
ENV DOCKER_INFLUXDB_INIT_USERNAME=admin
ENV DOCKER_INFLUXDB_INIT_PASSWORD=SteelPlant2024!
ENV DOCKER_INFLUXDB_INIT_ORG=steel-plant
ENV DOCKER_INFLUXDB_INIT_BUCKET=blast-furnace
ENV DOCKER_INFLUXDB_INIT_ADMIN_TOKEN=steel-plant-admin-token-2024
ENV DOCKER_INFLUXDB_INIT_RETENTION=30d

COPY docker/influxdb/init-influxdb.sh /docker-entrypoint-initdb.d/
RUN chmod +x /docker-entrypoint-initdb.d/init-influxdb.sh

EXPOSE 8086

VOLUME /var/lib/influxdb2
