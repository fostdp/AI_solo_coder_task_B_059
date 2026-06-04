import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
import random
import numpy as np
from datetime import datetime, timedelta
from unittest.mock import Mock, patch

from modules.comparison_analyzer import ComparisonAnalyzer


class TestComparisonAnalyzerKPIs(unittest.TestCase):
    def setUp(self):
        self.analyzer = ComparisonAnalyzer()

    def _generate_sensors(self, furnace_id, variation=0.0):
        sensors = []
        for i in range(20):
            sensors.append({
                "type": "temperature",
                "location": "tuyere",
                "value": 2000 + random.uniform(-50, 50) + variation * 100
            })
        for i in range(20):
            sensors.append({
                "type": "pressure",
                "location": "hearth",
                "value": 220 + random.uniform(-10, 10) + variation * 30
            })
        for i in range(20):
            sensors.append({
                "type": "pressure",
                "location": "shaft",
                "value": 180 + random.uniform(-10, 10) + variation * 30
            })
        for i in range(16):
            sensors.append({
                "type": "co",
                "location": "hearth",
                "value": 22 + random.uniform(-3, 3) + variation * 5
            })
            sensors.append({
                "type": "co2",
                "location": "hearth",
                "value": 18 + random.uniform(-2, 2) - variation * 3
            })
            sensors.append({
                "type": "co",
                "location": "shaft",
                "value": 25 + random.uniform(-3, 3) + variation * 5
            })
            sensors.append({
                "type": "co2",
                "location": "shaft",
                "value": 15 + random.uniform(-2, 2) - variation * 3
            })
        for i in range(4):
            sensors.append({
                "type": "temperature",
                "location": "taphole",
                "value": 1450 + random.uniform(-30, 30) + variation * 50
            })
        for i in range(4):
            sensors.append({
                "type": "flow",
                "location": "hearth",
                "value": 1000 + random.uniform(-100, 100) + variation * 200
            })
            sensors.append({
                "type": "flow",
                "location": "tuyere",
                "value": 900 + random.uniform(-100, 100)
            })
        return sensors

    def test_compute_utilization_coefficient(self):
        sensors = self._generate_sensors("BF1")
        coeff = self.analyzer._compute_utilization_coefficient("BF1", sensors)
        self.assertGreater(coeff, 0)
        self.assertLess(coeff, 10)

    def test_compute_utilization_coefficient_empty(self):
        sensors = []
        coeff = self.analyzer._compute_utilization_coefficient("BF1", sensors)
        self.assertEqual(coeff, 0.0)

    def test_compute_coke_ratio(self):
        sensors = self._generate_sensors("BF1")
        ratio = self.analyzer._compute_coke_ratio("BF1", sensors)
        self.assertGreater(ratio, 0)
        self.assertLess(ratio, 500)

    def test_compute_coke_ratio_boundaries(self):
        sensors = self._generate_sensors("BF1")
        ratio = self.analyzer._compute_coke_ratio("BF1", sensors)
        self.assertGreaterEqual(ratio, 280)
        self.assertLessEqual(ratio, 420)

    def test_compute_fuel_ratio(self):
        sensors = self._generate_sensors("BF1")
        fuel_ratio = self.analyzer._compute_fuel_ratio("BF1", sensors)
        coke_ratio = self.analyzer._compute_coke_ratio("BF1", sensors)
        self.assertGreater(fuel_ratio, coke_ratio)

    def test_compute_gas_utilization(self):
        sensors = self._generate_sensors("BF1")
        utilization = self.analyzer._compute_gas_utilization(sensors)
        self.assertGreaterEqual(utilization, 0)
        self.assertLessEqual(utilization, 100)

    def test_compute_gas_utilization_empty(self):
        sensors = []
        utilization = self.analyzer._compute_gas_utilization(sensors)
        self.assertEqual(utilization, 0.0)

    def test_compute_avg_taphole_temp(self):
        sensors = self._generate_sensors("BF1")
        temp = self.analyzer._compute_avg_taphole_temp(sensors)
        self.assertGreater(temp, 0)

    def test_compute_avg_taphole_temp_empty(self):
        sensors = []
        temp = self.analyzer._compute_avg_taphole_temp(sensors)
        self.assertEqual(temp, 0.0)

    def test_get_furnace_kpis_structure(self):
        sensors = self._generate_sensors("BF1")
        kpis = self.analyzer.get_furnace_kpis("BF1", sensors)
        self.assertEqual(kpis["furnace_id"], "BF1")
        self.assertIn("utilization_coefficient", kpis)
        self.assertIn("coke_ratio", kpis)
        self.assertIn("fuel_ratio", kpis)
        self.assertIn("gas_utilization", kpis)
        self.assertIn("avg_taphole_temp", kpis)
        self.assertIn("timestamp", kpis)

    def test_compare_furnaces_equal(self):
        furnace_data = {}
        for fid in ["BF1", "BF2", "BF3", "BF4"]:
            furnace_data[fid] = self._generate_sensors(fid)
        result = self.analyzer.compare_furnaces(furnace_data, "daily")
        self.assertIn("furnaces", result)
        self.assertIn("best_performers", result)
        self.assertEqual(len(result["furnaces"]), 4)

    def test_compare_furnaces_empty(self):
        furnace_data = {}
        result = self.analyzer.compare_furnaces(furnace_data, "daily")
        self.assertIn("furnaces", result)
        self.assertIn("best_performers", result)

    def test_best_performers_utilization(self):
        furnace_data = {}
        for fid in ["BF1", "BF2", "BF3", "BF4"]:
            variation = 0 if fid == "BF1" else -0.5
            furnace_data[fid] = self._generate_sensors(fid, variation)
        result = self.analyzer.compare_furnaces(furnace_data, "daily")
        self.assertIsNotNone(result["best_performers"]["utilization_coefficient"]["furnace_id"])

    def test_best_performers_coke_ratio(self):
        furnace_data = {}
        for fid in ["BF1", "BF2", "BF3", "BF4"]:
            variation = 0.5 if fid == "BF1" else 0
            furnace_data[fid] = self._generate_sensors(fid, variation)
        result = self.analyzer.compare_furnaces(furnace_data, "daily")
        self.assertIn("coke_ratio", result["best_performers"])

    def test_period_parameter(self):
        furnace_data = {}
        for fid in ["BF1", "BF2", "BF3", "BF4"]:
            furnace_data[fid] = self._generate_sensors(fid)
        for period in ["daily", "monthly"]:
            result = self.analyzer.compare_furnaces(furnace_data, period)
            self.assertEqual(result["period"], period)

    def test_kpi_values_valid(self):
        sensors = self._generate_sensors("BF1")
        kpis = self.analyzer.get_furnace_kpis("BF1", sensors)
        self.assertGreater(kpis["utilization_coefficient"], 0)
        self.assertGreater(kpis["coke_ratio"], 0)
        self.assertGreater(kpis["fuel_ratio"], 0)
        self.assertGreaterEqual(kpis["gas_utilization"], 0)
        self.assertGreater(kpis["avg_taphole_temp"], 0)

    def test_coke_ratio_vs_gas_utilization_relationship(self):
        sensors_high_gas = self._generate_sensors("BF1", variation=-0.3)
        sensors_low_gas = self._generate_sensors("BF1", variation=0.3)
        ratio_high = self.analyzer._compute_coke_ratio("BF1", sensors_high_gas)
        ratio_low = self.analyzer._compute_coke_ratio("BF1", sensors_low_gas)
        self.assertIsInstance(ratio_high, float)
        self.assertIsInstance(ratio_low, float)

    def test_fuel_ratio_gt_coke_ratio(self):
        sensors = self._generate_sensors("BF1")
        fuel = self.analyzer._compute_fuel_ratio("BF1", sensors)
        coke = self.analyzer._compute_coke_ratio("BF1", sensors)
        self.assertGreater(fuel, coke)


