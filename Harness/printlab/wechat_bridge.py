"""WeChat bidirectional AI bridge (AstrBot <-> PrintLab Sarah/Mike full-site tools).

Security model:
- Requires Bearer token stored in `Runtime/private/wechat-bridge.json` (mode 0600).
- Strictly enforces UMO whitelist (`allowed_umos`).
- Reuses PrintLab's L1/L2/L3 role toolset; L3 actions return a 6-char confirmation code
  that can be confirmed via `确认 <CODE>` in WeChat — EXCEPT physical print start
  (`requires_bed_clear=True`), which remains strictly Web-UI-only.
"""
from __future__ import annotations

import base64
import datetime as dt
import hmac
import json
import os
import re
import secrets
from io import BytesIO
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from . import ai, core, lan_camera, lan_printer, print_guard, role_tools

CONFIG_REL = "Runtime/private/wechat-bridge.json"
LOG_REL = "Runtime/private/wechat-bridge-log.json"
UPLOADS_REL = "Runtime/private/wechat-uploads"
MAX_UPLOAD_BYTES = 12 * 1024 * 1024
DEFAULT_FAST_MODEL = "gpt-4.1-mini"
_STAGED_ID_RE = re.compile(r"^wx-[a-f0-9]{10}$")
_CONFIRM_CMD_RE = re.compile(r"^(?:/?(?:p1s|bambu))?(?:确认|confirm)\s+([A-Za-z0-9_-]{4,24})$", re.IGNORECASE)
_CANCEL_CMD_RE = re.compile(r"^(?:/?(?:p1s|bambu))?(?:取消|cancel)\s+([A-Za-z0-9_-]{4,24})$", re.IGNORECASE)
_FAST_ALLOWED_TOOLS = {
    "get_printer_status",
    "capture_camera_snapshot",
    "inspect_camera_snapshot",
    "set_chamber_light",
    "set_print_speed",
    "set_fan_speed",
    "pause_or_resume_print",
    "request_stop_print",
    "get_filament_library",
    "sync_ams_filaments",
    "get_sd_storage_summary",
    "get_print_history",
    "request_cleanup_history_before",
    "list_automations",
    "run_print_guard_check_now",
}


def _config_path() -> Path:
    return core.ROOT / CONFIG_REL


def _log_path() -> Path:
    return core.ROOT / LOG_REL


def _uploads_dir() -> Path:
    return core.ROOT / UPLOADS_REL


def _mask_token(tok: str | None) -> str:
    s = str(tok or "").strip()
    if len(s) <= 8:
        return "*" * len(s)
    return f"{s[:4]}...{s[-4:]}"


def _default_allowed_umos() -> list[str]:
    try:
        pg = print_guard._read_raw_config()
        umo = str(pg.get("astrbot_umo") or "").strip()
        if umo:
            return [umo]
    except Exception:
        pass
    return []


def _load_raw_config_unlocked(*, ensure_created: bool = True) -> dict:
    path = _config_path()
    data = core.read_json(path, None)
    changed = False
    if not isinstance(data, dict):
        data = {
            "schema_version": 1,
            "enabled": True,
            "bridge_token": secrets.token_urlsafe(32),
            "allowed_umos": _default_allowed_umos(),
            "default_role": "sarah",
            "fast_model": DEFAULT_FAST_MODEL,
            "studio_public_url": "http://192.168.10.1:8018",
            "updated_at": core.now(),
        }
        changed = True
    else:
        if not data.get("bridge_token"):
            data["bridge_token"] = secrets.token_urlsafe(32)
            changed = True
        if not isinstance(data.get("allowed_umos"), list):
            data["allowed_umos"] = _default_allowed_umos()
            changed = True
        elif not data["allowed_umos"]:
            seeded = _default_allowed_umos()
            if seeded:
                data["allowed_umos"] = seeded
                changed = True
        if data.get("default_role") not in {"sarah", "mike"}:
            data["default_role"] = "sarah"
            changed = True
        if not data.get("fast_model"):
            data["fast_model"] = DEFAULT_FAST_MODEL
            changed = True
        if not data.get("studio_public_url"):
            data["studio_public_url"] = "http://192.168.10.1:8018"
            changed = True
    if changed and ensure_created:
        path.parent.mkdir(parents=True, exist_ok=True)
        core.write_json(path, data)
        os.chmod(path, 0o600)
    return data


