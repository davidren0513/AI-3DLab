"""Web Studio post-model print preparation workflow.

Bridges a verified built model to real printing without bypassing safety:
1. Upload a Bambu Studio sliced `.gcode.3mf` -> validate real G-code & parse estimates into Print/J.../job.json.
2. Optionally upload the `.gcode.3mf` to the LAN printer's SD card over implicit FTPS (port 990) — file upload ONLY, never auto-starts printing.
3. Record physical acceptance review and optionally deduct actual filament usage from the local Filament Library.
"""
from __future__ import annotations

import base64
import datetime as dt
import ftplib
import html
import io
import os
import re
import socket
import ssl
import struct
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from . import core, filament_library, lan_printer, machine_profiles, web_slicer

MAX_3MF_BYTES = 120 * 1024 * 1024


def _load_stl_mesh(stl_path: Path) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """Load vertices & triangle indices from an STL file (uses trimesh if available, else pure-Python binary STL)."""
    try:
        import trimesh

        loaded = trimesh.load(str(stl_path), force="mesh")
        mesh = loaded.to_geometry() if isinstance(loaded, trimesh.Scene) else loaded
        verts = [(float(v[0]), float(v[1]), float(v[2])) for v in mesh.vertices]
        faces = [(int(f[0]), int(f[1]), int(f[2])) for f in mesh.faces]
        return verts, faces
    except ImportError:
        pass

    raw = stl_path.read_bytes()
    if len(raw) >= 84:
        tri_count = struct.unpack_from("<I", raw, 80)[0]
        if 84 + tri_count * 50 == len(raw):
            vmap: dict[tuple[float, float, float], int] = {}
            verts: list[tuple[float, float, float]] = []
            faces: list[tuple[int, int, int]] = []
            offset = 84
            for _ in range(tri_count):
                vals = struct.unpack_from("<12fH", raw, offset)
                offset += 50
                tri = []
                for idx in (3, 6, 9):
                    pt = (round(vals[idx], 5), round(vals[idx + 1], 5), round(vals[idx + 2], 5))
                    vi = vmap.get(pt)
                    if vi is None:
                        vi = len(verts)
                        vmap[pt] = vi
                        verts.append(pt)
                    tri.append(vi)
                faces.append((tri[0], tri[1], tri[2]))
            return verts, faces
    raise core.WorkflowError("无法读取 STL 模型数据，无法导出 3MF")


def _write_standard_3mf(
    verts: list[tuple[float, float, float]],
    faces: list[tuple[int, int, int]],
    dest_path: Path,
    *,
    title: str = "PrintLab Model",
) -> Path:
    """Write a standard 3MF 1.2.3 millimeter OPC package compatible with Bambu Studio."""
    safe_title = html.escape((title or "PrintLab Model")[:120], quote=True)
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        "</Types>\n"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Target="/3D/3dmodel.model" Id="rel0" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        "</Relationships>\n"
    )
    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>\n',
        '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n',
        f'  <metadata name="Title">{safe_title}</metadata>\n',
        '  <metadata name="Application">PrintLab Studio</metadata>\n',
        "  <resources>\n",
        f'    <object id="1" type="model" name="{safe_title}">\n',
        "      <mesh>\n",
        "        <vertices>\n",
    ]
    parts.extend(f'          <vertex x="{x:.5f}" y="{y:.5f}" z="{z:.5f}"/>\n' for x, y, z in verts)
    parts.append("        </vertices>\n        <triangles>\n")
    parts.extend(f'          <triangle v1="{a}" v2="{b}" v3="{c}"/>\n' for a, b, c in faces)
    parts.append(
        "        </triangles>\n"
        "      </mesh>\n"
        "    </object>\n"
        "  </resources>\n"
        "  <build>\n"
        '    <item objectid="1"/>\n'
        "  </build>\n"
        "</model>\n"
    )
    model_xml = "".join(parts).encode("utf-8")

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(".3mf.tmp")
    with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        z.writestr("_rels/.rels", rels.encode("utf-8"))
        z.writestr("3D/3dmodel.model", model_xml)
    tmp_path.replace(dest_path)
    return dest_path


