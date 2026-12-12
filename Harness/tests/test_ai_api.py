import base64
import json
import os
import stat
from io import BytesIO

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from printlab import ai, core, prepared_api
from printlab.api import app


def _png_bytes(color=(90, 140, 220)):
    buf = BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "ROOT", tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    prepared_api._sessions.clear()
    return TestClient(app, base_url="http://127.0.0.1:8018")


def csrf_headers(client):
    token = client.get("/api/prepared/session").json()["csrf_token"]
    return {"Origin": "http://127.0.0.1:8018", "X-PrintLab-CSRF": token}


def test_ai_config_security_and_masking(client, tmp_path):
    r0 = client.get("/api/ai/config")
    assert r0.status_code == 200
    assert r0.headers["cache-control"] == "no-store"
    assert r0.headers["x-frame-options"] == "DENY"
    assert r0.json()["configured"] is False
    assert r0.json()["print_authorized"] is False

    # Write requires CSRF + same-origin session
    assert client.put("/api/ai/config", json={"api_key": "sk-test-1234567890"}).status_code == 403

    h = csrf_headers(client)
    r1 = client.put(
        "/api/ai/config",
        headers=h,
        json={
            "api_key": "sk-secret-value-9988",
            "base_url": "https://proxy.example.com/v1/",
            "text_model": "gpt-4.1",
            "vision_model": "gpt-4o",
            "image_model": "gpt-image-1",
        },
    )
    assert r1.status_code == 200
    body = r1.json()
    assert body["configured"] is True
    assert body["api_key_source"] == "saved"
    assert body["api_key_masked"] == "sk-s...9988"
    assert "sk-secret-value-9988" not in r1.text
    assert body["base_url"] == "https://proxy.example.com/v1"

    secret_file = tmp_path / "Runtime/private/openai.json"
    assert secret_file.is_file()
    assert stat.S_IMODE(os.stat(secret_file).st_mode) == 0o600
    # Private secret file is never served through document API
    assert client.get("/api/documents/Runtime/private/openai.json").status_code == 404

    # Updating models without passing api_key preserves saved key
    r2 = client.put("/api/ai/config", headers=h, json={"text_model": "gpt-5"})
    assert r2.status_code == 200
    assert r2.json()["configured"] is True
    assert r2.json()["text_model"] == "gpt-5"

    # Reject unsafe URLs
    assert client.put("/api/ai/config", headers=h, json={"base_url": "file:///etc/passwd"}).status_code == 400

    # Clear key
    r3 = client.put("/api/ai/config", headers=h, json={"clear_api_key": True})
    assert r3.status_code == 200
    assert r3.json()["configured"] is False


