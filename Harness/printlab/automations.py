"""Automation engine for BambuLab Studio (event, schedule, interval & threshold rules).

Persists rules in `Context/automations.json` and execution logs/state in `Runtime/automations/`.
Reuses existing Direct LAN P1S MQTT controls, camera snapshots, filament library, SD card history,
and AstrBot WeChat push (`print_guard.push_to_astrbot`). Strictly never triggers physical print starts.
"""
from __future__ import annotations

import datetime as dt
import logging
import secrets
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from . import core, filament_library, lan_camera, lan_history, lan_printer, print_guard

log = logging.getLogger("printlab.automations")

DEFAULT_TZ_OFFSET_HOURS = 8  # Asia/Shanghai
TICK_SECONDS = 20.0
SD_CHECK_MIN_INTERVAL_SECONDS = 1800.0  # Poll SD card usage at most every 30 min
MAX_LOGS = 120

TRIGGER_TYPES = {
    "print_started": "打印开始",
    "print_finished": "打印完成",
    "print_paused": "打印暂停",
    "print_failed": "打印异常 / HMS 告警",
    "progress_reached": "打印进度达到指定%",
    "layer_reached": "打印到达指定层数",
    "bed_cooled": "完工后热床冷却到位",
    "nozzle_temp_high": "喷嘴温度超过阈值",
    "printing_interval": "打印中定时循环",
    "daily_schedule": "每日定时",
    "filament_low": "单卷耗材不足",
    "stock_low": "材质库存不足",
    "ams_humidity_high": "AMS 湿度过高",
    "sdcard_usage_high": "SD 卡空间占用过高",
}

ACTION_TYPES = {
    "delay": "延迟等待",
    "wechat_notify": "微信推送提醒",
    "webhook": "自定义 Webhook 推送",
    "chamber_light": "机箱照明灯控制",
    "print_speed": "切换打印速度档位",
    "fan_speed": "调节打印机风扇",
    "set_bed_temp": "设置热床目标温度",
    "set_nozzle_temp": "设置喷嘴目标温度",
    "pause_print": "暂停当前打印",
    "sync_ams": "同步 AMS 耗材库",
    "sd_cleanup": "清理 SD 卡旧文件",
}

_worker_lock = threading.Lock()
_delayed_jobs: dict[str, dict[str, Any]] = {}
_worker_state: dict[str, Any] = {
    "started": False,
    "last_tick_at": None,
    "last_gcode_state": None,
    "last_hms_count": 0,
    "last_sd_check_mono": 0.0,
    "last_sd_total_bytes": None,
    "last_error": None,
    "active_print_name": None,
    "active_print_trays": [],
    "active_print_max_progress": 0,
    "awaiting_bed_cool": False,
    "last_finished_task": None,
}


def _rules_path() -> Path:
    return core.ROOT / "Context/automations.json"


def _logs_path() -> Path:
    return core.ROOT / "Runtime/automations/logs.json"


def _runtime_state_path() -> Path:
    return core.ROOT / "Runtime/automations/state.json"


def _local_now(tz_offset_hours: int = DEFAULT_TZ_OFFSET_HOURS) -> dt.datetime:
    tz = dt.timezone(dt.timedelta(hours=int(tz_offset_hours)))
    return dt.datetime.now(tz)


def _starter_rules() -> list[dict]:
    now = core.now()
    return [
        {
            "id": "auto-print-finished",
            "name": "打印完成微信图文提醒",
            "description": "当 P1S 完成打印任务时，自动抓拍成品照片并推送微信提醒。",
            "enabled": True,
            "trigger": {"type": "print_finished"},
            "actions": [
                {
                    "type": "wechat_notify",
                    "attach_camera": True,
                    "message": "✅ 打印已完成：{task}\n当前层数：{layer}｜喷嘴 {nozzle}°C｜热床 {bed}°C\n时间：{time}",
                }
            ],
            "cooldown_seconds": 60,
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "auto-print-started",
            "name": "打印开始微信提醒",
            "description": "当 P1S 启动新任务时，抓拍首层准备画面并通知微信。",
            "enabled": True,
            "trigger": {"type": "print_started"},
            "actions": [
                {
                    "type": "wechat_notify",
                    "attach_camera": True,
                    "message": "🚀 打印已开始：{task}\n总层数：{layer}｜喷嘴 {nozzle}°C｜热床 {bed}°C\n时间：{time}",
                }
            ],
            "cooldown_seconds": 60,
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "auto-printing-progress",
            "name": "打印中每 30 分钟发进度照片",
            "description": "仅在打印进行中按间隔发送实时画面与剩余时间，空闲时自动静默。",
            "enabled": False,
            "trigger": {"type": "printing_interval", "interval_seconds": 1800},
            "actions": [
                {
                    "type": "wechat_notify",
                    "attach_camera": True,
                    "message": "📸 打印进度播报：{task}\n进度：{progress}%（{layer}）｜预计剩余 {remaining_min} 分钟\n喷嘴 {nozzle}°C｜热床 {bed}°C",
                }
            ],
            "cooldown_seconds": 60,
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "auto-night-light-off",
            "name": "每天 23:00 自动关闭机箱灯",
            "description": "夜间空闲时自动关闭 P1S 机箱照明灯，省电且避免夜间刺眼。",
            "enabled": False,
            "trigger": {"type": "daily_schedule", "time": "23:00", "only_when_idle": True, "tz_offset_hours": 8},
            "actions": [{"type": "chamber_light", "on": False}],
            "cooldown_seconds": 3600,
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "auto-filament-low",
            "name": "单卷耗材余量不足提醒",
            "description": "当耗材库中在用料卷剩余低于 150g 或 15% 时，发送微信提醒（每卷 24 小时内仅提醒一次）。",
            "enabled": True,
            "trigger": {"type": "filament_low", "threshold_grams": 150, "threshold_percent": 15},
            "actions": [
                {
                    "type": "wechat_notify",
                    "attach_camera": False,
                    "message": "🧵 耗材余量预警\n{reason}\n建议提前备料或拆封备用库存。",
                }
            ],
            "cooldown_seconds": 86400,
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "auto-sdcard-full",
            "name": "SD 卡存储空间过高提醒",
            "description": "当 P1S SD 卡打印缓存与延时摄影总占用超过 6 GB 时，发送微信提醒清理。",
            "enabled": True,
            "trigger": {"type": "sdcard_usage_high", "max_gb": 6.0},
            "actions": [
                {
                    "type": "wechat_notify",
                    "attach_camera": False,
                    "message": "💾 P1S SD 卡空间提醒\n{reason}\n可前往「打印历史」批量清理旧文件或延时视频。",
                }
            ],
            "cooldown_seconds": 86400,
            "created_at": now,
            "updated_at": now,
        },
    ]


