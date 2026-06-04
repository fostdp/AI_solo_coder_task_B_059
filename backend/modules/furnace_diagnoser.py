import asyncio
import json
import redis
import numpy as np
from typing import List, Dict, Tuple, Optional, Any
from dataclasses import dataclass
from datetime import datetime
import sys
sys.path.insert(0, '..')
from .constants import PUBSUB_CHANNELS, EXPECTED_COUNTS, CONDITION_NAMES_CN
from .weight_config import WeightConfigLoader

@dataclass
class DataCompleteness:
    tuyere_temp: float = 0.0
    shaft_pressure: float = 0.0
    hearth_pressure: float = 0.0
    co: float = 0.0
    co2: float = 0.0
    taphole_temp: float = 0.0
    
    def overall(self) -> float:
        values = [self.tuyere_temp, self.shaft_pressure, self.hearth_pressure, 
                  self.co, self.co2, self.taphole_temp]
        return sum(values) / len(values) if values else 0.0

class FurnaceDiagnoser:
    def __init__(
        self,
        weight_config_path: str = None,
        redis_host: str = "localhost",
        redis_port: int = 6379
    ):
        self.weight_loader = WeightConfigLoader(weight_config_path)
        self.thresholds = self.weight_loader.get_thresholds()
        
        self.redis_client = redis.Redis(
            host=redis_host,
            port=redis_port,
            db=0,
            decode_responses=True
        )
        self.pubsub = self.redis_client.pubsub()
        
        self._running = False
        self._thread = None
        
        self._latest_diagnosis: Dict[str, Dict] = {}
        self._diagnosis_history: List[Dict] = []
        self._state_buffer: Dict[str, List[str]] = {}
    
    def _safe_get_attr(self, sensor: Any, attr: str, default=None):
        try:
            if isinstance(sensor, dict):
                return sensor.get(attr, default)
            return getattr(sensor, attr, default)
        except (KeyError, AttributeError, TypeError):
            return default
    
    def _validate_completeness(self, sensors: List) -> DataCompleteness:
        completeness = DataCompleteness()
        
        tuyere_temps = [s for s in sensors 
                       if self._safe_get_attr(s, 'location') == "tuyere" 
                       and self._safe_get_attr(s, 'type') == "temperature"]
        completeness.tuyere_temp = min(1.0, len(tuyere_temps) / EXPECTED_COUNTS["tuyere_temp"])
        
        shaft_pressures = [s for s in sensors 
                          if self._safe_get_attr(s, 'location') == "shaft" 
                          and self._safe_get_attr(s, 'type') == "pressure"]
        completeness.shaft_pressure = min(1.0, len(shaft_pressures) / EXPECTED_COUNTS["shaft_pressure"])
        
        hearth_pressures = [s for s in sensors 
                           if self._safe_get_attr(s, 'location') == "hearth" 
                           and self._safe_get_attr(s, 'type') == "pressure"]
        completeness.hearth_pressure = min(1.0, len(hearth_pressures) / EXPECTED_COUNTS["hearth_pressure"])
        
        co_values = [s for s in sensors if self._safe_get_attr(s, 'type') == "co"]
        completeness.co = min(1.0, len(co_values) / EXPECTED_COUNTS["co"])
        
        co2_values = [s for s in sensors if self._safe_get_attr(s, 'type') == "co2"]
        completeness.co2 = min(1.0, len(co2_values) / EXPECTED_COUNTS["co2"])
        
        taphole_temps = [s for s in sensors 
                        if self._safe_get_attr(s, 'location') == "taphole" 
                        and self._safe_get_attr(s, 'type') == "temperature"]
        completeness.taphole_temp = min(1.0, len(taphole_temps) / EXPECTED_COUNTS["taphole_temp"])
        
        return completeness
    
    def _degrade_score(self, base_score: float, completeness: float) -> float:
        if completeness >= 0.8:
            return base_score
        elif completeness >= 0.5:
            penalty = (0.8 - completeness) * 50
            return max(0, base_score - penalty)
        elif completeness >= 0.2:
            return base_score * 0.6
        else:
            return 50.0
    
    def _calc_tuyere_temp_score(self, sensors: List) -> Tuple[float, float]:
        t = self.thresholds.get('tuyere_temp', {})
        tuyere_temps = []
        for s in sensors:
            loc = self._safe_get_attr(s, 'location')
            typ = self._safe_get_attr(s, 'type')
            val = self._safe_get_attr(s, 'value')
            if loc == "tuyere" and typ == "temperature" and val is not None:
                tuyere_temps.append(val)
        
        completeness = min(1.0, len(tuyere_temps) / EXPECTED_COUNTS["tuyere_temp"])
        
        if len(tuyere_temps) < 2:
            return 50.0, completeness
        
        try:
            mean_temp = np.mean(tuyere_temps)
            std_temp = np.std(tuyere_temps)
            cv = std_temp / mean_temp if mean_temp > 0 else 1.0
            
            cv_low = t.get('cv_low', 0.05)
            cv_medium = t.get('cv_medium', 0.10)
            cv_high = t.get('cv_high', 0.15)
            min_t = t.get('min_temp', 1800)
            max_t = t.get('max_temp', 2300)
            
            if cv < cv_low:
                base_score = 100
            elif cv < cv_medium:
                base_score = 80
            elif cv < cv_high:
                base_score = 60
            else:
                base_score = 30
            
            if mean_temp < min_t or mean_temp > max_t:
                base_score *= 0.7
            
            return base_score, completeness
        except Exception as e:
            print(f"[Diagnoser] Error in tuyere temp score: {e}")
            return 50.0, completeness
    
    def _calc_pressure_gradient_score(self, sensors: List) -> Tuple[float, float]:
        t = self.thresholds.get('pressure_gradient', {})
        shaft_pressures = []
        hearth_pressures = []
        for s in sensors:
            loc = self._safe_get_attr(s, 'location')
            typ = self._safe_get_attr(s, 'type')
            val = self._safe_get_attr(s, 'value')
            if typ == "pressure" and val is not None:
                if loc == "shaft":
                    shaft_pressures.append(val)
                elif loc == "hearth":
                    hearth_pressures.append(val)
        
        shaft_comp = min(1.0, len(shaft_pressures) / EXPECTED_COUNTS["shaft_pressure"])
        hearth_comp = min(1.0, len(hearth_pressures) / EXPECTED_COUNTS["hearth_pressure"])
        completeness = min(shaft_comp, hearth_comp)
        
        if len(shaft_pressures) == 0 or len(hearth_pressures) == 0:
            return 50.0, completeness
        
        try:
            shaft_mean = np.mean(shaft_pressures)
            hearth_mean = np.mean(hearth_pressures)
            gradient = hearth_mean - shaft_mean
            
            expected = t.get('expected', 40)
            d10 = t.get('deviation_10', 0.10)
            d20 = t.get('deviation_20', 0.20)
            d30 = t.get('deviation_30', 0.30)
            d50 = t.get('deviation_50', 0.50)
            
            deviation = abs(gradient - expected) / expected
            
            if deviation < d10:
                base_score = 100
            elif deviation < d20:
                base_score = 80
            elif deviation < d30:
                base_score = 60
            elif deviation < d50:
                base_score = 40
            else:
                base_score = 20
            
            return base_score, completeness
        except Exception as e:
            print(f"[Diagnoser] Error in pressure gradient score: {e}")
            return 50.0, completeness
    
    def _calc_gas_utilization_score(self, sensors: List) -> Tuple[float, float]:
        t = self.thresholds.get('gas_utilization', {})
        co_values = []
        co2_values = []
        for s in sensors:
            typ = self._safe_get_attr(s, 'type')
            val = self._safe_get_attr(s, 'value')
            if val is not None:
                if typ == "co":
                    co_values.append(val)
                elif typ == "co2":
                    co2_values.append(val)
        
        co_comp = min(1.0, len(co_values) / EXPECTED_COUNTS["co"])
        co2_comp = min(1.0, len(co2_values) / EXPECTED_COUNTS["co2"])
        completeness = min(co_comp, co2_comp)
        
        if len(co_values) == 0 or len(co2_values) == 0:
            return 50.0, completeness
        
        try:
            co_mean = np.mean(co_values)
            co2_mean = np.mean(co2_values)
            
            if co_mean + co2_mean == 0:
                return 50.0, completeness
            
            utilization = co2_mean / (co_mean + co2_mean)
            
            high = t.get('high', 0.45)
            med_high = t.get('medium_high', 0.40)
            med = t.get('medium', 0.35)
            med_low = t.get('medium_low', 0.30)
            low = t.get('low', 0.25)
            
            if utilization > high:
                base_score = 100
            elif utilization > med_high:
                base_score = 85
            elif utilization > med:
                base_score = 70
            elif utilization > med_low:
                base_score = 50
            elif utilization > low:
                base_score = 35
            else:
                base_score = 20
            
            return base_score, completeness
        except Exception as e:
            print(f"[Diagnoser] Error in gas utilization score: {e}")
            return 50.0, completeness
    
    def _calc_hot_metal_temp_score(self, sensors: List) -> Tuple[float, float]:
        t = self.thresholds.get('hot_metal_temp', {})
        taphole_temps = []
        for s in sensors:
            loc = self._safe_get_attr(s, 'location')
            typ = self._safe_get_attr(s, 'type')
            val = self._safe_get_attr(s, 'value')
            if loc == "taphole" and typ == "temperature" and val is not None:
                taphole_temps.append(val)
        
        completeness = min(1.0, len(taphole_temps) / EXPECTED_COUNTS["taphole_temp"])
        
        if len(taphole_temps) == 0:
            return 50.0, completeness
        
        try:
            mean_temp = np.mean(taphole_temps)
            
            very_high = t.get('very_high', 1450)
            high = t.get('high', 1420)
            medium = t.get('medium', 1400)
            med_low = t.get('medium_low', 1380)
            low = t.get('low', 1350)
            
            if mean_temp >= very_high:
                base_score = 100
            elif mean_temp >= high:
                base_score = 85
            elif mean_temp >= medium:
                base_score = 70
            elif mean_temp >= med_low:
                base_score = 50
            elif mean_temp >= low:
                base_score = 30
            else:
                base_score = 15
            
            return base_score, completeness
        except Exception as e:
            print(f"[Diagnoser] Error in hot metal temp score: {e}")
            return 50.0, completeness
    
    def _determine_condition(self, scores: Dict[str, float], total_score: float) -> str:
        tuyere_score = scores.get("tuyere_temp_distribution", 50.0)
        pressure_score = scores.get("shaft_pressure_gradient", 50.0)
        gas_score = scores.get("gas_utilization", 50.0)
        hmt_score = scores.get("hot_metal_temp", 50.0)
        
        if total_score >= 80:
            return "normal"
        
        if pressure_score < 40 and tuyere_score < 50 and hmt_score < 50:
            return "hanging"
        
        if pressure_score < 30 and gas_score < 40:
            return "slip"
        
        if tuyere_score < 40 and gas_score < 30:
            return "channeling"
        
        if total_score >= 60:
            return "normal"
        elif total_score >= 40:
            return "hanging" if pressure_score < 50 else "slip"
        else:
            return "channeling"
    
    def _apply_state_hysteresis(self, furnace_id: str, new_condition: str, buffer_size: int = 3) -> str:
        if furnace_id not in self._state_buffer:
            self._state_buffer[furnace_id] = []
        
        self._state_buffer[furnace_id].append(new_condition)
        if len(self._state_buffer[furnace_id]) > buffer_size:
            self._state_buffer[furnace_id].pop(0)
        
        buffer = self._state_buffer[furnace_id]
        if len(buffer) < buffer_size:
            return new_condition
        
        condition_counts = {}
        for cond in buffer:
            condition_counts[cond] = condition_counts.get(cond, 0) + 1
        
        majority = (buffer_size + 1) // 2
        for cond, count in condition_counts.items():
            if count >= majority:
                return cond
        
        return new_condition
    
    def diagnose(self, furnace_id: str, sensors: List) -> Dict:
        try:
            weights = self.weight_loader.get_weights(furnace_id)
            completeness = self._validate_completeness(sensors)
            
            tuyere_base, tuyere_comp = self._calc_tuyere_temp_score(sensors)
            pressure_base, pressure_comp = self._calc_pressure_gradient_score(sensors)
            gas_base, gas_comp = self._calc_gas_utilization_score(sensors)
            hmt_base, hmt_comp = self._calc_hot_metal_temp_score(sensors)
            
            tuyere_score = self._degrade_score(tuyere_base, tuyere_comp)
            pressure_score = self._degrade_score(pressure_base, pressure_comp)
            gas_score = self._degrade_score(gas_base, gas_comp)
            hmt_score = self._degrade_score(hmt_base, hmt_comp)
            
            scores = {
                "tuyere_temp_distribution": tuyere_score,
                "shaft_pressure_gradient": pressure_score,
                "gas_utilization": gas_score,
                "hot_metal_temp": hmt_score
            }
            
            base_scores = {
                "tuyere_temp_distribution": tuyere_base,
                "shaft_pressure_gradient": pressure_base,
                "gas_utilization": gas_base,
                "hot_metal_temp": hmt_base
            }
            
            available_weights = 0.0
            weighted_sum = 0.0
            comp_map = {
                "tuyere_temp_distribution": tuyere_comp,
                "shaft_pressure_gradient": pressure_comp,
                "gas_utilization": gas_comp,
                "hot_metal_temp": hmt_comp
            }
            
            for key, weight in weights.items():
                comp = comp_map.get(key, 0.0)
                if comp > 0.1:
                    available_weights += weight
                    weighted_sum += scores.get(key, 50.0) * weight
            
            if available_weights > 0:
                total_score = weighted_sum / available_weights
            else:
                total_score = 50.0
            
            raw_condition = self._determine_condition(scores, total_score)
            condition = self._apply_state_hysteresis(furnace_id, raw_condition)
            
            result = {
                "furnace_id": furnace_id,
                "condition": condition,
                "condition_cn": CONDITION_NAMES_CN.get(condition, "未知"),
                "total_score": round(total_score, 1),
                "weights_used": weights,
                "data_completeness": {
                    "overall": round(completeness.overall() * 100, 1),
                    "tuyere_temp": round(completeness.tuyere_temp * 100, 1),
                    "shaft_pressure": round(completeness.shaft_pressure * 100, 1),
                    "hearth_pressure": round(completeness.hearth_pressure * 100, 1),
                    "co": round(completeness.co * 100, 1),
                    "co2": round(completeness.co2 * 100, 1),
                    "taphole_temp": round(completeness.taphole_temp * 100, 1)
                },
                "scores": {k: round(v, 1) for k, v in scores.items()},
                "base_scores": {k: round(v, 1) for k, v in base_scores.items()},
                "timestamp": datetime.utcnow().isoformat() + "Z"
            }
            
            self._latest_diagnosis[furnace_id] = result
            self._diagnosis_history.append(result)
            if len(self._diagnosis_history) > 1000:
                self._diagnosis_history.pop(0)
            
            return result
            
        except Exception as e:
            print(f"[Diagnoser] Critical error for {furnace_id}: {e}")
            return {
                "furnace_id": furnace_id,
                "condition": "normal",
                "condition_cn": "顺行(数据异常)",
                "total_score": 50.0,
                "data_completeness": {"overall": 0.0},
                "scores": {},
                "base_scores": {},
                "weights_used": self.weight_loader.get_weights(furnace_id),
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat() + "Z"
            }
    
    def _publish_diagnosis(self, diagnosis: Dict):
        try:
            self.redis_client.publish(
                PUBSUB_CHANNELS["diagnosis_result"],
                json.dumps(diagnosis)
            )
        except Exception as e:
            print(f"[Diagnoser] Redis publish error: {e}")
    
    def process_cleaned_message(self, message: str):
        try:
            data = json.loads(message)
            furnace_id = data["furnace_id"]
            sensors = data["data"]
            
            diagnosis = self.diagnose(furnace_id, sensors)
            self._publish_diagnosis(diagnosis)
            
            print(f"[Diagnoser] {furnace_id}: {diagnosis['condition_cn']} (score: {diagnosis['total_score']})")
            return diagnosis
            
        except Exception as e:
            print(f"[Diagnoser] Error processing message: {e}")
            return None
    
    def _message_handler(self, message):
        if message["type"] == "message":
            channel = message["channel"]
            data = message["data"]
            
            if channel == PUBSUB_CHANNELS["cleaned_sensor_data"]:
                self.process_cleaned_message(data)
    
    def start(self):
        if self._running:
            return
        
        self._running = True
        self.pubsub.subscribe(**{PUBSUB_CHANNELS["cleaned_sensor_data"]: self._message_handler})
        
        import threading
        self._thread = threading.Thread(target=self._run_forever, daemon=True)
        self._thread.start()
        print("[FurnaceDiagnoser] Started listening for cleaned sensor data")
    
    def _run_forever(self):
        while self._running:
            try:
                self.pubsub.get_message(timeout=1.0)
            except Exception as e:
                print(f"[Diagnoser] PubSub error: {e}")
    
    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=5.0)
        self.pubsub.unsubscribe()
        self.redis_client.close()
        print("[FurnaceDiagnoser] Stopped")
    
    def get_latest_diagnosis(self, furnace_id: str) -> Dict:
        return self._latest_diagnosis.get(furnace_id, {})
    
    def get_all_latest(self) -> Dict[str, Dict]:
        return self._latest_diagnosis.copy()
    
    def reload_weights(self):
        self.weight_loader.reload()
        self.thresholds = self.weight_loader.get_thresholds()
        print("[Diagnoser] Weights reloaded")
