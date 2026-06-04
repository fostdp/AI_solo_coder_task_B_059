import numpy as np
from typing import Dict, List, Tuple, Optional
from datetime import datetime, timedelta
from collections import deque
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', '..'))
from config.settings import SENSOR_NORMAL_RANGES, FURNACES


class HoltLinearTrend:
    def __init__(self, alpha: float = 0.3, beta: float = 0.1):
        self.alpha = alpha
        self.beta = beta

    def fit(self, series: List[float]) -> Tuple[float, float]:
        if len(series) < 2:
            level = series[-1] if series else 0.0
            return level, 0.0

        level = series[0]
        trend = series[1] - series[0]

        for t in range(1, len(series)):
            prev_level = level
            level = self.alpha * series[t] + (1 - self.alpha) * (level + trend)
            trend = self.beta * (level - prev_level) + (1 - self.beta) * trend

        return level, trend

    def predict(self, level: float, trend: float, steps: int) -> List[float]:
        return [level + (h + 1) * trend for h in range(steps)]


class RobustMovingAverage:
    def __init__(self, window_size: int = 5):
        self.window_size = window_size

    def fit(self, series: List[float]) -> Tuple[float, float]:
        if len(series) < 2:
            level = series[-1] if series else 0.0
            return level, 0.0

        recent = series[-self.window_size:] if len(series) >= self.window_size else series
        weights = np.linspace(0.5, 2.0, len(recent))
        weights = weights / np.sum(weights)
        level = float(np.average(recent, weights=weights))

        if len(recent) >= 2:
            n = len(recent)
            xs = np.arange(n)
            coef = np.polyfit(xs, recent, 1)
            trend = float(coef[0])
        else:
            trend = 0.0

        return level, trend

    def predict(self, level: float, trend: float, steps: int) -> List[float]:
        predictions = []
        for h in range(steps):
            decay = np.exp(-h * 0.15)
            pred = level + (h + 1) * trend * decay
            predictions.append(pred)
        return predictions