def export_model_3mf(pid: str, *, revision: str | None = None) -> tuple[Path, str]:
    """Export a clean millimeter .3mf geometry file from Exports/<rev>/model.stl for Bambu Studio."""
    pp = core.project_path(pid)
    project = core.read_json(pp / "project.json")
    rev = revision or project.get("current_revision")
    if not rev:
        raise core.WorkflowError("该项目尚未生成模型版本，请先在 AI 设计台构建模型。")
    stl_path = core.safe_path(pp, f"Exports/{rev}/model.stl")
    out_path = core.safe_path(pp, f"Exports/{rev}/model.3mf", require_file=False)

    # Reuse cached Exports/<rev>/model.3mf if newer than model.stl
    if not out_path.is_file() or out_path.stat().st_mtime < stl_path.stat().st_mtime:
        verts, faces = _load_stl_mesh(stl_path)
        if not verts or not faces:
            raise core.WorkflowError("模型几何为空，无法导出 3MF")
        title = f"{project['id']}-{project.get('name') or 'model'}-{rev}"
        _write_standard_3mf(verts, faces, out_path, title=title)

    safe_proj = re.sub(r'[\\/:*?"<>|\s]+', "_", str(project.get("name") or "").strip()).strip("_")
    download_name = f"{project['id']}_{safe_proj}_{rev}.3mf" if safe_proj else f"{project['id']}_{rev}.3mf"
    return out_path, download_name


class _ImplicitFTPS(ftplib.FTP_TLS):
    """Implicit FTPS (TLS from connect) with TLS session reuse for Bambu Lab printers."""

    def connect(self, host="", port=990, timeout=-999, source_address=None):
        if host != "":
            self.host = host
        if port > 0:
            self.port = port
        if timeout != -999:
            self.timeout = timeout
        if source_address is not None:
            self.source_address = source_address
        self.af = socket.AF_INET
        raw = socket.create_connection((self.host, self.port), self.timeout, source_address=self.source_address)
        self.sock = self.context.wrap_socket(raw, server_hostname=self.host)
        self.file = self.sock.makefile("r", encoding=self.encoding)
        self.welcome = self.getresp()
        return self.welcome

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(conn, server_hostname=self.host, session=self.sock.session)
        return conn, size


def _parse_sliced_filaments(path: Path, plate: int = 1) -> list[dict]:
    rows = []
    try:
        with zipfile.ZipFile(path) as z:
            if "Metadata/slice_info.config" not in z.namelist():
                return []
            root = ET.fromstring(z.read("Metadata/slice_info.config"))
        plates = [
            p
            for p in root.findall(".//plate")
            if any(m.get("key") == "index" and m.get("value") == str(plate) for m in p.findall("metadata"))
        ]
        if not plates:
            return []
        for f in plates[0].findall(".//filament"):
            used_g = None
            try:
                used_g = round(float(f.attrib.get("used_g")), 2)
            except (TypeError, ValueError):
                pass
            rows.append(
                {
                    "id": int(f.attrib.get("id", len(rows) + 1)),
                    "type": f.attrib.get("type") or "",
                    "color": f.attrib.get("color") or "",
                    "used_g": used_g,
                    "tray_info_idx": f.attrib.get("tray_info_idx") or "",
                }
            )
    except (zipfile.BadZipFile, ET.ParseError, OSError, ValueError):
        return []
    return rows


