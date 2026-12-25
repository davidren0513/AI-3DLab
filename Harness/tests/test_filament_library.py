import pytest
from fastapi.testclient import TestClient

from printlab import core, filament_library, lan_printer, prepared_api
from printlab.api import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "ROOT", tmp_path)
    prepared_api._sessions.clear()
    return TestClient(app, base_url="http://127.0.0.1:8018")


def csrf_headers(client):
    token = client.get("/api/prepared/session").json()["csrf_token"]
    return {"Origin": "http://127.0.0.1:8018", "X-PrintLab-CSRF": token}


def test_filament_library_ams_auto_sync_and_empty_spool_lifecycle(client, tmp_path):
    # Initial GET returns built-in boxes and empty spool list
    r0 = client.get("/api/materials/library")
    assert r0.status_code == 200
    assert r0.headers["cache-control"] == "no-store"
    assert r0.headers["x-frame-options"] == "DENY"
    data0 = r0.json()
    assert data0["print_authorized"] is False
    assert {b["id"] for b in data0["boxes"]} >= {"box-ams-a", "box-dry-a", "box-dry-b", "box-empty"}

    # Write without CSRF blocked
    assert client.post("/api/materials/library/spools", json={"material": "PLA", "color_hex": "#FFFFFF"}).status_code == 403

    # 1. Simulate AMS sync with 1 official RFID spool + 1 third-party spool (remain=-1)
    printer_1 = {
        "ams": [
            {
                "id": 0,
                "humidity": 4,
                "humidity_raw": 26,
                "temp": 22.3,
                "tray": [
                    {
                        "id": 0,
                        "exists": True,
                        "tray_type": "PLA",
                        "tray_sub_brands": "PLA Basic",
                        "tray_color": "22C55EFF",
                        "tray_uuid": "AABBCCDDEEFF00112233445566778899",
                        "tray_weight": 1000.0,
                        "remain": 75,
                        "nozzle_temp_min": 190,
                        "nozzle_temp_max": 230,
                    },
                    {
                        "id": 1,
                        "exists": True,
                        "tray_type": "PLA",
                        "tray_sub_brands": "",
                        "tray_color": "F72323FF",
                        "tray_uuid": "00000000000000000000000000000000",
                        "tray_info_idx": "P751d07e",
                        "remain": -1,
                        "nozzle_temp_min": 190,
                        "nozzle_temp_max": 240,
                    },
                ],
            }
        ]
    }
    res1 = filament_library.sync_from_device(printer_1)
    assert len(res1["sync"]["added"]) == 2
    lib1 = res1["library"]
    assert lib1["summary"]["total"] == 2
    assert lib1["summary"]["in_ams"] == 2
    ams_box = next(b for b in lib1["boxes"] if b["id"] == "box-ams-a")
    assert ams_box["humidity_raw"] == 26
    assert ams_box["temp_c"] == 22.3

    rfid_sp = next(s for s in lib1["spools"] if s["rfid_uuid"])
    third_sp = next(s for s in lib1["spools"] if not s["rfid_uuid"])
    assert rfid_sp["remaining_percent"] == 75
    assert rfid_sp["remaining_grams"] == 750.0
    assert rfid_sp["remaining_source"] == "ams_rfid"
    assert third_sp["remaining_percent"] is None
    assert third_sp["remaining_source"] == "unknown"

    # User weighs third-party spool at 420g
    h = csrf_headers(client)
    up = client.patch(
        f"/api/materials/library/spools/{third_sp['id']}",
        headers=h,
        json={"remaining_grams": 420, "brand": "三绿"},
    )
    assert up.status_code == 200
    assert up.json()["spool"]["remaining_grams"] == 420.0

    # 2. Next AMS sync: RFID spool drops to 0% -> preserved as empty_spool in box-empty (NOT deleted!)
    # Third-party spool remains at -1 -> user's 420g is NOT overwritten!
    printer_2 = {
        "ams": [
            {
                "id": 0,
                "humidity": 4,
                "humidity_raw": 25,
                "temp": 22.0,
                "tray": [
                    {**printer_1["ams"][0]["tray"][0], "remain": 0},
                    printer_1["ams"][0]["tray"][1],
                ],
            }
        ]
    }
    res2 = filament_library.sync_from_device(printer_2)
    assert rfid_sp["id"] in res2["sync"]["emptied"]
    lib2 = res2["library"]
    rfid_after = next(s for s in lib2["spools"] if s["id"] == rfid_sp["id"])
    third_after = next(s for s in lib2["spools"] if s["id"] == third_sp["id"])
    assert rfid_after["status"] == "empty_spool"
    assert rfid_after["box_id"] == "box-empty"
    assert third_after["remaining_grams"] == 420.0

    # 3. Deduct usage on third-party spool until 0 -> becomes empty_spool too (preserved!)
    u1 = client.post(
        f"/api/materials/library/spools/{third_sp['id']}/use",
        headers=h,
        json={"used_grams": 450, "note": "打印大摆件"},
    )
    assert u1.status_code == 200
    assert u1.json()["spool"]["status"] == "empty_spool"
    assert u1.json()["spool"]["remaining_grams"] == 0.0
    assert u1.json()["spool"]["box_id"] == "box-empty"

    # 4. User decides: refill one empty spool, delete the other empty spool
    rf = client.post(f"/api/materials/library/spools/{third_sp['id']}/refill", headers=h, json={"weight_g": 1000})
    assert rf.status_code == 200
    assert rf.json()["spool"]["status"] == "active"
    assert rf.json()["spool"]["remaining_percent"] == 100

    dl = client.delete(f"/api/materials/library/spools/{rfid_sp['id']}", headers=h)
    assert dl.status_code == 200
    assert dl.json()["library"]["summary"]["total"] == 1

    # 5. Custom storage box create + move spool + block non-empty delete + empty delete
    bx = client.post(
        "/api/materials/library/boxes",
        headers=h,
        json={"name": "米桶干燥箱 1 号", "kind": "drybox", "capacity": 4},
    )
    assert bx.status_code == 200
    new_box_id = bx.json()["box"]["id"]
    assert client.patch(
        f"/api/materials/library/spools/{third_sp['id']}",
        headers=h,
        json={"box_id": new_box_id},
    ).status_code == 200
    assert client.delete(f"/api/materials/library/boxes/{new_box_id}", headers=h).status_code == 400
    assert client.patch(
        f"/api/materials/library/spools/{third_sp['id']}",
        headers=h,
        json={"box_id": "box-dry-a"},
    ).status_code == 200
    assert client.delete(f"/api/materials/library/boxes/{new_box_id}", headers=h).status_code == 200


