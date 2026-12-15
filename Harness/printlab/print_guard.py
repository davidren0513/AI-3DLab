"""AI Print Failure / Spaghetti Guard using OpenAI Vision + AstrBot OpenAPI push.

- Polls only while the connected P1S printer is actively printing (`RUNNING`).
- Resizes camera snapshots to keep Vision API latency & token cost low.
- Requires N consecutive confirmed detections before alerting (anti-false-positive).
- Pushes alerts (with evidence photo when `file` scope is enabled) to AstrBot
  v4.x OpenAPI (`POST /api/v1/file` + `POST /api/v1/im/messages`).
- Optional `auto_pause_p1s` sends MQTT `pause` ONLY — never starts or resumes printing.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
from PIL import Image

from . import ai, core, lan_camera, lan_printer

DEFAULT_ASTRBOT_URL = "http://192.168.10.1:6185"
DEFAULT_GUARD_VISION_MODEL = "gpt-4.1-mini"
MAX_HISTORY_ROWS = 30
MAX_EVIDENCE_FILES = 25

DEFECT_LABELS = {
    "none": "打印正常",
    "spaghetti": "炒面 / 空中拉丝",
    "detached": "模型脱板 / 移位",
    "blob": "喷嘴糊头 / 严重积料",
    "warping": "明显翘边",
    "layer_shift": "严重错层",
    "first_layer": "首层虚印 / 起皮",
    "other": "其他打印异常",
}

_state_lock = threading.Lock()
_runtime_state = {
    "consecutive_failures": 0,
    "last_check_monotonic": 0.0,
    "last_alert_monotonic": 0.0,
    "worker_started": False,
    "last_error": None,
}


def _config_path() -> Path:
    return core.ROOT / "Runtime/private/print-guard.json"


def _history_path() -> Path:
    return core.ROOT / "Runtime/guard-history.json"


def _evidence_dir() -> Path:
    return core.ROOT / "Runtime/guard-evidence"


def _mask_secret(value: str | None) -> str | None:
    if not value:
        return None
    s = value.strip()
    if len(s) <= 6:
        return "*" * len(s)
    return f"{s[:4]}****{s[-4:]}"


def _read_raw_config() -> dict:
    raw = core.read_json(_config_path(), {})
    cfg = raw if isinstance(raw, dict) else {}
    return {
        "schema_version": 1,
        "enabled": bool(cfg.get("enabled", False)),
        "vision_model": (cfg.get("vision_model") or DEFAULT_GUARD_VISION_MODEL).strip() or DEFAULT_GUARD_VISION_MODEL,
        "interval_seconds": int(cfg.get("interval_seconds") or 180),
        "consecutive_threshold": int(cfg.get("consecutive_threshold") or 2),
        "min_confidence": float(cfg.get("min_confidence") if cfg.get("min_confidence") is not None else 0.7),
        "auto_pause_p1s": bool(cfg.get("auto_pause_p1s", False)),
        "alert_cooldown_seconds": int(cfg.get("alert_cooldown_seconds") or 600),
        "astrbot_enabled": bool(cfg.get("astrbot_enabled", True)),
        "astrbot_url": (cfg.get("astrbot_url") or DEFAULT_ASTRBOT_URL).strip().rstrip("/"),
        "astrbot_api_key": (cfg.get("astrbot_api_key") or "").strip(),
        "astrbot_umo": (cfg.get("astrbot_umo") or "").strip(),
        "astrbot_attach_image": bool(cfg.get("astrbot_attach_image", True)),
        "updated_at": cfg.get("updated_at"),
    }


def public_config() -> dict:
    cfg = _read_raw_config()
    key = cfg.pop("astrbot_api_key", "")
    return {
        **cfg,
        "astrbot_api_key_configured": bool(key),
        "astrbot_api_key_masked": _mask_secret(key),
        "storage_path": "Runtime/private/print-guard.json",
    }


def save_config(
    *,
    enabled: bool | None = None,
    vision_model: str | None = None,
    interval_seconds: int | None = None,
    consecutive_threshold: int | None = None,
    min_confidence: float | None = None,
    auto_pause_p1s: bool | None = None,
    alert_cooldown_seconds: int | None = None,
    astrbot_enabled: bool | None = None,
    astrbot_url: str | None = None,
    astrbot_api_key: str | None = None,
    clear_astrbot_api_key: bool = False,
    astrbot_umo: str | None = None,
    astrbot_attach_image: bool | None = None,
) -> dict:
    with core.lock("print-guard"):
        cur = _read_raw_config()
        if enabled is not None:
            cur["enabled"] = bool(enabled)
        if vision_model is not None:
            cur["vision_model"] = vision_model.strip() or DEFAULT_GUARD_VISION_MODEL
        if interval_seconds is not None:
            val = int(interval_seconds)
            if not 30 <= val <= 3600:
                raise core.WorkflowError("巡检间隔需在 30 秒到 3600 秒之间")
            cur["interval_seconds"] = val
        if consecutive_threshold is not None:
            val = int(consecutive_threshold)
            if not 1 <= val <= 5:
                raise core.WorkflowError("连续确认次数需在 1 到 5 次之间")
            cur["consecutive_threshold"] = val
        if min_confidence is not None:
            val = float(min_confidence)
            if not 0.4 <= val <= 0.98:
                raise core.WorkflowError("告警置信度阈值需在 0.40 到 0.98 之间")
            cur["min_confidence"] = round(val, 2)
        if auto_pause_p1s is not None:
            cur["auto_pause_p1s"] = bool(auto_pause_p1s)
        if alert_cooldown_seconds is not None:
            val = int(alert_cooldown_seconds)
            if not 60 <= val <= 7200:
                raise core.WorkflowError("告警冷却时间需在 60 秒到 7200 秒之间")
            cur["alert_cooldown_seconds"] = val
        if astrbot_enabled is not None:
            cur["astrbot_enabled"] = bool(astrbot_enabled)
        if astrbot_url is not None:
            u = astrbot_url.strip().rstrip("/")
            if u:
                parsed = urlparse(u)
                if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                    raise core.WorkflowError("AstrBot 地址需为合法的 http:// 或 https:// URL")
                cur["astrbot_url"] = u
            else:
                cur["astrbot_url"] = DEFAULT_ASTRBOT_URL
        if clear_astrbot_api_key:
            cur["astrbot_api_key"] = ""
        elif isinstance(astrbot_api_key, str) and astrbot_api_key.strip():
            cur["astrbot_api_key"] = astrbot_api_key.strip()
        if astrbot_umo is not None:
            cur["astrbot_umo"] = astrbot_umo.strip()
        if astrbot_attach_image is not None:
            cur["astrbot_attach_image"] = bool(astrbot_attach_image)

        cur["updated_at"] = core.now()
        p = _config_path()
        core.write_json(p, cur)
        os.chmod(p, 0o600)

    if enabled is False:
        with _state_lock:
            _runtime_state["consecutive_failures"] = 0
    return status_overview()


def _read_history() -> list[dict]:
    data = core.read_json(_history_path(), [])
    return data if isinstance(data, list) else []


def _append_history(entry: dict) -> None:
    with core.lock("print-guard-history"):
        rows = _read_history()
        rows.insert(0, entry)
        rows = rows[:MAX_HISTORY_ROWS]
        core.write_json(_history_path(), rows)


def _save_evidence_jpeg(jpg_bytes: bytes, prefix: str = "check") -> str:
    edir = _evidence_dir()
    edir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    fname = f"{prefix}-{stamp}-{int(time.time() * 1000) % 1000:03d}.jpg"
    out = edir / fname
    out.write_bytes(jpg_bytes)

    # Prune old evidence files beyond MAX_EVIDENCE_FILES
    files = sorted(edir.glob("*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
    for stale in files[MAX_EVIDENCE_FILES:]:
        stale.unlink(missing_ok=True)
    return fname


def evidence_file(filename: str) -> Path:
    clean = Path(filename or "").name
    if not re.fullmatch(r"[A-Za-z0-9_.-]+\.jpg", clean):
        raise core.WorkflowError("无效的证据截图文件名")
    return core.safe_path(_evidence_dir(), clean)


def _resize_jpeg_for_vision(jpg_bytes: bytes, max_width: int = 960) -> bytes:
    try:
        with Image.open(io.BytesIO(jpg_bytes)) as img:
            if img.width > max_width:
                ratio = max_width / float(img.width)
                img = img.resize((max_width, max(1, int(img.height * ratio))), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            img.convert("RGB").save(buf, format="JPEG", quality=82)
            return buf.getvalue()
    except Exception:
        return jpg_bytes


def _extract_json_obj(text: str) -> dict:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw).strip()
    try:
        data = json.loads(raw)
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    m = re.search(r"\{[\s\S]*\}", raw)
    if m:
        try:
            data = json.loads(m.group(0))
            if isinstance(data, dict):
                return data
        except ValueError:
            pass
    return {}


def analyze_frame_with_vision(
    jpg_bytes: bytes,
    printer_ctx: dict | None = None,
    *,
    vision_model: str | None = None,
) -> dict:
    """Use configured OpenAI Vision API to detect 3D printing failures (spaghetti/detachment/blobs/warping)."""
    ai_cfg = ai._resolve_runtime_config()
    api_key = ai_cfg.get("api_key") or ""
    if not api_key:
        raise core.WorkflowError("尚未配置 OpenAI API Key，请先在「AI 设计台」里填写并保存 API 配置。")

    resized = _resize_jpeg_for_vision(jpg_bytes, max_width=960)
    b64 = base64.b64encode(resized).decode("ascii")
    ctx = printer_ctx or {}
    ctx_desc = (
        f"打印机：{ctx.get('model') or 'Bambu Lab P1S'}；"
        f"状态：{ctx.get('gcode_state') or ctx.get('state') or '未知'}；"
        f"进度：{ctx.get('progress') if ctx.get('progress') is not None else '未知'}%；"
        f"当前层：{ctx.get('layer_num') or '未知'}/{ctx.get('total_layers') or '未知'}；"
        f"喷嘴/热床：{ctx.get('nozzle_temp') or '—'}°C / {ctx.get('bed_temp') or '—'}°C。"
    )

    system_prompt = (
        "你是专业 FDM 3D 打印视觉巡检员，负责从 Bambu Lab P1S 机箱摄像头画面判断打印是否出现严重翻车。"
        "请严格区分正常结构（如树状支撑、规则填充网格、热床反光、深色耗材阴影、打印头移动残影、空床待机）与真正的打印翻车。"
        "如果热床是空的且状态不是 RUNNING，或者模型正常成型没有明显乱丝/脱板/糊头，verdict 必须返回 \"normal\"。"
        "仅返回纯 JSON 对象，不要包含额外文字，字段如下：\n"
        '{"verdict":"normal|suspect|failure","confidence":0.0,"defect_type":"none|spaghetti|detached|blob|warping|layer_shift|first_layer|other","summary":"15字以内中文结论","detail":"50字以内具体画面观察"}'
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {
            "role": "user",
            "content": [
                {"type": "text", "text": f"请检查当前 P1S 摄像头画面是否存在炒面、脱板、糊头、翘边或严重错层。当前遥测：{ctx_desc}"},
                {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "low"}},
            ],
        },
    ]

    guard_cfg = _read_raw_config()
    model = (
        (vision_model or "").strip()
        or (guard_cfg.get("vision_model") or "").strip()
        or DEFAULT_GUARD_VISION_MODEL
    )
    content, _usage = ai._chat_completion(
        ai_cfg,
        model=model,
        messages=messages,
        temperature=0.1,
        json_mode=True,
    )

    parsed = _extract_json_obj(content)
    verdict = str(parsed.get("verdict") or "normal").strip().lower()
    if verdict not in {"normal", "suspect", "failure"}:
        verdict = "normal"
    defect_type = str(parsed.get("defect_type") or "none").strip().lower()
    if defect_type not in DEFECT_LABELS:
        defect_type = "other" if verdict != "normal" else "none"
    try:
        conf = max(0.0, min(1.0, float(parsed.get("confidence", 0.5))))
    except (TypeError, ValueError):
        conf = 0.5

    return {
        "verdict": verdict,
        "confidence": round(conf, 2),
        "defect_type": defect_type,
        "defect_label": DEFECT_LABELS.get(defect_type, defect_type),
        "summary": str(parsed.get("summary") or DEFECT_LABELS.get(defect_type, "巡检完成"))[:120],
        "detail": str(parsed.get("detail") or content[:160] or "未发现明显翻车特征")[:400],
        "vision_model": model,
    }


def _format_astrbot_error(status_code: int, raw_text: str) -> str:
    snippet = (raw_text or "").strip()[:240]
    low = snippet.lower()
    if "weixin_oc" in low and (
        "failed to send" in low or "context_token" in low or "prepare failed" in low or "ret=-2" in low
    ):
        return (
            "微信推送失败（weixin_oc 通道超过 24 小时未互动，context_token 令牌已过期）："
            "请在微信给机器人随便发一条消息即可立刻恢复；如需永久免续期推送，建议改用企业微信应用（wecom）接入 AstrBot。"
            f"（HTTP {status_code}）"
        )
    return f"AstrBot 推送失败（HTTP {status_code}）：{snippet}"


def push_to_astrbot(
    text: str,
    *,
    jpg_bytes: bytes | None = None,
    filename: str = "p1s-alert.jpg",
    cfg: dict | None = None,
) -> dict:
    """Push a text (+ optional camera JPEG) alert through AstrBot v4.x OpenAPI."""
    c = cfg or _read_raw_config()
    base_url = (c.get("astrbot_url") or DEFAULT_ASTRBOT_URL).strip().rstrip("/")
    api_key = (c.get("astrbot_api_key") or "").strip()
    umo = (c.get("astrbot_umo") or "").strip()
    if not api_key:
        raise core.WorkflowError("请先填写 AstrBot OpenAPI Key（在 AstrBot WebUI → 设置 → OpenAPI 中生成）")
    if not umo:
        raise core.WorkflowError("请先填写目标会话的 UMO（unified_msg_origin）")

    headers = {"Authorization": f"Bearer {api_key}"}
    attachment_id = None
    image_note = None

    with httpx.Client(timeout=20.0) as client:
        if jpg_bytes and c.get("astrbot_attach_image", True):
            try:
                up = client.post(
                    f"{base_url}/api/v1/file",
                    headers=headers,
                    files={"file": (filename, jpg_bytes, "image/jpeg")},
                )
                if up.status_code == 200:
                    up_json = up.json()
                    if up_json.get("status") == "ok" and isinstance(up_json.get("data"), dict):
                        attachment_id = up_json["data"].get("attachment_id")
                else:
                    image_note = f"附件上传跳过（HTTP {up.status_code}，可能未授予 file 权限，已降级为纯文本推送）"
            except Exception as exc:
                image_note = f"附件上传跳过（{exc}，已降级为纯文本推送）"

        parts: list[dict] = [{"type": "plain", "text": text}]
        if attachment_id:
            parts.append({"type": "image", "attachment_id": attachment_id, "filename": filename})

        res = client.post(
            f"{base_url}/api/v1/im/messages",
            headers={**headers, "Content-Type": "application/json"},
            json={"umo": umo, "message": parts},
        )
        if res.status_code >= 400:
            raise core.WorkflowError(_format_astrbot_error(res.status_code, res.text))
        body = res.json()
        if isinstance(body, dict) and body.get("status") not in {None, "ok"}:
            raise core.WorkflowError(_format_astrbot_error(res.status_code, str(body.get("message") or body)))

    return {
        "sent": True,
        "astrbot_url": base_url,
        "umo": umo,
        "attached_image": bool(attachment_id),
        "image_note": image_note,
        "sent_at": core.now(),
    }


def _extract_printer_ctx(dev: dict | None) -> dict:
    p = (dev or {}).get("printer") or {}
    temps = p.get("temperatures") or {}
    return {
        "online": (dev or {}).get("state") == "online",
        "model": p.get("model") or "Bambu Lab P1S",
        "gcode_state": str(p.get("gcode_state") or p.get("state") or "").upper(),
        "progress": p.get("progress"),
        "layer_num": p.get("layer_num"),
        "total_layers": p.get("total_layers"),
        "nozzle_temp": p.get("nozzle_temp") if p.get("nozzle_temp") is not None else temps.get("nozzle"),
        "bed_temp": p.get("bed_temp") if p.get("bed_temp") is not None else temps.get("bed"),
    }


def run_check(*, manual: bool = False) -> dict:
    """Capture a live P1S camera frame, analyze with OpenAI Vision, and trigger alert/pause if confirmed."""
    cfg = _read_raw_config()
    dev = lan_printer.device_status(force=False)
    pctx = _extract_printer_ctx(dev)
    if not pctx["online"]:
        raise core.WorkflowError("打印机当前离线，无法抓取摄像头画面进行检测。")

    jpg = lan_camera.capture_snapshot(timeout=8.0)
    analysis = analyze_frame_with_vision(jpg, printer_ctx=pctx, vision_model=cfg.get("vision_model"))

    is_confirmed_failure = (
        analysis["verdict"] == "failure" and analysis["confidence"] >= cfg["min_confidence"]
    )
    save_img = manual or analysis["verdict"] in {"suspect", "failure"}
    evidence_name = _save_evidence_jpeg(jpg, prefix=analysis["verdict"]) if save_img else None

    alert_result = None
    paused_result = None
    should_alert = False

    with _state_lock:
        _runtime_state["last_check_monotonic"] = time.monotonic()
        _runtime_state["last_error"] = None
        if not manual:
            if is_confirmed_failure:
                _runtime_state["consecutive_failures"] += 1
            else:
                _runtime_state["consecutive_failures"] = 0
            streak = _runtime_state["consecutive_failures"]
            cooldown_ok = (time.monotonic() - _runtime_state["last_alert_monotonic"]) >= cfg["alert_cooldown_seconds"]
            if streak >= cfg["consecutive_threshold"] and cooldown_ok:
                should_alert = True
                _runtime_state["last_alert_monotonic"] = time.monotonic()
        else:
            streak = _runtime_state["consecutive_failures"]

    # Optional auto-pause (ONLY in automatic background mode when confirmed streak met and user opted in)
    if should_alert and cfg["auto_pause_p1s"] and pctx["gcode_state"] == "RUNNING":
        try:
            paused_result = lan_printer.send_pause_print()
        except Exception as exc:
            paused_result = {"paused": False, "error": str(exc)}

    if should_alert and cfg["astrbot_enabled"] and cfg["astrbot_api_key"] and cfg["astrbot_umo"]:
        action_line = (
            "🛑 已自动向 P1S 发送暂停指令，请检查热床与喷嘴后再决定是否继续。"
            if (paused_result and paused_result.get("paused"))
            else "⚠️ 当前未开启自动暂停，请尽快通过 Bambu Handy 或 BambuLab 工作室检查画面！"
        )
        msg = (
            f"🚨 BambuLab 打印翻车告警（{pctx['model']}）\n"
            f"类型：{analysis['defect_label']}（置信度 {int(analysis['confidence'] * 100)}%）\n"
            f"结论：{analysis['summary']}\n"
            f"细节：{analysis['detail']}\n"
            f"进度：{pctx['progress'] if pctx['progress'] is not None else '—'}% · "
            f"层数 {pctx['layer_num'] or '—'}/{pctx['total_layers'] or '—'}\n"
            f"{action_line}"
        )
        try:
            alert_result = push_to_astrbot(msg, jpg_bytes=jpg, filename=evidence_name or "p1s-alert.jpg", cfg=cfg)
        except Exception as exc:
            alert_result = {"sent": False, "error": str(exc)}

    entry = {
        "at": core.now(),
        "manual": manual,
        "printer_state": pctx["gcode_state"] or "UNKNOWN",
        "progress": pctx["progress"],
        "layer_num": pctx["layer_num"],
        "total_layers": pctx["total_layers"],
        **analysis,
        "streak": streak,
        "evidence_url": f"/api/device/lan/guard/evidence/{evidence_name}" if evidence_name else None,
        "alert": alert_result,
        "paused": paused_result,
    }
    _append_history(entry)
    return {"check": entry, "status": status_overview()}


def send_test_astrbot_push() -> dict:
    """Send a test push (attaching live P1S camera snapshot if online) to verify AstrBot API Key + UMO."""
    cfg = _read_raw_config()
    jpg = None
    try:
        dev = lan_printer.device_status(force=False)
        if dev.get("state") == "online":
            jpg = lan_camera.capture_snapshot(timeout=6.0)
    except Exception:
        jpg = None

    msg = (
        "✅ BambuLab AI 翻车守护测试推送成功！\n"
        f"连接地址：{cfg['astrbot_url']}\n"
        f"自动巡检：{'已开启' if cfg['enabled'] else '未开启'}（间隔 {cfg['interval_seconds']} 秒）\n"
        f"自动暂停 P1S：{'已开启' if cfg['auto_pause_p1s'] else '仅告警不暂停'}"
    )
    return push_to_astrbot(msg, jpg_bytes=jpg, filename="p1s-test.jpg", cfg=cfg)


def status_overview() -> dict:
    cfg = public_config()
    with _state_lock:
        rt = dict(_runtime_state)
    history = _read_history()
    return {
        "config": cfg,
        "runtime": {
            "worker_started": rt["worker_started"],
            "consecutive_failures": rt["consecutive_failures"],
            "last_error": rt["last_error"],
        },
        "latest": history[0] if history else None,
        "history": history[:15],
        "print_authorized": False,
    }


def _monitor_loop() -> None:
    while True:
        time.sleep(15.0)
        try:
            cfg = _read_raw_config()
            if not cfg.get("enabled"):
                continue
            with _state_lock:
                elapsed = time.monotonic() - _runtime_state["last_check_monotonic"]
            if elapsed < cfg["interval_seconds"]:
                continue

            dev = lan_printer.device_status(force=False)
            pctx = _extract_printer_ctx(dev)
            if not pctx["online"] or pctx["gcode_state"] != "RUNNING":
                with _state_lock:
                    _runtime_state["consecutive_failures"] = 0
                continue

            run_check(manual=False)
        except Exception as exc:
            with _state_lock:
                _runtime_state["last_error"] = str(exc)


def start_background_guard() -> None:
    with _state_lock:
        if _runtime_state["worker_started"]:
            return
        _runtime_state["worker_started"] = True
    t = threading.Thread(target=_monitor_loop, daemon=True, name="printlab-failure-guard")
    t.start()
