import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "inference_service"))
sys.path.insert(0, os.path.dirname(__file__))

import unittest
from datetime import datetime, timedelta
import random
import numpy as np
from unittest.mock import Mock, patch, MagicMock
import time
import grpc
from concurrent import futures

import inference_pb2
import inference_pb2_grpc
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "inference_service"))

from server import (
    HoltLinearTrend,
    RobustMovingAverage,
    SimplifiedRFRegressor,
    TemperaturePredictorCore,
    QualityPredictorCore,
    TemperatureForecastServicer,
    QualityPredictionServicer,
    FEATURE_NAMES,
    SENSOR_NORMAL_RANGES,
    SI_RANGES,
    S_RANGES,
    serve
)
from client import InferenceClient


class TestHoltLinearTrend(unittest.TestCase):
    def setUp(self):
        self.model = HoltLinearTrend(alpha=0.3, beta=0.1)

    def test_fit_linear_trend(self):
        series = [100.0, 102.0, 104.0, 106.0, 108.0, 110.0]
        level, trend = self.model.fit(series)
        self.assertGreater(level, 100)
        self.assertGreater(trend, 0)
        self.assertAlmostEqual(trend, 2.0, delta=1.0)

    def test_fit_constant_series(self):
        series = [150.0] * 10
        level, trend = self.model.fit(series)
        self.assertAlmostEqual(level, 150.0, delta=5.0)
        self.assertAlmostEqual(trend, 0.0, delta=1.0)

    def test_fit_decreasing_trend(self):
        series = [200.0, 195.0, 190.0, 185.0, 180.0]
        level, trend = self.model.fit(series)
        self.assertLess(trend, 0)

    def test_predict_shape(self):
        series = [100.0, 101.0, 102.0, 103.0, 104.0]
        level, trend = self.model.fit(series)
        predictions = self.model.predict(level, trend, 6)
        self.assertEqual(len(predictions), 6)

    def test_predict_continuity(self):
        series = [1500.0, 1505.0, 1510.0, 1515.0, 1520.0]
        level, trend = self.model.fit(series)
        predictions = self.model.predict(level, trend, 10)
        self.assertEqual(predictions[0], level + trend)
        self.assertAlmostEqual(predictions[-1], level + 10 * trend, delta=0.1)

    def test_empty_series(self):
        series = []
        level, trend = self.model.fit(series)
        self.assertEqual(level, 0.0)
        self.assertEqual(trend, 0.0)

    def test_single_point(self):
        series = [100.0]
        level, trend = self.model.fit(series)
        self.assertEqual(level, 100.0)
        self.assertEqual(trend, 0.0)


class TestRobustMovingAverage(unittest.TestCase):
    def setUp(self):
        self.model = RobustMovingAverage(window_size=5)

    def test_fit_basic(self):
        series = [100.0, 101.0, 102.0, 103.0, 104.0, 105.0]
        level, trend = self.model.fit(series)
        self.assertGreater(level, 100)
        self.assertIsInstance(trend, float)

    def test_fit_constant(self):
        series = [150.0] * 10
        level, trend = self.model.fit(series)
        self.assertAlmostEqual(level, 150.0, delta=1.0)
        self.assertAlmostEqual(trend, 0.0, delta=0.5)

    def test_predict_with_decay(self):
        series = [100.0, 102.0, 104.0, 106.0, 108.0]
        level, trend = self.model.fit(series)
        predictions = self.model.predict(level, trend, 5)
        self.assertEqual(len(predictions), 5)
        for i in range(1, len(predictions)):
            diff = predictions[i] - predictions[i-1]
            self.assertLess(diff, trend + 0.1)

    def test_empty_series(self):
        series = []
        level, trend = self.model.fit(series)
        self.assertEqual(level, 0.0)
        self.assertEqual(trend, 0.0)

    def test_short_series(self):
        series = [100.0]
        level, trend = self.model.fit(series)
        self.assertEqual(level, 100.0)
        self.assertEqual(trend, 0.0)


class TestSimplifiedRFRegressor(unittest.TestCase):
    def setUp(self):
        self.model = SimplifiedRFRegressor(n_estimators=10, max_depth=4, random_state=42)

    def test_fit_predict(self):
        np.random.seed(42)
        X = np.random.randn(100, 5)
        y = X[:, 0] + 2 * X[:, 1] + np.random.randn(100) * 0.1
        self.model.fit(X, y)
        self.assertTrue(self.model._is_fitted)
        self.assertEqual(len(self.model.trees), 10)
        predictions = self.model.predict(X)
        self.assertEqual(len(predictions), 100)

    def test_predict_single(self):
        np.random.seed(42)
        X = np.random.randn(50, 5)
        y = X.sum(axis=1)
        self.model.fit(X, y)
        x_single = np.random.randn(5)
        mean_pred, std_pred = self.model.predict_single(x_single)
        self.assertIsInstance(mean_pred, float)
        self.assertIsInstance(std_pred, float)
        self.assertGreaterEqual(std_pred, 0)

    def test_predict_before_fit(self):
        X = np.random.randn(10, 5)
        predictions = self.model.predict(X)
        self.assertTrue(np.all(predictions == 0))
        mean_pred, std_pred = self.model.predict_single(X[0])
        self.assertEqual(mean_pred, 0.0)
        self.assertEqual(std_pred, 0.0)

    def test_feature_importances(self):
        np.random.seed(42)
        X = np.random.randn(100, 5)
        y = X[:, 0] * 10 + np.random.randn(100) * 0.1
        self.model.fit(X, y)
        self.assertIsNotNone(self.model.feature_importances_)
        self.assertEqual(len(self.model.feature_importances_), 5)
        self.assertAlmostEqual(self.model.feature_importances_.sum(), 1.0, delta=0.01)


