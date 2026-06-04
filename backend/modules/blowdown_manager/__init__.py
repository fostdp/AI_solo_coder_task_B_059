import json
import redis
import numpy as np
import os
from typing import Dict, List, Optional
from datetime import datetime
from dataclasses import dataclass, field, asdict
import sys
sys.path.insert(0, '..')
from config.settings import FURNACES
from .storage import SQLiteStorage


@dataclass
class BlowdownRecord:
    furnace_id: str
    reason: str
    start_time: str
    end_time: Optional[str] = None
    duration_minutes: Optional[int] = None
    status: str = "active"
    current_temp_at_stop: Optional[float] = None
    notes: str = ""


@dataclass
class BlowonStep:
    step_number: int
    title: str
    description: str
    action: str
    target_value: Optional[str] = None
    duration_minutes: Optional[int] = None
    completed: bool = False
    completed_at: Optional[str] = None


@dataclass
class BlowonHistoryRecord:
    furnace_id: str
    blowdown_duration_minutes: int
    blowon_start_time: str
    blowon_end_time: Optional[str] = None
    actual_recovery_minutes: Optional[int] = None
    planned_recovery_minutes: Optional[int] = None
    planned_coke_addition_pct: Optional[float] = None
    actual_coke_effect_temp: Optional[float] = None
    success: Optional[bool] = None
    notes: str = ""


BLOWDOWN_REASONS = {
    "planned_maintenance": "计划检修",
    "equipment_failure": "设备故障",
    "furnace_abnormal": "炉况异常",
    "raw_material_shortage": "原料短缺",
    "power_outage": "停电",
    "other": "其他"
}