def load_raw_config(*, ensure_created: bool = True) -> dict:
    with core.lock("wechat-bridge-config"):
        return _load_raw_config_unlocked(ensure_created=ensure_created)


def public_config() -> dict:
    cfg = load_raw_config(ensure_created=True)
    logs = _load_logs()
    return {
        "enabled": bool(cfg.get("enabled", True)),
        "token_configured": bool(cfg.get("bridge_token")),
        "token_masked": _mask_token(cfg.get("bridge_token")),
        "allowed_umos": list(cfg.get("allowed_umos") or []),
        "default_role": cfg.get("default_role") or "sarah",
        "fast_model": cfg.get("fast_model") or DEFAULT_FAST_MODEL,
        "studio_public_url": cfg.get("studio_public_url") or "http://192.168.10.1:8018",
        "updated_at": cfg.get("updated_at"),
        "recent_logs": logs[:15],
        "print_authorized": False,
    }


def save_config(
    *,
    enabled: bool | None = None,
    allowed_umos: list[str] | None = None,
    default_role: str | None = None,
    fast_model: str | None = None,
    studio_public_url: str | None = None,
    rotate_token: bool = False,
) -> dict:
    with core.lock("wechat-bridge-config"):
        cfg = _load_raw_config_unlocked(ensure_created=True)
        if enabled is not None:
            cfg["enabled"] = bool(enabled)
        if allowed_umos is not None:
            cleaned = [str(u).strip() for u in allowed_umos if str(u).strip()]
            cfg["allowed_umos"] = list(dict.fromkeys(cleaned))
        if default_role is not None:
            if default_role not in {"sarah", "mike"}:
                raise core.WorkflowError("默认对话角色仅支持 sarah 或 mike")
            cfg["default_role"] = default_role
        if fast_model is not None:
            cfg["fast_model"] = str(fast_model).strip() or DEFAULT_FAST_MODEL
        if studio_public_url is not None:
            cfg["studio_public_url"] = str(studio_public_url).strip().rstrip("/") or "http://192.168.10.1:8018"
        if rotate_token:
            cfg["bridge_token"] = secrets.token_urlsafe(32)
        cfg["updated_at"] = core.now()
        path = _config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        core.write_json(path, cfg)
        os.chmod(path, 0o600)
    return {
        "config": public_config(),
        "new_token": cfg["bridge_token"] if rotate_token else None,
        "print_authorized": False,
    }


def _load_logs() -> list[dict]:
    rows = core.read_json(_log_path(), [])
    return rows if isinstance(rows, list) else []


def _append_log(entry: dict) -> None:
    with core.lock("wechat-bridge-log"):
        rows = _load_logs()
        rows.insert(0, entry)
        del rows[40:]
        path = _log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        core.write_json(path, rows)
        os.chmod(path, 0o600)


def verify_bridge_auth(bearer_token: str | None, umo: str | None) -> dict:
    cfg = load_raw_config(ensure_created=True)
    if not cfg.get("enabled", True):
        raise PermissionError("微信双向控制桥接当前已停用")
    expected = str(cfg.get("bridge_token") or "")
    provided = str(bearer_token or "").strip()
    if not expected or not provided or not hmac.compare_digest(expected, provided):
        raise PermissionError("微信桥接 Token 无效")
    clean_umo = str(umo or "").strip()
    allowed = [str(u).strip() for u in (cfg.get("allowed_umos") or []) if str(u).strip()]
    if not allowed or clean_umo not in allowed:
        raise PermissionError(f"当前会话 UMO 不在白名单内：{clean_umo or '空'}")
    return cfg


