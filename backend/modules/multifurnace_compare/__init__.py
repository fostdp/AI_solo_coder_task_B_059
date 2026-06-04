import numpy as np
try:
    from scipy.signal import find_peaks
    SCIPY_AVAILABLE = True
except ImportError:
    SCIPY_AVAILABLE = False
    def find_peaks(x, height=None, distance=None, prominence=None, width=None):
        peaks = []
        if len(x) < 3:
            return np.array(peaks), {}
        for i in range(1, len(x) - 1):
            if x[i] > x[i-1] and x[i] > x[i+1]:
                if height is None or x[i] > height:
                    peaks.append(i)
        return np.array(peaks), {}

from typing import Dict, List, Optional, Tuple
from datetime import datetime, timedelta
import sys
sys.path.insert(0, '..')
from config.settings import FURNACES


class MultiFurnaceCompare:
    def __init__(self, data_pipeline=None):
        self.data_pipeline = data_pipeline
        self._cache: Dict[str, Dict] = {}
        self._cache_ttl = 300

    def _compute_utilization_coefficient(
        self, furnace_id: str, sensors: List[Dict]
    ) -> float:
        hearth_temps = []
        hearth_pressures = []
        hearth_flows = []

        for s in sensors:
            loc = s.get("location", "")
            typ = s.get("type", "")
            val = s.get("value", 0)
            if loc == "hearth":
                if typ == "temperature":
                    hearth_temps.append(val)
                elif typ == "pressure":
                    hearth_pressures.append(val)
                elif typ == "flow":
                    hearth_flows.append(val)

        if not hearth_flows:
            return 0.0

        avg_flow = float(np.mean(hearth_flows))
        base_flow = 1000.0
        coefficient = avg_flow / base_flow * 2.5
        return round(coefficient, 2)

    def _compute_coke_ratio(self, furnace_id: str, sensors: List[Dict]) -> float:
        co_values = []
        co2_values = []
        flows = []

        for s in sensors:
            typ = s.get("type", "")
            val = s.get("value", 0)
            loc = s.get("location", "")
            if typ == "co":
                co_values.append(val)
            elif typ == "co2":
                co2_values.append(val)
            if typ == "flow" and loc == "tuyere":
                flows.append(val)

        if not co_values or not co2_values or not flows:
            return 0.0

        co_mean = float(np.mean(co_values))
        co2_mean = float(np.mean(co2_values))
        utilization = co2_mean / (co_mean + co2_mean) if (co_mean + co2_mean) > 0 else 0.4

        base_coke_ratio = 350.0
        adjusted = base_coke_ratio * (1 - (utilization - 0.4) * 0.5)
        return round(max(280, min(420, adjusted)), 1)

    def _compute_fuel_ratio(self, furnace_id: str, sensors: List[Dict]) -> float:
        coke_ratio = self._compute_coke_ratio(furnace_id, sensors)

        coal_injection = 150.0
        tuyere_temps = [s.get("value", 0) for s in sensors
                       if s.get("type") == "temperature" and s.get("location") == "tuyere"]
        if tuyere_temps:
            temp_factor = float(np.mean(tuyere_temps)) / 2000.0
            coal_injection *= min(1.2, max(0.8, temp_factor))

        return round(coke_ratio + coal_injection, 1)

    def _compute_gas_utilization(self, sensors: List[Dict]) -> float:
        co_values = [s.get("value", 0) for s in sensors if s.get("type") == "co"]
        co2_values = [s.get("value", 0) for s in sensors if s.get("type") == "co2"]

        if not co_values or not co2_values:
            return 0.0

        co_mean = float(np.mean(co_values))
        co2_mean = float(np.mean(co2_values))
        if co_mean + co2_mean == 0:
            return 0.0

        return round(co2_mean / (co_mean + co2_mean) * 100, 1)

    def _compute_avg_taphole_temp(self, sensors: List[Dict]) -> float:
        temps = [s.get("value", 0) for s in sensors
                if s.get("type") == "temperature" and s.get("location") == "taphole"]
        return round(float(np.mean(temps)), 1) if temps else 0.0

    def _detect_production_cycle(
        self, taphole_temp_series: List[Tuple[datetime, float]]
    ) -> Tuple[float, List[datetime]]:
        if len(taphole_temp_series) < 6:
            return 120.0, []

        sorted_series = sorted(taphole_temp_series, key=lambda x: x[0])
        times = [t for t, v in sorted_series]
        values = np.array([v for t, v in sorted_series])

        if len(values) < 10:
            return 120.0, []

        values_normalized = (values - np.mean(values)) / (np.std(values) + 1e-6)

        try:
            peaks, properties = find_peaks(
                values_normalized,
                height=0.3,
                distance=3,
                prominence=0.5,
                width=1
            )
        except Exception:
            return 120.0, []

        if len(peaks) < 2:
            return 120.0, []

        peak_times = [times[i] for i in peaks]

        intervals = []
        for i in range(1, len(peak_times)):
            delta = (peak_times[i] - peak_times[i-1]).total_seconds() / 60.0
            if 30 <= delta <= 360:
                intervals.append(delta)

        if not intervals:
            return 120.0, peak_times

        cycle_minutes = float(np.median(intervals))
        cycle_minutes = max(60.0, min(240.0, cycle_minutes))

        return cycle_minutes, peak_times

    def _extract_taphole_temp_series(self, history_data: Dict) -> List[Tuple[datetime, float]]:
        series = []
        if not history_data or "history" not in history_data:
            return series

        for sensor_id, points in history_data["history"].items():
            sensor_id_lower = sensor_id.lower()
            if "taphole" in sensor_id_lower and "temp" in sensor_id_lower:
                for point in points:
                    try:
                        t = point.get("time", "")
                        v = point.get("value", 0.0)
                        if isinstance(t, str):
                            if t.endswith("Z"):
                                t = t[:-1]
                            dt = datetime.fromisoformat(t)
                            series.append((dt, v))
                    except (ValueError, TypeError):
                        continue
        return series

    def _normalize_by_production_cycle(
        self,
        trend_data: List[Dict],
        cycle_minutes: float,
        target_cycle_minutes: float = 120.0
    ) -> List[Dict]:
        if not trend_data or len(trend_data) < 3:
            return trend_data

        cycle_minutes = max(60.0, min(240.0, cycle_minutes))
        scale_factor = target_cycle_minutes / cycle_minutes

        original_times = []
        original_values = []
        for point in trend_data:
            try:
                t_str = point["time"]
                if t_str.endswith("Z"):
                    t_str = t_str[:-1]
                dt = datetime.fromisoformat(t_str)
                original_times.append(dt)
                original_values.append(point["value"])
            except (ValueError, KeyError, TypeError):
                continue

        if len(original_times) < 3:
            return trend_data

        start_time = original_times[0]
        time_offsets = [(t - start_time).total_seconds() / 60.0 for t in original_times]

        new_offsets = np.array(time_offsets) * scale_factor

        new_times = [start_time + timedelta(minutes=float(offset)) for offset in new_offsets]

        normalized = []
        for i, (new_dt, val) in enumerate(zip(new_times, original_values)):
            hour_key = new_dt.replace(minute=0, second=0, microsecond=0).isoformat()
            normalized.append({
                "time": hour_key,
                "value": val,
                "original_time": original_times[i].isoformat() + "Z",
                "cycle_adjustment_minutes": cycle_minutes,
                "scale_factor": round(scale_factor, 3)
            })

        return normalized

    def get_furnace_kpis(self, furnace_id: str, sensors: List[Dict]) -> Dict:
        return {
            "furnace_id": furnace_id,
            "utilization_coefficient": self._compute_utilization_coefficient(furnace_id, sensors),
            "coke_ratio": self._compute_coke_ratio(furnace_id, sensors),
            "fuel_ratio": self._compute_fuel_ratio(furnace_id, sensors),
            "gas_utilization": self._compute_gas_utilization(sensors),
            "avg_taphole_temp": self._compute_avg_taphole_temp(sensors),
            "timestamp": datetime.utcnow().isoformat() + "Z"
        }

    def compare_furnaces(
        self,
        furnace_data: Dict[str, List[Dict]],
        period: str = "daily"
    ) -> Dict:
        kpis = {}
        for furnace_id in FURNACES:
            sensors = furnace_data.get(furnace_id, [])
            if sensors:
                kpis[furnace_id] = self.get_furnace_kpis(furnace_id, sensors)
            else:
                kpis[furnace_id] = {
                    "furnace_id": furnace_id,
                    "utilization_coefficient": 0.0,
                    "coke_ratio": 0.0,
                    "fuel_ratio": 0.0,
                    "gas_utilization": 0.0,
                    "avg_taphole_temp": 0.0,
                    "timestamp": datetime.utcnow().isoformat() + "Z"
                }

        metrics = ["utilization_coefficient", "coke_ratio", "fuel_ratio", "gas_utilization", "avg_taphole_temp"]
        best = {}
        for metric in metrics:
            values = {fid: kpis[fid].get(metric, 0) for fid in FURNACES}
            valid = {k: v for k, v in values.items() if v > 0}
            if valid:
                if metric in ["utilization_coefficient", "gas_utilization", "avg_taphole_temp"]:
                    best_fid = max(valid, key=valid.get)
                else:
                    best_fid = min(valid, key=valid.get)
                best[metric] = {"furnace_id": best_fid, "value": valid[best_fid]}
            else:
                best[metric] = {"furnace_id": None, "value": 0}

        return {
            "period": period,
            "furnaces": kpis,
            "best_performers": best,
            "timestamp": datetime.utcnow().isoformat() + "Z"
        }

    def get_trend_comparison(
        self,
        furnace_id: str,
        history_data: Dict,
        metric: str = "utilization_coefficient",
        hours: int = 24
    ) -> Dict:
        if not history_data or "history" not in history_data:
            return {
                "furnace_id": furnace_id,
                "metric": metric,
                "trend": [],
                "timestamp": datetime.utcnow().isoformat() + "Z"
            }

        hourly_buckets: Dict[str, List[Dict]] = {}
        for sensor_id, points in history_data["history"].items():
            for point in points:
                try:
                    t = point.get("time", "")
                    if isinstance(t, str):
                        if t.endswith("Z"):
                            t = t[:-1]
                        dt = datetime.fromisoformat(t)
                    else:
                        continue

                    hour_key = dt.replace(minute=0, second=0, microsecond=0).isoformat()
                    if hour_key not in hourly_buckets:
                        hourly_buckets[hour_key] = []
                    hourly_buckets[hour_key].append(point)
                except (ValueError, TypeError):
                    continue

        sorted_hours = sorted(hourly_buckets.keys())
        trend = []

        for hour_key in sorted_hours:
            sensors = hourly_buckets[hour_key]
            kpi_value = 0.0

            if metric == "utilization_coefficient":
                kpi_value = self._compute_utilization_coefficient(furnace_id, sensors)
            elif metric == "coke_ratio":
                kpi_value = self._compute_coke_ratio(furnace_id, sensors)
            elif metric == "fuel_ratio":
                kpi_value = self._compute_fuel_ratio(furnace_id, sensors)
            elif metric == "gas_utilization":
                kpi_value = self._compute_gas_utilization(sensors)
            elif metric == "avg_taphole_temp":
                kpi_value = self._compute_avg_taphole_temp(sensors)

            trend.append({
                "time": hour_key,
                "value": kpi_value
            })

        return {
            "furnace_id": furnace_id,
            "metric": metric,
            "hours": hours,
            "trend": trend,
            "timestamp": datetime.utcnow().isoformat() + "Z"
        }

    def get_multi_furnace_trend(
        self,
        all_history: Dict[str, Dict],
        metric: str = "utilization_coefficient",
        hours: int = 24,
        normalize_by_cycle: bool = True
    ) -> Dict:
        trends = {}
        cycle_info = {}
        for furnace_id in FURNACES:
            history = all_history.get(furnace_id, {})

            if normalize_by_cycle:
                taphole_series = self._extract_taphole_temp_series(history)
                cycle_minutes, peak_times = self._detect_production_cycle(taphole_series)
                cycle_info[furnace_id] = {
                    "detected_cycle_minutes": cycle_minutes,
                    "peak_count": len(peak_times)
                }
            else:
                cycle_minutes = 120.0
                cycle_info[furnace_id] = {"detected_cycle_minutes": cycle_minutes, "peak_count": 0}

            trend_data = self.get_trend_comparison(
                furnace_id, history, metric, hours
            )

            if normalize_by_cycle and cycle_minutes != 120.0 and len(trend_data.get("trend", [])) >= 3:
                original_trend = trend_data.get("trend", [])
                normalized_trend = self._normalize_by_production_cycle(
                    original_trend, cycle_minutes
                )
                trend_data["trend"] = normalized_trend
                trend_data["cycle_normalized"] = True
                trend_data["cycle_adjustment"] = {
                    "original_cycle_minutes": cycle_minutes,
                    "target_cycle_minutes": 120.0,
                    "scale_factor": round(120.0 / cycle_minutes, 3)
                }

            trends[furnace_id] = trend_data

        all_times = set()
        for fid, data in trends.items():
            for point in data.get("trend", []):
                all_times.add(point["time"])

        sorted_times = sorted(all_times)

        merged = []
        for t in sorted_times:
            entry = {"time": t}
            for fid in FURNACES:
                fid_trend = trends[fid].get("trend", [])
                value = next((p["value"] for p in fid_trend if p["time"] == t), None)
                entry[fid] = value
            merged.append(entry)

        return {
            "metric": metric,
            "metric_cn": {
                "utilization_coefficient": "利用系数",
                "coke_ratio": "焦比",
                "fuel_ratio": "燃料比",
                "gas_utilization": "煤气利用率",
                "avg_taphole_temp": "平均铁水温度"
            }.get(metric, metric),
            "hours": hours,
            "furnaces": FURNACES,
            "cycle_normalization_applied": normalize_by_cycle,
            "production_cycles": cycle_info,
            "trend": merged,
            "timestamp": datetime.utcnow().isoformat() + "Z"
        }

    def start(self):
        print("[MultiFurnaceCompare] Started")

    def stop(self):
        print("[MultiFurnaceCompare] Stopped")
