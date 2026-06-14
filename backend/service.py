from __future__ import annotations

import copy
import csv
import base64
import hashlib
import io
import json
import math
import secrets
import threading
import time
import zipfile
from pathlib import Path
from typing import Any
import xml.etree.ElementTree as ET


ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_TEMPLATE_PATH = ROOT_DIR / "files" / "作业验收用例.xlsx"
MAIN_XLSX_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_XLSX_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
AC_XLSX_NS = "http://schemas.microsoft.com/office/spreadsheetml/2009/9/ac"


STATUS_NOT_REQUESTED = "未请求"
STATUS_WAITING = "等候区排队"
STATUS_CHARGING_QUEUE = "充电区排队等待"
STATUS_CHARGING = "正在充电"
STATUS_COMPLETED = "已完成"
STATUS_CANCELLED = "已取消"

MODE_LABEL = {"F": "快充", "T": "慢充", "B": "批量"}

DEFAULT_EVENTS = [
    ("06:00", "(A,V1,T,40)"),
    ("06:05", "(A,V2,T,30)"),
    ("06:10", "(A,V3,F,100)"),
    ("06:15", "(A,V4,F,120)"),
    ("06:20", "(A,V2,O,0)"),
    ("06:25", "(A,V5,T,20)"),
    ("06:30", "(A,V6,T,20)"),
    ("06:35", "(A,V7,F,110)"),
    ("06:40", "(A,V8,T,20)"),
    ("06:45", "(A,V9,F,105)"),
    ("06:50", "(A,V10,T,10)"),
    ("06:55", "(A,V11,F,110)"),
    ("07:00", "(A,V12,F,90)"),
    ("07:05", "(A,V13,F,110)"),
    ("07:10", "(A,V14,F,95)"),
    ("07:15", "(A,V15,T,10)"),
    ("07:20", "(A,V16,F,60)"),
    ("07:25", "(A,V17,T,10)"),
    ("07:30", "(A,V18,T,7.5)"),
    ("07:35", "(A,V19,F,75)"),
    ("07:40", "(A,V20,F,95)"),
    ("07:45", "(A,V21,F,95)"),
    ("07:50", "(A,V22,F,70)"),
    ("07:55", "(A,V23,F,80)"),
    ("08:00", "(A,V24,T,5)"),
    ("08:20", "(A,V25,T,15)"),
    ("08:25", "(B,T1,O,0)"),
    ("08:30", "(A,V26,T,20)"),
    ("08:35", "(A,V27,T,25)"),
    ("08:50", "(B,F1,O,0)"),
    ("09:00", "(A,V28,F,30)"),
    ("09:10", "(A,V1,O,0)"),
    ("09:15", "(B,T1,O,1)"),
    ("09:20", "(A,V27,O,0)"),
    ("09:25", "(C,V21,O,35)"),
    ("09:30", "(A,V19,O,0)"),
    ("09:35", "(A,V28,O,0)"),
    ("09:40", "(C,V23,O,40)"),
    ("09:50", "(A,V29,T,30)"),
    ("09:55", "(C,V14,O,30)"),
    ("10:00", "(A,V30,T,10)"),
    ("10:50", "(B,F1,O,1)"),
]


def default_demo_template() -> dict[str, Any]:
    return {
        "filename": "作业验收用例.xlsx",
        "content_base64": "",
        "events": [
            {"time": clock, "event": event, "row": 3 + index * 3}
            for index, (clock, event) in enumerate(DEFAULT_EVENTS)
        ],
    }

DEFAULT_CONFIG = {
    "fast_pile_count": 2,
    "trickle_pile_count": 3,
    "waiting_area_size": 10,
    "charging_queue_len": 3,
    "fast_power": 30.0,
    "trickle_power": 10.0,
    "service_fee_unit": 0.8,
    "prices": {
        "peak": 1.0,
        "flat": 0.7,
        "valley": 0.4,
    },
    "fault_strategy": "priority",
    "dispatch_mode": "normal",
    "event_order": "advance_first",
    "time_speed": 10.0,
    "start_time": "06:00",
}

CRITICAL_CONFIG_KEYS = {
    "fast_pile_count",
    "trickle_pile_count",
    "waiting_area_size",
    "charging_queue_len",
}


class ServiceError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message = message
        self.status = status


def _round2(value: float) -> float:
    return round(float(value) + 1e-9, 2)


def parse_clock(value: str) -> float:
    parts = value.strip().split(":")
    if len(parts) < 2:
        raise ServiceError("时间格式应为 HH:MM 或 HH:MM:SS")
    hour = int(parts[0])
    minute = int(parts[1])
    second = int(parts[2]) if len(parts) > 2 else 0
    if not (0 <= hour < 24 and 0 <= minute < 60 and 0 <= second < 60):
        raise ServiceError("时间超出范围")
    return hour * 60 + minute + second / 60


def format_clock(minute_value: float, with_seconds: bool = True) -> str:
    rounded = int(round(minute_value * 60))
    minutes_total = rounded // 60
    seconds = rounded % 60
    day = minutes_total // 1440
    minute_of_day = minutes_total % 1440
    hour = minute_of_day // 60
    minute = minute_of_day % 60
    body = f"{hour:02d}:{minute:02d}:{seconds:02d}" if with_seconds else f"{hour:02d}:{minute:02d}"
    return f"第{day + 1}天 {body}" if day else body


def queue_sort_key(queue_number: str) -> tuple[str, int]:
    prefix = queue_number[:1]
    digits = "".join(ch for ch in queue_number[1:] if ch.isdigit())
    return prefix, int(digits or 0)


def default_state() -> dict[str, Any]:
    config = copy.deepcopy(DEFAULT_CONFIG)
    start_minute = parse_clock(config["start_time"])
    return {
        "config": config,
        "sim_minute": start_minute,
        "clock_running": False,
        "last_real_ts": time.time(),
        "users": {},
        "sessions": {},
        "counters": {"F": 0, "T": 0, "B": 0, "bill": 0, "request": 0, "user": 0, "batch": 0},
        "waiting": {"F": [], "T": [], "B": []},
        "priority_backlog": {"F": [], "T": []},
        "batch_backlog": {},
        "batch": {"active_id": "", "required_vehicle_count": 0, "current_vehicle_count": 0, "plan": {}, "history": []},
        "active_by_car": {},
        "requests": {},
        "bills": [],
        "piles": {},
        "demo": {"index": 0, "snapshots": [], "executed_indices": []},
        "demo_template": default_demo_template(),
    }