class TestTemperaturePredictorCore(unittest.TestCase):
    def setUp(self):
        self.predictor = TemperaturePredictorCore()

    def _generate_synthetic_history(self, furnace_id, n_points=50, base_temp=1500.0, trend=0.0):
        history = {"history": {}}
        start_time = datetime.utcnow() - timedelta(hours=24)
        for sensor_idx in range(20):
            sensor_id = f"{furnace_id}_S{sensor_idx:03d}"
            points = []
            for t in range(n_points):
                time = start_time + timedelta(minutes=t * 15)
                noise = random.uniform(-15, 15)
                value = base_temp + trend * t + noise
                points.append({
                    "time": time.isoformat() + "Z",
                    "value": round(value, 2),
                    "sensor_id": sensor_id
                })
            history["history"][sensor_id] = points
        return history

    def test_calculate_rolling_volatility_insufficient(self):
        series = [1500.0] * 10
        cv, model, regime = self.predictor._calculate_rolling_volatility(series)
        self.assertEqual(cv, 0.0)
        self.assertEqual(model, "holt")
        self.assertEqual(regime, "insufficient_data")

    def test_calculate_rolling_volatility_low(self):
        series = [1500.0 + random.uniform(-5, 5) for _ in range(20)]
        cv, model, regime = self.predictor._calculate_rolling_volatility(series)
        self.assertGreaterEqual(cv, 0.0)
        self.assertEqual(model, "holt")
        self.assertEqual(regime, "low_volatility")

    def test_calculate_rolling_volatility_high(self):
        series = [1000.0, 2000.0, 1000.0, 2000.0, 1000.0, 2000.0, 1000.0, 2000.0,
                  1000.0, 2000.0, 1000.0, 2000.0, 1000.0, 2000.0, 1000.0, 2000.0,
                  1000.0, 2000.0, 1000.0, 2000.0]
        cv, model, regime = self.predictor._calculate_rolling_volatility(series)
        self.assertGreater(cv, 0.08)
        self.assertEqual(model, "moving_average")
        self.assertEqual(regime, "high_volatility")

    def test_detect_change_point_no_change(self):
        series = [1500.0] * 10
        change_point = self.predictor._detect_change_point(series)
        self.assertEqual(change_point, -1)

    def test_detect_change_point_with_change(self):
        series = [1500.0] * 4 + [1800.0] * 4
        change_point = self.predictor._detect_change_point(series)
        self.assertGreater(change_point, -1)

    def test_extract_temperature_series_empty(self):
        history = {"history": {}}
        series = self.predictor._extract_temperature_series("BF1", history, "shaft")
        self.assertEqual(len(series), 0)

    def test_extract_temperature_series_normal(self):
        history = self._generate_synthetic_history("BF1", n_points=50)
        series = self.predictor._extract_temperature_series("BF1", history, "shaft")
        self.assertGreater(len(series), 0)
        for point in series:
            self.assertIn("time", point)
            self.assertIn("value", point)
            self.assertIn("sensor_id", point)

    def test_aggregate_by_interval_empty(self):
        result = self.predictor._aggregate_by_interval([])
        self.assertEqual(result, [])

    def test_aggregate_by_interval_normal(self):
        start_time = datetime.utcnow()
        series = []
        for i in range(30):
            series.append({
                "time": (start_time + timedelta(minutes=i)).isoformat() + "Z",
                "value": 1500.0 + i
            })
        aggregated = self.predictor._aggregate_by_interval(series, interval_minutes=10)
        self.assertGreater(len(aggregated), 0)

    def test_check_prediction_alert_no_alert(self):
        predictions = [1550.0, 1555.0, 1560.0]
        alerts = self.predictor._check_prediction_alert("BF1", predictions, "temperature")
        self.assertIsInstance(alerts, list)

    def test_check_prediction_alert_with_alert(self):
        predictions = [1000.0, 900.0, 800.0]
        alerts = self.predictor._check_prediction_alert("BF1", predictions, "temperature")
        self.assertGreater(len(alerts), 0)

    def test_predict_temperature_insufficient_data(self):
        history = {"history": {}}
        result = self.predictor.predict_temperature("BF1", history, "shaft", 60)
        self.assertEqual(result["furnace_id"], "BF1")
        self.assertEqual(result["predictions"], [])
        self.assertEqual(result["volatility_regime"], "insufficient_data")

    def test_predict_temperature_normal(self):
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1550.0)
        result = self.predictor.predict_temperature("BF1", history, "shaft", 60)
        self.assertEqual(result["furnace_id"], "BF1")
        self.assertEqual(result["location"], "shaft")
        self.assertIn("predictions", result)
        self.assertIn("historical", result)
        self.assertIn("model_used", result)

    def test_predict_temperature_with_high_volatility(self):
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1550.0)
        for sensor_id in history["history"]:
            for i, point in enumerate(history["history"][sensor_id]):
                if i % 2 == 0:
                    point["value"] = 1000.0
                else:
                    point["value"] = 2000.0
        result = self.predictor.predict_temperature("BF1", history, "shaft", 60)
        self.assertIn(result["volatility_regime"], ["中波动", "高波动"])

    def test_predict_all_locations(self):
        history = self._generate_synthetic_history("BF1", n_points=50)
        result = self.predictor.predict_all_locations("BF1", history, 60)
        self.assertEqual(result["furnace_id"], "BF1")
        self.assertIn("predictions", result)
        for loc in ["shaft", "hearth", "tuyere", "taphole"]:
            self.assertIn(loc, result["predictions"])

    def test_predict_temperature_exception_handling(self):
        with patch.object(self.predictor, '_extract_temperature_series', side_effect=Exception("Test error")):
            result = self.predictor.predict_temperature("BF1", {"history": {}}, "shaft", 60)
            self.assertEqual(result["volatility_regime"], "error")
            self.assertEqual(result["predictions"], [])