def test_unopened_stock_and_post_model_print_workflow(client, tmp_path):
    import base64, io, json, zipfile

    h = csrf_headers(client)

    # 1. Add unopened vacuum stock spool -> unseal into drybox A
    add = client.post(
        "/api/materials/library/spools",
        headers=h,
        json={
            "material": "PETG",
            "subtype": "HF",
            "brand": "Bambu Lab",
            "color_hex": "#38BDF8",
            "color_name": "天空蓝",
            "box_id": "box-unopened",
            "unopened": True,
            "nominal_weight_g": 1000,
        },
    )
    assert add.status_code == 200
    sp = add.json()["spool"]
    assert sp["status"] == "unopened"
    assert sp["box_id"] == "box-unopened"
    assert add.json()["library"]["summary"]["unopened"] == 1

    uns = client.post(
        f"/api/materials/library/spools/{sp['id']}/unseal",
        headers=h,
        json={"box_id": "box-dry-a"},
    )
    assert uns.status_code == 200
    assert uns.json()["spool"]["status"] == "active"
    assert uns.json()["spool"]["box_id"] == "box-dry-a"
    assert uns.json()["library"]["summary"]["unopened"] == 0

    # 2. Create project + upload valid sliced .gcode.3mf + physical review with filament deduction
    proj = core.new_project("测试摆件", kind="sculpture")
    pid = proj["id"]

    # Invalid 3mf (no plate_1.gcode) must be rejected
    bad_buf = io.BytesIO()
    with zipfile.ZipFile(bad_buf, "w") as z:
        z.writestr("3D/3dmodel.model", "<model/>")
    r_bad = client.post(
        f"/api/workflow/projects/{pid}/slice-upload",
        headers=h,
        json={"filename": "unsliced.3mf", "data_base64": base64.b64encode(bad_buf.getvalue()).decode("ascii")},
    )
    assert r_bad.status_code == 400

    # Valid sliced .gcode.3mf
    good_buf = io.BytesIO()
    slice_info = """<config><plate>
      <metadata key="index" value="1"/>
      <metadata key="prediction" value="3600"/>
      <metadata key="weight" value="45.5"/>
      <filament id="1" type="PETG" color="#38BDF8" used_g="45.5" tray_info_idx="GFL99"/>
    </plate></config>"""
    proj_settings = json.dumps({"printer_model": "Bambu Lab P1S", "curr_bed_type": "Textured PEI Plate"})
    with zipfile.ZipFile(good_buf, "w") as z:
        z.writestr("Metadata/plate_1.gcode", "; gcode\nG28\n")
        z.writestr("Metadata/slice_info.config", slice_info)
        z.writestr("Metadata/project_settings.config", proj_settings)

    r_ok = client.post(
        f"/api/workflow/projects/{pid}/slice-upload",
        headers=h,
        json={
            "filename": "tower.gcode.3mf",
            "revision": "v001",
            "data_base64": base64.b64encode(good_buf.getvalue()).decode("ascii"),
        },
    )
    assert r_ok.status_code == 200
    job = r_ok.json()["job"]
    assert job["print_authorized"] is False
    assert job["estimates"]["weight_grams"] == 45.5
    assert job["sliced_printer_model"] == "Bambu Lab P1S"

    # Physical review + deduct 45.5g from the unsealed spool
    r_rev = client.post(
        f"/api/workflow/projects/{pid}/physical-review",
        headers=h,
        json={
            "revision": "v001",
            "outcome": "accepted",
            "notes": "尺寸准确，表面光滑免支撑",
            "spool_id": sp["id"],
            "used_grams": 45.5,
        },
    )
    assert r_rev.status_code == 200
    assert r_rev.json()["status"] == "completed"
    assert r_rev.json()["deducted_spool"]["remaining_grams"] == 954.5