def upload_sliced_3mf(
    pid: str,
    *,
    filename: str,
    data_base64: str,
    revision: str | None = None,
    plate: int = 1,
    note: str = "",
) -> dict:
    raw_b64 = (data_base64 or "").strip()
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    try:
        content = base64.b64decode(raw_b64, validate=True)
    except Exception as exc:
        raise core.WorkflowError("切片文件编码无效，请重新选择 .gcode.3mf 文件") from exc
    if not content or len(content) > MAX_3MF_BYTES:
        raise core.WorkflowError("切片文件大小需在 1B 到 120MB 之间")

    pp = core.project_path(pid)
    project = core.read_json(pp / "project.json")
    project_id = project["id"]
    rev = revision or project.get("current_revision") or "v001"
    orig_name = Path((filename or "sliced.gcode.3mf").strip()).name or "sliced.gcode.3mf"
    if not orig_name.lower().endswith(".3mf"):
        raise core.WorkflowError("请上传由 Bambu Studio 导出的已切片 .gcode.3mf 文件")

    with core.project_write_lock(pp):
        jid = "J" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        jd = core.safe_path(pp, f"Print/{jid}", require_file=False)
        jd.mkdir(parents=True, exist_ok=False)
        artifact_name = "sliced.gcode.3mf"
        artifact_path = jd / artifact_name
        artifact_path.write_bytes(content)

        try:
            core.validate_3mf(artifact_path, plate=plate)
            meta = core.slice_metadata(artifact_path, plate=plate)
        except core.WorkflowError:
            artifact_path.unlink(missing_ok=True)
            try:
                jd.rmdir()
            except OSError:
                pass
            raise

        filaments = _parse_sliced_filaments(artifact_path, plate=plate)
        preview_ok = web_slicer._extract_plate_preview(artifact_path, jd / f"plate_{plate}.png", plate=plate)
        sha = core.digest(artifact_path)
        now_iso = core.now()
        cfg = core.config()
        try:
            src_hashes = core.revision_files(pp, rev)
        except core.WorkflowError:
            src_hashes = None
        job = {
            "id": jid,
            "name": orig_name,
            "project_id": project_id,
            "revision": rev,
            "plate": plate,
            "artifact": artifact_name,
            "artifact_sha256": sha,
            "source_hashes": src_hashes,
            "profile_hashes": {},
            "printer_id": cfg.get("printer_id"),
            "bambuddy_url": cfg.get("bambuddy_url"),
            "mapping": {},
            "plate_preview": f"plate_{plate}.png" if preview_ok else None,
            "plate_preview_url": f"/api/files/{project_id}/Print/{jid}/plate_{plate}.png" if preview_ok else None,
            "original_filename": orig_name,
            "state": "awaiting_approval",
            "source": "web_studio_upload",
            "note": (note or "").strip(),
            "created_at": now_iso,
            "updated_at": now_iso,
            "filaments": filaments,
            "sd_upload": None,
            "dispatch_receipt": None,
            "print_authorized": False,
            **meta,
        }
        core.write_json(jd / "job.json", job)
        project["status"] = "sliced"
        project["updated_at"] = now_iso
        core.write_json(pp / "project.json", project)

    return {
        "project_id": project_id,
        "job": job,
        "download_url": f"/api/files/{project_id}/Print/{jid}/{artifact_name}",
        "print_authorized": False,
    }


def upload_job_to_printer_sd(pid: str, jid: str) -> dict:
    """Explicitly upload a sliced .gcode.3mf to the LAN printer SD card via FTPS (port 990).

    File upload ONLY: never triggers MQTT start-print commands.
    """
    cfg = lan_printer._read_raw_config()
    if not cfg.get("enabled") or not cfg.get("ip") or not (cfg.get("access_code") or "").strip():
        raise core.WorkflowError("请先在「设备 → 局域网直连配置」中配置打印机 IP 和 8 位局域网访问码")

    pp = core.project_path(pid)
    jd = core.job_path(pid, jid)
    job = core.read_json(jd / "job.json")
    artifact = core.safe_path(jd, job.get("artifact") or "")
    if job.get("artifact_sha256") != core.digest(artifact):
        raise core.WorkflowError("切片文件校验值已变更，拒绝上传")

    safe_rev = re.sub(r"[^A-Za-z0-9_-]+", "", str(job.get("revision") or "v001"))
    remote_name = f"{job['project_id']}_{safe_rev}_{jid}.gcode.3mf"

    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    ftps = _ImplicitFTPS(context=ctx)
    try:
        ftps.connect(cfg["ip"], 990, timeout=15)
        ftps.login("bblp", cfg["access_code"].strip())
        ftps.prot_p()
        with artifact.open("rb") as fh:
            ftps.storbinary(f"STOR /{remote_name}", fh)
        try:
            ftps.quit()
        except Exception:
            ftps.close()
    except Exception as exc:
        try:
            ftps.close()
        except Exception:
            pass
        raise core.WorkflowError(f"上传到打印机 SD 卡（{cfg['ip']}:990）失败：{exc}") from exc

    now_iso = core.now()
    receipt = {
        "uploaded": True,
        "started": False,
        "printer_ip": cfg["ip"],
        "remote_filename": remote_name,
        "artifact_sha256": job["artifact_sha256"],
        "uploaded_at": now_iso,
        "note": "仅上传切片文件至打印机 SD 卡，未自动启动打印；请在打印机屏幕或 Bambu Handy 确认清板后启动。",
    }
    with core.project_write_lock(pp):
        job["sd_upload"] = receipt
        job["updated_at"] = now_iso
        core.write_json(jd / "job.json", job)
    return {"job": job, "sd_upload": receipt, "print_authorized": False}


