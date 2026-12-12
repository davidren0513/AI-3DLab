"""Tests for Phase 3 Model Editor (3MF/STL import, real geometry ops, AI analysis/edit) and cross-project visual reviews."""
from __future__ import annotations

import base64
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from printlab import ai, core, model_editor, prepared_api, print_workflow
from printlab.api import app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "ROOT", tmp_path)
    prepared_api._sessions.clear()
    return TestClient(app, base_url="http://127.0.0.1:8018")


def _csrf_headers(client):
    token = client.get("/api/prepared/session").json()["csrf_token"]
    return {"Origin": "http://127.0.0.1:8018", "X-PrintLab-CSRF": token}


def _make_box_3mf_bytes(extents=(20.0, 30.0, 40.0), tmp_path=None) -> bytes:
    trimesh = pytest.importorskip("trimesh")
    mesh = trimesh.creation.box(extents=extents)
    dest = tmp_path / "box.3mf"
    print_workflow._write_standard_3mf(mesh.vertices.tolist(), mesh.faces.tolist(), dest, title="TestBox")
    return dest.read_bytes()


def test_import_3mf_geometry_ops_rollback_and_downloads(client, tmp_path):
    h = _csrf_headers(client)
    raw_3mf = _make_box_3mf_bytes((20.0, 30.0, 40.0), tmp_path)

    # Write without CSRF blocked
    assert (
        client.post(
            "/api/editor/import/upload",
            json={"filename": "box.3mf", "data_base64": base64.b64encode(raw_3mf).decode("ascii")},
        ).status_code
        == 403
    )

    # 1. Import 3MF -> v000 with exact 20x30x40 metrics + GLB/STL/3MF/preview
    r_imp = client.post(
        "/api/editor/import/upload",
        headers=h,
        json={"filename": "box.3mf", "data_base64": base64.b64encode(raw_3mf).decode("ascii"), "name": "测试方盒"},
    )
    assert r_imp.status_code == 200
    sess = r_imp.json()["session"]
    sid = sess["id"]
    assert sess["current_revision"] == "v000"
    dims0 = sess["current"]["metrics"]["dimensions_mm"]
    assert dims0 == [20.0, 30.0, 40.0]
    assert sess["current"]["metrics"]["watertight"] is True
    assert sess["current"]["metrics"]["fits_p1s_bed"] is True

    # Download GLB, 3MF, STL, preview PNG
    for url in (sess["current"]["glb_url"], sess["current"]["threemf_url"], sess["current"]["stl_url"], sess["current"]["preview_url"]):
        resp = client.get(url)
        assert resp.status_code == 200 and len(resp.content) > 100

    # 2. Apply real geometry ops: scale target_z_mm=80 (2x -> 40x60x80) + add 4mm cylinder base -> Z=83.8mm
    r_op1 = client.post(
        f"/api/editor/sessions/{sid}/ops",
        headers=h,
        json={
            "operations": [
                {"type": "scale", "target_z_mm": 80, "keep_aspect": True},
                {"type": "add_base", "shape": "cylinder", "thickness_mm": 4.0, "margin_mm": 3.0},
            ],
            "explanation": "高度翻倍并加底座",
        },
    )
    assert r_op1.status_code == 200
    s1 = r_op1.json()["session"]
    assert s1["current_revision"] == "v001"
    dims1 = s1["current"]["metrics"]["dimensions_mm"]
    assert abs(dims1[2] - 83.8) < 0.5  # 80 + 4 - 0.2 overlap

    # 3. Cut bottom 3.8mm off -> Z becomes ~80mm
    r_op2 = client.post(
        f"/api/editor/sessions/{sid}/ops",
        headers=h,
        json={"operations": [{"type": "cut_plane", "axis": "z", "offset_mm": 3.8, "keep": "above"}]},
    )
    assert r_op2.status_code == 200
    s2 = r_op2.json()["session"]
    assert s2["current_revision"] == "v002"
    assert abs(s2["current"]["metrics"]["dimensions_mm"][2] - 80.0) < 0.6

    # 4. Checkout rollback to v000
    r_chk = client.post(f"/api/editor/sessions/{sid}/checkout", headers=h, json={"revision": "v000"})
    assert r_chk.status_code == 200
    assert r_chk.json()["session"]["current_revision"] == "v000"
    assert r_chk.json()["session"]["current"]["metrics"]["dimensions_mm"] == [20.0, 30.0, 40.0]

    # 5. Delete session
    r_del = client.delete(f"/api/editor/sessions/{sid}", headers=h)
    assert r_del.status_code == 200
    assert r_del.json()["sessions"] == []