def _load_rules_doc() -> dict:
    p = _rules_path()
    if not p.is_file():
        doc = {"schema_version": 1, "updated_at": core.now(), "rules": _starter_rules()}
        p.parent.mkdir(parents=True, exist_ok=True)
        core.write_json(p, doc)
        return doc
    data = core.read_json(p, {})
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        doc = {"schema_version": 1, "updated_at": core.now(), "rules": _starter_rules()}
        core.write_json(p, doc)
        return doc
    return data


def _save_rules_doc(doc: dict) -> dict:
    doc["updated_at"] = core.now()
    core.write_json(_rules_path(), doc)
    return doc


def _read_logs() -> list[dict]:
    data = core.read_json(_logs_path(), [])
    return data if isinstance(data, list) else []


def _append_log(entry: dict) -> None:
    with core.lock("automations-logs"):
        rows = _read_logs()
        rows.insert(0, entry)
        del rows[MAX_LOGS:]
        core.write_json(_logs_path(), rows)


def clear_logs() -> dict:
    with core.lock("automations-logs"):
        core.write_json(_logs_path(), [])
    return {"cleared": True, "print_authorized": False}


def _read_state() -> dict:
    data = core.read_json(_runtime_state_path(), {"last_fired": {}, "last_daily": {}, "last_started": {}, "task_once": {}})
    if not isinstance(data, dict):
        return {"last_fired": {}, "last_daily": {}, "last_started": {}, "task_once": {}}
    data.setdefault("last_fired", {})
    data.setdefault("last_daily", {})
    data.setdefault("last_started", {})
    data.setdefault("task_once", {})
    return data


def _save_state(state: dict) -> None:
    core.write_json(_runtime_state_path(), state)


def _validate_trigger(trigger: dict) -> dict:
    if not isinstance(trigger, dict):
        raise core.WorkflowError("触发条件格式无效")
    ttype = str(trigger.get("type") or "").strip()
    if ttype not in TRIGGER_TYPES:
        raise core.WorkflowError(f"不支持的触发类型：{ttype}")
    out: dict[str, Any] = {"type": ttype}
    if ttype == "printing_interval":
        sec = int(trigger.get("interval_seconds") or 1800)
        if sec < 30 or sec > 86400:
            raise core.WorkflowError("打印中定时循环间隔必须在 30 秒到 24 小时之间")
        out["interval_seconds"] = sec
    elif ttype == "daily_schedule":
        hhmm = str(trigger.get("time") or "23:00").strip()
        parts = hhmm.split(":")
        if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
            raise core.WorkflowError("定时时间格式必须为 HH:MM，例如 23:00")
        hh, mm = int(parts[0]), int(parts[1])
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise core.WorkflowError("定时时间超出有效范围（00:00 - 23:59）")
        out["time"] = f"{hh:02d}:{mm:02d}"
        out["only_when_idle"] = bool(trigger.get("only_when_idle", False))
        out["tz_offset_hours"] = int(trigger.get("tz_offset_hours", DEFAULT_TZ_OFFSET_HOURS))
        if isinstance(trigger.get("days_of_week"), list) and trigger["days_of_week"]:
            days = sorted({int(d) for d in trigger["days_of_week"] if 1 <= int(d) <= 7})
            if days:
                out["days_of_week"] = days
    elif ttype == "filament_low":
        out["threshold_grams"] = max(10, min(900, int(trigger.get("threshold_grams") or 150)))
        out["threshold_percent"] = max(1, min(80, int(trigger.get("threshold_percent") or 15)))
    elif ttype == "stock_low":
        out["material"] = str(trigger.get("material") or "PLA").strip() or "PLA"
        out["min_spools"] = max(1, min(50, int(trigger.get("min_spools") or 2)))
    elif ttype == "ams_humidity_high":
        out["max_humidity_percent"] = max(15, min(90, int(trigger.get("max_humidity_percent") or 40)))
    elif ttype == "sdcard_usage_high":
        gb = float(trigger.get("max_gb") or 6.0)
        if gb < 0.2 or gb > 256.0:
            raise core.WorkflowError("SD 卡容量告警阈值需在 0.2 GB 到 256 GB 之间")
        out["max_gb"] = round(gb, 2)
    elif ttype == "progress_reached":
        pct = int(trigger.get("target_percent") or 50)
        if not (1 <= pct <= 99):
            raise core.WorkflowError("目标进度百分比需在 1% 到 99% 之间")
        out["target_percent"] = pct
    elif ttype == "layer_reached":
        layer = int(trigger.get("target_layer") or 3)
        if not (1 <= layer <= 50000):
            raise core.WorkflowError("目标层数需在 1 到 50000 之间")
        out["target_layer"] = layer
    elif ttype == "bed_cooled":
        temp = int(trigger.get("max_bed_temp") or 35)
        if not (15 <= temp <= 70):
            raise core.WorkflowError("热床冷却目标温度需在 15°C 到 70°C 之间")
        out["max_bed_temp"] = temp
    elif ttype == "nozzle_temp_high":
        temp = int(trigger.get("min_nozzle_temp") or 260)
        if not (50 <= temp <= 310):
            raise core.WorkflowError("喷嘴温度阈值需在 50°C 到 310°C 之间")
        out["min_nozzle_temp"] = temp
    return out


def _validate_hhmm(raw: str, label: str) -> str:
    hhmm = str(raw or "").strip()
    parts = hhmm.split(":")
    if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
        raise core.WorkflowError(f"{label}格式必须为 HH:MM，例如 22:00")
    hh, mm = int(parts[0]), int(parts[1])
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise core.WorkflowError(f"{label}超出有效范围（00:00 - 23:59）")
    return f"{hh:02d}:{mm:02d}"


def _validate_conditions(conditions: dict | None) -> dict:
    if not conditions or not isinstance(conditions, dict):
        return {}
    out: dict[str, Any] = {}
    tw = conditions.get("time_window")
    if isinstance(tw, dict) and (tw.get("start") or tw.get("end")):
        out["time_window"] = {
            "start": _validate_hhmm(tw.get("start") or "00:00", "生效起始时间"),
            "end": _validate_hhmm(tw.get("end") or "23:59", "生效结束时间"),
        }
    pstate = str(conditions.get("printer_state") or "any").strip().lower()
    if pstate not in {"any", "printing", "idle"}:
        raise core.WorkflowError("设备状态条件仅支持 any / printing / idle")
    if pstate != "any":
        out["printer_state"] = pstate
    return out


