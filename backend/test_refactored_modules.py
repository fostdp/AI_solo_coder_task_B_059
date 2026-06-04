import sys
import os
import tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
import random
import numpy as np
from datetime import datetime, timedelta
from unittest.mock import Mock, patch, MagicMock
from collections import deque


class TestModuleImports(unittest.TestCase):
    def test_import_temp_forecaster(self):
        from modules.temp_forecaster import TempForecaster
        self.assertIsNotNone(TempForecaster)

    def test_import_quality_predictor(self):
        from modules.quality_predictor import QualityPredictor
        self.assertIsNotNone(QualityPredictor)

    def test_import_blowdown_manager(self):
        from modules.blowdown_manager import BlowdownManager
        self.assertIsNotNone(BlowdownManager)

    def test_import_multifurnace_compare(self):
        from modules.multifurnace_compare import MultiFurnaceCompare
        self.assertIsNotNone(MultiFurnaceCompare)

    def test_import_inference_service(self):
        from inference_service import InferenceClient
        self.assertIsNotNone(InferenceClient)

    def test_backward_compatible_imports(self):
        from modules import TemperaturePredictor
        from modules import QualityPredictor as BackwardQualityPredictor
        from modules import BlowdownManager as BackwardBlowdownManager
        from modules import ComparisonAnalyzer
        self.assertIsNotNone(TemperaturePredictor)
        self.assertIsNotNone(BackwardQualityPredictor)
        self.assertIsNotNone(BackwardBlowdownManager)
        self.assertIsNotNone(ComparisonAnalyzer)


class TestTempForecasterIntegration(unittest.TestCase):
    def setUp(self):
        self.temp_forecaster = None

    def tearDown(self):
        if self.temp_forecaster:
            self.temp_forecaster = None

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

    def test_init_grpc_mode(self):
        from modules.temp_forecaster import TempForecaster
        self.temp_forecaster = TempForecaster(
            grpc_host="localhost",
            grpc_port=50051,
            use_grpc=True
        )
        self.assertEqual(self.temp_forecaster.grpc_host, "localhost")
        self.assertEqual(self.temp_forecaster.grpc_port, 50051)
        self.assertTrue(self.temp_forecaster.use_grpc)
        self.assertIsInstance(self.temp_forecaster._prediction_cache, dict)

    def test_init_local_mode(self):
        from modules.temp_forecaster import TempForecaster
        self.temp_forecaster = TempForecaster(use_grpc=False)
        self.assertFalse(self.temp_forecaster.use_grpc)
        self.assertFalse(self.temp_forecaster._grpc_available)

    def test_grpc_unavailable_fallback(self):
        from modules.temp_forecaster import TempForecaster
        with patch('modules.temp_forecaster._HAS_GRPC_CLIENT', True):
            with patch('modules.temp_forecaster.InferenceClient') as mock_client:
                mock_instance = MagicMock()
                mock_instance.check_health.return_value = False
                mock_client.return_value = mock_instance
                self.temp_forecaster = TempForecaster(use_grpc=True)
                self.assertFalse(self.temp_forecaster._grpc_available)

    def test_predict_temperature_format_consistency(self):
        from modules.temp_forecaster import TempForecaster
        from modules.temperature_predictor import TemperaturePredictor

        self.temp_forecaster = TempForecaster(use_grpc=False)
        old_predictor = TemperaturePredictor()

        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1500.0)

        new_result = self.temp_forecaster.predict_temperature("BF1", history, "shaft", 60)
        old_result = old_predictor.predict_temperature("BF1", history, "shaft", 60)

        self.assertEqual(new_result["status"], old_result["status"])
        self.assertEqual(new_result["furnace_id"], old_result["furnace_id"])
        self.assertEqual(len(new_result["predictions"]), len(old_result["predictions"]))
        for new_pred, old_pred in zip(new_result["predictions"], old_result["predictions"]):
            self.assertIn("minutes_ahead", new_pred)
            self.assertIn("predicted_value", new_pred)
            self.assertIn("confidence_lower", new_pred)
            self.assertIn("confidence_upper", new_pred)

    def test_prediction_cache(self):
        from modules.temp_forecaster import TempForecaster
        self.temp_forecaster = TempForecaster(use_grpc=False)
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1500.0)

        result1 = self.temp_forecaster.predict_temperature("BF1", history, "shaft", 60)
        cached = self.temp_forecaster.get_cached_prediction("BF1")
        self.assertIsNotNone(cached)
        self.assertEqual(cached["furnace_id"], "BF1")
        self.assertEqual(cached["status"], "success")

    def test_local_fallback_prediction_correctness(self):
        from modules.temp_forecaster import TempForecaster
        self.temp_forecaster = TempForecaster(use_grpc=False)
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1500.0, trend=0.5)

        result = self.temp_forecaster.predict_temperature("BF1", history, "shaft", 60)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["source"], "local")
        self.assertGreater(len(result["predictions"]), 0)

        first_pred = result["predictions"][0]["predicted_value"]
        mape = abs(first_pred - 1500) / 1500 * 100
        self.assertLess(mape, 10.0)

    def test_predict_all_locations(self):
        from modules.temp_forecaster import TempForecaster
        self.temp_forecaster = TempForecaster(use_grpc=False)
        history = self._generate_synthetic_history("BF1", n_points=50, base_temp=1500.0)

        result = self.temp_forecaster.predict_all_locations("BF1", history, 60)
        self.assertEqual(result["furnace_id"], "BF1")
        for loc in ["shaft", "hearth", "tuyere", "taphole"]:
            self.assertIn(loc, result["forecasts"])
        self.assertIn("total_alerts", result)
        self.assertIn("alerts", result)


