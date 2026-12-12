"""Tests for Phase 2 WeChat bidirectional AI bridge, auth, date-based SD cleanup, and image-to-3D staging."""
from __future__ import annotations

import base64
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from printlab import ai, core, lan_camera, lan_history, lan_printer, prepared_api, role_tools, wechat_bridge
from printlab.api import app


def _make_png_b64(color=(40, 80, 224)) -> str:
    buf = BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _make_jpeg_bytes(color=(120, 140, 160)) -> bytes:
    buf = BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "ROOT", tmp_path)
    prepared_api._sessions.clear()
    return TestClient(app, base_url="http://127.0.0.1:8018")


def _csrf_headers(client):
    token = client.get("/api/prepared/session").json()["csrf_token"]
    return {"Origin": "http://127.0.0.1:8018", "X-PrintLab-CSRF": token}


def test_wechat_bridge_auth_and_quick_actions(client, tmp_path, monkeypatch):
    # Configure allowed UMO via Web Studio API (CSRF protected)
    h = _csrf_headers(client)
    umo = "weixin_personal_pjnf:FriendMessage:testuser@im.wechat"
    up = client.put(
        "/api/wechat/config",
        headers=h,
        json={"enabled": True, "allowed_umos": [umo], "default_role": "sarah"},
    )
    assert up.status_code == 200
    assert up.json()["config"]["allowed_umos"] == [umo]

    raw_cfg = wechat_bridge.load_raw_config()
    tok = raw_cfg["bridge_token"]

    # Missing/wrong token or non-whitelisted UMO must be rejected (403)
    assert client.post("/api/wechat/chat", json={"umo": umo, "quick_action": "help"}).status_code == 403
    assert (
        client.post(
            "/api/wechat/chat",
            headers={"Authorization": "Bearer wrong-token"},
            json={"umo": umo, "quick_action": "help"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/wechat/chat",
            headers={"Authorization": f"Bearer {tok}"},
            json={"umo": "weixin_personal_pjnf:FriendMessage:stranger@im.wechat", "quick_action": "help"},
        ).status_code
        == 403
    )

    # Valid quick_action: help
    r_help = client.post(
        "/api/wechat/chat",
        headers={"Authorization": f"Bearer {tok}"},
        json={"umo": umo, "quick_action": "help"},
    )
    assert r_help.status_code == 200
    assert "/bambu" in r_help.json()["reply"]

    # Valid quick_action: status + camera snapshot
    monkeypatch.setattr(
        lan_printer,
        "device_status",
        lambda force=False: {
            "state": "online",
            "printer": {
                "model": "Bambu Lab P1S",
                "gcode_state": "IDLE",
                "temperatures": {"nozzle": 26.0, "bed": 24.5, "chamber": 25.0},
                "chamber_light": "off",
                "speed_level": 2,
                "ams": [{"id": 0, "tray": [{"id": 0, "exists": True, "tray_type": "PLA"}]}],
            },
        },
    )
    monkeypatch.setattr(lan_camera, "capture_snapshot", lambda: _make_jpeg_bytes())
    r_st = client.post(
        "/api/wechat/chat",
        headers={"Authorization": f"Bearer {tok}"},
        json={"umo": umo, "quick_action": "status"},
    )
    assert r_st.status_code == 200
    body = r_st.json()
    assert "Bambu Lab P1S" in body["reply"]
    assert len(body["images"]) == 1

    # Valid quick_action: light_on
    light_calls = []
    monkeypatch.setattr(lan_printer, "set_chamber_light", lambda on: (light_calls.append(on), {"accepted": True})[1])
    r_on = client.post(
        "/api/wechat/chat",
        headers={"Authorization": f"Bearer {tok}"},
        json={"umo": umo, "quick_action": "light_on"},
    )
    assert r_on.status_code == 200
    assert light_calls == [True]


def test_cleanup_history_before_date_and_wechat_confirm_cancel(client, tmp_path, monkeypatch):
    umo = "weixin_personal_pjnf:FriendMessage:owner@im.wechat"
    wechat_bridge.save_config(enabled=True, allowed_umos=[umo])
    tok = wechat_bridge.load_raw_config()["bridge_token"]
    auth = {"Authorization": f"Bearer {tok}"}

    fake_hist = {
        "items": [
            {
                "raw_filename": "old_part.3mf",
                "sd_folder": "/cache",
                "sibling_gcodes": ["old_part_plate_1.gcode"],
                "total_sd_bytes": 12_000_000,
                "created_at": "2026-10-15T10:00:00+00:00",
            },
            {
                "raw_filename": "recent_part.3mf",
                "sd_folder": "/cache",
                "sibling_gcodes": ["recent_part_plate_1.gcode"],
                "total_sd_bytes": 8_000_000,
                "created_at": "2026-12-05T10:00:00+00:00",
            },
        ],
        "timelapses": [
            {
                "name": "video_2026-09-20.avi",
                "raw_filename": "video_2026-09-20.avi",
                "sd_folder": "/timelapse",
                "thumb_filename": "video_2026-09-20.jpg",
                "size": 30_000_000,
                "created_at": "2026-09-20T08:00:00+00:00",
            }
        ],
    }
    monkeypatch.setattr(lan_history, "view", lambda force=False: fake_hist)

    # 1. Execute tool request_cleanup_history_before -> queues L3 action with 6-char confirm_code
    llm_res, ui_rec, pending = role_tools.execute_tool_call(
        "sarah",
        "request_cleanup_history_before",
        {"before_date": "2026-11-01", "include_prints": True, "include_timelapses": True},
    )
    assert llm_res["ok"] is True
    assert llm_res["queued_for_confirmation"] is True
    assert llm_res["print_count"] == 1
    assert llm_res["timelapse_count"] == 1
    code = pending["confirm_code"]
    assert len(code) == 6

    # 2. Confirm via WeChat message `确认 <CODE>` -> actually invokes lan_history.delete_sd_items
    deleted_batches = []
    monkeypatch.setattr(
        lan_history,
        "delete_sd_items",
        lambda items: (deleted_batches.append(items), {"deleted_count": len(items), "failed_count": 0, "freed_bytes": 42_000_000})[1],
    )
    r_conf = client.post("/api/wechat/chat", headers=auth, json={"umo": umo, "text": f"确认 {code}"})
    assert r_conf.status_code == 200
    assert "已确认执行" in r_conf.json()["reply"]
    assert len(deleted_batches) == 1
    assert {x["filename"] for x in deleted_batches[0]} == {"old_part.3mf", "video_2026-09-20.avi"}

    # 3. Physical print start MUST remain blocked from WeChat confirmation!
    act_print = role_tools._create_pending_action(
        role="sarah",
        tool="request_start_print",
        title="启动实体打印",
        summary="test",
        details=[],
        payload={"project_id": "P001", "job_id": "J1"},
        requires_bed_clear=True,
    )
    r_block = client.post("/api/wechat/chat", headers=auth, json={"umo": umo, "text": f"确认 {act_print['confirm_code']}"})
    assert r_block.status_code == 200
    assert "仅支持在网页工作台" in r_block.json()["reply"]

    # 4. Cancel via WeChat `取消 <CODE>` works cleanly
    r_can = client.post("/api/wechat/chat", headers=auth, json={"umo": umo, "text": f"取消 {act_print['confirm_code']}"})
    assert r_can.status_code == 200
    assert "已取消操作" in r_can.json()["reply"]


def test_wechat_image_staging_and_create_project_attach(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "ROOT", tmp_path)
    staged = wechat_bridge.stage_uploaded_image("cup.png", _make_png_b64())
    assert staged["staged_id"].startswith("wx-")
    assert wechat_bridge.resolve_staged_image(staged["staged_id"]).is_file()

    # create_project tool with staged_image_id automatically imports the reference image into Design/References/
    llm_res, ui_rec, _ = role_tools.execute_tool_call(
        "sarah",
        "create_project",
        {"name": "微信发图测试杯", "kind": "functional", "brief": "高 90mm", "staged_image_id": staged["staged_id"]},
    )
    assert llm_res["ok"] is True
    assert llm_res["reference_path"].startswith("Design/References/")
    pid = llm_res["project"]["id"]
    assert (core.project_path(pid) / llm_res["reference_path"]).is_file()


def test_fast_natural_language_multi_action_router(client, tmp_path, monkeypatch):
    """A single natural-language /bambu message can be fast-routed into multiple tools + photo return."""
    umo = "weixin_personal_pjnf:FriendMessage:fast@im.wechat"
    wechat_bridge.save_config(enabled=True, allowed_umos=[umo], fast_model="gpt-4.1-mini")
    tok = wechat_bridge.load_raw_config()["bridge_token"]
    auth = {"Authorization": f"Bearer {tok}"}

    monkeypatch.setattr(
        wechat_bridge,
        "_plan_fast_intent",
        lambda text, fast_model: {
            "route": "actions",
            "actions": [
                {"tool": "set_chamber_light", "args": {"on": False}},
                {"tool": "capture_camera_snapshot", "args": {"caption": "P1S 实时内部照片"}},
            ],
        },
    )
    light_calls = []
    monkeypatch.setattr(lan_printer, "set_chamber_light", lambda on: (light_calls.append(on), {"accepted": True})[1])
    monkeypatch.setattr(lan_camera, "capture_snapshot", lambda: _make_jpeg_bytes())

    r = client.post(
        "/api/wechat/chat",
        headers=auth,
        json={"umo": umo, "text": "把打印机的灯关了，再看一下打印机现在的照片"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["fast_routed"] is True
    assert light_calls == [False]
    assert [t["tool"] for t in body["tool_executions"]] == ["set_chamber_light", "capture_camera_snapshot"]
    assert len(body["images"]) == 1
    assert "关闭" in body["reply"] or "关" in body["reply"]

