"""Tests for the Phase 1 automation engine, REST API, triggers, cooldowns, and AI tools."""
from __future__ import annotations

import datetime as dt
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from printlab import automations, core, lan_camera, lan_printer, prepared_api, print_guard, role_tools
from printlab.api import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "ROOT", tmp_path)
    prepared_api._sessions.clear()
    with automations._worker_lock:
        automations._worker_state.update(
            last_gcode_state=None,
            last_hms_count=0,
            last_sd_check_mono=0.0,
            last_sd_total_bytes=None,
            last_error=None,
        )
    return TestClient(app, base_url="http://127.0.0.1:8018")


def csrf_headers(client):
    token = client.get("/api/prepared/session").json()["csrf_token"]
    return {"Origin": "http://127.0.0.1:8018", "X-PrintLab-CSRF": token}


def test_automations_api_crud_and_csrf(client):
    r0 = client.get("/api/automations")
    assert r0.status_code == 200
    assert r0.headers["cache-control"] == "no-store"
    assert r0.headers["x-frame-options"] == "DENY"
    body0 = r0.json()
    assert len(body0["rules"]) >= 6
    assert body0["print_authorized"] is False

    # Missing CSRF blocked
    assert client.post("/api/automations/rules", json={"name": "x", "trigger": {"type": "print_finished"}, "actions": [{"type": "chamber_light", "on": False}]}).status_code == 403

    h = csrf_headers(client)
    # Create rule
    cr = client.post(
        "/api/automations/rules",
        headers=h,
        json={
            "name": "PLA 库存告警",
            "description": "PLA 少于 2 卷提醒",
            "enabled": True,
            "trigger": {"type": "stock_low", "material": "PLA", "min_spools": 2},
            "actions": [{"type": "wechat_notify", "message": "库存告急：{reason}", "attach_camera": False}],
            "cooldown_seconds": 3600,
        },
    )
    assert cr.status_code == 200
    rid = cr.json()["rule"]["id"]

    # Toggle off & back on
    tg = client.patch(f"/api/automations/rules/{rid}/toggle", headers=h, json={"enabled": False})
    assert tg.status_code == 200
    assert tg.json()["rule"]["enabled"] is False

    # Update
    up = client.put(
        f"/api/automations/rules/{rid}",
        headers=h,
        json={
            "name": "PLA 库存告警 v2",
            "description": "调整为 3 卷",
            "enabled": True,
            "trigger": {"type": "stock_low", "material": "PLA", "min_spools": 3},
            "actions": [{"type": "wechat_notify", "message": "补货：{reason}", "attach_camera": False}],
            "cooldown_seconds": 7200,
        },
    )
    assert up.status_code == 200
    assert up.json()["rule"]["name"] == "PLA 库存告警 v2"
    assert up.json()["rule"]["trigger"]["min_spools"] == 3

    # Delete
    dl = client.delete(f"/api/automations/rules/{rid}", headers=h)
    assert dl.status_code == 200
    assert all(r["id"] != rid for r in dl.json()["overview"]["rules"])


