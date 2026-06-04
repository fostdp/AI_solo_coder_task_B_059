import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import unittest
import threading
import sqlite3
import tempfile
import time
from unittest.mock import patch, MagicMock
from datetime import datetime
from dataclasses import asdict

from modules.blowdown_manager.storage import SQLiteStorage
from modules.blowdown_manager import (
    BlowdownManager, BlowdownRecord, BlowonHistoryRecord, BLOWDOWN_REASONS
)


class TestSQLiteStorageBasic(unittest.TestCase):
    def setUp(self):
        self.storage = SQLiteStorage(":memory:")

    def tearDown(self):
        self.storage.close()

    def test_init_db_creates_tables(self):
        conn = sqlite3.connect(":memory:")
        storage = SQLiteStorage(":memory:")
        cursor = storage._get_conn().cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = [row[0] for row in cursor.fetchall()]
        self.assertIn("blowdown_records", tables)
        self.assertIn("blowon_history", tables)
        storage.close()

    def test_table_structure_blowdown_records(self):
        cursor = self.storage._get_conn().cursor()
        cursor.execute("PRAGMA table_info(blowdown_records)")
        columns = [row[1] for row in cursor.fetchall()]
        expected_columns = [
            "id", "furnace_id", "reason", "start_time", "end_time",
            "duration_minutes", "status", "current_temp_at_stop", "notes", "created_at"
        ]
        for col in expected_columns:
            self.assertIn(col, columns)

    def test_table_structure_blowon_history(self):
        cursor = self.storage._get_conn().cursor()
        cursor.execute("PRAGMA table_info(blowon_history)")
        columns = [row[1] for row in cursor.fetchall()]
        expected_columns = [
            "id", "furnace_id", "blowdown_duration_minutes", "blowon_start_time",
            "blowon_end_time", "actual_recovery_minutes", "planned_recovery_minutes",
            "planned_coke_addition_pct", "actual_coke_effect_temp", "success", "notes", "created_at"
        ]
        for col in expected_columns:
            self.assertIn(col, columns)

    def test_thread_local_connection(self):
        conns = []
        def get_conn():
            conns.append(self.storage._get_conn())
        threads = [threading.Thread(target=get_conn) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(conns), 5)
        conn_ids = [id(c) for c in conns]
        self.assertEqual(len(set(conn_ids)), 5)

    def test_concurrent_access_thread_safety(self):
        with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as f:
            db_path = f.name
        storage = None
        try:
            storage = SQLiteStorage(db_path)
            def worker(thread_id):
                for i in range(10):
                    record = BlowdownRecord(
                        furnace_id=f"BF{thread_id}",
                        reason="planned_maintenance",
                        start_time=datetime.utcnow().isoformat() + "Z",
                        notes=f"thread-{thread_id}-{i}"
                    )
                    storage.save_blowdown(record)
                    time.sleep(0.001)
            threads = [threading.Thread(target=worker, args=(i,)) for i in range(5)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            for i in range(5):
                history = storage.get_blowdown_history(f"BF{i}", limit=20)
                self.assertEqual(len(history), 10)
        finally:
            if storage:
                storage.close()
            time.sleep(0.1)
            if os.path.exists(db_path):
                try:
                    os.unlink(db_path)
                except PermissionError:
                    pass

    def test_memory_database_isolation(self):
        storage1 = SQLiteStorage(":memory:")
        storage2 = SQLiteStorage(":memory:")
        record = BlowdownRecord(
            furnace_id="BF1",
            reason="planned_maintenance",
            start_time=datetime.utcnow().isoformat() + "Z"
        )
        storage1.save_blowdown(record)
        self.assertIsNotNone(storage1.get_active_blowdown("BF1"))
        self.assertIsNone(storage2.get_active_blowdown("BF1"))
        storage1.close()
        storage2.close()


class TestBlowdownRecordCRUD(unittest.TestCase):
    def setUp(self):
        self.storage = SQLiteStorage(":memory:")

    def tearDown(self):
        self.storage.close()

    def test_save_blowdown_success(self):
        record = BlowdownRecord(
            furnace_id="BF1",
            reason="planned_maintenance",
            start_time="2024-01-01T00:00:00Z",
            current_temp_at_stop=1450.0,
            notes="测试休风"
        )
        result = self.storage.save_blowdown(record)
        self.assertTrue(result)
        active = self.storage.get_active_blowdown("BF1")
        self.assertIsNotNone(active)
        self.assertEqual(active["furnace_id"], "BF1")
        self.assertEqual(active["reason"], "planned_maintenance")

    def test_save_blowdown_with_all_fields(self):
        record = BlowdownRecord(
            furnace_id="BF2",
            reason="equipment_failure",
            start_time="2024-01-01T00:00:00Z",
            end_time="2024-01-01T02:00:00Z",
            duration_minutes=120,
            status="completed",
            current_temp_at_stop=1420.5,
            notes="完整字段测试"
        )
        result = self.storage.save_blowdown(record)
        self.assertTrue(result)
        history = self.storage.get_blowdown_history("BF2")
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["duration_minutes"], 120)
        self.assertEqual(history[0]["status"], "completed")

    def test_update_blowdown_success(self):
        record = BlowdownRecord(
            furnace_id="BF1",
            reason="planned_maintenance",
            start_time="2024-01-01T00:00:00Z",
            status="active"
        )
        self.storage.save_blowdown(record)
        updates = {
            "end_time": "2024-01-01T01:00:00Z",
            "duration_minutes": 60,
            "status": "completed",
            "notes": "已更新"
        }
        result = self.storage.update_blowdown("BF1", updates)
        self.assertTrue(result)
        active = self.storage.get_active_blowdown("BF1")
        self.assertIsNone(active)
        history = self.storage.get_blowdown_history("BF1")
        self.assertEqual(history[0]["status"], "completed")
        self.assertEqual(history[0]["duration_minutes"], 60)

    def test_update_blowdown_no_active(self):
        updates = {"status": "completed"}
        result = self.storage.update_blowdown("BF99", updates)
        self.assertFalse(result)

    def test_get_active_blowdown_exists(self):
        record = BlowdownRecord(
            furnace_id="BF1",
            reason="planned_maintenance",
            start_time="2024-01-01T00:00:00Z"
        )
        self.storage.save_blowdown(record)
        active = self.storage.get_active_blowdown("BF1")
        self.assertIsNotNone(active)
        self.assertEqual(active["furnace_id"], "BF1")
        self.assertEqual(active["status"], "active")

    def test_get_active_blowdown_not_exists(self):
        active = self.storage.get_active_blowdown("BF99")
        self.assertIsNone(active)

    def test_get_blowdown_history_multiple(self):
        for i in range(5):
            record = BlowdownRecord(
                furnace_id="BF1",
                reason="planned_maintenance",
                start_time=f"2024-01-0{i+1}T00:00:00Z",
                status="completed"
            )
            self.storage.save_blowdown(record)
        history = self.storage.get_blowdown_history("BF1", limit=10)
        self.assertEqual(len(history), 5)

    def test_get_blowdown_history_limit(self):
        for i in range(10):
            record = BlowdownRecord(
                furnace_id="BF1",
                reason="planned_maintenance",
                start_time=f"2024-01-0{i+1}T00:00:00Z",
                status="completed"
            )
            self.storage.save_blowdown(record)
        history = self.storage.get_blowdown_history("BF1", limit=3)
        self.assertEqual(len(history), 3)

    def test_get_blowdown_history_empty(self):
        history = self.storage.get_blowdown_history("BF99")
        self.assertEqual(history, [])

    def test_get_blowdown_history_order(self):
        times = ["2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z", "2024-01-03T00:00:00Z"]
        for t in times:
            record = BlowdownRecord(
                furnace_id="BF1",
                reason="planned_maintenance",
                start_time=t,
                status="completed"
            )
            self.storage.save_blowdown(record)
        history = self.storage.get_blowdown_history("BF1", limit=10)
        self.assertEqual(history[0]["start_time"], times[2])
        self.assertEqual(history[-1]["start_time"], times[0])

    def test_update_blowdown_partial_fields(self):
        record = BlowdownRecord(
            furnace_id="BF1",
            reason="planned_maintenance",
            start_time="2024-01-01T00:00:00Z",
            notes="初始备注"
        )
        self.storage.save_blowdown(record)
        updates = {"notes": "更新后的备注"}
        result = self.storage.update_blowdown("BF1", updates)
        self.assertTrue(result)
        active = self.storage.get_active_blowdown("BF1")
        self.assertEqual(active["notes"], "更新后的备注")


