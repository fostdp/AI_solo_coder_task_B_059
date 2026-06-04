import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
import json
from unittest.mock import Mock, patch, MagicMock
from datetime import datetime

from modules.blowdown_manager import (
    BlowdownManager, BlowdownRecord, BlowonStep, BlowonHistoryRecord, BLOWDOWN_REASONS
)


class TestBlowdownRecord(unittest.TestCase):
    def test_record_creation(self):
        record = BlowdownRecord(
            furnace_id="BF1",
            reason="planned_maintenance",
            start_time="2024-01-01T00:00:00Z",
            current_temp_at_stop=1450.0
        )
        self.assertEqual(record.furnace_id, "BF1")
        self.assertEqual(record.reason, "planned_maintenance")
        self.assertEqual(record.status, "active")
        self.assertIsNone(record.end_time)

    def test_record_to_dict(self):
        record = BlowdownRecord(
            furnace_id="BF1",
            reason="planned_maintenance",
            start_time="2024-01-01T00:00:00Z"
        )
        bm = BlowdownManager.__new__(BlowdownManager)
        data = bm._record_to_dict(record)
        self.assertEqual(data["furnace_id"], "BF1")
        self.assertEqual(data["reason"], "planned_maintenance")

    def test_dict_to_record(self):
        bm = BlowdownManager.__new__(BlowdownManager)
        data = {
            "furnace_id": "BF2",
            "reason": "equipment_failure",
            "start_time": "2024-01-01T00:00:00Z",
            "end_time": "2024-01-01T02:00:00Z",
            "duration_minutes": 120,
            "status": "completed"
        }
        record = bm._dict_to_record(data)
        self.assertEqual(record.furnace_id, "BF2")
        self.assertEqual(record.reason, "equipment_failure")
        self.assertEqual(record.duration_minutes, 120)


