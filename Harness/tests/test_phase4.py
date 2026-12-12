"""Unit & API tests for Phase 4: SD storage breakdown, Skip Objects, and Print Cost Ledger."""
from __future__ import annotations

import datetime as dt
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from printlab import api, core, cost_ledger, lan_history, lan_printer


def _make_sliced_3mf_bytes() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "Metadata/slice_info.config",
            """<?xml version="1.0" encoding="UTF-8"?>
<config>
  <plate>
    <metadata key="index" value="1"/>
    <metadata key="prediction" value="5400"/>
    <metadata key="weight" value="68.5"/>
    <object identify_id="101" name="Bracket_Left" skipped="false"/>
    <object identify_id="102" name="Bracket_Right" skipped="false"/>
  </plate>
</config>""",
        )
        zf.writestr(
            "Metadata/plate_1.json",
            json.dumps(
                {
                    "bbox_objects": [
                        {"id": 101, "name": "Bracket_Left", "bbox": [20.0, 30.0, 90.0, 100.0]},
                        {"id": 102, "name": "Bracket_Right", "bbox": [140.0, 120.0, 220.0, 210.0]},
                    ]
                }
            ),
        )
        zf.writestr("Metadata/plate_1.png", b"\x89PNG\r\n\x1a\nfake-png-bytes")
    return buf.getvalue()


def _csrf_headers(client: TestClient) -> dict[str, str]:
    sess = client.get("/api/prepared/session", headers={"Origin": "http://127.0.0.1:8018"})
    assert sess.status_code == 200
    tok = sess.json()["csrf_token"]
    return {"Origin": "http://127.0.0.1:8018", "X-PrintLab-CSRF": tok}


def test_sd_storage_breakdown_categorization_and_cleanup_candidates():
    now = dt.datetime(2026, 12, 11, 12, 0, tzinfo=dt.timezone.utc)
    old_40d = (now - dt.timedelta(days=40)).isoformat()
    old_10d = (now - dt.timedelta(days=10)).isoformat()
    recent_1d = (now - dt.timedelta(days=1)).isoformat()

    files = [
        {"folder": "/cache", "name": "hat.3mf", "size": 40_000_000, "timestamp": recent_1d},
        {"folder": "/cache", "name": "old_part.gcode", "size": 10_000_000, "timestamp": old_40d},
        {"folder": "/timelapse", "name": "video_2026-10-01_10-00-00.avi", "size": 30_000_000, "timestamp": old_40d},
        {"folder": "/ipcam/2026-12-01", "name": "clip.mp4", "size": 15_000_000, "timestamp": old_10d},
        {"folder": "/cache", "name": "temp.log", "size": 5_000_000, "timestamp": recent_1d},
    ]
    res = lan_history._build_sd_breakdown_from_files(files, ip="192.168.10.152", now_utc=now)
    assert res["total_used_bytes"] == 100_000_000
    assert res["total_files"] == 5
    by_key = {c["key"]: c for c in res["categories"]}
    assert by_key["models"]["bytes"] == 50_000_000
    assert by_key["models"]["percent"] == 50.0
    assert by_key["timelapse"]["bytes"] == 30_000_000
    assert by_key["ipcam"]["bytes"] == 15_000_000
    assert by_key["cache_misc"]["bytes"] == 5_000_000
    assert res["cleanup_candidates"]["models_30d"]["count"] == 1
    assert res["cleanup_candidates"]["timelapse_30d"]["count"] == 1
    assert res["cleanup_candidates"]["ipcam_7d"]["count"] == 1
    assert res["largest_files"][0]["name"] == "hat.3mf"
    assert res["print_authorized"] is False


def test_parse_3mf_plate_objects_extracts_ids_bboxes_and_png():
    parsed = lan_history.parse_3mf_plate_objects(_make_sliced_3mf_bytes(), plate_num=1)
    assert parsed["has_plate_preview"] is True
    assert parsed["plate_png"].startswith(b"\x89PNG")
    assert len(parsed["objects"]) == 2
    ids = [o["id"] for o in parsed["objects"]]
    assert ids == [101, 102]
    assert parsed["objects"][0]["name"] == "Bracket_Left"
    assert parsed["objects"][0]["bbox_pct"] is not None
    assert 0 <= parsed["objects"][0]["bbox_pct"]["left"] <= 100


