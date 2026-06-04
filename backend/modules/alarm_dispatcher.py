import asyncio
import json
import redis
import httpx
import threading
from typing import List, Dict, Optional, Any
from collections import defaultdict, deque
from datetime import datetime
import sys
sys.path.insert(0, '..')
from config.settings import (
    SENSOR_NORMAL_RANGES, ALERT_DURATION_YELLOW, 
    ALERT_DURATION_RED_HMT, WECHAT_WEBHOOK_URL
)
from .constants import PUBSUB_CHANNELS, ALERT_LEVELS, CONDITION_NAMES_CN

class AlarmDispatcher:
    ALARM_QUEUE_KEY = "bf:alarm:delivery_queue"
    ALARM_PROCESSING_KEY = "bf:alarm:processing"
    ALARM_DEAD_LETTER_KEY = "bf:alarm:dead_letter"
    MAX_DELIVERY_ATTEMPTS = 5
    DELIVERY_RETRY_BASE_DELAY = 5

    def __init__(
        self,
        webhook_url: str = None,
        redis_host: str = "localhost",
        redis_port: int = 6379
    ):
        self.webhook_url = webhook_url or WECHAT_WEBHOOK_URL
        
        self.redis_client = redis.Redis(
            host=redis_host,
            port=redis_port,
            db=0,
            decode_responses=True
        )
        self.pubsub = self.redis_client.pubsub()
        
        self._running = False
        self._thread = None
        self._delivery_thread = None
        
        self.alerts: List[Dict] = []
        self.alerts_cache_key = "bf:alerts:all"
        self.max_alerts = 500
        
        self.yellow_tracking: Dict[str, Dict] = defaultdict(
            lambda: {"start_time": None, "count": 0, "current_value": None}
        )
        self.red_hmt_tracking: Dict[str, Dict] = defaultdict(
            lambda: {"start_time": None, "count": 0}
        )
        self.last_condition_alert: Dict[str, str] = {}
        
        self.retry_queue = deque()
        self.max_retries = 3
        self.retry_lock = threading.Lock()
        
        self._load_alerts_from_redis()
    
    def _load_alerts_from_redis(self):
        try:
            cached = self.redis_client.get(self.alerts_cache_key)
            if cached:
                self.alerts = json.loads(cached)
                print(f"[AlarmDispatcher] Loaded {len(self.alerts)} alerts from cache")
        except Exception as e:
            print(f"[AlarmDispatcher] Failed to load alerts from Redis: {e}")
            self.alerts = []
    
    def _save_alerts_to_redis(self):
        try:
            self.redis_client.setex(
                self.alerts_cache_key,
                86400,
                json.dumps(self.alerts[:self.max_alerts])
            )
        except Exception as e:
            print(f"[AlarmDispatcher] Failed to save alerts to Redis: {e}")
    
    def _check_single_parameter(self, sensor: Any) -> bool:
        sensor_type = sensor.get("type") if isinstance(sensor, dict) else getattr(sensor, "type", None)
        value = sensor.get("value") if isinstance(sensor, dict) else getattr(sensor, "value", None)
        
        normal_range = SENSOR_NORMAL_RANGES.get(sensor_type)
        if not normal_range:
            return False
        
        min_val = normal_range["min"]
        max_val = normal_range["max"]
        
        if value < min_val:
            deviation = (min_val - value) / min_val
        elif value > max_val:
            deviation = (value - max_val) / max_val
        else:
            return False
        
        return deviation >= 0.2
    
    def _check_hot_metal_temp(self, sensors: List[Any]) -> bool:
        taphole_temps = []
        for s in sensors:
            loc = s.get("location") if isinstance(s, dict) else getattr(s, "location", None)
            typ = s.get("type") if isinstance(s, dict) else getattr(s, "type", None)
            val = s.get("value") if isinstance(s, dict) else getattr(s, "value", None)
            if loc == "taphole" and typ == "temperature" and val is not None:
                taphole_temps.append(val)
        
        if not taphole_temps:
            return False
        return min(taphole_temps) < 1400
    
    def _enqueue_delivery(self, alert: Dict):
        message = {
            "alert": alert,
            "attempts": 0,
            "created_at": datetime.now().isoformat(),
            "status": "pending"
        }
        try:
            self.redis_client.rpush(
                self.ALARM_QUEUE_KEY,
                json.dumps(message)
            )
            print(f"[AlarmDispatcher] Alert enqueued for delivery: {alert.get('level_name')} - {alert.get('furnace_id')}")
        except Exception as e:
            print(f"[AlarmDispatcher] Failed to enqueue alert: {e}")
            self._send_wechat_direct(alert)
    
    async def _send_wechat_with_retry(self, alert: Dict, retry_count: int = 0):
        if "your-key-here" in self.webhook_url:
            return True
        
        message = f"""
[{alert['level_name']}]
: {alert['furnace_id']}
: {alert['type']}
: {alert['message']}
: {alert['timestamp']}
: {alert.get('total_score', '--')}
: {alert.get('condition_cn', '--')}
        """.strip()
        
        payload = {"msgtype": "text", "text": {"content": message}}
        
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(
                    self.webhook_url, 
                    json=payload, 
                    timeout=5.0
                )
                if response.status_code == 200:
                    print(f"[AlarmDispatcher] WeChat alert sent: {alert['level_name']} - {alert['furnace_id']}")
                    return True
                else:
                    print(f"[AlarmDispatcher] WeChat API error: {response.status_code}")
                    return False
        except Exception as e:
            print(f"[AlarmDispatcher] WeChat notification error: {e}")
            
            if retry_count < self.max_retries:
                with self.retry_lock:
                    self.retry_queue.append({
                        "alert": alert,
                        "retry_count": retry_count + 1,
                        "next_retry": datetime.now().timestamp() + (2 ** retry_count) * 5
                    })
                print(f"[AlarmDispatcher] Queued for retry #{retry_count + 1}")
            
            return False
    
    def _send_wechat_direct(self, alert: Dict):
        if "your-key-here" in self.webhook_url:
            return
        
        message = (
            f"[{alert['level_name']}] "
            f": {alert['furnace_id']} "
            f": {alert['type']} "
            f": {alert['message']}"
        )
        payload = {"msgtype": "text", "text": {"content": message}}
        
        try:
            with httpx.Client(timeout=5.0) as client:
                response = client.post(self.webhook_url, json=payload)
                if response.status_code == 200:
                    print(f"[AlarmDispatcher] Direct WeChat alert sent: {alert.get('level_name')}")
        except Exception as e:
            print(f"[AlarmDispatcher] Direct WeChat send failed: {e}")
    
    def _process_delivery_queue(self):
        try:
            raw = self.redis_client.lpop(self.ALARM_QUEUE_KEY)
        except Exception as e:
            print(f"[AlarmDispatcher] Queue lpop error: {e}")
            return
        
        if not raw:
            return
        
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            return
        
        alert = message.get("alert", {})
        attempts = message.get("attempts", 0)
        
        if "your-key-here" in self.webhook_url:
            return
        
        payload_text = (
            f"[{alert.get('level_name', 'ALERT')}] "
            f": {alert.get('furnace_id', '?')} "
            f": {alert.get('type', '?')} "
            f": {alert.get('message', '?')} "
            f": {alert.get('timestamp', '?')}"
        )
        payload = {"msgtype": "text", "text": {"content": payload_text}}
        
        try:
            with httpx.Client(timeout=10.0) as client:
                response = client.post(self.webhook_url, json=payload)
                if response.status_code == 200:
                    print(f"[AlarmDispatcher] Queue delivery success: {alert.get('level_name')} - {alert.get('furnace_id')}")
                    return
        except Exception as e:
            print(f"[AlarmDispatcher] Queue delivery attempt {attempts + 1} failed: {e}")
        
        if attempts + 1 < self.MAX_DELIVERY_ATTEMPTS:
            message["attempts"] = attempts + 1
            message["status"] = "retrying"
            delay = self.DELIVERY_RETRY_BASE_DELAY * (2 ** attempts)
            
            try:
                self.redis_client.rpush(
                    self.ALARM_QUEUE_KEY,
                    json.dumps(message)
                )
                print(f"[AlarmDispatcher] Re-queued for attempt {attempts + 2}/{self.MAX_DELIVERY_ATTEMPTS}")
            except Exception:
                pass
        else:
            message["status"] = "dead_letter"
            message["failed_at"] = datetime.now().isoformat()
            try:
                self.redis_client.rpush(
                    self.ALARM_DEAD_LETTER_KEY,
                    json.dumps(message)
                )
                self.redis_client.expire(self.ALARM_DEAD_LETTER_KEY, 604800)
                print(f"[AlarmDispatcher] Alert moved to dead letter queue after {self.MAX_DELIVERY_ATTEMPTS} attempts")
            except Exception as e:
                print(f"[AlarmDispatcher] Dead letter store failed: {e}")
    
    def _process_retry_queue(self):
        with self.retry_lock:
            if not self.retry_queue:
                return
            
            now = datetime.now().timestamp()
            to_process = []
            remaining = []
            
            for item in self.retry_queue:
                if now >= item["next_retry"]:
                    to_process.append(item)
                else:
                    remaining.append(item)
            
            self.retry_queue = deque(remaining)
        
        for item in to_process:
            asyncio.create_task(
                self._send_wechat_with_retry(item["alert"], item["retry_count"])
            )
    
    def _store_alert(self, alert: Dict):
        self.alerts.insert(0, alert)
        if len(self.alerts) > self.max_alerts:
            self.alerts.pop()
        self._save_alerts_to_redis()
        
        try:
            self.redis_client.publish(
                PUBSUB_CHANNELS["alarm_event"],
                json.dumps(alert)
            )
        except Exception as e:
            print(f"[AlarmDispatcher] Redis publish error: {e}")
    
    async def evaluate_and_alert(self, furnace_id: str, sensors: List[Any], diagnosis: Dict):
        current_time = datetime.now()
        alerts_to_send = []
        
        abnormal_sensors = [s for s in sensors if self._check_single_parameter(s)]
        for sensor in abnormal_sensors:
            sensor_id = sensor.get("sensor_id") if isinstance(sensor, dict) else getattr(sensor, "sensor_id", None)
            sensor_type = sensor.get("type") if isinstance(sensor, dict) else getattr(sensor, "type", None)
            value = sensor.get("value") if isinstance(sensor, dict) else getattr(sensor, "value", None)
            
            if not sensor_id:
                continue
            
            key = f"{furnace_id}_{sensor_id}"
            tracking = self.yellow_tracking[key]
            
            if tracking["start_time"] is None:
                tracking["start_time"] = current_time
                tracking["count"] = 1
                tracking["current_value"] = value
            else:
                tracking["count"] += 1
                tracking["current_value"] = value
                duration = (current_time - tracking["start_time"]).total_seconds()
                
                if duration >= ALERT_DURATION_YELLOW:
                    alert = {
                        "furnace_id": furnace_id,
                        "level": "yellow",
                        "level_name": ALERT_LEVELS["yellow"]["name"],
                        "level_code": ALERT_LEVELS["yellow"]["level"],
                        "type": "parameter_anomaly",
                        "message": f"Sensor {sensor_id}({sensor_type}) deviation >20%, current: {value}",
                        "sensor_id": sensor_id,
                        "sensor_type": sensor_type,
                        "value": value,
                        "total_score": diagnosis.get("total_score"),
                        "condition_cn": diagnosis.get("condition_cn"),
                        "timestamp": current_time.isoformat()
                    }
                    alerts_to_send.append(alert)
                    tracking["start_time"] = None
                    tracking["count"] = 0
                    tracking["current_value"] = None
        
        for key in list(self.yellow_tracking.keys()):
            if key.startswith(f"{furnace_id}_"):
                still_abnormal = False
                for s in abnormal_sensors:
                    sid = s.get("sensor_id") if isinstance(s, dict) else getattr(s, "sensor_id", None)
                    if sid and key == f"{furnace_id}_{sid}":
                        still_abnormal = True
                        break
                if not still_abnormal:
                    self.yellow_tracking[key] = {"start_time": None, "count": 0, "current_value": None}
        
        condition = diagnosis.get("condition", "normal")
        
        if condition in ["hanging", "slip"]:
            last_alert = self.last_condition_alert.get(furnace_id)
            if last_alert != condition:
                alert = {
                    "furnace_id": furnace_id,
                    "level": "orange",
                    "level_name": ALERT_LEVELS["orange"]["name"],
                    "level_code": ALERT_LEVELS["orange"]["level"],
                    "type": "condition_anomaly",
                    "message": f"Diagnosis: {diagnosis.get('condition_cn', 'abnormal')}",
                    "diagnosis": diagnosis,
                    "total_score": diagnosis.get("total_score"),
                    "condition": condition,
                    "condition_cn": diagnosis.get("condition_cn"),
                    "timestamp": current_time.isoformat()
                }
                alerts_to_send.append(alert)
                self.last_condition_alert[furnace_id] = condition
        
        if condition == "channeling":
            last_alert = self.last_condition_alert.get(furnace_id)
            if last_alert != "channeling":
                alert = {
                    "furnace_id": furnace_id,
                    "level": "red",
                    "level_name": ALERT_LEVELS["red"]["name"],
                    "level_code": ALERT_LEVELS["red"]["level"],
                    "type": "severe_condition",
                    "message": f"Diagnosis: {diagnosis.get('condition_cn', 'channeling')} - IMMEDIATE ACTION REQUIRED",
                    "diagnosis": diagnosis,
                    "total_score": diagnosis.get("total_score"),
                    "condition": condition,
                    "condition_cn": diagnosis.get("condition_cn"),
                    "timestamp": current_time.isoformat()
                }
                alerts_to_send.append(alert)
                self.last_condition_alert[furnace_id] = "channeling"
        
        if self._check_hot_metal_temp(sensors):
            tracking = self.red_hmt_tracking[furnace_id]
            if tracking["start_time"] is None:
                tracking["start_time"] = current_time
                tracking["count"] = 1
            else:
                tracking["count"] += 1
                duration = (current_time - tracking["start_time"]).total_seconds()
                
                if duration >= ALERT_DURATION_RED_HMT:
                    alert = {
                        "furnace_id": furnace_id,
                        "level": "red",
                        "level_name": ALERT_LEVELS["red"]["name"],
                        "level_code": ALERT_LEVELS["red"]["level"],
                        "type": "low_hot_metal_temp",
                        "message": "Hot metal temp <1400C for >5min - IMMEDIATE ACTION REQUIRED",
                        "total_score": diagnosis.get("total_score"),
                        "condition_cn": diagnosis.get("condition_cn"),
                        "timestamp": current_time.isoformat()
                    }
                    alerts_to_send.append(alert)
                    tracking["start_time"] = None
                    tracking["count"] = 0
        else:
            self.red_hmt_tracking[furnace_id] = {"start_time": None, "count": 0}
        
        for alert in alerts_to_send:
            self._store_alert(alert)
            self._enqueue_delivery(alert)
        
        return alerts_to_send
    
    def _message_handler(self, message):
        if message["type"] != "message":
            return
        
        channel = message["channel"]
        data = message["data"]
        
        try:
            if channel == PUBSUB_CHANNELS["diagnosis_result"]:
                diagnosis = json.loads(data)
                furnace_id = diagnosis["furnace_id"]
                
                sensors_key = f"bf:latest_sensors:{furnace_id}"
                sensors_json = self.redis_client.get(sensors_key)
                sensors = json.loads(sensors_json) if sensors_json else []
                
                asyncio.create_task(self.evaluate_and_alert(furnace_id, sensors, diagnosis))
            
            elif channel == PUBSUB_CHANNELS["cleaned_sensor_data"]:
                cleaned_data = json.loads(data)
                furnace_id = cleaned_data["furnace_id"]
                sensors = cleaned_data["data"]
                
                sensors_key = f"bf:latest_sensors:{furnace_id}"
                self.redis_client.setex(sensors_key, 300, json.dumps(sensors))
        
        except Exception as e:
            print(f"[AlarmDispatcher] Error processing message: {e}")
    
    def _delivery_loop(self):
        while self._running:
            try:
                self._process_delivery_queue()
                threading.Event().wait(1.0)
            except Exception as e:
                print(f"[AlarmDispatcher] Delivery loop error: {e}")
    
    def start(self):
        if self._running:
            return
        
        self._running = True
        self.pubsub.subscribe(**{
            PUBSUB_CHANNELS["cleaned_sensor_data"]: self._message_handler,
            PUBSUB_CHANNELS["diagnosis_result"]: self._message_handler
        })
        
        self._thread = threading.Thread(target=self._run_forever, daemon=True)
        self._thread.start()
        
        self._delivery_thread = threading.Thread(target=self._delivery_loop, daemon=True)
        self._delivery_thread.start()
        
        print("[AlarmDispatcher] Started with message queue delivery")
    
    def _run_forever(self):
        while self._running:
            try:
                self.pubsub.get_message(timeout=1.0)
                self._process_retry_queue()
            except Exception as e:
                print(f"[AlarmDispatcher] PubSub error: {e}")
    
    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=5.0)
        if self._delivery_thread:
            self._delivery_thread.join(timeout=5.0)
        self.pubsub.unsubscribe()
        self.redis_client.close()
        print("[AlarmDispatcher] Stopped")
    
    def get_alerts(self, furnace_id: Optional[str] = None, limit: int = 50) -> Dict:
        alerts = self.alerts
        if furnace_id:
            alerts = [a for a in alerts if a["furnace_id"] == furnace_id]
        
        queue_size = 0
        dead_letter_size = 0
        try:
            queue_size = self.redis_client.llen(self.ALARM_QUEUE_KEY)
            dead_letter_size = self.redis_client.llen(self.ALARM_DEAD_LETTER_KEY)
        except Exception:
            pass
        
        return {
            "alerts": alerts[:limit],
            "total": len(alerts),
            "delivery_queue_size": queue_size,
            "dead_letter_size": dead_letter_size,
            "retry_queue_size": len(self.retry_queue)
        }