def test_bambu_production_extension_3mf_import_and_ai_edit(client, tmp_path, monkeypatch):
    pytest.importorskip("trimesh")
    h = _csrf_headers(client)

    # Build a Bambu Studio Production Extension 3MF where geometry lives in 3D/Objects/object_1.model
    buf = io.BytesIO()
    sub_model = """<?xml version="1.0" encoding="UTF-8"?>
    <model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">
      <resources><object id="1" type="model"><mesh>
        <vertices>
          <vertex x="0" y="0" z="0"/><vertex x="10" y="0" z="0"/>
          <vertex x="10" y="10" z="0"/><vertex x="0" y="10" z="0"/>
          <vertex x="0" y="0" z="20"/><vertex x="10" y="0" z="20"/>
          <vertex x="10" y="10" z="20"/><vertex x="0" y="10" z="20"/>
        </vertices>
        <triangles>
          <triangle v1="0" v2="2" v3="1"/><triangle v1="0" v2="3" v3="2"/>
          <triangle v1="4" v2="5" v3="6"/><triangle v1="4" v2="6" v3="7"/>
          <triangle v1="0" v2="1" v3="5"/><triangle v1="0" v2="5" v3="4"/>
          <triangle v1="1" v2="2" v3="6"/><triangle v1="1" v2="6" v3="5"/>
          <triangle v1="2" v2="3" v3="7"/><triangle v1="2" v2="7" v3="6"/>
          <triangle v1="3" v2="0" v3="4"/><triangle v1="3" v2="4" v3="7"/>
        </triangles>
      </mesh></object></resources>
    </model>"""
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("3D/3dmodel.model", '<model unit="millimeter"><resources/><build/></model>')
        zf.writestr("3D/Objects/object_1.model", sub_model)

    r_imp = client.post(
        "/api/editor/import/upload",
        headers=h,
        json={"filename": "bambu_part.3mf", "data_base64": base64.b64encode(buf.getvalue()).decode("ascii")},
    )
    assert r_imp.status_code == 200
    sid = r_imp.json()["session"]["id"]
    assert r_imp.json()["session"]["current"]["metrics"]["dimensions_mm"] == [10.0, 10.0, 20.0]

    # Mock AI edit planner -> rotate X 90° and scale height to 50mm
    monkeypatch.setattr(ai, "_require_cfg", lambda: {"text_model": "gpt-4.1-mini", "vision_model": "gpt-4.1-mini"})
    monkeypatch.setattr(
        ai,
        "_chat_completion",
        lambda cfg, **kw: (
            json.dumps(
                {
                    "explanation": "已将模型绕 X 轴放平并把高度缩放到 50mm",
                    "operations": [
                        {"type": "rotate", "axis": "x", "degrees": 90},
                        {"type": "scale", "target_z_mm": 50, "keep_aspect": True},
                    ],
                },
                ensure_ascii=False,
            ),
            {},
        ),
    )
    r_ai = client.post(
        f"/api/editor/sessions/{sid}/ai-edit",
        headers=h,
        json={"prompt": "放平并拉高到 50mm"},
    )
    assert r_ai.status_code == 200
    s_ai = r_ai.json()["session"]
    assert s_ai["current_revision"] == "v001"
    assert abs(s_ai["current"]["metrics"]["dimensions_mm"][2] - 50.0) < 0.2


