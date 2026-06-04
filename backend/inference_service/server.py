import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

import grpc
from concurrent import futures
import numpy as np
from typing import Dict, List, Tuple, Optional
from datetime import datetime, timedelta
from collections import deque

import inference_pb2
import inference_pb2_grpc

SENSOR_NORMAL_RANGES = {
    "temperature": {"min": 1500, "max": 1600, "unit": "℃"},
    "pressure": {"min": 150, "max": 250, "unit": "kPa"},
    "flow": {"min": 800, "max": 1200, "unit": "m³/h"},
    "co": {"min": 20, "max": 30, "unit": "%"},
    "co2": {"min": 10, "max": 20, "unit": "%"}
}

FEATURE_NAMES = [
    "taphole_temp", "co_hearth", "co2_hearth", "co_shaft", "co2_shaft",
    "hearth_pressure", "shaft_pressure", "hearth_flow", "tuyere_temp",
    "sinter_tfe", "coke_ash", "limestone_ratio", "mgo_content", "al2o3_content"
]

RAW_MATERIAL_FEATURES = [
    "sinter_tfe", "coke_ash", "limestone_ratio", "mgo_content", "al2o3_content"
]

RAW_MATERIAL_DEFAULTS = {
    "sinter_tfe": 58.0,
    "coke_ash": 12.5,
    "limestone_ratio": 8.0,
    "mgo_content": 8.0,
    "al2o3_content": 2.5
}

BATCH_CHANGE_THRESHOLD = 0.15
RETRAIN_INTERVAL_SAMPLES = 30
RETRAIN_INTERVAL_HOURS = 12
MODEL_BLEND_PERIOD = 10

SI_RANGES = {
    "excellent": {"max": 0.40, "grade": "优", "adjustment": "维持当前操作"},
    "good": {"max": 0.55, "grade": "良", "adjustment": "关注趋势，微调风量"},
    "acceptable": {"max": 0.70, "grade": "合格", "adjustment": "适当降硅，减少焦比2-3%"},
    "marginal": {"max": 0.85, "grade": "偏高", "adjustment": "降硅操作：加风降硅，减焦3-5%"},
    "high": {"max": float('inf'), "grade": "超标", "adjustment": "紧急降硅：加风+减焦5-8%+降料线"}
}

S_RANGES = {
    "excellent": {"max": 0.025, "grade": "优", "adjustment": "维持当前操作"},
    "good": {"max": 0.035, "grade": "良", "adjustment": "关注趋势"},
    "acceptable": {"max": 0.050, "grade": "合格", "adjustment": "适当增碱度，加石灰石2-3kg/t"},
    "marginal": {"max": 0.070, "grade": "偏高", "adjustment": "增碱脱硫：加石灰石3-5kg/t，降焦比"},
    "high": {"max": float('inf'), "grade": "超标", "adjustment": "紧急脱硫：加石灰石5-8kg/t，检查炉渣碱度"}
}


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