class TestQualityPredictorIntegration(unittest.TestCase):
    def setUp(self):
        self.quality_predictor = None

    def tearDown(self):
        if self.quality_predictor:
            self.quality_predictor = None

    def _generate_sensors(self):
        return [
            {"sensor_id": "BF1_TAP001", "type": "temperature", "location": "taphole", "value": 1450.0},
            {"sensor_id": "BF1_TUY001", "type": "temperature", "location": "tuyere", "value": 2000.0},
            {"sensor_id": "BF1_CO_HEA001", "type": "co", "location": "hearth", "value": 22.0},
            {"sensor_id": "BF1_CO2_HEA001", "type": "co2", "location": "hearth", "value": 18.0},
            {"sensor_id": "BF1_CO_SHA001", "type": "co", "location": "shaft", "value": 25.0},
            {"sensor_id": "BF1_CO2_SHA001", "type": "co2", "location": "shaft", "value": 15.0},
            {"sensor_id": "BF1_P_HEA001", "type": "pressure", "location": "hearth", "value": 220.0},
            {"sensor_id": "BF1_P_SHA001", "type": "pressure", "location": "shaft", "value": 180.0},
            {"sensor_id": "BF1_F_HEA001", "type": "flow", "location": "hearth", "value": 1000.0},
        ]

    def test_init_grpc_mode(self):
        from modules.quality_predictor import QualityPredictor
        self.quality_predictor = QualityPredictor(use_grpc=False)
        self.assertFalse(self.quality_predictor.use_grpc)
        self.assertIsNotNone(self.quality_predictor.si_model)
        self.assertIsNotNone(self.quality_predictor.s_model)

    def test_init_local_mode(self):
        from modules.quality_predictor import QualityPredictor
        self.quality_predictor = QualityPredictor(use_grpc=False)
        self.assertFalse(self.quality_predictor.use_grpc)
        self.assertIsInstance(self.quality_predictor._feature_buffer, deque)

    def test_batch_detection(self):
        from modules.quality_predictor import QualityPredictor
        self.quality_predictor = QualityPredictor(use_grpc=False)

        sensors = self._generate_sensors()
        changed, features = self.quality_predictor._detect_batch_change(sensors)
        self.assertIsInstance(changed, bool)
        self.assertIsInstance(features, dict)

    def test_prediction_format_consistency(self):
        from modules.quality_predictor import QualityPredictor
        self.quality_predictor = QualityPredictor(use_grpc=False)

        sensors = self._generate_sensors()
        result = self.quality_predictor.predict_quality("BF1", sensors)

        self.assertEqual(result["furnace_id"], "BF1")
        self.assertEqual(result["status"], "success")
        self.assertIn("si_content", result["predictions"])
        self.assertIn("s_content", result["predictions"])
        self.assertIn("value", result["predictions"]["si_content"])
        self.assertIn("grade", result["predictions"]["si_content"])
        self.assertIn("level", result["predictions"]["si_content"])

    def test_model_update(self):
        from modules.quality_predictor import QualityPredictor
        self.quality_predictor = QualityPredictor(use_grpc=False)

        sensors = self._generate_sensors()
        initial_count = self.quality_predictor._training_count

        self.quality_predictor.update_model(sensors, 0.5, 0.03)
        self.assertEqual(self.quality_predictor._training_count, initial_count + 1)
        self.assertGreater(len(self.quality_predictor._feature_buffer), 0)