def test_automations_triggers_and_cooldowns(client):
    # Replace starter rules with focused test rules
    for r in automations.list_view()["rules"]:
        automations.delete_rule(r["id"])

    automations.save_rule(
        rule_id="r-finish",
        name="完工通知",
        enabled=True,
        trigger={"type": "print_finished"},
        actions=[{"type": "wechat_notify", "message": "完成 {task}", "attach_camera": True}],
        cooldown_seconds=60,
    )
    automations.save_rule(
        rule_id="r-night",
        name="夜间关灯",
        enabled=True,
        trigger={"type": "daily_schedule", "time": "23:00", "only_when_idle": True, "tz_offset_hours": 8},
        actions=[{"type": "chamber_light", "on": False}],
        cooldown_seconds=60,
    )
    automations.save_rule(
        rule_id="r-low",
        name="余量告警",
        enabled=True,
        trigger={"type": "filament_low", "threshold_grams": 150, "threshold_percent": 15},
        actions=[{"type": "wechat_notify", "message": "{reason}", "attach_camera": False}],
        cooldown_seconds=86400,
    )
    automations.save_rule(
        rule_id="r-sd",
        name="SD满告警",
        enabled=True,
        trigger={"type": "sdcard_usage_high", "max_gb": 5.0},
        actions=[{"type": "wechat_notify", "message": "{reason}", "attach_camera": False}],
        cooldown_seconds=86400,
    )

    pushes = []
    lights = []
    with (
        mock.patch.object(lan_camera, "capture_snapshot", return_value=b"\xff\xd8fake\xff\xd9"),
        mock.patch.object(print_guard, "push_to_astrbot", side_effect=lambda msg, *, jpg_bytes=None, filename="x.jpg", cfg=None: (pushes.append((msg, bool(jpg_bytes))), {"sent": True, "attached_image": bool(jpg_bytes)})[1]),
        mock.patch.object(lan_printer, "set_chamber_light", side_effect=lambda on: (lights.append(on), {"chamber_light": "off"})[1]),
    ):
        running_dev = {"state": "online", "printer": {"gcode_state": "RUNNING", "current_print": "tower.3mf", "progress": 90, "temperatures": {"nozzle": 220, "bed": 60}}}
        finish_dev = {"state": "online", "printer": {"gcode_state": "FINISH", "current_print": "tower.3mf", "progress": 100, "temperatures": {"nozzle": 45, "bed": 35}}}
        low_lib = {"spools": [{"id": "SP001", "name": "红 PLA", "status": "active", "remaining_grams": 80, "remaining_percent": 8}]}
        tz8 = dt.timezone(dt.timedelta(hours=8))

        # Tick 1: first boot observation as RUNNING + 23:00 (must NOT turn off light because only_when_idle=True, must NOT fire print_finished)
        r1 = automations.evaluate_once(dev=running_dev, lib=low_lib, sd_total_bytes=6 * 1024**3, now_dt=dt.datetime(2026, 12, 11, 23, 0, tzinfo=tz8))
        fired_ids_1 = {e["rule_id"] for e in r1}
        assert fired_ids_1 == {"r-low", "r-sd"}
        assert lights == []

        # Tick 2: transition RUNNING -> FINISH at 23:00 -> fires r-finish + r-night, while r-low & r-sd are suppressed by 24h cooldown!
        r2 = automations.evaluate_once(dev=finish_dev, lib=low_lib, sd_total_bytes=6 * 1024**3, now_dt=dt.datetime(2026, 12, 11, 23, 0, tzinfo=tz8))
        fired_ids_2 = {e["rule_id"] for e in r2}
        assert fired_ids_2 == {"r-finish", "r-night"}
        assert lights == [False]
        assert any("完成 tower.3mf" in m and has_img for m, has_img in pushes)

        # Tick 3: same minute 23:00 again -> daily schedule must NOT double-fire!
        r3 = automations.evaluate_once(dev=finish_dev, lib=low_lib, sd_total_bytes=6 * 1024**3, now_dt=dt.datetime(2026, 12, 11, 23, 0, tzinfo=tz8))
        assert r3 == []


def test_print_started_same_task_debounce_and_weixin_oc_error_hint(client):
    for r in automations.list_view()["rules"]:
        automations.delete_rule(r["id"])
    automations.save_rule(
        rule_id="r-start",
        name="开打提醒",
        enabled=True,
        trigger={"type": "print_started"},
        actions=[{"type": "wechat_notify", "message": "开打 {task}", "attach_camera": False}],
        cooldown_seconds=0,
    )
    pushes = []
    with mock.patch.object(
        print_guard,
        "push_to_astrbot",
        side_effect=lambda msg, *, jpg_bytes=None, filename="x.jpg", cfg=None: (pushes.append(msg), {"sent": True})[1],
    ):
        idle_dev = {"state": "online", "printer": {"gcode_state": "IDLE", "current_print": None, "progress": 0}}
        run1 = {"state": "online", "printer": {"gcode_state": "RUNNING", "current_print": "hat_plate_2", "progress": 1}}
        run_mid = {"state": "online", "printer": {"gcode_state": "RUNNING", "current_print": "hat_plate_2", "progress": 15}}
        fin_dev = {"state": "online", "printer": {"gcode_state": "FINISH", "current_print": "hat_plate_2", "progress": 100}}

        # Boot as IDLE -> start hat_plate_2 -> fires once
        assert automations.evaluate_once(dev=idle_dev) == []
        assert len(automations.evaluate_once(dev=run1)) == 1
        assert len(pushes) == 1

        # Brief MQTT IDLE glitch mid-print then back to RUNNING for same task -> debounced!
        assert automations.evaluate_once(dev=idle_dev) == []
        assert automations.evaluate_once(dev=run_mid) == []
        assert len(pushes) == 1

        # After real FINISH, re-printing the same task DOES fire again
        assert automations.evaluate_once(dev=fin_dev) == []
        assert len(automations.evaluate_once(dev=run1)) == 1
        assert len(pushes) == 2

    hint = print_guard._format_astrbot_error(
        400,
        '{"status":"error","message":"Failed to send message: weixin_oc(weixin_personal_pjnf) failed to send 1 message segment(s)"}',
    )
    assert "24 小时" in hint and "context_token" in hint and "wecom" in hint