class TestComparisonAnalyzerTrend(unittest.TestCase):
    def setUp(self):
        self.analyzer = ComparisonAnalyzer()

    def _generate_history(self, n_hours=24, variation=0.0):
        history = {"history": {}}
        start_time = datetime.utcnow() - timedelta(hours=n_hours)
        for sensor_idx in range(20):
            sensor_id = f"BF1_S{sensor_idx:03d}"
            points = []
            for h in range(n_hours):
                time = start_time + timedelta(hours=h)
                location_idx = sensor_idx % 4
                locations = ["shaft", "hearth", "tuyere", "taphole"]
                location = locations[location_idx]
                if location == "taphole":
                    value = 1450 + random.uniform(-30, 30) + variation * 50
                elif location == "tuyere":
                    value = 2000 + random.uniform(-50, 50)
                elif location_idx == 0:
                    value = 22 + random.uniform(-3, 3)
                    sensor_type = "co"
                elif location_idx == 1:
                    value = 18 + random.uniform(-2, 2)
                    sensor_type = "co2"
                elif location_idx == 2:
                    value = 220 + random.uniform(-10, 10)
                    sensor_type = "pressure"
                else:
                    value = 1000 + random.uniform(-100, 100)
                    sensor_type = "flow"
                points.append({
                    "time": time.isoformat() + "Z",
                    "value": round(value, 2),
                    "sensor_id": sensor_id,
                    "location": location
                })
            history["history"][sensor_id] = points
        return history

    def test_get_trend_comparison_empty(self):
        history = {"history": {}}
        result = self.analyzer.get_trend_comparison("BF1", history, "utilization_coefficient", 24)
        self.assertIn("trend", result)
        self.assertEqual(len(result["trend"]), 0)

    def test_get_trend_comparison_structure(self):
        history = self._generate_history(n_hours=24)
        result = self.analyzer.get_trend_comparison("BF1", history, "utilization_coefficient", 24)
        self.assertEqual(result["furnace_id"], "BF1")
        self.assertEqual(result["metric"], "utilization_coefficient")
        self.assertEqual(result["hours"], 24)
        self.assertIn("trend", result)
        self.assertIn("timestamp", result)

    def test_get_trend_comparison_all_metrics(self):
        history = self._generate_history(n_hours=24)
        metrics = ["utilization_coefficient", "coke_ratio", "fuel_ratio", "gas_utilization", "avg_taphole_temp"]
        for metric in metrics:
            result = self.analyzer.get_trend_comparison("BF1", history, metric, 24)
            self.assertEqual(result["metric"], metric)
            self.assertIsInstance(result["trend"], list)

    def test_trend_point_structure(self):
        history = self._generate_history(n_hours=6)
        result = self.analyzer.get_trend_comparison("BF1", history, "utilization_coefficient", 6)
        for point in result["trend"]:
            self.assertIn("time", point)
            self.assertIn("value", point)

    def test_trend_time_order(self):
        history = self._generate_history(n_hours=12)
        result = self.analyzer.get_trend_comparison("BF1", history, "utilization_coefficient", 12)
        times = [p["time"] for p in result["trend"]]
        self.assertEqual(times, sorted(times))

    def test_hours_parameter(self):
        for hours in [6, 12, 24, 168]:
            history = self._generate_history(n_hours=hours)
            result = self.analyzer.get_trend_comparison("BF1", history, "utilization_coefficient", hours)
            self.assertEqual(result["hours"], hours)

    def test_get_multi_furnace_trend_structure(self):
        all_history = {}
        for fid in ["BF1", "BF2", "BF3", "BF4"]:
            all_history[fid] = self._generate_history(n_hours=24)
        result = self.analyzer.get_multi_furnace_trend(all_history, "utilization_coefficient", 24)
        self.assertIn("metric", result)
        self.assertIn("metric_cn", result)
        self.assertIn("hours", result)
        self.assertIn("furnaces", result)
        self.assertIn("trend", result)
        self.assertEqual(len(result["furnaces"]), 4)

    def test_multi_trend_time_alignment(self):
        all_history = {}
        for fid in ["BF1", "BF2", "BF3", "BF4"]:
            all_history[fid] = self._generate_history(n_hours=12)
        result = self.analyzer.get_multi_furnace_trend(all_history, "utilization_coefficient", 12)
        for point in result["trend"]:
            self.assertIn("time", point)
            for fid in ["BF1", "BF2", "BF3", "BF4"]:
                self.assertIn(fid, point)

    def test_multi_trend_all_metrics(self):
        all_history = {}
        for fid in ["BF1", "BF2", "BF3", "BF4"]:
            all_history[fid] = self._generate_history(n_hours=6)
        metrics = ["utilization_coefficient", "coke_ratio", "fuel_ratio", "gas_utilization", "avg_taphole_temp"]
        for metric in metrics:
            result = self.analyzer.get_multi_furnace_trend(all_history, metric, 6)
            self.assertEqual(result["metric"], metric)

    def test_metric_cn_translation(self):
        all_history = {}
        for fid in ["BF1", "BF2", "BF3", "BF4"]:
            all_history[fid] = self._generate_history(n_hours=6)
        result = self.analyzer.get_multi_furnace_trend(all_history, "utilization_coefficient", 6)
        self.assertEqual(result["metric_cn"], "利用系数")

    def test_trend_timestamp_format(self):
        history = self._generate_history(n_hours=6)
        result = self.analyzer.get_trend_comparison("BF1", history, "utilization_coefficient", 6)
        self.assertIn("Z", result["timestamp"])

    def test_data_aggregation_stability(self):
        history = self._generate_history(n_hours=24)
        result1 = self.analyzer.get_trend_comparison("BF1", history, "utilization_coefficient", 24)
        result2 = self.analyzer.get_trend_comparison("BF1", history, "utilization_coefficient", 24)
        self.assertEqual(len(result1["trend"]), len(result2["trend"]))

    def _generate_taphole_temp_series(self, n_points=20, cycle_minutes=90):
        start_time = datetime.utcnow() - timedelta(minutes=n_points * 15)
        series = []
        for i in range(n_points):
            t = start_time + timedelta(minutes=i * 15)
            phase = (i * 15) % cycle_minutes / cycle_minutes
            temp = 1450 + 50 * np.sin(2 * np.pi * phase) + random.uniform(-10, 10)
            series.append((t, temp))
        return series

    def test_detect_production_cycle(self):
        series = self._generate_taphole_temp_series(n_points=30, cycle_minutes=90)
        cycle_minutes, peaks = self.analyzer._detect_production_cycle(series)
        self.assertGreater(cycle_minutes, 30)
        self.assertLess(cycle_minutes, 360)

    def test_detect_production_cycle_short_series(self):
        series = self._generate_taphole_temp_series(n_points=3, cycle_minutes=90)
        cycle_minutes, peaks = self.analyzer._detect_production_cycle(series)
        self.assertEqual(cycle_minutes, 120.0)
        self.assertEqual(peaks, [])

    def test_extract_taphole_temp_series(self):
        history = self._generate_history(n_hours=24)
        series = self.analyzer._extract_taphole_temp_series(history)
        self.assertIsInstance(series, list)

    def test_extract_taphole_temp_series_empty(self):
        history = {"history": {}}
        series = self.analyzer._extract_taphole_temp_series(history)
        self.assertEqual(series, [])

    def test_normalize_by_production_cycle(self):
        trend_data = []
        start_time = datetime.utcnow() - timedelta(hours=10)
        for i in range(10):
            t = start_time + timedelta(hours=i)
            trend_data.append({
                "time": t.isoformat() + "Z",
                "value": 2.0 + random.uniform(-0.1, 0.1)
            })
        normalized = self.analyzer._normalize_by_production_cycle(
            trend_data, cycle_minutes=90, target_cycle_minutes=120.0
        )
        self.assertEqual(len(normalized), len(trend_data))
        for point in normalized:
            self.assertIn("scale_factor", point)
            self.assertIn("cycle_adjustment_minutes", point)

    def test_normalize_by_production_cycle_short_data(self):
        trend_data = [
            {"time": (datetime.utcnow() - timedelta(hours=1)).isoformat() + "Z", "value": 2.0},
            {"time": datetime.utcnow().isoformat() + "Z", "value": 2.1}
        ]
        result = self.analyzer._normalize_by_production_cycle(trend_data, 90)
        self.assertEqual(result, trend_data)

    def test_get_multi_furnace_trend_with_cycle_normalization(self):
        all_history = {}
        for fid in ["BF1", "BF2", "BF3", "BF4"]:
            all_history[fid] = self._generate_history(n_hours=24)
        result = self.analyzer.get_multi_furnace_trend(
            all_history, "utilization_coefficient", 24, normalize_by_cycle=True
        )
        self.assertIn("cycle_normalization_applied", result)
        self.assertTrue(result["cycle_normalization_applied"])
        self.assertIn("production_cycles", result)
        for fid in ["BF1", "BF2", "BF3", "BF4"]:
            self.assertIn(fid, result["production_cycles"])
            self.assertIn("detected_cycle_minutes", result["production_cycles"][fid])

    def test_get_multi_furnace_trend_without_normalization(self):
        all_history = {}
        for fid in ["BF1", "BF2", "BF3", "BF4"]:
            all_history[fid] = self._generate_history(n_hours=24)
        result = self.analyzer.get_multi_furnace_trend(
            all_history, "utilization_coefficient", 24, normalize_by_cycle=False
        )
        self.assertIn("cycle_normalization_applied", result)
        self.assertFalse(result["cycle_normalization_applied"])

    def test_production_cycle_detection_bounds(self):
        series = self._generate_taphole_temp_series(n_points=30, cycle_minutes=30)
        cycle_minutes, _ = self.analyzer._detect_production_cycle(series)
        self.assertGreaterEqual(cycle_minutes, 60.0)
        self.assertLessEqual(cycle_minutes, 240.0)


if __name__ == "__main__":
    unittest.main()