class TestBlowdownManagerIntegration(unittest.TestCase):
    def setUp(self):
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.temp_db.close()
        self.manager = None

    def tearDown(self):
        if self.manager:
            self.manager.stop()
        if os.path.exists(self.temp_db.name):
            os.unlink(self.temp_db.name)

    def test_init_with_sqlite(self):
        from modules.blowdown_manager import BlowdownManager
        with patch('redis.Redis') as mock_redis:
            mock_instance = MagicMock()
            mock_instance.ping.side_effect = Exception("Connection refused")
            mock_redis.return_value = mock_instance
            self.manager = BlowdownManager(db_path=self.temp_db.name, redis_host="127.0.0.1", redis_port=63799)
        self.assertIsNotNone(self.manager.storage)
        self.assertIsNone(self.manager.redis_client)

    def test_full_blowdown_cycle(self):
        from modules.blowdown_manager import BlowdownManager
        with patch('redis.Redis') as mock_redis:
            mock_instance = MagicMock()
            mock_instance.ping.side_effect = Exception("Connection refused")
            mock_redis.return_value = mock_instance
            self.manager = BlowdownManager(db_path=self.temp_db.name, redis_host="127.0.0.1", redis_port=63799)
        self.manager.start()

        start_result = self.manager.start_blowdown("BF1", "planned_maintenance", 1450.0, "测试休风")
        self.assertEqual(start_result["status"], "success")
        self.assertEqual(start_result["furnace_id"], "BF1")

        active = self.manager.get_active_blowdown("BF1")
        self.assertIsNotNone(active)
        self.assertEqual(active["furnace_id"], "BF1")

        end_result = self.manager.end_blowdown("BF1", "测试完成")
        self.assertEqual(end_result["status"], "success")
        self.assertIn("blowon_plan", end_result)

        active_after = self.manager.get_active_blowdown("BF1")
        self.assertIsNone(active_after)

    def test_data_persistence_to_sqlite(self):
        from modules.blowdown_manager import BlowdownManager
        with patch('redis.Redis') as mock_redis:
            mock_instance = MagicMock()
            mock_instance.ping.side_effect = Exception("Connection refused")
            mock_redis.return_value = mock_instance
            self.manager = BlowdownManager(db_path=self.temp_db.name, redis_host="127.0.0.1", redis_port=63799)
        self.manager.start()

        self.manager.start_blowdown("BF1", "planned_maintenance", 1450.0)
        self.manager.end_blowdown("BF1")

        history = self.manager.get_blowdown_history("BF1")
        self.assertGreater(len(history), 0)
        self.assertEqual(history[0]["furnace_id"], "BF1")
        self.assertEqual(history[0]["reason"], "planned_maintenance")

    def test_network_disconnected_operation(self):
        from modules.blowdown_manager import BlowdownManager
        with patch('redis.Redis') as mock_redis:
            mock_instance = MagicMock()
            mock_instance.ping.side_effect = Exception("Connection refused")
            mock_redis.return_value = mock_instance
            self.manager = BlowdownManager(db_path=self.temp_db.name, redis_host="127.0.0.1", redis_port=63799)
        self.manager.redis_client = None
        self.manager.start()

        result = self.manager.start_blowdown("BF2", "equipment_failure", 1400.0)
        self.assertEqual(result["status"], "success")

        active = self.manager.get_active_blowdown("BF2")
        self.assertIsNotNone(active)

        history = self.manager.get_blowdown_history("BF2")
        self.assertIsInstance(history, list)

    def test_record_blowon_result(self):
        from modules.blowdown_manager import BlowdownManager
        with patch('redis.Redis') as mock_redis:
            mock_instance = MagicMock()
            mock_instance.ping.side_effect = Exception("Connection refused")
            mock_redis.return_value = mock_instance
            self.manager = BlowdownManager(db_path=self.temp_db.name, redis_host="127.0.0.1", redis_port=63799)
        self.manager.start()

        result = self.manager.record_blowon_result(
            furnace_id="BF1",
            blowon_start_time=datetime.utcnow().isoformat() + "Z",
            actual_recovery_minutes=90,
            planned_recovery_minutes=80,
            planned_coke_addition_pct=3.0,
            actual_coke_effect_temp=1460.0,
            success=True,
            notes="测试复风记录"
        )
        self.assertEqual(result["status"], "success")