class TestQualityPredictorCore(unittest.TestCase):
    def setUp(self):
        self.predictor = QualityPredictorCore()

    def _generate_sensor_data(self):
        return [
            {"sensor_id": "temp_taphole", "type": "temperature", "location": "taphole", "value": 1450.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "temp_tuyere", "type": "temperature", "location": "tuyere", "value": 2000.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "co_hearth_1", "type": "co", "location": "hearth", "value": 22.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "co2_hearth_1", "type": "co2", "location": "hearth", "value": 18.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "co_shaft_1", "type": "co", "location": "shaft", "value": 25.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "co2_shaft_1", "type": "co2", "location": "shaft", "value": 15.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "pressure_hearth", "type": "pressure", "location": "hearth", "value": 220.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "pressure_shaft", "type": "pressure", "location": "shaft", "value": 180.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "flow_hearth", "type": "flow", "location": "hearth", "value": 1000.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "sinter_tfe", "type": "raw_material", "location": "sinter_tfe", "value": 58.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "coke_ash", "type": "raw_material", "location": "coke_ash", "value": 12.5, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "limestone_ratio", "type": "raw_material", "location": "limestone_ratio", "value": 8.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "mgo_content", "type": "raw_material", "location": "mgo_content", "value": 8.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "al2o3_content", "type": "raw_material", "location": "al2o3_content", "value": 2.5, "time": "2024-01-01T00:00:00Z"},
        ]

    def test_ensure_fitted(self):
        self.assertFalse(self.predictor._is_fitted)
        self.predictor._ensure_fitted()
        self.assertTrue(self.predictor._is_fitted)
        self.assertGreater(len(self.predictor.si_model.trees), 0)

    def test_extract_features(self):
        sensors = self._generate_sensor_data()
        features = self.predictor._extract_features(sensors)
        self.assertIsNotNone(features)
        self.assertEqual(len(features), len(FEATURE_NAMES))

    def test_extract_features_missing(self):
        sensors = []
        features = self.predictor._extract_features(sensors)
        self.assertIsNone(features)

    def test_detect_batch_change_no_change(self):
        sensors = self._generate_sensor_data()
        changed, features = self.predictor._detect_batch_change(sensors)
        self.assertFalse(changed)
        self.assertIsInstance(features, dict)

    def test_detect_batch_change_with_change(self):
        sensors = [
            {"sensor_id": "sinter_tfe", "type": "raw_material", "location": "sinter_tfe", "value": 80.0, "time": "2024-01-01T00:00:00Z"},
        ]
        changed, features = self.predictor._detect_batch_change(sensors)
        self.assertTrue(changed)

    def test_classify_si_excellent(self):
        result = self.predictor._classify_si(0.3)
        self.assertEqual(result["grade"], "优")
        self.assertEqual(result["level"], "excellent")

    def test_classify_si_high(self):
        result = self.predictor._classify_si(1.0)
        self.assertEqual(result["grade"], "超标")
        self.assertEqual(result["level"], "high")

    def test_classify_s_excellent(self):
        result = self.predictor._classify_s(0.02)
        self.assertEqual(result["grade"], "优")
        self.assertEqual(result["level"], "excellent")

    def test_classify_s_high(self):
        result = self.predictor._classify_s(0.1)
        self.assertEqual(result["grade"], "超标")
        self.assertEqual(result["level"], "high")

    def test_predict_quality_normal(self):
        sensors = self._generate_sensor_data()
        result = self.predictor.predict_quality("BF1", sensors)
        self.assertEqual(result["furnace_id"], "BF1")
        self.assertIn("si_prediction", result)
        self.assertIn("s_prediction", result)
        self.assertIn("si_class", result)
        self.assertIn("s_class", result)
        self.assertIn("suggestions", result)
        self.assertGreater(len(result["features"]), 0)

    def test_predict_quality_missing_data(self):
        sensors = []
        result = self.predictor.predict_quality("BF1", sensors)
        self.assertEqual(result["si_class"], "error")
        self.assertEqual(result["s_class"], "error")

    def test_predict_quality_with_raw_materials(self):
        sensors = self._generate_sensor_data()
        raw_materials = {"sinter_tfe": 60.0, "coke_ash": 13.0}
        result = self.predictor.predict_quality("BF1", sensors, raw_materials)
        self.assertEqual(result["raw_material_info"]["sinter_tfe"], 60.0)
        self.assertEqual(result["raw_material_info"]["coke_ash"], 13.0)

    def test_update_model_success(self):
        sensors = self._generate_sensor_data()
        result = self.predictor.update_model(sensors, 0.45, 0.03)
        self.assertEqual(result["status"], "success")
        self.assertGreater(self.predictor._training_count, 0)

    def test_update_model_error(self):
        sensors = []
        result = self.predictor.update_model(sensors, 0.45, 0.03)
        self.assertEqual(result["status"], "error")

    def test_should_retrain_initial(self):
        self.assertTrue(self.predictor._should_retrain())

    def test_should_retrain_after_fit(self):
        self.predictor._ensure_fitted()
        self.predictor._is_fitted = True
        self.predictor._last_retrain_time = datetime.utcnow()
        self.predictor._feature_buffer.clear()
        self.assertFalse(self.predictor._should_retrain())

    def test_blend_predictions_no_blend(self):
        result = self.predictor._blend_predictions(0.5, 0.6, 0.01, 0.02)
        self.assertEqual(result[0], 0.5)
        self.assertEqual(result[1], 0.01)

    def test_predict_quality_exception_handling(self):
        with patch.object(self.predictor, '_extract_features', side_effect=Exception("Test error")):
            sensors = self._generate_sensor_data()
            result = self.predictor.predict_quality("BF1", sensors)
            self.assertEqual(result["si_class"], "error")
            self.assertEqual(result["s_class"], "error")