class SimplifiedRFRegressor:
    def __init__(self, n_estimators: int = 50, max_depth: int = 6, random_state: int = 42):
        self.n_estimators = n_estimators
        self.max_depth = max_depth
        self.random_state = random_state
        self.rng = np.random.RandomState(random_state)
        self.trees = []
        self.feature_importances_ = None
        self._is_fitted = False

    def _bootstrap_sample(self, X: np.ndarray, y: np.ndarray):
        n = len(X)
        indices = self.rng.choice(n, size=n, replace=True)
        return X[indices], y[indices]

    def _find_best_split(self, X: np.ndarray, y: np.ndarray):
        best_mse = float('inf')
        best_feature = 0
        best_threshold = 0.0

        n_features = X.shape[1]
        feature_indices = self.rng.choice(
            n_features, size=max(1, int(np.sqrt(n_features))), replace=False
        )

        for f in feature_indices:
            values = np.unique(X[:, f])
            if len(values) <= 1:
                continue

            percentiles = np.percentile(values, [25, 50, 75])
            for threshold in percentiles:
                left_mask = X[:, f] <= threshold
                right_mask = ~left_mask

                if np.sum(left_mask) < 2 or np.sum(right_mask) < 2:
                    continue

                left_y = y[left_mask]
                right_y = y[right_mask]
                mse = (np.var(left_y) * len(left_y) + np.var(right_y) * len(right_y)) / len(y)

                if mse < best_mse:
                    best_mse = mse
                    best_feature = f
                    best_threshold = threshold

        return best_feature, best_threshold

    def _build_tree(self, X: np.ndarray, y: np.ndarray, depth: int = 0):
        if depth >= self.max_depth or len(y) < 5:
            return {"leaf": True, "value": float(np.mean(y))}

        if np.var(y) < 1e-6:
            return {"leaf": True, "value": float(np.mean(y))}

        feature, threshold = self._find_best_split(X, y)

        left_mask = X[:, feature] <= threshold
        right_mask = ~left_mask

        if np.sum(left_mask) < 2 or np.sum(right_mask) < 2:
            return {"leaf": True, "value": float(np.mean(y))}

        left_tree = self._build_tree(X[left_mask], y[left_mask], depth + 1)
        right_tree = self._build_tree(X[right_mask], y[right_mask], depth + 1)

        return {
            "leaf": False,
            "feature": int(feature),
            "threshold": float(threshold),
            "left": left_tree,
            "right": right_tree
        }

    def _predict_tree(self, tree: Dict, x: np.ndarray) -> float:
        if tree["leaf"]:
            return tree["value"]
        if x[tree["feature"]] <= tree["threshold"]:
            return self._predict_tree(tree["left"], x)
        else:
            return self._predict_tree(tree["right"], x)

    def fit(self, X: np.ndarray, y: np.ndarray):
        self.trees = []
        feature_counts = np.zeros(X.shape[1])

        for _ in range(self.n_estimators):
            X_sample, y_sample = self._bootstrap_sample(X, y)
            tree = self._build_tree(X_sample, y_sample)
            self.trees.append(tree)

            if not tree["leaf"]:
                self._count_features(tree, feature_counts)

        total = np.sum(feature_counts)
        if total > 0:
            self.feature_importances_ = feature_counts / total
        else:
            self.feature_importances_ = np.ones(X.shape[1]) / X.shape[1]

        self._is_fitted = True

    def _count_features(self, tree: Dict, counts: np.ndarray):
        if tree["leaf"]:
            return
        counts[tree["feature"]] += 1
        self._count_features(tree["left"], counts)
        self._count_features(tree["right"], counts)

    def predict(self, X: np.ndarray) -> np.ndarray:
        if not self._is_fitted:
            return np.zeros(len(X))

        predictions = np.zeros(len(X))
        for i, x in enumerate(X):
            tree_preds = [self._predict_tree(tree, x) for tree in self.trees]
            predictions[i] = np.mean(tree_preds)
        return predictions

    def predict_single(self, x: np.ndarray) -> Tuple[float, float]:
        if not self._is_fitted:
            return 0.0, 0.0

        tree_preds = [self._predict_tree(tree, x) for tree in self.trees]
        mean_pred = float(np.mean(tree_preds))
        std_pred = float(np.std(tree_preds))
        return mean_pred, std_pred