def test_role_tools_automation_upsert_and_l3_delete(client):
    res, ui, pend = role_tools.execute_tool_call(
        "mike",
        "upsert_automation_rule",
        {
            "name": "AMS 湿度告警",
            "trigger": {"type": "ams_humidity_high", "max_humidity_percent": 45},
            "actions": [{"type": "wechat_notify", "message": "湿度高：{reason}", "attach_camera": False}],
        },
    )
    assert res["ok"] is True and ui["level"] == "L2" and pend is None
    rid = res["rule"]["id"]

    # L3 delete queues pending card rather than deleting immediately
    res_del, ui_del, pend_del = role_tools.execute_tool_call("mike", "request_delete_automation_rule", {"rule_id": rid, "reason": "不再需要"})
    assert res_del["ok"] is True and ui_del["level"] == "L3" and pend_del["status"] == "pending"
    assert any(r["id"] == rid for r in automations.list_view()["rules"])

    # Confirming deletes it
    done = role_tools.confirm_pending_action("mike", pend_del["id"])
    assert done["status"] == "executed"
    assert all(r["id"] != rid for r in automations.list_view()["rules"])


def test_auto_deduct_third_party_filaments_and_gcode_header_parser(client):
    from printlab import filament_library, lan_history

    header = (
        "; total layer number: 262\n"
        "; total filament weight [g] : 112.31,173.08\n"
        "; filament: 1,2\n"
    )
    parsed = lan_history.parse_gcode_header_filament_usage(header)
    assert parsed["total_g"] == 285.39
    assert parsed["filaments"] == [{"slot_number": 1, "used_g": 112.31}, {"slot_number": 2, "used_g": 173.08}]

    # Seed slot 1 = official RFID spool (must NOT be double-deducted), slot 2 = third-party spool (500g remaining)
    filament_library.sync_from_device(
        {
            "ams": [
                {
                    "id": 0,
                    "tray": [
                        {"id": 0, "exists": True, "tray_type": "PLA", "tray_color": "FFFFFFFF", "tray_uuid": "AABBCCDDEEFF00112233445566778899", "remain": 80},
                        {"id": 1, "exists": True, "tray_type": "PLA", "tray_color": "F72323FF", "tray_uuid": "00000000000000000000000000000000", "remain": -1},
                    ],
                }
            ]
        }
    )
    lib0 = filament_library.view()
    rfid_sp = next(s for s in lib0["spools"] if s["rfid_uuid"])
    third_sp = next(s for s in lib0["spools"] if not s["rfid_uuid"])
    filament_library.update_spool(third_sp["id"], remaining_grams=500.0)

    summaries = automations.auto_deduct_third_party_filaments("christmas_hat", usage_info=parsed)
    assert len(summaries) == 1
    assert "-173.1g" in summaries[0]
    lib1 = filament_library.view()
    rfid_after = next(s for s in lib1["spools"] if s["id"] == rfid_sp["id"])
    third_after = next(s for s in lib1["spools"] if s["id"] == third_sp["id"])
    assert rfid_after["remaining_grams"] == 800.0  # untouched!
    assert third_after["remaining_grams"] == 326.9  # 500 - 173.1!