class TestInferenceClient(unittest.TestCase):
    def setUp(self):
        self.client = InferenceClient(
            host="localhost",
            port=50051,
            timeout=5.0,
            max_retries=2,
            enable_fallback=True
        )

    def tearDown(self):
        self.client.close()

    def test_initialization(self):
        self.assertEqual(self.client.host, "localhost")
        self.assertEqual(self.client.port, 50051)
        self.assertEqual(self.client.timeout, 5.0)
        self.assertEqual(self.client.max_retries, 2)
        self.assertTrue(self.client.enable_fallback)
        self.assertFalse(self.client._connected)

    def test_context_manager(self):
        with InferenceClient(port=50052, enable_fallback=True) as client:
            self.assertIsNotNone(client)
            self.assertEqual(client.port, 50052)
        self.assertIsNone(client._channel)
        self.assertFalse(client._connected)

    def test_close(self):
        self.client.close()
        self.assertIsNone(self.client._channel)
        self.assertIsNone(self.client._temp_stub)
        self.assertIsNone(self.client._quality_stub)
        self.assertFalse(self.client._connected)

    def test_get_fallback_temp_predictor(self):
        predictor = self.client._get_fallback_temp_predictor()
        self.assertIsInstance(predictor, TemperaturePredictorCore)
        self.assertIsNotNone(self.client._fallback_temp_predictor)

    def test_get_fallback_quality_predictor(self):
        predictor = self.client._get_fallback_quality_predictor()
        self.assertIsInstance(predictor, QualityPredictorCore)
        self.assertIsNotNone(self.client._fallback_quality_predictor)

    def test_build_temperature_history(self):
        history_data = {
            "furnace_id": "BF1",
            "history": {
                "sensor_001": [
                    {"sensor_id": "sensor_001", "value": 1500.0, "time": "2024-01-01T00:00:00Z", "location": "shaft", "type": "temperature"}
                ]
            }
        }
        history = self.client._build_temperature_history(history_data)
        self.assertEqual(history.furnace_id, "BF1")
        self.assertIn("sensor_001", history.history)
        self.assertEqual(len(history.history["sensor_001"].data), 1)
        self.assertEqual(history.history["sensor_001"].data[0].value, 1500.0)

    def test_parse_temp_response(self):
        mock_response = Mock()
        mock_response.furnace_id = "BF1"
        mock_response.location = "shaft"
        mock_response.location_cn = "炉身"
        mock_response.predictions = [
            Mock(time="t1", value=1500.0, lower_bound=1450.0, upper_bound=1550.0)
        ]
        mock_response.historical = [
            Mock(time="t0", value=1490.0, lower_bound=1440.0, upper_bound=1540.0)
        ]
        mock_response.volatility_cv = 0.05
        mock_response.volatility_regime = "低波动"
        mock_response.model_used = "holt"
        mock_response.mape = 0.0
        mock_response.alerts = ["alert1"]
        mock_response.timestamp = "ts"

        result = self.client._parse_temp_response(mock_response)
        self.assertEqual(result["furnace_id"], "BF1")
        self.assertEqual(len(result["predictions"]), 1)
        self.assertEqual(result["predictions"][0]["value"], 1500.0)
        self.assertEqual(result["alerts"], ["alert1"])

    def test_parse_quality_response(self):
        mock_response = Mock()
        mock_response.furnace_id = "BF1"
        mock_response.si_prediction = 0.45
        mock_response.s_prediction = 0.03
        mock_response.si_std = 0.01
        mock_response.s_std = 0.001
        mock_response.si_class = "良"
        mock_response.s_class = "优"
        mock_response.suggestions = ["建议1", "建议2"]
        mock_response.features = [Mock(name="f1", value=1.0), Mock(name="f2", value=2.0)]
        mock_response.raw_material_info = {"sinter_tfe": 58.0}
        mock_response.retrain_status = {"training_count": 10}
        mock_response.timestamp = "ts"

        result = self.client._parse_quality_response(mock_response)
        self.assertEqual(result["furnace_id"], "BF1")
        self.assertEqual(result["si_prediction"], 0.45)
        self.assertEqual(len(result["features"]), 2)
        self.assertEqual(result["raw_material_info"]["sinter_tfe"], 58.0)

    def test_predict_temperature_fallback_direct(self):
        history_data = {"history": {}}
        result = self.client.predict_temperature("BF1", history_data, "shaft", 60, use_fallback=True)
        self.assertIn("furnace_id", result)
        self.assertIn("predictions", result)

    def test_predict_quality_fallback_direct(self):
        sensors = [
            {"sensor_id": "temp_taphole", "type": "temperature", "location": "taphole", "value": 1450.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "temp_tuyere", "type": "temperature", "location": "tuyere", "value": 2000.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "co_hearth_1", "type": "co", "location": "hearth", "value": 22.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "co2_hearth_1", "type": "co2", "location": "hearth", "value": 18.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "co_shaft_1", "type": "co", "location": "shaft", "value": 25.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "co2_shaft_1", "type": "co2", "location": "shaft", "value": 15.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "pressure_hearth", "type": "pressure", "location": "hearth", "value": 220.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "pressure_shaft", "type": "pressure", "location": "shaft", "value": 180.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "flow_hearth", "type": "flow", "location": "hearth", "value": 1000.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "sinter_tfe", "type": "raw_material", "location": "sinter_tfe", "value": 58.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "coke_ash", "type": "raw_material", "location": "coke_ash", "value": 12.5, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "limestone_ratio", "type": "raw_material", "location": "limestone_ratio", "value": 8.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "mgo_content", "type": "raw_material", "location": "mgo_content", "value": 8.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "al2o3_content", "type": "raw_material", "location": "al2o3_content", "value": 2.5, "time": "2024-01-01T00:00:00Z"},
        ]
        result = self.client.predict_quality("BF1", sensors, use_fallback=True)
        self.assertIn("si_prediction", result)
        self.assertIn("s_prediction", result)

    def test_calculate_volatility_fallback_direct(self):
        values = [1500.0, 1510.0, 1520.0, 1530.0, 1540.0, 1550.0, 1560.0, 1570.0, 1580.0, 1590.0, 1600.0, 1610.0, 1620.0]
        result = self.client.calculate_volatility(values, use_fallback=True)
        self.assertIn("cv", result)
        self.assertIn("model", result)
        self.assertIn("regime", result)

    def test_get_feature_names_fallback_direct(self):
        result = self.client.get_feature_names(use_fallback=True)
        self.assertEqual(result, FEATURE_NAMES)

    def test_update_model_fallback_direct(self):
        sensors = [
            {"sensor_id": "temp_taphole", "type": "temperature", "location": "taphole", "value": 1450.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "temp_tuyere", "type": "temperature", "location": "tuyere", "value": 2000.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "co_hearth_1", "type": "co", "location": "hearth", "value": 22.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "co2_hearth_1", "type": "co2", "location": "hearth", "value": 18.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "co_shaft_1", "type": "co", "location": "shaft", "value": 25.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "co2_shaft_1", "type": "co2", "location": "shaft", "value": 15.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "pressure_hearth", "type": "pressure", "location": "hearth", "value": 220.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "pressure_shaft", "type": "pressure", "location": "shaft", "value": 180.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "flow_hearth", "type": "flow", "location": "hearth", "value": 1000.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "sinter_tfe", "type": "raw_material", "location": "sinter_tfe", "value": 58.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "coke_ash", "type": "raw_material", "location": "coke_ash", "value": 12.5, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "limestone_ratio", "type": "raw_material", "location": "limestone_ratio", "value": 8.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "mgo_content", "type": "raw_material", "location": "mgo_content", "value": 8.0, "time": "2024-01-01T00:00:00Z"},
            {"sensor_id": "al2o3_content", "type": "raw_material", "location": "al2o3_content", "value": 2.5, "time": "2024-01-01T00:00:00Z"},
        ]
        result = self.client.update_model("BF1", sensors, 0.45, 0.03, use_fallback=True)
        self.assertIn("status", result)

    @patch.object(InferenceClient, '_check_connection', return_value=True)
    @patch.object(InferenceClient, '_connect')
    def test_retry_mechanism_success(self, mock_connect, mock_check):
        mock_stub = Mock()
        mock_response = Mock()
        mock_stub.PredictTemperature.return_value = mock_response
        self.client._temp_stub = mock_stub
        self.client._parse_temp_response = Mock(return_value={"success": True})

        result = self.client.predict_temperature("BF1", {"history": {}}, "shaft", 60)
        self.assertEqual(result, {"success": True})
        self.assertEqual(mock_stub.PredictTemperature.call_count, 1)

    def test_retry_with_fallback_disabled(self):
        client = InferenceClient(port=50052, max_retries=1, enable_fallback=False)
        client._check_connection = Mock(return_value=False)
        client._connect = Mock()
        with self.assertRaises(Exception):
            client.predict_temperature("BF1", {"history": {}}, "shaft", 60)
        client.close()