def test_filament_library_drag_drop_move_endpoint(client, tmp_path):
    h = csrf_headers(client)

    # Create an unopened spool in box-unopened
    sp = client.post(
        "/api/materials/library/spools",
        headers=h,
        json={
            "material": "PLA",
            "color_hex": "#22C55E",
            "color_name": "草绿",
            "box_id": "box-unopened",
            "unopened": True,
        },
    ).json()["spool"]
    assert sp["status"] == "unopened"

    # Drag from unopened -> drybox A automatically unseals it
    r1 = client.post(f"/api/materials/library/spools/{sp['id']}/move", headers=h, json={"box_id": "box-dry-a"})
    assert r1.status_code == 200
    assert r1.json()["spool"]["box_id"] == "box-dry-a"
    assert r1.json()["spool"]["status"] == "active"

    # Drag into drybox B
    r2 = client.post(f"/api/materials/library/spools/{sp['id']}/move", headers=h, json={"box_id": "box-dry-b"})
    assert r2.status_code == 200
    assert r2.json()["spool"]["box_id"] == "box-dry-b"

    # Reject dragging into AMS box without specifying slot 1-4
    r_ams = client.post(f"/api/materials/library/spools/{sp['id']}/move", headers=h, json={"box_id": "box-ams-a"})
    assert r_ams.status_code == 400

    # Dragging third-party spool INTO AMS slot 3 binds unique spool & pushes MQTT ams_filament_setting!
    pushed = []
    with (
        pytest.MonkeyPatch.context() as mp,
    ):
        mp.setattr(lan_printer, "is_enabled", lambda: True)
        mp.setattr(lan_printer, "set_ams_filament_setting", lambda **kw: (pushed.append(kw), kw)[1])
        r_load = client.post(
            f"/api/materials/library/spools/{sp['id']}/move",
            headers=h,
            json={"box_id": "box-ams-a", "ams_slot_number": 3, "push_to_printer": True},
        )
        assert r_load.status_code == 200
        assert r_load.json()["printer_synced"] is True
        assert r_load.json()["spool"]["ams_slot"]["slot_number"] == 3
        assert len(pushed) == 1 and pushed[0]["tray_id"] == 2 and pushed[0]["tray_color"] == "#22C55E"

        # Loading a 2nd third-party spool from box-dry-a into slot 3 puts the displaced 1st spool into the vacated box-dry-a!
        sp2 = client.post(
            "/api/materials/library/spools",
            headers=h,
            json={"material": "PETG", "color_hex": "#38BDF8", "color_name": "天空蓝", "box_id": "box-dry-a", "tray_info_idx": "Pbe73bdf"},
        ).json()["spool"]
        r_swap = client.post(
            f"/api/materials/library/spools/{sp2['id']}/move",
            headers=h,
            json={"box_id": "box-ams-a", "ams_slot_number": 3, "push_to_printer": True},
        )
        assert r_swap.status_code == 200
        assert r_swap.json()["evicted_spool_name"] == sp["name"]
        sp1_after = next(s for s in r_swap.json()["library"]["spools"] if s["id"] == sp["id"])
        assert sp1_after["box_id"] == "box-dry-a" and sp1_after["ams_slot"] is None
        assert pushed[-1]["tray_info_idx"] == "Pbe73bdf"

        # Dragging third-party spool OUT of AMS back to drybox A keeps its unique ID
        r_unload = client.post(
            f"/api/materials/library/spools/{sp2['id']}/move",
            headers=h,
            json={"box_id": "box-dry-a"},
        )
        assert r_unload.status_code == 200
        assert r_unload.json()["spool"]["ams_slot"] is None
        assert r_unload.json()["spool"]["box_id"] == "box-dry-a"

    # Reject unknown target box
    r_bad = client.post(f"/api/materials/library/spools/{sp['id']}/move", headers=h, json={"box_id": "box-nope"})
    assert r_bad.status_code == 400

    # Drag into empty bin marks empty_spool, and dragging empty spool out to drybox is rejected
    r_emp = client.post(f"/api/materials/library/spools/{sp['id']}/move", headers=h, json={"box_id": "box-empty"})
    assert r_emp.status_code == 200
    assert r_emp.json()["spool"]["status"] == "empty_spool"
    r_out = client.post(f"/api/materials/library/spools/{sp['id']}/move", headers=h, json={"box_id": "box-dry-a"})
    assert r_out.status_code == 400