class ChargingService:
    def __init__(self, data_path: str | Path | None = None):
        self._save_lock = threading.RLock()
        self.data_path = Path(data_path) if data_path else None
        self.state = default_state()
        if self.data_path and self.data_path.exists():
            with self.data_path.open("r", encoding="utf-8") as f:
                loaded = json.load(f)
            self.state.update(loaded)
        self._ensure_shape()
        self._ensure_admin()
        self._ensure_server()
        if not self.state["piles"]:
            self._build_piles()
        self._save()

    def _ensure_shape(self) -> None:
        base = default_state()
        for key, value in base.items():
            self.state.setdefault(key, value)
        for key, value in DEFAULT_CONFIG.items():
            self.state["config"].setdefault(key, copy.deepcopy(value))
        for mode in ("F", "T", "B"):
            self.state["waiting"].setdefault(mode, [])
        for mode in ("F", "T"):
            self.state["priority_backlog"].setdefault(mode, [])
        for key in ("F", "T", "B", "bill", "request", "user", "batch"):
            self.state["counters"].setdefault(key, 0)
        self.state.setdefault("demo", {"index": 0, "snapshots": []})
        self.state["demo"].setdefault("index", 0)
        self.state["demo"].setdefault("snapshots", [])
        self.state["demo"].setdefault("executed_indices", [])
        self.state.setdefault("demo_template", default_demo_template())
        self.state["demo_template"].setdefault("filename", "作业验收用例.xlsx")
        self.state["demo_template"].setdefault("content_base64", "")
        events = self.state["demo_template"].get("events")
        if not isinstance(events, list) or not events:
            self.state["demo_template"]["events"] = default_demo_template()["events"]
        self.state.setdefault("batch_backlog", {})
        self.state.setdefault("batch", {"active_id": "", "required_vehicle_count": 0, "current_vehicle_count": 0, "plan": {}, "history": []})
        self.state["batch"].setdefault("active_id", "")
        self.state["batch"].setdefault("required_vehicle_count", 0)
        self.state["batch"].setdefault("current_vehicle_count", 0)
        self.state["batch"].setdefault("plan", {})
        self.state["batch"].setdefault("history", [])

    def _save(self) -> None:
        if not self.data_path:
            return
        with self._save_lock:
            self.data_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.data_path.with_name(f"{self.data_path.stem}.{threading.get_ident()}.tmp")
            with tmp.open("w", encoding="utf-8") as f:
                json.dump(self.state, f, ensure_ascii=False, indent=2)
            tmp.replace(self.data_path)

    def _hash_password(self, password: str, salt: str | None = None) -> dict[str, str]:
        salt = salt or secrets.token_hex(16)
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
        return {"salt": salt, "hash": digest.hex()}

    def _verify_password(self, user: dict[str, Any], password: str) -> bool:
        stored = user.get("password", {})
        if not stored:
            return False
        candidate = self._hash_password(password, stored["salt"])["hash"]
        return secrets.compare_digest(candidate, stored["hash"])

    def _ensure_admin(self) -> None:
        if "admin" in self.state["users"]:
            return
        self.state["counters"]["user"] += 1
        self.state["users"]["admin"] = {
            "id": self.state["counters"]["user"],
            "username": "admin",
            "role": "admin",
            "car_id": "",
            "battery_capacity": 0.0,
            "password": self._hash_password("admin"),
        }

    def _ensure_server(self) -> None:
        if "server" in self.state["users"]:
            return
        self.state["counters"]["user"] += 1
        self.state["users"]["server"] = {
            "id": self.state["counters"]["user"],
            "username": "server",
            "role": "server",
            "car_id": "",
            "battery_capacity": 0.0,
            "password": self._hash_password("server"),
        }

    def _build_piles(self) -> None:
        self.state["piles"] = {}
        cfg = self.state["config"]
        for i in range(1, int(cfg["fast_pile_count"]) + 1):
            self.state["piles"][f"F{i}"] = self._new_pile(f"F{i}", "F")
        for i in range(1, int(cfg["trickle_pile_count"]) + 1):
            self.state["piles"][f"T{i}"] = self._new_pile(f"T{i}", "T")

    def _new_pile(self, pile_id: str, mode: str) -> dict[str, Any]:
        return {
            "id": pile_id,
            "mode": mode,
            "enabled": True,
            "fault": False,
            "queue": [],
            "stats": {
                "sessions": 0,
                "duration_minutes": 0.0,
                "kwh": 0.0,
                "charge_fee": 0.0,
                "service_fee": 0.0,
                "total_fee": 0.0,
            },
        }

    def _sync_clock(self) -> None:
        if not self.state.get("clock_running"):
            self.state["last_real_ts"] = time.time()
            return
        now = time.time()
        elapsed = max(0.0, now - float(self.state.get("last_real_ts", now)))
        if elapsed <= 0:
            return
        speed = float(self.state["config"].get("time_speed", 10.0))
        self._advance_to(float(self.state["sim_minute"]) + elapsed * speed / 60.0)
        self.state["last_real_ts"] = now

    def now_minute(self) -> float:
        return float(self.state["sim_minute"])

    def _power_for_mode(self, mode: str) -> float:
        return float(self.state["config"]["fast_power"] if mode == "F" else self.state["config"]["trickle_power"])

    def _power_for_pile(self, pile_id: str) -> float:
        return self._power_for_mode(self.state["piles"][pile_id]["mode"])

    def _price_for_minute(self, minute_value: float) -> float:
        minute = int(math.floor(minute_value)) % 1440
        prices = self.state["config"]["prices"]
        if 600 <= minute < 900 or 1080 <= minute < 1260:
            return float(prices["peak"])
        if 420 <= minute < 600 or 900 <= minute < 1080 or 1260 <= minute < 1380:
            return float(prices["flat"])
        return float(prices["valley"])

    def _next_price_boundary(self, minute_value: float) -> float:
        day = math.floor(minute_value / 1440)
        minute = minute_value - day * 1440
        boundaries = [420, 600, 900, 1080, 1260, 1380, 1440]
        for boundary in boundaries:
            if minute < boundary - 1e-9:
                return day * 1440 + boundary
        return (day + 1) * 1440 + 420

    def _tariff_for_interval(self, start: float, end: float, power: float) -> tuple[float, float, float]:
        if end <= start:
            return 0.0, 0.0, 0.0
        cursor = start
        kwh = 0.0
        charge_fee = 0.0
        service_fee = 0.0
        service_unit = float(self.state["config"]["service_fee_unit"])
        while cursor < end - 1e-9:
            segment_end = min(end, self._next_price_boundary(cursor))
            segment_minutes = segment_end - cursor
            segment_kwh = power * segment_minutes / 60.0
            kwh += segment_kwh
            charge_fee += segment_kwh * self._price_for_minute(cursor)
            service_fee += segment_kwh * service_unit
            cursor = segment_end
        return kwh, charge_fee, service_fee

    def register(self, username: str, password: str, car_id: str, battery_capacity: float, role: str = "user") -> dict[str, Any]:
        username = username.strip()
        car_id = car_id.strip()
        if not username or not password:
            raise ServiceError("用户名和密码不能为空")
        if role not in {"user", "admin", "server"}:
            raise ServiceError("角色不合法")
        needs_vehicle = role == "user"
        if needs_vehicle and not car_id:
            raise ServiceError("车辆编号不能为空")
        if username in self.state["users"]:
            raise ServiceError("用户名已存在")
        if needs_vehicle and self._user_by_car(car_id):
            raise ServiceError("车辆编号已存在")
        if needs_vehicle and float(battery_capacity) <= 0:
            raise ServiceError("车辆电池容量必须为正数")
        self.state["counters"]["user"] += 1
        user = {
            "id": self.state["counters"]["user"],
            "username": username,
            "role": role,
            "car_id": car_id,
            "battery_capacity": float(battery_capacity) if needs_vehicle else 0.0,
            "password": self._hash_password(password),
        }
        self.state["users"][username] = user
        self._save()
        return self._public_user(user)

    def ensure_demo_user(self, car_id: str) -> dict[str, Any]:
        existing_username = self._user_by_car(car_id)
        if existing_username:
            return self.state["users"][existing_username]
        username = car_id
        suffix = 1
        while username in self.state["users"]:
            suffix += 1
            username = f"{car_id}_{suffix}"
        self.register(username, car_id, car_id, 200.0)
        return self.state["users"][username]

    def _public_user(self, user: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": user["id"],
            "username": user["username"],
            "role": user["role"],
            "car_id": user.get("car_id", ""),
            "battery_capacity": user.get("battery_capacity", 0.0),
        }

    def _user_by_car(self, car_id: str) -> str | None:
        for username, user in self.state["users"].items():
            if user.get("car_id") == car_id and car_id:
                return username
        return None

    def login(self, username: str, password: str) -> dict[str, Any]:
        user = self.state["users"].get(username)
        if not user or not self._verify_password(user, password):
            raise ServiceError("用户名或密码错误", 401)
        token = secrets.token_urlsafe(32)
        self.state["sessions"][token] = {"username": username, "created_at": time.time()}
        self._save()
        return {"token": token, "user": self._public_user(user)}

    def logout(self, token: str) -> None:
        self.state["sessions"].pop(token, None)
        self._save()

    def user_from_token(self, token: str | None, role: str | None = None) -> dict[str, Any]:
        if not token or token not in self.state["sessions"]:
            raise ServiceError("请先登录", 401)
        username = self.state["sessions"][token]["username"]
        user = self.state["users"].get(username)
        if not user:
            raise ServiceError("登录状态已失效", 401)
        if role and user["role"] != role:
            raise ServiceError("权限不足", 403)
        return user

    def is_idle(self) -> bool:
        if any(self.state["waiting"].get(mode) for mode in ("F", "T", "B")):
            return False
        if any(self.state["priority_backlog"].get(mode) for mode in ("F", "T")):
            return False
        if any(self.state.get("batch_backlog", {}).get(pile_id) for pile_id in self.state.get("batch_backlog", {})):
            return False
        return not any(pile["queue"] for pile in self.state["piles"].values())

    def reset_system(self, keep_config: bool = True, start_time: str | None = None, preserve_users: bool = True) -> dict[str, Any]:
        old_config = copy.deepcopy(self.state["config"]) if keep_config else copy.deepcopy(DEFAULT_CONFIG)
        old_users = copy.deepcopy(self.state["users"]) if preserve_users else {}
        old_sessions = copy.deepcopy(self.state.get("sessions", {})) if preserve_users else {}
        old_demo_template = copy.deepcopy(self.state.get("demo_template", default_demo_template()))
        self.state = default_state()
        self.state["config"] = old_config
        self.state["demo_template"] = old_demo_template
        if start_time:
            self.state["config"]["start_time"] = start_time
        self.state["sim_minute"] = parse_clock(self.state["config"].get("start_time", "06:00"))
        self.state["users"] = old_users
        self.state["sessions"] = old_sessions
        self._ensure_admin()
        self._ensure_server()
        self._build_piles()
        self._save()
        return self.get_state()

    def update_config(self, updates: dict[str, Any]) -> dict[str, Any]:
        self._sync_clock()
        cfg = self.state["config"]
        changes = set(updates)
        if changes & CRITICAL_CONFIG_KEYS and not self.is_idle():
            raise ServiceError("系统存在排队或充电车辆，关键容量参数只能在空闲或重置后修改")
        numeric_positive = {
            "fast_pile_count",
            "trickle_pile_count",
            "waiting_area_size",
            "charging_queue_len",
            "fast_power",
            "trickle_power",
            "service_fee_unit",
            "time_speed",
        }
        for key in numeric_positive:
            if key in updates:
                value = float(updates[key])
                if value <= 0:
                    raise ServiceError(f"{key} 必须为正数")
                cfg[key] = int(value) if key.endswith("_count") or key in {"waiting_area_size", "charging_queue_len"} else value
        if "prices" in updates:
            for name in ("peak", "flat", "valley"):
                if name in updates["prices"]:
                    price = float(updates["prices"][name])
                    if price < 0:
                        raise ServiceError("分时电价不能为负数")
                    cfg["prices"][name] = price
        if "fault_strategy" in updates:
            if updates["fault_strategy"] not in {"priority", "time_order"}:
                raise ServiceError("故障调度策略只能是 priority 或 time_order")
            cfg["fault_strategy"] = updates["fault_strategy"]
        if "dispatch_mode" in updates:
            if updates["dispatch_mode"] not in {"normal", "single", "batch"}:
                raise ServiceError("调度模式只能是 normal、single 或 batch")
            cfg["dispatch_mode"] = updates["dispatch_mode"]
        if "event_order" in updates:
            if updates["event_order"] not in {"advance_first", "event_first"}:
                raise ServiceError("同刻事件顺序只能是 advance_first 或 event_first")
            cfg["event_order"] = updates["event_order"]
        if changes & {"fast_pile_count", "trickle_pile_count"}:
            self._build_piles()
        self._save()
        return self.get_state()

    def set_clock_running(self, running: bool) -> dict[str, Any]:
        self._sync_clock()
        self.state["clock_running"] = bool(running)
        self.state["last_real_ts"] = time.time()
        self._save()
        return self.get_state()

    def set_time(self, clock: str) -> dict[str, Any]:
        target = parse_clock(clock)
        if target < self.now_minute() - 1e-9 and not self.is_idle():
            raise ServiceError("系统非空闲时不能把模拟时间回拨")
        self.state["clock_running"] = False
        self.state["sim_minute"] = target
        for req in self.state["requests"].values():
            if req["status"] == STATUS_CHARGING:
                req["last_progress_minute"] = target
        self._save()
        return self.get_state()

    def advance_time(self, minutes: float) -> dict[str, Any]:
        if float(minutes) < 0:
            raise ServiceError("推进分钟数不能为负数")
        self._sync_clock()
        self._advance_to(self.now_minute() + float(minutes))
        self._save()
        return self.get_state()

    def advance_to_clock(self, clock: str) -> dict[str, Any]:
        self._sync_clock()
        target = parse_clock(clock)
        current_day = math.floor(self.now_minute() / 1440)
        target += current_day * 1440
        if target < self.now_minute() - 1e-9:
            target += 1440
        self._advance_to(target)
        self._save()
        return self.get_state()

    def _advance_to(self, target_minute: float, complete_at_target: bool = True) -> None:
        current = self.now_minute()
        if target_minute < current:
            self.state["sim_minute"] = target_minute
            return
        while current < target_minute - 1e-9:
            next_completion = None
            for req in self._charging_requests():
                pile_id = req.get("pile_id")
                if not pile_id:
                    continue
                power = self._power_for_pile(pile_id)
                if req["remaining_kwh"] <= 1e-9:
                    due = current
                else:
                    due = current + req["remaining_kwh"] / power * 60.0
                next_completion = due if next_completion is None else min(next_completion, due)
            step = min(target_minute, next_completion) if next_completion is not None else target_minute
            self._progress_interval(current, step)
            self.state["sim_minute"] = step
            current = step
            completed = [req for req in self._charging_requests() if req["remaining_kwh"] <= 1e-6]
            reached_target = current >= target_minute - 1e-9
            if completed and (complete_at_target or not reached_target):
                self._complete_due_charging(completed)
            elif next_completion is None or reached_target:
                break

    def _charging_requests(self) -> list[dict[str, Any]]:
        return [req for req in self.state["requests"].values() if req["status"] == STATUS_CHARGING]

    def _complete_due_charging(self, completed: list[dict[str, Any]] | None = None) -> bool:
        completed = completed or [req for req in self._charging_requests() if req["remaining_kwh"] <= 1e-6]
        completed = [req for req in completed if req["status"] == STATUS_CHARGING and req["remaining_kwh"] <= 1e-6]
        if not completed:
            return False
        for req in completed:
            self._finish_request(req["id"], "充满完成", STATUS_COMPLETED)
        self._dispatch_all()
        return True

    def _progress_interval(self, start: float, end: float) -> None:
        if end <= start:
            return
        charging = list(self._charging_requests())
        for req in charging:
            pile_id = req.get("pile_id")
            if not pile_id or pile_id not in self.state["piles"]:
                continue
            power = self._power_for_pile(pile_id)
            max_kwh = power * (end - start) / 60.0
            actual_kwh = min(max(0.0, req["remaining_kwh"]), max_kwh)
            if actual_kwh <= 1e-9:
                continue
            actual_end = start + actual_kwh / power * 60.0
            kwh, charge_fee, service_fee = self._tariff_for_interval(start, actual_end, power)
            if kwh > actual_kwh + 1e-8 and kwh > 0:
                scale = actual_kwh / kwh
                kwh = actual_kwh
                charge_fee *= scale
                service_fee *= scale
            req["remaining_kwh"] = max(0.0, req["remaining_kwh"] - kwh)
            req["accumulated_kwh"] += kwh
            req["session_kwh"] += kwh
            req["session_charge_fee"] += charge_fee
            req["session_service_fee"] += service_fee
            req["session_total_fee"] = req["session_charge_fee"] + req["session_service_fee"]
            req["last_progress_minute"] = actual_end

    def create_request(self, username: str, mode: str, requested_kwh: float) -> dict[str, Any]:
        self._sync_clock()
        user = self.state["users"].get(username)
        if not user or user["role"] != "user":
            raise ServiceError("普通用户不存在")
        mode = mode.upper()
        if mode not in {"F", "T"}:
            raise ServiceError("充电模式必须为 F(快充) 或 T(慢充)")
        requested_kwh = float(requested_kwh)
        if requested_kwh <= 0:
            raise ServiceError("请求充电量必须为正数")
        if requested_kwh > float(user["battery_capacity"]) + 1e-9:
            raise ServiceError("请求充电量不能超过车辆电池容量")
        car_id = user["car_id"]
        active_id = self.state["active_by_car"].get(car_id)
        if active_id and self.state["requests"].get(active_id, {}).get("status") not in {STATUS_COMPLETED, STATUS_CANCELLED}:
            raise ServiceError("该车辆已有未结束请求，请先取消或结束当前请求")
        if self._waiting_count() >= int(self.state["config"]["waiting_area_size"]):
            raise ServiceError("等候区容量已满")
        req_id = self._next_request_id()
        queue_number = self._next_queue_number(mode)
        now = self.now_minute()
        req = {
            "id": req_id,
            "username": username,
            "user_id": user["id"],
            "car_id": car_id,
            "battery_capacity": float(user["battery_capacity"]),
            "mode": mode,
            "queue_number": queue_number,
            "requested_kwh": requested_kwh,
            "remaining_kwh": requested_kwh,
            "accumulated_kwh": 0.0,
            "status": STATUS_WAITING,
            "location": "等候区",
            "pile_id": None,
            "created_minute": now,
            "waiting_enter_minute": now,
            "queue_enter_minute": None,
            "charge_start_minute": None,
            "last_progress_minute": None,
            "session_kwh": 0.0,
            "session_charge_fee": 0.0,
            "session_service_fee": 0.0,
            "session_total_fee": 0.0,
            "last_message": "",
        }
        self.state["requests"][req_id] = req
        self.state["active_by_car"][car_id] = req_id
        self.state["waiting"][mode].append(req_id)
        self._dispatch_all()
        self._save()
        return self.request_status(username)

    def create_batch_request(self, username: str, requested_kwh: float) -> dict[str, Any]:
        self._sync_clock()
        if self.state["config"].get("dispatch_mode") != "batch":
            raise ServiceError("批量扩展调度需要先在管理员配置中启用")
        user = self.state["users"].get(username)
        if not user or user["role"] != "user":
            raise ServiceError("普通用户不存在")
        requested_kwh = float(requested_kwh)
        if requested_kwh <= 0:
            raise ServiceError("请求充电量必须为正数")
        if requested_kwh > float(user["battery_capacity"]) + 1e-9:
            raise ServiceError("请求充电量不能超过车辆电池容量")
        car_id = user["car_id"]
        if car_id in self.state["active_by_car"]:
            raise ServiceError("该车辆已有未结束请求")
        req_id = self._next_request_id()
        queue_number = self._next_queue_number("B")
        now = self.now_minute()
        req = {
            "id": req_id,
            "username": username,
            "user_id": user["id"],
            "car_id": car_id,
            "battery_capacity": float(user["battery_capacity"]),
            "mode": "B",
            "queue_number": queue_number,
            "requested_kwh": requested_kwh,
            "remaining_kwh": requested_kwh,
            "accumulated_kwh": 0.0,
            "status": STATUS_WAITING,
            "location": "批量等待区",
            "pile_id": None,
            "created_minute": now,
            "waiting_enter_minute": now,
            "queue_enter_minute": None,
            "charge_start_minute": None,
            "last_progress_minute": None,
            "session_kwh": 0.0,
            "session_charge_fee": 0.0,
            "session_service_fee": 0.0,
            "session_total_fee": 0.0,
            "last_message": "",
        }
        self.state["requests"][req_id] = req
        self.state["active_by_car"][car_id] = req_id
        self.state["waiting"]["B"].append(req_id)
        self._dispatch_batch_if_ready()
        self._save()
        return self.request_status(username)

    def _batch_required_count(self) -> int:
        return int(self.state["config"]["waiting_area_size"]) + len(self.state["piles"]) * int(self.state["config"]["charging_queue_len"])

    def _next_request_id(self) -> str:
        self.state["counters"]["request"] += 1
        return f"R{self.state['counters']['request']:06d}"

    def _next_queue_number(self, mode: str) -> str:
        self.state["counters"][mode] += 1
        return f"{mode}{self.state['counters'][mode]}"

    def _waiting_count(self) -> int:
        return sum(len(self.state["waiting"].get(mode, [])) for mode in ("F", "T", "B"))

    def modify_request(self, username: str, mode: str | None = None, requested_kwh: float | None = None) -> dict[str, Any]:
        self._sync_clock()
        req = self._active_request_for_user(username)
        if req["status"] != STATUS_WAITING:
            raise ServiceError("只能在等候区修改充电请求；车辆已进入充电区时请取消后重新排队")
        user = self.state["users"][username]
        changed_mode = None
        if requested_kwh is not None:
            requested_kwh = float(requested_kwh)
            if requested_kwh <= 0:
                raise ServiceError("请求充电量必须为正数")
            if requested_kwh > float(user["battery_capacity"]) + 1e-9:
                raise ServiceError("请求充电量不能超过车辆电池容量")
            req["requested_kwh"] = requested_kwh
            req["remaining_kwh"] = requested_kwh
        if mode is not None:
            mode = mode.upper()
            if mode not in {"F", "T"}:
                raise ServiceError("充电模式必须为 F 或 T")
            if mode != req["mode"]:
                self._remove_from_waiting(req["id"])
                req["mode"] = mode
                req["queue_number"] = self._next_queue_number(mode)
                req["waiting_enter_minute"] = self.now_minute()
                self.state["waiting"][mode].append(req["id"])
                changed_mode = mode
        req["last_message"] = "修改成功" if not changed_mode else "充电模式已修改并重新排队"
        self._dispatch_all()
        self._save()
        return self.request_status(username)

    def cancel_or_end(self, username: str, reason: str = "用户取消") -> dict[str, Any]:
        self._sync_clock()
        req = self._active_request_for_user(username)
        if req["status"] == STATUS_WAITING:
            self._remove_from_waiting(req["id"])
            req["status"] = STATUS_CANCELLED
            req["location"] = "已取消"
            req["last_message"] = "已从等候区取消，未产生费用"
            self.state["active_by_car"].pop(req["car_id"], None)
        elif req["status"] == STATUS_CHARGING_QUEUE:
            self._remove_from_pile(req["id"])
            req["status"] = STATUS_CANCELLED
            req["location"] = "已取消"
            req["last_message"] = "已从充电桩队列取消，未产生费用"
            self.state["active_by_car"].pop(req["car_id"], None)
            self._dispatch_all()
        elif req["status"] == STATUS_CHARGING:
            final_reason = "用户结束" if reason == "用户结束" else "用户取消"
            final_status = STATUS_COMPLETED if final_reason == "用户结束" else STATUS_CANCELLED
            self._finish_request(req["id"], final_reason, final_status)
            self._dispatch_all()
        else:
            raise ServiceError("当前没有可取消或结束的请求")
        self._save()
        return self.request_status(username)

    def _active_request_for_user(self, username: str) -> dict[str, Any]:
        user = self.state["users"].get(username)
        if not user:
            raise ServiceError("用户不存在")
        req_id = self.state["active_by_car"].get(user.get("car_id"))
        if not req_id or req_id not in self.state["requests"]:
            raise ServiceError("当前车辆没有未结束请求")
        return self.state["requests"][req_id]

    def _remove_from_waiting(self, req_id: str) -> None:
        for queue in self.state["waiting"].values():
            if req_id in queue:
                queue.remove(req_id)
        self._remove_from_batch_backlog(req_id)

    def _remove_from_batch_backlog(self, req_id: str) -> str | None:
        found_pile = None
        for pile_id, queue in self.state.get("batch_backlog", {}).items():
            if req_id in queue:
                queue.remove(req_id)
                found_pile = pile_id
                break
        return found_pile

    def _remove_from_pile(self, req_id: str) -> str | None:
        found_pile = None
        for pile_id, pile in self.state["piles"].items():
            if req_id in pile["queue"]:
                pile["queue"].remove(req_id)
                found_pile = pile_id
                break
        if found_pile:
            req = self.state["requests"][req_id]
            req["pile_id"] = None
            req["queue_enter_minute"] = None
            req["charge_start_minute"] = None
            req["last_progress_minute"] = None
            self._start_pile_if_needed(found_pile)
        return found_pile

    def _finish_request(self, req_id: str, reason: str, final_status: str) -> None:
        req = self.state["requests"][req_id]
        pile_id = req.get("pile_id")
        stop_minute = self.now_minute()
        if req.get("session_kwh", 0.0) > 1e-8:
            self._create_bill(req, reason, stop_minute)
        self._remove_from_pile(req_id)
        req["remaining_kwh"] = max(0.0, req["remaining_kwh"])
        req["status"] = final_status
        req["location"] = final_status
        req["last_message"] = f"{reason}，已生成详单" if req.get("session_kwh", 0.0) > 1e-8 else f"{reason}，未产生费用"
        req["pile_id"] = pile_id
        self.state["active_by_car"].pop(req["car_id"], None)
        self._reset_session(req)

    def _create_bill(self, req: dict[str, Any], reason: str, stop_minute: float) -> dict[str, Any]:
        self.state["counters"]["bill"] += 1
        bill_id = f"B{self.state['counters']['bill']:06d}"
        start = req.get("charge_start_minute") or stop_minute
        pile_id = req.get("pile_id") or "-"
        charge_fee = req["session_charge_fee"]
        service_fee = req["session_service_fee"]
        total_fee = charge_fee + service_fee
        bill = {
            "id": bill_id,
            "generated_time": format_clock(stop_minute),
            "generated_minute": stop_minute,
            "username": req["username"],
            "user_id": req["user_id"],
            "car_id": req["car_id"],
            "pile_id": pile_id,
            "queue_number": req["queue_number"],
            "charged_kwh": req["session_kwh"],
            "duration_minutes": max(0.0, stop_minute - start),
            "start_time": format_clock(start),
            "start_minute": start,
            "stop_time": format_clock(stop_minute),
            "stop_minute": stop_minute,
            "charge_fee": charge_fee,
            "service_fee": service_fee,
            "total_fee": total_fee,
            "reason": reason,
        }
        self.state["bills"].append(bill)
        if pile_id in self.state["piles"]:
            stats = self.state["piles"][pile_id]["stats"]
            stats["sessions"] += 1
            stats["duration_minutes"] += bill["duration_minutes"]
            stats["kwh"] += bill["charged_kwh"]
            stats["charge_fee"] += bill["charge_fee"]
            stats["service_fee"] += bill["service_fee"]
            stats["total_fee"] += bill["total_fee"]
        return bill

    def _reset_session(self, req: dict[str, Any]) -> None:
        req["charge_start_minute"] = None
        req["last_progress_minute"] = None
        req["session_kwh"] = 0.0
        req["session_charge_fee"] = 0.0
        req["session_service_fee"] = 0.0
        req["session_total_fee"] = 0.0

    def _dispatch_all(self) -> None:
        self._start_all_piles()
        self._fill_batch_backlog()
        for mode in ("F", "T"):
            self._dispatch_priority_backlog(mode)
            if self.state["priority_backlog"][mode]:
                continue
            if self.state["config"].get("dispatch_mode") == "single":
                self._dispatch_single(mode)
            else:
                self._dispatch_normal(mode)
        self._dispatch_batch_if_ready()
        self._fill_batch_backlog()
        self._start_all_piles()

    def _start_all_piles(self) -> None:
        for pile_id in sorted(self.state["piles"], key=queue_sort_key):
            self._start_pile_if_needed(pile_id)

    def _start_pile_if_needed(self, pile_id: str) -> None:
        pile = self.state["piles"][pile_id]
        if pile["fault"] or not pile["enabled"] or not pile["queue"]:
            return
        first_id = pile["queue"][0]
        req = self.state["requests"][first_id]
        if req["status"] != STATUS_CHARGING:
            req["status"] = STATUS_CHARGING
            req["location"] = "正在充电"
            req["pile_id"] = pile_id
            req["charge_start_minute"] = self.now_minute()
            req["last_progress_minute"] = self.now_minute()
            req["session_kwh"] = 0.0
            req["session_charge_fee"] = 0.0
            req["session_service_fee"] = 0.0
            req["session_total_fee"] = 0.0
        for tail_id in pile["queue"][1:]:
            tail = self.state["requests"][tail_id]
            if tail["status"] != STATUS_CHARGING_QUEUE:
                tail["status"] = STATUS_CHARGING_QUEUE
                tail["location"] = "充电区排队"
                tail["pile_id"] = pile_id

    def _dispatch_normal(self, mode: str) -> None:
        while self.state["waiting"][mode]:
            target = self._choose_best_pile(self.state["waiting"][mode][0], mode)
            if not target:
                break
            req_id = self.state["waiting"][mode].pop(0)
            self._assign_to_pile(req_id, target)

    def _dispatch_priority_backlog(self, mode: str) -> None:
        while self.state["priority_backlog"][mode]:
            target = self._choose_best_pile(self.state["priority_backlog"][mode][0], mode)
            if not target:
                break
            req_id = self.state["priority_backlog"][mode].pop(0)
            self._assign_to_pile(req_id, target)

    def _dispatch_single(self, mode: str) -> None:
        spaces = self._available_space_count(mode)
        if spaces <= 0 or not self.state["waiting"][mode]:
            return
        req_ids = self.state["waiting"][mode][:spaces]
        if not req_ids:
            return
        plan = self._optimal_plan(req_ids, [p["id"] for p in self._available_piles(mode)], any_mode=False, capacity_limited=True)
        for pile_id in sorted(plan, key=queue_sort_key):
            for req_id in plan[pile_id]:
                if req_id in self.state["waiting"][mode]:
                    self.state["waiting"][mode].remove(req_id)
                self._assign_to_pile(req_id, pile_id)
        for req_id in list(req_ids):
            if req_id in self.state["waiting"][mode]:
                target = self._choose_best_pile(req_id, mode)
                if not target:
                    continue
                self.state["waiting"][mode].remove(req_id)
                self._assign_to_pile(req_id, target)

    def _dispatch_batch_if_ready(self) -> None:
        if self.state["config"].get("dispatch_mode") != "batch":
            return
        waiting = self.state["waiting"]["B"]
        total_slots = self._batch_required_count()
        self.state["batch"]["required_vehicle_count"] = total_slots
        self.state["batch"]["current_vehicle_count"] = len(waiting)
        if len(waiting) < total_slots:
            return
        req_ids = waiting[:total_slots]
        piles = [pile["id"] for pile in self.state["piles"].values() if pile["enabled"] and not pile["fault"]]
        if not piles:
            return
        plan = self._optimal_plan(req_ids, piles, any_mode=True, capacity_limited=False)
        batch_id = self._next_batch_id()
        serializable_plan: dict[str, list[dict[str, Any]]] = {}
        for req_id in req_ids:
            if req_id in self.state["waiting"]["B"]:
                self.state["waiting"]["B"].remove(req_id)
        self.state["batch_backlog"] = {pile_id: [] for pile_id in piles}
        for pile_id in sorted(plan, key=queue_sort_key):
            serializable_plan[pile_id] = []
            for order, req_id in enumerate(plan[pile_id], 1):
                req = self.state["requests"][req_id]
                req["mode"] = self.state["piles"][pile_id]["mode"]
                req["pile_id"] = pile_id
                req["batch_id"] = batch_id
                req["batch_order"] = order
                req["status"] = STATUS_WAITING
                req["location"] = "批量计划等待"
                self.state["batch_backlog"][pile_id].append(req_id)
                serializable_plan[pile_id].append({
                    "car_id": req["car_id"],
                    "request_id": req_id,
                    "requested_kwh": _round2(req["requested_kwh"]),
                    "mode": req["mode"],
                    "duration_minutes": _round2(req["requested_kwh"] / self._power_for_pile(pile_id) * 60.0),
                })
        self.state["batch"] = {
            "active_id": batch_id,
            "required_vehicle_count": total_slots,
            "current_vehicle_count": total_slots,
            "plan": serializable_plan,
            "history": (self.state["batch"].get("history", []) + [{
                "batch_id": batch_id,
                "created_time": format_clock(self.now_minute()),
                "required_vehicle_count": total_slots,
                "plan": serializable_plan,
            }])[-10:],
        }
        self._fill_batch_backlog()

    def _next_batch_id(self) -> str:
        self.state["counters"]["batch"] += 1
        return f"BT{self.state['counters']['batch']:04d}"

    def _fill_batch_backlog(self) -> None:
        if self.state["config"].get("dispatch_mode") != "batch":
            return
        max_len = int(self.state["config"]["charging_queue_len"])
        for pile_id in sorted(self.state.get("batch_backlog", {}), key=queue_sort_key):
            if pile_id not in self.state["piles"]:
                continue
            pile = self.state["piles"][pile_id]
            if pile["fault"] or not pile["enabled"]:
                continue
            queue = self.state["batch_backlog"].get(pile_id, [])
            while queue and len(pile["queue"]) < max_len:
                req_id = queue.pop(0)
                req = self.state["requests"].get(req_id)
                if not req or req["status"] in {STATUS_COMPLETED, STATUS_CANCELLED}:
                    continue
                self._assign_to_pile(req_id, pile_id)

    def _available_piles(self, mode: str) -> list[dict[str, Any]]:
        max_len = int(self.state["config"]["charging_queue_len"])
        return [
            pile for pile in self.state["piles"].values()
            if pile["mode"] == mode and pile["enabled"] and not pile["fault"] and len(pile["queue"]) < max_len
        ]

    def _available_space_count(self, mode: str) -> int:
        max_len = int(self.state["config"]["charging_queue_len"])
        return sum(max_len - len(pile["queue"]) for pile in self._available_piles(mode))

    def _choose_best_pile(self, req_id: str, mode: str) -> str | None:
        candidates = self._available_piles(mode)
        if not candidates:
            return None
        req = self.state["requests"][req_id]
        power = self._power_for_mode(mode)
        ranked = []
        for pile in candidates:
            wait = self._queue_workload_minutes(pile["id"])
            own = req["remaining_kwh"] / power * 60.0
            ranked.append((wait + own, queue_sort_key(pile["id"]), pile["id"]))
        ranked.sort()
        return ranked[0][2]

    def _choose_shortest_any_pile(self, req_id: str) -> str | None:
        max_len = int(self.state["config"]["charging_queue_len"])
        req = self.state["requests"][req_id]
        ranked = []
        for pile in self.state["piles"].values():
            if not pile["enabled"] or pile["fault"] or len(pile["queue"]) >= max_len:
                continue
            power = self._power_for_mode(pile["mode"])
            ranked.append((self._queue_workload_minutes(pile["id"]) + req["remaining_kwh"] / power * 60.0, queue_sort_key(pile["id"]), pile["id"]))
        ranked.sort()
        return ranked[0][2] if ranked else None

    def _queue_workload_minutes(self, pile_id: str) -> float:
        pile = self.state["piles"][pile_id]
        power = self._power_for_pile(pile_id)
        total = 0.0
        for req_id in pile["queue"]:
            req = self.state["requests"][req_id]
            total += req["remaining_kwh"] / power * 60.0
        return total

    def _optimal_plan(self, req_ids: list[str], pile_ids: list[str], any_mode: bool = False, capacity_limited: bool = True) -> dict[str, list[str]]:
        pile_ids = [pile_id for pile_id in pile_ids if pile_id in self.state["piles"]]
        if not req_ids or not pile_ids:
            return {}
        capacities = {
            pile_id: (
                max(0, int(self.state["config"]["charging_queue_len"]) - len(self.state["piles"][pile_id]["queue"]))
                if capacity_limited else len(req_ids)
            )
            for pile_id in pile_ids
        }
        plan = {pile_id: [] for pile_id in pile_ids}

        def valid_piles(req_id: str) -> list[str]:
            req = self.state["requests"][req_id]
            return [
                pile_id for pile_id in pile_ids
                if capacities[pile_id] > len(plan[pile_id])
                and (any_mode or self.state["piles"][pile_id]["mode"] == req["mode"])
            ]

        def pile_cost(pile_id: str, assigned: list[str]) -> float:
            cursor = self._queue_workload_minutes(pile_id)
            total = 0.0
            for rid in sorted(assigned, key=lambda item: self._duration_on_pile(item, pile_id)):
                cursor += self._duration_on_pile(rid, pile_id)
                total += cursor
            return total

        def total_cost(candidate: dict[str, list[str]]) -> float:
            return sum(pile_cost(pile_id, assigned) for pile_id, assigned in candidate.items())

        for req_id in sorted(req_ids, key=lambda rid: self.state["requests"][rid]["remaining_kwh"], reverse=True):
            best_pile = None
            best_cost = math.inf
            for pile_id in valid_piles(req_id):
                plan[pile_id].append(req_id)
                cost = total_cost(plan)
                plan[pile_id].pop()
                if cost < best_cost - 1e-9 or (abs(cost - best_cost) <= 1e-9 and (best_pile is None or queue_sort_key(pile_id) < queue_sort_key(best_pile))):
                    best_cost = cost
                    best_pile = pile_id
            if best_pile:
                plan[best_pile].append(req_id)

        improved = True
        while improved:
            improved = False
            current_cost = total_cost(plan)
            for req_id in list(req_ids):
                current_pile = next((pile_id for pile_id, assigned in plan.items() if req_id in assigned), None)
                if not current_pile:
                    continue
                for target_pile in pile_ids:
                    if target_pile == current_pile:
                        continue
                    req = self.state["requests"][req_id]
                    if capacities[target_pile] <= len(plan[target_pile]):
                        continue
                    if not any_mode and self.state["piles"][target_pile]["mode"] != req["mode"]:
                        continue
                    trial = {pile_id: assigned.copy() for pile_id, assigned in plan.items()}
                    trial[current_pile].remove(req_id)
                    trial[target_pile].append(req_id)
                    cost = total_cost(trial)
                    if cost < current_cost - 1e-9:
                        plan = trial
                        current_cost = cost
                        improved = True
                        break
                if improved:
                    break

        return {
            pile_id: sorted(assigned, key=lambda rid: self._duration_on_pile(rid, pile_id))
            for pile_id, assigned in plan.items()
            if assigned
        }

    def _duration_on_pile(self, req_id: str, pile_id: str) -> float:
        return self.state["requests"][req_id]["remaining_kwh"] / self._power_for_pile(pile_id) * 60.0

    def _optimal_assignments(self, req_ids: list[str], pile_ids: list[str], any_mode: bool = False) -> dict[str, str]:
        max_len = int(self.state["config"]["charging_queue_len"])
        if len(req_ids) > 9:
            return self._greedy_assignments(req_ids, pile_ids, any_mode)
        initial_work = {pile_id: self._queue_workload_minutes(pile_id) for pile_id in pile_ids}
        initial_len = {pile_id: len(self.state["piles"][pile_id]["queue"]) for pile_id in pile_ids}
        best_score = math.inf
        best_assignment: dict[str, str] = {}

        def backtrack(index: int, workloads: dict[str, float], lengths: dict[str, int], assignment: dict[str, str], score: float) -> None:
            nonlocal best_score, best_assignment
            if score >= best_score:
                return
            if index == len(req_ids):
                best_score = score
                best_assignment = assignment.copy()
                return
            req_id = req_ids[index]
            req = self.state["requests"][req_id]
            for pile_id in sorted(pile_ids, key=queue_sort_key):
                pile = self.state["piles"][pile_id]
                if lengths[pile_id] >= max_len:
                    continue
                if not any_mode and pile["mode"] != req["mode"]:
                    continue
                power = self._power_for_mode(pile["mode"])
                duration = req["remaining_kwh"] / power * 60.0
                assignment[req_id] = pile_id
                workloads[pile_id] += duration
                lengths[pile_id] += 1
                backtrack(index + 1, workloads, lengths, assignment, score + workloads[pile_id])
                lengths[pile_id] -= 1
                workloads[pile_id] -= duration
                assignment.pop(req_id, None)

        backtrack(0, initial_work.copy(), initial_len.copy(), {}, 0.0)
        return best_assignment

    def _greedy_assignments(self, req_ids: list[str], pile_ids: list[str], any_mode: bool) -> dict[str, str]:
        assignment = {}
        for req_id in sorted(req_ids, key=lambda rid: self.state["requests"][rid]["remaining_kwh"], reverse=True):
            if any_mode:
                target = self._choose_shortest_any_pile(req_id)
            else:
                target = self._choose_best_pile(req_id, self.state["requests"][req_id]["mode"])
            if target:
                assignment[req_id] = target
        return assignment

    def _assign_to_pile(self, req_id: str, pile_id: str) -> None:
        req = self.state["requests"][req_id]
        pile = self.state["piles"][pile_id]
        req["pile_id"] = pile_id
        req["queue_enter_minute"] = self.now_minute()
        req["location"] = "充电区排队"
        req["status"] = STATUS_CHARGING_QUEUE
        pile["queue"].append(req_id)
        self._start_pile_if_needed(pile_id)

    def set_pile_action(self, pile_id: str, action: str) -> dict[str, Any]:
        self._sync_clock()
        if pile_id not in self.state["piles"]:
            raise ServiceError("充电桩不存在")
        action = action.lower()
        if action in {"fault", "close"}:
            self._fault_pile(pile_id)
        elif action in {"recover", "open"}:
            self._recover_pile(pile_id)
        else:
            raise ServiceError("充电桩操作只能是 fault/recover/close/open")
        self._dispatch_all()
        self._save()
        return self.get_state()

    def _fault_pile(self, pile_id: str) -> None:
        pile = self.state["piles"][pile_id]
        if pile["fault"]:
            return
        mode = pile["mode"]
        affected = list(pile["queue"])
        pile["queue"] = []
        pile["fault"] = True
        pile["enabled"] = False
        collected: list[str] = []
        for req_id in affected:
            req = self.state["requests"][req_id]
            if req["status"] == STATUS_CHARGING and req.get("session_kwh", 0.0) > 1e-8:
                self._create_bill(req, "充电桩故障中断", self.now_minute())
            self._reset_for_reschedule(req, "故障重调度等待")
            if req["remaining_kwh"] > 1e-6:
                collected.append(req_id)
            else:
                req["status"] = STATUS_COMPLETED
                req["location"] = STATUS_COMPLETED
                self.state["active_by_car"].pop(req["car_id"], None)
        if not collected:
            return
        if self.state["config"].get("fault_strategy") == "time_order":
            merged = self._collect_noncharging_same_mode(mode)
            merged.extend(collected)
            merged.sort(key=lambda rid: queue_sort_key(self.state["requests"][rid]["queue_number"]))
            self.state["priority_backlog"][mode].extend(merged)
        else:
            self.state["priority_backlog"][mode].extend(collected)
        self._dispatch_priority_backlog(mode)

    def _recover_pile(self, pile_id: str) -> None:
        pile = self.state["piles"][pile_id]
        mode = pile["mode"]
        pile["fault"] = False
        pile["enabled"] = True
        merged = self._collect_noncharging_same_mode(mode)
        if self.state["priority_backlog"][mode]:
            merged.extend(self.state["priority_backlog"][mode])
            self.state["priority_backlog"][mode] = []
        merged.sort(key=lambda rid: queue_sort_key(self.state["requests"][rid]["queue_number"]))
        self.state["priority_backlog"][mode].extend(merged)
        self._dispatch_priority_backlog(mode)

    def _collect_noncharging_same_mode(self, mode: str) -> list[str]:
        collected: list[str] = []
        for pile in self.state["piles"].values():
            if pile["mode"] != mode or not pile["queue"]:
                continue
            keep = []
            for index, req_id in enumerate(pile["queue"]):
                req = self.state["requests"][req_id]
                if index == 0 and req["status"] == STATUS_CHARGING:
                    keep.append(req_id)
                else:
                    self._reset_for_reschedule(req, "重调度等待")
                    collected.append(req_id)
            pile["queue"] = keep
        return collected

    def _reset_for_reschedule(self, req: dict[str, Any], location: str) -> None:
        req["pile_id"] = None
        req["status"] = STATUS_CHARGING_QUEUE
        req["location"] = location
        req["queue_enter_minute"] = None
        self._reset_session(req)

    def request_status(self, username: str) -> dict[str, Any]:
        self._sync_clock()
        user = self.state["users"].get(username)
        if not user:
            raise ServiceError("用户不存在")
        req_id = self.state["active_by_car"].get(user.get("car_id"))
        if not req_id:
            latest = None
            for req in reversed(list(self.state["requests"].values())):
                if req["username"] == username:
                    latest = req
                    break
            return {
                "user": self._public_user(user),
                "status": latest["status"] if latest else STATUS_NOT_REQUESTED,
                "request": self._request_summary(latest) if latest else None,
            }
        req = self.state["requests"][req_id]
        return {"user": self._public_user(user), "status": req["status"], "request": self._request_summary(req)}

    def user_bills(self, username: str) -> list[dict[str, Any]]:
        self._sync_clock()
        return [self._bill_view(bill) for bill in self.state["bills"] if bill["username"] == username]

    def _request_summary(self, req: dict[str, Any] | None) -> dict[str, Any] | None:
        if not req:
            return None
        mode = req["mode"]
        ahead_count = 0
        pile_position = None
        if req["status"] == STATUS_WAITING and mode in self.state["waiting"] and req["id"] in self.state["waiting"][mode]:
            ahead_count = self.state["waiting"][mode].index(req["id"])
        elif req.get("pile_id") in self.state["piles"]:
            queue = self.state["piles"][req["pile_id"]]["queue"]
            if req["id"] in queue:
                pile_position = queue.index(req["id"]) + 1
                ahead_count = pile_position - 1
            else:
                backlog_position = self._batch_backlog_position(req["id"], req["pile_id"])
                if backlog_position is not None:
                    pile_position = len(queue) + backlog_position + 1
                    ahead_count = pile_position - 1
        estimated_finish = None
        if req["status"] == STATUS_CHARGING and req.get("pile_id"):
            power = self._power_for_pile(req["pile_id"])
            estimated_finish = format_clock(self.now_minute() + req["remaining_kwh"] / power * 60.0)
        return {
            "id": req["id"],
            "username": req["username"],
            "user_id": req["user_id"],
            "car_id": req["car_id"],
            "battery_capacity": _round2(req["battery_capacity"]),
            "mode": mode,
            "mode_label": MODE_LABEL.get(mode, mode),
            "queue_number": req["queue_number"],
            "requested_kwh": _round2(req["requested_kwh"]),
            "remaining_kwh": _round2(req["remaining_kwh"]),
            "accumulated_kwh": _round2(req["accumulated_kwh"]),
            "status": req["status"],
            "location": req["location"],
            "pile_id": req.get("pile_id"),
            "pile_position": pile_position,
            "ahead_count": ahead_count,
            "created_time": format_clock(req["created_minute"]),
            "queue_enter_time": format_clock(req["queue_enter_minute"]) if req.get("queue_enter_minute") is not None else "",
            "waiting_minutes": _round2(self.now_minute() - req["waiting_enter_minute"]) if req.get("waiting_enter_minute") is not None and req["status"] == STATUS_WAITING else 0.0,
            "queue_minutes": _round2(self.now_minute() - req["queue_enter_minute"]) if req.get("queue_enter_minute") is not None and req["status"] in {STATUS_CHARGING_QUEUE, STATUS_CHARGING} else 0.0,
            "charge_start_time": format_clock(req["charge_start_minute"]) if req.get("charge_start_minute") is not None else "",
            "estimated_finish_time": estimated_finish or "",
            "session_kwh": _round2(req.get("session_kwh", 0.0)),
            "current_charge_fee": _round2(req.get("session_charge_fee", 0.0)),
            "current_service_fee": _round2(req.get("session_service_fee", 0.0)),
            "current_total_fee": _round2(req.get("session_total_fee", 0.0)),
            "last_message": req.get("last_message", ""),
        }

    def _batch_backlog_position(self, req_id: str, pile_id: str | None) -> int | None:
        if not pile_id:
            return None
        queue = self.state.get("batch_backlog", {}).get(pile_id, [])
        if req_id not in queue:
            return None
        return queue.index(req_id)

    def _bill_view(self, bill: dict[str, Any]) -> dict[str, Any]:
        item = dict(bill)
        for key in ("charged_kwh", "charge_fee", "service_fee", "total_fee"):
            item[key] = _round2(item[key])
        item["duration_hours"] = _round2(item["duration_minutes"] / 60.0)
        item["duration_minutes"] = _round2(item["duration_minutes"])
        return item

    def get_state(self) -> dict[str, Any]:
        self._sync_clock()
        return {
            "config": copy.deepcopy(self.state["config"]),
            "sim_time": format_clock(self.now_minute()),
            "sim_minute": self.now_minute(),
            "clock_running": self.state["clock_running"],
            "idle": self.is_idle(),
            "waiting": {
                mode: [self._request_summary(self.state["requests"][rid]) for rid in queue]
                for mode, queue in self.state["waiting"].items()
            },
            "priority_backlog": {
                mode: [self._request_summary(self.state["requests"][rid]) for rid in queue]
                for mode, queue in self.state["priority_backlog"].items()
            },
            "piles": [self._pile_view(pile) for pile in sorted(self.state["piles"].values(), key=lambda p: queue_sort_key(p["id"]))],
            "bills": [self._bill_view(bill) for bill in self.state["bills"][-50:]],
            "reports": self.reports("day"),
            "batch": self._batch_view(),
            "demo": {
                "index": self.state["demo"]["index"],
                "total": len(self._demo_event_rows()),
                "executed_indices": list(self.state["demo"].get("executed_indices", [])),
                "executed_count": len(self.state["demo"].get("executed_indices", [])),
                "snapshots": self.state["demo"]["snapshots"][-200:],
                "template": {
                    "filename": self.state.get("demo_template", {}).get("filename", "作业验收用例.xlsx"),
                    "custom": bool(self.state.get("demo_template", {}).get("content_base64")),
                },
            },
        }

    def server_overview(self) -> dict[str, Any]:
        self._sync_clock()
        users = [
            self._public_user(user)
            for user in sorted(self.state["users"].values(), key=lambda item: item["id"])
        ]
        active_requests = [
            self._request_summary(req)
            for req in self.state["requests"].values()
            if req["status"] not in {STATUS_COMPLETED, STATUS_CANCELLED}
        ]
        waiting = {
            mode: [self._request_summary(self.state["requests"][rid]) for rid in queue]
            for mode, queue in self.state["waiting"].items()
        }
        priority_backlog = {
            mode: [self._request_summary(self.state["requests"][rid]) for rid in queue]
            for mode, queue in self.state["priority_backlog"].items()
        }
        piles = [self._pile_view(pile) for pile in sorted(self.state["piles"].values(), key=lambda p: queue_sort_key(p["id"]))]
        bills = [self._bill_view(bill) for bill in self.state["bills"]]
        total_kwh = sum(bill["charged_kwh"] for bill in bills)
        total_charge_fee = sum(bill["charge_fee"] for bill in bills)
        total_service_fee = sum(bill["service_fee"] for bill in bills)
        total_fee = sum(bill["total_fee"] for bill in bills)
        queue_numbers = {
            "F": self.state["counters"].get("F", 0),
            "T": self.state["counters"].get("T", 0),
            "B": self.state["counters"].get("B", 0),
            "request": self.state["counters"].get("request", 0),
            "bill": self.state["counters"].get("bill", 0),
            "batch": self.state["counters"].get("batch", 0),
        }
        role_counts: dict[str, int] = {}
        for user in users:
            role_counts[user["role"]] = role_counts.get(user["role"], 0) + 1
        return {
            "sim_time": format_clock(self.now_minute()),
            "sim_minute": self.now_minute(),
            "clock_running": self.state["clock_running"],
            "config": copy.deepcopy(self.state["config"]),
            "users": users,
            "role_counts": role_counts,
            "active_sessions": len(self.state["sessions"]),
            "queue_numbers": queue_numbers,
            "dispatch": {
                "dispatch_mode": self.state["config"].get("dispatch_mode", "normal"),
                "fault_strategy": self.state["config"].get("fault_strategy", "priority"),
                "event_order": self.state["config"].get("event_order", "advance_first"),
                "active_request_count": len(active_requests),
                "waiting_count": sum(len(items) for items in waiting.values()),
                "priority_backlog_count": sum(len(items) for items in priority_backlog.values()),
                "batch": self._batch_view(),
            },
            "monitoring": {
                "piles": piles,
                "waiting": waiting,
                "priority_backlog": priority_backlog,
            },
            "active_requests": active_requests,
            "billing": {
                "bill_count": len(bills),
                "recent_bills": bills[-20:],
                "total_kwh": _round2(total_kwh),
                "total_charge_fee": _round2(total_charge_fee),
                "total_service_fee": _round2(total_service_fee),
                "total_fee": _round2(total_fee),
            },
            "reports": {
                "day": self.reports("day"),
                "week": self.reports("week"),
                "month": self.reports("month"),
            },
            "server_functions": [
                {"name": "用户信息维护", "status": "已覆盖", "evidence": f"{len(users)} 个账号，含管理员/服务器端/普通用户角色"},
                {"name": "车辆排队号码生成", "status": "已覆盖", "evidence": f"快充 F{queue_numbers['F']}，慢充 T{queue_numbers['T']}，批量 B{queue_numbers['B']}"},
                {"name": "调度策略生成", "status": "已覆盖", "evidence": f"当前模式 {self.state['config'].get('dispatch_mode')}，故障策略 {self.state['config'].get('fault_strategy')}"},
                {"name": "计费", "status": "已覆盖", "evidence": f"{len(bills)} 张详单，累计 {_round2(total_fee)} 元"},
                {"name": "充电桩监控", "status": "已覆盖", "evidence": f"{len(piles)} 个充电桩，{sum(1 for pile in piles if pile['fault'])} 个故障"},
                {"name": "数据统计", "status": "已覆盖", "evidence": "支持日、周、月报表和充电桩累计指标"},
            ],
        }

    def _pile_view(self, pile: dict[str, Any]) -> dict[str, Any]:
        current = self.state["requests"].get(pile["queue"][0]) if pile["queue"] else None
        if pile["fault"]:
            status = "故障"
        elif not pile["enabled"]:
            status = "关闭"
        elif current and current["status"] == STATUS_CHARGING:
            status = "正在充电"
        else:
            status = "空闲" if not pile["queue"] else "正常可用"
        stats = pile["stats"]
        return {
            "id": pile["id"],
            "mode": pile["mode"],
            "mode_label": MODE_LABEL[pile["mode"]],
            "enabled": pile["enabled"],
            "fault": pile["fault"],
            "status": status,
            "current_car": current["car_id"] if current else "",
            "queue_len": len(pile["queue"]),
            "free_slots": int(self.state["config"]["charging_queue_len"]) - len(pile["queue"]),
            "stats": {
                "sessions": stats["sessions"],
                "duration_minutes": _round2(stats["duration_minutes"]),
                "duration_hours": _round2(stats["duration_minutes"] / 60.0),
                "kwh": _round2(stats["kwh"]),
                "charge_fee": _round2(stats["charge_fee"]),
                "service_fee": _round2(stats["service_fee"]),
                "total_fee": _round2(stats["total_fee"]),
            },
            "queue": [self._request_summary(self.state["requests"][rid]) for rid in pile["queue"]],
            "planned_queue": [self._request_summary(self.state["requests"][rid]) for rid in self.state.get("batch_backlog", {}).get(pile["id"], [])],
        }

    def _batch_view(self) -> dict[str, Any]:
        waiting_count = len(self.state["waiting"].get("B", []))
        backlog_count = sum(len(queue) for queue in self.state.get("batch_backlog", {}).values())
        batch = copy.deepcopy(self.state.get("batch", {}))
        batch.setdefault("required_vehicle_count", self._batch_required_count())
        batch["current_vehicle_count"] = waiting_count if not batch.get("active_id") else batch.get("current_vehicle_count", 0)
        batch["waiting_count"] = waiting_count
        batch["backlog_count"] = backlog_count
        return batch

    def reports(self, period: str = "day") -> list[dict[str, Any]]:
        groups: dict[tuple[str, str], dict[str, Any]] = {}
        for bill in self.state["bills"]:
            if bill["pile_id"] == "-":
                continue
            day = int(math.floor(bill["stop_minute"] / 1440))
            if period == "week":
                bucket = f"第{day // 7 + 1}周"
            elif period == "month":
                bucket = f"第{day // 30 + 1}月"
            else:
                bucket = f"第{day + 1}天"
            key = (bucket, bill["pile_id"])
            row = groups.setdefault(key, {
                "period": bucket,
                "pile_id": bill["pile_id"],
                "sessions": 0,
                "duration_minutes": 0.0,
                "kwh": 0.0,
                "charge_fee": 0.0,
                "service_fee": 0.0,
                "total_fee": 0.0,
            })
            row["sessions"] += 1
            row["duration_minutes"] += bill["duration_minutes"]
            row["kwh"] += bill["charged_kwh"]
            row["charge_fee"] += bill["charge_fee"]
            row["service_fee"] += bill["service_fee"]
            row["total_fee"] += bill["total_fee"]
        rows = []
        for row in groups.values():
            item = dict(row)
            item["duration_hours"] = _round2(item["duration_minutes"] / 60.0)
            for key in ("duration_minutes", "kwh", "charge_fee", "service_fee", "total_fee"):
                item[key] = _round2(item[key])
            rows.append(item)
        rows.sort(key=lambda r: (r["period"], queue_sort_key(r["pile_id"])))
        return rows

    def parse_event(self, event: str) -> tuple[str, str, str, float]:
        body = event.strip()
        if body.startswith("(") and body.endswith(")"):
            body = body[1:-1]
        parts = [p.strip() for p in body.split(",")]
        if len(parts) != 4:
            raise ServiceError("验收事件格式应为 (A,V1,T,40)")
        category, target, code, value = parts
        return category.upper(), target, code.upper(), float(value)

    def execute_event(self, event: str, clock: str | None = None) -> dict[str, Any]:
        event_first_at_boundary = False
        if clock:
            target = parse_clock(clock)
            current_day = math.floor(self.now_minute() / 1440)
            absolute = current_day * 1440 + target
            if absolute < self.now_minute() - 1e-9:
                absolute += 1440
            event_first_at_boundary = self.state["config"].get("event_order", "advance_first") == "event_first"
            self._advance_to(absolute, complete_at_target=not event_first_at_boundary)
        else:
            self._sync_clock()
        category, target, code, value = self.parse_event(event)
        result_message = "执行成功"
        try:
            if category == "A":
                user = self.ensure_demo_user(target)
                if code in {"F", "T"}:
                    self.create_request(user["username"], code, value)
                elif code == "O":
                    self.cancel_or_end(user["username"], "用户结束")
                else:
                    raise ServiceError("A 类事件只支持 F/T/O")
            elif category == "B":
                if code != "O":
                    raise ServiceError("B 类事件第三项应为 O")
                self.set_pile_action(target, "recover" if int(value) == 1 else "fault")
            elif category == "C":
                user_name = self._user_by_car(target)
                if not user_name:
                    raise ServiceError("车辆不存在，无法修改请求")
                if code not in {"F", "T", "O"}:
                    raise ServiceError("C 类事件第三项应为 F/T/O")
                mode = None if code == "O" else code
                amount = None if math.isclose(value, -1.0, abs_tol=1e-9) else value
                if mode is None and amount is None:
                    raise ServiceError("C 类事件至少需要修改充电模式或请求电量")
                self.modify_request(user_name, mode=mode, requested_kwh=amount)
            else:
                raise ServiceError("事件类型只支持 A/B/C")
        except ServiceError as exc:
            result_message = f"执行失败：{exc.message}"
        if event_first_at_boundary:
            self._complete_due_charging()
        snapshot = self.make_snapshot(event, result_message)
        self.state["demo"]["snapshots"].append(snapshot)
        self._save()
        return snapshot

    def load_demo_template(self, filename: str, content_base64: str) -> dict[str, Any]:
        if not content_base64:
            raise ServiceError("请上传验收用例 xlsx 文件")
        if "," in content_base64 and content_base64.split(",", 1)[0].startswith("data:"):
            content_base64 = content_base64.split(",", 1)[1]
        try:
            content = base64.b64decode(content_base64)
        except Exception as exc:
            raise ServiceError(f"验收表内容不是有效的 base64：{exc}") from exc
        if not content.startswith(b"PK"):
            raise ServiceError("请上传 .xlsx 格式的验收用例表")
        parsed = self._parse_acceptance_template(content)
        clean_filename = Path(filename or "自定义验收用例.xlsx").name
        self.state["demo_template"] = {
            "filename": clean_filename,
            "content_base64": base64.b64encode(content).decode("ascii"),
            "events": parsed["events"],
        }
        self.demo_reset()
        return {
            "template": self._demo_template_summary(),
            "events": self.demo_events(),
            "state": self.get_state(),
        }

    def reset_demo_template(self) -> dict[str, Any]:
        self.state["demo_template"] = default_demo_template()
        self.demo_reset()
        return {
            "template": self._demo_template_summary(),
            "events": self.demo_events(),
            "state": self.get_state(),
        }

    def _demo_template_summary(self) -> dict[str, Any]:
        template = self.state.get("demo_template", default_demo_template())
        return {
            "filename": template.get("filename", "作业验收用例.xlsx"),
            "custom": bool(template.get("content_base64")),
            "event_count": len(self._demo_event_rows()),
        }

    def _parse_acceptance_template(self, content: bytes) -> dict[str, Any]:
        try:
            with zipfile.ZipFile(io.BytesIO(content), "r") as source:
                sheet_path = self._acceptance_sheet_path(source)
                shared = self._xlsx_shared_strings(source)
                sheet_xml = ET.fromstring(source.read(sheet_path))
        except zipfile.BadZipFile as exc:
            raise ServiceError("验收用例表不是有效的 xlsx 文件") from exc
        events: list[dict[str, Any]] = []
        ns = {"m": MAIN_XLSX_NS}
        for row in sheet_xml.findall("m:sheetData/m:row", ns):
            row_number = int(row.attrib.get("r", "0") or 0)
            event_text = self._xlsx_cell_text(row, "B", shared).strip()
            if not event_text.startswith("(") or not event_text.endswith(")"):
                continue
            try:
                self.parse_event(event_text)
            except ServiceError as exc:
                raise ServiceError(f"第 {row_number} 行事件格式错误：{exc.message}") from exc
            time_text = self._xlsx_cell_text(row, "A", shared).strip()
            clock = self._normalize_template_time(time_text)
            events.append({"time": clock, "event": event_text, "row": row_number})
        if not events:
            raise ServiceError("验收用例表中未识别到事件，请确认“测试用例”工作表 A/B 列格式")
        events.sort(key=lambda item: (parse_clock(item["time"]), item["row"]))
        return {"events": events, "sheet_path": sheet_path}

    def _acceptance_sheet_path(self, source: zipfile.ZipFile) -> str:
        workbook = ET.fromstring(source.read("xl/workbook.xml"))
        rels = ET.fromstring(source.read("xl/_rels/workbook.xml.rels"))
        rel_map = {rel.attrib["Id"]: rel.attrib["Target"] for rel in rels}
        ns = {"m": MAIN_XLSX_NS}
        sheets = workbook.find("m:sheets", ns)
        if sheets is None:
            raise ServiceError("验收用例模板缺少工作表")
        fallback = None
        for sheet in sheets:
            rid = sheet.attrib[f"{{{REL_XLSX_NS}}}id"]
            target = rel_map[rid].lstrip("/")
            if not target.startswith("xl/"):
                target = f"xl/{target}"
            if fallback is None:
                fallback = target
            if sheet.attrib.get("name") == "测试用例":
                return target
        if fallback:
            return fallback
        raise ServiceError("验收用例模板中缺少“测试用例”工作表")

    def _xlsx_shared_strings(self, source: zipfile.ZipFile) -> list[str]:
        if "xl/sharedStrings.xml" not in source.namelist():
            return []
        root = ET.fromstring(source.read("xl/sharedStrings.xml"))
        ns = {"m": MAIN_XLSX_NS}
        return [
            "".join((text.text or "") for text in item.iter(f"{{{MAIN_XLSX_NS}}}t"))
            for item in root.findall("m:si", ns)
        ]

    def _xlsx_cell_text(self, row: ET.Element, column: str, shared: list[str]) -> str:
        cell_ref_prefix = column.upper()
        for cell in row.findall(f"{{{MAIN_XLSX_NS}}}c"):
            ref = cell.attrib.get("r", "")
            if ref.rstrip("0123456789") != cell_ref_prefix:
                continue
            if cell.attrib.get("t") == "inlineStr":
                return "".join((text.text or "") for text in cell.iter(f"{{{MAIN_XLSX_NS}}}t"))
            value_node = cell.find(f"{{{MAIN_XLSX_NS}}}v")
            if value_node is None:
                return ""
            value = value_node.text or ""
            if cell.attrib.get("t") == "s":
                try:
                    return shared[int(value)]
                except (ValueError, IndexError):
                    return ""
            return value
        return ""

    def _normalize_template_time(self, value: str) -> str:
        if not value:
            raise ServiceError("事件行缺少时间")
        raw = value.strip()
        try:
            number = float(raw)
            if 0 <= number < 2:
                return format_clock((number % 1) * 1440, with_seconds=False)
        except ValueError:
            pass
        normalized = raw.replace("：", ":")
        if "+" in normalized:
            normalized = normalized.split("+", 1)[0]
        try:
            return format_clock(parse_clock(normalized), with_seconds=False)
        except Exception as exc:
            raise ServiceError(f"无法识别验收事件时间：{value}") from exc

    def _demo_event_rows(self) -> list[dict[str, Any]]:
        events = self.state.get("demo_template", {}).get("events")
        if isinstance(events, list) and events:
            return [
                {"time": str(item["time"]), "event": str(item["event"]), "row": int(item.get("row", 3 + index * 3))}
                for index, item in enumerate(events)
                if item.get("time") and item.get("event")
            ]
        return copy.deepcopy(default_demo_template()["events"])

    def demo_events(self) -> list[dict[str, Any]]:
        executed = self._executed_demo_indices()
        return [
            {"index": i, "time": item["time"], "event": item["event"], "row": item.get("row"), "executed": i in executed}
            for i, item in enumerate(self._demo_event_rows())
        ]

    def demo_step(self, index: int | None = None) -> dict[str, Any]:
        events = self._demo_event_rows()
        if index is None:
            self._sync_demo_index()
            index = int(self.state["demo"]["index"])
        if index < 0 or index >= len(events):
            raise ServiceError("验收事件已全部执行")
        if index in self._executed_demo_indices():
            raise ServiceError("该验收事件已执行")
        item = events[index]
        snapshot = self.execute_event(item["event"], item["time"])
        self._mark_demo_event(index)
        self._save()
        return snapshot

    def demo_run_all(self) -> list[dict[str, Any]]:
        snapshots = []
        self._sync_demo_index()
        while int(self.state["demo"]["index"]) < len(self._demo_event_rows()):
            snapshots.append(self.demo_step())
        return snapshots

    def demo_run_range(self, start_time: str, end_time: str) -> list[dict[str, Any]]:
        start_minute = parse_clock(start_time or "00:00")
        end_minute = parse_clock(end_time or "23:59:59")
        if end_minute < start_minute:
            raise ServiceError("结束时间不能早于开始时间")
        executed = self._executed_demo_indices()
        indices = [
            index
            for index, item in enumerate(self._demo_event_rows())
            if start_minute <= parse_clock(item["time"]) <= end_minute and index not in executed
        ]
        if not indices:
            raise ServiceError("该时间范围内没有可执行的未完成事件")
        snapshots = []
        for index in indices:
            snapshots.append(self.demo_step(index))
        return snapshots

    def _executed_demo_indices(self) -> set[int]:
        return {int(index) for index in self.state.get("demo", {}).get("executed_indices", [])}

    def _sync_demo_index(self) -> None:
        executed = self._executed_demo_indices()
        index = 0
        total = len(self._demo_event_rows())
        while index < total and index in executed:
            index += 1
        self.state["demo"]["index"] = index

    def _mark_demo_event(self, index: int) -> None:
        executed = self._executed_demo_indices()
        executed.add(index)
        self.state["demo"]["executed_indices"] = sorted(executed)
        self._sync_demo_index()

    def demo_extension_single(self) -> dict[str, Any]:
        self.reset_system(keep_config=False, start_time="06:00", preserve_users=True)
        self.state["config"]["dispatch_mode"] = "single"
        self.state["config"]["charging_queue_len"] = 2
        for pile in self.state["piles"].values():
            pile["enabled"] = False
        scenarios = [
            ("S1", "F", 90), ("S2", "F", 10), ("S3", "F", 70), ("S4", "F", 20),
            ("S5", "T", 40), ("S6", "T", 5), ("S7", "T", 35), ("S8", "T", 15),
        ]
        for car_id, mode, amount in scenarios:
            user = self.ensure_demo_user(car_id)
            self.create_request(user["username"], mode, amount)
        for pile in self.state["piles"].values():
            pile["enabled"] = True
        self._dispatch_all()
        snapshot = self.make_snapshot("EXT-SINGLE", "单次扩展调度演示已生成")
        self.state["demo"]["snapshots"].append(snapshot)
        self._save()
        return {"snapshot": snapshot, "state": self.get_state()}

    def demo_extension_batch(self) -> dict[str, Any]:
        self.reset_system(keep_config=False, start_time="06:00", preserve_users=True)
        self.state["config"]["dispatch_mode"] = "batch"
        amounts = [85, 25, 60, 35, 95, 20, 75, 45, 55, 30, 100, 40, 65, 15, 90, 50, 70, 10, 80, 22, 58, 33, 88, 42, 68]
        required = self._batch_required_count()
        for index in range(required):
            car_id = f"X{index + 1}"
            user = self.ensure_demo_user(car_id)
            self.create_batch_request(user["username"], amounts[index % len(amounts)])
        self._save()
        return {"batch": self._batch_view(), "state": self.get_state()}

    def demo_reset(self) -> dict[str, Any]:
        events = self._demo_event_rows()
        start_time = events[0]["time"] if events else "06:00"
        event_order = self.state["config"].get("event_order", "advance_first")
        self.reset_system(keep_config=False, start_time=start_time, preserve_users=True)
        self.state["config"]["event_order"] = event_order
        self.state["config"]["fault_strategy"] = "priority"
        self.state["config"]["dispatch_mode"] = "normal"
        self.state["config"]["time_speed"] = 10.0
        self.state["demo"] = {"index": 0, "snapshots": [], "executed_indices": []}
        self._save()
        return self.get_state()

    def make_snapshot(self, event: str = "", message: str = "") -> dict[str, Any]:
        row = {
            "时刻": format_clock(self.now_minute()),
            "事件": event,
            "结果": message,
            "等候区": self._waiting_snapshot(),
        }
        fast = sorted([p for p in self.state["piles"].values() if p["mode"] == "F"], key=lambda p: queue_sort_key(p["id"]))
        trickle = sorted([p for p in self.state["piles"].values() if p["mode"] == "T"], key=lambda p: queue_sort_key(p["id"]))
        for index, pile in enumerate(fast, 1):
            row[f"快充{index}"] = self._pile_current_snapshot(pile)
            row[f"快充{index}_队列"] = self._pile_template_slots(pile)
        for index, pile in enumerate(trickle, 1):
            row[f"慢充{index}"] = self._pile_current_snapshot(pile)
            row[f"慢充{index}_队列"] = self._pile_template_slots(pile)
        row["完整队列"] = " | ".join(f"{pile['id']}:{self._pile_queue_snapshot(pile)}" for pile in fast + trickle)
        return row

    def _pile_current_snapshot(self, pile: dict[str, Any]) -> str:
        if not pile["queue"]:
            return "-"
        req = self.state["requests"][pile["queue"][0]]
        if req["status"] != STATUS_CHARGING:
            return "-"
        return f"({req['car_id']},{req['session_kwh']:.2f},{req['session_total_fee']:.2f})"

    def _pile_template_slots(self, pile: dict[str, Any]) -> list[str]:
        max_len = int(self.state["config"]["charging_queue_len"])
        slots = []
        for req_id in pile["queue"][:max_len]:
            req = self.state["requests"][req_id]
            slots.append(f"({req['car_id']},{req.get('session_kwh', 0.0):.2f},{req.get('session_total_fee', 0.0):.2f})")
        while len(slots) < max_len:
            slots.append("-")
        return slots[:max_len]

    def _pile_queue_snapshot(self, pile: dict[str, Any]) -> str:
        if not pile["queue"]:
            return "-"
        parts = []
        for req_id in pile["queue"]:
            req = self.state["requests"][req_id]
            parts.append(f"({req['car_id']},{req['queue_number']},{req['remaining_kwh']:.2f},{req['status']})")
        return "-".join(parts)

    def _waiting_snapshot(self) -> str:
        waiting_ids = []
        for mode in ("F", "T", "B"):
            waiting_ids.extend(self.state["waiting"].get(mode, []))
        waiting_ids.sort(key=lambda rid: self.state["requests"][rid].get("waiting_enter_minute", 0.0))
        if not waiting_ids:
            return "-"
        return "-".join(
            f"({self.state['requests'][rid]['car_id']},{self.state['requests'][rid]['mode']},{self.state['requests'][rid]['requested_kwh']:.2f})"
            for rid in waiting_ids
        )

    def snapshots_csv(self) -> str:
        columns = ["时刻", "事件", "快充1", "快充2", "慢充1", "慢充2", "慢充3", "等候区", "结果", "完整队列"]
        output = io.StringIO()
        writer = csv.DictWriter(output, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for row in self.state["demo"]["snapshots"]:
            writer.writerow(row)
        return output.getvalue()

    def snapshots_xlsx(self) -> bytes:
        snapshots = self.state["demo"]["snapshots"]
        if not snapshots:
            raise ServiceError("暂无验收快照，无法导出验收用例表")
        template_bytes = self._demo_template_bytes()
        events = self._demo_event_rows()

        ET.register_namespace("", MAIN_XLSX_NS)
        ET.register_namespace("r", REL_XLSX_NS)
        ET.register_namespace("x14ac", AC_XLSX_NS)
        ns = {"m": MAIN_XLSX_NS}

        with zipfile.ZipFile(io.BytesIO(template_bytes), "r") as source:
            sheet_path = self._acceptance_sheet_path(source)
            sheet_xml = ET.fromstring(source.read(sheet_path))
            sheet_data = sheet_xml.find("m:sheetData", ns)
            if sheet_data is None:
                raise ServiceError("验收用例模板缺少 sheetData")
            row_map = {int(row.attrib["r"]): row for row in sheet_data.findall("m:row", ns)}

            for index, event in enumerate(events):
                start_row = int(event.get("row", 3 + index * 3))
                snapshot = snapshots[index] if index < len(snapshots) else None
                if snapshot:
                    for col, name in zip(("C", "D", "E", "F", "G"), ("快充1", "快充2", "慢充1", "慢充2", "慢充3")):
                        slots = self._snapshot_template_slots(snapshot, name)
                        for offset in range(3):
                            row = self._get_or_create_xlsx_row(sheet_data, row_map, start_row + offset)
                            self._set_xlsx_cell_text(row, col, slots[offset])
                    waiting = snapshot.get("等候区", "")
                    self._set_xlsx_cell_text(self._get_or_create_xlsx_row(sheet_data, row_map, start_row), "H", "" if waiting == "-" else waiting)
                    for offset in (1, 2):
                        self._set_xlsx_cell_text(self._get_or_create_xlsx_row(sheet_data, row_map, start_row + offset), "H", "")
                else:
                    for offset in range(3):
                        for col in ("C", "D", "E", "F", "G", "H"):
                            self._set_xlsx_cell_text(self._get_or_create_xlsx_row(sheet_data, row_map, start_row + offset), col, "")

            rendered_sheet = ET.tostring(sheet_xml, encoding="utf-8", xml_declaration=True)
            output = io.BytesIO()
            with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
                for item in source.infolist():
                    data = rendered_sheet if item.filename == sheet_path else source.read(item.filename)
                    target.writestr(item, data)
            return output.getvalue()

    def _demo_template_bytes(self) -> bytes:
        content_base64 = self.state.get("demo_template", {}).get("content_base64", "")
        if content_base64:
            return base64.b64decode(content_base64)
        if not DEFAULT_TEMPLATE_PATH.exists():
            raise ServiceError("验收用例模板不存在")
        return DEFAULT_TEMPLATE_PATH.read_bytes()

    def _snapshot_template_slots(self, snapshot: dict[str, Any], pile_name: str) -> list[str]:
        slots = snapshot.get(f"{pile_name}_队列")
        if isinstance(slots, list):
            padded = [str(item or "-") for item in slots[:3]]
            while len(padded) < 3:
                padded.append("-")
            return padded
        first = snapshot.get(pile_name) or "-"
        return [str(first), "-", "-"]

    def _set_xlsx_cell_text(self, row: ET.Element, column: str, value: str) -> None:
        cell_ref = f"{column}{row.attrib['r']}"
        cell = None
        main_ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        for candidate in row.findall(f"{{{main_ns}}}c"):
            if candidate.attrib.get("r") == cell_ref:
                cell = candidate
                break
        if cell is None:
            cell = ET.SubElement(row, f"{{{main_ns}}}c", {"r": cell_ref})
        for child in list(cell):
            cell.remove(child)
        if value == "":
            cell.attrib.pop("t", None)
            return
        cell.attrib["t"] = "inlineStr"
        inline = ET.SubElement(cell, f"{{{main_ns}}}is")
        text = ET.SubElement(inline, f"{{{main_ns}}}t")
        text.text = str(value)

    def _get_or_create_xlsx_row(self, sheet_data: ET.Element, row_map: dict[int, ET.Element], row_number: int) -> ET.Element:
        if row_number in row_map:
            return row_map[row_number]
        row = ET.Element(f"{{{MAIN_XLSX_NS}}}row", {"r": str(row_number)})
        inserted = False
        for index, existing in enumerate(list(sheet_data)):
            try:
                existing_number = int(existing.attrib.get("r", "0"))
            except ValueError:
                continue
            if existing_number > row_number:
                sheet_data.insert(index, row)
                inserted = True
                break
        if not inserted:
            sheet_data.append(row)
        row_map[row_number] = row
        return row