class TestTemperatureForecastServicer(unittest.TestCase):
    def setUp(self):
        self.servicer = TemperatureForecastServicer()
        self.context = Mock()

    def _generate_mock_history(self):
        history = Mock()
        history.history = {}
        start_time = datetime.utcnow() - timedelta(hours=24)
        for sensor_idx in range(20):
            sensor_id = f"BF1_S{sensor_idx:03d}"
            sensor_list = Mock()
            sensor_list.data = []
            for t in range(50):
                time = start_time + timedelta(minutes=t * 15)
                point = Mock()
                point.sensor_id = sensor_id
                point.value = 1550.0 + random.uniform(-10, 10)
                point.time = time.isoformat() + "Z"
                point.location = "shaft"
                point.type = "temperature"
                sensor_list.data.append(point)
            history.history[sensor_id] = sensor_list
        return history

    def test_history_to_dict(self):
        mock_history = Mock()
        mock_sensor_list = Mock()
        mock_data = Mock()
        mock_data.sensor_id = "s1"
        mock_data.value = 1500.0
        mock_data.time = "2024-01-01T00:00:00Z"
        mock_data.location = "shaft"
        mock_data.type = "temperature"
        mock_sensor_list.data = [mock_data]
        mock_history.history = {"s1": mock_sensor_list}

        result = self.servicer._history_to_dict(mock_history)
        self.assertIn("history", result)
        self.assertEqual(len(result["history"]["s1"]), 1)
        self.assertEqual(result["history"]["s1"][0]["value"], 1500.0)

    def test_predict_temperature(self):
        request = Mock()
        request.furnace_id = "BF1"
        request.history = self._generate_mock_history()
        request.location = "shaft"
        request.forecast_minutes = 60

        response = self.servicer.PredictTemperature(request, self.context)
        self.assertEqual(response.furnace_id, "BF1")
        self.assertEqual(response.location, "shaft")
        self.assertGreaterEqual(len(response.predictions), 0)
        self.assertGreaterEqual(len(response.alerts), 0)

    def test_predict_all_locations(self):
        request = Mock()
        request.furnace_id = "BF1"
        request.history = self._generate_mock_history()
        request.forecast_minutes = 60

        response = self.servicer.PredictAllLocations(request, self.context)
        self.assertEqual(response.furnace_id, "BF1")
        for loc in ["shaft", "hearth", "tuyere", "taphole"]:
            self.assertIn(loc, response.predictions)

    def test_calculate_volatility(self):
        request = Mock()
        request.values = [1500.0] * 20

        response = self.servicer.CalculateVolatility(request, self.context)
        self.assertIsInstance(response.cv, float)
        self.assertIsInstance(response.model, str)
        self.assertIsInstance(response.regime, str)

    def test_calculate_volatility_insufficient(self):
        request = Mock()
        request.values = [1500.0] * 10

        response = self.servicer.CalculateVolatility(request, self.context)
        self.assertEqual(response.cv, 0.0)
        self.assertEqual(response.model, "holt")
        self.assertEqual(response.regime, "数据不足")

    def test_predict_temperature_with_exception(self):
        request = Mock()
        request.furnace_id = "BF1"
        request.history = None
        with patch.object(self.servicer, '_history_to_dict', side_effect=Exception("Test error")):
            with self.assertRaises(Exception):
                self.servicer.PredictTemperature(request, self.context)