def test_ams_drag_replace_persists_when_p1s_auth_control_blocks_write(client, tmp_path):
    """When P1S firmware returns 84033543 (Developer Mode OFF), local AMS binding must NOT revert on next sync."""
    h = csrf_headers(client)

    # Initial P1S telemetry: Slot 2 (tray_id=1) has red third-party PLA (P751d07e)
    p1s_red_slot2 = {
        "ams": [
            {
                "id": 0,
                "humidity": 3,
                "temp": 24.0,
                "tray": [
                    {
                        "id": 1,
                        "exists": True,
                        "tray_type": "PLA",
                        "tray_color": "F72323FF",
                        "tray_uuid": "00000000000000000000000000000000",
                        "tray_info_idx": "P751d07e",
                        "remain": -1,
                        "nozzle_temp_min": 190,
                        "nozzle_temp_max": 240,
                    }
                ],
            }
        ]
    }
    res0 = filament_library.sync_from_device(p1s_red_slot2)
    sp_red = res0["library"]["spools"][0]
    assert sp_red["ams_slot"]["slot_number"] == 2

    # User has a blue third-party spool in drybox A
    sp_blue = client.post(
        "/api/materials/library/spools",
        headers=h,
        json={
            "material": "PLA",
            "color_hex": "#2850E0",
            "color_name": "钴蓝",
            "brand": "CAILAB",
            "tray_info_idx": "Pe990916",
            "box_id": "box-dry-a",
            "remaining_grams": 650,
        },
    ).json()["spool"]

    # Drag blue spool onto AMS Slot 2 while P1S rejects MQTT write with err_code 84033543
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(lan_printer, "is_enabled", lambda: True)
        mp.setattr(
            lan_printer,
            "set_ams_filament_setting",
            lambda **kw: {
                "accepted": False,
                "err_code": 84033543,
                "auth_control_blocked": True,
                "error_message": "P1S 拒绝写入 (84033543)",
            },
        )
        r_swap = client.post(
            f"/api/materials/library/spools/{sp_blue['id']}/move",
            headers=h,
            json={"box_id": "box-ams-a", "ams_slot_number": 2, "push_to_printer": True},
        )
        assert r_swap.status_code == 200
        body = r_swap.json()
        assert body["printer_synced"] is False
        assert body["auth_control_blocked"] is True
        assert body["spool"]["ams_slot"]["slot_number"] == 2

    # Next MQTT telemetry STILL reports old red color F72323FF on Slot 2 (even after 20s grace!)
    # Simulate grace window expired
    with core.lock("filament-library"):
        raw = filament_library._load()
        for s in raw["spools"]:
            if s["id"] == sp_blue["id"]:
                s["manual_ams_bound_at"] = "2020-01-01T00:00:00+00:00"
        filament_library._save(raw)

    res_after = filament_library.sync_from_device(p1s_red_slot2)
    spools_after = {s["id"]: s for s in res_after["library"]["spools"]}
    assert len(spools_after) == 2  # No duplicates!
    assert spools_after[sp_blue["id"]]["ams_slot"]["slot_number"] == 2  # Still blue in Slot 2!
    assert spools_after[sp_blue["id"]]["color_hex"] == "#2850E0"  # Not overwritten by red!
    assert spools_after[sp_red["id"]]["ams_slot"] is None  # Red stayed in drybox!
    assert spools_after[sp_red["id"]]["box_id"] == "box-dry-a"

    # Official Bambu RFID spool inserted into Slot 2 ALWAYS takes precedence
    p1s_rfid_slot2 = {
        "ams": [
            {
                "id": 0,
                "humidity": 3,
                "temp": 24.0,
                "tray": [
                    {
                        "id": 1,
                        "exists": True,
                        "tray_type": "PLA",
                        "tray_color": "22C55EFF",
                        "tray_uuid": "11223344556677889900AABBCCDDEEFF",
                        "remain": 88,
                    }
                ],
            }
        ]
    }
    res_rfid = filament_library.sync_from_device(p1s_rfid_slot2)
    spools_rfid = {s["id"]: s for s in res_rfid["library"]["spools"]}
    assert spools_rfid[sp_blue["id"]]["ams_slot"] is None
    assert spools_rfid[sp_blue["id"]]["box_id"] == "box-dry-a"
    rfid_sp = next(s for s in spools_rfid.values() if s.get("rfid_uuid"))
    assert rfid_sp["ams_slot"]["slot_number"] == 2