def start_print_job(
    pid: str,
    jid: str,
    *,
    confirm_bed_clear: bool,
    confirm_printer_model: str,
    confirm_job_sha256: str,
    use_ams: bool = True,
    ams_slot: int | None = None,
    bed_leveling: bool = True,
    timelapse: bool = False,
) -> dict:
    """User-confirmed direct LAN start print: FTPS upload (if needed) + MQTT project_file."""
    if confirm_bed_clear is not True:
        raise core.WorkflowError("请先核对打印板已清理并勾选安全确认后再启动打印。")

    pp = core.project_path(pid)
    jd = core.job_path(pid, jid)
    job = core.read_json(jd / "job.json")
    artifact = core.safe_path(jd, job.get("artifact") or "")
    actual_sha = core.digest(artifact)
    if job.get("artifact_sha256") != actual_sha:
        raise core.WorkflowError("切片文件校验值与记录不符，拒绝启动打印。")
    if (confirm_job_sha256 or "").strip() != actual_sha:
        raise core.WorkflowError("确认哈希与当前切片文件不匹配，请刷新页面重新确认。")

    live = lan_printer.device_status(force=True)
    if live.get("state") != "online":
        raise core.WorkflowError(f"打印机当前未在线（{live.get('message') or live.get('state')}），无法启动打印。")

    printer = live.get("printer") or {}
    live_model = printer.get("model") or "Bambu Lab P1S"
    if machine_profiles.model_id(confirm_printer_model) != machine_profiles.model_id(live_model):
        raise core.WorkflowError(f"确认机型（{confirm_printer_model}）与当前在线打印机（{live_model}）不一致。")

    gcode_state = str(printer.get("gcode_state") or printer.get("state") or "").upper()
    if gcode_state in {"RUNNING", "PREPARE", "PAUSE", "SLICING"}:
        raise core.WorkflowError(f"打印机当前正处于「{gcode_state}」状态，为防冲突拒绝覆盖下发新任务。")

    ams_mapping: list[int] = []
    if use_ams:
        modules = (live.get("material_slots") or {}).get("modules") or []
        valid_slots: dict[int, dict] = {}
        for m_idx, mod in enumerate(modules):
            for s in mod.get("slots") or []:
                snum = s.get("slot_number")
                if isinstance(snum, int) and snum >= 1:
                    gidx = m_idx * 4 + (snum - 1)
                    valid_slots[gidx] = s
        if not valid_slots:
            raise core.WorkflowError("未检测到在线的 AMS 供料槽位；如使用外挂料盘，请取消勾选「使用 AMS」。")
        if ams_slot is None or int(ams_slot) not in valid_slots:
            raise core.WorkflowError(
                f"所选 AMS 槽位（{ams_slot}）超出已连接硬件范围（可用索引：{sorted(valid_slots)}），已拦截以防打印机卡死。"
            )
        chosen_tray = valid_slots[int(ams_slot)]
        if chosen_tray.get("state") != "loaded":
            raise core.WorkflowError(f"所选 AMS 槽位 {int(ams_slot) + 1} 当前未装料，请更换为已装料槽位或先装料。")
        filament_count = max(1, len(job.get("filaments") or []))
        ams_mapping = [int(ams_slot)] * filament_count

    # Ensure file is uploaded to SD card with matching SHA
    sd = job.get("sd_upload") or {}
    if not (sd.get("uploaded") and sd.get("artifact_sha256") == actual_sha and sd.get("remote_filename")):
        sd_res = upload_job_to_printer_sd(pid, jid)
        sd = sd_res["sd_upload"]
        job = sd_res["job"]

    plate = int(job.get("plate") or 1)
    dispatch = lan_printer.send_start_print(
        remote_filename=sd["remote_filename"],
        plate=plate,
        use_ams=use_ams,
        ams_mapping=ams_mapping,
        bed_leveling=bed_leveling,
        timelapse=timelapse,
        subtask_name=job.get("name") or sd["remote_filename"],
    )

    now_iso = core.now()
    receipt = {
        **dispatch,
        "confirmed_by": "web_studio_user",
        "confirm_bed_clear": True,
        "confirm_printer_model": live_model,
        "artifact_sha256": actual_sha,
        "remote_filename": sd["remote_filename"],
    }
    with core.project_write_lock(pp):
        job["dispatch_receipt"] = receipt
        job["sd_upload"] = {**sd, "started": True, "started_at": now_iso}
        job["state"] = "submitted"
        job["print_authorized"] = True
        job["updated_at"] = now_iso
        core.write_json(jd / "job.json", job)

        project = core.read_json(pp / "project.json")
        project["status"] = "submitted"
        project["updated_at"] = now_iso
        core.write_json(pp / "project.json", project)

    return {
        "project_id": job["project_id"],
        "job": job,
        "dispatch_receipt": receipt,
        "print_authorized": True,
    }