def stage_uploaded_image(filename: str, data_base64: str) -> dict:
    """Validate and stage a WeChat-uploaded image so Sarah can inspect & attach it to a new project."""
    raw_b64 = (data_base64 or "").strip()
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    try:
        content = base64.b64decode(raw_b64, validate=True)
    except Exception as exc:
        raise core.WorkflowError("微信图片编码无效") from exc
    if not content or len(content) > MAX_UPLOAD_BYTES:
        raise core.WorkflowError("图片大小需在 1B 到 12MB 之间")
    try:
        with Image.open(BytesIO(content)) as img:
            fmt = (img.format or "JPEG").upper()
            width, height = img.size
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise core.WorkflowError("无法识别微信发来的图片格式") from exc

    ext_map = {"PNG": ".png", "JPEG": ".jpg", "JPG": ".jpg", "WEBP": ".webp"}
    mime_map = {"PNG": "image/png", "JPEG": "image/jpeg", "JPG": "image/jpeg", "WEBP": "image/webp"}
    ext = ext_map.get(fmt, ".jpg")
    mime = mime_map.get(fmt, "image/jpeg")

    staged_id = f"wx-{secrets.token_hex(5)}"
    udir = _uploads_dir()
    udir.mkdir(parents=True, exist_ok=True)
    dest = udir / f"{staged_id}{ext}"
    dest.write_bytes(content)
    os.chmod(dest, 0o600)

    # Keep newest 24 staged uploads
    files = sorted(udir.glob("wx-*.*"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[24:]:
        try:
            old.unlink()
        except OSError:
            pass

    return {
        "staged_id": staged_id,
        "filename": Path(filename or f"{staged_id}{ext}").name,
        "path": str(dest),
        "mime": mime,
        "width": width,
        "height": height,
        "data_base64": raw_b64,
    }


def resolve_staged_image(staged_id: str) -> Path | None:
    clean = str(staged_id or "").strip().lower()
    if not _STAGED_ID_RE.fullmatch(clean):
        return None
    udir = _uploads_dir()
    if not udir.is_dir():
        return None
    for ext in (".jpg", ".png", ".webp"):
        cand = udir / f"{clean}{ext}"
        if cand.is_file():
            return cand
    return None


def _encode_media_attachments(attachments: list[dict]) -> list[dict]:
    encoded: list[dict] = []
    seen_paths: set[str] = set()
    for item in attachments[:4]:
        p_str = str(item.get("path") or "").strip()
        if not p_str or p_str in seen_paths:
            continue
        fp = Path(p_str)
        if not fp.is_file():
            continue
        raw = fp.read_bytes()
        if not raw or len(raw) > 10 * 1024 * 1024:
            continue
        seen_paths.add(p_str)
        encoded.append(
            {
                "caption": str(item.get("caption") or "").strip(),
                "mime": str(item.get("mime") or ("image/png" if fp.suffix.lower() == ".png" else "image/jpeg")),
                "filename": fp.name,
                "data_base64": base64.b64encode(raw).decode("ascii"),
            }
        )
    return encoded


def _format_quick_status() -> tuple[str, list[dict]]:
    dev = lan_printer.device_status(force=False)
    pr = dev.get("printer") or {}
    temps = pr.get("temperatures") or {}
    lines = [
        f"🖨️ {pr.get('model') or 'Bambu Lab P1S'} · {'在线' if dev.get('state') == 'online' else dev.get('state')}",
        f"状态：{pr.get('gcode_state') or '未知'}"
        + (f"（进度 {pr.get('progress')}%，剩余约 {pr.get('remaining_time')} 分钟）" if pr.get("gcode_state") in {"RUNNING", "PAUSE", "PREPARE"} else ""),
    ]
    if pr.get("current_print") and pr.get("gcode_state") in {"RUNNING", "PAUSE", "PREPARE"}:
        lines.append(f"当前任务：{pr['current_print']}")
    if pr.get("total_layers"):
        lines.append(f"层数：{pr.get('layer_num') or 0} / {pr.get('total_layers')}")
    lines.append(
        f"温度：喷嘴 {temps.get('nozzle')}°C / 热床 {temps.get('bed')}°C"
        + (f" / 腔温 {temps.get('chamber')}°C" if temps.get("chamber") is not None else "")
    )
    spd_map = {1: "静音", 2: "标准", 3: "运动", 4: "狂暴"}
    spd = spd_map.get(pr.get("speed_level"), str(pr.get("speed_level") or "—"))
    light = "开" if pr.get("chamber_light") == "on" else "关" if pr.get("chamber_light") == "off" else "未知"
    lines.append(f"仓灯：{light} · 速度：{spd}")

    ams_units = pr.get("ams") or []
    if ams_units:
        slot_parts = []
        for t in ams_units[0].get("tray") or []:
            sno = int(t.get("id") or 0) + 1
            if t.get("exists"):
                slot_parts.append(f"槽{sno}:{t.get('tray_type') or '已装'}")
            else:
                slot_parts.append(f"槽{sno}:空")
        if slot_parts:
            lines.append("AMS：" + " | ".join(slot_parts))

    imgs: list[dict] = []
    try:
        jpg = lan_camera.capture_snapshot()
        imgs.append(
            {
                "caption": "P1S 实时画面",
                "mime": "image/jpeg",
                "filename": "p1s-live.jpg",
                "data_base64": base64.b64encode(jpg).decode("ascii"),
            }
        )
    except Exception:
        pass
    return "\n".join(lines), imgs


def _help_text(studio_url: str) -> str:
    return (
        "🤖 BambuLab 3D 工作室 · 微信自然语言助手\n\n"
        "【直接用 /bambu + 自然语言对话（快速模型秒解析多指令）】\n"
        "• /bambu 看一下打印机现在的照片\n"
        "• /bambu 把打印机的灯关了\n"
        "• /bambu 把灯打开再拍张照看看，顺便告诉我现在进度\n"
        "• /bambu 把速度调成静音，模型风扇开到 80%\n"
        "• /bambu 查一下耗材库和 AMS 装了什么料\n"
        "• /bambu 清理 2026-11-01 之前的历史打印和延时视频\n"
        "• /bambu 帮我新建自动化：每天 23:00 空闲时自动关灯\n"
        "• 发图片后说 /bambu 照这张图做一个高 90mm 的笔筒\n\n"
        "【高危操作二次确认】\n"
        "• 删除 SD 卡文件、停止打印等操作会返回 6 位确认码，回复「确认 确认码」执行，「取消 确认码」取消。\n"
        f"• 网页工作台：{studio_url}"
    )


def _plan_fast_intent(text: str, *, fast_model: str) -> dict | None:
    """Use a fast LLM (e.g. gpt-4.1-mini) to translate natural Chinese into 1+ concrete studio commands."""
    try:
        ai_cfg = ai._require_cfg()
    except core.WorkflowError:
        return None

    local_now = dt.datetime.now(dt.timezone(dt.timedelta(hours=8)))
    today_str = local_now.strftime("%Y-%m-%d")
    sys_prompt = f"""你是 Bambu Lab P1S 3D 打印工作室的极速意图路由器。今天日期是 {today_str}（东八区）。
你的任务是把用户的自然语言指令转化为 1 个或多个可执行动作 JSON，或者判断需要交给深度 AI 顾问处理。

严格只输出合法 JSON，格式如下：
{{"route": "actions", "actions": [{{"tool": "工具名", "args": {{...}}}}]}}
或需要深度建模/创建自动化规则/修改耗材配置/复杂技术问答时输出：
{{"route": "full_agent", "actions": []}}

可用的快速执行工具（可在 actions 数组中按顺序组合多个）：
1. get_printer_status: 查打印机状态/温度/进度/层数/AMS。args: {{"force": false}}
2. capture_camera_snapshot: 抓拍并传回打印机内部实时照片（“看一下照片/拍张照/看内部/看看热床”优先用这个）。args: {{"caption": "P1S 实时内部照片"}}
3. inspect_camera_snapshot: 抓拍并用视觉模型分析是否炒面/翘边/打坏。args: {{"question": "用户关注的问题"}}
4. set_chamber_light: 开关机箱照明灯。args: {{"on": true 或 false}}
5. set_print_speed: 切速度档位(1=静音,2=标准,3=运动,4=狂暴)。args: {{"level": 1..4}}
6. set_fan_speed: 调风扇(part=模型冷却,aux=辅助,chamber=腔室排风, percent 0-100)。args: {{"fan": "part"|"aux"|"chamber", "percent": 0..100}}
7. pause_or_resume_print: 暂停或继续当前打印。args: {{"action": "pause"|"resume"}}
8. request_stop_print: 申请停止当前打印（高危，生成确认码）。args: {{"reason": "用户指令"}}
9. get_filament_library: 查耗材库/防潮盒/未拆封库存/AMS装料和余量。args: {{}}
10. sync_ams_filaments: 立即同步一次 AMS 耗材状态。args: {{}}
11. get_sd_storage_summary: 统计 SD 卡打印历史和延时视频占用空间。args: {{"force": false}}
12. get_print_history: 查询最近打印历史或延时视频列表。args: {{"filter_kind": "all"|"3mf"|"timelapse", "query": "", "limit": 10}}
13. request_cleanup_history_before: 按日期清理指定日期之前的历史打印和/或延时视频（高危，生成确认码）。args: {{"before_date": "YYYY-MM-DD", "include_prints": true|false, "include_timelapses": true|false, "reason": "按日期清理"}}
14. list_automations: 查看现有自动化规则列表。args: {{}}
15. run_print_guard_check_now: 立刻运行一次 AI 炒面监工检查。args: {{}}

路由规则：
- 只要用户需求可以由上述 1~5 个工具组合完成（如“把灯关了”“看一下打印机现在的照片”“关灯并查一下温度和SD卡空间”“清理11月1日之前的延时视频”），必须返回 route="actions"！
- 涉及：3D 建模、画概念图/三视图、修改模型、导出 3MF、新建/修改/删除自动化规则、新增/编辑/扣减/移动耗材、保存自定义耗材配置、复杂打印故障咨询，返回 route="full_agent"。
- 如果用户说“关灯并拍张照”，注意顺序：用户如果先说开灯再拍照就先 set_chamber_light(true) 再 capture_camera_snapshot。
- 日期如“11月1日之前”根据今天 {today_str} 补全年份为 YYYY-MM-DD。"""

    fast_cfg = {**ai_cfg, "timeout_seconds": min(float(ai_cfg.get("timeout_seconds") or 30), 20.0)}
    try:
        raw, _ = ai._chat_completion(
            fast_cfg,
            model=fast_model,
            messages=[
                {"role": "system", "content": sys_prompt},
                {"role": "user", "content": text},
            ],
            temperature=0.0,
            json_mode=True,
        )
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return None
        return parsed
    except Exception:
        return None


def _format_fast_action_result(tool_name: str, llm_res: dict, ui_rec: dict) -> str:
    if not ui_rec.get("ok"):
        return f"⚠️ {ui_rec.get('label') or tool_name}失败：{ui_rec.get('summary') or llm_res.get('error') or '未知错误'}"

    if tool_name == "get_printer_status":
        temps = llm_res.get("temperatures") or {}
        spd_map = {1: "静音", 2: "标准", 3: "运动", 4: "狂暴"}
        spd = spd_map.get(llm_res.get("speed_level"), str(llm_res.get("speed_level") or "—"))
        light = "开" if llm_res.get("chamber_light") == "on" else "关" if llm_res.get("chamber_light") == "off" else "未知"
        gstate = llm_res.get("gcode_state") or "未知"
        lines = [f"🖨️ P1S 状态：{gstate}"]
        if gstate in {"RUNNING", "PAUSE", "PREPARE"}:
            lines.append(f"• 任务：{llm_res.get('current_print') or '未知'}（{llm_res.get('progress')}%，剩余约 {llm_res.get('remaining_time_min')} 分钟）")
        if llm_res.get("layer"):
            lines.append(f"• 层数：{llm_res['layer']}")
        lines.append(
            f"• 温度：喷嘴 {temps.get('nozzle')}°C / 热床 {temps.get('bed')}°C"
            + (f" / 腔温 {temps.get('chamber')}°C" if temps.get("chamber") is not None else "")
        )
        lines.append(f"• 仓灯：{light} · 速度：{spd}")
        return "\n".join(lines)

    if tool_name == "capture_camera_snapshot":
        return f"📸 已抓拍并传回 P1S 实时内部照片（{(llm_res.get('snapshot_bytes') or 0) // 1024} KB）。"

    if tool_name == "inspect_camera_snapshot":
        return f"👁️ 实时画面分析：\n{llm_res.get('visual_analysis') or ui_rec.get('summary')}"

    if tool_name == "set_chamber_light":
        return f"💡 {ui_rec.get('summary')}。"

    if tool_name == "set_print_speed":
        return f"⚡ {ui_rec.get('summary')}。"

    if tool_name == "set_fan_speed":
        return f"🌀 {ui_rec.get('summary')}。"

    if tool_name == "pause_or_resume_print":
        return f"⏯️ {ui_rec.get('summary')}。"

    if tool_name == "get_filament_library":
        s = llm_res.get("summary") or {}
        lines = [
            f"🧵 耗材库共 {s.get('total', 0)} 卷（AMS 在机 {s.get('in_ams', 0)} · 未拆封 {s.get('unopened', 0)} · 空盘 {s.get('empty_spools', 0)}）："
        ]
        for sp in (llm_res.get("spools") or [])[:12]:
            slot = sp.get("ams_slot")
            loc = f"AMS槽{slot['slot_number']}" if slot else sp.get("box_id", "")
            rem = f"{sp['remaining_grams']}g" if sp.get("remaining_grams") is not None else "待校准"
            lines.append(f"• {sp['name']} [{loc}] · 剩余 {rem}")
        return "\n".join(lines)

    if tool_name == "get_sd_storage_summary":
        return (
            f"💾 P1S SD 卡占用统计：\n"
            f"• 打印历史（/cache）：{llm_res.get('print_count', 0)} 条，占 {llm_res.get('print_size', '0 B')}\n"
            f"• 延时视频（/timelapse）：{llm_res.get('timelapse_count', 0)} 条，占 {llm_res.get('timelapse_size', '0 B')}\n"
            f"• 合计：{llm_res.get('total_size', '0 B')}"
        )

    if tool_name == "get_print_history":
        rows = llm_res.get("items") or []
        kind_label = "延时视频" if llm_res.get("kind") == "timelapse" else "打印历史"
        lines = [f"📜 最近 {len(rows)} 条{kind_label}（总计 {llm_res.get('total', len(rows))} 条）："]
        for it in rows[:8]:
            d = str(it.get("created_at") or "")[:10]
            lines.append(f"• {d} · {it.get('name')}")
        return "\n".join(lines)

    if tool_name == "list_automations":
        rules = llm_res.get("rules") or []
        lines = [f"⚡ 当前共有 {len(rules)} 条自动化规则："]
        for r in rules[:10]:
            st = "启用" if r.get("enabled") else "停用"
            lines.append(f"• [{st}] {r.get('name')}")
        return "\n".join(lines)

    if tool_name in {"request_stop_print", "request_cleanup_history_before"}:
        if llm_res.get("queued_for_confirmation") is False:
            return f"ℹ️ {llm_res.get('message') or ui_rec.get('summary')}"
        return f"⚠️ {ui_rec.get('summary')}"

    return f"✅ {ui_rec.get('summary') or ui_rec.get('label')}"


def handle_wechat_message(
    *,
    umo: str,
    text: str = "",
    role: str | None = None,
    images: list[dict] | None = None,
    quick_action: str | None = None,
    sender_name: str = "",
    studio_public_url: str | None = None,
) -> dict:
    cfg = load_raw_config(ensure_created=True)
    pub_url = (studio_public_url or cfg.get("studio_public_url") or "http://192.168.10.1:8018").rstrip("/")
    clean_text = (text or "").strip()
    target_role = role if role in {"sarah", "mike"} else (cfg.get("default_role") or "sarah")
    reply_images: list[dict] = []
    pending_actions: list[dict] = []
    tool_executions: list[dict] = []

    # 1. Fast path: L3 confirmation / cancellation code
    m_confirm = _CONFIRM_CMD_RE.match(clean_text)
    if m_confirm and not images:
        code = m_confirm.group(1).upper()
        try:
            res = role_tools.confirm_pending_action_by_code(code, source="wechat")
            reply = f"✅ 已确认执行：{res['title']}\n\n{res.get('result_summary') or '操作已完成。'}"
            # Mirror receipt into the role chat so Web Studio sees it too
            try:
                with core.lock(f"role-chat-{res['role']}"):
                    chat = ai._load_role_chat(res["role"])
                    chat["messages"].append(
                        {
                            "id": f"msg-{secrets.token_hex(6)}",
                            "sender": "assistant",
                            "kind": "action_receipt",
                            "source_channel": "wechat",
                            "content": f"✅ **[微信确认执行] {res['title']}**\n\n{res.get('result_summary') or '操作已完成。'}",
                            "at": core.now(),
                            "model": "system-action",
                        }
                    )
                    ai._save_role_chat(res["role"], chat)
            except Exception:
                pass
        except core.WorkflowError as exc:
            reply = f"⚠️ 确认执行失败：{exc}"
        _append_log({"at": core.now(), "umo": umo, "sender": sender_name, "kind": "confirm", "text": clean_text[:120], "reply": reply[:160]})
        return {"reply": reply, "images": [], "pending_actions": [], "tool_executions": [], "print_authorized": False}

    m_cancel = _CANCEL_CMD_RE.match(clean_text)
    if m_cancel and not images:
        code = m_cancel.group(1).upper()
        try:
            res = role_tools.cancel_pending_action_by_code(code)
            reply = f"🚫 已取消操作：{res['title']}"
        except core.WorkflowError as exc:
            reply = f"⚠️ 取消失败：{exc}"
        _append_log({"at": core.now(), "umo": umo, "sender": sender_name, "kind": "cancel", "text": clean_text[:120], "reply": reply[:160]})
        return {"reply": reply, "images": [], "pending_actions": [], "tool_executions": [], "print_authorized": False}

    # 2. Fast path: hardware & help shortcuts (0 LLM latency)
    qa = str(quick_action or "").strip().lower()
    if qa == "help":
        return {"reply": _help_text(pub_url), "images": [], "pending_actions": [], "tool_executions": [], "print_authorized": False}
    if qa == "status":
        reply, reply_images = _format_quick_status()
        _append_log({"at": core.now(), "umo": umo, "sender": sender_name, "kind": "quick_status", "text": clean_text or "/p1s状态", "reply": reply[:160]})
        return {"reply": reply, "images": reply_images, "pending_actions": [], "tool_executions": [], "print_authorized": False}
    if qa == "snapshot":
        jpg = lan_camera.capture_snapshot()
        reply = f"📸 已抓拍 P1S 实时画面（{len(jpg) // 1024} KB）"
        reply_images = [{"caption": "P1S 实时画面", "mime": "image/jpeg", "filename": "p1s-live.jpg", "data_base64": base64.b64encode(jpg).decode("ascii")}]
        _append_log({"at": core.now(), "umo": umo, "sender": sender_name, "kind": "quick_snapshot", "text": clean_text or "/p1s拍照", "reply": reply})
        return {"reply": reply, "images": reply_images, "pending_actions": [], "tool_executions": [], "print_authorized": False}
    if qa in {"light_on", "light_off"}:
        want_on = qa == "light_on"
        lan_printer.set_chamber_light(want_on)
        reply = "💡 已开启 P1S 机箱照明灯。" if want_on else "🌙 已关闭 P1S 机箱照明灯。"
        _append_log({"at": core.now(), "umo": umo, "sender": sender_name, "kind": qa, "text": clean_text or qa, "reply": reply})
        return {"reply": reply, "images": [], "pending_actions": [], "tool_executions": [], "print_authorized": False}

    # 3. Fast Natural-Language Multi-Action Router (gpt-4.1-mini ~1s) for text operational commands
    if not images and clean_text and role != "mike":
        fast_model = str(cfg.get("fast_model") or DEFAULT_FAST_MODEL).strip()
        plan = _plan_fast_intent(clean_text, fast_model=fast_model)
        if isinstance(plan, dict) and plan.get("route") == "actions":
            raw_actions = [
                a
                for a in (plan.get("actions") or [])
                if isinstance(a, dict) and str(a.get("tool") or "") in _FAST_ALLOWED_TOOLS
            ][:5]
            if raw_actions:
                reply_sections: list[str] = []
                media_attachments: list[dict] = []
                for act in raw_actions:
                    tname = str(act["tool"])
                    targs = act.get("args") if isinstance(act.get("args"), dict) else {}
                    llm_res, ui_rec, pending_act = role_tools.execute_tool_call(target_role, tname, targs)
                    if ui_rec.get("media_attachments"):
                        media_attachments.extend(ui_rec["media_attachments"])
                    tool_executions.append({k: v for k, v in ui_rec.items() if k != "media_attachments"})
                    if pending_act and pending_act.get("id"):
                        pending_actions.append(pending_act)
                    reply_sections.append(_format_fast_action_result(tname, llm_res, ui_rec))

                reply_images = _encode_media_attachments(media_attachments)
                for pa in pending_actions:
                    code = pa.get("confirm_code") or ""
                    if pa.get("can_confirm_in_wechat") and code:
                        details_txt = "\n".join(f"  - {d}" for d in (pa.get("details") or [])[:6])
                        reply_sections.append(
                            f"⚠️ 待确认高危操作：{pa['title']}\n"
                            f"{pa['summary']}\n"
                            + (f"{details_txt}\n" if details_txt else "")
                            + f"回复「确认 {code}」立即执行，或「取消 {code}」取消（30 分钟有效）"
                        )
                reply = "\n\n".join(s for s in reply_sections if s).strip()
                _append_log(
                    {
                        "at": core.now(),
                        "umo": umo,
                        "sender": sender_name,
                        "role": target_role,
                        "kind": "fast_router",
                        "model": fast_model,
                        "tools": [t.get("tool") for t in tool_executions],
                        "text": clean_text[:120],
                        "reply": reply[:160],
                    }
                )
                return {
                    "reply": reply,
                    "role": target_role,
                    "fast_routed": True,
                    "images": reply_images,
                    "pending_actions": pending_actions,
                    "tool_executions": tool_executions,
                    "print_authorized": False,
                }

    # 4. Full AI role conversation (with optional staged multimodal images — complex modeling, rules, advice)
    staged_list: list[dict] = []
    for idx, img in enumerate((images or [])[:4], start=1):
        if isinstance(img, dict) and img.get("data_base64"):
            staged_list.append(
                stage_uploaded_image(
                    str(img.get("filename") or f"wechat-{idx}.jpg"),
                    str(img["data_base64"]),
                )
            )

    augmented_text = clean_text
    if staged_list:
        ids_note = "、".join(f"{s['staged_id']}（{s['width']}×{s['height']}）" for s in staged_list)
        prefix = f"[用户随本条微信上传了 {len(staged_list)} 张参考图，暂存 ID：{ids_note}。如需新建 3D 建模项目，请在 create_project 中传入第一个 staged_image_id 以便自动保存参考图并继续生成概念图或 CAD 模型。]"
        augmented_text = f"{clean_text}\n\n{prefix}" if clean_text else f"请分析这张图片并帮我设计可 3D 打印的模型。\n\n{prefix}"

    res = ai.send_role_message(
        target_role,
        message=augmented_text,
        images=[{"data_base64": s["data_base64"], "mime": s["mime"]} for s in staged_list] or None,
        source_channel="wechat",
    )
    reply_msg = res.get("reply") or {}
    reply = str(reply_msg.get("content") or "").strip()
    tool_executions = list(reply_msg.get("tool_executions") or [])
    pending_actions = list(res.get("pending_actions") or [])
    reply_images = _encode_media_attachments(res.get("media_attachments") or [])

    # Append direct clickable Studio links if projects or 3MF exports were produced
    extra_lines: list[str] = []
    seen_links: set[str] = set()
    for te in tool_executions:
        links = te.get("links") or {}
        if links.get("download_url"):
            full_dl = f"{pub_url}{links['download_url']}"
            if full_dl not in seen_links:
                seen_links.add(full_dl)
                extra_lines.append(f"📦 3MF 下载：{full_dl}")
        if links.get("navigate_route"):
            full_nav = f"{pub_url}/#/{links['navigate_route']}"
            if full_nav not in seen_links:
                seen_links.add(full_nav)
                extra_lines.append(f"🔗 工作台查看：{full_nav}")

    # Always guarantee clear L3 confirmation instructions when any pending action was queued
    for pa in pending_actions:
        code = pa.get("confirm_code") or ""
        if pa.get("can_confirm_in_wechat") and code:
            if code not in reply:
                extra_lines.append(
                    f"⚠️ 待确认：{pa['title']}\n"
                    f"回复「确认 {code}」执行，或「取消 {code}」取消（30 分钟有效）"
                )
        elif pa.get("requires_bed_clear"):
            extra_lines.append(f"⚠️ 实体打印需在网页核对热床后确认：{pub_url}/#/onboarding")

    if extra_lines:
        reply = (reply + "\n\n" + "\n".join(extra_lines)).strip()

    _append_log(
        {
            "at": core.now(),
            "umo": umo,
            "sender": sender_name,
            "role": target_role,
            "kind": "chat",
            "image_count": len(staged_list),
            "tools": [t.get("tool") for t in tool_executions],
            "text": clean_text[:120],
            "reply": reply[:160],
        }
    )

    return {
        "reply": reply,
        "role": target_role,
        "images": reply_images,
        "pending_actions": pending_actions,
        "tool_executions": tool_executions,
        "print_authorized": False,
    }