def test_lan_printer_stale_while_revalidate_never_deadlocks(tmp_path, monkeypatch):
    """Regression test: triggering stale-while-revalidate when cache age >= CACHE_TTL_SECONDS must return immediately."""
    import time

    monkeypatch.setattr(core, "ROOT", tmp_path)
    lan_printer.save_config(enabled=True, ip="192.168.10.152", port=8883, serial="TESTSN123", access_code="12345678")
    calls = []
    monkeypatch.setattr(
        lan_printer,
        "_fetch_mqtt_snapshot",
        lambda ip, port, code, serial="": (calls.append(1), {"print": {"gcode_state": "IDLE", "nozzle_temper": 25.0, "bed_temper": 25.0}, "serial": "TESTSN123"})[1],
    )
    # 1. Cold fetch
    r1 = lan_printer.device_status(force=True)
    assert r1["state"] == "online"
    assert len(calls) == 1

    # 2. Age cache past CACHE_TTL_SECONDS (15s) into stale-while-revalidate window (e.g. 25s old)
    with lan_printer._cache_lock:
        lan_printer._cache["at"] = time.monotonic() - (lan_printer.CACHE_TTL_SECONDS + 10.0)

    t0 = time.monotonic()
    r2 = lan_printer.device_status(force=False)
    elapsed = time.monotonic() - t0
    assert r2["state"] == "online"
    assert elapsed < 1.0  # Instant return without deadlock!
    # Wait briefly for background refresh thread to complete
    time.sleep(0.15)
    assert len(calls) >= 2


