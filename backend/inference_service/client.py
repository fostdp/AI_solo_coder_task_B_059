import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

import grpc
import numpy as np
from typing import Dict, List, Optional, Tuple
from datetime import datetime
from collections import deque
import time

import inference_pb2
import inference_pb2_grpc
from server import (
    HoltLinearTrend,
    RobustMovingAverage,
    SimplifiedRFRegressor,
    TemperaturePredictorCore,
    QualityPredictorCore,
    FEATURE_NAMES,
    SENSOR_NORMAL_RANGES
)


class InferenceClient:
    def __init__(
        self,
        host: str = "localhost",
        port: int = 50051,
        timeout: float = 30.0,
        max_retries: int = 3,
        enable_fallback: bool = True
    ):
        self.host = host
        self.port = port
        self.timeout = timeout
        self.max_retries = max_retries
        self.enable_fallback = enable_fallback
        self._channel = None
        self._temp_stub = None
        self._quality_stub = None
        self._fallback_temp_predictor = None
        self._fallback_quality_predictor = None
        self._connected = False

    def _connect(self):
        if self._channel is None:
            self._channel = grpc.insecure_channel(
                f"{self.host}:{self.port}",
                options=[
                    ("grpc.max_send_message_length", 100 * 1024 * 1024),
                    ("grpc.max_receive_message_length", 100 * 1024 * 1024),
                ]
            )
            self._temp_stub = inference_pb2_grpc.TemperatureForecastStub(self._channel)
            self._quality_stub = inference_pb2_grpc.QualityPredictionStub(self._channel)

    def _check_connection(self) -> bool:
        if not self._connected:
            try:
                self._connect()
                grpc.channel_ready_future(self._channel).result(timeout=2.0)
                self._connected = True
            except Exception:
                self._connected = False
        return self._connected

    def _get_fallback_temp_predictor(self) -> TemperaturePredictorCore:
        if self._fallback_temp_predictor is None:
            self._fallback_temp_predictor = TemperaturePredictorCore()
        return self._fallback_temp_predictor

    def _get_fallback_quality_predictor(self) -> QualityPredictorCore:
        if self._fallback_quality_predictor is None:
            self._fallback_quality_predictor = QualityPredictorCore()
        return self._fallback_quality_predictor

    def _retry_with_fallback(self, func, *args, **kwargs):
        last_error = None
        for attempt in range(self.max_retries):
            try:
                if self._check_connection():
                    return func(*args, **kwargs)
                else:
                    raise grpc.RpcError("Not connected")
            except grpc.RpcError as e:
                last_error = e
                if attempt < self.max_retries - 1:
                    time.sleep(0.5 * (attempt + 1))
                    self._connected = False
                    continue
                break
            except Exception as e:
                last_error = e
                break

        if self.enable_fallback:
            print(f"[InferenceClient] gRPC failed ({last_error}), using fallback local inference")
            kwargs["use_fallback"] = True
            return func(*args, **kwargs)

        raise last_error

    def _build_temperature_history(self, history_data: Dict) -> inference_pb2.TemperatureHistory:
        history = inference_pb2.TemperatureHistory()
        history.furnace_id = history_data.get("furnace_id", "")

        for sensor_id, points in history_data.get("history", {}).items():
            sensor_list = inference_pb2.SensorDataList()
            for point in points:
                if isinstance(point, dict):
                    sensor_data = inference_pb2.SensorData(
                        sensor_id=point.get("sensor_id", sensor_id),
                        value=float(point.get("value", 0.0)),
                        time=point.get("time", ""),
                        location=point.get("location", ""),
                        type=point.get("type", "")
                    )
                    sensor_list.data.append(sensor_data)
            history.history[sensor_id].CopyFrom(sensor_list)

        return history

    def predict_temperature(
        self,
        furnace_id: str,
        history_data: Dict,
        location: str = "shaft",
        forecast_minutes: int = 60,
        use_fallback: bool = False
    ) -> Dict:
        if use_fallback:
            predictor = self._get_fallback_temp_predictor()
            return predictor.predict_temperature(
                furnace_id, history_data, location, forecast_minutes
            )

        def _call():
            history = self._build_temperature_history(history_data)
            request = inference_pb2.TemperaturePredictRequest(
                furnace_id=furnace_id,
                history=history,
                location=location,
                forecast_minutes=forecast_minutes
            )
            response = self._temp_stub.PredictTemperature(request, timeout=self.timeout)
            return self._parse_temp_response(response)

        return self._retry_with_fallback(_call)

    def predict_all_locations(
        self,
        furnace_id: str,
        history_data: Dict,
        forecast_minutes: int = 60,
        use_fallback: bool = False
    ) -> Dict:
        if use_fallback:
            predictor = self._get_fallback_temp_predictor()
            return predictor.predict_all_locations(
                furnace_id, history_data, forecast_minutes
            )

        def _call():
            history = self._build_temperature_history(history_data)
            request = inference_pb2.TemperaturePredictRequest(
                furnace_id=furnace_id,
                history=history,
                forecast_minutes=forecast_minutes
            )
            response = self._temp_stub.PredictAllLocations(request, timeout=self.timeout)
            result = {
                "furnace_id": response.furnace_id,
                "predictions": {},
                "timestamp": response.timestamp
            }
            for loc, pred in response.predictions.items():
                result["predictions"][loc] = self._parse_temp_response(pred)
            return result

        return self._retry_with_fallback(_call)

    def calculate_volatility(
        self,
        values: List[float],
        use_fallback: bool = False
    ) -> Dict:
        if use_fallback:
            predictor = self._get_fallback_temp_predictor()
            cv, model, regime = predictor._calculate_rolling_volatility(values)
            regime_cn = {
                "low_volatility": "低波动",
                "medium_volatility": "中波动",
                "high_volatility": "高波动",
                "insufficient_data": "数据不足",
                "zero_mean": "零均值"
            }.get(regime, regime)
            return {"cv": cv, "model": model, "regime": regime_cn}

        def _call():
            request = inference_pb2.VolatilityRequest(values=values)
            response = self._temp_stub.CalculateVolatility(request, timeout=self.timeout)
            return {
                "cv": response.cv,
                "model": response.model,
                "regime": response.regime
            }

        return self._retry_with_fallback(_call)

    def predict_quality(
        self,
        furnace_id: str,
        sensors: List[Dict],
        raw_material_features: Optional[Dict] = None,
        use_fallback: bool = False
    ) -> Dict:
        if use_fallback:
            predictor = self._get_fallback_quality_predictor()
            return predictor.predict_quality(furnace_id, sensors, raw_material_features)

        def _call():
            sensor_list = [
                inference_pb2.SensorData(
                    sensor_id=s.get("sensor_id", ""),
                    value=float(s.get("value", 0.0)),
                    time=s.get("time", ""),
                    location=s.get("location", ""),
                    type=s.get("type", "")
                )
                for s in sensors
            ]
            request = inference_pb2.QualityPredictRequest(
                furnace_id=furnace_id,
                sensors=sensor_list,
                raw_material_features=raw_material_features or {}
            )
            response = self._quality_stub.PredictQuality(request, timeout=self.timeout)
            return self._parse_quality_response(response)

        return self._retry_with_fallback(_call)

    def update_model(
        self,
        furnace_id: str,
        sensors: List[Dict],
        actual_si: float,
        actual_s: float,
        use_fallback: bool = False
    ) -> Dict:
        if use_fallback:
            predictor = self._get_fallback_quality_predictor()
            return predictor.update_model(sensors, actual_si, actual_s)

        def _call():
            sensor_list = [
                inference_pb2.SensorData(
                    sensor_id=s.get("sensor_id", ""),
                    value=float(s.get("value", 0.0)),
                    time=s.get("time", ""),
                    location=s.get("location", ""),
                    type=s.get("type", "")
                )
                for s in sensors
            ]
            request = inference_pb2.QualityFeedbackRequest(
                furnace_id=furnace_id,
                sensors=sensor_list,
                actual_si=actual_si,
                actual_s=actual_s
            )
            response = self._quality_stub.UpdateModel(request, timeout=self.timeout)
            return {
                "status": response.status,
                "message": response.message,
                "retrain_triggered": response.retrain_triggered
            }

        return self._retry_with_fallback(_call)

    def get_feature_names(self, use_fallback: bool = False) -> List[str]:
        if use_fallback:
            return FEATURE_NAMES.copy()

        def _call():
            request = inference_pb2.Empty()
            response = self._quality_stub.GetFeatureNames(request, timeout=self.timeout)
            return list(response.names)

        return self._retry_with_fallback(_call)

    def _parse_temp_response(self, response) -> Dict:
        predictions = [
            {
                "time": p.time,
                "value": p.value,
                "lower_bound": p.lower_bound,
                "upper_bound": p.upper_bound
            }
            for p in response.predictions
        ]
        historical = [
            {
                "time": p.time,
                "value": p.value,
                "lower_bound": p.lower_bound,
                "upper_bound": p.upper_bound
            }
            for p in response.historical
        ]
        return {
            "furnace_id": response.furnace_id,
            "location": response.location,
            "location_cn": response.location_cn,
            "predictions": predictions,
            "historical": historical,
            "volatility_cv": response.volatility_cv,
            "volatility_regime": response.volatility_regime,
            "model_used": response.model_used,
            "mape": response.mape,
            "alerts": list(response.alerts),
            "timestamp": response.timestamp
        }

    def _parse_quality_response(self, response) -> Dict:
        features = [
            {"name": f.name, "value": f.value}
            for f in response.features
        ]
        return {
            "furnace_id": response.furnace_id,
            "si_prediction": response.si_prediction,
            "s_prediction": response.s_prediction,
            "si_std": response.si_std,
            "s_std": response.s_std,
            "si_class": response.si_class,
            "s_class": response.s_class,
            "suggestions": list(response.suggestions),
            "features": features,
            "raw_material_info": dict(response.raw_material_info),
            "retrain_status": dict(response.retrain_status),
            "timestamp": response.timestamp
        }

    def close(self):
        if self._channel is not None:
            self._channel.close()
            self._channel = None
            self._temp_stub = None
            self._quality_stub = None
            self._connected = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
        return False