def _conditions_match(conditions: dict | None, *, cur_gstate: str | None, local_dt: dt.datetime) -> bool:
    if not conditions or not isinstance(conditions, dict):
        return True
    pstate = str(conditions.get("printer_state") or "any").lower()
    if pstate == "printing" and cur_gstate not in {"RUNNING", "PAUSE", "PREPARE"}:
        return False
    if pstate == "idle" and cur_gstate in {"RUNNING", "PAUSE", "PREPARE"}:
        return False
    tw = conditions.get("time_window")
    if isinstance(tw, dict) and tw.get("start") and tw.get("end"):
        cur_m = local_dt.hour * 60 + local_dt.minute
        sh, sm = [int(x) for x in str(tw["start"]).split(":")]
        eh, em = [int(x) for x in str(tw["end"]).split(":")]
        start_m = sh * 60 + sm
        end_m = eh * 60 + em
        if start_m <= end_m:
            if not (start_m <= cur_m <= end_m):
                return False
        else:
            # Overnight window, e.g. 22:00 -> 07:00
            if not (cur_m >= start_m or cur_m <= end_m):
                return False
    return True


def _validate_actions(actions: list[dict]) -> list[dict]:
    if not isinstance(actions, list) or not actions:
        raise core.WorkflowError("请至少配置一个执行动作")
    if len(actions) > 12:
        raise core.WorkflowError("单条自动化最多配置 12 个动作")
    cleaned: list[dict] = []
    for raw in actions:
        if not isinstance(raw, dict):
            raise core.WorkflowError("动作格式无效")
        atype = str(raw.get("type") or "").strip()
        if atype not in ACTION_TYPES:
            raise core.WorkflowError(f"不支持的动作类型：{atype}")
        if atype == "delay":
            sec = int(raw.get("seconds") or 0)
            if sec < 1 or sec > 86400:
                raise core.WorkflowError("延迟等待时间需在 1 秒到 86400 秒（24 小时）之间")
            cleaned.append({"type": "delay", "seconds": sec})
        elif atype == "wechat_notify":
            msg = str(raw.get("message") or "").strip()
            if not msg:
                raise core.WorkflowError("微信提醒消息内容不能为空")
            cleaned.append(
                {
                    "type": "wechat_notify",
                    "message": msg[:1200],
                    "attach_camera": bool(raw.get("attach_camera", False)),
                }
            )
        elif atype == "webhook":
            url = str(raw.get("url") or "").strip()
            msg = str(raw.get("message") or "").strip()
            if not url.startswith(("http://", "https://")) or len(url) > 500:
                raise core.WorkflowError("Webhook URL 必须以 http:// 或 https:// 开头")
            if not msg:
                raise core.WorkflowError("Webhook 推送内容不能为空")
            cleaned.append({"type": "webhook", "url": url, "message": msg[:1200]})
        elif atype == "chamber_light":
            cleaned.append({"type": "chamber_light", "on": bool(raw.get("on", False))})
        elif atype == "print_speed":
            lvl = int(raw.get("level") or 2)
            if lvl not in {1, 2, 3, 4}:
                raise core.WorkflowError("打印速度档位必须是 1-4")
            cleaned.append({"type": "print_speed", "level": lvl})
        elif atype == "fan_speed":
            fan = str(raw.get("fan") or "chamber")
            if fan not in {"part", "aux", "chamber"}:
                raise core.WorkflowError("风扇通道仅支持 part / aux / chamber")
            pct = max(0, min(100, int(raw.get("percent") or 0)))
            cleaned.append({"type": "fan_speed", "fan": fan, "percent": pct})
        elif atype == "set_bed_temp":
            temp = max(0, min(110, int(raw.get("temp") or 0)))
            cleaned.append({"type": "set_bed_temp", "temp": temp})
        elif atype == "set_nozzle_temp":
            temp = max(0, min(300, int(raw.get("temp") or 0)))
            cleaned.append({"type": "set_nozzle_temp", "temp": temp})
        elif atype == "pause_print":
            cleaned.append({"type": "pause_print"})
        elif atype == "sync_ams":
            cleaned.append({"type": "sync_ams"})
        elif atype == "sd_cleanup":
            mode = str(raw.get("mode") or "ipcam_7d").strip()
            if mode not in {"ipcam_7d", "timelapse_30d", "models_30d"}:
                raise core.WorkflowError("SD 卡清理模式仅支持 ipcam_7d / timelapse_30d / models_30d")
            cleaned.append({"type": "sd_cleanup", "mode": mode})
    return cleaned


def list_view() -> dict:
    with core.lock("automations"):
        doc = _load_rules_doc()
    rules = doc.get("rules") or []
    logs = _read_logs()
    gcfg = print_guard.public_config()
    with _worker_lock:
        rt = dict(_worker_state)
        pending = [
            {
                "job_id": jid,
                "rule_id": info["rule_id"],
                "rule_name": info["rule_name"],
                "started_at": info["started_at"],
                "total_delay_seconds": info["total_delay_seconds"],
                "current_step": info["current_step"],
            }
            for jid, info in _delayed_jobs.items()
        ]
    last_24h = 0
    now_utc = dt.datetime.now(dt.timezone.utc)
    for row in logs:
        try:
            t = dt.datetime.fromisoformat(str(row.get("at") or "").replace("Z", "+00:00"))
            if (now_utc - t).total_seconds() <= 86400:
                last_24h += 1
        except ValueError:
            pass
    return {
        "rules": rules,
        "logs": logs[:50],
        "summary": {
            "total": len(rules),
            "enabled": sum(1 for r in rules if r.get("enabled")),
            "runs_24h": last_24h,
        },
        "trigger_types": TRIGGER_TYPES,
        "action_types": ACTION_TYPES,
        "astrbot_ready": bool(gcfg.get("astrbot_enabled") and gcfg.get("astrbot_api_key_configured") and gcfg.get("astrbot_umo")),
        "runtime": {
            "started": rt["started"],
            "last_tick_at": rt["last_tick_at"],
            "last_gcode_state": rt["last_gcode_state"],
            "last_sd_total_bytes": rt["last_sd_total_bytes"],
            "last_error": rt["last_error"],
            "pending_delayed": pending,
        },
        "updated_at": doc.get("updated_at"),
        "print_authorized": False,
    }