def test_delay_action_conditions_and_new_triggers(client, monkeypatch):
    import datetime as dt
    import time as pytime
    from printlab import lan_printer

    events: list[tuple] = []
    monkeypatch.setattr(lan_printer, "set_chamber_light", lambda on: events.append(("light", on)) or {"ok": True})
    monkeypatch.setattr(lan_printer, "set_bed_temp", lambda t: events.append(("bed", t)) or {"ok": True})
    monkeypatch.setattr(lan_printer, "set_nozzle_temp", lambda t: events.append(("nozzle", t)) or {"ok": True})
    monkeypatch.setattr(lan_printer, "is_enabled", lambda: False)

    # Clear starter rules for deterministic test
    for r in list(automations.list_view()["rules"]):
        automations.delete_rule(r["id"])

    # 1. Delay action (1s) + bed/nozzle temp + overnight time_window condition
    saved = automations.save_rule(
        name="夜间到第3层延迟关灯降温",
        enabled=True,
        trigger={"type": "layer_reached", "target_layer": 3},
        conditions={"time_window": {"start": "22:00", "end": "07:00"}},
        actions=[
            {"type": "delay", "seconds": 1},
            {"type": "chamber_light", "on": False},
            {"type": "set_bed_temp", "temp": 0},
        ],
        cooldown_seconds=0,
    )["rule"]

    dev_layer3 = {
        "state": "online",
        "printer": {
            "gcode_state": "RUNNING",
            "current_print": "robot.3mf",
            "progress": 12,
            "layer_num": 3,
            "total_layers": 100,
            "temperatures": {"nozzle": 220, "bed": 60},
        },
    }
    # Daytime (14:00) -> blocked by time_window
    day_dt = dt.datetime(2026, 12, 17, 14, 0, tzinfo=dt.timezone(dt.timedelta(hours=8)))
    assert automations.evaluate_once(dev=dev_layer3, now_dt=day_dt) == []

    # Nighttime (23:30) -> triggers async delayed execution!
    night_dt = dt.datetime(2026, 12, 17, 23, 30, tzinfo=dt.timezone(dt.timedelta(hours=8)))
    fired = automations.evaluate_once(dev=dev_layer3, now_dt=night_dt)
    assert len(fired) == 1
    assert fired[0]["async_delayed"] is True
    # Must NOT fire a second time for the same task
    assert automations.evaluate_once(dev=dev_layer3, now_dt=night_dt) == []

    # Wait briefly for 1s delayed worker thread to finish
    for _ in range(30):
        if ("bed", 0) in events:
            break
        pytime.sleep(0.1)
    assert ("light", False) in events
    assert ("bed", 0) in events

    # 2. bed_cooled trigger fires once after FINISH when bed drops <= 35°C
    automations.save_rule(
        name="热床冷却提醒",
        enabled=True,
        trigger={"type": "bed_cooled", "max_bed_temp": 35},
        actions=[{"type": "set_nozzle_temp", "temp": 0}],
        cooldown_seconds=0,
    )
    dev_finish_hot = {
        "state": "online",
        "printer": {"gcode_state": "FINISH", "current_print": "robot.3mf", "temperatures": {"nozzle": 80, "bed": 55}},
    }
    automations.evaluate_once(dev=dev_finish_hot, now_dt=night_dt)
    assert ("nozzle", 0) not in events

    dev_finish_cool = {
        "state": "online",
        "printer": {"gcode_state": "FINISH", "current_print": "robot.3mf", "temperatures": {"nozzle": 30, "bed": 34}},
    }
    cooled = automations.evaluate_once(dev=dev_finish_cool, now_dt=night_dt)
    assert len(cooled) == 1
    assert ("nozzle", 0) in events


def test_sd_storage_total_capacity_and_config(client):
    from printlab import lan_history

    gib = 1024 ** 3
    files = [
        {"folder": "/ipcam", "name": "a.mp4", "size": int(10 * gib)},
        {"folder": "/cache", "name": "b.3mf", "size": int(6 * gib)},
    ]
    bd = lan_history._build_sd_breakdown_from_files(files, ip="192.168.10.152")
    assert bd["capacity_gb"] == 32
    assert bd["capacity_source"] == "auto_estimated"
    assert bd["used_percent"] == 50.0
    assert bd["free_bytes"] == int(16 * gib)

    # Configure explicit 64 GB SD card
    lan_history.set_sd_capacity_gb(64)
    bd2 = lan_history._build_sd_breakdown_from_files(files, ip="192.168.10.152")
    assert bd2["capacity_gb"] == 64
    assert bd2["capacity_source"] == "configured"
    assert bd2["used_percent"] == 25.0
    assert bd2["free_bytes"] == int(48 * gib)
    ipcam_cat = next(c for c in bd2["categories"] if c["key"] == "ipcam")
    assert ipcam_cat["capacity_percent"] == round(10 / 64 * 100, 1)