class TemperaturePredictorCore:
    VOLATILITY_THRESHOLD = 0.08
    RECENT_WINDOW = 12

    def __init__(self):
        self.holt_model = HoltLinearTrend(alpha=0.3, beta=0.1)
        self.ma_model = RobustMovingAverage(window_size=5)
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
    ) -> List[str]:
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
                alerts.append(
                    f"预计{minutes_ahead}分钟后温度{pred_val:.1f}偏离正常值{deviation*100:.1f}%"
                )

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
                    "location_cn": {"shaft": "炉身", "hearth": "炉缸", "tuyere": "风口", "taphole": "出铁口"}.get(location, location),
                    "predictions": [],
                    "historical": [],
                    "volatility_cv": 0.0,
                    "volatility_regime": "insufficient_data",
                    "model_used": "holt",
                    "mape": 0.0,
                    "alerts": [],
                    "timestamp": datetime.utcnow().isoformat() + "Z"
                }

            aggregated = self._aggregate_by_interval(series, interval_minutes)

            if len(aggregated) < 3:
                return {
                    "furnace_id": furnace_id,
                    "location": location,
                    "location_cn": {"shaft": "炉身", "hearth": "炉缸", "tuyere": "风口", "taphole": "出铁口"}.get(location, location),
                    "predictions": [],
                    "historical": [],
                    "volatility_cv": 0.0,
                    "volatility_regime": "insufficient_data",
                    "model_used": "holt",
                    "mape": 0.0,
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
            if last_time_str.endswith("Z"):
                last_time_str = last_time_str[:-1]
            last_time = datetime.fromisoformat(last_time_str)

            predictions = []
            for i, val in enumerate(forecast_values):
                minutes_ahead = (i + 1) * interval_minutes
                pred_time = last_time + timedelta(minutes=minutes_ahead)

                if regime == "high_volatility":
                    confidence_multiplier = 0.93
                elif regime == "medium_volatility":
                    confidence_multiplier = 0.95
                else:
                    confidence_multiplier = 0.97

                predictions.append({
                    "time": pred_time.isoformat() + "Z",
                    "value": round(val, 2),
                    "lower_bound": round(val * confidence_multiplier, 2),
                    "upper_bound": round(val * (2 - confidence_multiplier), 2)
                })

            historical = []
            for point in series[-len(predictions):]:
                historical.append({
                    "time": point["time"],
                    "value": round(point["value"], 2),
                    "lower_bound": round(point["value"] * 0.97, 2),
                    "upper_bound": round(point["value"] * 1.03, 2)
                })

            alerts = self._check_prediction_alert(furnace_id, forecast_values, "temperature")

            if change_point > 0:
                alerts.append(
                    f"检测到炉况突变点（{len(aggregated) - change_point}步前），已切换为移动平均模型"
                )

            regime_cn = {
                "low_volatility": "低波动",
                "medium_volatility": "中波动",
                "high_volatility": "高波动",
                "insufficient_data": "数据不足",
                "zero_mean": "零均值"
            }.get(regime, regime)

            result = {
                "furnace_id": furnace_id,
                "location": location,
                "location_cn": {"shaft": "炉身", "hearth": "炉缸", "tuyere": "风口", "taphole": "出铁口"}.get(location, location),
                "predictions": predictions,
                "historical": historical,
                "volatility_cv": round(volatility, 4),
                "volatility_regime": regime_cn,
                "model_used": model_used,
                "mape": 0.0,
                "alerts": alerts,
                "timestamp": datetime.utcnow().isoformat() + "Z"
            }

            return result

        except Exception as e:
            print(f"[TemperaturePredictor] Error for {furnace_id}: {e}")
            return {
                "furnace_id": furnace_id,
                "location": location,
                "location_cn": {"shaft": "炉身", "hearth": "炉缸", "tuyere": "风口", "taphole": "出铁口"}.get(location, location),
                "predictions": [],
                "historical": [],
                "volatility_cv": 0.0,
                "volatility_regime": "error",
                "model_used": "holt",
                "mape": 0.0,
                "alerts": [],
                "timestamp": datetime.utcnow().isoformat() + "Z"
            }

    def predict_all_locations(
        self, furnace_id: str, history_data: Dict, forecast_minutes: int = 60
    ) -> Dict:
        results = {}

        for location in ["shaft", "hearth", "tuyere", "taphole"]:
            pred = self.predict_temperature(furnace_id, history_data, location, forecast_minutes)
            results[location] = pred

        return {
            "furnace_id": furnace_id,
            "predictions": results,
            "timestamp": datetime.utcnow().isoformat() + "Z"
        }


class QualityPredictorCore:
    def __init__(self):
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

        return pred, std

    def _ensure_fitted(self):
        if self._is_fitted:
            return

        X, si_y, s_y = self._generate_synthetic_training_data()
        self.si_model.fit(X, si_y)
        self.s_model.fit(X, s_y)
        self._is_fitted = True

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

    def update_model(
        self, sensors: List[Dict], actual_si: float, actual_s: float,
        predicted_si: Optional[float] = None, predicted_s: Optional[float] = None
    ) -> Dict:
        try:
            batch_changed, material_features = self._detect_batch_change(sensors)
            features = self._extract_features(sensors, material_features)
            if features is None:
                return {
                    "status": "error",
                    "message": "无法提取特征",
                    "retrain_triggered": False
                }

            if batch_changed:
                old_batch = self._current_batch.copy()
                self._batch_history.append(old_batch)
                new_batch_id = f"batch_{datetime.utcnow().strftime('%Y%m%d_%H%M')}"
                self._current_batch = {
                    "batch_id": new_batch_id,
                    "change_time": datetime.utcnow().isoformat() + "Z",
                    "material_features": material_features
                }

            self._feature_buffer.append(features)
            self._si_target_buffer.append(actual_si)
            self._s_target_buffer.append(actual_s)

            if predicted_si is not None:
                error_si = actual_si - predicted_si
                self._prediction_error_buffer.append(error_si)

            self._training_count += 1

            retrain_triggered = False
            if self._should_retrain():
                self._retrain_models()
                retrain_triggered = True

            return {
                "status": "success",
                "message": "模型更新成功",
                "retrain_triggered": retrain_triggered
            }

        except Exception as e:
            print(f"[QualityPredictor] Update error: {e}")
            return {
                "status": "error",
                "message": str(e),
                "retrain_triggered": False
            }

    def predict_quality(self, furnace_id: str, sensors: List[Dict], raw_material_features: Optional[Dict] = None) -> Dict:
        try:
            self._ensure_fitted()

            batch_changed, material_features = self._detect_batch_change(sensors)
            if raw_material_features:
                for k, v in raw_material_features.items():
                    if k in material_features:
                        material_features[k] = v

            features = self._extract_features(sensors, material_features)

            if features is None:
                return {
                    "furnace_id": furnace_id,
                    "si_prediction": 0.0,
                    "s_prediction": 0.0,
                    "si_std": 0.0,
                    "s_std": 0.0,
                    "si_class": "error",
                    "s_class": "error",
                    "suggestions": ["缺少必要传感器数据"],
                    "features": [],
                    "raw_material_info": {},
                    "retrain_status": {},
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
            else:
                si_pred, si_std = si_pred_old, si_std_old
                s_pred, s_std = s_pred_old, s_std_old

            si_class = self._classify_si(si_pred)
            s_class = self._classify_s(s_pred)

            feature_list = []
            for i, name in enumerate(FEATURE_NAMES):
                feature_list.append({
                    "name": name,
                    "value": round(float(features[i]), 2)
                })

            suggestions = [si_class["adjustment"], s_class["adjustment"]]

            raw_material_info = {k: round(v, 2) for k, v in material_features.items()}

            retrain_status = {
                "training_count": int(self._training_count),
                "samples_in_buffer": int(len(self._feature_buffer)),
                "avg_prediction_error": int(round(float(np.mean([abs(e) for e in self._prediction_error_buffer])) * 10000) if self._prediction_error_buffer else 0),
                "model_blending": int(self.si_model_new is not None)
            }

            result = {
                "furnace_id": furnace_id,
                "si_prediction": round(si_pred, 4),
                "s_prediction": round(s_pred, 4),
                "si_std": round(si_std, 4),
                "s_std": round(s_std, 4),
                "si_class": si_class["grade"],
                "s_class": s_class["grade"],
                "suggestions": suggestions,
                "features": feature_list,
                "raw_material_info": raw_material_info,
                "retrain_status": retrain_status,
                "timestamp": datetime.utcnow().isoformat() + "Z"
            }

            return result

        except Exception as e:
            print(f"[QualityPredictor] Error for {furnace_id}: {e}")
            import traceback
            traceback.print_exc()
            return {
                "furnace_id": furnace_id,
                "si_prediction": 0.0,
                "s_prediction": 0.0,
                "si_std": 0.0,
                "s_std": 0.0,
                "si_class": "error",
                "s_class": "error",
                "suggestions": [str(e)],
                "features": [],
                "raw_material_info": {},
                "retrain_status": {},
                "timestamp": datetime.utcnow().isoformat() + "Z"
            }


class TemperatureForecastServicer(inference_pb2_grpc.TemperatureForecastServicer):
    def __init__(self):
        self.predictor = TemperaturePredictorCore()

    def _history_to_dict(self, history):
        result = {"history": {}}
        for key, sensor_data_list in history.history.items():
            result["history"][key] = [
                {
                    "sensor_id": d.sensor_id,
                    "value": d.value,
                    "time": d.time,
                    "location": d.location,
                    "type": d.type
                }
                for d in sensor_data_list.data
            ]
        return result

    def PredictTemperature(self, request, context):
        try:
            history_dict = self._history_to_dict(request.history)
            result = self.predictor.predict_temperature(
                request.furnace_id,
                history_dict,
                request.location,
                request.forecast_minutes
            )

            predictions = [
                inference_pb2.PredictionPoint(
                    time=p["time"],
                    value=p["value"],
                    lower_bound=p["lower_bound"],
                    upper_bound=p["upper_bound"]
                )
                for p in result["predictions"]
            ]

            historical = [
                inference_pb2.PredictionPoint(
                    time=p["time"],
                    value=p["value"],
                    lower_bound=p["lower_bound"],
                    upper_bound=p["upper_bound"]
                )
                for p in result["historical"]
            ]

            return inference_pb2.TemperaturePredictResponse(
                furnace_id=result["furnace_id"],
                location=result["location"],
                location_cn=result["location_cn"],
                predictions=predictions,
                historical=historical,
                volatility_cv=result["volatility_cv"],
                volatility_regime=result["volatility_regime"],
                model_used=result["model_used"],
                mape=result["mape"],
                alerts=result["alerts"],
                timestamp=result["timestamp"]
            )
        except Exception as e:
            return inference_pb2.TemperaturePredictResponse(
                furnace_id=request.furnace_id,
                location=request.location,
                location_cn=request.location,
                predictions=[],
                historical=[],
                volatility_cv=0.0,
                volatility_regime="error",
                model_used="error",
                mape=0.0,
                alerts=[f"预测失败: {str(e)}"],
                timestamp=datetime.utcnow().isoformat() + "Z"
            )

    def PredictAllLocations(self, request, context):
        try:
            history_dict = self._history_to_dict(request.history)
            result = self.predictor.predict_all_locations(
                request.furnace_id,
                history_dict,
                request.forecast_minutes
            )

            predictions_map = {}
            for loc, pred in result["predictions"].items():
                predictions_map[loc] = inference_pb2.TemperaturePredictResponse(
                    furnace_id=pred["furnace_id"],
                    location=pred["location"],
                    location_cn=pred["location_cn"],
                    predictions=[
                        inference_pb2.PredictionPoint(
                            time=p["time"],
                            value=p["value"],
                            lower_bound=p["lower_bound"],
                            upper_bound=p["upper_bound"]
                        )
                        for p in pred["predictions"]
                    ],
                    historical=[
                        inference_pb2.PredictionPoint(
                            time=p["time"],
                            value=p["value"],
                            lower_bound=p["lower_bound"],
                            upper_bound=p["upper_bound"]
                        )
                        for p in pred["historical"]
                    ],
                    volatility_cv=pred["volatility_cv"],
                    volatility_regime=pred["volatility_regime"],
                    model_used=pred["model_used"],
                    mape=pred["mape"],
                    alerts=pred["alerts"],
                    timestamp=pred["timestamp"]
                )

            return inference_pb2.AllLocationsResponse(
                furnace_id=result["furnace_id"],
                predictions=predictions_map,
                timestamp=result["timestamp"]
            )
        except Exception as e:
            return inference_pb2.AllLocationsResponse(
                furnace_id=request.furnace_id,
                predictions={},
                timestamp=datetime.utcnow().isoformat() + "Z"
            )

    def CalculateVolatility(self, request, context):
        try:
            values = list(request.values)
            cv, model, regime = self.predictor._calculate_rolling_volatility(values)

            regime_cn = {
                "low_volatility": "低波动",
                "medium_volatility": "中波动",
                "high_volatility": "高波动",
                "insufficient_data": "数据不足",
                "zero_mean": "零均值"
            }.get(regime, regime)

            return inference_pb2.VolatilityResponse(
                cv=round(cv, 4),
                model=model,
                regime=regime_cn
            )
        except Exception as e:
            return inference_pb2.VolatilityResponse(
                cv=0.0,
                model="error",
                regime=f"错误: {str(e)}"
            )


class QualityPredictionServicer(inference_pb2_grpc.QualityPredictionServicer):
    def __init__(self):
        self.predictor = QualityPredictorCore()

    def _sensors_to_dicts(self, sensors):
        return [
            {
                "sensor_id": s.sensor_id,
                "value": s.value,
                "time": s.time,
                "location": s.location,
                "type": s.type
            }
            for s in sensors
        ]

    def PredictQuality(self, request, context):
        try:
            sensors_list = self._sensors_to_dicts(request.sensors)
            raw_material_features = dict(request.raw_material_features)

            result = self.predictor.predict_quality(
                request.furnace_id,
                sensors_list,
                raw_material_features
            )

            return inference_pb2.QualityPredictResponse(
                furnace_id=result["furnace_id"],
                si_prediction=result["si_prediction"],
                s_prediction=result["s_prediction"],
                si_std=result["si_std"],
                s_std=result["s_std"],
                si_class=result["si_class"],
                s_class=result["s_class"],
                suggestions=result["suggestions"],
                features=[
                    inference_pb2.QualityFeature(name=f["name"], value=f["value"])
                    for f in result["features"]
                ],
                raw_material_info=result["raw_material_info"],
                retrain_status=result["retrain_status"],
                timestamp=result["timestamp"]
            )
        except Exception as e:
            return inference_pb2.QualityPredictResponse(
                furnace_id=request.furnace_id,
                si_prediction=0.0,
                s_prediction=0.0,
                si_std=0.0,
                si_class="error",
                s_class="error",
                suggestions=[f"预测失败: {str(e)}"],
                features=[],
                raw_material_info={},
                retrain_status={},
                timestamp=datetime.utcnow().isoformat() + "Z"
            )

    def UpdateModel(self, request, context):
        try:
            sensors_list = self._sensors_to_dicts(request.sensors)
            result = self.predictor.update_model(
                sensors_list,
                request.actual_si,
                request.actual_s
            )

            return inference_pb2.QualityFeedbackResponse(
                status=result["status"],
                message=result["message"],
                retrain_triggered=result["retrain_triggered"]
            )
        except Exception as e:
            return inference_pb2.QualityFeedbackResponse(
                status="error",
                message=f"模型更新失败: {str(e)}",
                retrain_triggered=False
            )

    def GetFeatureNames(self, request, context):
        try:
            return inference_pb2.FeatureNamesResponse(names=FEATURE_NAMES)
        except Exception as e:
            return inference_pb2.FeatureNamesResponse(names=[])


def serve():
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    inference_pb2_grpc.add_TemperatureForecastServicer_to_server(
        TemperatureForecastServicer(), server
    )
    inference_pb2_grpc.add_QualityPredictionServicer_to_server(
        QualityPredictionServicer(), server
    )
    server.add_insecure_port('[::]:50051')
    server.start()
    print("gRPC inference server started on port 50051")
    server.wait_for_termination()


if __name__ == '__main__':
    serve()
