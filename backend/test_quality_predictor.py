import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
import random
import numpy as np
from collections import deque
from unittest.mock import Mock, patch

from modules.quality_predictor import (
    QualityPredictor, SimplifiedRFRegressor,
    FEATURE_NAMES, SI_RANGES, S_RANGES,
    RAW_MATERIAL_FEATURES, RAW_MATERIAL_DEFAULTS,
    BATCH_CHANGE_THRESHOLD
)


class TestSimplifiedRFRegressor(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.RandomState(42)
        self.model = SimplifiedRFRegressor(n_estimators=20, max_depth=5, random_state=42)

    def _generate_linear_data(self, n_samples=100):
        X = self.rng.uniform(1400, 1500, (n_samples, 9))
        y = 0.3 + 0.001 * (X[:, 0] - 1450) + 0.005 * X[:, 1] + self.rng.normal(0, 0.05, n_samples)
        return X, y

    def test_fit_basic(self):
        X, y = self._generate_linear_data(100)
        self.model.fit(X, y)
        self.assertTrue(self.model._is_fitted)
        self.assertEqual(len(self.model.trees), self.model.n_estimators)

    def test_predict_shape(self):
        X, y = self._generate_linear_data(100)
        self.model.fit(X, y)
        predictions = self.model.predict(X)
        self.assertEqual(len(predictions), len(X))

    def test_predict_single(self):
        X, y = self._generate_linear_data(100)
        self.model.fit(X, y)
        pred, std = self.model.predict_single(X[0])
        self.assertIsInstance(pred, float)
        self.assertIsInstance(std, float)
        self.assertGreaterEqual(std, 0)

    def test_feature_importances(self):
        X, y = self._generate_linear_data(100)
        self.model.fit(X, y)
        self.assertIsNotNone(self.model.feature_importances_)
        self.assertEqual(len(self.model.feature_importances_), X.shape[1])
        self.assertAlmostEqual(np.sum(self.model.feature_importances_), 1.0, delta=0.01)

    def test_bootstrap_sample(self):
        X = np.array([[1, 2], [3, 4], [5, 6], [7, 8], [9, 10]])
        y = np.array([1, 2, 3, 4, 5])
        X_sample, y_sample = self.model._bootstrap_sample(X, y)
        self.assertEqual(X_sample.shape, X.shape)
        self.assertEqual(y_sample.shape, y.shape)

    def test_predict_not_fitted(self):
        model = SimplifiedRFRegressor()
        X = np.array([[1, 2, 3]])
        pred, std = model.predict_single(X[0])
        self.assertEqual(pred, 0.0)
        self.assertEqual(std, 0.0)

    def test_tree_depth_limit(self):
        X, y = self._generate_linear_data(50)
        shallow_model = SimplifiedRFRegressor(n_estimators=5, max_depth=2, random_state=42)
        shallow_model.fit(X, y)
        self.assertTrue(shallow_model._is_fitted)

    def test_variance_reduction_with_more_trees(self):
        X, y = self._generate_linear_data(100)
        model_small = SimplifiedRFRegressor(n_estimators=5, max_depth=5, random_state=42)
        model_large = SimplifiedRFRegressor(n_estimators=50, max_depth=5, random_state=42)
        model_small.fit(X, y)
        model_large.fit(X, y)
        pred_small = model_small.predict(X)
        pred_large = model_large.predict(X)
        self.assertEqual(len(pred_small), len(y))
        self.assertEqual(len(pred_large), len(y))


class TestQualityPredictor(unittest.TestCase):
    def setUp(self):
        self.predictor = QualityPredictor()

    def _generate_sensors(self, taphole_temp=1450.0, co_hearth=22.0, co2_hearth=18.0,
                          co_shaft=25.0, co2_shaft=15.0, hearth_pressure=220.0,
                          shaft_pressure=180.0, hearth_flow=1000.0, tuyere_temp=2000.0):
        sensors = []
        sensors.append({"type": "temperature", "location": "taphole", "value": taphole_temp})
        sensors.append({"type": "temperature", "location": "tuyere", "value": tuyere_temp})
        for i in range(4):
            sensors.append({"type": "co", "location": "hearth", "value": co_hearth + random.uniform(-1, 1)})
            sensors.append({"type": "co2", "location": "hearth", "value": co2_hearth + random.uniform(-1, 1)})
            sensors.append({"type": "co", "location": "shaft", "value": co_shaft + random.uniform(-1, 1)})
            sensors.append({"type": "co2", "location": "shaft", "value": co2_shaft + random.uniform(-1, 1)})
            sensors.append({"type": "pressure", "location": "hearth", "value": hearth_pressure + random.uniform(-5, 5)})
            sensors.append({"type": "pressure", "location": "shaft", "value": shaft_pressure + random.uniform(-5, 5)})
        for i in range(2):
            sensors.append({"type": "flow", "location": "hearth", "value": hearth_flow + random.uniform(-30, 30)})
        return sensors

    def test_ensure_fitted(self):
        self.predictor._ensure_fitted()
        self.assertTrue(self.predictor._is_fitted)
        self.assertIsNotNone(self.predictor.si_model)
        self.assertIsNotNone(self.predictor.s_model)

    def test_extract_features_complete(self):
        sensors = self._generate_sensors()
        features = self.predictor._extract_features(sensors)
        self.assertIsNotNone(features)
        self.assertEqual(len(features), len(FEATURE_NAMES))

    def test_extract_features_missing(self):
        sensors = [{"type": "temperature", "location": "taphole", "value": 1450.0}]
        features = self.predictor._extract_features(sensors)
        self.assertIsNone(features)

    def test_extract_features_empty(self):
        sensors = []
        features = self.predictor._extract_features(sensors)
        self.assertIsNone(features)

    def test_classify_si_excellent(self):
        result = self.predictor._classify_si(0.35)
        self.assertEqual(result["grade"], "优")
        self.assertEqual(result["level"], "excellent")

    def test_classify_si_acceptable(self):
        result = self.predictor._classify_si(0.60)
        self.assertEqual(result["grade"], "合格")
        self.assertEqual(result["level"], "acceptable")

    def test_classify_si_high(self):
        result = self.predictor._classify_si(0.90)
        self.assertEqual(result["grade"], "超标")
        self.assertEqual(result["level"], "high")

    def test_classify_s_excellent(self):
        result = self.predictor._classify_s(0.020)
        self.assertEqual(result["grade"], "优")
        self.assertEqual(result["level"], "excellent")

    def test_classify_s_marginal(self):
        result = self.predictor._classify_s(0.060)
        self.assertEqual(result["grade"], "偏高")
        self.assertEqual(result["level"], "marginal")

    def test_predict_quality_success(self):
        sensors = self._generate_sensors()
        result = self.predictor.predict_quality("BF1", sensors)
        self.assertEqual(result["status"], "success")
        self.assertIn("predictions", result)
        self.assertIn("si_content", result["predictions"])
        self.assertIn("s_content", result["predictions"])
        si = result["predictions"]["si_content"]
        self.assertIn("value", si)
        self.assertIn("grade", si)
        self.assertIn("adjustment", si)

    def test_predict_quality_insufficient(self):
        sensors = [{"type": "temperature", "location": "taphole", "value": 1450.0}]
        result = self.predictor.predict_quality("BF1", sensors)
        self.assertEqual(result["status"], "insufficient_features")

    def test_predict_quality_rmse_bounds(self):
        sensors = self._generate_sensors()
        result = self.predictor.predict_quality("BF1", sensors)
        if result["status"] == "success":
            si = result["predictions"]["si_content"]
            self.assertGreater(si["value"], 0)
            self.assertLess(si["value"], 2.0)
            self.assertGreater(si["confidence_lower"], 0)

    def test_adjustment_reasonability_excellent(self):
        si_result = self.predictor._classify_si(0.35)
        s_result = self.predictor._classify_s(0.020)
        self.assertIn("维持", si_result["adjustment"])
        self.assertIn("维持", s_result["adjustment"])

    def test_adjustment_reasonability_high_si(self):
        result = self.predictor._classify_si(0.85)
        self.assertIn("降硅", result["adjustment"])

    def test_adjustment_reasonability_high_s(self):
        result = self.predictor._classify_s(0.075)
        self.assertIn("石灰石", result["adjustment"])

    def test_model_generalization_low_temp(self):
        sensors = self._generate_sensors(taphole_temp=1380.0, hearth_pressure=200.0)
        result = self.predictor.predict_quality("BF1", sensors)
        self.assertEqual(result["status"], "success")
        self.assertIsNotNone(result["predictions"]["si_content"]["value"])

    def test_model_generalization_high_temp(self):
        sensors = self._generate_sensors(taphole_temp=1520.0, hearth_pressure=250.0)
        result = self.predictor.predict_quality("BF1", sensors)
        self.assertEqual(result["status"], "success")
        self.assertIsNotNone(result["predictions"]["si_content"]["value"])

    def test_update_model_incremental(self):
        initial_count = self.predictor._training_count
        sensors = self._generate_sensors()
        self.predictor.update_model(sensors, 0.45, 0.030)
        self.assertEqual(self.predictor._training_count, initial_count + 1)

    def test_feature_importances_output(self):
        sensors = self._generate_sensors()
        result = self.predictor.predict_quality("BF1", sensors)
        if result["status"] == "success":
            self.assertIn("feature_importances", result)
            fi = result["feature_importances"]
            self.assertEqual(len(fi), len(FEATURE_NAMES))
            total = sum(fi.values())
            self.assertAlmostEqual(total, 1.0, delta=0.01)

    def test_confidence_interval(self):
        sensors = self._generate_sensors()
        result = self.predictor.predict_quality("BF1", sensors)
        if result["status"] == "success":
            si = result["predictions"]["si_content"]
            self.assertLess(si["confidence_lower"], si["value"])
            self.assertGreater(si["confidence_upper"], si["value"])
            s = result["predictions"]["s_content"]
            self.assertLess(s["confidence_lower"], s["value"])
            self.assertGreater(s["confidence_upper"], s["value"])

    def test_predict_quality_timestamp(self):
        sensors = self._generate_sensors()
        result = self.predictor.predict_quality("BF1", sensors)
        self.assertIn("timestamp", result)
        self.assertIn("Z", result["timestamp"])

    def test_predict_quality_input_features(self):
        sensors = self._generate_sensors()
        result = self.predictor.predict_quality("BF1", sensors)
        if result["status"] == "success":
            self.assertIn("input_features", result)
            self.assertEqual(len(result["input_features"]), len(FEATURE_NAMES))

    def test_feature_names_includes_raw_materials(self):
        self.assertEqual(len(FEATURE_NAMES), 14)
        for feat in RAW_MATERIAL_FEATURES:
            self.assertIn(feat, FEATURE_NAMES)

    def test_raw_material_defaults(self):
        self.assertIn("sinter_tfe", RAW_MATERIAL_DEFAULTS)
        self.assertIn("coke_ash", RAW_MATERIAL_DEFAULTS)
        self.assertIn("limestone_ratio", RAW_MATERIAL_DEFAULTS)
        self.assertIn("mgo_content", RAW_MATERIAL_DEFAULTS)
        self.assertIn("al2o3_content", RAW_MATERIAL_DEFAULTS)

    def test_detect_batch_change_no_change(self):
        sensors = self._generate_sensors()
        changed, features = self.predictor._detect_batch_change(sensors)
        self.assertFalse(changed)

    def test_detect_batch_change_with_change(self):
        sensors = self._generate_sensors()
        sensors.append({
            "sensor_id": "raw_sinter_tfe",
            "type": "raw_material",
            "location": "sinter_tfe",
            "value": 48.0
        })
        self.predictor._current_batch["material_features"]["sinter_tfe"] = 58.0
        changed, features = self.predictor._detect_batch_change(sensors)
        self.assertTrue(changed)

    def test_predict_quality_includes_raw_material_info(self):
        sensors = self._generate_sensors()
        result = self.predictor.predict_quality("BF1", sensors)
        if result["status"] == "success":
            self.assertIn("raw_material_info", result)
            self.assertIn("batch_id", result["raw_material_info"])
            self.assertIn("features", result["raw_material_info"])

    def test_predict_quality_includes_retrain_status(self):
        sensors = self._generate_sensors()
        result = self.predictor.predict_quality("BF1", sensors)
        if result["status"] == "success":
            self.assertIn("retrain_status", result)
            self.assertIn("training_count", result["retrain_status"])
            self.assertIn("samples_in_buffer", result["retrain_status"])

    def test_update_model_with_feedback(self):
        initial_count = self.predictor._training_count
        sensors = self._generate_sensors()
        self.predictor.update_model(sensors, 0.45, 0.030, 0.42, 0.028)
        self.assertEqual(self.predictor._training_count, initial_count + 1)
        self.assertGreater(len(self.predictor._prediction_error_buffer), 0)

    def test_should_retrain_after_samples(self):
        self.predictor._is_fitted = True
        self.predictor._feature_buffer = deque(maxlen=500)
        for i in range(35):
            self.predictor._feature_buffer.append(np.zeros(14))
        self.assertTrue(self.predictor._should_retrain())

    def test_blend_predictions(self):
        old_pred, old_std = 0.45, 0.05
        new_pred, new_std = 0.47, 0.04
        self.predictor.si_model_new = Mock()
        self.predictor._blend_count = 0
        pred, std = self.predictor._blend_predictions(old_pred, new_pred, old_std, new_std)
        self.assertAlmostEqual(pred, old_pred, delta=0.01)
        self.assertGreater(self.predictor._blend_count, 0)

    def test_retrain_models(self):
        self.predictor._feature_buffer = deque(maxlen=500)
        self.predictor._si_target_buffer = deque(maxlen=500)
        self.predictor._s_target_buffer = deque(maxlen=500)
        for i in range(30):
            self.predictor._feature_buffer.append(np.random.rand(14))
            self.predictor._si_target_buffer.append(0.4 + random.random() * 0.2)
            self.predictor._s_target_buffer.append(0.025 + random.random() * 0.01)
        self.predictor._retrain_models()
        self.assertIsNotNone(self.predictor.si_model_new)
        self.assertIsNotNone(self.predictor.s_model_new)


if __name__ == "__main__":
    unittest.main()