def save_rule(
    *,
    rule_id: str | None = None,
    name: str,
    description: str = "",
    enabled: bool = True,
    trigger: dict,
    conditions: dict | None = None,
    actions: list[dict],
    cooldown_seconds: int = 300,
) -> dict:
    clean_name = str(name or "").strip()
    if not clean_name:
        raise core.WorkflowError("规则名称不能为空")
    clean_trigger = _validate_trigger(trigger)
    clean_conditions = _validate_conditions(conditions)
    clean_actions = _validate_actions(actions)
    cooldown = max(0, min(7 * 86400, int(cooldown_seconds if cooldown_seconds is not None else 300)))

    with core.lock("automations"):
        doc = _load_rules_doc()
        rules = doc["rules"]
        now = core.now()
        existing_idx = next((i for i, r in enumerate(rules) if r.get("id") == rule_id), None) if rule_id else None
        if existing_idx is not None:
            prev = rules[existing_idx]
            updated = {
                **prev,
                "name": clean_name[:80],
                "description": str(description or "").strip()[:240],
                "enabled": bool(enabled),
                "trigger": clean_trigger,
                "conditions": clean_conditions,
                "actions": clean_actions,
                "cooldown_seconds": cooldown,
                "updated_at": now,
            }
            rules[existing_idx] = updated
            saved = updated
        else:
            rid = (rule_id or "").strip() or f"auto-{secrets.token_hex(4)}"
            saved = {
                "id": rid,
                "name": clean_name[:80],
                "description": str(description or "").strip()[:240],
                "enabled": bool(enabled),
                "trigger": clean_trigger,
                "conditions": clean_conditions,
                "actions": clean_actions,
                "cooldown_seconds": cooldown,
                "created_at": now,
                "updated_at": now,
            }
            rules.insert(0, saved)
        _save_rules_doc(doc)
    return {"rule": saved, "overview": list_view(), "print_authorized": False}


def toggle_rule(rule_id: str, enabled: bool) -> dict:
    with core.lock("automations"):
        doc = _load_rules_doc()
        target = next((r for r in doc["rules"] if r.get("id") == rule_id), None)
        if not target:
            raise core.WorkflowError(f"未找到自动化规则：{rule_id}")
        target["enabled"] = bool(enabled)
        target["updated_at"] = core.now()
        _save_rules_doc(doc)
        saved = dict(target)
    return {"rule": saved, "overview": list_view(), "print_authorized": False}


def delete_rule(rule_id: str) -> dict:
    with core.lock("automations"):
        doc = _load_rules_doc()
        before = len(doc["rules"])
        doc["rules"] = [r for r in doc["rules"] if r.get("id") != rule_id]
        if len(doc["rules"]) == before:
            raise core.WorkflowError(f"未找到自动化规则：{rule_id}")
        _save_rules_doc(doc)
    return {"deleted_id": rule_id, "overview": list_view(), "print_authorized": False}


# ---------------------------------------------------------------------------
# Action Execution & Template Rendering
# ---------------------------------------------------------------------------

def _render_template(text: str, ctx: dict[str, Any]) -> str:
    safe_vals = {
        "task": str(ctx.get("task") or "未知任务"),
        "progress": str(ctx.get("progress") if ctx.get("progress") is not None else "—"),
        "layer": str(ctx.get("layer") or "—"),
        "remaining_min": str(ctx.get("remaining_min") if ctx.get("remaining_min") is not None else "—"),
        "nozzle": str(ctx.get("nozzle") if ctx.get("nozzle") is not None else "—"),
        "bed": str(ctx.get("bed") if ctx.get("bed") is not None else "—"),
        "chamber": str(ctx.get("chamber") if ctx.get("chamber") is not None else "—"),
        "reason": str(ctx.get("reason") or ""),
        "time": _local_now().strftime("%Y-%m-%d %H:%M"),
    }
    out = text
    for k, v in safe_vals.items():
        out = out.replace("{" + k + "}", v)
    return out


def _device_template_ctx(dev: dict | None, reason: str = "") -> dict[str, Any]:
    pr = (dev or {}).get("printer") or {}
    temps = pr.get("temperatures") or {}
    layer_num = pr.get("layer_num")
    total_layers = pr.get("total_layers")
    layer_str = f"{layer_num}/{total_layers}" if total_layers else (str(layer_num) if layer_num is not None else "—")
    return {
        "task": pr.get("current_print") or "当前无活动任务",
        "progress": pr.get("progress"),
        "layer": layer_str,
        "remaining_min": pr.get("remaining_time"),
        "nozzle": temps.get("nozzle"),
        "bed": temps.get("bed"),
        "chamber": temps.get("chamber"),
        "reason": reason,
    }


def _fmt_delay_label(seconds: int) -> str:
    sec = max(1, int(seconds))
    if sec >= 3600 and sec % 3600 == 0:
        return f"{sec // 3600} 小时"
    if sec >= 60 and sec % 60 == 0:
        return f"{sec // 60} 分钟"
    if sec >= 60:
        return f"{sec // 60} 分 {sec % 60} 秒"
    return f"{sec} 秒"


def _send_webhook(url: str, message: str, rule_name: str) -> str:
    low = url.lower()
    if "qyapi.weixin.qq.com" in low:
        payload: dict[str, Any] = {"msgtype": "markdown", "markdown": {"content": message}}
    elif "oapi.dingtalk.com" in low:
        payload = {"msgtype": "text", "text": {"content": message}}
    elif "open.feishu.cn" in low or "open.larksuite.com" in low:
        payload = {"msg_type": "text", "content": {"text": message}}
    else:
        payload = {"title": f"AI-3DLab · {rule_name}", "body": message, "text": message, "rule": rule_name}
    resp = httpx.post(url, json=payload, timeout=12.0)
    if resp.status_code >= 400:
        raise core.WorkflowError(f"Webhook 返回 HTTP {resp.status_code}：{resp.text[:160]}")
    return f"Webhook 推送成功（HTTP {resp.status_code}）"


