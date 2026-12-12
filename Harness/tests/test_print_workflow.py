"""Tests for web slicing options, MQTT command builder, and confirmed start-print safety guards."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest import mock

import pytest
from fastapi.testclient import TestClient

from printlab import api, core, lan_printer, print_workflow


def test_build_project_file_command_p1s_sdcard_and_ams():
    cmd = lan_printer.build_project_file_command(
        remote_filename="P001_v002_J123.gcode.3mf",
        plate=1,
        use_ams=True,
        ams_mapping=[1],
        bed_leveling=True,
        timelapse=False,
        sequence_id="42",
    )
    p = cmd["print"]
    assert p["command"] == "project_file"
    assert p["url"] == "file:///sdcard/P001_v002_J123.gcode.3mf"
    assert p["param"] == "Metadata/plate_1.gcode"
    assert p["use_ams"] is True
    assert p["ams_mapping"] == [1]
    assert p["flow_cali"] is False
    assert p["layer_inspect"] is False

    # External spool mode allows empty ams_mapping
    ext = lan_printer.build_project_file_command(
        remote_filename="P001_v002_J123.gcode.3mf",
        use_ams=False,
    )
    assert ext["print"]["use_ams"] is False
    assert ext["print"]["ams_mapping"] == []

    # AMS mode rejects missing ams_mapping to prevent silent P1S hang
    with pytest.raises(core.WorkflowError):
        lan_printer.build_project_file_command(
            remote_filename="P001_v002_J123.gcode.3mf",
            use_ams=True,
            ams_mapping=[],
        )


def test_start_print_safety_guards_and_success(tmp_path, monkeypatch):
    # Prepare isolated workspace root with one project + sliced job
    proj = tmp_path / "Project/P999-test"
    job_dir = proj / "Print/J20261211-000001-abcdef"
    job_dir.mkdir(parents=True)
    (tmp_path / "Runtime/locks").mkdir(parents=True)
    artifact = job_dir / "sliced.gcode.3mf"
    artifact.write_bytes(b"fake-3mf-bytes")
    sha = hashlib.sha256(artifact.read_bytes()).hexdigest()

    (proj / "project.json").write_text(
        json.dumps({"id": "P999", "name": "test", "status": "sliced", "current_revision": "v001"}),
        encoding="utf-8",
    )
    (job_dir / "job.json").write_text(
        json.dumps(
            {
                "id": "J20261211-000001-abcdef",
                "name": "test.gcode.3mf",
                "project_id": "P999",
                "revision": "v001",
                "plate": 1,
                "artifact": "sliced.gcode.3mf",
                "artifact_sha256": sha,
                "state": "awaiting_approval",
                "filaments": [{"id": 1, "type": "PLA", "used_g": 12.5}],
                "sd_upload": None,
                "print_authorized": False,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(core, "ROOT", tmp_path)

    online_idle = {
        "state": "online",
        "lan_ip": "192.168.10.152",
        "printer": {"model": "Bambu Lab P1S", "gcode_state": "IDLE"},
        "material_slots": {
            "modules": [
                {
                    "name": "AMS A",
                    "slots": [
                        {"slot_number": 1, "state": "empty"},
                        {"slot_number": 2, "state": "loaded", "material": "PLA"},
                        {"slot_number": 3, "state": "empty"},
                        {"slot_number": 4, "state": "loaded", "material": "PLA"},
                    ],
                }
            ]
        },
    }

    # 1. Rejects when confirm_bed_clear is False
    with pytest.raises(core.WorkflowError, match="清理"):
        print_workflow.start_print_job(
            "P999",
            "J20261211-000001-abcdef",
            confirm_bed_clear=False,
            confirm_printer_model="Bambu Lab P1S",
            confirm_job_sha256=sha,
            use_ams=True,
            ams_slot=1,
        )

    # 2. Rejects when printer is busy
    busy_state = {**online_idle, "printer": {"model": "Bambu Lab P1S", "gcode_state": "RUNNING"}}
    with mock.patch.object(lan_printer, "device_status", return_value=busy_state):
        with pytest.raises(core.WorkflowError, match="RUNNING"):
            print_workflow.start_print_job(
                "P999",
                "J20261211-000001-abcdef",
                confirm_bed_clear=True,
                confirm_printer_model="Bambu Lab P1S",
                confirm_job_sha256=sha,
                use_ams=True,
                ams_slot=1,
            )

    # 3. Rejects out-of-range AMS slot (prevents P1S silent hang)
    with mock.patch.object(lan_printer, "device_status", return_value=online_idle):
        with pytest.raises(core.WorkflowError, match="超出已连接硬件范围"):
            print_workflow.start_print_job(
                "P999",
                "J20261211-000001-abcdef",
                confirm_bed_clear=True,
                confirm_printer_model="Bambu Lab P1S",
                confirm_job_sha256=sha,
                use_ams=True,
                ams_slot=4,
            )

    # 4. Rejects empty AMS tray
    with mock.patch.object(lan_printer, "device_status", return_value=online_idle):
        with pytest.raises(core.WorkflowError, match="未装料"):
            print_workflow.start_print_job(
                "P999",
                "J20261211-000001-abcdef",
                confirm_bed_clear=True,
                confirm_printer_model="Bambu Lab P1S",
                confirm_job_sha256=sha,
                use_ams=True,
                ams_slot=0,
            )

    # 5. Succeeds with auto FTPS upload + MQTT start print when confirmed
    fake_sd = {
        "job": json.loads((job_dir / "job.json").read_text(encoding="utf-8")),
        "sd_upload": {
            "uploaded": True,
            "started": False,
            "printer_ip": "192.168.10.152",
            "remote_filename": "P999_v001_J20261211-000001-abcdef.gcode.3mf",
            "artifact_sha256": sha,
        },
        "print_authorized": False,
    }
    fake_dispatch = {
        "dispatched": True,
        "printer_ip": "192.168.10.152",
        "serial": "01P00C4A3100382",
        "sequence_id": "1001",
        "command_url": "file:///sdcard/P999_v001_J20261211-000001-abcdef.gcode.3mf",
        "param": "Metadata/plate_1.gcode",
        "use_ams": True,
        "ams_mapping": [1],
        "ack": {"result": "SUCCESS"},
        "observed_gcode_state": "PREPARE",
        "dispatched_at": "2026-12-11T07:15:00+00:00",
    }
    with (
        mock.patch.object(lan_printer, "device_status", return_value=online_idle),
        mock.patch.object(print_workflow, "upload_job_to_printer_sd", return_value=fake_sd) as mock_sd,
        mock.patch.object(lan_printer, "send_start_print", return_value=fake_dispatch) as mock_mqtt,
    ):
        res = print_workflow.start_print_job(
            "P999",
            "J20261211-000001-abcdef",
            confirm_bed_clear=True,
            confirm_printer_model="Bambu Lab P1S",
            confirm_job_sha256=sha,
            use_ams=True,
            ams_slot=1,
            bed_leveling=True,
            timelapse=False,
        )
        assert res["print_authorized"] is True
        assert res["job"]["state"] == "submitted"
        assert res["dispatch_receipt"]["ams_mapping"] == [1]
        mock_sd.assert_called_once()
        mock_mqtt.assert_called_once()
        assert json.loads((proj / "project.json").read_text(encoding="utf-8"))["status"] == "submitted"


def test_workflow_slicer_options_endpoint():
    client = TestClient(api.app)
    resp = client.get("/api/workflow/slicer/options")
    assert resp.status_code == 200
    body = resp.json()
    assert "available" in body
    assert "bed_types" in body
    assert "support_modes" in body


def test_custom_filament_sync_and_spool_enrichment(tmp_path, monkeypatch):
    from printlab import filament_library, web_slicer

    (tmp_path / "Runtime/locks").mkdir(parents=True)
    (tmp_path / "Library/Materials").mkdir(parents=True)
    monkeypatch.setattr(core, "ROOT", tmp_path)
    web_slicer._PRESET_CACHE.clear()

    # Seed an auto-added AMS spool with tray_info_idx matching user's custom preset
    spools_doc = {
        "schema_version": 1,
        "updated_at": "2026-12-11T00:00:00+00:00",
        "boxes": [],
        "spools": [
            {
                "id": "SP001",
                "name": "PLA · 烈焰红",
                "brand": "第三方 / 未标注",
                "material": "PLA",
                "subtype": "",
                "color_hex": "#F72323",
                "color_name": "烈焰红",
                "tray_info_idx": "P751d07e",
                "origin": "ams_auto",
                "status": "active",
                "box_id": "box-ams-a",
            }
        ],
    }
    (tmp_path / "Library/Materials/spools-library.json").write_text(
        json.dumps(spools_doc, ensure_ascii=False), encoding="utf-8"
    )

    res = web_slicer.sync_custom_filaments(
        [
            {
                "filename": "base/JAYO PLA PLA+ @Bambu Lab P1S 0.4 nozzle.json",
                "content": {
                    "name": "JAYO PLA PLA+ @Bambu Lab P1S 0.4 nozzle",
                    "filament_id": "P751d07e",
                    "filament_type": ["PLA"],
                    "filament_vendor": ["JAYO"],
                    "nozzle_temperature": ["210"],
                    "textured_plate_temp": ["55"],
                },
            }
        ]
    )
    assert res["synced_count"] == 1
    assert res["enriched_spools"] == 1

    matched = web_slicer.find_filament_by_info_idx("P751d07e")
    assert matched is not None
    assert matched["vendor"] == "JAYO"
    assert matched["id"] == "JAYO PLA PLA+ @Bambu Lab P1S 0.4 nozzle"

    lib = json.loads((tmp_path / "Library/Materials/spools-library.json").read_text(encoding="utf-8"))
    sp = lib["spools"][0]
    assert sp["brand"] == "JAYO"
    assert sp["slicer_profile"] == "JAYO PLA PLA+ @Bambu Lab P1S 0.4 nozzle"
    assert "JAYO" in sp["name"]


def test_web_custom_filament_crud_and_gcode_preview(tmp_path, monkeypatch):
    import zipfile
    from printlab import web_slicer

    (tmp_path / "Runtime/locks").mkdir(parents=True)
    (tmp_path / "Library/Materials").mkdir(parents=True)
    monkeypatch.setattr(core, "ROOT", tmp_path)
    web_slicer._PRESET_CACHE.clear()

    # 1. Create custom filament via web API helper
    saved = web_slicer.save_custom_filament(
        name="eSUN PLA+ Test",
        vendor="eSUN",
        material="PLA",
        inherits="Generic PLA",
        nozzle_temp=215,
        bed_temp=55,
        flow_ratio=0.98,
        max_volumetric_speed=20.0,
    )
    assert saved["preset"]["vendor"] == "eSUN"
    assert saved["preset"]["nozzle_temp"] == "215"
    assert saved["preset"]["filament_id"].startswith("P")

    # 2. Delete creates tombstone that blocks stale desktop re-upload
    deleted = web_slicer.delete_custom_filament("eSUN PLA+ Test")
    assert deleted["deleted_id"] == "eSUN PLA+ Test"
    sync_stale = web_slicer.sync_custom_filaments(
        [{"filename": deleted["deleted_rel_path"], "content": {"name": "eSUN PLA+ Test"}, "mtime_ms": 1000}]
    )
    assert sync_stale["synced_count"] == 0
    assert deleted["deleted_rel_path"] in sync_stale["kept_newer_on_server"]

    # 3. Parse G-code preview from synthetic .gcode.3mf
    zpath = tmp_path / "sample.gcode.3mf"
    gcode = "\n".join(
        [
            "M83",
            "; CHANGE_LAYER",
            "; Z_HEIGHT: 0.2",
            "; FEATURE: Outer wall",
            "G1 X100 Y100 F3000",
            "G1 X120 Y100 E1.2",
            "G1 X120 Y120 E1.2",
            "; FEATURE: Support",
            "G1 X130 Y130 F3000",
            "G1 X135 Y135 E0.4",
            "; CHANGE_LAYER",
            "; Z_HEIGHT: 0.4",
            "; FEATURE: Sparse infill",
            "G1 X105 Y105 F3000",
            "G1 X115 Y115 E0.8",
        ]
    )
    with zipfile.ZipFile(zpath, "w") as z:
        z.writestr("Metadata/plate_1.gcode", gcode)
    preview = web_slicer.parse_gcode_preview(zpath, plate=1)
    assert preview["total_layers"] == 2
    assert preview["segment_count"] == 4
    assert preview["bounds_mm"]["min"] == [100.0, 100.0, 0.2]
    assert preview["bounds_mm"]["max"] == [135.0, 135.0, 0.4]


def test_export_model_3mf_stdlib(tmp_path, monkeypatch):
    import struct, zipfile

    proj = tmp_path / "Project/P888-box"
    exp = proj / "Exports/v001"
    exp.mkdir(parents=True)
    (proj / "project.json").write_text(
        json.dumps({"id": "P888", "name": "小收纳盒", "status": "validated", "current_revision": "v001"}),
        encoding="utf-8",
    )
    # Write a minimal valid binary STL (1 triangle)
    stl_bytes = b"\x00" * 80 + struct.pack("<I", 1) + struct.pack("<12fH", 0, 0, 1, 0, 0, 0, 10, 0, 0, 0, 10, 0, 0)
    (exp / "model.stl").write_bytes(stl_bytes)
    monkeypatch.setattr(core, "ROOT", tmp_path)

    out_path, fname = print_workflow.export_model_3mf("P888", revision="v001")
    assert fname.endswith(".3mf")
    assert out_path.is_file()
    with zipfile.ZipFile(out_path) as z:
        names = set(z.namelist())
        assert {"[Content_Types].xml", "_rels/.rels", "3D/3dmodel.model"} <= names
        xml_text = z.read("3D/3dmodel.model").decode("utf-8")
        assert 'unit="millimeter"' in xml_text
        assert "<triangle " in xml_text


def test_lan_camera_auth_packet():
    from printlab import lan_camera

    pkt = lan_camera.build_auth_packet("12345678")
    assert len(pkt) == 80
    assert pkt[:4] == b"\x40\x00\x00\x00"
    assert pkt[4:8] == b"\x00\x30\x00\x00"
    assert pkt[16:20] == b"bblp"
    assert pkt[48:56] == b"12345678"


def test_print_guard_config_masking_and_streak_trigger(tmp_path, monkeypatch):
    from printlab import lan_camera, print_guard

    (tmp_path / "Runtime/locks").mkdir(parents=True)
    (tmp_path / "Runtime/private").mkdir(parents=True)
    monkeypatch.setattr(core, "ROOT", tmp_path)
    print_guard._runtime_state.update(
        consecutive_failures=0, last_check_monotonic=0.0, last_alert_monotonic=0.0, last_error=None
    )

    saved = print_guard.save_config(
        enabled=True,
        interval_seconds=120,
        consecutive_threshold=2,
        min_confidence=0.7,
        auto_pause_p1s=True,
        astrbot_enabled=True,
        astrbot_url="http://192.168.10.1:6185",
        astrbot_api_key="abk_super_secret_token_9999",
        astrbot_umo="aiocqhttp:GroupMessage:123456",
    )
    cfg = saved["config"]
    assert cfg["enabled"] is True
    assert cfg["astrbot_api_key_configured"] is True
    assert "super_secret" not in (cfg["astrbot_api_key_masked"] or "")
    assert "astrbot_api_key" not in cfg

    running_dev = {
        "state": "online",
        "printer": {"model": "Bambu Lab P1S", "gcode_state": "RUNNING", "progress": 35, "layer_num": 50, "total_layers": 140},
    }
    fail_verdict = {
        "verdict": "failure",
        "confidence": 0.92,
        "defect_type": "spaghetti",
        "defect_label": "炒面 / 空中拉丝",
        "summary": "检测到明显炒面",
        "detail": "热床中央出现大量凌乱挤出细丝",
        "vision_model": "gpt-4.1",
    }

    with (
        mock.patch.object(lan_printer, "device_status", return_value=running_dev),
        mock.patch.object(lan_camera, "capture_snapshot", return_value=b"\xff\xd8fakejpg\xff\xd9"),
        mock.patch.object(print_guard, "analyze_frame_with_vision", return_value=fail_verdict),
        mock.patch.object(print_guard, "push_to_astrbot", return_value={"sent": True, "attached_image": True}) as mock_push,
        mock.patch.object(lan_printer, "send_pause_print", return_value={"paused": True}) as mock_pause,
    ):
        # 1st failure: streak=1 (<2), must NOT alert or pause yet
        r1 = print_guard.run_check(manual=False)
        assert r1["check"]["streak"] == 1
        assert r1["check"]["alert"] is None
        assert r1["check"]["paused"] is None
        mock_push.assert_not_called()
        mock_pause.assert_not_called()

        # 2nd consecutive failure: streak=2 (>=2), triggers pause + AstrBot alert
        r2 = print_guard.run_check(manual=False)
        assert r2["check"]["streak"] == 2
        assert r2["check"]["alert"]["sent"] is True
        assert r2["check"]["paused"]["paused"] is True
        mock_push.assert_called_once()
        mock_pause.assert_called_once()


def test_lan_history_parsers_and_safety():
    import datetime as dt
    from printlab import lan_history

    now = dt.datetime(2026, 12, 11, 8, 0, tzinfo=dt.timezone.utc)

    # Year-format FTPS LIST line with Chinese filename & spaces
    row_year = lan_history._parse_list_line(
        "-rw-rw-rw- 1 root root 1842304 Dec 28  2024 桌面笔筒 收纳_plate_2.gcode.3mf",
        now_utc=now,
    )
    assert row_year is not None
    assert row_year["name"] == "桌面笔筒 收纳_plate_2.gcode.3mf"
    assert row_year["size"] == 1842304
    assert row_year["timestamp"].startswith("2024-12-28T")

    # HH:MM-format FTPS LIST line (current year)
    row_hm = lan_history._parse_list_line(
        "-rw-rw-rw- 1 root root 512000 Dec 10 14:35 P001_v001.3mf",
        now_utc=now,
    )
    assert row_hm is not None
    assert row_hm["timestamp"] == "2026-12-10T14:35:00+00:00"

    # Directories must be ignored
    assert lan_history._parse_list_line("drwxrwxrwx 1 root root 0 Dec 10 14:35 thumbnail", now_utc=now) is None

    # Filename cleaning & plate number extraction
    assert lan_history._clean_print_name("桌面笔筒 收纳_plate_2.gcode.3mf") == ("桌面笔筒 收纳", 2)
    assert lan_history._clean_print_name("benchy_plate_1.gcode") == ("benchy", 1)
    assert lan_history._clean_print_name("256mm.3mf") == ("256mm", None)

    # Timelapse timestamp extraction
    assert lan_history._parse_timelapse_stamp("video_2026-11-03_09-42-15.avi") == "2026-11-03T09:42:15+00:00"

    # Path traversal blocked
    with pytest.raises(core.WorkflowError):
        lan_history._safe_sd_filename("../secret.json")
    with pytest.raises(core.WorkflowError):
        lan_history._safe_sd_filename("sub/file.3mf")

    # Streaming PNG extraction from a truncated ZIP prefix (no EOCD needed)
    import io, zipfile

    fake_png = b"\x89PNG\r\n\x1a\n" + b"bodydata" + b"IEND\xaeB\x60\x82"
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_STORED) as z:
        z.writestr("Metadata/plate_1.png", fake_png)
        z.writestr("Metadata/plate_1.gcode", b"G1 X0 Y0\n" * 5000)
    # Truncate right after the PNG (simulating early stop on a 35MB 3MF)
    prefix = zbuf.getvalue()[: len(fake_png) + 128]
    assert lan_history._extract_png_from_zip_prefix(prefix) == fake_png


def test_lan_printer_telemetry_and_control_guards():
    norm = lan_printer._normalize_mqtt_print(
        {
            "gcode_state": "FINISH",
            "nozzle_temper": 20.5,
            "nozzle_target_temper": 0,
            "bed_temper": 18.0,
            "bed_target_temper": 0,
            "chamber_temper": 24,
            "cooling_fan_speed": "15",
            "big_fan1_speed": "8",
            "big_fan2_speed": "0",
            "heatbreak_fan_speed": "15",
            "spd_lvl": 2,
            "spd_mag": 100,
            "wifi_signal": "-49dBm",
            "lights_report": [{"node": "chamber_light", "mode": "on"}],
        },
        {"model": "Bambu Lab P1S", "ip": "192.168.10.152"},
        1000.0,
    )
    assert norm["chamber_light"] == "on"
    assert norm["speed_level"] == 2
    assert norm["speed_magnitude"] == 100
    assert norm["wifi_signal"] == "-49dBm"
    assert norm["fans"]["part_cooling"] == 100
    assert norm["fans"]["aux"] == 53
    assert norm["fans"]["chamber"] == 0

    # Idle printer must refuse resume / pause / stop
    idle_dev = {"state": "online", "printer": {"gcode_state": "IDLE"}}
    with mock.patch.object(lan_printer, "device_status", return_value=idle_dev):
        with pytest.raises(core.WorkflowError, match="暂停"):
            lan_printer.control_active_job("resume")
        with pytest.raises(core.WorkflowError, match="没有正在执行"):
            lan_printer.control_active_job("stop")


def test_lan_history_avi_mjpeg_frame_parser():
    import struct
    from printlab import lan_history

    f1 = b"\xff\xd8\xff\xe0" + b"FRAME1_ODD!" + b"\xff\xd9"  # odd length -> 1 pad byte in AVI
    f2 = b"\xff\xd8\xff\xe0" + b"FRAME2_EVEN!" + b"\xff\xd9"
    assert len(f1) % 2 == 1
    assert len(f2) % 2 == 0
    avi = (
        b"RIFF\x00\x00\x00\x00AVI LIST\x10\x00\x00\x00movi"
        + b"00db" + struct.pack("<I", len(f1)) + f1 + b"\x00"
        + b"00dc" + struct.pack("<I", len(f2)) + f2
        + b"idx1\x00\x00\x00\x00"
    )
    # Feed in tiny 7-byte chunks to verify incremental framing across chunk boundaries
    chunks = [avi[i : i + 7] for i in range(0, len(avi), 7)]
    frames = list(lan_history.iter_avi_jpeg_frames(chunks))
    assert frames == [f1, f2]