class TestMultiFurnaceCompareIntegration(unittest.TestCase):
    def setUp(self):
        self.compare = None

    def tearDown(self):
        if self.compare:
            self.compare.stop()
            self.compare = None

    def test_init(self):
        from modules.multifurnace_compare import MultiFurnaceCompare
        self.compare = MultiFurnaceCompare()
        self.assertIsNotNone(self.compare._cache)

    def test_comparison_analyzer_backward_compatibility(self):
        from modules.comparison_analyzer import ComparisonAnalyzer
        from modules.multifurnace_compare import MultiFurnaceCompare
        self.assertTrue(issubclass(ComparisonAnalyzer, MultiFurnaceCompare))

        analyzer = ComparisonAnalyzer()
        self.assertIsInstance(analyzer, MultiFurnaceCompare)

    def test_compare_furnaces(self):
        from modules.multifurnace_compare import MultiFurnaceCompare
        self.compare = MultiFurnaceCompare()

        furnace_data = {}
        for furnace_id in ["BF1", "BF2"]:
            furnace_data[furnace_id] = [
                {"sensor_id": f"{furnace_id}_TAP001", "type": "temperature", "location": "taphole", "value": 1450.0},
                {"sensor_id": f"{furnace_id}_TUY001", "type": "temperature", "location": "tuyere", "value": 2000.0},
                {"sensor_id": f"{furnace_id}_CO_HEA001", "type": "co", "location": "hearth", "value": 22.0},
                {"sensor_id": f"{furnace_id}_CO2_HEA001", "type": "co2", "location": "hearth", "value": 18.0},
                {"sensor_id": f"{furnace_id}_P_HEA001", "type": "pressure", "location": "hearth", "value": 220.0},
                {"sensor_id": f"{furnace_id}_F_HEA001", "type": "flow", "location": "hearth", "value": 1000.0},
            ]

        result = self.compare.compare_furnaces(furnace_data, "daily")
        self.assertIn("furnaces", result)
        self.assertIn("best_performers", result)
        for fid in ["BF1", "BF2"]:
            self.assertIn(fid, result["furnaces"])
            self.assertIn("utilization_coefficient", result["furnaces"][fid])
            self.assertIn("coke_ratio", result["furnaces"][fid])

    def test_production_cycle_normalization(self):
        from modules.multifurnace_compare import MultiFurnaceCompare
        self.compare = MultiFurnaceCompare()

        trend_data = []
        start_time = datetime.utcnow() - timedelta(hours=6)
        for i in range(12):
            t = start_time + timedelta(minutes=i * 30)
            trend_data.append({
                "time": t.isoformat() + "Z",
                "value": 1500.0 + i * 5
            })

        normalized = self.compare._normalize_by_production_cycle(trend_data, 90.0, 120.0)
        self.assertEqual(len(normalized), len(trend_data))
        self.assertIn("cycle_adjustment_minutes", normalized[0])
        self.assertIn("scale_factor", normalized[0])

    def test_get_multi_furnace_trend(self):
        from modules.multifurnace_compare import MultiFurnaceCompare
        self.compare = MultiFurnaceCompare()

        all_history = {}
        for furnace_id in ["BF1", "BF2"]:
            history = {"history": {}}
            start_time = datetime.utcnow() - timedelta(hours=24)
            for sensor_idx in range(5):
                sensor_id = f"{furnace_id}_S{sensor_idx:03d}"
                points = []
                for t in range(24):
                    time = start_time + timedelta(hours=t)
                    points.append({
                        "time": time.isoformat() + "Z",
                        "value": 1450.0 + random.uniform(-20, 20),
                        "sensor_id": sensor_id,
                        "location": "taphole",
                        "type": "temperature"
                    })
                history["history"][sensor_id] = points
            all_history[furnace_id] = history

        result = self.compare.get_multi_furnace_trend(
            all_history, "avg_taphole_temp", 24, normalize_by_cycle=True
        )
        self.assertIn("trend", result)
        self.assertIn("production_cycles", result)


