import numpy as np
from typing import Dict, List, Tuple, Optional
from datetime import datetime, timedelta
from collections import deque
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..', '..'))
from config.settings import SENSOR_NORMAL_RANGES, FURNACES

from .local_inference import (
    HoltLinearTrend,
    RobustMovingAverage,
    TemperaturePredictor as LocalTemperaturePredictor
)

try:
    from inference_service.client import InferenceClient
    _HAS_GRPC_CLIENT = True
except ImportError:
    _HAS_GRPC_CLIENT = False


class TempForecaster:
    VOLATILITY_THRESHOLD = 0.08
    RECENT_WINDOW = 12

    def __init__(self, grpc_host: str = "localhost", grpc_port: int = 50051, use_grpc: bool = True):
        self.grpc_host = grpc_host
        self.grpc_port = grpc_port
        self.use_grpc = use_grpc
        self._grpc_available = False
        self._grpc_client = None

        self.holt_model = HoltLinearTrend(alpha=0.3, beta=0.1)
        self.ma_model = RobustMovingAverage(window_size=5)
        self._local_predictor = LocalTemperaturePredictor()
        self._prediction_cache: Dict[str, Dict] = {}
        self._volatility_history: Dict[str, deque] = {}

        if self.use_grpc and _HAS_GRPC_CLIENT:
            try:
                self._grpc_client = InferenceClient(host=grpc_host, port=grpc_port)
                self._grpc_available = self._grpc_client.check_health()
            except Exception:
                self._grpc_available = False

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

    def _convert_grpc_predict_response(self, response, location: str, forecast_minutes: int, interval_minutes: int) -> Dict:
        predictions = []
        forecast_values = []
        steps = max(1, forecast_minutes // interval_minutes)

        for i, point in enumerate(response.predictions):
            minutes_ahead = (i + 1) * interval_minutes
            forecast_values.append(point.value)
            predictions.append({
                "minutes_ahead": minutes_ahead,
                "predicted_value": round(point.value, 2),
                "confidence_lower": round(point.lower_bound, 2),
                "confidence_upper": round(point.upper_bound, 2)
            })

        alerts = []
        for alert_str in response.alerts:
            alerts.append({
                "minutes_ahead": 0,
                "predicted_value": 0.0,
                "deviation_pct": 0,
                "severity": "info",
                "message": alert_str
            })

        return {
            "furnace_id": response.furnace_id,
            "location": location,
            "location_cn": response.location_cn,
            "forecast_minutes": forecast_minutes,
            "status": "success",
            "current_level": round(response.predictions[0].value, 2) if response.predictions else 0.0,
            "current_trend": 0.0,
            "trend_direction": "平稳",
            "volatility_cv": round(response.volatility_cv, 4),
            "volatility_regime": response.volatility_regime,
            "model_used": response.model_used,
            "model_cn": "Holt双指数平滑" if response.model_used == "holt" else "鲁棒移动平均",
            "change_point_detected": False,
            "change_point_steps_ago": None,
            "history_points": 0,
            "aggregated_points": 0,
            "predictions": predictions,
            "alerts": alerts,
            "timestamp": response.timestamp,
            "source": "grpc"
        }

    def predict_temperature(
        self,
        furnace_id: str,
        history_data: Dict,
        location: str = "shaft",
        forecast_minutes: int = 60,
        interval_minutes: int = 10
    ) -> Dict:
        if self.use_grpc and self._grpc_available:
            try:
                response = self._grpc_client.predict_temperature(
                    furnace_id=furnace_id,
                    history_data=history_data,
                    location=location,
                    forecast_minutes=forecast_minutes
                )
                result = self._convert_grpc_predict_response(response, location, forecast_minutes, interval_minutes)
                self._prediction_cache[furnace_id] = result
                return result
            except Exception:
                self._grpc_available = False

        result = self._local_predictor.predict_temperature(
            furnace_id, history_data, location, forecast_minutes, interval_minutes
        )
        result["source"] = "local"
        self._prediction_cache[furnace_id] = result

        series = self._local_predictor._extract_temperature_series(furnace_id, history_data, location)
        aggregated = self._local_predictor._aggregate_by_interval(series, interval_minutes)
        if len(aggregated) >= self.RECENT_WINDOW:
            volatility, model_used, regime = self._calculate_rolling_volatility(aggregated)
            change_point = self._detect_change_point(aggregated)
            if furnace_id not in self._volatility_history:
                self._volatility_history[furnace_id] = deque(maxlen=24)
            self._volatility_history[furnace_id].append({
                "timestamp": datetime.utcnow().isoformat() + "Z",
                "cv": round(volatility, 4),
                "regime": regime,
                "model": model_used,
                "change_point": change_point
            })

        return result

    def predict_all_locations(
        self, furnace_id: str, history_data: Dict, forecast_minutes: int = 60
    ) -> Dict:
        if self.use_grpc and self._grpc_available:
            try:
                response = self._grpc_client.predict_all_locations(
                    furnace_id=furnace_id,
                    history_data=history_data,
                    forecast_minutes=forecast_minutes
                )
                results = {}
                all_alerts = []
                for loc, pred in response.predictions.items():
                    converted = self._convert_grpc_predict_response(pred, loc, forecast_minutes, 10)
                    results[loc] = converted
                    if converted.get("alerts"):
                        all_alerts.extend(converted["alerts"])

                result = {
                    "furnace_id": furnace_id,
                    "forecasts": results,
                    "total_alerts": len(all_alerts),
                    "alerts": all_alerts,
                    "timestamp": response.timestamp,
                    "source": "grpc"
                }
                return result
            except Exception:
                self._grpc_available = False

        result = self._local_predictor.predict_all_locations(furnace_id, history_data, forecast_minutes)
        result["source"] = "local"
        return result

    def get_cached_prediction(self, furnace_id: str) -> Optional[Dict]:
        return self._prediction_cache.get(furnace_id)
