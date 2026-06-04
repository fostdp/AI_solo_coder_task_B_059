import httpx
import json
from datetime import datetime, timedelta
from typing import List, Dict, Optional
from collections import defaultdict
import sys
sys.path.insert(0, '..')
from config.settings import SENSOR_NORMAL_RANGES, ALERT_DURATION_YELLOW, ALERT_DURATION_RED_HMT

ALERT_LEVELS = {
    "yellow": {"level": 1, "name": "黄色预警", "color": "#FFD700"},
    "orange": {"level": 2, "name": "橙色告警", "color": "#FF8C00"},
    "red": {"level": 3, "name": "红色告警", "color": "#FF0000"}
}

class AlertManager:
    def __init__(self, webhook_url: str):
        self.webhook_url = webhook_url
        self.alerts: List[Dict] = []
        self.yellow_tracking: Dict[str, Dict] = defaultdict(lambda: {"start_time": None, "count": 0})
        self.red_hmt_tracking: Dict[str, Dict] = defaultdict(lambda: {"start_time": None, "count": 0})
        self.last_condition_alert: Dict[str, str] = {}
    
    def _check_single_parameter(self, sensor) -> bool:
        normal_range = SENSOR_NORMAL_RANGES.get(sensor.type)
        if not normal_range:
            return False
        
        min_val = normal_range["min"]
        max_val = normal_range["max"]
        deviation = max(abs(sensor.value - min_val) / min_val, abs(sensor.value - max_val) / max_val)
        
        return deviation >= 0.2
    
    def _check_hot_metal_temp(self, sensors) -> bool:
        taphole_temps = [s.value for s in sensors if s.location == "taphole" and s.type == "temperature"]
        if not taphole_temps:
            return False
        return min(taphole_temps) < 1400
    
    async def _send_wechat_notification(self, alert: Dict):
        if "your-key-here" in self.webhook_url:
            return False
        
        message = f"""
【{alert['level_name']}】
高炉: {alert['furnace_id']}
类型: {alert['type']}
详情: {alert['message']}
时间: {alert['timestamp']}
        """.strip()
        
        payload = {
            "msgtype": "text",
            "text": {"content": message}
        }
        
        try:
            async with httpx.AsyncClient() as client:
                response = await client.post(self.webhook_url, json=payload, timeout=5)
                return response.status_code == 200
        except Exception as e:
            print(f"WeChat notification error: {e}")
            return False
    
    async def check_and_alert(self, furnace_id: str, sensors: List, diagnosis: Dict):
        current_time = datetime.now()
        
        alerts_to_send = []
        
        abnormal_sensors = [s for s in sensors if self._check_single_parameter(s)]
        for sensor in abnormal_sensors:
            key = f"{furnace_id}_{sensor.sensor_id}"
            tracking = self.yellow_tracking[key]
            
            if tracking["start_time"] is None:
                tracking["start_time"] = current_time
                tracking["count"] = 1
            else:
                tracking["count"] += 1
                duration = (current_time - tracking["start_time"]).total_seconds()
                
                if duration >= ALERT_DURATION_YELLOW:
                    alert = {
                        "furnace_id": furnace_id,
                        "level": "yellow",
                        "level_name": ALERT_LEVELS["yellow"]["name"],
                        "type": "参数异常",
                        "message": f"传感器{sensor.sensor_id}({sensor.type})偏离正常值超过20%",
                        "sensor_id": sensor.sensor_id,
                        "value": sensor.value,
                        "timestamp": current_time.isoformat()
                    }
                    alerts_to_send.append(alert)
                    tracking["start_time"] = None
                    tracking["count"] = 0
        
        for key in list(self.yellow_tracking.keys()):
            if not any(s.sensor_id == key.split('_')[-1] and self._check_single_parameter(s) for s in sensors):
                if furnace_id in key:
                    self.yellow_tracking[key] = {"start_time": None, "count": 0}
        
        condition = diagnosis["condition"]
        
        if condition in ["hanging", "slip"]:
            last_alert = self.last_condition_alert.get(furnace_id)
            if last_alert != condition:
                alert = {
                    "furnace_id": furnace_id,
                    "level": "orange",
                    "level_name": ALERT_LEVELS["orange"]["name"],
                    "type": "炉况异常",
                    "message": f"炉况诊断为: {diagnosis['condition_cn']}",
                    "diagnosis": diagnosis,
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
                    "type": "严重炉况异常",
                    "message": f"炉况诊断为: {diagnosis['condition_cn']}",
                    "diagnosis": diagnosis,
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
                        "type": "铁水温度过低",
                        "message": "铁水温度低于1400℃持续超过5分钟",
                        "timestamp": current_time.isoformat()
                    }
                    alerts_to_send.append(alert)
                    tracking["start_time"] = None
                    tracking["count"] = 0
        else:
            self.red_hmt_tracking[furnace_id] = {"start_time": None, "count": 0}
        
        for alert in alerts_to_send:
            self.alerts.insert(0, alert)
            if len(self.alerts) > 500:
                self.alerts.pop()
            await self._send_wechat_notification(alert)
        
        return alerts_to_send
    
    def get_alerts(self, furnace_id: Optional[str] = None, limit: int = 50) -> Dict:
        alerts = self.alerts
        if furnace_id:
            alerts = [a for a in alerts if a["furnace_id"] == furnace_id]
        
        return {
            "alerts": alerts[:limit],
            "total": len(alerts)
        }
