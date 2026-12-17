"""Read-only Bambu Lab direct LAN MQTT (TLS 8883) telemetry adapter.

Strictly read-only: only sends MQTT CONNECT, SUBSCRIBE, read-only `pushall`
status request, and DISCONNECT. Never sends print, control, or motion commands.
Credentials stay local under Runtime/private/printer-lan.json (mode 0600).
"""
from __future__ import annotations

import ipaddress
import json
import os
import secrets
import socket
import ssl
import struct
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

from . import core, materials

DEFAULT_MQTT_PORT = 8883
CACHE_TTL_SECONDS = 15.0
STALE_SERVE_MAX_SECONDS = 90.0
AUTH_CONTROL_ERR_CODE = 84033543

_cache_lock = threading.RLock()
_fetch_lock = threading.Lock()
_bg_refreshing = False
_cache: dict = {"key": None, "at": 0.0, "result": None}


def _secret_path() -> Path:
    return core.ROOT / "Runtime/private/printer-lan.json"


def _mask_secret(value: str | None) -> str | None:
    if not value:
        return None
    clean = value.strip()
    if len(clean) <= 4:
        return "*" * len(clean)
    return f"{clean[:2]}****{clean[-2:]}"


def _validate_lan_ip(value: str) -> str:
    raw = (value or "").strip()
    if not raw:
        raise core.WorkflowError("请输入打印机的局域网 IP 地址（例如 192.168.10.152）")
    try:
        addr = ipaddress.ip_address(raw)
    except ValueError as exc:
        raise core.WorkflowError("打印机 IP 地址格式无效，请输入合法的局域网 IPv4 地址") from exc
    if not (addr.is_private or addr.is_loopback or addr.is_link_local):
        raise core.WorkflowError("为保障安全，直连模式仅允许局域网私网 IP 地址")
    return str(addr)


def _read_raw_config() -> dict:
    data = core.read_json(_secret_path(), {})
    return data if isinstance(data, dict) else {}


def is_enabled() -> bool:
    cfg = _read_raw_config()
    return bool(cfg.get("enabled") and cfg.get("ip"))


def public_config() -> dict:
    raw = _read_raw_config()
    card = core.read_json(core.ROOT / "Library/Devices/X2D/device.json", {})
    app_cfg = core.config()
    access = (raw.get("access_code") or "").strip()
    bambuddy_url = (raw.get("bambuddy_url") if "bambuddy_url" in raw else app_cfg.get("bambuddy_url") or "") or ""
    return {
        "enabled": bool(raw.get("enabled", False)),
        "ip": raw.get("ip") or "",
        "port": int(raw.get("port") or DEFAULT_MQTT_PORT),
        "serial": raw.get("serial") or "",
        "access_code_configured": bool(access),
        "access_code_masked": _mask_secret(access),
        "model": raw.get("model") or card.get("model") or "Bambu Lab P1S",
        "name": raw.get("name") or card.get("name") or "Bambu Lab P1S",
        "bambuddy_url": bambuddy_url,
        "updated_at": raw.get("updated_at"),
        "storage_path": "Runtime/private/printer-lan.json",
        "print_authorized": False,
    }


def save_config(
    *,
    enabled: bool = True,
    ip: str | None = None,
    port: int | None = None,
    serial: str | None = None,
    access_code: str | None = None,
    clear_access_code: bool = False,
    model: str | None = None,
    name: str | None = None,
    bambuddy_url: str | None = None,
) -> dict:
    with core.lock("printer-lan"):
        existing = _read_raw_config()
        next_ip = _validate_lan_ip(ip) if (ip is not None and ip.strip()) else (existing.get("ip") or "")
        if enabled and not next_ip:
            raise core.WorkflowError("启用局域网直连前请先填写打印机 IP 地址")
        next_port = int(port if port is not None else existing.get("port") or DEFAULT_MQTT_PORT)
        if not 1 <= next_port <= 65535:
            raise core.WorkflowError("端口号需在 1 到 65535 之间")
        next_serial = (serial if serial is not None else existing.get("serial") or "").strip().upper()
        if clear_access_code:
            next_access = ""
        elif isinstance(access_code, str) and access_code.strip():
            next_access = access_code.strip()
        else:
            next_access = (existing.get("access_code") or "").strip()

        next_model = (model if model is not None else existing.get("model") or "Bambu Lab P1S").strip() or "Bambu Lab P1S"
        next_name = (name if name is not None else existing.get("name") or next_model).strip() or next_model

        next_bambuddy = existing.get("bambuddy_url", "")
        if bambuddy_url is not None:
            cleaned_bb = bambuddy_url.strip()
            if cleaned_bb:
                parsed = urlparse(cleaned_bb)
                if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                    raise core.WorkflowError("Bambuddy 地址需为合法的 http:// 或 https:// URL，或留空")
            next_bambuddy = cleaned_bb

        payload = {
            "schema_version": 1,
            "enabled": bool(enabled),
            "ip": next_ip,
            "port": next_port,
            "serial": next_serial,
            "access_code": next_access,
            "model": next_model,
            "name": next_name,
            "bambuddy_url": next_bambuddy,
            "updated_at": core.now(),
        }
        path = _secret_path()
        core.write_json(path, payload)
        os.chmod(path, 0o600)

        # Keep Runtime/config.json bambuddy_url aligned when user explicitly updated it.
        if bambuddy_url is not None:
            cfg_path = core.ROOT / "Runtime/config.json"
            app_cfg = core.read_json(cfg_path, {})
            app_cfg["bambuddy_url"] = next_bambuddy or None
            core.write_json(cfg_path, app_cfg)

    with _cache_lock:
        _cache.update(key=None, at=0.0, result=None)
    return public_config()


# ---------------------------------------------------------------------------
# Minimal MQTT 3.1.1 over TLS (read-only)
# ---------------------------------------------------------------------------

def _encode_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        byte = n % 128
        n //= 128
        if n > 0:
            byte |= 0x80
        out.append(byte)
        if n == 0:
            break
    return bytes(out)