class TestBlowonHistoryCRUD(unittest.TestCase):
    def setUp(self):
        self.storage = SQLiteStorage(":memory:")

    def tearDown(self):
        self.storage.close()

    def test_save_blowon_history_success(self):
        record = BlowonHistoryRecord(
            furnace_id="BF1",
            blowdown_duration_minutes=60,
            blowon_start_time="2024-01-01T00:00:00Z",
            actual_recovery_minutes=120,
            planned_recovery_minutes=100,
            planned_coke_addition_pct=5.0,
            actual_coke_effect_temp=1480.0,
            success=True,
            notes="测试复风"
        )
        result = self.storage.save_blowon_history(record)
        self.assertTrue(result)
        history = self.storage.get_blowon_history("BF1")
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["furnace_id"], "BF1")
        self.assertTrue(history[0]["success"])

    def test_save_blowon_history_with_success_false(self):
        record = BlowonHistoryRecord(
            furnace_id="BF1",
            blowdown_duration_minutes=60,
            blowon_start_time="2024-01-01T00:00:00Z",
            success=False
        )
        result = self.storage.save_blowon_history(record)
        self.assertTrue(result)
        history = self.storage.get_blowon_history("BF1")
        self.assertFalse(history[0]["success"])

    def test_save_blowon_history_success_none(self):
        record = BlowonHistoryRecord(
            furnace_id="BF1",
            blowdown_duration_minutes=60,
            blowon_start_time="2024-01-01T00:00:00Z",
            success=None
        )
        result = self.storage.save_blowon_history(record)
        self.assertTrue(result)
        history = self.storage.get_blowon_history("BF1")
        self.assertIsNone(history[0]["success"])

    def test_get_blowon_history_sorted(self):
        times = ["2024-01-01T00:00:00Z", "2024-01-02T00:00:00Z", "2024-01-03T00:00:00Z"]
        for t in times:
            record = BlowonHistoryRecord(
                furnace_id="BF1",
                blowdown_duration_minutes=60,
                blowon_start_time=t,
                success=True
            )
            self.storage.save_blowon_history(record)
        history = self.storage.get_blowon_history("BF1", limit=10)
        self.assertEqual(history[0]["blowon_start_time"], times[2])
        self.assertEqual(history[-1]["blowon_start_time"], times[0])

    def test_get_blowon_history_limit(self):
        for i in range(10):
            record = BlowonHistoryRecord(
                furnace_id="BF1",
                blowdown_duration_minutes=60,
                blowon_start_time=f"2024-01-0{i+1}T00:00:00Z",
                success=True
            )
            self.storage.save_blowon_history(record)
        history = self.storage.get_blowon_history("BF1", limit=3)
        self.assertEqual(len(history), 3)

    def test_get_blowon_history_empty(self):
        history = self.storage.get_blowon_history("BF99")
        self.assertEqual(history, [])

    def test_get_blowon_history_default_limit(self):
        for i in range(10):
            record = BlowonHistoryRecord(
                furnace_id="BF1",
                blowdown_duration_minutes=60,
                blowon_start_time=f"2024-01-0{i+1}T00:00:00Z",
                success=True
            )
            self.storage.save_blowon_history(record)
        history = self.storage.get_blowon_history("BF1")
        self.assertEqual(len(history), 5)

    def test_blowon_history_all_fields(self):
        record = BlowonHistoryRecord(
            furnace_id="BF1",
            blowdown_duration_minutes=120,
            blowon_start_time="2024-01-01T00:00:00Z",
            blowon_end_time="2024-01-01T02:00:00Z",
            actual_recovery_minutes=150,
            planned_recovery_minutes=120,
            planned_coke_addition_pct=6.5,
            actual_coke_effect_temp=1490.5,
            success=True,
            notes="完整字段测试"
        )
        self.storage.save_blowon_history(record)
        history = self.storage.get_blowon_history("BF1")
        self.assertEqual(history[0]["blowdown_duration_minutes"], 120)
        self.assertEqual(history[0]["actual_recovery_minutes"], 150)
        self.assertEqual(history[0]["planned_coke_addition_pct"], 6.5)
        self.assertEqual(history[0]["actual_coke_effect_temp"], 1490.5)
        self.assertEqual(history[0]["notes"], "完整字段测试")


