import asyncio
import json
import redis
import influxdb_client
from influxdb_client.client.write_api import ASYNCHRONOUS, WriteOptions
from typing import Dict, List, Any
from datetime import datetime
import sys
sys.path.insert(0, '..')
from config.settings import (
    INFLUXDB_URL, INFLUXDB_TOKEN, INFLUXDB_ORG, INFLUXDB_BUCKET,
    SENSOR_NORMAL_RANGES
)
from .constants import PUBSUB_CHANNELS

class DataPipeline:
    def __init__(
        self,
        redis_host: str = "localhost",
        redis_port: int = 6379,
        influxdb_url: str = None,
        influxdb_token: str = None,
        influxdb_org: str = None,
        influxdb_bucket: str = None
    ):
        self.redis_client = redis.Redis(
            host=redis_host,
            port=redis_port,
            db=0,
            decode_responses=True
        )
        self.pubsub = self.redis_client.pubsub()
        
        influxdb_url = influxdb_url or INFLUXDB_URL
        influxdb_token = influxdb_token or INFLUXDB_TOKEN
        influxdb_org = influxdb_org or INFLUXDB_ORG
        influxdb_bucket = influxdb_bucket or INFLUXDB_BUCKET
        
        self.influx_client = influxdb_client.InfluxDBClient(
            url=influxdb_url,
            token=influxdb_token,
            org=influxdb_org
        )
        self.write_api = self.influx_client.write_api(
            write_options=WriteOptions(
                batch_size=500,
                flush_interval=1000,
                jitter_interval=200,
                retry_interval=5000,
                max_retries=5,
                max_retry_delay=30000,
                exponential_base=2
            )
        )
        self.query_api = self.influx_client.query_api()
        
        self.influxdb_bucket = influxdb_bucket
        self.influxdb_org = influxdb_org
        
        self._running = False
        self._thread = None
        
        self._latest_data: Dict[str, Dict] = {}
        self._stats = {
            "received": 0,
            "cleaned": 0,
            "written": 0,
            "dropped": 0,
            "errors": 0
        }
    
    def _validate_sensor_reading(self, reading: Dict) -> bool:
        required_fields = ["furnace_id", "sensor_id", "location", "type", "value", "timestamp"]
        for field in required_fields:
            if field not in reading:
                return False
        
        if reading["type"] not in SENSOR_NORMAL_RANGES:
            return False
        
        value = reading["value"]
        if not isinstance(value, (int, float)):
            return False
        
        range_config = SENSOR_NORMAL_RANGES[reading["type"]]
        if value < range_config["min"] * 0.5 or value > range_config["max"] * 2.0:
            return False
        
        return True
    
    def _clean_sensor_reading(self, reading: Dict) -> Dict:
        cleaned = reading.copy()
        
        if "raw_value" in cleaned:
            del cleaned["raw_value"]
        if "register_addr" in cleaned:
            del cleaned["register_addr"]
        
        cleaned["value"] = float(round(cleaned["value"], 2))
        cleaned["quality"] = self._calculate_quality(cleaned)
        
        return cleaned
    
    def _calculate_quality(self, reading: Dict) -> int:
        sensor_type = reading["type"]
        value = reading["value"]
        range_config = SENSOR_NORMAL_RANGES.get(sensor_type)
        
        if not range_config:
            return 100
        
        min_val = range_config["min"]
        max_val = range_config["max"]
        avg_val = (min_val + max_val) / 2
        
        if min_val <= value <= max_val:
            return 100
        
        deviation = abs(value - avg_val) / avg_val
        if deviation <= 0.15:
            return 80
        elif deviation <= 0.25:
            return 50
        else:
            return 20
    
    def _convert_to_influx_points(self, cleaned_data: List[Dict]) -> List[influxdb_client.Point]:
        points = []
        for reading in cleaned_data:
            point = influxdb_client.Point("sensor_data") \
                .tag("furnace_id", reading["furnace_id"]) \
                .tag("sensor_id", reading["sensor_id"]) \
                .tag("location", reading["location"]) \
                .tag("type", reading["type"]) \
                .tag("quality", str(reading["quality"])) \
                .field("value", reading["value"]) \
                .time(reading["timestamp"])
            points.append(point)
        return points
    
    def _write_to_influxdb(self, points: List[influxdb_client.Point]):
        if not points:
            return
        
        try:
            self.write_api.write(
                bucket=self.influxdb_bucket,
                org=self.influxdb_org,
                record=points
            )
            self._stats["written"] += len(points)
        except Exception as e:
            print(f"[DataPipeline] InfluxDB write error: {e}")
            self._stats["errors"] += 1
    
    def _publish_cleaned_data(self, furnace_id: str, cleaned_data: List[Dict]):
        if not cleaned_data:
            return
        
        message = {
            "furnace_id": furnace_id,
            "timestamp": datetime.utcnow().isoformat() + "Z",
            "sensor_count": len(cleaned_data),
            "data": cleaned_data
        }
        
        try:
            self.redis_client.publish(
                PUBSUB_CHANNELS["cleaned_sensor_data"],
                json.dumps(message)
            )
        except Exception as e:
            print(f"[DataPipeline] Redis publish error: {e}")
    
    def process_raw_message(self, message: str):
        try:
            data = json.loads(message)
            furnace_id = data["furnace_id"]
            raw_readings = data["data"]
            
            self._stats["received"] += len(raw_readings)
            
            cleaned_data = []
            for reading in raw_readings:
                if self._validate_sensor_reading(reading):
                    cleaned = self._clean_sensor_reading(reading)
                    cleaned_data.append(cleaned)
                else:
                    self._stats["dropped"] += 1
            
            self._stats["cleaned"] += len(cleaned_data)
            
            self._latest_data[furnace_id] = {
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "sensors": cleaned_data
            }
            
            points = self._convert_to_influx_points(cleaned_data)
            self._write_to_influxdb(points)
            
            self._publish_cleaned_data(furnace_id, cleaned_data)
            
            return len(cleaned_data)
            
        except Exception as e:
            print(f"[DataPipeline] Error processing message: {e}")
            self._stats["errors"] += 1
            return 0
    
    def _message_handler(self, message):
        if message["type"] == "message":
            channel = message["channel"]
            data = message["data"]
            
            if channel == PUBSUB_CHANNELS["raw_sensor_data"]:
                self.process_raw_message(data)
    
    def start(self):
        if self._running:
            return
        
        self._running = True
        self.pubsub.subscribe(**{PUBSUB_CHANNELS["raw_sensor_data"]: self._message_handler})
        
        import threading
        self._thread = threading.Thread(target=self._run_forever, daemon=True)
        self._thread.start()
        print("[DataPipeline] Started listening for raw sensor data")
    
    def _run_forever(self):
        while self._running:
            try:
                self.pubsub.get_message(timeout=1.0)
            except Exception as e:
                print(f"[DataPipeline] PubSub error: {e}")
    
    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=5.0)
        self.pubsub.unsubscribe()
        self.redis_client.close()
        self.write_api.close()
        self.influx_client.close()
        print("[DataPipeline] Stopped")
    
    def get_latest_data(self, furnace_id: str) -> Dict:
        return self._latest_data.get(furnace_id, {"sensors": [], "timestamp": None})
    
    def get_stats(self) -> Dict:
        return self._stats.copy()
    
    def query_history(self, furnace_id: str, sensor_id: str = None, hours: int = 1):
        filter_str = f'r.furnace_id == "{furnace_id}"'
        if sensor_id:
            filter_str += f' and r.sensor_id == "{sensor_id}"'
        
        query = f'''
        from(bucket: "{self.influxdb_bucket}")
        |> range(start: -{hours}h)
        |> filter(fn: (r) => r._measurement == "sensor_data" and {filter_str})
        |> aggregateWindow(every: 1m, fn: mean, createEmpty: false)
        '''
        
        try:
            result = self.query_api.query(query)
            history = {}
            for table in result:
                sid = table.records[0]["sensor_id"]
                if sid not in history:
                    history[sid] = []
                for record in table.records:
                    history[sid].append({
                        "time": record["_time"].isoformat(),
                        "value": record["_value"]
                    })
            return {"furnace_id": furnace_id, "history": history}
        except Exception as e:
            print(f"[DataPipeline] Query error: {e}")
            return {"furnace_id": furnace_id, "history": {}}
    
    def query_current(self, furnace_id: str):
        query = f'''
        from(bucket: "{self.influxdb_bucket}")
        |> range(start: -1m)
        |> filter(fn: (r) => r._measurement == "sensor_data" and r.furnace_id == "{furnace_id}")
        |> last()
        '''
        
        try:
            result = self.query_api.query(query)
            sensors = []
            for table in result:
                for record in table.records:
                    sensors.append({
                        "sensor_id": record["sensor_id"],
                        "location": record["location"],
                        "type": record["type"],
                        "value": record["_value"],
                        "timestamp": record["_time"].isoformat()
                    })
            return {"furnace_id": furnace_id, "sensors": sensors}
        except Exception as e:
            print(f"[DataPipeline] Query current error: {e}")
            return {"furnace_id": furnace_id, "sensors": []}