class TestMainAPIEndpoints(unittest.TestCase):
    def setUp(self):
        os.environ["USE_GRPC"] = "false"
        self.temp_db = tempfile.NamedTemporaryFile(suffix='.db', delete=False)
        self.temp_db.close()
        os.environ["BLOWDOWN_DB_PATH"] = self.temp_db.name

        self.influxdb_patch = patch.dict('sys.modules', {
            'influxdb_client': MagicMock(),
            'influxdb_client.client.write_api': MagicMock(),
            'influxdb_client.client.flux_table': MagicMock(),
        })
        self.influxdb_patch.start()

        self.modbus_patch = patch.dict('sys.modules', {
            'pymodbus': MagicMock(),
            'pymodbus.client': MagicMock(),
            'pymodbus.client.tcp': MagicMock(),
        })
        self.modbus_patch.start()

        self.httpx_patch = patch.dict('sys.modules', {
            'httpx': MagicMock(),
            'httpx.AsyncClient': MagicMock(),
        })
        self.httpx_patch.start()

        self.redis_patch = patch('redis.Redis')
        self.mock_redis = self.redis_patch.start()
        mock_redis_instance = MagicMock()
        mock_redis_instance.ping.side_effect = Exception("Connection refused")
        self.mock_redis.return_value = mock_redis_instance

        self.alarm_dispatcher_patch = patch('modules.alarm_dispatcher.AlarmDispatcher')
        self.mock_alarm_dispatcher = self.alarm_dispatcher_patch.start()
        mock_alarm_instance = MagicMock()
        mock_alarm_instance._running = False
        self.mock_alarm_dispatcher.return_value = mock_alarm_instance

        self.furnace_diagnoser_patch = patch('modules.furnace_diagnoser.FurnaceDiagnoser')
        self.mock_furnace_diagnoser = self.furnace_diagnoser_patch.start()
        mock_diagnoser_instance = MagicMock()
        mock_diagnoser_instance._running = False
        mock_diagnoser_instance.get_latest_diagnosis.return_value = None
        self.mock_furnace_diagnoser.return_value = mock_diagnoser_instance

        self.modbus_gateway_patch = patch('modules.modbus_gateway.ModbusGateway')
        self.mock_modbus_gateway = self.modbus_gateway_patch.start()
        mock_gateway_instance = MagicMock()
        mock_gateway_instance._running = False
        self.mock_modbus_gateway.return_value = mock_gateway_instance

        import importlib
        for mod_name in list(sys.modules.keys()):
            if 'modules' in mod_name or 'main' in mod_name:
                del sys.modules[mod_name]

        import main
        from main import app, init_modules
        self.app = app
        self.init_modules = init_modules

        import asyncio
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.loop.run_until_complete(init_modules())

        import main as main_module
        self.main_module = main_module
        self.data_pipeline = main_module.data_pipeline
        self.temp_forecaster = main_module.temperature_predictor
        self.quality_predictor = main_module.quality_predictor
        self.blowdown_manager = main_module.blowdown_manager
        self.comparison_analyzer = main_module.comparison_analyzer
        self._populate_test_data()

    def _populate_test_data(self):
        sensors = []
        start_time = datetime.utcnow() - timedelta(hours=24)
        for t in range(24):
            time = start_time + timedelta(hours=t)
            for loc_idx, location in enumerate(["shaft", "hearth", "tuyere", "taphole"]):
                for s_idx in range(3):
                    sensors.append({
                        "furnace_id": "BF1",
                        "sensor_id": f"BF1_S{loc_idx*3+s_idx:03d}",
                        "location": location,
                        "type": "temperature",
                        "value": 1500.0 + random.uniform(-20, 20),
                        "timestamp": time.isoformat() + "Z"
                    })
        sensors.extend([
            {"furnace_id": "BF1", "sensor_id": "BF1_CO_HEA001", "type": "co", "location": "hearth", "value": 22.0, "timestamp": datetime.utcnow().isoformat() + "Z"},
            {"furnace_id": "BF1", "sensor_id": "BF1_CO2_HEA001", "type": "co2", "location": "hearth", "value": 18.0, "timestamp": datetime.utcnow().isoformat() + "Z"},
            {"furnace_id": "BF1", "sensor_id": "BF1_CO_SHA001", "type": "co", "location": "shaft", "value": 25.0, "timestamp": datetime.utcnow().isoformat() + "Z"},
            {"furnace_id": "BF1", "sensor_id": "BF1_CO2_SHA001", "type": "co2", "location": "shaft", "value": 15.0, "timestamp": datetime.utcnow().isoformat() + "Z"},
            {"furnace_id": "BF1", "sensor_id": "BF1_P_HEA001", "type": "pressure", "location": "hearth", "value": 220.0, "timestamp": datetime.utcnow().isoformat() + "Z"},
            {"furnace_id": "BF1", "sensor_id": "BF1_P_SHA001", "type": "pressure", "location": "shaft", "value": 180.0, "timestamp": datetime.utcnow().isoformat() + "Z"},
            {"furnace_id": "BF1", "sensor_id": "BF1_F_HEA001", "type": "flow", "location": "hearth", "value": 1000.0, "timestamp": datetime.utcnow().isoformat() + "Z"},
        ])

        if self.data_pipeline:
            self.data_pipeline._latest_data["BF1"] = {
                "furnace_id": "BF1",
                "sensors": [
                    {"sensor_id": s["sensor_id"], "value": s["value"], "type": s["type"], "location": s["location"], "timestamp": s["timestamp"]}
                    for s in sensors[-20:]
                ],
                "timestamp": datetime.utcnow().isoformat() + "Z"
            }

            history = {"history": {}}
            for s in sensors:
                sid = s["sensor_id"]
                if sid not in history["history"]:
                    history["history"][sid] = []
                history["history"][sid].append({
                    "time": s["timestamp"],
                    "value": s["value"],
                    "sensor_id": sid,
                    "location": s["location"],
                    "type": s["type"]
                })

            self.query_history_patch = patch.object(self.data_pipeline, 'query_history', return_value=history)
            self.query_history_patch.start()

            get_latest = self.data_pipeline._latest_data["BF1"]
            self.get_latest_patch = patch.object(self.data_pipeline, 'get_latest_data', return_value=get_latest)
            self.get_latest_patch.start()

            self.data_pipeline._stats = {"received": 100, "cleaned": 95, "written": 90, "dropped": 5, "errors": 0}

    def tearDown(self):
        if hasattr(self, 'query_history_patch'):
            self.query_history_patch.stop()
        if hasattr(self, 'get_latest_patch'):
            self.get_latest_patch.stop()
        self.redis_patch.stop()
        self.influxdb_patch.stop()
        self.modbus_patch.stop()
        self.httpx_patch.stop()
        self.alarm_dispatcher_patch.stop()
        self.furnace_diagnoser_patch.stop()
        self.modbus_gateway_patch.stop()
        if os.path.exists(self.temp_db.name):
            os.unlink(self.temp_db.name)
        if "BLOWDOWN_DB_PATH" in os.environ:
            del os.environ["BLOWDOWN_DB_PATH"]
        if "USE_GRPC" in os.environ:
            del os.environ["USE_GRPC"]

    async def _call_endpoint(self, endpoint_func, **kwargs):
        return await endpoint_func(**kwargs)

    def test_system_status_includes_new_modules(self):
        result = self.loop.run_until_complete(
            self._call_endpoint(self.main_module.get_system_status)
        )
        self.assertIn("modules", result)
        self.assertIn("temp_forecaster", result["modules"])
        self.assertIn("quality_predictor", result["modules"])
        self.assertIn("blowdown_manager", result["modules"])
        self.assertIn("multifurnace_compare", result["modules"])
        self.assertIn("inference_service", result)
        self.assertIn("use_grpc", result["inference_service"])
        self.assertIn("grpc_available", result["inference_service"])
        self.assertIn("local_fallback_active", result["inference_service"])

    def test_temperature_prediction_endpoint(self):
        result = self.loop.run_until_complete(
            self._call_endpoint(
                self.main_module.get_temperature_prediction,
                furnace_id="BF1",
                location="shaft",
                forecast_minutes=60
            )
        )
        self.assertEqual(result["furnace_id"], "BF1")
        self.assertIn("predictions", result)

    def test_quality_prediction_endpoint(self):
        result = self.loop.run_until_complete(
            self._call_endpoint(
                self.main_module.get_quality_prediction,
                furnace_id="BF1"
            )
        )
        self.assertEqual(result["furnace_id"], "BF1")
        self.assertIn("predictions", result)

    def test_blowdown_start_endpoint(self):
        result = self.loop.run_until_complete(
            self._call_endpoint(
                self.main_module.start_blowdown,
                furnace_id="BF1",
                reason="planned_maintenance",
                notes=""
            )
        )
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["furnace_id"], "BF1")

    def test_blowdown_status_endpoint(self):
        self.loop.run_until_complete(
            self._call_endpoint(
                self.main_module.start_blowdown,
                furnace_id="BF2",
                reason="equipment_failure",
                notes=""
            )
        )
        result = self.loop.run_until_complete(
            self._call_endpoint(
                self.main_module.get_blowdown_status,
                furnace_id="BF2"
            )
        )
        self.assertEqual(result["furnace_id"], "BF2")
        self.assertIn("active_blowdown", result)
        self.assertIn("history", result)

    def test_blowdown_end_endpoint(self):
        self.loop.run_until_complete(
            self._call_endpoint(
                self.main_module.start_blowdown,
                furnace_id="BF1",
                reason="planned_maintenance",
                notes=""
            )
        )
        result = self.loop.run_until_complete(
            self._call_endpoint(
                self.main_module.end_blowdown,
                furnace_id="BF1",
                notes=""
            )
        )
        self.assertEqual(result["status"], "success")

    def test_comparison_endpoint(self):
        result = self.loop.run_until_complete(
            self._call_endpoint(
                self.main_module.get_furnace_comparison,
                period="daily"
            )
        )
        self.assertIn("furnaces", result)
        self.assertIn("best_performers", result)

    def test_comparison_trend_endpoint(self):
        result = self.loop.run_until_complete(
            self._call_endpoint(
                self.main_module.get_comparison_trend,
                metric="avg_taphole_temp",
                hours=24,
                normalize_by_cycle=True
            )
        )
        self.assertIn("metric", result)
        self.assertIn("trend", result)


if __name__ == "__main__":
    unittest.main(verbosity=2)