def test_skip_objects_merges_cumulative_ids_and_guards_idle(monkeypatch):
    published: list[dict] = []

    monkeypatch.setattr(
        lan_printer,
        "device_status",
        lambda force=False: {
            "state": "online",
            "printer": {"gcode_state": "IDLE", "skipped_objects": []},
        },
    )
    with pytest.raises(core.WorkflowError, match="当前没有正在执行的打印任务"):
        lan_printer.skip_objects([101])

    # Now simulate active RUNNING print with existing skipped object 101
    monkeypatch.setattr(
        lan_printer,
        "device_status",
        lambda force=False: {
            "state": "online",
            "printer": {
                "gcode_state": "RUNNING",
                "current_print": "MultiPart.3mf",
                "skipped_objects": [101],
            },
        },
    )

    def _fake_publish(payload_obj, **kwargs):
        published.append(payload_obj)
        return {"accepted": True, "printer_ip": "192.168.10.152", "serial": "01P00", "sent_at": core.now(), "print_authorized": False}

    monkeypatch.setattr(lan_printer, "_publish_mqtt_command", _fake_publish)
    monkeypatch.setattr(lan_printer, "_patch_cached_printer", lambda **kw: None)

    res = lan_printer.skip_objects([102, 101])
    assert res["ok"] is True
    assert res["skipped_ids"] == [101, 102]
    assert res["newly_skipped_ids"] == [102]
    assert res["print_authorized"] is False
    assert published[0]["print"]["command"] == "skip_objects"
    assert published[0]["print"]["obj_list"] == [101, 102]


def test_skip_objects_api_requires_confirmation_and_csrf(monkeypatch):
    client = TestClient(api.app, base_url="http://127.0.0.1:8018")
    headers = _csrf_headers(client)

    # Rejects confirmed=False
    r = client.post("/api/device/lan/skip-objects", json={"object_ids": [101], "confirmed": False}, headers=headers)
    assert r.status_code == 400

    # Rejects missing CSRF
    r2 = client.post("/api/device/lan/skip-objects", json={"object_ids": [101], "confirmed": True})
    assert r2.status_code == 403


def test_cost_ledger_rates_manual_override_and_csv(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "ROOT", tmp_path)
    (tmp_path / "Library/Ledger").mkdir(parents=True, exist_ok=True)
    (tmp_path / "Runtime/history").mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(cost_ledger, "_collect_sd_history_items", lambda: [
        {
            "id": "sd-abc123",
            "name": "TPU_Hat",
            "raw_filename": "TPU_Hat.3mf",
            "source": "p1s_sdcard",
            "source_label": "P1S SD 卡",
            "project_id": None,
            "date": "2026-12-10T10:00:00+00:00",
            "status": "completed",
            "default_tag": "personal",
            "material": None,
            "weight_g": 100.0,
            "duration_seconds": 7200,
        }
    ])
    monkeypatch.setattr(cost_ledger, "_collect_local_project_jobs", lambda: [])

    # 1. Check automatic material inference (TPU -> 110 CNY/kg) + electricity (2h * 0.11kW * 0.60 = 0.13)
    ov = cost_ledger.overview()
    assert ov["summary"]["record_count"] == 1
    rec = ov["records"][0]
    assert rec["material"] == "TPU"
    assert rec["material_cost"] == 11.0
    assert rec["electricity_cost"] == 0.13
    assert rec["total_cost"] == 11.13

    # 2. Update rates and verify recalculation
    ov2 = cost_ledger.update_rates(electricity_per_kwh=1.0, printer_watts=200.0, material_prices_per_kg={"TPU": 120.0})
    rec2 = ov2["records"][0]
    assert rec2["material_cost"] == 12.0
    assert rec2["electricity_cost"] == 0.4
    assert rec2["total_cost"] == 12.4

    # 3. Override tag to client + quote
    ov3 = cost_ledger.update_record_override("sd-abc123", {"tag": "client", "client_quote": 30.0, "note": "朋友代打"})
    assert ov3["summary"]["client_revenue"] == 30.0
    assert ov3["summary"]["client_profit"] == 17.6

    # 4. Add & delete manual entry via API + export CSV
    client = TestClient(api.app, base_url="http://127.0.0.1:8018")
    headers = _csrf_headers(client)
    add_res = client.post(
        "/api/ledger/manual",
        json={"name": "测试卡扣", "material": "PLA", "weight_g": 50, "duration_minutes": 60, "tag": "failed"},
        headers=headers,
    )
    assert add_res.status_code == 200
    eid = add_res.json()["entry"]["id"]
    assert add_res.json()["overview"]["summary"]["failed_count"] == 1

    csv_res = client.get("/api/ledger/export.csv")
    assert csv_res.status_code == 200
    assert csv_res.content.startswith(b"\xef\xbb\xbf")
    text = csv_res.content.decode("utf-8-sig")
    assert "TPU_Hat" in text
    assert "测试卡扣" in text

    del_res = client.delete(f"/api/ledger/manual/{eid}", headers=headers)
    assert del_res.status_code == 200
    assert del_res.json()["overview"]["summary"]["record_count"] == 1


def test_parse_gcode_header_cost_meta():
    sample = """; HEADER_BLOCK_START
; total filament weight [g] : 42.35, 12.10
; filament: 1, 2
; model printing time: 1h 15m 20s; total estimated time: 1h 22m 30s
; filament_type = PETG;PLA
; HEADER_BLOCK_END
"""
    meta = cost_ledger.parse_gcode_header_cost_meta(sample)
    assert meta["weight_grams"] == 54.45
    assert meta["duration_seconds"] == 3600 + 22 * 60 + 30
    assert meta["filament_type"] == "PETG"