def test_ai_connection_test_and_full_project_flow(client, tmp_path, monkeypatch):
    h = csrf_headers(client)
    assert (
        client.put(
            "/api/ai/config",
            headers=h,
            json={"api_key": "sk-live-mock-1234", "base_url": "https://mock-openai.local/v1"},
        ).status_code
        == 200
    )

    png_b64 = base64.b64encode(_png_bytes()).decode("ascii")
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, str(request.url)))
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "gpt-4.1"}, {"id": "gpt-image-1"}]})
        if request.url.path.endswith("/images/generations"):
            return httpx.Response(200, json={"data": [{"b64_json": png_b64}]})
        if request.url.path.endswith("/chat/completions"):
            payload = json.loads(request.content.decode("utf-8"))
            sys_msg = payload["messages"][0]["content"]
            if "CadQuery" in sys_msg:
                return httpx.Response(
                    200,
                    json={
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps(
                                        {
                                            "model_py": "import cadquery as cq\n\ndef build(params):\n    return cq.Workplane('XY').box(params['w'], params['d'], params['h'])\n",
                                            "params_json": {"w": 40, "d": 25, "h": 15},
                                            "summary": "桌面理线夹基础实体 40x25x15mm",
                                            "assumptions": ["默认桌面厚度 25mm，待实测"],
                                        }
                                    )
                                }
                            }
                        ]
                    },
                )
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "verdict": "ready_for_slice_check",
                                        "summary": "整体轮廓与目标概念一致，底部平整利于首层粘附。",
                                        "geometry_findings": ["主轮廓对称，无明显破面"],
                                        "printability_findings": ["底面平整，45°以内倒角免支撑"],
                                        "ams_material_suggestions": ["顶面装饰层可按层高换色减少 AMS 冲刷"],
                                        "next_actions": ["进入 Bambu Studio 核对壁厚与换料量"],
                                    }
                                )
                            }
                        }
                    ]
                },
            )
        return httpx.Response(404, json={"error": {"message": "unexpected path"}})

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        ai,
        "_http_client",
        lambda cfg, timeout=None: httpx.Client(
            base_url=cfg["base_url"],
            headers={"Authorization": f"Bearer {cfg['api_key']}"},
            transport=transport,
        ),
    )

    # 1. Test connection
    t = client.post("/api/ai/config/test", headers=h)
    assert t.status_code == 200
    assert t.json()["ok"] is True
    assert t.json()["model_count"] == 2

    # 2. Create project via /api/ai/projects (while POST /api/projects stays 405)
    assert client.post("/api/projects").status_code == 405
    proj = client.post("/api/ai/projects", headers=h, json={"name": "桌面理线夹", "kind": "functional", "brief": "夹在桌边"})
    assert proj.status_code == 200
    pid = proj.json()["id"]
    assert pid == "P001"

    # 2.5 Upload a local reference image and verify validation + state listing
    bad = client.post(
        f"/api/ai/projects/{pid}/references",
        headers=h,
        json={"filename": "fake.png", "data_base64": base64.b64encode(b"not-an-image-at-all").decode("ascii")},
    )
    assert bad.status_code == 400
    up = client.post(
        f"/api/ai/projects/{pid}/references",
        headers=h,
        json={"filename": "desk-sketch.png", "data_base64": f"data:image/png;base64,{png_b64}", "label": "手绘草图"},
    )
    assert up.status_code == 200
    ref_item = up.json()
    assert ref_item["path"].startswith("Design/References/")
    assert ref_item["width"] == 64 and ref_item["height"] == 64
    assert ref_item["print_authorized"] is False

    # 3. Generate 2 concept images & archive user selection into Taste
    c = client.post(
        f"/api/ai/projects/{pid}/concepts",
        headers=h,
        json={"prompt": "极简桌面理线夹", "mode": "shape", "count": 2, "size": "1024x1024"},
    )
    assert c.status_code == 200
    round_data = c.json()
    assert len(round_data["options"]) == 2
    assert round_data["print_authorized"] is False

    sel = client.post(
        f"/api/ai/projects/{pid}/concepts/{round_data['id']}/select",
        headers=h,
        json={"selected_option_ids": ["opt-1"], "quote": "方案 1 倒角干净、平放好打印", "outcome": "selected"},
    )
    assert sel.status_code == 200
    assert sel.json()["taste"]["id"].startswith("P001-")
    assert (tmp_path / sel.json()["taste"]["path"] / "record.json").is_file()

    # 4. Generate CadQuery script
    cad = client.post(
        f"/api/ai/projects/{pid}/cad/generate",
        headers=h,
        json={"prompt": "做 40x25x15mm 基础块", "engine": "cadquery", "reference_image_path": round_data["options"][0]["path"]},
    )
    assert cad.status_code == 200
    assert cad.json()["revision"] == "v001"
    assert "def build(" in cad.json()["model_py"]

    # Simulate already-built v001 and ensure save allocates immutable v002
    pp = core.project_path(pid)
    core.write_json(pp / "Exports/v001/build.json", {"engine": "cadquery", "verified": True, "dimensions_mm": [40, 25, 15], "volume_mm3": 15000})
    saved = client.post(
        f"/api/ai/projects/{pid}/cad/save",
        headers=h,
        json={"revision": "v001", "engine": "cadquery", "model_py": cad.json()["model_py"], "params_json": {"w": 42, "d": 25, "h": 15}},
    )
    assert saved.status_code == 200
    assert saved.json()["revision"] == "v002"
    assert saved.json()["created_new_revision"] is True

    # 5. Multi-view visual review using rendered preview images
    (pp / "Preview/v001").mkdir(parents=True, exist_ok=True)
    for name in ("cover.png", "front.png", "right.png", "top.png"):
        (pp / "Preview/v001" / name).write_bytes(_png_bytes((120, 160, 140)))
    rev = client.post(
        f"/api/ai/projects/{pid}/review",
        headers=h,
        json={"revision": "v001", "concept_path": round_data["options"][0]["path"], "notes": "重点看免支撑和 AMS 换色"},
    )
    assert rev.status_code == 200
    report = rev.json()
    assert report["verdict"] == "ready_for_slice_check"
    assert report["print_authorized"] is False
    assert len(report["images"]) == 5
    assert (pp / f"Review/ai-reviews/{report['id']}.md").is_file()

    # 6. Project state reflects concepts, revisions, reviews, taste
    st = client.get(f"/api/ai/projects/{pid}/state")
    assert st.status_code == 200
    state = st.json()
    assert len(state["references"]) == 1
    assert len(state["concepts"]) == 1
    assert len(state["revisions"]) == 2
    assert len(state["reviews"]) == 1
    assert state["taste"]["total"] == 1