class TestExceptionAndBoundary(unittest.TestCase):
    def setUp(self):
        self.storage = SQLiteStorage(":memory:")

    def tearDown(self):
        self.storage.close()

    def test_empty_furnace_id(self):
        record = BlowdownRecord(
            furnace_id="",
            reason="planned_maintenance",
            start_time="2024-01-01T00:00:00Z"
        )
        result = self.storage.save_blowdown(record)
        self.assertTrue(result)
        active = self.storage.get_active_blowdown("")
        self.assertIsNotNone(active)

    def test_invalid_data_handling(self):
        with patch.object(self.storage, '_get_conn') as mock_get_conn:
            mock_conn = MagicMock()
            mock_cursor = MagicMock()
            mock_cursor.execute.side_effect = sqlite3.Error("DB Error")
            mock_conn.cursor.return_value = mock_cursor
            mock_get_conn.return_value = mock_conn
            record = BlowdownRecord(
                furnace_id="BF1",
                reason="planned_maintenance",
                start_time="2024-01-01T00:00:00Z"
            )
            result = self.storage.save_blowdown(record)
            self.assertFalse(result)

    def test_close_database(self):
        storage = SQLiteStorage(":memory:")
        conn = storage._get_conn()
        storage.close()
        self.assertFalse(hasattr(storage._local, 'conn') and storage._local.conn is not None)

    def test_close_twice(self):
        storage = SQLiteStorage(":memory:")
        storage._get_conn()
        storage.close()
        try:
            storage.close()
        except Exception as e:
            self.fail(f"close() raised exception unexpectedly: {e}")

    def test_get_active_nonexistent_furnace(self):
        result = self.storage.get_active_blowdown("NONEXISTENT")
        self.assertIsNone(result)

    def test_update_with_empty_updates(self):
        record = BlowdownRecord(
            furnace_id="BF1",
            reason="planned_maintenance",
            start_time="2024-01-01T00:00:00Z"
        )
        self.storage.save_blowdown(record)
        result = self.storage.update_blowdown("BF1", {})
        self.assertFalse(result)

    def test_save_blowdown_exception_handling(self):
        with patch.object(self.storage, '_lock'):
            with patch.object(self.storage, '_get_conn') as mock_get_conn:
                mock_get_conn.side_effect = Exception("Connection error")
                record = BlowdownRecord(
                    furnace_id="BF1",
                    reason="planned_maintenance",
                    start_time="2024-01-01T00:00:00Z"
                )
                result = self.storage.save_blowdown(record)
                self.assertFalse(result)

    def test_get_blowdown_history_exception(self):
        with patch.object(self.storage, '_get_conn') as mock_get_conn:
            mock_get_conn.side_effect = Exception("Connection error")
            result = self.storage.get_blowdown_history("BF1")
            self.assertEqual(result, [])

    def test_get_blowon_history_exception(self):
        with patch.object(self.storage, '_get_conn') as mock_get_conn:
            mock_get_conn.side_effect = Exception("Connection error")
            result = self.storage.get_blowon_history("BF1")
            self.assertEqual(result, [])

    def test_file_based_database(self):
        with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as f:
            db_path = f.name
        try:
            storage = SQLiteStorage(db_path)
            record = BlowdownRecord(
                furnace_id="BF1",
                reason="planned_maintenance",
                start_time="2024-01-01T00:00:00Z"
            )
            storage.save_blowdown(record)
            storage.close()
            storage2 = SQLiteStorage(db_path)
            history = storage2.get_blowdown_history("BF1")
            self.assertEqual(len(history), 1)
            storage2.close()
        finally:
            if os.path.exists(db_path):
                os.unlink(db_path)

    def test_init_db_exception_handling(self):
        with tempfile.NamedTemporaryFile(suffix='.db', delete=False) as f:
            db_path = f.name
        try:
            with patch('sqlite3.connect') as mock_connect:
                mock_connect.side_effect = sqlite3.Error("Cannot open")
                try:
                    storage = SQLiteStorage(db_path)
                except Exception:
                    self.fail("init_db should not propagate exceptions")
        finally:
            if os.path.exists(db_path):
                os.unlink(db_path)