class TemperaturePredictor:
    VOLATILITY_THRESHOLD = 0.08
    RECENT_WINDOW = 12

    def __init__(self):
        self.holt_model = HoltLinearTrend(alpha=0.3, beta=0.1)
        self.ma_model = RobustMovingAverage(window_size=5)
        self._prediction_cache: Dict[str, Dict] = {}
        self._volatility_history: Dict[str, deque] = {}

    def _calculate_rolling_volatility(self, series: List[float]) -> Tuple[float, str, str]:
        if len(series) < self.RECENT_WINDOW:
            return 0.0, "holt", "insufficient_data"

        recent = series[-self.RECENT_WINDOW:]
        mean_val = float(np.mean(recent))
        if mean_val == 0:
            return 0.0, "holt", "zero_mean"

        cv = float(np.std(recent) / abs(mean_val))

        if cv > self.VOLATILITY_THRESHOLD * 1.5:
            regime = "high_volatility"
            model = "moving_average"
        elif cv > self.VOLATILITY_THRESHOLD:
            regime = "medium_volatility"
            model = "moving_average"
        else:
            regime = "low_volatility"
            model = "holt"

        return cv, model, regime

    def _detect_change_point(self, series: List[float]) -> int:
        if len(series) < 8:
            return -1

        recent = series[-8:]
        first_half = np.mean(recent[:4])
        second_half = np.mean(recent[4:])
        relative_change = abs(second_half - first_half) / abs(first_half) if first_half != 0 else 0

        if relative_change > 0.15:
            return len(series) - 4
        return -1

    def _extract_temperature_series(
        self, furnace_id: str, history_data: Dict, location: str = "shaft"
    ) -> List[Dict]:
        series = []
        if not history_data or "history" not in history_data:
            return series

        for sensor_id, points in history_data["history"].items():
            for point in points:
                if not isinstance(point, dict):
                    continue
                parts = sensor_id.split("_S")
                if len(parts) < 2:
                    continue
                idx = int(parts[1])
                loc_idx = idx % 4
                locations = ["shaft", "hearth", "tuyere", "taphole"]
                sensor_loc = locations[loc_idx]
                if sensor_loc == location and "value" in point and "time" in point:
                    series.append({
                        "time": point["time"],
                        "value": float(point["value"]),
                        "sensor_id": sensor_id
                    })

        series.sort(key=lambda x: x["time"])
        return series

    def _aggregate_by_interval(
        self, series: List[Dict], interval_minutes: int = 10
    ) -> List[float]:
        if not series:
            return []

        buckets: Dict[str, List[float]] = {}
        for point in series:
            try:
                dt = point["time"]
                if isinstance(dt, str):
                    if dt.endswith("Z"):
                        dt = dt[:-1]
                    dt_parsed = datetime.fromisoformat(dt)
                elif isinstance(dt, datetime):
                    dt_parsed = dt
                else:
                    continue

                bucket_key = dt_parsed.replace(
                    minute=(dt_parsed.minute // interval_minutes) * interval_minutes,
                    second=0,
                    microsecond=0
                ).isoformat()
                if bucket_key not in buckets:
                    buckets[bucket_key] = []
                buckets[bucket_key].append(point["value"])
            except (ValueError, TypeError):
                continue

        sorted_keys = sorted(buckets.keys())
        aggregated = []
        for key in sorted_keys:
            values = buckets[key]
            if values:
                aggregated.append(float(np.mean(values)))

        return aggregated

    def _check_prediction_alert(
        self, furnace_id: str, predictions: List[float], sensor_type: str = "temperature"
    ) -> List[Dict]:
        alerts = []
        normal_range = SENSOR_NORMAL_RANGES.get(sensor_type)
        if not normal_range:
            return alerts

        min_val = normal_range["min"]
        max_val = normal_range["max"]
        avg_val = (min_val + max_val) / 2

        for i, pred_val in enumerate(predictions):
            minutes_ahead = (i + 1) * 10
            deviation = abs(pred_val - avg_val) / avg_val

            if deviation > 0.2:
                alerts.append({
                    "minutes_ahead": minutes_ahead,
                    "predicted_value": round(pred_val, 2),
                    "deviation_pct": round(deviation * 100, 1),
                    "severity": "danger" if deviation > 0.3 else "warning",
                    "message": f"预计{minutes_ahead}分钟后温度{pred_val:.1f}偏离正常值{deviation*100:.1f}%"
                })

        return alerts

    def predict_temperature(
        self,
        furnace_id: str,
        history_data: Dict,
        location: str = "shaft",
        forecast_minutes: int = 60,
        interval_minutes: int = 10
    ) -> Dict:
        try:
            series = self._extract_temperature_series(furnace_id, history_data, location)

            if len(series) < 3:
                return {
                    "furnace_id": furnace_id,
                    "location": location,
                    "forecast_minutes": forecast_minutes,
                    "status": "insufficient_data",
                    "message": f"历史数据不足(需要至少3个数据点，当前{len(series)}个)",
                    "predictions": [],
                    "alerts": [],
                    "timestamp": datetime.utcnow().isoformat() + "Z"
                }

            aggregated = self._aggregate_by_interval(series, interval_minutes)

            if len(aggregated) < 3:
                return {
                    "furnace_id": furnace_id,
                    "location": location,
                    "forecast_minutes": forecast_minutes,
                    "status": "insufficient_data",
                    "message": "聚合后数据点不足",
                    "predictions": [],
                    "alerts": [],
                    "timestamp": datetime.utcnow().isoformat() + "Z"
                }

            volatility, model_used, regime = self._calculate_rolling_volatility(aggregated)
            change_point = self._detect_change_point(aggregated)

            if model_used == "moving_average" or change_point > 0:
                if change_point > 0:
                    truncated = aggregated[change_point:]
                    level, trend = self.ma_model.fit(truncated)
                else:
                    level, trend = self.ma_model.fit(aggregated)
            else:
                level, trend = self.holt_model.fit(aggregated)

            steps = max(1, forecast_minutes // interval_minutes)

            if model_used == "moving_average" or change_point > 0:
                forecast_values = self.ma_model.predict(level, trend, steps)
            else:
                forecast_values = self.holt_model.predict(level, trend, steps)

            if furnace_id not in self._volatility_history:
                self._volatility_history[furnace_id] = deque(maxlen=24)
            self._volatility_history[furnace_id].append({
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "cv": round(volatility, 4),
                "regime": regime,
                "model": model_used,
                "change_point": change_point
            })

            last_time_str = series[-1]["time"]
            predictions = []
            for i, val in enumerate(forecast_values):
                minutes_ahead = (i + 1) * interval_minutes

                if regime == "high_volatility":
                    confidence_multiplier = 0.93
                elif regime == "medium_volatility":
                    confidence_multiplier = 0.95
                else:
                    confidence_multiplier = 0.97

                predictions.append({
                    "minutes_ahead": minutes_ahead,
                    "predicted_value": round(val, 2),
                    "confidence_lower": round(val * confidence_multiplier, 2),
                    "confidence_upper": round(val * (2 - confidence_multiplier), 2)
                })

            alerts = self._check_prediction_alert(furnace_id, forecast_values, "temperature")

            if change_point > 0:
                alerts.append({
                    "minutes_ahead": 0,
                    "predicted_value": round(level, 2),
                    "deviation_pct": 0,
                    "severity": "info",
                    "message": f"检测到炉况突变点（{len(aggregated) - change_point}步前），已切换为移动平均模型"
                })

            regime_cn = {
                "low_volatility": "低波动",
                "medium_volatility": "中波动",
                "high_volatility": "高波动"
            }.get(regime, regime)

            result = {
                "furnace_id": furnace_id,
                "location": location,
                "location_cn": {"shaft": "炉身", "hearth": "炉缸", "tuyere": "风口", "taphole": "出铁口"}.get(location, location),
                "forecast_minutes": forecast_minutes,
                "status": "success",
                "current_level": round(level, 2),
                "current_trend": round(trend, 4),
                "trend_direction": "上升" if trend > 0 else "下降" if trend < 0 else "平稳",
                "volatility_cv": round(volatility, 4),
                "volatility_regime": regime_cn,
                "model_used": model_used,
                "model_cn": "Holt双指数平滑" if model_used == "holt" else "鲁棒移动平均",
                "change_point_detected": change_point > 0,
                "change_point_steps_ago": len(aggregated) - change_point if change_point > 0 else None,
                "history_points": len(series),
                "aggregated_points": len(aggregated),
                "predictions": predictions,
                "alerts": alerts,
                "timestamp": datetime.utcnow().isoformat() + "Z"
            }

            self._prediction_cache[furnace_id] = result
            return result

        except Exception as e:
            print(f"[TemperaturePredictor] Error for {furnace_id}: {e}")
            return {
                "furnace_id": furnace_id,
                "location": location,
                "forecast_minutes": forecast_minutes,
                "status": "error",
                "message": str(e),
                "predictions": [],
                "alerts": [],
                "timestamp": datetime.utcnow().isoformat() + "Z"
            }

    def predict_all_locations(
        self, furnace_id: str, history_data: Dict, forecast_minutes: int = 60
    ) -> Dict:
        results = {}
        all_alerts = []

        for location in ["shaft", "hearth", "tuyere", "taphole"]:
            pred = self.predict_temperature(furnace_id, history_data, location, forecast_minutes)
            results[location] = pred
            if pred.get("alerts"):
                all_alerts.extend(pred["alerts"])

        return {
            "furnace_id": furnace_id,
            "forecasts": results,
            "total_alerts": len(all_alerts),
            "alerts": all_alerts,
            "timestamp": datetime.utcnow().isoformat() + "Z"
        }

    def get_cached_prediction(self, furnace_id: str) -> Optional[Dict]:
        return self._prediction_cache.get(furnace_id)
