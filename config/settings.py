INFLUXDB_URL = "http://localhost:8086"
INFLUXDB_TOKEN = "your-token-here"
INFLUXDB_ORG = "steel-plant"
INFLUXDB_BUCKET = "blast-furnace"

FASTAPI_HOST = "0.0.0.0"
FASTAPI_PORT = 8000

MODBUS_PORT = 502
MODBUS_PORTS = {
    "BF1": 502,
    "BF2": 503,
    "BF3": 504,
    "BF4": 505
}

FURNACES = ["BF1", "BF2", "BF3", "BF4"]
SENSORS_PER_FURNACE = 80

WECHAT_WEBHOOK_URL = "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=your-key-here"

SENSOR_NORMAL_RANGES = {
    "temperature": {"min": 1500, "max": 1600, "unit": "℃"},
    "pressure": {"min": 150, "max": 250, "unit": "kPa"},
    "flow": {"min": 800, "max": 1200, "unit": "m³/h"},
    "co": {"min": 20, "max": 30, "unit": "%"},
    "co2": {"min": 10, "max": 20, "unit": "%"}
}

DIAGNOSIS_WEIGHTS = {
    "tuyere_temp_distribution": 0.3,
    "shaft_pressure_gradient": 0.25,
    "gas_utilization": 0.25,
    "hot_metal_temp": 0.2
}

ALERT_DURATION_YELLOW = 120
ALERT_DURATION_RED_HMT = 300

PREDICTION_FORECAST_MINUTES = 60
PREDICTION_INTERVAL_MINUTES = 10
PREDICTION_ALERT_DEVIATION_THRESHOLD = 0.2

QUALITY_SI_EXCELLENT_MAX = 0.40
QUALITY_SI_GOOD_MAX = 0.55
QUALITY_SI_ACCEPTABLE_MAX = 0.70
QUALITY_S_EXCELLENT_MAX = 0.025
QUALITY_S_GOOD_MAX = 0.035
QUALITY_S_ACCEPTABLE_MAX = 0.050

BLOWDOWN_SHORT_THRESHOLD_MINUTES = 30
BLOWDOWN_MEDIUM_THRESHOLD_MINUTES = 120
BLOWDOWN_LONG_THRESHOLD_MINUTES = 480

COMPARISON_METRICS = [
    "utilization_coefficient",
    "coke_ratio",
    "fuel_ratio",
    "gas_utilization",
    "avg_taphole_temp"
]
