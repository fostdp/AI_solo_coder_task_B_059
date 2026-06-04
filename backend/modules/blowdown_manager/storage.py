import sqlite3
import threading
import os
from typing import Dict, List, Optional
from datetime import datetime
from dataclasses import asdict


class SQLiteStorage:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._local = threading.local()
        self._lock = threading.Lock()
        self.init_db()

    def _get_conn(self) -> sqlite3.Connection:
        if not hasattr(self._local, 'conn') or self._local.conn is None:
            if self.db_path != ":memory:":
                os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
            conn = sqlite3.connect(self.db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            self._local.conn = conn
        return self._local.conn

    def init_db(self):
        try:
            with self._lock:
                conn = self._get_conn()
                cursor = conn.cursor()
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS blowdown_records (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        furnace_id TEXT NOT NULL,
                        reason TEXT NOT NULL,
                        start_time TEXT NOT NULL,
                        end_time TEXT,
                        duration_minutes INTEGER,
                        status TEXT NOT NULL DEFAULT 'active',
                        current_temp_at_stop REAL,
                        notes TEXT DEFAULT '',
                        created_at TEXT NOT NULL
                    )
                ''')
                cursor.execute('''
                    CREATE INDEX IF NOT EXISTS idx_blowdown_furnace 
                    ON blowdown_records(furnace_id)
                ''')
                cursor.execute('''
                    CREATE INDEX IF NOT EXISTS idx_blowdown_furnace_status 
                    ON blowdown_records(furnace_id, status)
                ''')
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS blowon_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        furnace_id TEXT NOT NULL,
                        blowdown_duration_minutes INTEGER,
                        blowon_start_time TEXT NOT NULL,
                        blowon_end_time TEXT,
                        actual_recovery_minutes INTEGER,
                        planned_recovery_minutes INTEGER,
                        planned_coke_addition_pct REAL,
                        actual_coke_effect_temp REAL,
                        success INTEGER,
                        notes TEXT DEFAULT '',
                        created_at TEXT NOT NULL
                    )
                ''')
                cursor.execute('''
                    CREATE INDEX IF NOT EXISTS idx_blowon_furnace 
                    ON blowon_history(furnace_id)
                ''')
                cursor.execute('''
                    CREATE INDEX IF NOT EXISTS idx_blowon_furnace_time 
                    ON blowon_history(furnace_id, blowon_start_time DESC)
                ''')
                conn.commit()
        except Exception:
            pass

    def save_blowdown(self, record) -> bool:
        try:
            with self._lock:
                conn = self._get_conn()
                cursor = conn.cursor()
                now = datetime.utcnow().isoformat() + "Z"
                cursor.execute('''
                    INSERT INTO blowdown_records (
                        furnace_id, reason, start_time, end_time, duration_minutes,
                        status, current_temp_at_stop, notes, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    record.furnace_id,
                    record.reason,
                    record.start_time,
                    record.end_time,
                    record.duration_minutes,
                    record.status,
                    record.current_temp_at_stop,
                    record.notes,
                    now
                ))
                conn.commit()
                return True
        except Exception:
            return False

    def update_blowdown(self, furnace_id: str, updates: Dict) -> bool:
        try:
            if not updates:
                return False
            with self._lock:
                conn = self._get_conn()
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT id FROM blowdown_records
                    WHERE furnace_id = ? AND status = 'active'
                    ORDER BY id DESC LIMIT 1
                ''', (furnace_id,))
                row = cursor.fetchone()
                if not row:
                    return False
                record_id = row['id']
                set_clause = ", ".join([f"{k} = ?" for k in updates.keys()])
                values = list(updates.values())
                values.append(record_id)
                cursor.execute(f'''
                    UPDATE blowdown_records 
                    SET {set_clause}
                    WHERE id = ?
                ''', values)
                conn.commit()
                return cursor.rowcount > 0
        except Exception:
            return False

    def get_active_blowdown(self, furnace_id: str) -> Optional[Dict]:
        try:
            with self._lock:
                conn = self._get_conn()
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT furnace_id, reason, start_time, end_time, duration_minutes,
                           status, current_temp_at_stop, notes
                    FROM blowdown_records
                    WHERE furnace_id = ? AND status = 'active'
                    ORDER BY id DESC LIMIT 1
                ''', (furnace_id,))
                row = cursor.fetchone()
                if row:
                    return dict(row)
                return None
        except Exception:
            return None

    def get_blowdown_history(self, furnace_id: str, limit: int = 20) -> List[Dict]:
        try:
            with self._lock:
                conn = self._get_conn()
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT furnace_id, reason, start_time, end_time, duration_minutes,
                           status, current_temp_at_stop, notes
                    FROM blowdown_records
                    WHERE furnace_id = ?
                    ORDER BY id DESC LIMIT ?
                ''', (furnace_id, limit))
                rows = cursor.fetchall()
                return [dict(row) for row in rows]
        except Exception:
            return []

    def save_blowon_history(self, record) -> bool:
        try:
            with self._lock:
                conn = self._get_conn()
                cursor = conn.cursor()
                now = datetime.utcnow().isoformat() + "Z"
                cursor.execute('''
                    INSERT INTO blowon_history (
                        furnace_id, blowdown_duration_minutes, blowon_start_time,
                        blowon_end_time, actual_recovery_minutes, planned_recovery_minutes,
                        planned_coke_addition_pct, actual_coke_effect_temp, success,
                        notes, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (
                    record.furnace_id,
                    record.blowdown_duration_minutes,
                    record.blowon_start_time,
                    record.blowon_end_time,
                    record.actual_recovery_minutes,
                    record.planned_recovery_minutes,
                    record.planned_coke_addition_pct,
                    record.actual_coke_effect_temp,
                    1 if record.success else 0 if record.success is not None else None,
                    record.notes,
                    now
                ))
                conn.commit()
                return True
        except Exception:
            return False

    def get_blowon_history(self, furnace_id: str, limit: int = 5) -> List[Dict]:
        try:
            with self._lock:
                conn = self._get_conn()
                cursor = conn.cursor()
                cursor.execute('''
                    SELECT furnace_id, blowdown_duration_minutes, blowon_start_time,
                           blowon_end_time, actual_recovery_minutes, planned_recovery_minutes,
                           planned_coke_addition_pct, actual_coke_effect_temp,
                           CASE WHEN success IS NOT NULL THEN success = 1 ELSE NULL END as success,
                           notes
                    FROM blowon_history
                    WHERE furnace_id = ?
                    ORDER BY id DESC LIMIT ?
                ''', (furnace_id, limit))
                rows = cursor.fetchall()
                results = []
                for row in rows:
                    d = dict(row)
                    if d['success'] is not None:
                        d['success'] = bool(d['success'])
                    results.append(d)
                return results
        except Exception:
            return []

    def close(self):
        try:
            if hasattr(self._local, 'conn') and self._local.conn is not None:
                self._local.conn.close()
                self._local.conn = None
        except Exception:
            pass