def _execute_rule_actions(
    rule: dict,
    ctx: dict[str, Any],
    *,
    trigger_reason: str,
    manual: bool = False,
    cancel_event: threading.Event | None = None,
    job_id: str | None = None,
) -> dict:
    results: list[dict] = []
    all_ok = True
    cached_jpg: bytes | None = None
    live_ctx = dict(ctx)

    for idx, act in enumerate(rule.get("actions") or [], start=1):
        atype = act.get("type")
        if job_id:
            with _worker_lock:
                if job_id in _delayed_jobs:
                    _delayed_jobs[job_id]["current_step"] = f"第 {idx} 步：{ACTION_TYPES.get(atype, atype)}"
        try:
            if atype == "delay":
                sec = max(1, min(86400, int(act.get("seconds") or 1)))
                if cancel_event is not None:
                    interrupted = cancel_event.wait(sec)
                    if interrupted:
                        results.append({"type": atype, "ok": False, "detail": f"等待 {_fmt_delay_label(sec)} 时已被手动取消"})
                        all_ok = False
                        break
                else:
                    time.sleep(sec)
                # Refresh live printer telemetry & invalidate cached snapshot after waiting
                cached_jpg = None
                try:
                    if lan_printer.is_enabled():
                        refreshed = lan_printer.device_status(force=False)
                        live_ctx = _device_template_ctx(refreshed, reason=str(live_ctx.get("reason") or ""))
                except Exception:
                    pass
                results.append({"type": atype, "ok": True, "detail": f"已延迟等待 {_fmt_delay_label(sec)} 并刷新设备状态"})
            elif atype == "wechat_notify":
                msg = _render_template(str(act.get("message") or ""), live_ctx)
                jpg = None
                if act.get("attach_camera"):
                    if cached_jpg is None:
                        try:
                            cached_jpg = lan_camera.capture_snapshot()
                        except Exception:
                            cached_jpg = b""
                    jpg = cached_jpg if cached_jpg else None
                push_res = print_guard.push_to_astrbot(msg, jpg_bytes=jpg, filename="p1s-automation.jpg")
                results.append(
                    {
                        "type": atype,
                        "ok": True,
                        "detail": f"微信推送成功（{'附实时图' if push_res.get('attached_image') else '纯文本'}）",
                    }
                )
            elif atype == "webhook":
                msg = _render_template(str(act.get("message") or ""), live_ctx)
                detail = _send_webhook(str(act.get("url") or ""), msg, str(rule.get("name") or "自动化"))
                results.append({"type": atype, "ok": True, "detail": detail})
            elif atype == "chamber_light":
                on = bool(act.get("on"))
                lan_printer.set_chamber_light(on)
                results.append({"type": atype, "ok": True, "detail": f"已{'开启' if on else '关闭'}机箱照明灯"})
            elif atype == "print_speed":
                lvl = int(act.get("level") or 2)
                res = lan_printer.set_print_speed(lvl)
                results.append({"type": atype, "ok": True, "detail": f"已切换速度为 {res['speed_label']}"})
            elif atype == "fan_speed":
                fan = str(act.get("fan") or "chamber")
                pct = int(act.get("percent") or 0)
                lan_printer.set_fan_speed(fan, pct)
                results.append({"type": atype, "ok": True, "detail": f"已将 {fan} 风扇设为 {pct}%"})
            elif atype == "set_bed_temp":
                temp = int(act.get("temp") or 0)
                lan_printer.set_bed_temp(temp)
                results.append({"type": atype, "ok": True, "detail": f"已设置热床目标温度为 {temp}°C"})
            elif atype == "set_nozzle_temp":
                temp = int(act.get("temp") or 0)
                lan_printer.set_nozzle_temp(temp)
                results.append({"type": atype, "ok": True, "detail": f"已设置喷嘴目标温度为 {temp}°C"})
            elif atype == "pause_print":
                lan_printer.send_pause_print()
                results.append({"type": atype, "ok": True, "detail": "已向 P1S 发送暂停打印指令"})
            elif atype == "sync_ams":
                dev = lan_printer.device_status(force=True)
                if dev.get("state") != "online" or not isinstance(dev.get("printer"), dict):
                    raise core.WorkflowError("打印机离线，无法同步 AMS")
                res = filament_library.sync_from_device(dev["printer"], dev.get("updated_at"))
                results.append(
                    {
                        "type": atype,
                        "ok": True,
                        "detail": f"AMS 已同步（新增 {len(res['sync']['added'])} / 更新 {len(res['sync']['updated'])}）",
                    }
                )
            elif atype == "sd_cleanup":
                mode = str(act.get("mode") or "ipcam_7d")
                res = lan_history.quick_cleanup_sd(mode)
                freed_mb = res.get("freed_bytes", 0) / (1024 * 1024)
                results.append(
                    {
                        "type": atype,
                        "ok": True,
                        "detail": f"已清理 SD 卡（{mode}）：删除 {res.get('deleted_count', 0)} 项，释放 {freed_mb:.1f} MB",
                    }
                )
            else:
                raise core.WorkflowError(f"未知动作类型：{atype}")
        except Exception as exc:
            all_ok = False
            results.append({"type": atype, "ok": False, "detail": str(exc)})

    entry = {
        "id": f"log-{secrets.token_hex(5)}",
        "at": core.now(),
        "rule_id": rule["id"],
        "rule_name": rule["name"],
        "trigger_type": (rule.get("trigger") or {}).get("type"),
        "manual": manual,
        "reason": trigger_reason,
        "ok": all_ok,
        "results": results,
    }
    _append_log(entry)
    return entry


def _total_delay_seconds(rule: dict) -> int:
    return sum(int(a.get("seconds") or 0) for a in (rule.get("actions") or []) if a.get("type") == "delay")


def _spawn_delayed_rule_execution(rule: dict, ctx: dict[str, Any], *, trigger_reason: str, manual: bool) -> dict:
    job_id = f"delay-{secrets.token_hex(4)}"
    cancel_ev = threading.Event()
    total_sec = _total_delay_seconds(rule)
    job_meta = {
        "job_id": job_id,
        "rule_id": rule["id"],
        "rule_name": rule["name"],
        "started_at": core.now(),
        "total_delay_seconds": total_sec,
        "current_step": f"已启动含延迟任务（共等待 {_fmt_delay_label(total_sec)}）",
        "cancel_event": cancel_ev,
    }
    with _worker_lock:
        _delayed_jobs[job_id] = job_meta

    def _runner():
        try:
            _execute_rule_actions(
                dict(rule),
                dict(ctx),
                trigger_reason=trigger_reason,
                manual=manual,
                cancel_event=cancel_ev,
                job_id=job_id,
            )
        finally:
            with _worker_lock:
                _delayed_jobs.pop(job_id, None)

    t = threading.Thread(target=_runner, name=f"auto-delay-{job_id}", daemon=True)
    t.start()
    return {
        "id": job_id,
        "at": job_meta["started_at"],
        "rule_id": rule["id"],
        "rule_name": rule["name"],
        "trigger_type": (rule.get("trigger") or {}).get("type"),
        "manual": manual,
        "reason": trigger_reason,
        "ok": True,
        "async_delayed": True,
        "results": [{"type": "delay", "ok": True, "detail": f"已在后台启动延迟执行序列（总延迟 {_fmt_delay_label(total_sec)}），完成后写入日志"}],
    }


def cancel_delayed_job(job_id: str) -> dict:
    with _worker_lock:
        job = _delayed_jobs.get(job_id)
        if not job:
            raise core.WorkflowError(f"未找到进行中的延迟任务：{job_id}")
        job["cancel_event"].set()
    return {"cancelled_job_id": job_id, "overview": list_view(), "print_authorized": False}


def test_run_rule(rule_id: str) -> dict:
    with core.lock("automations"):
        doc = _load_rules_doc()
        rule = next((r for r in doc["rules"] if r.get("id") == rule_id), None)
        if not rule:
            raise core.WorkflowError(f"未找到自动化规则：{rule_id}")
        rule_copy = dict(rule)

    dev = None
    try:
        if lan_printer.is_enabled():
            dev = lan_printer.device_status(force=False)
    except Exception:
        dev = None
    ctx = _device_template_ctx(dev, reason="手动立即试跑测试（条件模拟触发）")
    if _total_delay_seconds(rule_copy) > 10:
        entry = _spawn_delayed_rule_execution(rule_copy, ctx, trigger_reason="手动试跑（后台延迟执行）", manual=True)
    else:
        entry = _execute_rule_actions(rule_copy, ctx, trigger_reason="手动试跑", manual=True)
    return {"log": entry, "overview": list_view(), "print_authorized": False}