def _encode_str(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("!H", len(b)) + b


def _mqtt_connect_packet(client_id: str, username: str, password: str, keepalive: int = 30) -> bytes:
    var_header = _encode_str("MQTT") + bytes([4, 0xC2]) + struct.pack("!H", keepalive)
    payload = _encode_str(client_id) + _encode_str(username) + _encode_str(password)
    body = var_header + payload
    return bytes([0x10]) + _encode_varint(len(body)) + body


def _mqtt_subscribe_packet(packet_id: int, topic: str) -> bytes:
    body = struct.pack("!H", packet_id) + _encode_str(topic) + bytes([0])
    return bytes([0x82]) + _encode_varint(len(body)) + body


def _mqtt_publish_packet(topic: str, payload: bytes) -> bytes:
    body = _encode_str(topic) + payload
    return bytes([0x30]) + _encode_varint(len(body)) + body


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError("Connection closed by printer")
        buf.extend(chunk)
    return bytes(buf)


def _read_packet(sock: socket.socket) -> tuple[int, bytes]:
    first = _recv_exact(sock, 1)[0]
    mult = 1
    length = 0
    for _ in range(4):
        byte = _recv_exact(sock, 1)[0]
        length += (byte & 0x7F) * mult
        if (byte & 0x80) == 0:
            break
        mult *= 128
    body = _recv_exact(sock, length) if length else b""
    return first, body


def _parse_publish(first_byte: int, body: bytes) -> tuple[str, bytes]:
    topic_len = struct.unpack("!H", body[:2])[0]
    pos = 2
    topic = body[pos : pos + topic_len].decode("utf-8", errors="replace")
    pos += topic_len
    qos = (first_byte >> 1) & 0x03
    if qos > 0:
        pos += 2  # packet identifier
    return topic, body[pos:]


def _tcp_probe(ip: str, port: int, timeout: float = 2.5) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        return s.connect_ex((ip, port)) == 0
    except OSError:
        return False
    finally:
        s.close()


def _fetch_mqtt_snapshot(ip: str, port: int, access_code: str, serial: str = "", timeout: float = 4.5) -> dict:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    raw_sock = socket.create_connection((ip, port), timeout=3.5)
    sock = ctx.wrap_socket(raw_sock, server_hostname=ip)
    sock.settimeout(3.5)
    merged: dict = {}
    discovered_serial = serial.strip().upper()
    try:
        cid = f"printlab-{secrets.token_hex(4)}"
        sock.sendall(_mqtt_connect_packet(cid, "bblp", access_code))
        first, body = _read_packet(sock)
        if (first >> 4) != 2 or len(body) < 2:
            raise core.WorkflowError("打印机返回了异常的 MQTT 握手响应")
        rc = body[1]
        if rc in {4, 5}:
            raise core.WorkflowError("局域网访问码被打印机拒绝，请核对打印机屏幕上的 8 位访问码（Access Code）")
        if rc != 0:
            raise core.WorkflowError(f"打印机 MQTT 连接被拒绝（错误码 {rc}）")

        sub_topic = f"device/{discovered_serial}/report" if discovered_serial else "device/+/report"
        sock.sendall(_mqtt_subscribe_packet(1, sub_topic))

        if discovered_serial:
            pushall = json.dumps(
                {"pushing": {"sequence_id": "0", "command": "pushall", "version": 1, "push_target": 1}}
            ).encode("utf-8")
            sock.sendall(_mqtt_publish_packet(f"device/{discovered_serial}/request", pushall))

        deadline = time.monotonic() + timeout
        pushed_after_discover = bool(discovered_serial)
        while time.monotonic() < deadline:
            remaining = max(0.15, deadline - time.monotonic())
            sock.settimeout(min(1.5, remaining))
            try:
                p_first, p_body = _read_packet(sock)
            except socket.timeout:
                if merged:
                    break
                continue
            except EOFError:
                break
            ptype = p_first >> 4
            if ptype == 3:  # PUBLISH
                topic, payload = _parse_publish(p_first, p_body)
                parts = topic.split("/")
                if len(parts) == 3 and parts[0] == "device" and parts[2] == "report" and parts[1]:
                    if not discovered_serial:
                        discovered_serial = parts[1].strip().upper()
                        if not pushed_after_discover:
                            pushall = json.dumps(
                                {"pushing": {"sequence_id": "0", "command": "pushall", "version": 1, "push_target": 1}}
                            ).encode("utf-8")
                            try:
                                sock.sendall(_mqtt_publish_packet(f"device/{discovered_serial}/request", pushall))
                                pushed_after_discover = True
                            except OSError:
                                pass
                try:
                    msg = json.loads(payload.decode("utf-8", errors="replace"))
                except ValueError:
                    continue
                if isinstance(msg, dict) and isinstance(msg.get("print"), dict):
                    p = msg["print"]
                    for k, v in p.items():
                        if k == "ams" and isinstance(v, dict) and isinstance(merged.get("ams"), dict):
                            merged["ams"].update(v)
                        else:
                            merged[k] = v
                    # Once we have core temperatures + state (+ ams if available), return promptly
                    if "nozzle_temper" in merged and "bed_temper" in merged and ("ams" in merged or time.monotonic() + 1.5 >= deadline):
                        break
        try:
            sock.sendall(b"\xe0\x00")
        except OSError:
            pass
    finally:
        try:
            sock.close()
        except OSError:
            pass
    return {"print": merged, "serial": discovered_serial}


def _to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_float(value):
    try:
        return round(float(value), 1)
    except (TypeError, ValueError):
        return None


def _normalize_bambu_tray(tray: dict) -> dict:
    tid = _to_int(tray.get("id"))
    tray_type = (tray.get("tray_type") or "").strip()
    sub = (tray.get("tray_sub_brands") or "").strip()
    color = (tray.get("tray_color") or "").strip()
    remain = _to_int(tray.get("remain"))
    tray_weight = _to_float(tray.get("tray_weight"))
    tray_uuid = (tray.get("tray_uuid") or "").strip()
    has_real_color = bool(color and set(color.upper()) != {"0"})
    exists = bool(tray_type or has_real_color)
    return {
        "id": tid if tid is not None else 0,
        "tray_info_idx": tray.get("tray_info_idx") or "",
        "tray_id_name": tray.get("tray_id_name") or "",
        "tray_uuid": tray_uuid,
        "tray_color": color if has_real_color else "",
        "tray_type": tray_type,
        "tray_sub_brands": sub,
        "tray_weight": tray_weight,
        "remain": remain,
        "nozzle_temp_min": _to_int(tray.get("nozzle_temp_min")),
        "nozzle_temp_max": _to_int(tray.get("nozzle_temp_max")),
        "state": 11 if exists else 0,
        "exists": exists,
    }


def _normalize_mqtt_print(p: dict, cfg: dict, observed_ts: float) -> dict:
    state_map = {
        "IDLE": "idle",
        "FINISH": "idle",
        "RUNNING": "printing",
        "PREPARE": "preparing",
        "PAUSE": "paused",
        "FAILED": "failed",
    }
    gcode_state = str(p.get("gcode_state") or "").upper()
    ams_units = []
    ams_root = p.get("ams")
    if isinstance(ams_root, dict) and isinstance(ams_root.get("ams"), list):
        for unit in ams_root["ams"]:
            if not isinstance(unit, dict):
                continue
            uid = _to_int(unit.get("id"))
            trays = [_normalize_bambu_tray(t) for t in unit.get("tray", []) if isinstance(t, dict)]
            ams_units.append(
                {
                    "id": uid if uid is not None else 0,
                    "humidity": _to_int(unit.get("humidity")),
                    "humidity_raw": _to_int(unit.get("humidity_raw")),
                    "temp": _to_float(unit.get("temp")),
                    "tray": trays,
                }
            )
    vt_trays = []
    if isinstance(p.get("vt_tray"), dict):
        vt_trays.append(_normalize_bambu_tray(p["vt_tray"]))

    nozzles = []
    if p.get("nozzle_diameter") or p.get("nozzle_type"):
        nozzles.append(
            {
                "nozzle_type": p.get("nozzle_type") or "",
                "nozzle_diameter": str(p.get("nozzle_diameter") or ""),
            }
        )

    def _fan_pct(raw_val) -> int | None:
        n = _to_int(raw_val)
        if n is None:
            return None
        return max(0, min(100, int(round(n * 100.0 / 15.0))))

    chamber_light = None
    lights_report = p.get("lights_report")
    if isinstance(lights_report, list):
        for entry in lights_report:
            if isinstance(entry, dict) and entry.get("node") == "chamber_light":
                chamber_light = str(entry.get("mode") or "").lower()
                break

    raw_s_obj = p.get("s_obj")
    skipped_objects: list[int] = []
    if isinstance(raw_s_obj, list):
        seen_s: set[int] = set()
        for item in raw_s_obj:
            oid = _to_int(item)
            if oid is not None and oid >= 0 and oid not in seen_s:
                seen_s.add(oid)
                skipped_objects.append(oid)
        skipped_objects.sort()

    return {
        "id": cfg.get("serial") or cfg.get("ip"),
        "name": cfg.get("name") or cfg.get("model") or "Bambu Lab P1S",
        "model": cfg.get("model") or "Bambu Lab P1S",
        "connected": True,
        "state": state_map.get(gcode_state, gcode_state.lower() or "idle"),
        "gcode_state": gcode_state or "IDLE",
        "current_print": p.get("subtask_name") or p.get("gcode_file") or None,
        "subtask_name": p.get("subtask_name") or None,
        "gcode_file": p.get("gcode_file") or None,
        "skipped_objects": skipped_objects,
        "progress": _to_int(p.get("mc_percent")),
        "remaining_time": _to_int(p.get("mc_remaining_time")),
        "layer_num": _to_int(p.get("layer_num")),
        "total_layers": _to_int(p.get("total_layer_num")),
        "temperatures": {
            "nozzle": _to_float(p.get("nozzle_temper")),
            "nozzle_target": _to_float(p.get("nozzle_target_temper")),
            "bed": _to_float(p.get("bed_temper")),
            "bed_target": _to_float(p.get("bed_target_temper")),
            "chamber": _to_float(p.get("chamber_temper")),
        },
        "fans": {
            "part_cooling": _fan_pct(p.get("cooling_fan_speed")),
            "aux": _fan_pct(p.get("big_fan1_speed")),
            "chamber": _fan_pct(p.get("big_fan2_speed")),
            "heatbreak": _fan_pct(p.get("heatbreak_fan_speed")),
        },
        "chamber_light": chamber_light,
        "speed_level": _to_int(p.get("spd_lvl")),
        "speed_magnitude": _to_int(p.get("spd_mag")),
        "wifi_signal": str(p.get("wifi_signal") or "").strip() or None,
        "ams": ams_units,
        "ams_tray_now": _to_int(ams_root.get("tray_now")) if isinstance(ams_root, dict) else None,
        "vt_tray": vt_trays,
        "nozzles": nozzles,
        "sdcard": bool(p.get("sdcard")) if "sdcard" in p else None,
        "hms_errors": p.get("hms") if isinstance(p.get("hms"), list) else [],
        "last_ams_update": observed_ts,
    }


def _sync_device_card(cfg: dict, normalized: dict, serial: str, observed_iso: str) -> None:
    """Persist real observed LAN hardware telemetry into device.json & installed.md (never stores access code)."""
    card_path = core.ROOT / "Library/Devices/X2D/device.json"
    installed_path = core.ROOT / "Library/Devices/X2D/installed.md"
    nozzles = normalized.get("nozzles") or []
    nozzle_diam = nozzles[0].get("nozzle_diameter") if nozzles else None
    nozzle_type = nozzles[0].get("nozzle_type") if nozzles else None
    ams_units = normalized.get("ams") or []
    masked_sn = _mask_secret(serial) if serial else "待读取"

    with core.lock("device-card-sync"):
        card = core.read_json(card_path, {"schema_version": 1, "user_confirmed": {}, "installed": {}})
        if not isinstance(card, dict):
            card = {"schema_version": 1, "user_confirmed": {}, "installed": {}}
        model = cfg.get("model") or card.get("model") or "Bambu Lab P1S"
        card["name"] = cfg.get("name") or card.get("name") or model
        card["model"] = model
        card["verification_status"] = "verified"
        installed = card.get("installed") if isinstance(card.get("installed"), dict) else {}
        installed.update(
            {
                "model": model,
                "connection_mode": "direct_lan",
                "lan_ip": cfg.get("ip"),
                "lan_port": int(cfg.get("port") or DEFAULT_MQTT_PORT),
                "serial_masked": masked_sn,
                "nozzle_diameter_mm": float(nozzle_diam) if nozzle_diam else installed.get("nozzle_diameter_mm"),
                "nozzle_type": nozzle_type or installed.get("nozzle_type"),
                "ams_count": len(ams_units),
                "sdcard": normalized.get("sdcard"),
                "observed_at": observed_iso,
                "source": f"Direct LAN MQTT ({cfg.get('ip')}:{cfg.get('port') or DEFAULT_MQTT_PORT})",
            }
        )
        card["installed"] = installed
        card["unverified"] = [
            item
            for item in (card.get("unverified") or [])
            if item != "机型、喷嘴、打印板、供料连接与材料待核对"
        ]
        core.write_json(card_path, card)

        user_confirmed = card.get("user_confirmed") if isinstance(card.get("user_confirmed"), dict) else {}
        plate = user_confirmed.get("build_plate_description") or "待确认"
        lines = [
            f"# 本机设备 · {card['name']}",
            "",
            f"- **连接方式**：局域网直连（Bambu TLS MQTT `{cfg.get('ip')}:{cfg.get('port') or DEFAULT_MQTT_PORT}`）",
            f"- **机型**：{model}",
            f"- **序列号（脱敏）**：`{masked_sn}`",
            f"- **喷嘴（设备实测）**：{nozzle_diam or '未知'} mm{f'（{nozzle_type}）' if nozzle_type else ''}",
            f"- **打印板（用户确认）**：{plate}",
            f"- **AMS 单元数**：{len(ams_units)}",
            f"- **SD 卡**：{'已插入' if normalized.get('sdcard') is True else '未检测到' if normalized.get('sdcard') is False else '未知'}",
            f"- **最近同步时间**：{observed_iso}",
            "",
            "## 当前 AMS 槽位实测快照",
        ]
        if ams_units:
            for u_idx, unit in enumerate(ams_units):
                hum = unit.get("humidity")
                temp = unit.get("temp")
                lines.append(
                    f"- **AMS {chr(65 + u_idx)}**（湿度等级：{hum if hum is not None else '未知'}，温度：{f'{temp} °C' if temp is not None else '未知'}）"
                )
                for tray in unit.get("tray") or []:
                    slot_no = (tray.get("id") or 0) + 1
                    if tray.get("exists"):
                        mat = tray.get("tray_sub_brands") or tray.get("tray_type") or "未知材料"
                        col = f"#{tray['tray_color'][:6]}" if tray.get("tray_color") else "颜色未知"
                        lines.append(f"  - 槽位 {slot_no}：已装料 · {mat}（色值 `{col}`）")
                    else:
                        lines.append(f"  - 槽位 {slot_no}：空槽")
        else:
            lines.append("- 未检测到 AMS 槽位数据")
        lines.append("")
        lines.append("> 本文件由 PrintLab 局域网直连遥测自动更新（仅只读状态，不含访问码，不触发打印）。")
        installed_path.parent.mkdir(parents=True, exist_ok=True)
        installed_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _refresh_device_status_sync(cfg: dict, ip: str, port: int, access_code: str, serial: str, model: str, name: str, cache_key: tuple) -> dict:
    try:
        fetched = _fetch_mqtt_snapshot(ip, port, access_code, serial=serial)
        raw_print = fetched.get("print") or {}
        discovered_sn = fetched.get("serial") or serial
        if discovered_sn and not serial:
            # Persist auto-discovered serial safely so subsequent polls can call pushall immediately.
            try:
                save_config(enabled=True, serial=discovered_sn)
            except core.WorkflowError:
                pass
        observed_ts = time.time()
        observed_iso = core.now()
        normalized = _normalize_mqtt_print(raw_print, {**cfg, "serial": discovered_sn}, observed_ts)
        has_telemetry = bool(raw_print)
        if has_telemetry:
            try:
                _sync_device_card({**cfg, "serial": discovered_sn}, normalized, discovered_sn, observed_iso)
            except OSError:
                pass
            try:
                from . import filament_library
                filament_library.sync_from_device(normalized, observed_iso)
            except Exception:
                pass
        result = {
            "state": "online",
            "connection_mode": "direct_lan",
            "lan_ip": ip,
            "lan_port": port,
            "serial": discovered_sn or None,
            "tcp_reachable": True,
            "stale": not has_telemetry,
            "updated_at": observed_iso,
            "telemetry_age_seconds": 0.0 if has_telemetry else None,
            "telemetry_source": f"Direct LAN MQTT ({ip}:{port})",
            "printer": normalized,
            "material_slots": materials.slot_overview(
                normalized, [], [], observed_at=observed_iso, printer_model=model
            ),
            "message": (
                f"局域网直连已在线（{ip}:{port}）。"
                if has_telemetry
                else f"已连上打印机 MQTT（{ip}:{port}），等待首次状态上报（建议填入序列号以立即拉取全量状态）。"
            ),
        }
    except core.WorkflowError as exc:
        result = {
            "state": "offline",
            "connection_mode": "direct_lan",
            "lan_ip": ip,
            "lan_port": port,
            "tcp_reachable": _tcp_probe(ip, port),
            "updated_at": core.now(),
            "printer": {"name": name, "model": model, "connected": False},
            "message": str(exc),
        }
    except (OSError, ssl.SSLError, TimeoutError) as exc:
        result = {
            "state": "offline",
            "connection_mode": "direct_lan",
            "lan_ip": ip,
            "lan_port": port,
            "tcp_reachable": False,
            "updated_at": core.now(),
            "printer": {"name": name, "model": model, "connected": False},
            "message": f"无法连接局域网打印机 {ip}:{port}：{exc}",
        }

    with _cache_lock:
        _cache.update(key=cache_key, at=time.monotonic(), result=result)
    return result


def _spawn_background_refresh(cfg: dict, ip: str, port: int, access_code: str, serial: str, model: str, name: str, cache_key: tuple) -> None:
    global _bg_refreshing
    with _cache_lock:
        if _bg_refreshing:
            return
        _bg_refreshing = True

    def _run():
        global _bg_refreshing
        try:
            with _fetch_lock:
                _refresh_device_status_sync(cfg, ip, port, access_code, serial, model, name, cache_key)
        except Exception:
            pass
        finally:
            with _cache_lock:
                _bg_refreshing = False

    threading.Thread(target=_run, name="printlab-lan-refresh", daemon=True).start()


def device_status(*, force: bool = False) -> dict:
    cfg = _read_raw_config()
    if not cfg.get("enabled") or not cfg.get("ip"):
        return {
            "state": "unconfigured",
            "connection_mode": "unconfigured",
            "message": "打印机尚未连接；没有实时状态。",
            "updated_at": None,
            "printer": None,
        }

    ip = cfg["ip"]
    port = int(cfg.get("port") or DEFAULT_MQTT_PORT)
    access_code = (cfg.get("access_code") or "").strip()
    serial = (cfg.get("serial") or "").strip().upper()
    model = cfg.get("model") or "Bambu Lab P1S"
    name = cfg.get("name") or model

    cache_key = (ip, port, serial, bool(access_code))
    now_mono = time.monotonic()
    if not force:
        stale_hit = None
        with _cache_lock:
            if _cache["key"] == cache_key and _cache["result"] is not None:
                age = now_mono - _cache["at"]
                if age < CACHE_TTL_SECONDS:
                    return _cache["result"]
                if age < STALE_SERVE_MAX_SECONDS and _cache["result"].get("state") == "online":
                    stale_hit = _cache["result"]
        if stale_hit is not None:
            _spawn_background_refresh(cfg, ip, port, access_code, serial, model, name, cache_key)
            return stale_hit

    if not access_code:
        reachable = _tcp_probe(ip, port)
        result = {
            "state": "unconfigured",
            "connection_mode": "direct_lan",
            "lan_ip": ip,
            "lan_port": port,
            "tcp_reachable": reachable,
            "updated_at": core.now(),
            "printer": {"name": name, "model": model, "connected": False},
            "message": (
                f"已检测到局域网打印机 {ip}:{port} 在线，请在下方填入 8 位局域网访问码（Access Code）和序列号以读取实时状态。"
                if reachable
                else f"已保存局域网地址 {ip}:{port}，请填入访问码并确认打印机已开机联网。"
            ),
        }
        with _cache_lock:
            _cache.update(key=cache_key, at=now_mono, result=result)
        return result

    with _fetch_lock:
        if not force:
            with _cache_lock:
                if _cache["key"] == cache_key and _cache["result"] is not None and (time.monotonic() - _cache["at"]) < CACHE_TTL_SECONDS:
                    return _cache["result"]
        return _refresh_device_status_sync(cfg, ip, port, access_code, serial, model, name, cache_key)


def test_connection() -> dict:
    cfg = _read_raw_config()
    if not cfg.get("ip"):
        raise core.WorkflowError("请先填写并保存打印机局域网 IP 地址")
    status = device_status(force=True)
    return {
        "ok": status.get("state") == "online",
        "state": status.get("state"),
        "tcp_reachable": status.get("tcp_reachable", False),
        "serial": status.get("serial"),
        "message": status.get("message"),
        "device": status,
        "print_authorized": False,
    }


def build_project_file_command(
    *,
    remote_filename: str,
    plate: int = 1,
    use_ams: bool = True,
    ams_mapping: list[int] | None = None,
    bed_leveling: bool = True,
    timelapse: bool = False,
    subtask_name: str | None = None,
    sequence_id: str | None = None,
) -> dict:
    """Build Bambu Lab P-series/A-series LAN MQTT `project_file` print command."""
    clean_name = Path(str(remote_filename or "").strip()).name
    if not clean_name or not clean_name.lower().endswith(".3mf"):
        raise core.WorkflowError("无效的远程切片文件名，必须为 .gcode.3mf")
    plate_num = max(1, int(plate or 1))
    seq = str(sequence_id or int(time.time() * 1000) % 1_000_000)
    mapping = [int(x) for x in (ams_mapping or [])] if use_ams else []
    if use_ams and not mapping:
        raise core.WorkflowError("启用 AMS 打印时必须指定有效的 AMS 槽位映射（0-based）")
    return {
        "print": {
            "sequence_id": seq,
            "command": "project_file",
            "param": f"Metadata/plate_{plate_num}.gcode",
            "project_id": "0",
            "profile_id": "0",
            "task_id": "0",
            "subtask_id": "0",
            "subtask_name": (subtask_name or clean_name)[:120],
            "file": clean_name,
            "url": f"file:///sdcard/{clean_name}",
            "timelapse": bool(timelapse),
            "bed_type": "auto",
            "bed_leveling": bool(bed_leveling),
            "flow_cali": False,
            "vibration_cali": False,
            "layer_inspect": False,
            "use_ams": bool(use_ams),
            "ams_mapping": mapping,
        }
    }


def send_start_print(
    *,
    remote_filename: str,
    plate: int = 1,
    use_ams: bool = True,
    ams_mapping: list[int] | None = None,
    bed_leveling: bool = True,
    timelapse: bool = False,
    subtask_name: str | None = None,
    timeout: float = 5.0,
) -> dict:
    """Explicitly dispatch an already-uploaded SD-card `.gcode.3mf` via LAN MQTT.

    ONLY called after explicit user confirmation in `print_workflow.start_print_job`.
    """
    cfg = _read_raw_config()
    if not cfg.get("enabled") or not cfg.get("ip"):
        raise core.WorkflowError("请先启用并配置打印机局域网直连 IP")
    ip = cfg["ip"]
    port = int(cfg.get("port") or DEFAULT_MQTT_PORT)
    access_code = (cfg.get("access_code") or "").strip()
    serial = (cfg.get("serial") or "").strip().upper()
    if not access_code:
        raise core.WorkflowError("请先配置打印机 8 位局域网访问码（Access Code）")
    if not serial:
        raise core.WorkflowError("缺少打印机序列号（Serial），请先刷新一次设备状态或手动填入序列号")

    payload_obj = build_project_file_command(
        remote_filename=remote_filename,
        plate=plate,
        use_ams=use_ams,
        ams_mapping=ams_mapping,
        bed_leveling=bed_leveling,
        timelapse=timelapse,
        subtask_name=subtask_name,
    )
    seq = payload_obj["print"]["sequence_id"]
    payload_bytes = json.dumps(payload_obj, separators=(",", ":")).encode("utf-8")

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    ack = None
    observed_state = None
    raw_sock = socket.create_connection((ip, port), timeout=4.0)
    sock = ctx.wrap_socket(raw_sock, server_hostname=ip)
    sock.settimeout(4.0)
    try:
        cid = f"printlab-dispatch-{secrets.token_hex(4)}"
        sock.sendall(_mqtt_connect_packet(cid, "bblp", access_code))
        first, body = _read_packet(sock)
        if (first >> 4) != 2 or len(body) < 2 or body[1] != 0:
            rc = body[1] if len(body) >= 2 else -1
            raise core.WorkflowError(f"打印机 MQTT 鉴权失败（错误码 {rc}），请核对局域网访问码")

        sock.sendall(_mqtt_subscribe_packet(1, f"device/{serial}/report"))
        sock.sendall(_mqtt_publish_packet(f"device/{serial}/request", payload_bytes))

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = max(0.15, deadline - time.monotonic())
            sock.settimeout(min(1.2, remaining))
            try:
                p_first, p_body = _read_packet(sock)
            except socket.timeout:
                if ack is not None:
                    break
                continue
            except EOFError:
                break
            if (p_first >> 4) != 3:
                continue
            _, p_payload = _parse_publish(p_first, p_body)
            try:
                msg = json.loads(p_payload.decode("utf-8", errors="replace"))
            except ValueError:
                continue
            pr = msg.get("print") if isinstance(msg, dict) else None
            if not isinstance(pr, dict):
                continue
            if pr.get("gcode_state"):
                observed_state = str(pr.get("gcode_state"))
            if pr.get("command") == "project_file" or str(pr.get("sequence_id") or "") == seq:
                ack = {
                    "result": pr.get("result"),
                    "reason": pr.get("reason") or pr.get("err_code"),
                    "sequence_id": pr.get("sequence_id"),
                    "gcode_state": observed_state,
                }
                if str(pr.get("result") or "").upper() in {"FAILED", "FAIL"}:
                    raise core.WorkflowError(
                        f"打印机拒绝启动任务：{pr.get('reason') or pr.get('err_code') or pr.get('result')}"
                    )
                break
        try:
            sock.sendall(b"\xe0\x00")
        except OSError:
            pass
    finally:
        try:
            sock.close()
        except OSError:
            pass

    # Clear cached telemetry so next poll fetches fresh printing progress
    with _cache_lock:
        _cache.update(key=None, at=0.0, result=None)

    return {
        "dispatched": True,
        "printer_ip": ip,
        "serial": serial,
        "sequence_id": seq,
        "command_url": payload_obj["print"]["url"],
        "param": payload_obj["print"]["param"],
        "use_ams": payload_obj["print"]["use_ams"],
        "ams_mapping": payload_obj["print"]["ams_mapping"],
        "ack": ack,
        "observed_gcode_state": observed_state,
        "dispatched_at": core.now(),
    }


def _publish_mqtt_command(
    payload_obj: dict,
    *,
    purpose: str = "control",
    timeout: float = 4.0,
    expect_command: str | None = None,
    sequence_id: str | None = None,
    ack_timeout: float = 1.6,
    invalidate_cache: bool = True,
) -> dict:
    """Publish a single non-print-starting MQTT command to the configured LAN printer and inspect ACK."""
    cfg = _read_raw_config()
    if not cfg.get("enabled") or not cfg.get("ip"):
        raise core.WorkflowError("请先启用并配置打印机局域网直连 IP")
    ip = cfg["ip"]
    port = int(cfg.get("port") or DEFAULT_MQTT_PORT)
    access_code = (cfg.get("access_code") or "").strip()
    serial = (cfg.get("serial") or "").strip().upper()
    if not access_code or not serial:
        raise core.WorkflowError("缺少局域网访问码或打印机序列号，无法发送设备指令")

    payload_bytes = json.dumps(payload_obj, separators=(",", ":")).encode("utf-8")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    ack_raw: dict | None = None
    accepted = True
    err_code: int | None = None
    auth_control_blocked = False
    error_message: str | None = None

    with _fetch_lock:
        raw_sock = socket.create_connection((ip, port), timeout=timeout)
        sock = ctx.wrap_socket(raw_sock, server_hostname=ip)
        sock.settimeout(timeout)
        try:
            cid = f"printlab-{purpose}-{secrets.token_hex(4)}"
            sock.sendall(_mqtt_connect_packet(cid, "bblp", access_code))
            first, body = _read_packet(sock)
            if (first >> 4) != 2 or len(body) < 2 or body[1] != 0:
                raise core.WorkflowError("打印机 MQTT 鉴权失败，请核对 8 位局域网访问码")

            watch_ack = bool(expect_command or sequence_id) and ack_timeout > 0
            if watch_ack:
                sock.sendall(_mqtt_subscribe_packet(1, f"device/{serial}/report"))
            sock.sendall(_mqtt_publish_packet(f"device/{serial}/request", payload_bytes))

            if watch_ack:
                deadline = time.monotonic() + ack_timeout
                while time.monotonic() < deadline:
                    rem = max(0.1, deadline - time.monotonic())
                    sock.settimeout(min(0.6, rem))
                    try:
                        p_first, p_body = _read_packet(sock)
                    except (socket.timeout, EOFError):
                        break
                    if (p_first >> 4) != 3:
                        continue
                    _, p_payload = _parse_publish(p_first, p_body)
                    try:
                        msg = json.loads(p_payload.decode("utf-8", errors="replace"))
                    except ValueError:
                        continue
                    if not isinstance(msg, dict):
                        continue
                    for section_key in ("print", "system"):
                        sec = msg.get(section_key)
                        if not isinstance(sec, dict):
                            continue
                        cmd_match = expect_command and sec.get("command") == expect_command
                        seq_match = sequence_id and str(sec.get("sequence_id") or "") == str(sequence_id)
                        if cmd_match or seq_match:
                            ack_raw = sec
                            break
                    if ack_raw is not None:
                        break
            else:
                time.sleep(0.12)

            try:
                sock.sendall(b"\xe0\x00")
            except OSError:
                pass
        finally:
            try:
                sock.close()
            except OSError:
                pass

    if ack_raw is not None:
        raw_err = ack_raw.get("err_code")
        try:
            err_code = int(raw_err) if raw_err is not None else None
        except (TypeError, ValueError):
            err_code = None
        res_str = str(ack_raw.get("result") or "").strip().upper()
        if err_code == AUTH_CONTROL_ERR_CODE:
            accepted = False
            auth_control_blocked = True
            error_message = (
                "P1S 当前固件启用了安全控制（错误码 84033543），拒绝了局域网 MQTT 写入指令。"
                "如需远程改写 AMS 颜色/控制参数，请在打印机屏幕开启「局域网仅限模式 + 开发者模式」。"
            )
        elif (err_code is not None and err_code != 0) or res_str in {"FAIL", "FAILED"}:
            accepted = False
            reason = ack_raw.get("reason") or ack_raw.get("result") or f"err_code={err_code}"
            error_message = f"打印机拒绝了指令（{reason}）"

    if invalidate_cache and accepted:
        with _cache_lock:
            _cache.update(key=None, at=0.0, result=None)
    return {
        "printer_ip": ip,
        "serial": serial,
        "sent_at": core.now(),
        "accepted": accepted,
        "err_code": err_code,
        "auth_control_blocked": auth_control_blocked,
        "error_message": error_message,
        "ack": ack_raw,
        "print_authorized": False,
    }


def send_pause_print(timeout: float = 4.0) -> dict:
    """Send a pause-only MQTT command to the LAN printer (never starts or resumes printing)."""
    seq = str(int(time.time() * 1000) % 1_000_000)
    res = _publish_mqtt_command(
        {"print": {"sequence_id": seq, "command": "pause", "param": ""}},
        purpose="pause",
        timeout=timeout,
    )
    return {
        "paused": True,
        "printer_ip": res["printer_ip"],
        "serial": res["serial"],
        "sequence_id": seq,
        "paused_at": res["sent_at"],
    }


def _patch_cached_printer(**updates) -> None:
    """Update warm in-memory telemetry cache immediately after an accepted control command."""
    with _cache_lock:
        res = _cache.get("result")
        if not isinstance(res, dict) or res.get("state") != "online":
            return
        pr = res.get("printer")
        if not isinstance(pr, dict):
            return
        for k, v in updates.items():
            if k == "fan_update" and isinstance(v, tuple) and len(v) == 2:
                fans = pr.get("fans")
                if isinstance(fans, dict):
                    fans[v[0]] = v[1]
            else:
                pr[k] = v
        res["updated_at"] = core.now()
        _cache["at"] = time.monotonic()


def set_chamber_light(on: bool) -> dict:
    """Toggle P1S chamber LED light over LAN MQTT."""
    seq = str(int(time.time() * 1000) % 1_000_000)
    mode = "on" if on else "off"
    res = _publish_mqtt_command(
        {
            "system": {
                "sequence_id": seq,
                "command": "ledctrl",
                "led_node": "chamber_light",
                "led_mode": mode,
                "led_on_time": 500,
                "led_off_time": 500,
                "loop_times": 0,
                "interval_time": 0,
            }
        },
        purpose="light",
        expect_command="ledctrl",
        sequence_id=seq,
        ack_timeout=1.5,
        invalidate_cache=False,
    )
    if res.get("accepted") is False:
        raise core.WorkflowError(res.get("error_message") or "打印机拒绝了仓灯控制指令")
    _patch_cached_printer(chamber_light=mode)
    return {**res, "chamber_light": mode, "sequence_id": seq}


SPEED_LEVEL_LABELS = {1: "静音 (50%)", 2: "标准 (100%)", 3: "运动 (124%)", 4: "狂暴 (166%)"}
SPEED_LEVEL_MAG = {1: 50, 2: 100, 3: 124, 4: 166}


def set_print_speed(level: int) -> dict:
    """Set P1S print speed profile (1=Silent, 2=Standard, 3=Sport, 4=Ludicrous)."""
    lvl = int(level)
    if lvl not in SPEED_LEVEL_LABELS:
        raise core.WorkflowError("速度档位必须是 1（静音）到 4（狂暴）")
    seq = str(int(time.time() * 1000) % 1_000_000)
    res = _publish_mqtt_command(
        {"print": {"sequence_id": seq, "command": "print_speed", "param": str(lvl)}},
        purpose="speed",
        expect_command="print_speed",
        sequence_id=seq,
        ack_timeout=1.5,
        invalidate_cache=False,
    )
    if res.get("accepted") is False:
        raise core.WorkflowError(res.get("error_message") or "打印机拒绝了速度档位修改")
    _patch_cached_printer(speed_level=lvl, speed_magnitude=SPEED_LEVEL_MAG[lvl])
    return {**res, "speed_level": lvl, "speed_label": SPEED_LEVEL_LABELS[lvl], "sequence_id": seq}


_FAN_INDEX = {"part": 1, "aux": 2, "chamber": 3}
_FAN_TELEMETRY_KEY = {"part": "part_cooling", "aux": "aux", "chamber": "chamber"}


def set_fan_speed(fan: str, percent: int) -> dict:
    """Adjust P1S part/aux/chamber fan speed (0–100%) via M106 gcode_line."""
    if fan not in _FAN_INDEX:
        raise core.WorkflowError("不支持的风扇通道（仅支持 part / aux / chamber）")
    pct = max(0, min(100, int(percent)))
    pwm = int(round(pct * 255 / 100))
    seq = str(int(time.time() * 1000) % 1_000_000)
    res = _publish_mqtt_command(
        {"print": {"sequence_id": seq, "command": "gcode_line", "param": f"M106 P{_FAN_INDEX[fan]} S{pwm}\n"}},
        purpose="fan",
        expect_command="gcode_line",
        sequence_id=seq,
        ack_timeout=1.5,
        invalidate_cache=False,
    )
    if res.get("accepted") is False:
        raise core.WorkflowError(res.get("error_message") or "打印机拒绝了风扇转速控制")
    _patch_cached_printer(fan_update=(_FAN_TELEMETRY_KEY[fan], pct))
    return {**res, "fan": fan, "percent": pct, "pwm": pwm, "sequence_id": seq}


def set_bed_temp(temp: int) -> dict:
    """Set P1S heated bed target temperature (0–110°C) via M140 gcode_line."""
    target = max(0, min(110, int(temp)))
    seq = str(int(time.time() * 1000) % 1_000_000)
    res = _publish_mqtt_command(
        {"print": {"sequence_id": seq, "command": "gcode_line", "param": f"M140 S{target}\n"}},
        purpose="bed_temp",
        expect_command="gcode_line",
        sequence_id=seq,
        ack_timeout=1.5,
        invalidate_cache=False,
    )
    if res.get("accepted") is False:
        raise core.WorkflowError(res.get("error_message") or "打印机拒绝了热床温度控制")
    return {**res, "bed_target": target, "sequence_id": seq}


def set_nozzle_temp(temp: int) -> dict:
    """Set P1S nozzle target temperature (0–300°C) via M104 gcode_line."""
    target = max(0, min(300, int(temp)))
    seq = str(int(time.time() * 1000) % 1_000_000)
    res = _publish_mqtt_command(
        {"print": {"sequence_id": seq, "command": "gcode_line", "param": f"M104 S{target}\n"}},
        purpose="nozzle_temp",
        expect_command="gcode_line",
        sequence_id=seq,
        ack_timeout=1.5,
        invalidate_cache=False,
    )
    if res.get("accepted") is False:
        raise core.WorkflowError(res.get("error_message") or "打印机拒绝了喷嘴温度控制")
    return {**res, "nozzle_target": target, "sequence_id": seq}


def control_active_job(action: str) -> dict:
    """Control an already-running or paused print job (pause / resume / stop). Never starts a new print."""
    act = str(action or "").strip().lower()
    if act not in {"pause", "resume", "stop"}:
        raise core.WorkflowError("仅支持 pause / resume / stop 指令")
    live = device_status(force=True)
    if live.get("state") != "online":
        raise core.WorkflowError("打印机当前离线，无法执行任务控制")
    gstate = str((live.get("printer") or {}).get("gcode_state") or "").upper()
    if act == "resume" and gstate != "PAUSE":
        raise core.WorkflowError(f"当前设备状态为 {gstate or 'IDLE'}，仅在已暂停（PAUSE）时才能继续打印")
    if act in {"pause", "stop"} and gstate not in {"RUNNING", "PAUSE", "PREPARE"}:
        raise core.WorkflowError(f"当前没有正在执行的打印任务（状态：{gstate or 'IDLE'}）")

    seq = str(int(time.time() * 1000) % 1_000_000)
    res = _publish_mqtt_command(
        {"print": {"sequence_id": seq, "command": act, "param": ""}},
        purpose=act,
        expect_command=act,
        sequence_id=seq,
        ack_timeout=1.5,
    )
    if res.get("accepted") is False:
        raise core.WorkflowError(res.get("error_message") or f"打印机拒绝了 {act} 控制指令")
    return {**res, "action": act, "previous_state": gstate, "sequence_id": seq}


_GENERIC_TRAY_INFO_IDX = {
    "PLA": "GFL99",
    "PETG": "GFG99",
    "TPU": "GFU99",
    "ABS": "GFB99",
    "ASA": "GFA99",
    "PA": "GFN99",
    "PC": "GFC99",
    "PVA": "GFS99",
    "SUPPORT": "GFS99",
}

_DEFAULT_NOZZLE_TEMPS = {
    "PLA": (190, 230),
    "PETG": (230, 270),
    "TPU": (210, 240),
    "ABS": (240, 280),
    "ASA": (240, 280),
    "PA": (260, 300),
    "PC": (260, 290),
    "PVA": (190, 220),
}


def set_ams_filament_setting(
    *,
    ams_id: int = 0,
    tray_id: int,
    tray_type: str = "PLA",
    tray_color: str = "#94A3B8",
    tray_info_idx: str = "",
    nozzle_temp_min: int | None = None,
    nozzle_temp_max: int | None = None,
    setting_id: str = "",
) -> dict:
    """Push third-party spool color, material, custom profile ID, and nozzle temps to a P1S AMS slot via MQTT."""
    aid = max(0, int(ams_id))
    tid = int(tray_id)
    if tid not in {0, 1, 2, 3}:
        raise core.WorkflowError("AMS 槽位索引（tray_id）必须是 0 到 3（对应槽位 1–4）")

    mat = str(tray_type or "PLA").strip().upper() or "PLA"
    raw_hex = str(tray_color or "94A3B8").strip().lstrip("#").upper()
    if len(raw_hex) == 6:
        rgba = raw_hex + "FF"
    elif len(raw_hex) == 8:
        rgba = raw_hex
    else:
        rgba = "94A3B8FF"

    info_idx = str(tray_info_idx or "").strip() or _GENERIC_TRAY_INFO_IDX.get(mat, "GFL99")
    def_min, def_max = _DEFAULT_NOZZLE_TEMPS.get(mat, (190, 240))
    tmin = int(nozzle_temp_min) if nozzle_temp_min and int(nozzle_temp_min) > 0 else def_min
    tmax = int(nozzle_temp_max) if nozzle_temp_max and int(nozzle_temp_max) >= tmin else max(def_max, tmin + 20)

    seq = str(int(time.time() * 1000) % 1_000_000)
    res = _publish_mqtt_command(
        {
            "print": {
                "sequence_id": seq,
                "command": "ams_filament_setting",
                "ams_id": aid,
                "tray_id": tid,
                "tray_info_idx": info_idx,
                "tray_color": rgba,
                "nozzle_temp_min": tmin,
                "nozzle_temp_max": tmax,
                "tray_type": mat,
                "setting_id": str(setting_id or ""),
            }
        },
        purpose="ams-filament-setting",
        expect_command="ams_filament_setting",
        sequence_id=seq,
        ack_timeout=1.6,
    )
    return {
        **res,
        "ams_id": aid,
        "tray_id": tid,
        "slot_number": tid + 1,
        "tray_type": mat,
        "tray_color": rgba,
        "tray_info_idx": info_idx,
        "nozzle_temp_min": tmin,
        "nozzle_temp_max": tmax,
        "sequence_id": seq,
    }


def skip_objects(object_ids: list[int]) -> dict:
    """Skip one or more failed objects on the active print plate via Bambu LAN MQTT `skip_objects`.

    Bambu protocol requires `obj_list` to be the cumulative list of all skipped `identify_id` integers.
    Never starts a new print; only operates on an actively running/paused/preparing print job.
    """
    clean_ids: list[int] = []
    seen: set[int] = set()
    for raw in object_ids or []:
        oid = _to_int(raw)
        if oid is None or oid <= 0:
            raise core.WorkflowError(f"无效的零件 ID（{raw!r}），必须为正整数 identify_id")
        if oid not in seen:
            seen.add(oid)
            clean_ids.append(oid)
    if not clean_ids:
        raise core.WorkflowError("请至少选择一个要跳过的零件")

    live = device_status(force=True)
    if live.get("state") != "online":
        raise core.WorkflowError("打印机当前离线，无法发送跳过零件指令")
    pr = live.get("printer") or {}
    gstate = str(pr.get("gcode_state") or "").upper()
    if gstate not in {"RUNNING", "PAUSE", "PREPARE"}:
        raise core.WorkflowError(f"当前没有正在执行的打印任务（状态：{gstate or 'IDLE'}），仅打印中可跳过零件")

    existing = [int(x) for x in (pr.get("skipped_objects") or []) if isinstance(x, int) and x > 0]
    existing_set = set(existing)
    newly_added = sorted(oid for oid in clean_ids if oid not in existing_set)
    if not newly_added:
        raise core.WorkflowError("选中的零件已在跳过列表中，无需重复发送")

    cumulative = sorted(existing_set | set(clean_ids))
    seq = str(int(time.time() * 1000) % 1_000_000)
    res = _publish_mqtt_command(
        {
            "print": {
                "sequence_id": seq,
                "command": "skip_objects",
                "obj_list": cumulative,
            }
        },
        purpose="skip-objects",
        expect_command="skip_objects",
        sequence_id=seq,
        ack_timeout=2.0,
        invalidate_cache=False,
    )
    if res.get("accepted") is False:
        raise core.WorkflowError(res.get("error_message") or "打印机拒绝了跳过零件指令")
    _patch_cached_printer(skipped_objects=cumulative)
    return {
        **res,
        "ok": True,
        "skipped_ids": cumulative,
        "newly_skipped_ids": newly_added,
        "previous_skipped_ids": sorted(existing_set),
        "gcode_state": gstate,
        "current_print": pr.get("current_print"),
        "sequence_id": seq,
        "print_authorized": False,
    }