class TestBlowdownManagerIntegration(unittest.TestCase):
    def setUp(self):
        self.manager = BlowdownManager.__new__(BlowdownManager)
        self.manager.redis_client = None
        self.manager.storage = SQLiteStorage(":memory:")

    def tearDown(self):
        try:
            self.manager.storage.close()
        except Exception:
            pass

    def test_manager_uses_sqlite_without_redis(self):
        self.assertIsNone(self.manager.redis_client)
        self.assertIsInstance(self.manager.storage, SQLiteStorage)

    def test_start_blowdown_sqlite(self):
        result = self.manager.start_blowdown("BF1", "planned_maintenance", 1450.0, "测试")
        self.assertEqual(result["status"], "success")
        active = self.manager.storage.get_active_blowdown("BF1")
        self.assertIsNotNone(active)
        self.assertEqual(active["reason"], "planned_maintenance")

    def test_end_blowdown_sqlite(self):
        self.manager.start_blowdown("BF1", "planned_maintenance", 1450.0)
        result = self.manager.end_blowdown("BF1", "结束备注")
        self.assertEqual(result["status"], "success")
        self.assertIn("blowon_plan", result)
        active = self.manager.storage.get_active_blowdown("BF1")
        self.assertIsNone(active)
        history = self.manager.storage.get_blowdown_history("BF1")
        self.assertEqual(history[0]["status"], "completed")

    def test_full_blowdown_blowon_flow(self):
        start_result = self.manager.start_blowdown("BF1", "equipment_failure", 1420.0, "故障休风")
        self.assertEqual(start_result["status"], "success")
        end_result = self.manager.end_blowdown("BF1")
        self.assertEqual(end_result["status"], "success")
        self.assertIn("blowon_plan", end_result)
        self.assertIn("steps", end_result["blowon_plan"])
        blowon_result = self.manager.record_blowon_result(
            furnace_id="BF1",
            blowon_start_time=end_result["blowon_plan"].get("adaptive_adjustment", {}).get("notes", "") or datetime.utcnow().isoformat() + "Z",
            actual_recovery_minutes=120,
            planned_recovery_minutes=100,
            planned_coke_addition_pct=end_result["blowon_plan"]["coke_addition_pct"],
            actual_coke_effect_temp=1480.0,
            success=True,
            notes="复风成功"
        )
        self.assertEqual(blowon_result["status"], "success")
        blowon_history = self.manager.storage.get_blowon_history("BF1")
        self.assertEqual(len(blowon_history), 1)
        self.assertTrue(blowon_history[0]["success"])

    def test_get_blowdown_history_sqlite(self):
        for i in range(3):
            self.manager.start_blowdown(f"BF{i+1}", "planned_maintenance")
            self.manager.end_blowdown(f"BF{i+1}")
        history = self.manager.get_blowdown_history("BF1", limit=10)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["status"], "completed")

    def test_offline_mode_adaptive_calculation(self):
        for i in range(3):
            self.manager.start_blowdown("BF1", "planned_maintenance")
            self.manager.end_blowdown("BF1")
            self.manager.record_blowon_result(
                furnace_id="BF1",
                blowon_start_time=datetime.utcnow().isoformat() + "Z",
                actual_recovery_minutes=120 + i * 10,
                planned_recovery_minutes=100,
                planned_coke_addition_pct=5.0,
                actual_coke_effect_temp=1480.0,
                success=True
            )
        adaptive = self.manager._calculate_adaptive_factors("BF1", 60)
        self.assertIn("coke_multiplier", adaptive)
        self.assertIn("rate_multiplier", adaptive)
        self.assertGreater(adaptive["history_count"], 0)

    def test_offline_mode_no_active(self):
        result = self.manager.end_blowdown("BF99")
        self.assertEqual(result["status"], "error")

    def test_offline_duplicate_start(self):
        self.manager.start_blowdown("BF1", "planned_maintenance")
        result = self.manager.start_blowdown("BF1", "equipment_failure")
        self.assertEqual(result["status"], "error")

    def test_invalid_furnace_id(self):
        result = self.manager.start_blowdown("INVALID", "planned_maintenance")
        self.assertEqual(result["status"], "error")

    def test_data_serialization_roundtrip(self):
        record = BlowdownRecord(
            furnace_id="BF1",
            reason="planned_maintenance",
            start_time="2024-01-01T00:00:00Z",
            current_temp_at_stop=1450.5,
            notes="序列化测试"
        )
        self.manager.storage.save_blowdown(record)
        data = self.manager.storage.get_active_blowdown("BF1")
        self.assertIsNotNone(data)
        self.assertEqual(data["furnace_id"], "BF1")
        self.assertEqual(data["current_temp_at_stop"], 1450.5)
        self.assertEqual(data["notes"], "序列化测试")
        restored = self.manager._dict_to_record(data)
        self.assertEqual(restored.furnace_id, record.furnace_id)
        self.assertEqual(restored.reason, record.reason)
        self.assertEqual(restored.current_temp_at_stop, record.current_temp_at_stop)


if __name__ == "__main__":
    unittest.main()