# ---------------------------------------------------------------------------
# Background Evaluation Loop
# ---------------------------------------------------------------------------

def _cooldown_ok(state: dict, key: str, cooldown_seconds: int, now_ts: float) -> bool:
    last = float(state["last_fired"].get(key) or 0.0)
    return (now_ts - last) >= max(0, int(cooldown_seconds or 0))


def auto_deduct_third_party_filaments(
    task_name: str,
    *,
    progress_ratio: float = 1.0,
    observed_slots: list[int] | None = None,
    is_failed: bool = False,
    usage_info: dict | None = None,
) -> list[str]:
    """Automatically deduct third-party AMS spool usage from 3MF header weights on print finish/failure.

    Official Bambu RFID spools are skipped (RFID telemetry remains authoritative).
    """
    ratio = max(0.05, min(1.0, float(progress_ratio)))
    info = usage_info if usage_info is not None else lan_history.extract_3mf_filament_usage(task_name)
    if not info or not info.get("filaments"):
        return []

    lib = filament_library.view()
    ams_by_slot = {
        int(sp["ams_slot"]["slot_number"]): sp
        for sp in lib.get("spools", [])
        if isinstance(sp.get("ams_slot"), dict) and sp["ams_slot"].get("slot_number") in {1, 2, 3, 4}
    }
    fils = info["filaments"]
    obs = [int(x) for x in (observed_slots or []) if int(x) in {1, 2, 3, 4}]
    use_obs = len(obs) == len(fils) and len(obs) > 0

    summaries: list[str] = []
    results: list[dict] = []
    for idx, entry in enumerate(fils):
        slot_no = obs[idx] if use_obs else int(entry.get("slot_number") or (idx + 1))
        sp = ams_by_slot.get(slot_no)
        if not sp:
            continue
        if sp.get("rfid_uuid"):
            continue
        used_g = round(float(entry.get("used_g") or 0.0) * ratio, 1)
        if used_g <= 0:
            continue
        was_uncalibrated = sp.get("remaining_grams") is None
        tag = f"中断按 {int(round(ratio * 100))}% 估算扣料" if is_failed else "打印完成自动扣料"
        note = f"{tag}：{task_name}（AMS 槽位 {slot_no}）" + (" · 首次按标称净重起算" if was_uncalibrated else "")
        try:
            updated = filament_library.log_usage(sp["id"], used_grams=used_g, note=note)["spool"]
            msg = f"{updated['name']} -{used_g}g（剩 {updated.get('remaining_grams')}g / {updated.get('remaining_percent')}%）"
            summaries.append(msg)
            results.append({"type": "auto_deduct", "ok": True, "detail": msg})
        except Exception as exc:
            results.append({"type": "auto_deduct", "ok": False, "detail": f"{sp['name']} 扣料失败：{exc}"})

    if results:
        _append_log(
            {
                "id": f"log-{secrets.token_hex(5)}",
                "at": core.now(),
                "rule_id": "system-auto-deduct",
                "rule_name": "第三方耗材完工自动扣料",
                "trigger_type": "print_failed" if is_failed else "print_finished",
                "manual": False,
                "reason": f"任务「{task_name}」{'中断' if is_failed else '完工'}，依据 3MF 切片用料自动扣减第三方 AMS 耗材",
                "ok": all(r["ok"] for r in results),
                "results": results,
            }
        )
    return summaries