class BlowdownManager:
    REDIS_KEY_PREFIX = "bf:blowdown:"
    REDIS_ACTIVE_KEY = "bf:blowdown:active"
    REDIS_BLOWON_HISTORY_KEY = "bf:blowon:history:"
    REDIS_BLOWON_ADAPTIVE_KEY = "bf:blowon:adaptive:"

    MIN_COKE_PCT = 1.0
    MAX_COKE_PCT = 15.0
    MAX_ADJUSTMENT_PCT = 0.20
    LOOKBACK_HISTORY_COUNT = 5

    def __init__(self, redis_host: str = "localhost", redis_port: int = 6379, db_path: str = None):
        self.redis_client = None
        try:
            client = redis.Redis(
                host=redis_host, port=redis_port, db=0, decode_responses=True,
                socket_connect_timeout=1, socket_timeout=1
            )
            client.ping()
            self.redis_client = client
        except Exception:
            self.redis_client = None
        
        if db_path is None:
            db_path = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "data",
                "blowdown.db"
            )
        self.storage = SQLiteStorage(db_path)
        self._running = False

    def _record_to_dict(self, record: BlowdownRecord) -> Dict:
        return asdict(record)

    def _dict_to_record(self, data: Dict) -> BlowdownRecord:
        return BlowdownRecord(
            furnace_id=data.get("furnace_id", ""),
            reason=data.get("reason", ""),
            start_time=data.get("start_time", ""),
            end_time=data.get("end_time"),
            duration_minutes=data.get("duration_minutes"),
            status=data.get("status", "active"),
            current_temp_at_stop=data.get("current_temp_at_stop"),
            notes=data.get("notes", "")
        )

    def _get_blowon_history(self, furnace_id: str, limit: int = 5) -> List[Dict]:
        if self.redis_client is not None:
            try:
                pattern = f"{self.REDIS_BLOWON_HISTORY_KEY}{furnace_id}:*"
                keys = self.redis_client.keys(pattern)
                records = []
                for key in sorted(keys, reverse=True)[:limit]:
                    data = self.redis_client.get(key)
                    if data:
                        records.append(json.loads(data))
                return records
            except Exception:
                return []
        try:
            return self.storage.get_blowon_history(furnace_id, limit)
        except Exception:
            return []

    def _calculate_adaptive_factors(
        self, furnace_id: str, blowdown_duration_minutes: int
    ) -> Dict:
        history = self._get_blowon_history(furnace_id, self.LOOKBACK_HISTORY_COUNT)
        if not history:
            return {
                "coke_multiplier": 1.0,
                "rate_multiplier": 1.0,
                "history_count": 0,
                "avg_recovery_ratio": 1.0,
                "notes": "无历史复风数据，使用默认参数"
            }

        duration_ranges = [30, 120, 480]
        similar_records = []
        for rec in history:
            rec_duration = rec.get("blowdown_duration_minutes", 0)
            for dr in duration_ranges:
                if blowdown_duration_minutes <= dr and rec_duration <= dr:
                    similar_records.append(rec)
                    break

        if not similar_records:
            similar_records = history

        recovery_ratios = []
        coke_effects = []
        for rec in similar_records:
            actual = rec.get("actual_recovery_minutes")
            planned = rec.get("planned_recovery_minutes")
            if actual and planned and planned > 0:
                ratio = actual / planned
                recovery_ratios.append(ratio)
            coke_temp = rec.get("actual_coke_effect_temp")
            planned_coke = rec.get("planned_coke_addition_pct")
            if coke_temp and planned_coke:
                base_temp = 1450
                if coke_temp > base_temp + 50:
                    coke_effects.append(1.1)
                elif coke_temp > base_temp:
                    coke_effects.append(1.0)
                elif coke_temp > base_temp - 50:
                    coke_effects.append(0.9)
                else:
                    coke_effects.append(0.8)

        avg_ratio = float(np.mean(recovery_ratios)) if recovery_ratios else 1.0
        avg_coke_effect = float(np.mean(coke_effects)) if coke_effects else 1.0

        rate_multiplier = max(0.7, min(1.3, avg_ratio))
        if avg_ratio > 1.1:
            coke_multiplier = min(1.2, 1.0 + (avg_ratio - 1.0) * 0.5)
        elif avg_ratio < 0.9:
            coke_multiplier = max(0.8, 1.0 - (0.9 - avg_ratio) * 0.3)
        else:
            coke_multiplier = 1.0

        coke_multiplier = coke_multiplier * avg_coke_effect
        coke_multiplier = max(1 - self.MAX_ADJUSTMENT_PCT, min(1 + self.MAX_ADJUSTMENT_PCT, coke_multiplier))

        notes_parts = []
        if avg_ratio > 1.1:
            notes_parts.append(f"历史复风偏慢(平均{avg_ratio:.0%})，提高加焦量")
        elif avg_ratio < 0.9:
            notes_parts.append(f"历史复风偏快(平均{avg_ratio:.0%})，降低加焦量")
        if avg_coke_effect < 0.95:
            notes_parts.append("历史焦炭热效应偏低")
        if not notes_parts:
            notes_parts.append("历史复风表现良好")

        return {
            "coke_multiplier": round(coke_multiplier, 3),
            "rate_multiplier": round(rate_multiplier, 3),
            "history_count": len(similar_records),
            "avg_recovery_ratio": round(avg_ratio, 3),
            "avg_coke_effect": round(avg_coke_effect, 3),
            "notes": "；".join(notes_parts)
        }

    def record_blowon_result(
        self,
        furnace_id: str,
        blowon_start_time: str,
        actual_recovery_minutes: int,
        planned_recovery_minutes: int,
        planned_coke_addition_pct: float,
        actual_coke_effect_temp: Optional[float] = None,
        success: bool = True,
        notes: str = ""
    ) -> Dict:
        try:
            blowdown_duration = 0
            active = self.get_active_blowdown(furnace_id)
            if active:
                blowdown_duration = active.get("duration_minutes", 0)

            history_record = BlowonHistoryRecord(
                furnace_id=furnace_id,
                blowdown_duration_minutes=blowdown_duration,
                blowon_start_time=blowon_start_time,
                blowon_end_time=datetime.utcnow().isoformat() + "Z",
                actual_recovery_minutes=actual_recovery_minutes,
                planned_recovery_minutes=planned_recovery_minutes,
                planned_coke_addition_pct=planned_coke_addition_pct,
                actual_coke_effect_temp=actual_coke_effect_temp,
                success=success,
                notes=notes
            )

            if self.redis_client is not None:
                key = f"{self.REDIS_BLOWON_HISTORY_KEY}{furnace_id}:{blowon_start_time}"
                self.redis_client.setex(key, 86400 * 90, json.dumps(asdict(history_record)))
            else:
                self.storage.save_blowon_history(history_record)

            return {
                "status": "success",
                "furnace_id": furnace_id,
                "message": "复风效果已记录，将用于后续复风参数自适应调整",
                "record": asdict(history_record)
            }
        except Exception as e:
            return {"status": "error", "message": str(e)}

    def start_blowdown(
        self,
        furnace_id: str,
        reason: str,
        current_temp: Optional[float] = None,
        notes: str = ""
    ) -> Dict:
        if furnace_id not in FURNACES:
            return {"status": "error", "message": f"高炉 {furnace_id} 不存在"}

        active = self.get_active_blowdown(furnace_id)
        if active:
            return {"status": "error", "message": f"高炉 {furnace_id} 已有进行中的休风记录"}

        record = BlowdownRecord(
            furnace_id=furnace_id,
            reason=reason,
            start_time=datetime.utcnow().isoformat() + "Z",
            status="active",
            current_temp_at_stop=current_temp,
            notes=notes
        )

        try:
            if self.redis_client is not None:
                key = f"{self.REDIS_KEY_PREFIX}{furnace_id}:{record.start_time}"
                self.redis_client.setex(
                    key, 86400 * 30,
                    json.dumps(self._record_to_dict(record))
                )
                self.redis_client.set(
                    f"{self.REDIS_ACTIVE_KEY}:{furnace_id}",
                    json.dumps(self._record_to_dict(record))
                )
            else:
                self.storage.save_blowdown(record)

            return {
                "status": "success",
                "furnace_id": furnace_id,
                "reason": BLOWDOWN_REASONS.get(reason, reason),
                "start_time": record.start_time,
                "current_temp": current_temp,
                "message": f"高炉 {furnace_id} 休风操作已记录"
            }
        except Exception as e:
            return {"status": "error", "message": str(e)}

    def end_blowdown(self, furnace_id: str, notes: str = "") -> Dict:
        active = self.get_active_blowdown(furnace_id)
        if not active:
            return {"status": "error", "message": f"高炉 {furnace_id} 没有进行中的休风记录"}

        end_time = datetime.utcnow().isoformat() + "Z"
        try:
            start_dt = datetime.fromisoformat(active["start_time"].replace("Z", ""))
            duration = int((datetime.utcnow() - start_dt).total_seconds() / 60)
        except (ValueError, TypeError):
            duration = 0

        updates = {
            "end_time": end_time,
            "duration_minutes": duration,
            "status": "completed"
        }
        if notes:
            updates["notes"] = notes

        try:
            if self.redis_client is not None:
                self.redis_client.delete(f"{self.REDIS_ACTIVE_KEY}:{furnace_id}")
                key = f"{self.REDIS_KEY_PREFIX}{furnace_id}:{active['start_time']}"
                self.redis_client.setex(key, 86400 * 30, json.dumps(active))
            else:
                self.storage.update_blowdown(furnace_id, updates)

            blowon_plan = self.calculate_blowon_plan(
                furnace_id, duration, active.get("current_temp_at_stop")
            )

            return {
                "status": "success",
                "furnace_id": furnace_id,
                "end_time": end_time,
                "duration_minutes": duration,
                "blowon_plan": blowon_plan,
                "message": f"高炉 {furnace_id} 休风结束，已生成复风计划"
            }
        except Exception as e:
            return {"status": "error", "message": str(e)}

    def get_active_blowdown(self, furnace_id: str) -> Optional[Dict]:
        if self.redis_client is not None:
            try:
                data = self.redis_client.get(f"{self.REDIS_ACTIVE_KEY}:{furnace_id}")
                if data:
                    return json.loads(data)
                return None
            except Exception:
                return None
        try:
            return self.storage.get_active_blowdown(furnace_id)
        except Exception:
            return None

    def get_blowdown_history(self, furnace_id: str, limit: int = 20) -> List[Dict]:
        if self.redis_client is not None:
            try:
                pattern = f"{self.REDIS_KEY_PREFIX}{furnace_id}:*"
                keys = self.redis_client.keys(pattern)
                records = []
                for key in keys[-limit:]:
                    data = self.redis_client.get(key)
                    if data:
                        records.append(json.loads(data))
                records.sort(key=lambda x: x.get("start_time", ""), reverse=True)
                return records[:limit]
            except Exception:
                return []
        try:
            return self.storage.get_blowdown_history(furnace_id, limit)
        except Exception:
            return []

    def calculate_blowon_plan(
        self,
        furnace_id: str,
        blowdown_duration_minutes: int,
        current_temp: Optional[float] = None
    ) -> Dict:
        steps = []
        total_time = 0

        adaptive = self._calculate_adaptive_factors(furnace_id, blowdown_duration_minutes)
        coke_multiplier = adaptive["coke_multiplier"]
        rate_multiplier = adaptive["rate_multiplier"]

        if blowdown_duration_minutes <= 30:
            base_wind_rate = "3-5%"
            base_coke_pct = 2
            phases = [
                ("初始送风", "以正常风量的30%开始送风", "30%", 15),
                ("逐步提风", f"每10分钟增加{base_wind_rate}风量", "30%→60%", 30),
                ("接近正常", "继续提风至正常风量的80%", "60%→80%", 20),
                ("恢复正常", "恢复至正常风量，调整喷煤", "80%→100%", 25),
            ]
        elif blowdown_duration_minutes <= 120:
            base_wind_rate = "2-3%"
            base_coke_pct = 3
            phases = [
                ("初始送风", "以正常风量的20%开始送风", "20%", 20),
                ("观察期", "观察炉况，确认风口活跃", "20%→30%", 20),
                ("逐步提风", f"每15分钟增加{base_wind_rate}风量", "30%→60%", 45),
                ("接近正常", "继续提风至正常风量的80%", "60%→80%", 30),
                ("恢复正常", "恢复至正常风量，增加喷煤", "80%→100%", 30),
            ]
        elif blowdown_duration_minutes <= 480:
            base_wind_rate = "1-2%"
            base_coke_pct = 5
            phases = [
                ("初始送风", "以正常风量的15%开始送风，注意风口状态", "15%", 30),
                ("观察期", "观察炉况，确认料柱透气性", "15%→25%", 30),
                ("缓慢提风", f"每20分钟增加{base_wind_rate}风量", "25%→50%", 60),
                ("中等提风", "每15分钟增加2-3%风量", "50%→75%", 40),
                ("接近正常", "继续提风至正常风量的85%", "75%→85%", 30),
                ("恢复正常", "恢复至正常风量，加大喷煤补偿", "85%→100%", 35),
            ]
        else:
            base_wind_rate = "1%"
            base_coke_pct = 8
            phases = [
                ("初始送风", "以正常风量的10%开始送风，专人监控风口", "10%", 40),
                ("观察期", "长时间休风后仔细观察炉况", "10%→20%", 40),
                ("极慢提风", f"每30分钟增加{base_wind_rate}风量", "20%→40%", 90),
                ("缓慢提风", "每20分钟增加1-2%风量", "40%→60%", 60),
                ("中等提风", "每15分钟增加2-3%风量", "60%→80%", 40),
                ("接近正常", "继续提风至正常风量的90%", "80%→90%", 30),
                ("恢复正常", "恢复至正常风量，加大喷煤补偿热损失", "90%→100%", 30),
            ]

        coke_addition_pct = base_coke_pct * coke_multiplier
        coke_addition_pct = max(self.MIN_COKE_PCT, min(self.MAX_COKE_PCT, coke_addition_pct))

        wind_recovery_rate = base_wind_rate
        if rate_multiplier > 1.1:
            parts = base_wind_rate.replace('%', '').split('-')
            rate_low = int(parts[0])
            rate_high = int(parts[-1])
            wind_recovery_rate = f"{max(1, rate_low - 1)}-{max(1, rate_high - 1)}%"
        elif rate_multiplier < 0.9:
            parts = base_wind_rate.replace('%', '').split('-')
            rate_low = int(parts[0])
            rate_high = int(parts[-1])
            wind_recovery_rate = f"{rate_low + 1}-{rate_high + 1}%"

        for i, (title, desc, target, duration) in enumerate(phases):
            adj_duration = int(duration / rate_multiplier)
            total_time += adj_duration
            steps.append(asdict(BlowonStep(
                step_number=i + 1,
                title=title,
                description=desc,
                action=f"调整风量至{target}",
                target_value=target,
                duration_minutes=adj_duration,
                completed=False
            )))

        temp_adjustment = ""
        if current_temp is not None:
            if current_temp < 1400:
                temp_adjustment = "铁水温度偏低，建议额外加焦2-3%，风量恢复速率减慢"
                coke_addition_pct += 2
            elif current_temp < 1450:
                temp_adjustment = "铁水温度略低，复风初期注意热制度调整"

        return {
            "furnace_id": furnace_id,
            "blowdown_duration_minutes": blowdown_duration_minutes,
            "severity": "short" if blowdown_duration_minutes <= 30 else
                       "medium" if blowdown_duration_minutes <= 120 else
                       "long" if blowdown_duration_minutes <= 480 else "extended",
            "coke_addition_pct": round(coke_addition_pct, 1),
            "coke_addition_tons": round(coke_addition_pct * 0.5, 1),
            "wind_recovery_rate": wind_recovery_rate,
            "estimated_total_minutes": total_time,
            "temp_adjustment": temp_adjustment,
            "adaptive_adjustment": adaptive,
            "steps": steps,
            "safety_reminders": [
                "复风前确认所有风口畅通",
                "送风后密切监控炉身温度和压力",
                "如出现悬料迹象，立即减风处理",
                "出铁前确认铁口通畅"
            ]
        }

    def update_step_status(
        self, furnace_id: str, step_number: int, completed: bool
    ) -> Dict:
        return {
            "status": "success",
            "furnace_id": furnace_id,
            "step_number": step_number,
            "completed": completed,
            "completed_at": datetime.utcnow().isoformat() + "Z" if completed else None,
            "message": f"步骤 {step_number} 已标记为{'完成' if completed else '未完成'}"
        }

    def start(self):
        self._running = True
        print("[BlowdownManager] Started")

    def stop(self):
        self._running = False
        try:
            if self.redis_client is not None:
                self.redis_client.close()
        except Exception:
            pass
        try:
            self.storage.close()
        except Exception:
            pass
        print("[BlowdownManager] Stopped")
