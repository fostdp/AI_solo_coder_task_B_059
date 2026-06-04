import sys
sys.path.insert(0, '..')

REDIS_HOST = "localhost"
REDIS_PORT = 6379
REDIS_DB = 0

PUBSUB_CHANNELS = {
    "raw_sensor_data": "bf:raw:sensor_data",
    "cleaned_sensor_data": "bf:cleaned:sensor_data",
    "diagnosis_result": "bf:diagnosis:result",
    "alarm_event": "bf:alarm:event"
}

SENSOR_LOCATIONS = ["shaft", "hearth", "tuyere", "taphole"]
SENSOR_TYPES = ["temperature", "pressure", "flow", "co", "co2"]

EXPECTED_COUNTS = {
    "tuyere_temp": 20,
    "shaft_pressure": 20,
    "hearth_pressure": 20,
    "co": 16,
    "co2": 16,
    "taphole_temp": 4
}

CONDITION_NAMES_CN = {
    "normal": "顺行",
    "hanging": "悬料",
    "slip": "崩料",
    "channeling": "管道行程"
}

ALERT_LEVELS = {
    "yellow": {"level": 1, "name": "黄色预警", "color": "#FFD700"},
    "orange": {"level": 2, "name": "橙色告警", "color": "#FF8C00"},
    "red": {"level": 3, "name": "红色告警", "color": "#FF0000"}
}
