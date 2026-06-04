import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
from datetime import datetime, timedelta
import random
import numpy as np
from unittest.mock import Mock, patch

from modules.temperature_predictor import TemperaturePredictor, HoltLinearTrend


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


class TestTemperaturePredictor(unittest.TestCase):
    def setUp(self):
        self.predictor = TemperaturePredictor()

    def _generate_synthetic_history(self, furnace_id, n_points=100, base_temp=1500.0, trend=0.0):
        history = {"history": {}}
        start_time = datetime.utcnow() - timedelta(hours=24)
        for sensor_idx in range(20):
            sensor_id = f"{furnace_id}_S{sensor_idx:03d}"
            points = []
            for t in range(n_points):
                time = start_time + timedelta(minutes=t * 15)
                noise = random.uniform(-15, 15)
                value = base_temp + trend * t + noise
                location_idx = sensor_idx % 4
                locations = ["shaft", "hearth", "tuyere", "taphole"]
                location = locations[location_idx]
                points.append({
                    "time": time.isoformat() + "Z",
                    "value": round(value, 2),
                    "sensor_id": sensor_id,
                    "location": location,
                    "type": "temperature"
                })
            history["history"][sensor_id] = points
        return history

    def test_extract_temperature_series_normal(self):
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1500.0)
        series = self.predictor._extract_temperature_series("BF1", history, "shaft")
        self.assertGreater(len(series), 0)
        for point in series:
            self.assertIn("time", point)
            self.assertIn("value", point)
            self.assertIn("sensor_id", point)

    def test_extract_temperature_series_empty(self):
        history = {"history": {}}
        series = self.predictor._extract_temperature_series("BF1", history, "shaft")
        self.assertEqual(series, [])

    def test_aggregate_by_interval(self):
        history = self._generate_synthetic_history("BF1", n_points=100, base_temp=1500.0)
        series = self.predictor._extract_temperature_series("BF1", history, "shaft")
        aggregated = self.predictor._aggregate_by_interval(series, 10)
        self.assertGreater(len(aggregated), 0)

    def test_predict_temperature_insufficient_data(self):
        history = {"history": {}}
        result = self.predictor.predict_temperature("BF1", history, "shaft", 60)
        self.assertEqual(result["status"], "insufficient_data")

    def test_predict_temperature_success(self):
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1500.0)
        result = self.predictor.predict_temperature("BF1", history, "shaft", 60)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["furnace_id"], "BF1")
        self.assertEqual(len(result["predictions"]), 6)
        for pred in result["predictions"]:
            self.assertIn("minutes_ahead", pred)
            self.assertIn("predicted_value", pred)
            self.assertIn("confidence_lower", pred)
            self.assertIn("confidence_upper", pred)

    def test_prediction_mape_calculation(self):
        base_temp = 1500.0
        trend = 0.5
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=base_temp, trend=trend)
        result = self.predictor.predict_temperature("BF1", history, "shaft", 60)
        self.assertEqual(result["status"], "success")
        mape_bound = 5.0
        first_pred = result["predictions"][0]["predicted_value"]
        mape = abs(first_pred - base_temp) / base_temp * 100
        self.assertLess(mape, mape_bound)

    def test_prediction_deviation_alert_trigger(self):
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1200.0)
        result = self.predictor.predict_temperature("BF1", history, "shaft", 60)
        self.assertEqual(result["status"], "success")
        self.assertIsInstance(result["alerts"], list)

    def test_check_prediction_alert(self):
        predictions = [1450, 1440, 1430, 1420, 1350, 1300]
        alerts = self.predictor._check_prediction_alert("BF1", predictions, "temperature")
        for alert in alerts:
            self.assertIn("minutes_ahead", alert)
            self.assertIn("predicted_value", alert)
            self.assertIn("deviation_pct", alert)
            self.assertIn("severity", alert)
            self.assertIn("message", alert)

    def test_check_prediction_no_alert(self):
        predictions = [1550, 1552, 1554, 1556, 1558, 1560]
        alerts = self.predictor._check_prediction_alert("BF1", predictions, "temperature")
        self.assertIsInstance(alerts, list)

    def test_predict_all_locations(self):
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1500.0)
        result = self.predictor.predict_all_locations("BF1", history, 60)
        self.assertEqual(result["furnace_id"], "BF1")
        for loc in ["shaft", "hearth", "tuyere", "taphole"]:
            self.assertIn(loc, result["forecasts"])
        self.assertIn("total_alerts", result)
        self.assertIn("alerts", result)

    def test_prediction_cache(self):
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1500.0)
        self.predictor.predict_temperature("BF1", history, "shaft", 60)
        cached = self.predictor.get_cached_prediction("BF1")
        self.assertIsNotNone(cached)

    def test_prediction_location_cn_translation(self):
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1500.0)
        result = self.predictor.predict_temperature("BF1", history, "shaft", 60)
        self.assertEqual(result["location_cn"], "炉身")

    def test_extract_temperature_different_locations(self):
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1500.0)
        for loc in ["shaft", "hearth", "tuyere", "taphole"]:
            series = self.predictor._extract_temperature_series("BF1", history, loc)
            self.assertIsInstance(series, list)

    def test_prediction_trend_direction(self):
        history_increasing = self._generate_synthetic_history("BF1", n_points=50, base_temp=1480.0, trend=1.0)
        result = self.predictor.predict_temperature("BF1", history_increasing, "shaft", 60)
        if result["status"] == "success":
            first = result["predictions"][0]["predicted_value"]
            last = result["predictions"][-1]["predicted_value"]
            self.assertGreaterEqual(last, first)

    def test_prediction_confidence_interval(self):
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1500.0)
        result = self.predictor.predict_temperature("BF1", history, "shaft", 60)
        if result["status"] == "success":
            for pred in result["predictions"]:
                self.assertLessEqual(pred["confidence_lower"], pred["predicted_value"])
                self.assertGreaterEqual(pred["confidence_upper"], pred["predicted_value"])

    def test_predict_temperature_forecast_minutes_edge_cases(self):
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1500.0)
        for forecast in [30, 60, 120]:
            result = self.predictor.predict_temperature("BF1", history, "shaft", forecast)
            self.assertEqual(result["status"], "success")
            expected_steps = forecast // 10
            self.assertGreaterEqual(len(result["predictions"]), expected_steps // 2)

    def test_timestamp_format(self):
        history = self._generate_synthetic_history("BF1", n_points=20, base_temp=1500.0)
        result = self.predictor.predict_temperature("BF1", history, "shaft", 60)
        self.assertIn("Z", result["timestamp"])

    def test_calculate_rolling_volatility(self):
        values = [1500, 1502, 1501, 1503, 1500, 1502, 1501, 1503, 1500, 1502, 1501, 1503]
        cv, model, regime = self.predictor._calculate_rolling_volatility(values)
        self.assertGreater(cv, 0)
        self.assertLess(cv, 0.05)
        self.assertEqual(model, "holt")

    def test_calculate_rolling_volatility_high_volatility(self):
        values = [1500, 1800, 1200, 1700, 1300, 1800, 1200, 1700, 1300, 1800, 1200, 1700]
        cv, model, regime = self.predictor._calculate_rolling_volatility(values)
        self.assertGreater(cv, 0.05)
        self.assertEqual(model, "moving_average")

    def test_detect_change_point_no_change(self):
        values = [1500, 1502, 1501, 1503, 1500, 1502, 1501, 1503]
        idx = self.predictor._detect_change_point(values)
        self.assertEqual(idx, -1)

    def test_detect_change_point_with_change(self):
        values = [1500, 1502, 1501, 1503, 1800, 1802, 1801, 1803]
        idx = self.predictor._detect_change_point(values)
        self.assertEqual(idx, 4)

    def test_robust_moving_average_fit(self):
        from modules.temperature_predictor import RobustMovingAverage
        rma = RobustMovingAverage(window_size=5)
        series = [1500.0, 1505.0, 1510.0, 1515.0, 1520.0]
        level, trend = rma.fit(series)
        self.assertGreater(level, 1500)
        self.assertGreater(trend, 0)

    def test_robust_moving_average_predict(self):
        from modules.temperature_predictor import RobustMovingAverage
        rma = RobustMovingAverage(window_size=5)
        series = [1500.0, 1505.0, 1510.0, 1515.0, 1520.0]
        level, trend = rma.fit(series)
        preds = rma.predict(level, trend, 3)
        self.assertEqual(len(preds), 3)
        for i in range(1, len(preds)):
            self.assertGreater(preds[i], preds[i-1])

    def test_model_switching_low_volatility(self):
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1500.0)
        result = self.predictor.predict_temperature("BF1", history, "shaft", 60)
        self.assertIn("volatility_regime", result)
        self.assertIn("model_used", result)

    def test_model_switching_high_volatility(self):
        history = {"history": {}}
        start_time = datetime.utcnow() - timedelta(hours=24)
        for sensor_idx in range(5):
            sensor_id = f"BF1_S{sensor_idx:03d}"
            points = []
            base = 1500
            for t in range(50):
                time = start_time + timedelta(minutes=t * 15)
                if t < 25:
                    value = base + random.uniform(-5, 5)
                else:
                    value = base + random.uniform(-200, 200)
                points.append({
                    "time": time.isoformat() + "Z",
                    "value": round(value, 2),
                    "sensor_id": sensor_id,
                    "location": "shaft",
                    "type": "temperature"
                })
            history["history"][sensor_id] = points

        result = self.predictor.predict_temperature("BF1", history, "shaft", 60)
        self.assertIn("volatility_regime", result)
        self.assertIn("volatility_cv", result)
        self.assertIn("model_used", result)

    def test_volatility_regime_translation(self):
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1500.0)
        result = self.predictor.predict_temperature("BF1", history, "shaft", 60)
        self.assertIn(result["volatility_regime"], ["低波动", "中波动", "高波动"])


if __name__ == "__main__":
    unittest.main()
