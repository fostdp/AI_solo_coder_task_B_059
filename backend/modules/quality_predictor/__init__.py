import numpy as np
from typing import Dict, List, Optional, Tuple
from datetime import datetime
from collections import deque
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from .local_inference import (
    SimplifiedRFRegressor,
    FEATURE_NAMES,
    RAW_MATERIAL_FEATURES,
    RAW_MATERIAL_DEFAULTS,
    BATCH_CHANGE_THRESHOLD,
    RETRAIN_INTERVAL_SAMPLES,
    RETRAIN_INTERVAL_HOURS,
    MODEL_BLEND_PERIOD,
    SI_RANGES,
    S_RANGES,
)

try:
    import grpc
    from inference_service import inference_pb2, inference_pb2_grpc
    GRPC_AVAILABLE = True
except ImportError:
    GRPC_AVAILABLE = False

DEFAULT_GRPC_HOST = "localhost"
DEFAULT_GRPC_PORT = 50051


class QualityPredictor:
    def __init__(self, use_grpc: bool = False, grpc_host: str = DEFAULT_GRPC_HOST, grpc_port: int = DEFAULT_GRPC_PORT):
        self.use_grpc = use_grpc and GRPC_AVAILABLE
        self.grpc_host = grpc_host
        self.grpc_port = grpc_port
        self._grpc_channel = None
        self._grpc_stub = None

        self.si_model = SimplifiedRFRegressor(n_estimators=50, max_depth=6, random_state=42)
        self.s_model = SimplifiedRFRegressor(n_estimators=50, max_depth=6, random_state=43)
        self.si_model_new = None
        self.s_model_new = None
        self._is_fitted = False
        self._training_count = 0
        self._blend_count = 0
        self._feature_buffer = deque(maxlen=500)
        self._si_target_buffer = deque(maxlen=500)
        self._s_target_buffer = deque(maxlen=500)
        self._current_batch = {"batch_id": "initial", "change_time": None, "material_features": RAW_MATERIAL_DEFAULTS.copy()}
        self._batch_history = deque(maxlen=20)
        self._prediction_error_buffer = deque(maxlen=20)
        self._last_retrain_time = None

    def _get_grpc_stub(self):
        if not self.use_grpc:
            return None
        try:
            if self._grpc_channel is None:
                self._grpc_channel = grpc.insecure_channel(
                    f"{self.grpc_host}:{self.grpc_port}",
                    options=[("grpc.max_receive_message_length", 10 * 1024 * 1024)]
                )
                self._grpc_stub = inference_pb2_grpc.QualityPredictionStub(self._grpc_channel)
            return self._grpc_stub
        except Exception as e:
            print(f"[QualityPredictor] gRPC connection failed: {e}, falling back to local")
            self.use_grpc = False
            return None

    def _detect_batch_change(self, sensors: List[Dict]) -> Tuple[bool, Dict]:
        raw_material_data = {}
        for s in sensors:
            sensor_id = s.get("sensor_id", "")
            for feat in RAW_MATERIAL_FEATURES:
                if feat in sensor_id.lower() or feat.replace("_", "") in sensor_id.lower():
                    raw_material_data[feat] = s.get("value")
            if s.get("type") == "raw_material":
                raw_material_data[s.get("location", "")] = s.get("value")

        if not raw_material_data:
            return False, self._current_batch["material_features"]

        material_features = self._current_batch["material_features"].copy()
        changed = False
        for feat in RAW_MATERIAL_FEATURES:
            new_val = raw_material_data.get(feat, material_features[feat])
            baseline = material_features[feat]
            if baseline != 0 and abs(new_val - baseline) / abs(baseline) > BATCH_CHANGE_THRESHOLD:
                changed = True
            material_features[feat] = new_val

        return changed, material_features

    def _update_raw_material_features(self, material_features: Dict):
        self._current_batch["material_features"] = material_features

    def _extract_features(
        self, sensors: List[Dict], material_features: Optional[Dict] = None
    ) -> Optional[np.ndarray]:
        features = {}

        for s in sensors:
            sensor_type = s.get("type", "")
            location = s.get("location", "")
            value = s.get("value", 0.0)

            if sensor_type == "temperature" and location == "taphole":
                features["taphole_temp"] = value
            elif sensor_type == "temperature" and location == "tuyere":
                features["tuyere_temp"] = value
            elif sensor_type == "co" and location == "hearth":
                features.setdefault("co_hearth", []).append(value)
            elif sensor_type == "co2" and location == "hearth":
                features.setdefault("co2_hearth", []).append(value)
            elif sensor_type == "co" and location == "shaft":
                features.setdefault("co_shaft", []).append(value)
            elif sensor_type == "co2" and location == "shaft":
                features.setdefault("co2_shaft", []).append(value)
            elif sensor_type == "pressure" and location == "hearth":
                features.setdefault("hearth_pressure", []).append(value)
            elif sensor_type == "pressure" and location == "shaft":
                features.setdefault("shaft_pressure", []).append(value)
            elif sensor_type == "flow" and location == "hearth":
                features.setdefault("hearth_flow", []).append(value)

        if material_features is None:
            material_features = self._current_batch["material_features"]

        for feat in RAW_MATERIAL_FEATURES:
            features[feat] = material_features.get(feat, RAW_MATERIAL_DEFAULTS[feat])

        feature_vector = []
        for name in FEATURE_NAMES:
            val = features.get(name)
            if val is None:
                return None
            if isinstance(val, list):
                feature_vector.append(float(np.mean(val)))
            else:
                feature_vector.append(float(val))

        return np.array(feature_vector)

    def _generate_synthetic_training_data(self, n_samples: int = 200) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        rng = np.random.RandomState(42)

        taphole_temps = rng.normal(1450, 30, n_samples)
        co_hearth = rng.normal(22, 3, n_samples)
        co2_hearth = rng.normal(18, 2, n_samples)
        co_shaft = rng.normal(25, 3, n_samples)
        co2_shaft = rng.normal(15, 2, n_samples)
        hearth_pressure = rng.normal(220, 15, n_samples)
        shaft_pressure = rng.normal(180, 10, n_samples)
        hearth_flow = rng.normal(1000, 80, n_samples)
        tuyere_temps = rng.normal(2000, 50, n_samples)

        sinter_tfe = rng.normal(58.0, 2.0, n_samples)
        coke_ash = rng.normal(12.5, 1.0, n_samples)
        limestone_ratio = rng.normal(8.0, 1.5, n_samples)
        mgo_content = rng.normal(8.0, 1.0, n_samples)
        al2o3_content = rng.normal(2.5, 0.5, n_samples)

        X = np.column_stack([
            taphole_temps, co_hearth, co2_hearth, co_shaft, co2_shaft,
            hearth_pressure, shaft_pressure, hearth_flow, tuyere_temps,
            sinter_tfe, coke_ash, limestone_ratio, mgo_content, al2o3_content
        ])

        si_content = (
            0.30
            + 0.0002 * (taphole_temps - 1450)
            + 0.005 * (co_shaft - 25)
            - 0.003 * (co2_shaft - 15)
            + 0.001 * (hearth_pressure - 220)
            - 0.008 * (sinter_tfe - 58.0)
            + 0.015 * (coke_ash - 12.5)
            + 0.005 * (limestone_ratio - 8.0)
            - 0.010 * (mgo_content - 8.0)
            + 0.008 * (al2o3_content - 2.5)
            + rng.normal(0, 0.05, n_samples)
        )
        si_content = np.clip(si_content, 0.15, 1.0)

        s_content = (
            0.030
            - 0.00005 * (taphole_temps - 1450)
            + 0.001 * (co_hearth - 22)
            + 0.0005 * (hearth_pressure - 220)
            - 0.0003 * (co2_hearth - 18)
            + 0.0002 * (coke_ash - 12.5)
            - 0.00015 * (limestone_ratio - 8.0)
            + 0.0001 * (al2o3_content - 2.5)
            + rng.normal(0, 0.005, n_samples)
        )
        s_content = np.clip(s_content, 0.010, 0.080)

        return X, si_content, s_content

    def _should_retrain(self) -> bool:
        if not self._is_fitted:
            return True

        if len(self._feature_buffer) >= RETRAIN_INTERVAL_SAMPLES:
            return True

        if self._last_retrain_time is None:
            return True

        hours_since = (datetime.utcnow() - self._last_retrain_time).total_seconds() / 3600
        if hours_since >= RETRAIN_INTERVAL_HOURS:
            return True

        if len(self._prediction_error_buffer) >= 5:
            recent_errors = list(self._prediction_error_buffer)[-5:]
            mean_error = float(np.mean([abs(e) for e in recent_errors]))
            if mean_error > 0.15:
                return True

        return False

    def _retrain_models(self):
        if len(self._feature_buffer) < 20:
            return

        X = np.array(list(self._feature_buffer))
        si_y = np.array(list(self._si_target_buffer))
        s_y = np.array(list(self._s_target_buffer))

        self.si_model_new = SimplifiedRFRegressor(n_estimators=50, max_depth=6, random_state=42)
        self.s_model_new = SimplifiedRFRegressor(n_estimators=50, max_depth=6, random_state=43)

        self.si_model_new.fit(X, si_y)
        self.s_model_new.fit(X, s_y)

        self._blend_count = 0
        self._last_retrain_time = datetime.utcnow()

        print(f"[QualityPredictor] New models trained with {len(X)} samples, starting blend period")

    def _blend_predictions(
        self, old_pred: float, new_pred: float, old_std: float, new_std: float
    ) -> Tuple[float, float]:
        if self.si_model_new is None or self._blend_count >= MODEL_BLEND_PERIOD:
            return old_pred, old_std

        blend_weight = self._blend_count / MODEL_BLEND_PERIOD
        pred = old_pred * (1 - blend_weight) + new_pred * blend_weight
        std = old_std * (1 - blend_weight) + new_std * blend_weight

        self._blend_count += 1
        if self._blend_count >= MODEL_BLEND_PERIOD:
            self.si_model = self.si_model_new
            self.s_model = self.s_model_new
            self.si_model_new = None
            self.s_model_new = None
            self._blend_count = 0
            print("[QualityPredictor] Model blend completed, new models active")

        return pred, std

    def _ensure_fitted(self):
        if self._is_fitted:
            return

        X, si_y, s_y = self._generate_synthetic_training_data()
        self.si_model.fit(X, si_y)
        self.s_model.fit(X, s_y)
        self._is_fitted = True
        print("[QualityPredictor] Models trained with synthetic baseline data")

    def _classify_si(self, si_value: float) -> Dict:
        for key, config in SI_RANGES.items():
            if si_value < config["max"]:
                return {"grade": config["grade"], "adjustment": config["adjustment"], "level": key}
        return {"grade": "超标", "adjustment": SI_RANGES["high"]["adjustment"], "level": "high"}

    def _classify_s(self, s_value: float) -> Dict:
        for key, config in S_RANGES.items():
            if s_value < config["max"]:
                return {"grade": config["grade"], "adjustment": config["adjustment"], "level": key}
        return {"grade": "超标", "adjustment": S_RANGES["high"]["adjustment"], "level": "high"}

    def _convert_to_grpc_sensors(self, sensors: List[Dict]) -> List:
        grpc_sensors = []
        for s in sensors:
            grpc_sensor = inference_pb2.SensorData(
                sensor_id=s.get("sensor_id", ""),
                value=float(s.get("value", 0.0)),
                time=s.get("timestamp", ""),
                location=s.get("location", ""),
                type=s.get("type", "")
            )
            grpc_sensors.append(grpc_sensor)
        return grpc_sensors

    def _predict_quality_grpc(self, furnace_id: str, sensors: List[Dict]) -> Optional[Dict]:
        stub = self._get_grpc_stub()
        if stub is None:
            return None

        try:
            grpc_sensors = self._convert_to_grpc_sensors(sensors)
            request = inference_pb2.QualityPredictRequest(
                furnace_id=furnace_id,
                sensors=grpc_sensors,
                raw_material_features=self._current_batch["material_features"]
            )
            response = stub.PredictQuality(request, timeout=5.0)

            si_class = self._classify_si(response.si_prediction)
            s_class = self._classify_s(response.s_prediction)

            feature_dict = {}
            for feat in response.features:
                feature_dict[feat.name] = round(feat.value, 2)

            material_info = {
                "batch_id": self._current_batch["batch_id"],
                "batch_changed_recently": False,
                "features": {k: round(v, 2) for k, v in response.raw_material_info.items()},
                "last_change": self._current_batch.get("change_time")
            }

            retrain_status = {
                "training_count": self._training_count,
                "last_retrain": self._last_retrain_time.isoformat() + "Z" if self._last_retrain_time else None,
                "samples_in_buffer": len(self._feature_buffer),
                "next_retrain_at_samples": RETRAIN_INTERVAL_SAMPLES,
                "next_retrain_at_hours": RETRAIN_INTERVAL_HOURS,
                "avg_prediction_error": round(float(np.mean([abs(e) for e in self._prediction_error_buffer])), 4) if self._prediction_error_buffer else 0.0,
                "model_status": "grpc"
            }

            result = {
                "furnace_id": furnace_id,
                "status": "success",
                "predictions": {
                    "si_content": {
                        "value": round(response.si_prediction, 4),
                        "unit": "%",
                        "confidence_std": round(response.si_std, 4),
                        "confidence_lower": round(max(0, response.si_prediction - 1.96 * response.si_std), 4),
                        "confidence_upper": round(response.si_prediction + 1.96 * response.si_std, 4),
                        "grade": si_class["grade"],
                        "level": si_class["level"],
                        "adjustment": si_class["adjustment"]
                    },
                    "s_content": {
                        "value": round(response.s_prediction, 4),
                        "unit": "%",
                        "confidence_std": round(response.s_std, 4),
                        "confidence_lower": round(max(0, response.s_prediction - 1.96 * response.s_std), 4),
                        "confidence_upper": round(response.s_prediction + 1.96 * response.s_std, 4),
                        "grade": s_class["grade"],
                        "level": s_class["level"],
                        "adjustment": s_class["adjustment"]
                    }
                },
                "input_features": feature_dict,
                "raw_material_info": material_info,
                "retrain_status": retrain_status,
                "feature_importances": {
                    FEATURE_NAMES[i]: round(float(self.si_model.feature_importances_[i]), 4)
                    for i in range(len(FEATURE_NAMES))
                    if self.si_model.feature_importances_ is not None
                },
                "timestamp": response.timestamp
            }

            return result

        except grpc.RpcError as e:
            print(f"[QualityPredictor] gRPC call failed: {e}, falling back to local")
            self.use_grpc = False
            return None
        except Exception as e:
            print(f"[QualityPredictor] gRPC error: {e}, falling back to local")
            self.use_grpc = False
            return None

    def _update_model_grpc(self, sensors: List[Dict], actual_si: float, actual_s: float) -> Optional[Dict]:
        stub = self._get_grpc_stub()
        if stub is None:
            return None

        try:
            grpc_sensors = self._convert_to_grpc_sensors(sensors)
            request = inference_pb2.QualityFeedbackRequest(
                furnace_id="",
                sensors=grpc_sensors,
                actual_si=float(actual_si),
                actual_s=float(actual_s)
            )
            response = stub.UpdateModel(request, timeout=5.0)
            return {"status": response.status, "message": response.message, "retrain_triggered": response.retrain_triggered}
        except grpc.RpcError as e:
            print(f"[QualityPredictor] gRPC update failed: {e}, falling back to local")
            self.use_grpc = False
            return None
        except Exception as e:
            print(f"[QualityPredictor] gRPC update error: {e}, falling back to local")
            self.use_grpc = False
            return None

    def get_feature_names(self) -> List[str]:
        stub = self._get_grpc_stub()
        if stub is not None:
            try:
                request = inference_pb2.Empty()
                response = stub.GetFeatureNames(request, timeout=5.0)
                return list(response.names)
            except Exception as e:
                print(f"[QualityPredictor] gRPC get_feature_names failed: {e}, using local")
                self.use_grpc = False

        return FEATURE_NAMES.copy()

    def update_model(
        self, sensors: List[Dict], actual_si: float, actual_s: float,
        predicted_si: Optional[float] = None, predicted_s: Optional[float] = None
    ):
        if self.use_grpc:
            result = self._update_model_grpc(sensors, actual_si, actual_s)
            if result is not None:
                pass

        batch_changed, material_features = self._detect_batch_change(sensors)
        features = self._extract_features(sensors, material_features)
        if features is None:
            return

        if batch_changed:
            old_batch = self._current_batch.copy()
            self._batch_history.append(old_batch)
            new_batch_id = f"batch_{datetime.utcnow().strftime('%Y%m%d_%H%M')}"
            self._current_batch = {
                "batch_id": new_batch_id,
                "change_time": datetime.utcnow().isoformat() + "Z",
                "material_features": material_features
            }
            print(f"[QualityPredictor] Raw material batch change detected: {old_batch['batch_id']} → {new_batch_id}")

        self._feature_buffer.append(features)
        self._si_target_buffer.append(actual_si)
        self._s_target_buffer.append(actual_s)

        if predicted_si is not None:
            error_si = actual_si - predicted_si
            self._prediction_error_buffer.append(error_si)

        self._training_count += 1

        if self._should_retrain():
            self._retrain_models()

    def predict_quality(self, furnace_id: str, sensors: List[Dict]) -> Dict:
        try:
            self._ensure_fitted()

            if self.use_grpc:
                result = self._predict_quality_grpc(furnace_id, sensors)
                if result is not None:
                    return result

            batch_changed, material_features = self._detect_batch_change(sensors)
            features = self._extract_features(sensors, material_features)

            if features is None:
                return {
                    "furnace_id": furnace_id,
                    "status": "insufficient_features",
                    "message": "缺少必要传感器数据（需要：出铁口温度、CO/CO2、炉缸/炉身压力、炉缸流量）",
                    "timestamp": datetime.utcnow().isoformat() + "Z"
                }

            x = features.reshape(1, -1)
            si_pred_old, si_std_old = self.si_model.predict_single(x[0])
            s_pred_old, s_std_old = self.s_model.predict_single(x[0])

            if self.si_model_new is not None and self.s_model_new is not None:
                si_pred_new, si_std_new = self.si_model_new.predict_single(x[0])
                s_pred_new, s_std_new = self.s_model_new.predict_single(x[0])
                si_pred, si_std = self._blend_predictions(si_pred_old, si_pred_new, si_std_old, si_std_new)
                s_pred, s_std = self._blend_predictions(s_pred_old, s_pred_new, s_std_old, s_std_new)
                model_status = "blending"
            else:
                si_pred, si_std = si_pred_old, si_std_old
                s_pred, s_std = s_pred_old, s_std_old
                model_status = "active"

            si_class = self._classify_si(si_pred)
            s_class = self._classify_s(s_pred)

            feature_dict = {}
            for i, name in enumerate(FEATURE_NAMES):
                feature_dict[name] = round(float(features[i]), 2)

            material_info = {
                "batch_id": self._current_batch["batch_id"],
                "batch_changed_recently": batch_changed,
                "features": {k: round(v, 2) for k, v in material_features.items()},
                "last_change": self._current_batch.get("change_time")
            }

            retrain_status = {
                "training_count": self._training_count,
                "last_retrain": self._last_retrain_time.isoformat() + "Z" if self._last_retrain_time else None,
                "samples_in_buffer": len(self._feature_buffer),
                "next_retrain_at_samples": RETRAIN_INTERVAL_SAMPLES,
                "next_retrain_at_hours": RETRAIN_INTERVAL_HOURS,
                "avg_prediction_error": round(float(np.mean([abs(e) for e in self._prediction_error_buffer])), 4) if self._prediction_error_buffer else 0.0,
                "model_status": model_status
            }

            result = {
                "furnace_id": furnace_id,
                "status": "success",
                "predictions": {
                    "si_content": {
                        "value": round(si_pred, 4),
                        "unit": "%",
                        "confidence_std": round(si_std, 4),
                        "confidence_lower": round(max(0, si_pred - 1.96 * si_std), 4),
                        "confidence_upper": round(si_pred + 1.96 * si_std, 4),
                        "grade": si_class["grade"],
                        "level": si_class["level"],
                        "adjustment": si_class["adjustment"]
                    },
                    "s_content": {
                        "value": round(s_pred, 4),
                        "unit": "%",
                        "confidence_std": round(s_std, 4),
                        "confidence_lower": round(max(0, s_pred - 1.96 * s_std), 4),
                        "confidence_upper": round(s_pred + 1.96 * s_std, 4),
                        "grade": s_class["grade"],
                        "level": s_class["level"],
                        "adjustment": s_class["adjustment"]
                    }
                },
                "input_features": feature_dict,
                "raw_material_info": material_info,
                "retrain_status": retrain_status,
                "feature_importances": {
                    FEATURE_NAMES[i]: round(float(self.si_model.feature_importances_[i]), 4)
                    for i in range(len(FEATURE_NAMES))
                    if self.si_model.feature_importances_ is not None
                },
                "timestamp": datetime.utcnow().isoformat() + "Z"
            }

            return result

        except Exception as e:
            print(f"[QualityPredictor] Error for {furnace_id}: {e}")
            import traceback
            traceback.print_exc()
            return {
                "furnace_id": furnace_id,
                "status": "error",
                "message": str(e),
                "timestamp": datetime.utcnow().isoformat() + "Z"
            }