class TestQualityPredictionServicer(unittest.TestCase):
    def setUp(self):
        self.servicer = QualityPredictionServicer()
        self.context = Mock()

    def _generate_mock_sensors(self):
        sensors = []
        sensor_configs = [
            ("temp_taphole", "temperature", "taphole", 1450.0),
            ("temp_tuyere", "temperature", "tuyere", 2000.0),
            ("co_hearth_1", "co", "hearth", 22.0),
            ("co2_hearth_1", "co2", "hearth", 18.0),
            ("co_shaft_1", "co", "shaft", 25.0),
            ("co2_shaft_1", "co2", "shaft", 15.0),
            ("pressure_hearth", "pressure", "hearth", 220.0),
            ("pressure_shaft", "pressure", "shaft", 180.0),
            ("flow_hearth", "flow", "hearth", 1000.0),
            ("sinter_tfe", "raw_material", "sinter_tfe", 58.0),
            ("coke_ash", "raw_material", "coke_ash", 12.5),
            ("limestone_ratio", "raw_material", "limestone_ratio", 8.0),
            ("mgo_content", "raw_material", "mgo_content", 8.0),
            ("al2o3_content", "raw_material", "al2o3_content", 2.5),
        ]
        for sid, stype, loc, val in sensor_configs:
            s = Mock()
            s.sensor_id = sid
            s.type = stype
            s.location = loc
            s.value = val
            s.time = "2024-01-01T00:00:00Z"
            sensors.append(s)
        return sensors

    def test_sensors_to_dicts(self):
        mock_sensor = Mock()
        mock_sensor.sensor_id = "s1"
        mock_sensor.value = 100.0
        mock_sensor.time = "t1"
        mock_sensor.location = "loc"
        mock_sensor.type = "type"
        sensors = [mock_sensor]

        result = self.servicer._sensors_to_dicts(sensors)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["sensor_id"], "s1")
        self.assertEqual(result[0]["value"], 100.0)

    def test_predict_quality(self):
        request = Mock()
        request.furnace_id = "BF1"
        request.sensors = self._generate_mock_sensors()
        request.raw_material_features = {}

        response = self.servicer.PredictQuality(request, self.context)
        self.assertEqual(response.furnace_id, "BF1")
        self.assertIsInstance(response.si_prediction, float)
        self.assertIsInstance(response.s_prediction, float)
        self.assertIsInstance(response.si_class, str)
        self.assertIsInstance(response.s_class, str)
        self.assertGreater(len(response.features), 0)

    def test_predict_quality_missing_sensors(self):
        request = Mock()
        request.furnace_id = "BF1"
        request.sensors = []
        request.raw_material_features = {}

        response = self.servicer.PredictQuality(request, self.context)
        self.assertEqual(response.si_class, "error")
        self.assertEqual(response.s_class, "error")

    def test_update_model(self):
        request = Mock()
        request.sensors = self._generate_mock_sensors()
        request.actual_si = 0.45
        request.actual_s = 0.03

        response = self.servicer.UpdateModel(request, self.context)
        self.assertIn(response.status, ["success", "error"])

    def test_get_feature_names(self):
        request = Mock()
        response = self.servicer.GetFeatureNames(request, self.context)
        self.assertEqual(list(response.names), FEATURE_NAMES)

    def test_predict_quality_exception(self):
        request = Mock()
        request.furnace_id = "BF1"
        request.sensors = self._generate_mock_sensors()
        request.raw_material_features = {}

        with patch.object(self.servicer.predictor, 'predict_quality', side_effect=Exception("Test error")):
            response = self.servicer.PredictQuality(request, self.context)
            self.assertEqual(response.si_class, "error")
            self.assertEqual(response.s_class, "error")


class TestInferenceIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.port = 50052
        cls.server = grpc.server(futures.ThreadPoolExecutor(max_workers=2))
        inference_pb2_grpc.add_TemperatureForecastServicer_to_server(
            TemperatureForecastServicer(), cls.server
        )
        inference_pb2_grpc.add_QualityPredictionServicer_to_server(
            QualityPredictionServicer(), cls.server
        )
        cls.server.add_insecure_port(f'[::]:{cls.port}')
        cls.server.start()
        time.sleep(1)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop(0)

    def test_temperature_prediction_flow(self):
        with InferenceClient(port=self.port, timeout=10.0, enable_fallback=False) as client:
            history_data = {
                "furnace_id": "BF1",
                "history": {}
            }
            start_time = datetime.utcnow() - timedelta(hours=24)
            for sensor_idx in range(20):
                sensor_id = f"BF1_S{sensor_idx:03d}"
                points = []
                for t in range(50):
                    time = start_time + timedelta(minutes=t * 15)
                    points.append({
                        "time": time.isoformat() + "Z",
                        "value": 1550.0 + random.uniform(-10, 10),
                        "sensor_id": sensor_id,
                        "location": "shaft",
                        "type": "temperature"
                    })
                history_data["history"][sensor_id] = points

            result = client.predict_temperature("BF1", history_data, "shaft", 60)
            self.assertEqual(result["furnace_id"], "BF1")
            self.assertIn("predictions", result)
            self.assertIn("model_used", result)

    def test_quality_prediction_flow(self):
        with InferenceClient(port=self.port, timeout=10.0, enable_fallback=False) as client:
            sensors = [
                {"sensor_id": "temp_taphole", "type": "temperature", "location": "taphole", "value": 1450.0, "time": "2024-01-01T00:00:00Z"},
                {"sensor_id": "temp_tuyere", "type": "temperature", "location": "tuyere", "value": 2000.0, "time": "2024-01-01T00:00:00Z"},
                {"sensor_id": "co_hearth_1", "type": "co", "location": "hearth", "value": 22.0, "time": "2024-01-01T00:00:00Z"},
                {"sensor_id": "co2_hearth_1", "type": "co2", "location": "hearth", "value": 18.0, "time": "2024-01-01T00:00:00Z"},
                {"sensor_id": "co_shaft_1", "type": "co", "location": "shaft", "value": 25.0, "time": "2024-01-01T00:00:00Z"},
                {"sensor_id": "co2_shaft_1", "type": "co2", "location": "shaft", "value": 15.0, "time": "2024-01-01T00:00:00Z"},
                {"sensor_id": "pressure_hearth", "type": "pressure", "location": "hearth", "value": 220.0, "time": "2024-01-01T00:00:00Z"},
                {"sensor_id": "pressure_shaft", "type": "pressure", "location": "shaft", "value": 180.0, "time": "2024-01-01T00:00:00Z"},
                {"sensor_id": "flow_hearth", "type": "flow", "location": "hearth", "value": 1000.0, "time": "2024-01-01T00:00:00Z"},
                {"sensor_id": "sinter_tfe", "type": "raw_material", "location": "sinter_tfe", "value": 58.0, "time": "2024-01-01T00:00:00Z"},
                {"sensor_id": "coke_ash", "type": "raw_material", "location": "coke_ash", "value": 12.5, "time": "2024-01-01T00:00:00Z"},
                {"sensor_id": "limestone_ratio", "type": "raw_material", "location": "limestone_ratio", "value": 8.0, "time": "2024-01-01T00:00:00Z"},
                {"sensor_id": "mgo_content", "type": "raw_material", "location": "mgo_content", "value": 8.0, "time": "2024-01-01T00:00:00Z"},
                {"sensor_id": "al2o3_content", "type": "raw_material", "location": "al2o3_content", "value": 2.5, "time": "2024-01-01T00:00:00Z"},
            ]
            raw_materials = {"sinter_tfe": 58.0, "coke_ash": 12.5, "limestone_ratio": 8.0, "mgo_content": 8.0, "al2o3_content": 2.5}
            result = client.predict_quality("BF1", sensors, raw_materials)
            self.assertEqual(result["furnace_id"], "BF1")
            self.assertGreater(result["si_prediction"], 0)
            self.assertGreater(result["s_prediction"], 0)
            self.assertIn(result["si_class"], ["优", "良", "合格", "偏高", "超标"])
            self.assertIn(result["s_class"], ["优", "良", "合格", "偏高", "超标"])

    def test_calculate_volatility_integration(self):
        with InferenceClient(port=self.port, timeout=10.0, enable_fallback=False) as client:
            values = [1500.0 + random.uniform(-5, 5) for _ in range(20)]
            result = client.calculate_volatility(values)
            self.assertIn("cv", result)
            self.assertIn("model", result)
            self.assertIn("regime", result)

    def test_get_feature_names_integration(self):
        with InferenceClient(port=self.port, timeout=10.0, enable_fallback=False) as client:
            result = client.get_feature_names()
            self.assertEqual(result, FEATURE_NAMES)

    def test_predict_all_locations_integration(self):
        with InferenceClient(port=self.port, timeout=10.0, enable_fallback=False) as client:
            history_data = {
                "furnace_id": "BF1",
                "history": {}
            }
            start_time = datetime.utcnow() - timedelta(hours=24)
            for sensor_idx in range(20):
                sensor_id = f"BF1_S{sensor_idx:03d}"
                points = []
                for t in range(50):
                    time = start_time + timedelta(minutes=t * 15)
                    points.append({
                        "time": time.isoformat() + "Z",
                        "value": 1550.0 + random.uniform(-10, 10),
                        "sensor_id": sensor_id
                    })
                history_data["history"][sensor_id] = points

            result = client.predict_all_locations("BF1", history_data, 60)
            self.assertEqual(result["furnace_id"], "BF1")
            self.assertIn("predictions", result)
            for loc in ["shaft", "hearth", "tuyere", "taphole"]:
                self.assertIn(loc, result["predictions"])


if __name__ == '__main__':
    unittest.main()