class TestBlowdownManagerWithoutRedis(unittest.TestCase):
    def setUp(self):
        self.manager = BlowdownManager.__new__(BlowdownManager)
        self.manager.redis_client = None

    def test_calculate_blowon_plan_short(self):
        plan = self.manager.calculate_blowon_plan("BF1", 15)
        self.assertEqual(plan["furnace_id"], "BF1")
        self.assertEqual(plan["severity"], "short")
        self.assertEqual(plan["coke_addition_pct"], 2)
        self.assertEqual(len(plan["steps"]), 4)

    def test_calculate_blowon_plan_medium(self):
        plan = self.manager.calculate_blowon_plan("BF1", 60)
        self.assertEqual(plan["severity"], "medium")
        self.assertEqual(plan["coke_addition_pct"], 3)
        self.assertEqual(len(plan["steps"]), 5)

    def test_calculate_blowon_plan_long(self):
        plan = self.manager.calculate_blowon_plan("BF1", 240)
        self.assertEqual(plan["severity"], "long")
        self.assertEqual(plan["coke_addition_pct"], 5)
        self.assertEqual(len(plan["steps"]), 6)

    def test_calculate_blowon_plan_extended(self):
        plan = self.manager.calculate_blowon_plan("BF1", 720)
        self.assertEqual(plan["severity"], "extended")
        self.assertEqual(plan["coke_addition_pct"], 8)
        self.assertEqual(len(plan["steps"]), 7)

    def test_calculate_blowon_plan_boundary_short_medium(self):
        plan1 = self.manager.calculate_blowon_plan("BF1", 30)
        self.assertEqual(plan1["severity"], "short")
        plan2 = self.manager.calculate_blowon_plan("BF1", 31)
        self.assertEqual(plan2["severity"], "medium")

    def test_calculate_blowon_plan_boundary_medium_long(self):
        plan1 = self.manager.calculate_blowon_plan("BF1", 120)
        self.assertEqual(plan1["severity"], "medium")
        plan2 = self.manager.calculate_blowon_plan("BF1", 121)
        self.assertEqual(plan2["severity"], "long")

    def test_calculate_blowon_plan_boundary_long_extended(self):
        plan1 = self.manager.calculate_blowon_plan("BF1", 480)
        self.assertEqual(plan1["severity"], "long")
        plan2 = self.manager.calculate_blowon_plan("BF1", 481)
        self.assertEqual(plan2["severity"], "extended")

    def test_blowon_plan_safety_reminders(self):
        plan = self.manager.calculate_blowon_plan("BF1", 60)
        self.assertGreater(len(plan["safety_reminders"]), 0)
        self.assertIn("风口", plan["safety_reminders"][0])

    def test_blowon_plan_total_time(self):
        plan = self.manager.calculate_blowon_plan("BF1", 60)
        self.assertIn("estimated_total_minutes", plan)
        self.assertGreater(plan["estimated_total_minutes"], 0)

    def test_coke_addition_safety_minimum(self):
        plan = self.manager.calculate_blowon_plan("BF1", 10)
        self.assertGreaterEqual(plan["coke_addition_pct"], 2)

    def test_coke_addition_safety_maximum(self):
        plan = self.manager.calculate_blowon_plan("BF1", 1000)
        self.assertLessEqual(plan["coke_addition_pct"], 15)

    def test_wind_recovery_rate_safety(self):
        plan = self.manager.calculate_blowon_plan("BF1", 60)
        self.assertIn("%", plan["wind_recovery_rate"])

    def test_temp_adjustment_low_temperature(self):
        plan = self.manager.calculate_blowon_plan("BF1", 60, current_temp=1350.0)
        self.assertIn("temp_adjustment", plan)
        self.assertNotEqual(plan["temp_adjustment"], "")
        self.assertIn("额外加焦", plan["temp_adjustment"])

    def test_temp_adjustment_normal_temperature(self):
        plan = self.manager.calculate_blowon_plan("BF1", 60, current_temp=1460.0)
        self.assertEqual(plan["temp_adjustment"], "")

    def test_temp_adjustment_slightly_low(self):
        plan = self.manager.calculate_blowon_plan("BF1", 60, current_temp=1420.0)
        self.assertIn("temp_adjustment", plan)

    def test_blowon_step_structure(self):
        plan = self.manager.calculate_blowon_plan("BF1", 60)
        for step in plan["steps"]:
            self.assertIn("step_number", step)
            self.assertIn("title", step)
            self.assertIn("description", step)
            self.assertIn("action", step)
            self.assertIn("duration_minutes", step)

    def test_blowon_step_numbering(self):
        plan = self.manager.calculate_blowon_plan("BF1", 60)
        step_numbers = [s["step_number"] for s in plan["steps"]]
        self.assertEqual(step_numbers, list(range(1, len(plan["steps"]) + 1)))

    def test_update_step_status(self):
        result = self.manager.update_step_status("BF1", 1, True)
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["step_number"], 1)
        self.assertTrue(result["completed"])

    def test_update_step_status_incomplete(self):
        result = self.manager.update_step_status("BF1", 2, False)
        self.assertFalse(result["completed"])
        self.assertIsNone(result["completed_at"])

    def test_blowdown_reason_codes(self):
        self.assertIn("planned_maintenance", BLOWDOWN_REASONS)
        self.assertIn("equipment_failure", BLOWDOWN_REASONS)
        self.assertIn("furnace_abnormal", BLOWDOWN_REASONS)