def evaluate_once(*, dev: dict | None = None, lib: dict | None = None, sd_total_bytes: int | None = None, now_dt: dt.datetime | None = None) -> list[dict]:
    """Evaluate all enabled automation rules once. Returns list of executed log entries."""
    with core.lock("automations"):
        rules = [r for r in _load_rules_doc().get("rules", []) if r.get("enabled")]
    if not rules:
        return []

    need_device = True  # Always track P1S state transitions for events & automatic third-party filament deduction
    need_lib = any((r.get("trigger") or {}).get("type") in {"filament_low", "stock_low"} for r in rules)
    need_sd = any((r.get("trigger") or {}).get("type") == "sdcard_usage_high" for r in rules)

    if dev is None and need_device and lan_printer.is_enabled():
        try:
            dev = lan_printer.device_status(force=False)
        except Exception:
            dev = None

    if lib is None and need_lib:
        try:
            lib = filament_library.view()
        except Exception:
            lib = None

    if sd_total_bytes is None and need_sd and lan_printer.is_enabled():
        now_m = time.monotonic()
        with _worker_lock:
            last_sd_m = _worker_state["last_sd_check_mono"]
            cached_sd = _worker_state["last_sd_total_bytes"]
        if cached_sd is None or (now_m - last_sd_m) >= SD_CHECK_MIN_INTERVAL_SECONDS:
            try:
                hist = lan_history.view(force=False)
                total_b = sum(int(i.get("total_sd_bytes") or i.get("file_size") or 0) for i in hist.get("items", []))
                total_b += sum(int(t.get("size") or 0) for t in hist.get("timelapses", []))
                sd_total_bytes = total_b
                with _worker_lock:
                    _worker_state["last_sd_check_mono"] = now_m
                    _worker_state["last_sd_total_bytes"] = total_b
            except Exception:
                sd_total_bytes = cached_sd
        else:
            sd_total_bytes = cached_sd

    pr = (dev or {}).get("printer") if isinstance(dev, dict) and dev.get("state") == "online" else None
    cur_gstate = str(pr.get("gcode_state") or "").upper() if pr else None
    cur_hms_count = len(pr.get("hms_errors") or []) if pr else 0

    with _worker_lock:
        prev_gstate = _worker_state["last_gcode_state"]
        prev_hms_count = _worker_state["last_hms_count"]
        tracked_task = _worker_state["active_print_name"]
        tracked_trays = list(_worker_state["active_print_trays"])
        tracked_max_prog = int(_worker_state["active_print_max_progress"] or 0)
        if cur_gstate:
            _worker_state["last_gcode_state"] = cur_gstate
            _worker_state["last_hms_count"] = cur_hms_count
            if cur_gstate in {"RUNNING", "PAUSE"}:
                if pr and pr.get("current_print"):
                    _worker_state["active_print_name"] = str(pr["current_print"])
                if pr and pr.get("progress") is not None:
                    _worker_state["active_print_max_progress"] = max(tracked_max_prog, int(pr["progress"]))
                tnow = pr.get("ams_tray_now") if pr else None
                if tnow in {0, 1, 2, 3}:
                    slot_no = int(tnow) + 1
                    if slot_no not in _worker_state["active_print_trays"]:
                        _worker_state["active_print_trays"].append(slot_no)
            elif cur_gstate in {"FINISH", "FAILED", "IDLE"}:
                if cur_gstate == "FINISH" and prev_gstate in {"RUNNING", "PAUSE", "PREPARE"}:
                    _worker_state["awaiting_bed_cool"] = True
                    _worker_state["last_finished_task"] = (pr.get("current_print") if pr else None) or tracked_task
                elif cur_gstate == "RUNNING":
                    _worker_state["awaiting_bed_cool"] = False
                _worker_state["active_print_name"] = None
                _worker_state["active_print_trays"] = []
                _worker_state["active_print_max_progress"] = 0
        if cur_gstate in {"RUNNING", "PREPARE"}:
            _worker_state["awaiting_bed_cool"] = False
        awaiting_bed_cool = bool(_worker_state.get("awaiting_bed_cool"))
        last_finished_task = _worker_state.get("last_finished_task")

    # Automatic third-party filament deduction on print finish or mid-print failure
    deduct_summaries: list[str] = []
    if prev_gstate in {"RUNNING", "PAUSE", "PREPARE"} and cur_gstate in {"FINISH", "FAILED"}:
        fin_task = (pr.get("current_print") if pr else None) or tracked_task
        if fin_task:
            is_fail = cur_gstate == "FAILED"
            prog_ratio = 1.0 if not is_fail else (max(tracked_max_prog, int((pr or {}).get("progress") or 0)) / 100.0)
            if not is_fail or prog_ratio >= 0.05:
                try:
                    deduct_summaries = auto_deduct_third_party_filaments(
                        str(fin_task),
                        progress_ratio=prog_ratio,
                        observed_slots=tracked_trays,
                        is_failed=is_fail,
                    )
                    if deduct_summaries and need_lib:
                        lib = filament_library.view()
                except Exception as exc:
                    log.warning("Auto filament deduction failed: %s", exc)

    now_ts = time.time()
    state = _read_state()
    state_dirty = False
    executed: list[dict] = []
    cur_task_name = str((pr or {}).get("current_print") or "").strip()
    cur_progress = (pr or {}).get("progress")
    cur_layer = (pr or {}).get("layer_num")
    cur_temps = (pr or {}).get("temperatures") or {}
    cur_bed_temp = cur_temps.get("bed")
    cur_nozzle_temp = cur_temps.get("nozzle")
    if cur_gstate in {"FINISH", "FAILED"} and state["last_started"]:
        state["last_started"] = {}
        state_dirty = True
    if cur_gstate in {"FINISH", "FAILED", "IDLE"} and state["task_once"]:
        state["task_once"] = {}
        state_dirty = True

    eval_local_dt = now_dt if now_dt is not None else _local_now()
    bed_cool_consumed = False

    for rule in rules:
        rid = rule["id"]
        trig = rule.get("trigger") or {}
        ttype = trig.get("type")
        cooldown = int(rule.get("cooldown_seconds") or 0)
        reason: str | None = None
        fire_key = rid

        if not _conditions_match(rule.get("conditions"), cur_gstate=cur_gstate, local_dt=eval_local_dt):
            continue

        # 1. Event-based triggers (require observed state transition; never fire on very first boot read)
        if ttype == "print_started":
            if prev_gstate and cur_gstate == "RUNNING" and prev_gstate not in {"RUNNING", "PAUSE"}:
                last_st = state["last_started"].get(rid) if isinstance(state["last_started"].get(rid), dict) else {}
                same_task = bool(cur_task_name and last_st.get("task") == cur_task_name)
                elapsed_since_start = now_ts - float(last_st.get("at") or 0.0)
                debounce_sec = max(cooldown, 300)
                is_dup_same_task = same_task and (
                    elapsed_since_start < debounce_sec
                    or (prev_gstate == "IDLE" and cur_progress is not None and int(cur_progress) > 5)
                )
                if not is_dup_same_task and _cooldown_ok(state, fire_key, cooldown, now_ts):
                    reason = f"检测到 P1S 状态由 {prev_gstate} 进入 RUNNING"
                    state["last_started"][rid] = {"task": cur_task_name, "at": now_ts}
                    state_dirty = True

        elif ttype == "print_finished":
            if prev_gstate in {"RUNNING", "PAUSE", "PREPARE"} and cur_gstate == "FINISH":
                if _cooldown_ok(state, fire_key, cooldown, now_ts):
                    deduct_note = f"；自动扣料：{'，'.join(deduct_summaries)}" if deduct_summaries else ""
                    reason = f"检测到 P1S 打印完成（{prev_gstate} -> FINISH）{deduct_note}"

        elif ttype == "print_paused":
            if prev_gstate == "RUNNING" and cur_gstate == "PAUSE":
                if _cooldown_ok(state, fire_key, cooldown, now_ts):
                    reason = "检测到 P1S 进入暂停（PAUSE）"

        elif ttype == "print_failed":
            failed_now = prev_gstate and cur_gstate == "FAILED" and prev_gstate != "FAILED"
            new_hms = prev_gstate is not None and cur_hms_count > prev_hms_count
            if (failed_now or new_hms) and _cooldown_ok(state, fire_key, cooldown, now_ts):
                reason = "检测到打印失败（FAILED）" if failed_now else f"检测到新增 HMS 硬件告警（当前 {cur_hms_count} 条）"

        # 2. Periodic while printing
        elif ttype == "printing_interval":
            interval = int(trig.get("interval_seconds") or 1800)
            if cur_gstate == "RUNNING" and _cooldown_ok(state, fire_key, interval, now_ts):
                reason = f"打印进行中，到达每 {max(1, round(interval / 60))} 分钟播报周期"

        # 3. Daily schedule (HH:MM local time)
        elif ttype == "daily_schedule":
            tz_off = int(trig.get("tz_offset_hours", DEFAULT_TZ_OFFSET_HOURS))
            local_dt = now_dt if now_dt is not None else _local_now(tz_off)
            days = trig.get("days_of_week")
            day_ok = not days or (local_dt.isoweekday() in days)
            target_hm = str(trig.get("time") or "23:00")
            today_key = f"{local_dt.strftime('%Y-%m-%d')}@{target_hm}"
            idle_ok = (not trig.get("only_when_idle")) or (cur_gstate not in {"RUNNING", "PAUSE", "PREPARE"})
            if day_ok and idle_ok and local_dt.strftime("%H:%M") == target_hm and state["last_daily"].get(rid) != today_key:
                reason = f"到达每日定时 {target_hm}"
                state["last_daily"][rid] = today_key
                state_dirty = True

        # 4. Filament low threshold
        elif ttype == "filament_low" and lib:
            th_g = int(trig.get("threshold_grams") or 150)
            th_p = int(trig.get("threshold_percent") or 15)
            low_spools = []
            for sp in lib.get("spools", []):
                if sp.get("status") in {"empty_spool", "unopened"}:
                    continue
                rg = sp.get("remaining_grams")
                rp = sp.get("remaining_percent")
                is_low = (rg is not None and float(rg) <= th_g) or (rp is not None and int(rp) <= th_p)
                if is_low:
                    sp_key = f"{rid}:{sp['id']}"
                    if _cooldown_ok(state, sp_key, cooldown, now_ts):
                        low_spools.append((sp, sp_key))
            if low_spools:
                desc = "、".join(
                    f"{sp['name']}（剩余 {sp.get('remaining_grams') if sp.get('remaining_grams') is not None else '?'}g / {sp.get('remaining_percent') if sp.get('remaining_percent') is not None else '?'}%）"
                    for sp, _ in low_spools[:6]
                )
                reason = f"以下 {len(low_spools)} 卷耗材低于阈值（≤{th_g}g 或 ≤{th_p}%）：{desc}"
                for _, sp_key in low_spools:
                    state["last_fired"][sp_key] = now_ts
                state_dirty = True

        # 5. Material stock low threshold
        elif ttype == "stock_low" and lib:
            mat = str(trig.get("material") or "PLA").upper()
            min_cnt = int(trig.get("min_spools") or 2)
            usable = [
                sp
                for sp in lib.get("spools", [])
                if sp.get("status") != "empty_spool" and (mat == "ALL" or str(sp.get("material") or "").upper() == mat)
            ]
            if len(usable) < min_cnt and _cooldown_ok(state, fire_key, cooldown, now_ts):
                label = "全部材质" if mat == "ALL" else mat
                reason = f"{label} 可用库存（含在用与未拆封）当前仅剩 {len(usable)} 卷，低于警戒值 {min_cnt} 卷。"

        # 6. AMS humidity high threshold
        elif ttype == "ams_humidity_high" and pr:
            max_rh = int(trig.get("max_humidity_percent") or 40)
            high_units = []
            for unit in pr.get("ams") or []:
                rh = unit.get("humidity_raw")
                if rh is not None and int(rh) >= max_rh:
                    high_units.append(f"AMS {chr(65 + int(unit.get('id') or 0))} 当前湿度 {rh}%")
            if high_units and _cooldown_ok(state, fire_key, cooldown, now_ts):
                reason = f"{'，'.join(high_units)}（超过阈值 {max_rh}%），建议检查密封或更换干燥剂。"

        # 7. SD card usage high threshold
        elif ttype == "sdcard_usage_high" and sd_total_bytes is not None:
            max_gb = float(trig.get("max_gb") or 6.0)
            used_gb = sd_total_bytes / (1024 ** 3)
            if used_gb >= max_gb and _cooldown_ok(state, fire_key, cooldown, now_ts):
                reason = f"P1S SD 卡打印缓存与延时摄影当前共占用 {used_gb:.2f} GB（超过告警阈值 {max_gb:.1f} GB）。"

        # 8. Progress reached threshold (fires once per print task)
        elif ttype == "progress_reached" and pr:
            target_pct = int(trig.get("target_percent") or 50)
            task_sig = cur_task_name or "__active__"
            if (
                cur_gstate == "RUNNING"
                and cur_progress is not None
                and int(cur_progress) >= target_pct
                and state["task_once"].get(rid) != task_sig
                and _cooldown_ok(state, fire_key, cooldown, now_ts)
            ):
                reason = f"打印进度已达到 {int(cur_progress)}%（目标阈值 {target_pct}%）"
                state["task_once"][rid] = task_sig
                state_dirty = True

        # 9. Layer reached threshold (fires once per print task)
        elif ttype == "layer_reached" and pr:
            target_layer = int(trig.get("target_layer") or 3)
            task_sig = cur_task_name or "__active__"
            if (
                cur_gstate == "RUNNING"
                and cur_layer is not None
                and int(cur_layer) >= target_layer
                and state["task_once"].get(rid) != task_sig
                and _cooldown_ok(state, fire_key, cooldown, now_ts)
            ):
                reason = f"当前已打印至第 {int(cur_layer)} 层（目标阈值第 {target_layer} 层）"
                state["task_once"][rid] = task_sig
                state_dirty = True

        # 10. Bed cooled after print finished
        elif ttype == "bed_cooled" and pr:
            max_bed = float(trig.get("max_bed_temp") or 35)
            if (
                awaiting_bed_cool
                and cur_gstate in {"FINISH", "IDLE"}
                and cur_bed_temp is not None
                and float(cur_bed_temp) <= max_bed
                and _cooldown_ok(state, fire_key, cooldown, now_ts)
            ):
                done_name = last_finished_task or cur_task_name or "刚完成的任务"
                reason = f"任务「{done_name}」完工后热床已冷却至 {cur_bed_temp}°C（≤ {int(max_bed)}°C），可安全取件。"
                bed_cool_consumed = True

        # 11. Nozzle temperature high threshold
        elif ttype == "nozzle_temp_high" and pr:
            min_noz = float(trig.get("min_nozzle_temp") or 260)
            if cur_nozzle_temp is not None and float(cur_nozzle_temp) >= min_noz and _cooldown_ok(state, fire_key, cooldown, now_ts):
                reason = f"检测到喷嘴温度已达 {cur_nozzle_temp}°C（≥ 阈值 {int(min_noz)}°C）。"

        if reason:
            ctx = _device_template_ctx(dev, reason=reason)
            if _total_delay_seconds(rule) > 0:
                entry = _spawn_delayed_rule_execution(rule, ctx, trigger_reason=reason, manual=False)
            else:
                entry = _execute_rule_actions(rule, ctx, trigger_reason=reason, manual=False)
            executed.append(entry)
            state["last_fired"][fire_key] = now_ts
            state_dirty = True

    if bed_cool_consumed:
        with _worker_lock:
            _worker_state["awaiting_bed_cool"] = False

    if state_dirty:
        _save_state(state)
    return executed


def _scheduler_loop() -> None:
    while True:
        try:
            with _worker_lock:
                _worker_state["last_tick_at"] = core.now()
                _worker_state["last_error"] = None
            evaluate_once()
        except Exception as exc:
            log.warning("Automations tick failed: %s", exc)
            with _worker_lock:
                _worker_state["last_error"] = str(exc)
        time.sleep(TICK_SECONDS)


def start_background_scheduler() -> None:
    with _worker_lock:
        if _worker_state["started"]:
            return
        _worker_state["started"] = True
    # Ensure starter rules file exists on boot
    try:
        with core.lock("automations"):
            _load_rules_doc()
    except Exception:
        pass
    t = threading.Thread(target=_scheduler_loop, name="bambulab-automations", daemon=True)
    t.start()