def test_lan_docker_origin_and_proxy_controls(tmp_path, monkeypatch):
    monkeypatch.setattr(core, "ROOT", tmp_path)
    prepared_api._sessions.clear()

    # Without LAN mode, a LAN IP host is rejected
    lan_client = TestClient(app, base_url="http://192.168.1.50:8018")
    assert lan_client.get("/api/prepared/session").status_code == 403

    # With PRINTLAB_ALLOW_PRIVATE_LAN=1, private LAN IP and .local work with matching Origin + CSRF
    monkeypatch.setenv("PRINTLAB_ALLOW_PRIVATE_LAN", "1")
    token = lan_client.get("/api/prepared/session").json()["csrf_token"]
    h = {"Origin": "http://192.168.1.50:8018", "X-PrintLab-CSRF": token}
    assert lan_client.put("/api/ai/config", headers=h, json={"base_url": "https://api.openai.com/v1"}).status_code == 200

    # Cross-origin or public domain must still be blocked even in LAN mode
    assert lan_client.get("/api/prepared/session", headers={"Host": "evil.example:8018"}).status_code == 403
    assert lan_client.put("/api/ai/config", headers={**h, "Origin": "http://evil.example:8018"}, json={}).status_code == 403
    assert lan_client.put("/api/ai/config", headers={**h, "Sec-Fetch-Site": "cross-site"}, json={}).status_code == 403

    # Explicit custom host + HTTPS reverse proxy headers
    monkeypatch.setenv("PRINTLAB_ALLOWED_HOSTS", "printlab.home.test")
    monkeypatch.setenv("PRINTLAB_PROXY_HEADERS", "1")
    proxy_client = TestClient(app, base_url="http://printlab.home.test")
    ptoken = proxy_client.get("/api/prepared/session").json()["csrf_token"]
    ph = {
        "Origin": "https://printlab.home.test",
        "X-Forwarded-Proto": "https",
        "X-PrintLab-CSRF": ptoken,
    }
    assert proxy_client.put("/api/ai/config", headers=ph, json={"text_model": "gpt-4.1"}).status_code == 200