class TestBlowdownManagerWithMockRedis(unittest.TestCase):
    def setUp(self):
        self.mock_redis = MagicMock()
        with patch('modules.blowdown_manager.redis.Redis', return_value=self.mock_redis):
            self.manager = BlowdownManager(redis_host="localhost")

    def test_start_blowdown_invalid_furnace(self):
        result = self.manager.start_blowdown("INVALID", "planned_maintenance")
        self.assertEqual(result["status"], "error")

    def test_start_blowdown_duplicate(self):
        self.mock_redis.get.return_value = json.dumps({
            "furnace_id": "BF1",
            "reason": "planned_maintenance",
            "start_time": "2024-01-01T00:00:00Z",
            "status": "active"
        })
        result = self.manager.start_blowdown("BF1", "planned_maintenance")
        self.assertEqual(result["status"], "error")

    def test_start_blowdown_success(self):
        self.mock_redis.get.return_value = None
        self.mock_redis.setex.return_value = True
        self.mock_redis.set.return_value = True
        result = self.manager.start_blowdown("BF1", "planned_maintenance", 1450.0, "测试备注")
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["furnace_id"], "BF1")
        self.assertIn("休风操作已记录", result["message"])

    def test_end_blowdown_no_active(self):
        self.mock_redis.get.return_value = None
        result = self.manager.end_blowdown("BF1")
        self.assertEqual(result["status"], "error")

    def test_end_blowdown_success(self):
        start_time = "2024-01-01T00:00:00Z"
        self.mock_redis.get.return_value = json.dumps({
            "furnace_id": "BF1",
            "reason": "planned_maintenance",
            "start_time": start_time,
            "status": "active"
        })
        self.mock_redis.delete.return_value = True
        self.mock_redis.setex.return_value = True
        result = self.manager.end_blowdown("BF1", "测试结束备注")
        self.assertEqual(result["status"], "success")
        self.assertIn("end_time", result)
        self.assertIn("blowon_plan", result)

    def test_get_active_blowdown_exists(self):
        self.mock_redis.get.return_value = json.dumps({
            "furnace_id": "BF1",
            "reason": "planned_maintenance",
            "start_time": "2024-01-01T00:00:00Z",
            "status": "active"
        })
        result = self.manager.get_active_blowdown("BF1")
        self.assertIsNotNone(result)
        self.assertEqual(result["furnace_id"], "BF1")

    def test_get_active_blowdown_not_exists(self):
        self.mock_redis.get.return_value = None
        result = self.manager.get_active_blowdown("BF1")
        self.assertIsNone(result)

    def test_get_blowdown_history(self):
        self.mock_redis.keys.return_value = ["bf:blowdown:BF1:2024-01-01T00:00:00Z"]
        self.mock_redis.get.return_value = json.dumps({
            "furnace_id": "BF1",
            "reason": "planned_maintenance",
            "start_time": "2024-01-01T00:00:00Z",
            "status": "completed"
        })
        history = self.manager.get_blowdown_history("BF1", limit=10)
        self.assertIsInstance(history, list)

    def test_get_blowdown_history_empty(self):
        self.mock_redis.keys.return_value = []
        history = self.manager.get_blowdown_history("BF1")
        self.assertEqual(history, [])

    def test_record_serialization_roundtrip(self):
        record = BlowdownRecord(
            furnace_id="BF1",
            reason="planned_maintenance",
            start_time="2024-01-01T00:00:00Z",
            current_temp_at_stop=1450.0
        )
        data = self.manager._record_to_dict(record)
        restored = self.manager._dict_to_record(data)
        self.assertEqual(restored.furnace_id, record.furnace_id)
        self.assertEqual(restored.reason, record.reason)
        self.assertEqual(restored.start_time, record.start_time)

    def test_calculate_adaptive_factors_no_history(self):
        self.mock_redis.keys.return_value = []
        factors = self.manager._calculate_adaptive_factors("BF1", 60)
        self.assertEqual(factors["coke_multiplier"], 1.0)
        self.assertEqual(factors["rate_multiplier"], 1.0)
        self.assertEqual(factors["history_count"], 0)

    def test_calculate_adaptive_factors_with_slow_history(self):
        history = [{
            "actual_recovery_minutes": 150,
            "planned_recovery_minutes": 100,
            "planned_coke_addition_pct": 5.0,
            "blowdown_duration_minutes": 60
        }]
        self.mock_redis.keys.return_value = ["bf:blowon:history:BF1:2024-01-01T00:00:00Z"]
        self.mock_redis.get.return_value = json.dumps(history[0])
        factors = self.manager._calculate_adaptive_factors("BF1", 60)
        self.assertGreater(factors["coke_multiplier"], 1.0)
        self.assertIn("历史复风偏慢", factors["notes"])

    def test_calculate_adaptive_factors_with_fast_history(self):
        history = [{
            "actual_recovery_minutes": 80,
            "planned_recovery_minutes": 100,
            "planned_coke_addition_pct": 5.0,
            "blowdown_duration_minutes": 60
        }]
        self.mock_redis.keys.return_value = ["bf:blowon:history:BF1:2024-01-01T00:00:00Z"]
        self.mock_redis.get.return_value = json.dumps(history[0])
        factors = self.manager._calculate_adaptive_factors("BF1", 60)
        self.assertLess(factors["coke_multiplier"], 1.0)
        self.assertIn("历史复风偏快", factors["notes"])

    def test_calculate_blowon_plan_includes_adaptive(self):
        self.mock_redis.keys.return_value = []
        result = self.manager.calculate_blowon_plan("BF1", 60, 1450.0)
        self.assertIn("adaptive_adjustment", result)
        self.assertIn("coke_multiplier", result["adaptive_adjustment"])
        self.assertIn("rate_multiplier", result["adaptive_adjustment"])

    def test_record_blowon_result(self):
        self.mock_redis.get.return_value = None
        self.mock_redis.setex.return_value = True
        result = self.manager.record_blowon_result(
            furnace_id="BF1",
            blowon_start_time="2024-01-01T00:00:00Z",
            actual_recovery_minutes=120,
            planned_recovery_minutes=100,
            planned_coke_addition_pct=5.0,
            actual_coke_effect_temp=1480.0,
            success=True,
            notes="测试复风记录"
        )
        self.assertEqual(result["status"], "success")
        self.assertIn("record", result)
        self.assertEqual(result["record"]["actual_recovery_minutes"], 120)

    def test_blowon_history_record_creation(self):
        record = BlowonHistoryRecord(
            furnace_id="BF1",
            blowdown_duration_minutes=60,
            blowon_start_time="2024-01-01T00:00:00Z",
            actual_recovery_minutes=120,
            planned_recovery_minutes=100,
            planned_coke_addition_pct=5.0
        )
        self.assertEqual(record.furnace_id, "BF1")
        self.assertEqual(record.blowdown_duration_minutes, 60)
        self.assertEqual(record.actual_recovery_minutes, 120)

    def test_adjustment_bounds(self):
        self.mock_redis.keys.return_value = ["bf:blowon:history:BF1:2024-01-01T00:00:00Z"]
        self.mock_redis.get.return_value = json.dumps({
            "actual_recovery_minutes": 300,
            "planned_recovery_minutes": 100,
            "planned_coke_addition_pct": 5.0,
            "blowdown_duration_minutes": 60
        })
        factors = self.manager._calculate_adaptive_factors("BF1", 60)
        self.assertLessEqual(factors["coke_multiplier"], 1.2)
        self.assertGreaterEqual(factors["coke_multiplier"], 0.8)

    def test_get_blowon_history(self):
        history = [{
            "furnace_id": "BF1",
            "blowdown_duration_minutes": 60,
            "blowon_start_time": "2024-01-01T00:00:00Z",
            "actual_recovery_minutes": 120,
            "planned_recovery_minutes": 100
        }]
        self.mock_redis.keys.return_value = ["bf:blowon:history:BF1:2024-01-01T00:00:00Z"]
        self.mock_redis.get.return_value = json.dumps(history[0])
        result = self.manager._get_blowon_history("BF1", limit=5)
        self.assertEqual(len(result), 1)


if __name__ == "__main__":
    unittest.main()