def record_physical_review(
    pid: str,
    *,
    revision: str | None = None,
    outcome: str = "accepted",
    notes: str = "",
    spool_id: str | None = None,
    used_grams: float | None = None,
) -> dict:
    if outcome not in {"accepted", "needs_changes"}:
        raise core.WorkflowError("验收结果仅支持 accepted 或 needs_changes")
    notes_clean = (notes or "").strip()
    if not notes_clean:
        raise core.WorkflowError("请填写你的实物检查反馈（尺寸、装配、表面质感或问题）")

    pp = core.project_path(pid)
    project = core.read_json(pp / "project.json")
    project_id = project["id"]
    rev = revision or project.get("current_revision") or "未指定版本"
    now_iso = core.now()
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")

    deduction = None
    if spool_id and used_grams is not None and float(used_grams) > 0:
        deduction = filament_library.log_usage(
            spool_id,
            used_grams=float(used_grams),
            note=f"项目 {project_id} ({rev}) 实物打印消耗",
        )["spool"]

    md_lines = [
        f"# 实物验收记录 · {project_id} ({rev})",
        "",
        f"- 时间：{now_iso}",
        f"- 结论：{'验收通过（项目完结）' if outcome == 'accepted' else '需继续修改'}",
        f"- 关联版本：{rev}",
    ]
    if deduction:
        md_lines.append(
            f"- 耗材库联动扣减：{deduction['id']} {deduction['name']} 扣除 {float(used_grams):.1f} g（当前剩余 {deduction.get('remaining_grams')} g，状态 `{deduction.get('status')}`）"
        )
    md_lines += ["", "## 实物检查反馈", notes_clean, ""]
    rel_review = f"Review/physical-review-{rev}-{stamp}.md"

    with core.project_write_lock(pp):
        review_path = core.safe_path(pp, rel_review, require_file=False)
        review_path.parent.mkdir(parents=True, exist_ok=True)
        review_path.write_text("\n".join(md_lines), encoding="utf-8")
        project["status"] = "completed" if outcome == "accepted" else "designing"
        project["updated_at"] = now_iso
        core.write_json(pp / "project.json", project)

    return {
        "project_id": project_id,
        "status": project["status"],
        "review_path": rel_review,
        "deducted_spool": deduction,
        "print_authorized": False,
    }