def test_default_storage_boxes_can_be_edited_and_deleted(client, tmp_path):
    """Default dryboxes and unopened stock box can be edited and deleted without resurrecting on reload."""
    h = csrf_headers(client)

    # 1. Edit default box-dry-a (rename, change capacity & description)
    r_edit = client.patch(
        "/api/materials/library/boxes/box-dry-a",
        headers=h,
        json={"name": "主力干燥箱 1 号", "capacity": 10, "description": "放 PLA 与 PETG"},
    )
    assert r_edit.status_code == 200
    assert r_edit.json()["box"]["name"] == "主力干燥箱 1 号"
    assert r_edit.json()["box"]["capacity"] == 10

    # 2. Delete default box-dry-b and box-unopened when empty
    assert client.delete("/api/materials/library/boxes/box-dry-b", headers=h).status_code == 200
    assert client.delete("/api/materials/library/boxes/box-unopened", headers=h).status_code == 200

    # Reload library -> deleted defaults MUST NOT resurrect
    lib = client.get("/api/materials/library").json()
    box_ids = {b["id"] for b in lib["boxes"]}
    assert "box-dry-b" not in box_ids
    assert "box-unopened" not in box_ids
    assert "box-dry-a" in box_ids

    # 3. Protected boxes (box-ams-a, box-empty) still cannot be deleted
    assert client.delete("/api/materials/library/boxes/box-ams-a", headers=h).status_code == 400
    assert client.delete("/api/materials/library/boxes/box-empty", headers=h).status_code == 400

    # 4. Delete box-dry-a too, then verify adding a spool still works cleanly via dynamic fallback
    assert client.delete("/api/materials/library/boxes/box-dry-a", headers=h).status_code == 200
    r_add = client.post(
        "/api/materials/library/spools",
        headers=h,
        json={"material": "PLA", "color_hex": "#22C55E", "color_name": "草绿"},
    )
    assert r_add.status_code == 200
    assert r_add.json()["spool"]["box_id"] == "box-storage-default"


