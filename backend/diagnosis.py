import numpy as np
from typing import List, Dict, Tuple, Optional
from dataclasses import dataclass, field
import sys
sys.path.insert(0, '..')
from config.settings import DIAGNOSIS_WEIGHTS

@dataclass
class DiagnosisResult:
    furnace_id: str
    condition: str
    score: float
    details: Dict
    tuyere_temp_score: float
    pressure_gradient_score: float
    gas_utilization_score: float
    hot_metal_temp_score: float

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

FURNACE_CONDITIONS = ["normal", "hanging", "slip", "channeling"]
CONDITION_NAMES_CN = {
    "normal": "顺行",
    "hanging": "悬料",
    "slip": "崩料",
    "channeling": "管道行程"
}

EXPECTED_COUNTS = {
    "tuyere_temp": 20,
    "shaft_pressure": 20,
    "hearth_pressure": 20,
    "co": 16,
    "co2": 16,
    "taphole_temp": 4
}

class FurnaceDiagnosis:
    def __init__(self):
        self.weights = DIAGNOSIS_WEIGHTS
    
    def _validate_data_completeness(self, sensors: List) -> DataCompleteness:
        completeness = DataCompleteness()
        
        tuyere_temps = [s for s in sensors if hasattr(s, 'location') and hasattr(s, 'type') 
                       and s.location == "tuyere" and s.type == "temperature"]
        completeness.tuyere_temp = min(1.0, len(tuyere_temps) / EXPECTED_COUNTS["tuyere_temp"])
        
        shaft_pressures = [s for s in sensors if hasattr(s, 'location') and hasattr(s, 'type')
                          and s.location == "shaft" and s.type == "pressure"]
        completeness.shaft_pressure = min(1.0, len(shaft_pressures) / EXPECTED_COUNTS["shaft_pressure"])
        
        hearth_pressures = [s for s in sensors if hasattr(s, 'location') and hasattr(s, 'type')
                           and s.location == "hearth" and s.type == "pressure"]
        completeness.hearth_pressure = min(1.0, len(hearth_pressures) / EXPECTED_COUNTS["hearth_pressure"])
        
        co_values = [s for s in sensors if hasattr(s, 'type') and s.type == "co"]
        completeness.co = min(1.0, len(co_values) / EXPECTED_COUNTS["co"])
        
        co2_values = [s for s in sensors if hasattr(s, 'type') and s.type == "co2"]
        completeness.co2 = min(1.0, len(co2_values) / EXPECTED_COUNTS["co2"])
        
        taphole_temps = [s for s in sensors if hasattr(s, 'location') and hasattr(s, 'type')
                        and s.location == "taphole" and s.type == "temperature"]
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
    
    def _safe_get_sensor_attr(self, sensor, attr: str, default=None):
        try:
            return getattr(sensor, attr, default)
        except (KeyError, AttributeError, TypeError):
            return default
    
    def _calculate_tuyere_temp_score(self, sensors: List) -> Tuple[float, float]:
        tuyere_temps = []
        for s in sensors:
            loc = self._safe_get_sensor_attr(s, 'location')
            typ = self._safe_get_sensor_attr(s, 'type')
            val = self._safe_get_sensor_attr(s, 'value')
            if loc == "tuyere" and typ == "temperature" and val is not None:
                tuyere_temps.append(val)
        
        completeness = min(1.0, len(tuyere_temps) / EXPECTED_COUNTS["tuyere_temp"])
        
        if len(tuyere_temps) < 2:
            return 50.0, completeness
        
        try:
            mean_temp = np.mean(tuyere_temps)
            std_temp = np.std(tuyere_temps)
            cv = std_temp / mean_temp if mean_temp > 0 else 1.0
            
            if cv < 0.05:
                base_score = 100
            elif cv < 0.1:
                base_score = 80
            elif cv < 0.15:
                base_score = 60
            else:
                base_score = 30
            
            if mean_temp < 1800 or mean_temp > 2300:
                base_score *= 0.7
            
            return base_score, completeness
        except Exception as e:
            print(f"[Diagnosis] Error calculating tuyere temp score: {e}")
            return 50.0, completeness
    
    def _calculate_pressure_gradient_score(self, sensors: List) -> Tuple[float, float]:
        shaft_pressures = []
        hearth_pressures = []
        for s in sensors:
            loc = self._safe_get_sensor_attr(s, 'location')
            typ = self._safe_get_sensor_attr(s, 'type')
            val = self._safe_get_sensor_attr(s, 'value')
            if typ == "pressure" and val is not None:
                if loc == "shaft":
                    shaft_pressures.append(val)
                elif loc == "hearth":
                    hearth_pressures.append(val)
        
        shaft_completeness = min(1.0, len(shaft_pressures) / EXPECTED_COUNTS["shaft_pressure"])
        hearth_completeness = min(1.0, len(hearth_pressures) / EXPECTED_COUNTS["hearth_pressure"])
        completeness = min(shaft_completeness, hearth_completeness)
        
        if len(shaft_pressures) == 0 or len(hearth_pressures) == 0:
            return 50.0, completeness
        
        try:
            shaft_mean = np.mean(shaft_pressures)
            hearth_mean = np.mean(hearth_pressures)
            gradient = hearth_mean - shaft_mean
            
            expected_gradient = 40
            deviation = abs(gradient - expected_gradient) / expected_gradient
            
            if deviation < 0.1:
                base_score = 100
            elif deviation < 0.2:
                base_score = 80
            elif deviation < 0.3:
                base_score = 60
            elif deviation < 0.5:
                base_score = 40
            else:
                base_score = 20
            
            return base_score, completeness
        except Exception as e:
            print(f"[Diagnosis] Error calculating pressure gradient score: {e}")
            return 50.0, completeness
    
    def _calculate_gas_utilization_score(self, sensors: List) -> Tuple[float, float]:
        co_values = []
        co2_values = []
        for s in sensors:
            typ = self._safe_get_sensor_attr(s, 'type')
            val = self._safe_get_sensor_attr(s, 'value')
            if val is not None:
                if typ == "co":
                    co_values.append(val)
                elif typ == "co2":
                    co2_values.append(val)
        
        co_completeness = min(1.0, len(co_values) / EXPECTED_COUNTS["co"])
        co2_completeness = min(1.0, len(co2_values) / EXPECTED_COUNTS["co2"])
        completeness = min(co_completeness, co2_completeness)
        
        if len(co_values) == 0 or len(co2_values) == 0:
            return 50.0, completeness
        
        try:
            co_mean = np.mean(co_values)
            co2_mean = np.mean(co2_values)
            
            if co_mean + co2_mean == 0:
                return 50.0, completeness
            
            utilization = co2_mean / (co_mean + co2_mean)
            
            if utilization > 0.45:
                base_score = 100
            elif utilization > 0.4:
                base_score = 85
            elif utilization > 0.35:
                base_score = 70
            elif utilization > 0.3:
                base_score = 50
            elif utilization > 0.25:
                base_score = 35
            else:
                base_score = 20
            
            return base_score, completeness
        except Exception as e:
            print(f"[Diagnosis] Error calculating gas utilization score: {e}")
            return 50.0, completeness
    
    def _calculate_hot_metal_temp_score(self, sensors: List) -> Tuple[float, float]:
        taphole_temps = []
        for s in sensors:
            loc = self._safe_get_sensor_attr(s, 'location')
            typ = self._safe_get_sensor_attr(s, 'type')
            val = self._safe_get_sensor_attr(s, 'value')
            if loc == "taphole" and typ == "temperature" and val is not None:
                taphole_temps.append(val)
        
        completeness = min(1.0, len(taphole_temps) / EXPECTED_COUNTS["taphole_temp"])
        
        if len(taphole_temps) == 0:
            return 50.0, completeness
        
        try:
            mean_temp = np.mean(taphole_temps)
            
            if mean_temp >= 1450:
                base_score = 100
            elif mean_temp >= 1420:
                base_score = 85
            elif mean_temp >= 1400:
                base_score = 70
            elif mean_temp >= 1380:
                base_score = 50
            elif mean_temp >= 1350:
                base_score = 30
            else:
                base_score = 15
            
            return base_score, completeness
        except Exception as e:
            print(f"[Diagnosis] Error calculating hot metal temp score: {e}")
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
    
    def diagnose(self, furnace_id: str, sensors: List) -> Dict:
        try:
            completeness = self._validate_data_completeness(sensors)
            
            tuyere_base, tuyere_comp = self._calculate_tuyere_temp_score(sensors)
            pressure_base, pressure_comp = self._calculate_pressure_gradient_score(sensors)
            gas_base, gas_comp = self._calculate_gas_utilization_score(sensors)
            hmt_base, hmt_comp = self._calculate_hot_metal_temp_score(sensors)
            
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
            
            available_weights = 0.0
            weighted_sum = 0.0
            
            for key, weight in self.weights.items():
                comp = 0.0
                if key == "tuyere_temp_distribution":
                    comp = tuyere_comp
                elif key == "shaft_pressure_gradient":
                    comp = pressure_comp
                elif key == "gas_utilization":
                    comp = gas_comp
                elif key == "hot_metal_temp":
                    comp = hmt_comp
                
                if comp > 0.1:
                    available_weights += weight
                    weighted_sum += scores.get(key, 50.0) * weight
            
            if available_weights > 0:
                total_score = weighted_sum / available_weights
            else:
                total_score = 50.0
            
            condition = self._determine_condition(scores, total_score)
            
            return {
                "furnace_id": furnace_id,
                "condition": condition,
                "condition_cn": CONDITION_NAMES_CN.get(condition, "未知"),
                "total_score": round(total_score, 1),
                "data_completeness": {
                    "overall": round(completeness.overall() * 100, 1),
                    "tuyere_temp": round(completeness.tuyere_temp * 100, 1),
                    "shaft_pressure": round(completeness.shaft_pressure * 100, 1),
                    "hearth_pressure": round(completeness.hearth_pressure * 100, 1),
                    "co": round(completeness.co * 100, 1),
                    "co2": round(completeness.co2 * 100, 1),
                    "taphole_temp": round(completeness.taphole_temp * 100, 1)
                },
                "scores": {
                    "tuyere_temp_distribution": round(tuyere_score, 1),
                    "shaft_pressure_gradient": round(pressure_score, 1),
                    "gas_utilization": round(gas_score, 1),
                    "hot_metal_temp": round(hmt_score, 1)
                },
                "base_scores": {
                    "tuyere_temp_distribution": round(tuyere_base, 1),
                    "shaft_pressure_gradient": round(pressure_base, 1),
                    "gas_utilization": round(gas_base, 1),
                    "hot_metal_temp": round(hmt_base, 1)
                }
            }
        except Exception as e:
            print(f"[Diagnosis] Critical error in diagnose for {furnace_id}: {e}")
            return {
                "furnace_id": furnace_id,
                "condition": "normal",
                "condition_cn": "顺行(数据异常)",
                "total_score": 50.0,
                "data_completeness": {"overall": 0.0},
                "scores": {
                    "tuyere_temp_distribution": 50.0,
                    "shaft_pressure_gradient": 50.0,
                    "gas_utilization": 50.0,
                    "hot_metal_temp": 50.0
                },
                "error": str(e)
            }