def test_role_chats_init_message_and_save_note(client, tmp_path, monkeypatch):
    # Prepare minimal shared workspace documents expected by onboarding.record_role
    (tmp_path / "AGENTS.md").write_text("# PrintLab\n", encoding="utf-8")
    (tmp_path / "Context").mkdir(parents=True, exist_ok=True)
    (tmp_path / "Context/profile.md").write_text("# Profile\n", encoding="utf-8")
    (tmp_path / "Context/workflow.md").write_text("# Workflow\n", encoding="utf-8")
    (tmp_path / "Context/lessons.md").write_text("# Lessons\n", encoding="utf-8")

    h = csrf_headers(client)
    assert client.put("/api/ai/config", headers=h, json={"api_key": "sk-role-test-9999"}).status_code == 200

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/chat/completions"):
            payload = json.loads(request.content.decode("utf-8"))
            sys_msg = payload["messages"][0]["content"]
            who = "Sarah" if "Sarah" in sys_msg else "Mike"
            return httpx.Response(
                200,
                json={"choices": [{"message": {"content": f"你好，我是 {who}，已读取共同工作空间资料。"}}]},
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(
        ai,
        "_http_client",
        lambda cfg, timeout=None: httpx.Client(
            base_url=cfg["base_url"],
            headers={"Authorization": f"Bearer {cfg['api_key']}"},
            transport=transport,
        ),
    )

    # Init Sarah -> records introduced status in onboarding.json
    r_init = client.post("/api/ai/roles/sarah/init", headers=h, json={})
    assert r_init.status_code == 200
    body = r_init.json()
    assert body["print_authorized"] is False
    assert body["chat"]["status"] == "introduced"
    assert len(body["chat"]["messages"]) == 1
    assert any(r["role"] == "sarah" and r["status"] == "introduced" for r in body["onboarding"]["roles"])

    # Send follow-up message to Sarah
    r_msg = client.post("/api/ai/roles/sarah/message", headers=h, json={"message": "P1S 打印 PLA 怎么减少拉丝？"})
    assert r_msg.status_code == 200
    assert len(r_msg.json()["chat"]["messages"]) == 3

    # Save a note into profile.md via version-checked workspace.append_note
    r_note = client.post(
        "/api/ai/roles/sarah/save-note",
        headers=h,
        json={"target": "profile", "note": "常用 PLA 哑光白，注重表面质感"},
    )
    assert r_note.status_code == 200
    assert "常用 PLA 哑光白" in (tmp_path / "Context/profile.md").read_text(encoding="utf-8")

    # Clear chat preserves onboarding introduced status
    r_clear = client.post("/api/ai/roles/sarah/clear", headers=h, json={})
    assert r_clear.status_code == 200
    assert r_clear.json()["chat"]["status"] == "introduced"


def test_direct_lan_printer_config_and_telemetry(client, tmp_path, monkeypatch):
    from printlab import lan_printer

    # Unconfigured stays unconfigured
    assert client.get("/api/device").json()["state"] == "unconfigured"
    assert client.put("/api/device/lan", json={"ip": "192.168.10.152"}).status_code == 403

    h = csrf_headers(client)
    # Public IP must be rejected
    assert client.put("/api/device/lan", headers=h, json={"enabled": True, "ip": "8.8.8.8"}).status_code == 400

    # Save valid LAN IP + Access Code
    r = client.put(
        "/api/device/lan",
        headers=h,
        json={
            "enabled": True,
            "ip": "192.168.10.152",
            "port": 8883,
            "serial": "01P00A123456789",
            "access_code": "98765432",
            "model": "Bambu Lab P1S",
            "bambuddy_url": "",
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ip"] == "192.168.10.152"
    assert body["access_code_configured"] is True
    assert body["access_code_masked"] == "98****32"
    assert "98765432" not in r.text
    assert body["print_authorized"] is False
    secret_file = tmp_path / "Runtime/private/printer-lan.json"
    assert stat.S_IMODE(os.stat(secret_file).st_mode) == 0o600

    # Mock MQTT read-only telemetry response
    monkeypatch.setattr(
        lan_printer,
        "_fetch_mqtt_snapshot",
        lambda ip, port, code, serial="", timeout=4.5: {
            "serial": "01P00A123456789",
            "print": {
                "gcode_state": "RUNNING",
                "mc_percent": 42,
                "mc_remaining_time": 35,
                "nozzle_temper": 220.4,
                "bed_temper": 60.0,
                "subtask_name": "P001_v002.3mf",
                "ams": {
                    "ams": [
                        {
                            "id": "0",
                            "humidity": "2",
                            "temp": "26.5",
                            "tray": [
                                {"id": "0", "tray_type": "PLA", "tray_sub_brands": "PLA Basic", "tray_color": "FFFFFFFF", "remain": 80}
                            ],
                        }
                    ]
                },
            },
        },
    )

    t = client.post("/api/device/lan/test", headers=h, json={})
    assert t.status_code == 200
    tdata = t.json()
    assert tdata["ok"] is True
    assert tdata["print_authorized"] is False
    dev = client.get("/api/device").json()
    assert dev["state"] == "online"
    assert dev["connection_mode"] == "direct_lan"
    assert dev["printer"]["temperatures"]["nozzle"] == 220.4
    assert dev["printer"]["progress"] == 42
    assert len(dev["material_slots"]["modules"]) == 1
    ov = client.get("/api/overview")
    assert ov.status_code == 200
    assert ov.json()["device"]["state"] == "online"


def test_role_chat_function_calling_l1_l2_l3(client, tmp_path, monkeypatch):
    from printlab import filament_library, lan_printer

    (tmp_path / "AGENTS.md").write_text("# BambuLab\n", encoding="utf-8")
    (tmp_path / "Context").mkdir(parents=True, exist_ok=True)
    for name in ("profile.md", "taste.md", "lessons.md", "team.md", "workflow.md"):
        (tmp_path / "Context" / name).write_text(f"# {name}\n", encoding="utf-8")
    h = csrf_headers(client)
    assert client.put("/api/ai/config", headers=h, json={"api_key": "sk-test-tools-1234", "text_model": "gpt-4.1"}).status_code == 200

    # Seed one manual spool to test L3 confirmation deletion
    sp = filament_library.add_spool(material="PLA", color_hex="#22C55E", color_name="草绿", box_id="box-dry-a")["spool"]

    light_calls = []
    monkeypatch.setattr(
        lan_printer,
        "set_chamber_light",
        lambda on: (light_calls.append(on), {"chamber_light": "on" if on else "off", "printer_ip": "192.168.10.152"})[1],
    )

    rounds = [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {"id": "call_1", "type": "function", "function": {"name": "set_chamber_light", "arguments": '{"on": true}'}},
                {
                    "id": "call_2",
                    "type": "function",
                    "function": {
                        "name": "request_delete_filament_spool",
                        "arguments": json.dumps({"spool_id": sp["id"], "reason": "空盘清理"}),
                    },
                },
            ],
        },
        {
            "role": "assistant",
            "content": "已帮你打开机箱照明灯；删除料卷属于高风险操作，已在下方生成待确认卡片，请点击确认执行。",
        },
    ]

    def fake_tool_call(cfg, *, model, messages, tools, temperature=0.25):
        return rounds.pop(0), {"total_tokens": 120}

    monkeypatch.setattr(ai, "_chat_completion_with_tools", fake_tool_call)

    res = client.post("/api/ai/roles/sarah/message", headers=h, json={"message": "把灯打开，再删掉那卷草绿 PLA"})
    assert res.status_code == 200
    body = res.json()
    assert body["mutated"] is True
    assert light_calls == [True]
    last_msg = body["chat"]["messages"][-1]
    assert len(last_msg["tool_executions"]) == 2
    assert last_msg["tool_executions"][0]["level"] == "L2"
    assert last_msg["tool_executions"][1]["level"] == "L3"
    assert len(last_msg["pending_actions"]) == 1
    act = last_msg["pending_actions"][0]
    assert act["status"] == "pending"

    # Spool MUST still exist before user clicks confirm!
    assert any(s["id"] == sp["id"] for s in filament_library.view()["spools"])

    # Confirm L3 action via CSRF-protected endpoint
    conf = client.post(f"/api/ai/roles/sarah/actions/{act['id']}/confirm", headers=h, json={"confirm_bed_clear": False})
    assert conf.status_code == 200
    assert conf.json()["action"]["status"] == "executed"
    assert not any(s["id"] == sp["id"] for s in filament_library.view()["spools"])

    # Re-confirming must be rejected (single-use idempotency)
    assert client.post(f"/api/ai/roles/sarah/actions/{act['id']}/confirm", headers=h, json={}).status_code == 400