def test_ams_swap_returns_displaced_spool_to_vacated_box_on_rfid_sync_and_manual_drag(client, monkeypatch):
    from printlab import filament_library, lan_printer

    monkeypatch.setattr(lan_printer, "is_enabled", lambda: False)
    h = csrf_headers(client)

    # Create a second drybox (box-b) alongside box-dry-a
    box_b = client.post(
        "/api/materials/library/boxes",
        headers=h,
        json={"name": "常用防潮箱 B", "kind": "drybox", "capacity": 6},
    ).json()["box"]
    box_b_id = box_b["id"]

    # 1. Physical RFID sync swap:
    #    - Green RFID starts in AMS slot 1 (with previous_box_id = box-dry-a)
    #    - Cyan RFID is stored in box_b
    filament_library.sync_from_device(
        {
            "ams": [
                {
                    "id": 0,
                    "tray": [
                        {"id": 0, "exists": True, "tray_type": "PLA", "tray_color": "22C55EFF", "tray_uuid": "11111111111111112222222222222222", "remain": 80},
                    ],
                }
            ]
        }
    )
    # Seed Cyan RFID in AMS first so it gets its RFID UUID, then move it to box_b as if unloaded earlier
    filament_library.sync_from_device(
        {
            "ams": [
                {
                    "id": 0,
                    "tray": [
                        {"id": 0, "exists": True, "tray_type": "PLA", "tray_color": "22C55EFF", "tray_uuid": "11111111111111112222222222222222", "remain": 80},
                        {"id": 1, "exists": True, "tray_type": "PLA", "tray_color": "0086D6FF", "tray_uuid": "33333333333333334444444444444444", "remain": 90},
                    ],
                }
            ]
        }
    )
    # Unload Cyan to box_b (so Cyan lives in box_b, Green stays in slot 1 with previous_box_id = box-dry-a)
    filament_library.sync_from_device(
        {
            "ams": [
                {
                    "id": 0,
                    "tray": [
                        {"id": 0, "exists": True, "tray_type": "PLA", "tray_color": "22C55EFF", "tray_uuid": "11111111111111112222222222222222", "remain": 80},
                    ],
                }
            ]
        }
    )
    lib0 = filament_library.view()
    green = next(s for s in lib0["spools"] if s["rfid_uuid"] == "11111111111111112222222222222222")
    cyan = next(s for s in lib0["spools"] if s["rfid_uuid"] == "33333333333333334444444444444444")
    filament_library.update_spool(cyan["id"], box_id=box_b_id)

    # Now user takes Cyan out of box_b and puts it into AMS slot 1, displacing Green!
    filament_library.sync_from_device(
        {
            "ams": [
                {
                    "id": 0,
                    "tray": [
                        {"id": 0, "exists": True, "tray_type": "PLA", "tray_color": "0086D6FF", "tray_uuid": "33333333333333334444444444444444", "remain": 90},
                    ],
                }
            ]
        }
    )
    lib1 = filament_library.view()
    green_after = next(s for s in lib1["spools"] if s["id"] == green["id"])
    cyan_after = next(s for s in lib1["spools"] if s["id"] == cyan["id"])
    assert cyan_after["box_id"] == "box-ams-a"
    assert cyan_after["ams_slot"]["slot_number"] == 1
    assert green_after["ams_slot"] is None
    assert green_after["box_id"] == box_b_id
    assert green_after["previous_box_id"] == box_b_id

    # 2. Manual drag-and-drop swap:
    #    - Third-party spool A starts in box-dry-a -> dragged to AMS slot 2
    #    - Third-party spool B starts in box_b -> dragged to AMS slot 2 replacing A
    #    - Displaced A must return to box_b (vacated by B), NOT box-dry-a!
    sp_a = filament_library.add_spool(material="PLA", color_hex="#F72323", color_name="红", box_id="box-dry-a")["spool"]
    sp_b = filament_library.add_spool(material="PLA", color_hex="#EAB308", color_name="黄", box_id=box_b_id)["spool"]
    filament_library.move_spool(sp_a["id"], box_id="box-ams-a", ams_slot_number=2, push_to_printer=False)
    filament_library.move_spool(sp_b["id"], box_id="box-ams-a", ams_slot_number=2, push_to_printer=False)

    lib2 = filament_library.view()
    a_after = next(s for s in lib2["spools"] if s["id"] == sp_a["id"])
    b_after = next(s for s in lib2["spools"] if s["id"] == sp_b["id"])
    assert b_after["box_id"] == "box-ams-a"
    assert a_after["box_id"] == box_b_id
    assert a_after["previous_box_id"] == box_b_id

    # 3. Unopened stock edge case: dragging unopened spool C into AMS slot 2 must NOT send B into box-unopened
    sp_c = filament_library.add_spool(material="PLA", color_hex="#FFFFFF", color_name="白", box_id="box-unopened", unopened=True)["spool"]
    filament_library.move_spool(sp_c["id"], box_id="box-ams-a", ams_slot_number=2, push_to_printer=False)
    lib3 = filament_library.view()
    b_after2 = next(s for s in lib3["spools"] if s["id"] == sp_b["id"])
    assert b_after2["box_id"] != "box-unopened"
    assert b_after2["box_id"] == box_b_id