def test_cross_project_visual_reviews_list(client, tmp_path):
    p1 = core.new_project("项目一", kind="functional")["id"]
    p2 = core.new_project("项目二", kind="sculpture")["id"]
    for pid, rid, ts in [
        (p1, "v001-20261210-100000-aaaa", "2026-12-10T10:00:00+00:00"),
        (p1, "v002-20261211-100000-bbbb", "2026-12-11T10:00:00+00:00"),
        (p2, "v001-20261211-120000-cccc", "2026-12-11T12:00:00+00:00"),
    ]:
        rdir = core.project_path(pid) / "Review/ai-reviews"
        rdir.mkdir(parents=True, exist_ok=True)
        core.write_json(rdir / f"{rid}.json", {"id": rid, "revision": rid.split("-")[0], "created_at": ts, "verdict": "ready_for_slice_check", "summary": f"review {rid}"})

    r = client.get("/api/ai/reviews")
    assert r.status_code == 200
    reviews = r.json()["reviews"]
    assert len(reviews) == 3
    assert [x["id"] for x in reviews] == [
        "v001-20261211-120000-cccc",
        "v002-20261211-100000-bbbb",
        "v001-20261210-100000-aaaa",
    ]


def test_progress_tracking_and_ams_palette_api(client):
    model_editor.set_progress("job-test-1", 64, "正在解析 3D 网格…", "cube.3mf")
    rp = client.get("/api/editor/progress/job-test-1")
    assert rp.status_code == 200
    assert rp.json()["percent"] == 64
    assert rp.json()["stage"] == "正在解析 3D 网格…"
    assert rp.json()["done"] is False

    rpal = client.get("/api/editor/ams-palette")
    assert rpal.status_code == 200
    slots = rpal.json()["ams_slots"]
    assert len(slots) == 4
    assert [s["slot"] for s in slots] == [1, 2, 3, 4]


def test_binary_upload_and_ams_multicolor_3mf_export(client, tmp_path):
    h = _csrf_headers(client)
    raw_3mf = _make_box_3mf_bytes((20.0, 20.0, 30.0), tmp_path)

    r_up = client.post(
        "/api/editor/import/upload-binary?filename=box.3mf&name=双色盒&job_id=job-bin-1",
        headers={**h, "Content-Type": "application/octet-stream"},
        content=raw_3mf,
    )
    assert r_up.status_code == 200
    sid = r_up.json()["session"]["id"]

    prog = client.get("/api/editor/progress/job-bin-1").json()
    assert prog["done"] is True and prog["percent"] == 100

    # Paint 2-band height AMS color (bottom 5mm -> slot 2 red, rest -> slot 1 white)
    r_paint = client.post(
        f"/api/editor/sessions/{sid}/ops",
        headers=h,
        json={
            "operations": [
                {
                    "type": "paint_ams",
                    "mode": "height_bands",
                    "bands": [
                        {"region": "底座", "z_max_mm": 5.0, "ams_slot": 2, "color_hex": "#F72323"},
                        {"region": "主体", "z_max_pct": 100, "ams_slot": 1, "color_hex": "#FFFFFF"},
                    ],
                }
            ],
            "explanation": "双色分层 AMS 配色",
        },
    )
    assert r_paint.status_code == 200
    cur = r_paint.json()["session"]["current"]
    assert cur["ams_colors"]["mode"] == "height_bands"

    # Inspect exported 3MF to confirm Bambu multi-extruder metadata is embedded
    r_3mf = client.get(cur["threemf_url"])
    assert r_3mf.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_3mf.content)) as zf:
        names = set(zf.namelist())
        assert "Metadata/model_settings.config" in names
        assert "Metadata/project_settings.config" in names
        ms_xml = zf.read("Metadata/model_settings.config").decode("utf-8")
        assert 'key="extruder" value="2"' in ms_xml
        assert 'key="extruder" value="1"' in ms_xml
        ps = json.loads(zf.read("Metadata/project_settings.config").decode("utf-8"))
        assert ps["filament_colour"][1] == "#F72323"


def test_bambu_paint_color_decoder():
    assert model_editor._decode_bambu_paint_color("4", 1) == 1
    assert model_editor._decode_bambu_paint_color("8", 4) == 2
    assert model_editor._decode_bambu_paint_color("0C", 1) == 3
    assert model_editor._decode_bambu_paint_color("1C", 1) == 4
    assert model_editor._decode_bambu_paint_color("2C", 1) == 5
    # Subdivided boundary triangles from real Bambu 3MF files
    assert model_editor._decode_bambu_paint_color("880883883", 4) == 2
    assert model_editor._decode_bambu_paint_color("4002", 4) == 1


def test_storage_overview_and_batch_delete(client, tmp_path):
    h = _csrf_headers(client)
    # Seed a fake editor session & cache file
    ed_dir = tmp_path / "Library/ModelEditor/ED001"
    ed_dir.mkdir(parents=True)
    (ed_dir / "source.3mf").write_bytes(b"x" * 2048)
    core.write_json(ed_dir / "session.json", {"id": "ED001", "name": "测试3MF", "current_revision": "v000", "versions": []})
    ev_dir = tmp_path / "Runtime/evidence"
    ev_dir.mkdir(parents=True)
    (ev_dir / "old.log").write_text("log data", encoding="utf-8")

    r_ov = client.get("/api/storage/overview")
    assert r_ov.status_code == 200
    body = r_ov.json()
    keys = {it["key"] for it in body["items"]}
    assert "editor_session:ED001" in keys
    assert "cache_file:evidence/old.log" in keys

    r_del = client.post(
        "/api/storage/delete",
        headers=h,
        json={"items": [{"category": "editor_session", "id": "ED001"}, {"category": "cache_file", "id": "evidence/old.log"}]},
    )
    assert r_del.status_code == 200
    assert r_del.json()["deleted_count"] == 2
    assert r_del.json()["freed_bytes"] >= 2048
    assert not ed_dir.exists()


def test_auto_split_connectors_and_final_step_lock(client, tmp_path):
    h = _csrf_headers(client)
    raw_3mf = _make_box_3mf_bytes((30.0, 30.0, 60.0), tmp_path)
    r_up = client.post(
        "/api/editor/import/upload-binary?filename=tall_box.3mf&name=拆件盒",
        headers={**h, "Content-Type": "application/octet-stream"},
        content=raw_3mf,
    )
    assert r_up.status_code == 200
    sid = r_up.json()["session"]["id"]

    # Split into 2 parts with custom Z plane and snap_peg connectors
    r_sp = client.post(
        f"/api/editor/sessions/{sid}/split",
        headers=h,
        json={"planes": [{"axis": "z", "ratio": 0.5}], "connector_type": "snap_peg", "clearance_mm": 0.25},
    )
    assert r_sp.status_code == 200
    cur = r_sp.json()["session"]["current"]
    assert cur["split_state"]["is_split"] is True
    assert cur["split_state"]["part_count"] == 2
    assert client.get(cur["split_state"]["zip_url"]).status_code == 200
    assert client.get(cur["split_state"]["parts"][0]["threemf_url"]).status_code == 200

    # Whole-model editing MUST be rejected while split-locked!
    r_locked = client.post(
        f"/api/editor/sessions/{sid}/ops",
        headers=h,
        json={"operations": [{"type": "scale", "factor": 1.2}]},
    )
    assert r_locked.status_code == 400
    assert "拆件" in r_locked.json()["detail"]

    # Unsplit unlocks back to v000 and allows editing again
    r_un = client.post(f"/api/editor/sessions/{sid}/unsplit", headers=h)
    assert r_un.status_code == 200
    assert r_un.json()["session"]["current_revision"] == "v000"
    r_ok = client.post(
        f"/api/editor/sessions/{sid}/ops",
        headers=h,
        json={"operations": [{"type": "scale", "factor": 1.1}]},
    )
    assert r_ok.status_code == 200