def test_drying_countdown_and_one_click_dry_reset(client):
    import datetime as dt
    from printlab import filament_library

    h = csrf_headers(client)

    # Create PETG (21d in drybox), PLA Silk (30d), TPU (10d), and Unopened PLA (not applicable)
    petg = client.post(
        "/api/materials/library/spools",
        headers=h,
        json={"material": "PETG", "subtype": "HF", "color_hex": "#1F79E5", "color_name": "湖蓝", "box_id": "box-dry-a"},
    ).json()["spool"]
    silk = client.post(
        "/api/materials/library/spools",
        headers=h,
        json={"material": "PLA", "subtype": "Silk", "color_hex": "#F4A925", "color_name": "丝绸金", "box_id": "box-dry-a"},
    ).json()["spool"]
    tpu = client.post(
        "/api/materials/library/spools",
        headers=h,
        json={"material": "TPU", "subtype": "95A", "color_hex": "#181A1F", "color_name": "黑", "box_id": "box-dry-a"},
    ).json()["spool"]
    unopened = client.post(
        "/api/materials/library/spools",
        headers=h,
        json={"material": "PLA", "color_hex": "#FFFFFF", "color_name": "白", "box_id": "box-unopened", "unopened": True},
    ).json()["spool"]

    lib0 = client.get("/api/materials/library").json()
    by_id = {s["id"]: s for s in lib0["spools"]}
    assert by_id[petg["id"]]["drying"]["cycle_days"] == 21
    assert by_id[petg["id"]]["drying"]["state"] == "dry"
    assert by_id[silk["id"]]["drying"]["cycle_days"] == 30
    assert by_id[tpu["id"]]["drying"]["cycle_days"] == 10
    assert by_id[unopened["id"]]["drying"]["applicable"] is False

    # Backdate PETG spool by 25 days -> must turn 'damp' and count in summary.damp
    old_ts = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=25)).isoformat()
    raw = filament_library._load()
    for s in raw["spools"]:
        if s["id"] == petg["id"]:
            s["last_dried_at"] = old_ts
    filament_library._save(raw)

    lib1 = client.get("/api/materials/library").json()
    petg_damp = next(s for s in lib1["spools"] if s["id"] == petg["id"])
    assert petg_damp["drying"]["state"] == "damp"
    assert petg_damp["drying"]["days_remaining"] == 0.0
    assert lib1["summary"]["damp"] >= 1

    # Click dry-reset endpoint -> immediately flips back to 'dry' with full 21d countdown
    r_reset = client.post(f"/api/materials/library/spools/{petg['id']}/dry-reset", headers=h, json={})
    assert r_reset.status_code == 200
    body = r_reset.json()
    assert body["spool"]["drying"]["state"] == "dry"
    assert body["spool"]["drying"]["days_remaining"] >= 20.9
    assert body["library"]["summary"]["damp"] == 0







