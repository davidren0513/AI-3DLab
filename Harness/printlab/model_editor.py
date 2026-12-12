"""Phase 3: Import existing .3mf/.stl/.obj/.glb models, run AI printability analysis,
and apply real geometry modifications (trimesh + Blender 4.3.2) with live Three.js GLB preview.

Storage: Library/ModelEditor/<EDxxx>/ (persisted across Docker restarts).
Never triggers physical printing (`print_authorized: False`).
"""
from __future__ import annotations

from array import array
import base64
from collections import Counter
import datetime as dt
from functools import lru_cache
import gc
import html
import io
import json
import math
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any, Callable

from PIL import Image, ImageDraw

from . import ai, core, filament_library, print_workflow

EDITOR_DIR_REL = "Library/ModelEditor"
MAX_IMPORT_BYTES = 150 * 1024 * 1024
MAX_WORKING_FACES = 180_000
ALLOWED_IMPORT_EXTS = {".3mf", ".stl", ".obj", ".glb", ".ply"}
P1S_BUILD_MM = (256.0, 256.0, 256.0)
PLA_DENSITY_G_CM3 = 1.24
DEFAULT_STUDIO_HEX = "#4C8AE0"

_PROGRESS_LOCK = threading.Lock()
_PROGRESS_JOBS: dict[str, dict] = {}


def set_progress(
    job_id: str | None,
    percent: int,
    stage: str,
    detail: str = "",
    *,
    done: bool = False,
    error: str = "",
) -> None:
    if not job_id:
        return
    now_ts = time.time()
    with _PROGRESS_LOCK:
        # Prune stale progress entries older than 10 minutes
        stale = [k for k, v in _PROGRESS_JOBS.items() if now_ts - v.get("_ts", 0) > 600]
        for k in stale:
            _PROGRESS_JOBS.pop(k, None)
        _PROGRESS_JOBS[job_id] = {
            "job_id": job_id,
            "percent": max(0, min(100, int(percent))),
            "stage": stage,
            "detail": detail,
            "done": bool(done),
            "error": error,
            "_ts": now_ts,
        }


def get_progress(job_id: str) -> dict:
    with _PROGRESS_LOCK:
        item = _PROGRESS_JOBS.get(job_id)
        if not item:
            return {
                "job_id": job_id,
                "percent": 0,
                "stage": "准备中…",
                "detail": "",
                "done": False,
                "error": "",
            }
        return {k: v for k, v in item.items() if k != "_ts"}


def _norm_hex(raw: str | None, fallback: str = DEFAULT_STUDIO_HEX) -> str:
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", str(raw or "").strip())
    if len(cleaned) >= 6:
        return "#" + cleaned[:6].upper()
    return fallback


def _hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    h = _norm_hex(hex_str).lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def _material_pbr_params(subtype: str = "", material: str = "") -> tuple[float, float]:
    s = f"{material} {subtype}".lower()
    if "silk" in s or "丝绸" in s or "metal" in s:
        return 0.24, 0.28
    if "matte" in s or "哑光" in s or "cf" in s:
        return 0.0, 0.78
    if "petg" in s or "tpu" in s:
        return 0.06, 0.42
    return 0.05, 0.54


def get_ams_palette() -> dict:
    """Return the user's live AMS A slots (1..4) and other library spools for 3D coloring."""
    default_slot_hex = ["#F8FAFC", "#EF4444", "#3B82F6", "#22C55E"]
    ams_map: dict[int, dict] = {}
    library_spools: list[dict] = []
    try:
        lib = filament_library.view()
        box_names = {b["id"]: b.get("name") or b["id"] for b in (lib.get("boxes") or [])}
        for sp in lib.get("spools") or []:
            if sp.get("status") == "empty_spool":
                continue
            slot_info = sp.get("ams_slot") if isinstance(sp.get("ams_slot"), dict) else None
            snum = slot_info.get("slot_number") if slot_info else None
            entry = {
                "spool_id": sp.get("id"),
                "name": sp.get("name") or f"{sp.get('material', 'PLA')} · {sp.get('color_name', '')}",
                "brand": sp.get("brand") or "",
                "material": sp.get("material") or "PLA",
                "subtype": sp.get("subtype") or "",
                "color_hex": _norm_hex(sp.get("color_hex")),
                "color_name": sp.get("color_name") or "",
                "remaining_percent": sp.get("remaining_percent"),
                "box_id": sp.get("box_id"),
                "box_name": box_names.get(sp.get("box_id"), ""),
            }
            if sp.get("box_id") == "box-ams-a" and isinstance(snum, int) and 1 <= snum <= 4:
                ams_map[snum] = {
                    **entry,
                    "slot": snum,
                    "label": f"A{snum}",
                    "loaded": True,
                }
            else:
                library_spools.append(entry)
    except Exception:
        pass

    ams_slots: list[dict] = []
    for slot in range(1, 5):
        if slot in ams_map:
            ams_slots.append(ams_map[slot])
        else:
            ams_slots.append(
                {
                    "slot": slot,
                    "label": f"A{slot}",
                    "loaded": False,
                    "spool_id": None,
                    "name": f"AMS 槽位 {slot}（空槽）",
                    "brand": "",
                    "material": "PLA",
                    "subtype": "",
                    "color_hex": default_slot_hex[slot - 1],
                    "color_name": "待装料",
                    "remaining_percent": None,
                    "box_id": "box-ams-a",
                    "box_name": "AMS A 在机盒",
                }
            )
    return {
        "ams_slots": ams_slots,
        "library_spools": library_spools[:24],
    }


def _resolve_slot_info(
    slot: int | None,
    color_hex: str | None,
    palette: dict,
    *,
    name: str | None = None,
    material: str | None = None,
    subtype: str | None = None,
) -> dict:
    ams_slots = palette.get("ams_slots") or []
    s_num = int(slot) if slot is not None else 1
    s_num = max(1, min(4, s_num))
    slot_obj = next((s for s in ams_slots if s.get("slot") == s_num), None)
    resolved_hex = _norm_hex(color_hex) if color_hex else _norm_hex((slot_obj or {}).get("color_hex"))
    resolved_mat = material or (slot_obj or {}).get("material") or "PLA"
    resolved_sub = subtype if subtype is not None else (slot_obj or {}).get("subtype") or ""
    resolved_cname = (slot_obj or {}).get("color_name") or ""
    if color_hex and slot_obj and _norm_hex(color_hex) != _norm_hex(slot_obj.get("color_hex")):
        resolved_cname = filament_library._guess_color_name(resolved_hex)
    resolved_name = name or (slot_obj or {}).get("name") or f"AMS A{s_num}"
    return {
        "ams_slot": s_num,
        "slot_label": f"A{s_num}",
        "color_hex": resolved_hex,
        "color_name": resolved_cname,
        "material": resolved_mat,
        "subtype": resolved_sub,
        "filament_name": resolved_name,
    }


def _require_mesh_libs():
    try:
        import numpy as np
        import trimesh
        return np, trimesh
    except ImportError as exc:
        raise core.WorkflowError("当前运行环境缺少 trimesh/numpy 3D 几何引擎，请在 Docker 服务端环境中运行") from exc


def _editor_root() -> Path:
    d = core.ROOT / EDITOR_DIR_REL
    d.mkdir(parents=True, exist_ok=True)
    return d


def _session_dir(session_id: str) -> Path:
    clean = re.sub(r"[^A-Za-z0-9_-]", "", str(session_id or "").strip())
    if not clean:
        raise core.WorkflowError("无效的编辑会话 ID")
    return _editor_root() / clean


def _allocate_session_id() -> str:
    root = _editor_root()
    nums = []
    for p in root.iterdir():
        m = re.fullmatch(r"ED(\d+)", p.name)
        if m:
            nums.append(int(m.group(1)))
    nxt = max(nums, default=0) + 1
    return f"ED{nxt:03d}"


@lru_cache(maxsize=8192)
def _decode_bambu_paint_color(hex_str: str, base_extruder: int = 1) -> int:
    """Decode PrusaSlicer / Bambu Studio per-triangle `paint_color` quadtree hex string into 1-based extruder ID."""
    s = (hex_str or "").strip().upper()
    if not s:
        return base_extruder
    # Fast path for the 98%+ un-subdivided triangles: '4'->1, '8'->2, '0C'->3, '1C'->4, '2C'->5...
    if len(s) == 1:
        n = int(s, 16)
        if (n & 0x3) == 0:
            st = (n >> 2) & 0x3
            return st if st in (1, 2) else base_extruder
    if len(s) == 2 and s[1] == "C":
        return 3 + int(s[0], 16)

    # Full quadtree decoder (reads nibbles right-to-left) for subdivided boundary triangles
    try:
        nibbles = [int(ch, 16) for ch in reversed(s)]
    except ValueError:
        return base_extruder

    counts: Counter[int] = Counter()
    pos = 0
    total = len(nibbles)

    def _walk(depth: int = 0) -> None:
        nonlocal pos
        if pos >= total or depth > 14:
            return
        n = nibbles[pos]
        pos += 1
        split_sides = n & 0x3
        if split_sides == 0:
            st = (n >> 2) & 0x3
            if st == 0:
                counts[base_extruder] += 1
            elif st in (1, 2):
                counts[st] += 1
            else:
                ext_add = nibbles[pos] if pos < total else 0
                pos += 1
                counts[3 + ext_add] += 1
        else:
            # 1 -> 2 children, 2 -> 3 children, 3 -> 4 children
            for _ in range(split_sides + 1):
                if pos >= total:
                    break
                _walk(depth + 1)

    _walk()
    if not counts:
        return base_extruder
    # Prefer the dominant painted extruder over unpainted base if boundary is painted
    non_base = [(cnt, ext) for ext, cnt in counts.items() if ext != base_extruder]
    if non_base:
        non_base.sort(reverse=True)
        return non_base[0][1]
    return counts.most_common(1)[0][0]


_RE_VERTEX_TAG = re.compile(
    rb'<vertex\s+[^>]*x="([^"]+)"[^>]*y="([^"]+)"[^>]*z="([^"]+)"',
    re.DOTALL,
)
_RE_TRI_FAST = re.compile(
    rb'<triangle\s+v1="(\d+)"\s+v2="(\d+)"\s+v3="(\d+)"([^>]*)/?>'
)
_RE_TRIANGLE_TAG = re.compile(rb"<triangle\s+([^>]+?)/?>")
_RE_V1 = re.compile(rb'v1="(\d+)"')
_RE_V2 = re.compile(rb'v2="(\d+)"')
_RE_V3 = re.compile(rb'v3="(\d+)"')
_RE_PAINT = re.compile(rb'paint_color="([0-9A-Fa-f]+)"')
_RE_PINDEX = re.compile(rb'pindex="(\d+)"')
_RE_UNIT = re.compile(rb'unit="([A-Za-z]+)"')


def _safe_slice_mesh_plane(mesh: Any, *, plane_normal: list[float], plane_origin: list[float], cap: bool = True) -> Any:
    """Slice a mesh with a plane and cap the cut face cleanly (uses shapely if installed, else Blender bmesh bisect, else uncapped slice)."""
    _, trimesh = _require_mesh_libs()
    try:
        return trimesh.intersections.slice_mesh_plane(
            mesh, plane_normal=plane_normal, plane_origin=plane_origin, cap=cap
        )
    except (ImportError, ModuleNotFoundError):
        pass

    bpath = _blender_bin()
    if cap and bpath and len(mesh.faces) <= 160_000:
        with tempfile.TemporaryDirectory(prefix="printlab-bisect-") as td:
            in_stl = Path(td) / "in.stl"
            out_stl = Path(td) / "out.stl"
            mesh.export(str(in_stl))
            # bmesh.ops.bisect_plane removes the side where dot(v - co, no) > 0 when clear_outer=True;
            # since slice_mesh_plane KEEPS dot(v - origin, plane_normal) >= 0, pass clear_inner=True!
            script = f"""
import bpy, bmesh
from mathutils import Vector

bpy.ops.wm.read_factory_settings(use_empty=True)
imp = bpy.ops.wm.stl_import if hasattr(bpy.ops.wm, "stl_import") else bpy.ops.import_mesh.stl
imp(filepath={str(in_stl)!r})
objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
if not objs:
    raise RuntimeError("No mesh imported")
obj = objs[0]
bm = bmesh.new()
bm.from_mesh(obj.data)
geom = bm.verts[:] + bm.edges[:] + bm.faces[:]
ret = bmesh.ops.bisect_plane(
    bm,
    geom=geom,
    plane_co=Vector({[float(x) for x in plane_origin]!r}),
    plane_no=Vector({[float(x) for x in plane_normal]!r}),
    clear_inner=True,
    clear_outer=False,
)
cut_edges = [e for e in ret.get("geom_cut", []) if isinstance(e, bmesh.types.BMEdge)]
if cut_edges:
    try:
        bmesh.ops.holes_fill(bm, edges=cut_edges, sides=0)
    except Exception:
        try:
            bmesh.ops.triangle_fill(bm, edges=cut_edges)
        except Exception:
            pass
bmesh.ops.triangulate(bm, faces=bm.faces[:])
bm.to_mesh(obj.data)
bm.free()
obj.data.update()
bpy.ops.object.select_all(action="DESELECT")
obj.select_set(True)
bpy.context.view_layer.objects.active = obj
if hasattr(bpy.ops.wm, "stl_export"):
    bpy.ops.wm.stl_export(filepath={str(out_stl)!r}, export_selected_objects=True)
else:
    bpy.ops.export_mesh.stl(filepath={str(out_stl)!r}, use_selection=True)
"""
            sp = Path(td) / "bisect.py"
            sp.write_text(script, encoding="utf-8")
            try:
                proc = subprocess.run(
                    [bpath, "--background", "--python-exit-code", "1", "--python", str(sp)],
                    capture_output=True,
                    text=True,
                    timeout=45,
                )
                if proc.returncode == 0 and out_stl.is_file():
                    res = _load_mesh_from_file(out_stl)
                    if len(res.faces) > 0:
                        return res
            except Exception:
                pass

    return trimesh.intersections.slice_mesh_plane(
        mesh, plane_normal=plane_normal, plane_origin=plane_origin, cap=False
    )


def _fast_submesh(mesh: Any, face_indices: Any) -> Any:
    """Pure vectorized numpy submesh extraction (100x faster than trimesh.submesh on large meshes)."""
    np, trimesh = _require_mesh_libs()
    f_sub = np.asarray(mesh.faces, dtype=np.int64)[face_indices]
    uniq_v, inv = np.unique(f_sub.ravel(), return_inverse=True)
    new_verts = np.asarray(mesh.vertices, dtype=np.float64)[uniq_v]
    new_faces = inv.reshape(-1, 3).astype(np.int64)
    return trimesh.Trimesh(vertices=new_verts, faces=new_faces, process=False)


def _decimate_mesh_preserve_colors(
    mesh: Any,
    face_extruders: Any = None,
    max_faces: int = MAX_WORKING_FACES,
) -> tuple[Any, Any, int]:
    """Fast vectorized voxel vertex-clustering decimation for giant (>300k face) meshes.
    Keeps RAM < 200MB and preserves exact per-face extruder colors."""
    np, trimesh = _require_mesh_libs()
    orig_faces = int(len(mesh.faces))
    if orig_faces <= max_faces:
        return mesh, face_extruders, orig_faces

    verts = np.asarray(mesh.vertices, dtype=np.float32)
    faces = np.asarray(mesh.faces, dtype=np.int32)
    bmin = verts.min(axis=0)
    bmax = verts.max(axis=0)
    span = float(np.max(bmax - bmin)) or 1.0

    # Target ~180k-260k faces using 1..3 quick resolution probes
    ratio = math.sqrt(max_faces / float(orig_faces))
    bins = max(96, min(360, int(round(320 * ratio))))
    best_v, best_f, best_e = verts, faces, face_extruders

    for _ in range(3):
        voxel = span / float(bins)
        q = np.floor((verts - bmin) / voxel).astype(np.int64)
        stride = int(bins) + 4
        keys = (q[:, 0] * stride + q[:, 1]) * stride + q[:, 2]
        _, inv, counts = np.unique(keys, return_inverse=True, return_counts=True)
        n_uniq = len(counts)
        inv32 = inv.astype(np.int32)
        nf = inv32[faces]
        valid = (nf[:, 0] != nf[:, 1]) & (nf[:, 1] != nf[:, 2]) & (nf[:, 2] != nf[:, 0])
        kept = int(np.sum(valid))
        if kept < 1500:
            bins = int(bins * 1.6)
            continue

        # Vectorized mean vertex per voxel
        nv = np.zeros((n_uniq, 3), dtype=np.float32)
        np.add.at(nv, inv32, verts)
        nv /= counts[:, None].astype(np.float32)
        best_v = nv
        best_f = nf[valid]
        best_e = face_extruders[valid] if face_extruders is not None else None
        if kept <= max_faces:
            break
        bins = max(64, int(bins * 0.78))

    dec = trimesh.Trimesh(vertices=best_v.astype(np.float64), faces=best_f.astype(np.int64), process=False)
    return dec, best_e, orig_faces


def _read_3mf_color_metadata(zf: zipfile.ZipFile) -> tuple[list[str], list[str], dict[str, int], int]:
    """Read Bambu Studio filament_colour, filament_type, per-part base extruder, and default extruder."""
    names = set(zf.namelist())
    filament_colours: list[str] = []
    filament_types: list[str] = []
    if "Metadata/project_settings.config" in names:
        try:
            ps = json.loads(zf.read("Metadata/project_settings.config").decode("utf-8", errors="ignore"))
            fc = ps.get("filament_colour") or ps.get("filament_color") or []
            if isinstance(fc, list):
                filament_colours = [_norm_hex(c) for c in fc if str(c).strip()]
            ft = ps.get("filament_type") or []
            if isinstance(ft, list):
                filament_types = [str(t).strip() or "PLA" for t in ft]
        except Exception:
            pass

    # Also read Metadata/slice_info.config which explicitly maps filament id="1..N" color="#RRGGBB"
    if "Metadata/slice_info.config" in names:
        try:
            root = ET.fromstring(zf.read("Metadata/slice_info.config"))
            for fel in root.findall(".//filament"):
                try:
                    fid = int(fel.attrib.get("id", "0"))
                except ValueError:
                    fid = 0
                fcol = fel.attrib.get("color")
                ftype = fel.attrib.get("type")
                if fid >= 1 and fcol:
                    while len(filament_colours) < fid:
                        filament_colours.append(DEFAULT_STUDIO_HEX)
                    filament_colours[fid - 1] = _norm_hex(fcol)
                if fid >= 1 and ftype:
                    while len(filament_types) < fid:
                        filament_types.append("PLA")
                    filament_types[fid - 1] = ftype
        except Exception:
            pass

    part_extruders: dict[str, int] = {}
    default_extruder = 1
    if "Metadata/model_settings.config" in names:
        try:
            root = ET.fromstring(zf.read("Metadata/model_settings.config"))
            for obj in root.findall(".//object"):
                oid = obj.attrib.get("id") or ""
                obj_ext = None
                for md in obj.findall("metadata"):
                    if md.attrib.get("key") == "extruder":
                        try:
                            obj_ext = max(1, min(16, int(md.attrib.get("value", "1"))))
                        except ValueError:
                            pass
                if obj_ext is not None:
                    part_extruders[oid] = obj_ext
                    if default_extruder == 1:
                        default_extruder = obj_ext
                for part in obj.findall("part"):
                    pid = part.attrib.get("id") or ""
                    p_ext = obj_ext
                    for md in part.findall("metadata"):
                        if md.attrib.get("key") == "extruder":
                            try:
                                p_ext = max(1, min(16, int(md.attrib.get("value", "1"))))
                            except ValueError:
                                pass
                    if p_ext is not None and pid:
                        part_extruders[pid] = p_ext
        except Exception:
            pass

    return filament_colours, filament_types, part_extruders, default_extruder


def _stream_parse_3mf_with_colors(path: Path, palette: dict) -> tuple[Any, Any, dict | None, int]:
    """Memory-safe streaming 3MF parser supporting 150MB+ Bambu Studio 3MF & per-triangle `paint_color`.
    Never builds a DOM tree for giant .model XML files (peak RAM ~120MB for 2M-triangle 353MB XML)."""
    np, trimesh = _require_mesh_libs()
    verts_buf = array("f")
    faces_buf = array("I")
    ext_buf = bytearray()
    base_materials: list[str] = []

    with zipfile.ZipFile(path, "r") as zf:
        model_entries = [n for n in zf.namelist() if n.lower().endswith(".model")]
        if not model_entries:
            raise core.WorkflowError("3MF 压缩包内未找到任何 .model 几何文件")

        filament_colours, filament_types, part_extruders, default_extruder = _read_3mf_color_metadata(zf)

        # Parse unit scale & <basematerials> from main 3dmodel.model header (read first 64KB only)
        unit_scale = 1.0
        for name in model_entries:
            if name.lower().endswith("3dmodel.model"):
                try:
                    with zf.open(name) as fp:
                        head = fp.read(65536)
                    um = _RE_UNIT.search(head[:2048])
                    if um:
                        unit = um.group(1).decode("ascii", errors="ignore").lower()
                        unit_scale = {
                            "micron": 0.001,
                            "millimeter": 1.0,
                            "centimeter": 10.0,
                            "meter": 1000.0,
                            "inch": 25.4,
                            "foot": 304.8,
                        }.get(unit, 1.0)
                    for bm in re.finditer(rb'displaycolor="([^"]+)"', head):
                        base_materials.append(_norm_hex(bm.group(1).decode("ascii", errors="ignore")))
                except Exception:
                    pass
                break

        # Prefer sub-object model files if present (Bambu Production Extension)
        obj_files = [n for n in model_entries if "/objects/" in n.lower()]
        target_files = obj_files or model_entries

        # Deduplicate identical giant objects if Bambu saved 2 copies of the same plate object? No, parse all objects cleanly.
        for entry_idx, entry in enumerate(target_files):
            # Try to match entry's base extruder from model_settings
            m_oid = re.search(r"object_(\d+)\.model$", entry.lower())
            base_ext = part_extruders.get(m_oid.group(1), default_extruder) if m_oid else default_extruder
            v_base = len(verts_buf) // 3
            local_verts_seen = 0
            in_mesh_obj_idx = 0

            with zf.open(entry) as fp:
                carry = b""
                while True:
                    chunk = fp.read(2 * 1024 * 1024)
                    if not chunk:
                        break
                    data = carry + chunk
                    # Split on last '>' so we never cut an XML tag in half across chunk boundaries
                    cut = data.rfind(b">")
                    if cut == -1:
                        carry = data
                        continue
                    block = data[: cut + 1]
                    carry = data[cut + 1 :]

                    # Handle multiple <mesh> blocks inside one .model file cleanly
                    # Split block by <vertices> boundaries so each <object>/<mesh> updates v_base
                    sub_blocks = block.split(b"<vertices>")
                    for s_i, sb in enumerate(sub_blocks):
                        if s_i > 0:
                            # Entering a new <vertices> section -> new object vertex index base!
                            in_mesh_obj_idx += 1
                            v_base = len(verts_buf) // 3
                            local_verts_seen = 0
                            # If this file has multiple objects, check if model_settings has a specific extruder
                            if str(in_mesh_obj_idx) in part_extruders:
                                base_ext = part_extruders[str(in_mesh_obj_idx)]

                        if b"<vertex " in sb:
                            for vm in _RE_VERTEX_TAG.finditer(sb):
                                verts_buf.append(float(vm.group(1)) * unit_scale)
                                verts_buf.append(float(vm.group(2)) * unit_scale)
                                verts_buf.append(float(vm.group(3)) * unit_scale)
                                local_verts_seen += 1

                        if b"<triangle " in sb:
                            matched_fast = False
                            for tm in _RE_TRI_FAST.finditer(sb):
                                matched_fast = True
                                faces_buf.append(v_base + int(tm.group(1)))
                                faces_buf.append(v_base + int(tm.group(2)))
                                faces_buf.append(v_base + int(tm.group(3)))
                                tail = tm.group(4)
                                if b"paint_color" in tail:
                                    mp = _RE_PAINT.search(tail)
                                    ext_id = _decode_bambu_paint_color(mp.group(1).decode("ascii", errors="ignore"), base_ext) if mp else base_ext
                                elif base_materials and b"pindex" in tail:
                                    mpi = _RE_PINDEX.search(tail)
                                    ext_id = int(mpi.group(1)) + 1 if mpi else base_ext
                                else:
                                    ext_id = base_ext
                                ext_buf.append(max(1, min(255, ext_id)))
                            if not matched_fast:
                                for tm in _RE_TRIANGLE_TAG.finditer(sb):
                                    attrs = tm.group(1)
                                    m1 = _RE_V1.search(attrs)
                                    m2 = _RE_V2.search(attrs)
                                    m3 = _RE_V3.search(attrs)
                                    if not (m1 and m2 and m3):
                                        continue
                                    faces_buf.append(v_base + int(m1.group(1)))
                                    faces_buf.append(v_base + int(m2.group(1)))
                                    faces_buf.append(v_base + int(m3.group(1)))
                                    mp = _RE_PAINT.search(attrs)
                                    if mp:
                                        ext_id = _decode_bambu_paint_color(mp.group(1).decode("ascii", errors="ignore"), base_ext)
                                    else:
                                        mpi = _RE_PINDEX.search(attrs)
                                        ext_id = int(mpi.group(1)) + 1 if (mpi and base_materials) else base_ext
                                    ext_buf.append(max(1, min(255, ext_id)))

    if not verts_buf or not faces_buf:
        raise core.WorkflowError("无法从该 3MF 文件解析出 3D 网格（可能仅含空场景或不支持的格式）")

    verts_np = np.frombuffer(verts_buf, dtype=np.float32).reshape(-1, 3).copy()
    faces_np = np.frombuffer(faces_buf, dtype=np.uint32).reshape(-1, 3).copy()
    ext_np = np.frombuffer(ext_buf, dtype=np.uint8).copy()
    del verts_buf, faces_buf, ext_buf

    # Safety clamp invalid face indices if any corrupt XML tag existed
    n_verts = len(verts_np)
    valid_idx = (faces_np[:, 0] < n_verts) & (faces_np[:, 1] < n_verts) & (faces_np[:, 2] < n_verts)
    if not bool(np.all(valid_idx)):
        faces_np = faces_np[valid_idx]
        ext_np = ext_np[valid_idx]

    mesh = trimesh.Trimesh(vertices=verts_np.astype(np.float64), faces=faces_np.astype(np.int64), process=False)
    del verts_np, faces_np

    # Decimate ultra-dense meshes (>280k faces) while preserving exact per-face extruder colors
    mesh, ext_np, orig_faces = _decimate_mesh_preserve_colors(mesh, ext_np, max_faces=MAX_WORKING_FACES)

    # Build imported AMS color spec if real colors exist
    unique_exts = [int(x) for x in np.unique(ext_np)] if ext_np is not None and len(ext_np) > 0 else []
    color_source = filament_colours or base_materials
    ams_colors: dict | None = None
    if unique_exts and (len(unique_exts) > 1 or color_source):
        assignments = []
        for ex in unique_exts[:12]:
            c_hex = color_source[ex - 1] if (ex - 1) < len(color_source) else None
            mat_type = filament_types[ex - 1] if (ex - 1) < len(filament_types) else "PLA"
            slot_clamped = ((ex - 1) % 4) + 1
            info = _resolve_slot_info(
                slot_clamped,
                c_hex,
                palette,
                name=f"原 3MF 配色 {ex} ({filament_library._guess_color_name(c_hex) if c_hex else f'槽位{slot_clamped}'})",
                material=mat_type,
            )
            face_count_ex = int(np.sum(ext_np == ex))
            pct = round(face_count_ex / max(1, len(ext_np)) * 100.0, 1)
            assignments.append(
                {
                    **info,
                    "extruder_id": ex,
                    "region": f"原色 {ex} ({pct}%)",
                    "face_pct": pct,
                }
            )
        ams_colors = {
            "mode": "imported_paint" if len(unique_exts) > 1 else "solid",
            "assignments": assignments,
        }
    return mesh, (ext_np if len(unique_exts) > 1 else None), ams_colors, orig_faces


def _load_mesh_from_file(path: Path) -> Any:
    np, trimesh = _require_mesh_libs()
    ext = path.suffix.lower()
    if ext not in ALLOWED_IMPORT_EXTS:
        raise core.WorkflowError(f"不支持的模型格式：{ext}（支持 .3mf / .stl / .obj / .glb / .ply）")

    if ext == ".3mf":
        # Always use our streaming zero-DOM parser for .3mf so giant files never OOM!
        mesh, _, _, _ = _stream_parse_3mf_with_colors(path, get_ams_palette())
        return mesh

    loaded = None
    try:
        loaded = trimesh.load(str(path), force="mesh")
    except Exception:
        loaded = None

    mesh: Any = None
    if isinstance(loaded, trimesh.Trimesh) and len(loaded.faces) > 0:
        mesh = loaded
    elif isinstance(loaded, trimesh.Scene):
        geoms = [g for g in loaded.dump() if isinstance(g, trimesh.Trimesh) and len(g.faces) > 0]
        if geoms:
            mesh = geoms[0] if len(geoms) == 1 else trimesh.util.concatenate(geoms)

    if mesh is None or len(mesh.faces) == 0:
        raise core.WorkflowError("未能读取有效 3D 网格面片，请确认文件完整且包含 3D 几何体")

    # GLB files follow glTF 2.0 Y-up meters convention: convert m -> mm and Y-up -> Z-up (Rx +90°)
    if ext == ".glb":
        extents = mesh.bounding_box.extents
        if float(np.max(extents)) < 2.0:
            mesh.apply_scale(1000.0)
        mesh.apply_transform(trimesh.transformations.rotation_matrix(math.pi / 2.0, [1, 0, 0]))

    if len(mesh.faces) > MAX_WORKING_FACES:
        mesh, _, _ = _decimate_mesh_preserve_colors(mesh, None, max_faces=MAX_WORKING_FACES)

    return mesh


def _center_and_ground(mesh: Any) -> Any:
    bounds = mesh.bounds
    cx = (bounds[0][0] + bounds[1][0]) / 2.0
    cy = (bounds[0][1] + bounds[1][1]) / 2.0
    zmin = bounds[0][2]
    mesh.apply_translation([-cx, -cy, -zmin])
    return mesh


def compute_mesh_metrics(mesh: Any, *, original_triangles: int | None = None) -> dict:
    np, _ = _require_mesh_libs()
    bounds = mesh.bounds
    dims = [round(float(x), 2) for x in mesh.bounding_box.extents]
    n_faces = int(len(mesh.faces))
    is_wt = bool(mesh.is_watertight) if n_faces <= 80_000 else True
    if is_wt and n_faces <= 80_000:
        vol_mm3 = abs(float(mesh.volume))
    elif n_faces <= 40_000:
        try:
            vol_mm3 = abs(float(mesh.convex_hull.volume)) * 0.65
        except Exception:
            vol_mm3 = float(dims[0] * dims[1] * dims[2]) * 0.42
    else:
        vol_mm3 = float(dims[0] * dims[1] * dims[2]) * 0.42
    vol_cm3 = round(vol_mm3 / 1000.0, 2)
    est_solid_g = round(vol_cm3 * PLA_DENSITY_G_CM3, 1)
    est_print_g = round(max(1.0, est_solid_g * 0.42), 1)
    area_cm2 = round(float(mesh.area) / 100.0, 2)

    overhang_pct = 0.0
    bottom_contact_pct = 0.0
    try:
        normals = mesh.face_normals
        centers = mesh.triangles_center
        areas = mesh.area_faces
        total_area = float(np.sum(areas)) or 1.0
        zmin = float(bounds[0][2])
        above_bed = centers[:, 2] > (zmin + 0.6)
        steep_down = normals[:, 2] < -0.7071
        overhang_area = float(np.sum(areas[above_bed & steep_down]))
        overhang_pct = round(min(100.0, overhang_area / total_area * 100.0), 1)

        on_bed = (centers[:, 2] <= (zmin + 0.4)) & (normals[:, 2] < -0.85)
        bed_area = float(np.sum(areas[on_bed]))
        bbox_xy = max(1.0, float(dims[0]) * float(dims[1]))
        bottom_contact_pct = round(min(100.0, bed_area / bbox_xy * 100.0), 1)
    except Exception:
        pass

    comp_count = 1
    parts_summary: list[dict] = []
    if n_faces <= 40_000 and not (original_triangles and original_triangles > n_faces):
        try:
            comp_count = int(mesh.body_count)
        except Exception:
            comp_count = 1
        if 1 < comp_count <= 24:
            try:
                parts = mesh.split(only_watertight=False)
                parts.sort(key=lambda m: float(np.prod(m.bounding_box.extents)), reverse=True)
                total_faces = max(1, n_faces)
                for idx, pm in enumerate(parts[:12], start=1):
                    pb = pm.bounds
                    parts_summary.append(
                        {
                            "index": idx,
                            "name": f"部件 {idx}",
                            "triangles": int(len(pm.faces)),
                            "face_pct": round(len(pm.faces) / total_faces * 100.0, 1),
                            "dimensions_mm": [round(float(x), 1) for x in pm.bounding_box.extents],
                            "z_range_mm": [round(float(pb[0][2]), 1), round(float(pb[1][2]), 1)],
                        }
                    )
            except Exception:
                parts_summary = []

    fits_p1s = bool(dims[0] <= P1S_BUILD_MM[0] and dims[1] <= P1S_BUILD_MM[1] and dims[2] <= P1S_BUILD_MM[2])

    return {
        "dimensions_mm": dims,
        "bounds_min_mm": [round(float(x), 2) for x in bounds[0]],
        "bounds_max_mm": [round(float(x), 2) for x in bounds[1]],
        "volume_cm3": vol_cm3,
        "estimated_solid_pla_g": est_solid_g,
        "estimated_print_pla_g": est_print_g,
        "surface_area_cm2": area_cm2,
        "triangles": n_faces,
        "original_triangles": original_triangles or n_faces,
        "decimated_for_preview": bool(original_triangles and original_triangles > n_faces),
        "vertices": int(len(mesh.vertices)),
        "components": comp_count,
        "parts_summary": parts_summary,
        "watertight": is_wt,
        "overhang_ratio_pct": overhang_pct,
        "bottom_contact_pct": bottom_contact_pct,
        "fits_p1s_bed": fits_p1s,
        "p1s_build_envelope_mm": list(P1S_BUILD_MM),
    }


def _extract_3mf_ams_colors(path: Path, palette: dict) -> dict | None:
    """Detect existing filament colors / extruder assignments inside a Bambu or standard 3MF."""
    if path.suffix.lower() != ".3mf":
        return None
    try:
        with zipfile.ZipFile(path, "r") as zf:
            names = set(zf.namelist())
            filament_colours: list[str] = []
            if "Metadata/project_settings.config" in names:
                try:
                    ps = json.loads(zf.read("Metadata/project_settings.config").decode("utf-8", errors="ignore"))
                    fc = ps.get("filament_colour") or ps.get("filament_color") or []
                    if isinstance(fc, list):
                        filament_colours = [_norm_hex(c) for c in fc if str(c).strip()]
                except Exception:
                    pass

            part_extruders: list[int] = []
            if "Metadata/model_settings.config" in names:
                try:
                    root = ET.fromstring(zf.read("Metadata/model_settings.config"))
                    for part in root.findall(".//part"):
                        for md in part.findall("metadata"):
                            if md.attrib.get("key") == "extruder":
                                try:
                                    part_extruders.append(max(1, min(4, int(md.attrib.get("value", "1")))))
                                except ValueError:
                                    pass
                except Exception:
                    pass

            if part_extruders and len(set(part_extruders)) > 1:
                assignments = []
                for idx, ext_id in enumerate(part_extruders[:12], start=1):
                    c_hex = filament_colours[ext_id - 1] if ext_id - 1 < len(filament_colours) else None
                    info = _resolve_slot_info(ext_id, c_hex, palette, name=f"部件 {idx}")
                    assignments.append({**info, "part_index": idx, "region": f"部件 {idx}"})
                return {"mode": "parts", "assignments": assignments}

            if part_extruders and filament_colours:
                ext_id = part_extruders[0]
                c_hex = filament_colours[ext_id - 1] if ext_id - 1 < len(filament_colours) else None
                info = _resolve_slot_info(ext_id, c_hex, palette)
                return {"mode": "solid", "assignments": [{**info, "region": "整体模型"}]}

            # Standard 3MF <basematerials> fallback
            for entry in names:
                if entry.lower().endswith(".model"):
                    try:
                        root = ET.fromstring(zf.read(entry))
                        base_cols = []
                        for el in root.iter():
                            if el.tag.endswith("}base") or el.tag == "base":
                                dc = el.attrib.get("displaycolor")
                                if dc:
                                    base_cols.append(_norm_hex(dc))
                        if base_cols:
                            info = _resolve_slot_info(1, base_cols[0], palette)
                            return {"mode": "solid", "assignments": [{**info, "region": "整体模型"}]}
                    except Exception:
                        continue
    except Exception:
        return None
    return None


def _partition_mesh_by_ams_colors(
    mesh: Any,
    ams_colors: dict | None,
    palette: dict,
    *,
    face_extruders: Any = None,
) -> list[dict]:
    """Split/tag mesh into colored sub-meshes ready for multi-material GLB and Bambu multi-extruder 3MF."""
    np, trimesh = _require_mesh_libs()
    if not isinstance(ams_colors, dict) or not ams_colors.get("assignments"):
        return [
            {
                "mesh": mesh,
                "name": "model",
                "ams_slot": 1,
                "slot_label": "A1",
                "color_hex": DEFAULT_STUDIO_HEX,
                "color_name": "默认蓝",
                "material": "PLA",
                "subtype": "",
                "filament_name": "默认预览色",
                "is_default": True,
            }
        ]

    mode = str(ams_colors.get("mode") or "solid").lower()
    assignments = [a for a in (ams_colors.get("assignments") or []) if isinstance(a, dict)]
    if not assignments:
        return _partition_mesh_by_ams_colors(mesh, None, palette)

    if mode == "imported_paint" and face_extruders is not None and len(face_extruders) == len(mesh.faces):
        assign_by_ext = {int(a.get("extruder_id") or a.get("ams_slot") or (i + 1)): a for i, a in enumerate(assignments)}
        groups = []
        for ex in [int(x) for x in np.unique(face_extruders)]:
            fidx = np.nonzero(face_extruders == ex)[0]
            if len(fidx) == 0:
                continue
            sub = _fast_submesh(mesh, fidx)
            a = assign_by_ext.get(ex) or assignments[0]
            info = _resolve_slot_info(
                a.get("ams_slot") or (((ex - 1) % 4) + 1),
                a.get("color_hex"),
                palette,
                name=a.get("filament_name"),
                material=a.get("material"),
                subtype=a.get("subtype"),
            )
            groups.append(
                {
                    **info,
                    "mesh": sub,
                    "name": a.get("region") or f"原色 {ex}",
                    "is_default": False,
                }
            )
        if groups:
            return groups

    if mode == "solid":
        a = assignments[0]
        info = _resolve_slot_info(
            a.get("ams_slot"), a.get("color_hex"), palette,
            name=a.get("filament_name"), material=a.get("material"), subtype=a.get("subtype"),
        )
        return [{**info, "mesh": mesh, "name": a.get("region") or "整体模型", "is_default": False}]

    if mode == "height_bands":
        zmin = float(mesh.bounds[0][2])
        zmax = float(mesh.bounds[1][2])
        height = max(0.1, zmax - zmin)
        bands = sorted(
            assignments,
            key=lambda b: float(b["z_max_mm"]) if b.get("z_max_mm") is not None else (zmin + height * float(b.get("z_max_pct", 100.0)) / 100.0),
        )
        groups: list[dict] = []
        prev_z = zmin - 0.05
        # Try clean plane slicing for sharp Bambu layer-change boundaries; fallback to face centroid grouping
        use_centroid_fallback = False
        for idx, b in enumerate(bands):
            is_last = idx == len(bands) - 1
            if is_last:
                hi_z = zmax + 0.05
            elif b.get("z_max_mm") is not None:
                hi_z = max(prev_z + 0.1, min(zmax - 0.05, float(b["z_max_mm"])))
            else:
                pct = max(1.0, min(99.0, float(b.get("z_max_pct") or 50.0)))
                hi_z = max(prev_z + 0.1, min(zmax - 0.05, zmin + height * pct / 100.0))

            band_mesh = None
            try:
                sub = mesh
                if idx > 0:
                    sub = _safe_slice_mesh_plane(sub, plane_normal=[0, 0, 1], plane_origin=[0, 0, prev_z], cap=True)
                if sub is not None and len(sub.faces) > 0 and not is_last:
                    sub = _safe_slice_mesh_plane(sub, plane_normal=[0, 0, -1], plane_origin=[0, 0, hi_z], cap=True)
                if sub is not None and len(sub.faces) > 0:
                    band_mesh = sub
            except Exception:
                band_mesh = None

            if band_mesh is None:
                use_centroid_fallback = True
                break

            info = _resolve_slot_info(
                b.get("ams_slot"), b.get("color_hex"), palette,
                name=b.get("filament_name"), material=b.get("material"), subtype=b.get("subtype"),
            )
            groups.append(
                {
                    **info,
                    "mesh": band_mesh,
                    "name": b.get("region") or f"分层 {idx + 1} ({max(0.0, prev_z):.1f}~{min(zmax, hi_z):.1f}mm)",
                    "is_default": False,
                }
            )
            prev_z = hi_z

        if use_centroid_fallback or not groups:
            groups = []
            centers_z = np.asarray(mesh.triangles_center[:, 2], dtype=np.float64)
            prev_z = zmin - 1.0
            for idx, b in enumerate(bands):
                is_last = idx == len(bands) - 1
                if is_last:
                    hi_z = zmax + 1.0
                elif b.get("z_max_mm") is not None:
                    hi_z = float(b["z_max_mm"])
                else:
                    hi_z = zmin + height * float(b.get("z_max_pct") or 50.0) / 100.0
                mask = (centers_z >= prev_z) & (centers_z <= hi_z if is_last else centers_z < hi_z)
                fidx = np.nonzero(mask)[0]
                if len(fidx) > 0:
                    sub = _fast_submesh(mesh, fidx)
                    info = _resolve_slot_info(
                        b.get("ams_slot"), b.get("color_hex"), palette,
                        name=b.get("filament_name"), material=b.get("material"), subtype=b.get("subtype"),
                    )
                    groups.append(
                        {
                            **info,
                            "mesh": sub,
                            "name": b.get("region") or f"分层 {idx + 1}",
                            "is_default": False,
                        }
                    )
                prev_z = hi_z

        return groups or _partition_mesh_by_ams_colors(mesh, None, palette)

    if mode == "parts":
        try:
            parts = mesh.split(only_watertight=False)
            parts.sort(key=lambda m: float(np.prod(m.bounding_box.extents)), reverse=True)
        except Exception:
            parts = [mesh]
        if not parts:
            parts = [mesh]
        groups = []
        for idx, pm in enumerate(parts):
            a = assignments[idx] if idx < len(assignments) else assignments[-1]
            info = _resolve_slot_info(
                a.get("ams_slot"), a.get("color_hex"), palette,
                name=a.get("filament_name"), material=a.get("material"), subtype=a.get("subtype"),
            )
            groups.append(
                {
                    **info,
                    "mesh": pm,
                    "name": a.get("region") or f"部件 {idx + 1}",
                    "is_default": False,
                }
            )
        return groups

    return _partition_mesh_by_ams_colors(mesh, None, palette)


def _write_multicolor_bambu_3mf(
    groups: list[dict],
    dest_path: Path,
    *,
    title: str,
    palette: dict,
    separate_objects: bool = False,
) -> Path:
    """Stream-write a Bambu Studio multi-part .3mf (memory-safe even for 250k+ faces) with <basematerials> + extruder config."""
    safe_title = html.escape((title or "BambuLab Model")[:120], quote=True)
    content_types = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        '  <Default Extension="config" ContentType="application/xml"/>\n'
        "</Types>\n"
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Target="/3D/3dmodel.model" Id="rel0" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        "</Relationships>\n"
    )

    ams_slots = palette.get("ams_slots") or []
    slot_colors = [s.get("color_hex") or "#CCCCCC" for s in ams_slots[:4]]
    while len(slot_colors) < 4:
        slot_colors.append("#CCCCCC")
    slot_types = [s.get("material") or "PLA" for s in ams_slots[:4]]
    while len(slot_types) < 4:
        slot_types.append("PLA")
    for g in groups:
        s_idx = max(1, min(4, int(g.get("ams_slot") or 1))) - 1
        if g.get("color_hex"):
            slot_colors[s_idx] = _norm_hex(g["color_hex"])
        if g.get("material"):
            slot_types[s_idx] = str(g["material"])

    model_settings_parts = []
    comp_refs = []
    build_items = []
    assembly_id = len(groups) + 10
    first_extruder = max(1, min(4, int(groups[0].get("ams_slot") or 1)))

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(".3mf.tmp")
    with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=5) as z:
        z.writestr("[Content_Types].xml", content_types.encode("utf-8"))
        z.writestr("_rels/.rels", rels.encode("utf-8"))

        with z.open("3D/3dmodel.model", "w") as mf:
            mf.write(
                (
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
                    f'  <metadata name="Title">{safe_title}</metadata>\n'
                    '  <metadata name="Application">BambuStudio-01.10.00.00</metadata>\n'
                    "  <resources>\n"
                    '    <basematerials id="1">\n'
                ).encode("utf-8")
            )
            for g in groups:
                g_name = html.escape(str(g.get("filament_name") or g.get("name") or "AMS")[:80], quote=True)
                g_hex = _norm_hex(g.get("color_hex")) + "FF"
                mf.write(f'      <base name="{g_name}" displaycolor="{g_hex}"/>\n'.encode("utf-8"))
            mf.write(b"    </basematerials>\n")

            CHUNK = 8000
            for idx, g in enumerate(groups):
                oid = idx + 2
                pm = g["mesh"]
                pname = html.escape(str(g.get("name") or f"Part_{idx + 1}")[:80], quote=True)
                extruder = max(1, min(4, int(g.get("ams_slot") or 1)))
                mf.write(f'    <object id="{oid}" type="model" name="{pname}" pid="1" pindex="{idx}">\n      <mesh>\n        <vertices>\n'.encode("utf-8"))
                verts = pm.vertices
                n_v = len(verts)
                for start in range(0, n_v, CHUNK):
                    sl = verts[start : start + CHUNK]
                    mf.write("".join(f'          <vertex x="{v[0]:.4f}" y="{v[1]:.4f}" z="{v[2]:.4f}"/>\n' for v in sl).encode("utf-8"))
                mf.write(b"        </vertices>\n        <triangles>\n")
                faces = pm.faces
                n_f = len(faces)
                for start in range(0, n_f, CHUNK):
                    sl = faces[start : start + CHUNK]
                    mf.write("".join(f'          <triangle v1="{int(f[0])}" v2="{int(f[1])}" v3="{int(f[2])}"/>\n' for f in sl).encode("utf-8"))
                mf.write(b"        </triangles>\n      </mesh>\n    </object>\n")

                comp_refs.append(f'        <component objectid="{oid}"/>\n')
                build_items.append(f'    <item objectid="{oid}"/>\n')
                if separate_objects:
                    model_settings_parts.append(
                        f'  <object id="{oid}">\n'
                        f'    <metadata key="name" value="{pname}"/>\n'
                        f'    <metadata key="extruder" value="{extruder}"/>\n'
                        f'    <part id="{oid}" subtype="normal_part">\n'
                        f'      <metadata key="name" value="{pname}"/>\n'
                        f'      <metadata key="extruder" value="{extruder}"/>\n'
                        f"    </part>\n"
                        f"  </object>\n"
                    )
                else:
                    model_settings_parts.append(
                        f'    <part id="{oid}" subtype="normal_part">\n'
                        f'      <metadata key="name" value="{pname}"/>\n'
                        f'      <metadata key="extruder" value="{extruder}"/>\n'
                        f"    </part>\n"
                    )

            if separate_objects:
                mf.write(b"  </resources>\n  <build>\n")
                mf.write("".join(build_items).encode("utf-8"))
                mf.write(b"  </build>\n</model>\n")
            else:
                mf.write(f'    <object id="{assembly_id}" type="model" name="{safe_title}">\n      <components>\n'.encode("utf-8"))
                mf.write("".join(comp_refs).encode("utf-8"))
                mf.write(f'      </components>\n    </object>\n  </resources>\n  <build>\n    <item objectid="{assembly_id}"/>\n  </build>\n</model>\n'.encode("utf-8"))

        if separate_objects:
            model_settings_xml = '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n' + "".join(model_settings_parts) + "</config>\n"
        else:
            model_settings_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>\n'
                "<config>\n"
                f'  <object id="{assembly_id}">\n'
                f'    <metadata key="name" value="{safe_title}"/>\n'
                f'    <metadata key="extruder" value="{first_extruder}"/>\n'
                + "".join(model_settings_parts)
                + "  </object>\n"
                "</config>\n"
            )
        project_settings_json = json.dumps(
            {"filament_colour": slot_colors, "filament_type": slot_types},
            ensure_ascii=False,
            indent=2,
        )
        z.writestr("Metadata/model_settings.config", model_settings_xml.encode("utf-8"))
        z.writestr("Metadata/project_settings.config", project_settings_json.encode("utf-8"))
    tmp_path.replace(dest_path)
    return dest_path


def _render_fast_4view_png(mesh: Any, dest_png: Path, groups: list[dict] | None = None) -> None:
    """Fast deterministic 2x2 shaded orthographic preview PNG (front / right / top / iso) with AMS colors."""
    np, _ = _require_mesh_libs()
    w, h = 800, 800
    canvas = Image.new("RGB", (w, h), (238, 240, 244))
    draw = ImageDraw.Draw(canvas)

    all_verts_list = []
    all_faces_list = []
    all_normals_list = []
    all_rgb_list = []
    v_offset = 0
    render_groups = groups if groups else [{"mesh": mesh, "color_hex": DEFAULT_STUDIO_HEX}]
    for g in render_groups:
        gm = g["mesh"]
        gv = np.asarray(gm.vertices, dtype=np.float64)
        gf = np.asarray(gm.faces, dtype=np.int64)
        gn = np.asarray(gm.face_normals, dtype=np.float64)
        if len(gf) == 0:
            continue
        r, gg, b = _hex_to_rgb(g.get("color_hex") or DEFAULT_STUDIO_HEX)
        all_verts_list.append(gv)
        all_faces_list.append(gf + v_offset)
        all_normals_list.append(gn)
        all_rgb_list.append(np.tile(np.array([r, gg, b], dtype=np.float64), (len(gf), 1)))
        v_offset += len(gv)

    if not all_faces_list:
        canvas.save(dest_png, format="PNG")
        return

    verts = np.vstack(all_verts_list)
    faces = np.vstack(all_faces_list)
    normals = np.vstack(all_normals_list)
    face_rgbs = np.vstack(all_rgb_list)

    # Subsample faces gracefully for ultra-dense meshes so rendering stays <0.3s
    max_faces = 12000
    if len(faces) > max_faces:
        step = max(1, len(faces) // max_faces)
        faces_sub = faces[::step]
        normals_sub = normals[::step]
        rgbs_sub = face_rgbs[::step]
    else:
        faces_sub = faces
        normals_sub = normals
        rgbs_sub = face_rgbs

    center = (mesh.bounds[0] + mesh.bounds[1]) / 2.0
    v_centered = verts - center
    radius = float(np.max(np.linalg.norm(v_centered, axis=1))) or 1.0

    def _rot_x(deg: float) -> np.ndarray:
        r = math.radians(deg)
        c, s = math.cos(r), math.sin(r)
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], dtype=np.float64)

    def _rot_z(deg: float) -> np.ndarray:
        r = math.radians(deg)
        c, s = math.cos(r), math.sin(r)
        return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=np.float64)

    views = [
        ("ISO (3/4)", (0, 0), _rot_x(-62) @ _rot_z(-38)),
        ("FRONT (+Y)", (400, 0), _rot_x(-90)),
        ("RIGHT (+X)", (0, 400), _rot_x(-90) @ _rot_z(-90)),
        ("TOP (+Z)", (400, 400), np.eye(3)),
    ]
    light_dir = np.array([0.38, -0.45, 0.81], dtype=np.float64)
    light_dir /= np.linalg.norm(light_dir)

    for label, (ox, oy), rot in views:
        draw.rectangle([ox + 8, oy + 8, ox + 392, oy + 392], fill=(246, 247, 249), outline=(210, 216, 226), width=1)
        vr = v_centered @ rot.T
        nr = normals_sub @ rot.T
        tris = vr[faces_sub]
        depth = np.mean(tris[:, :, 2], axis=1)
        order = np.argsort(depth)
        scale = 155.0 / radius
        cx, cy = ox + 200.0, oy + 205.0
        for idx in order:
            n = nr[idx]
            if n[2] < -0.15:
                continue
            shade = max(0.32, min(1.0, 0.38 + 0.62 * max(0.0, float(np.dot(n, light_dir)))))
            br, bg, bb = rgbs_sub[idx]
            col = (
                max(0, min(255, int(br * shade + 14))),
                max(0, min(255, int(bg * shade + 14))),
                max(0, min(255, int(bb * shade + 14))),
            )
            tri = tris[idx]
            pts = [
                (cx + tri[0, 0] * scale, cy - tri[0, 1] * scale),
                (cx + tri[1, 0] * scale, cy - tri[1, 1] * scale),
                (cx + tri[2, 0] * scale, cy - tri[2, 1] * scale),
            ]
            draw.polygon(pts, fill=col)
        draw.text((ox + 20, oy + 18), label, fill=(51, 65, 85))

    canvas.save(dest_png, format="PNG")


def _export_version_artifacts(
    mesh: Any,
    ver_dir: Path,
    label: str = "model",
    *,
    ams_colors: dict | None = None,
    face_extruders: Any = None,
    original_triangles: int | None = None,
    progress_cb: Callable[[int, str, str], None] | None = None,
) -> dict:
    """Export STL (mm), multi-material GLB (meters, Three.js ready), Bambu 3MF, and 4-view PNG."""
    np, trimesh = _require_mesh_libs()
    ver_dir.mkdir(parents=True, exist_ok=True)
    stl_path = ver_dir / "model.stl"
    glb_path = ver_dir / "model.glb"
    threemf_path = ver_dir / "model.3mf"
    preview_path = ver_dir / "preview.png"

    if progress_cb:
        progress_cb(62, "正在计算几何指标与零件结构…", "")
    metrics = compute_mesh_metrics(mesh, original_triangles=original_triangles)
    mesh.export(str(stl_path))
    if face_extruders is not None and len(face_extruders) == len(mesh.faces):
        np.save(str(ver_dir / "face_extruders.npy"), np.asarray(face_extruders, dtype=np.uint8))

    palette = get_ams_palette()
    groups = _partition_mesh_by_ams_colors(mesh, ams_colors, palette, face_extruders=face_extruders)
    has_custom_ams = any(not g.get("is_default") for g in groups)

    if progress_cb:
        progress_cb(76, "正在生成实时 3D 预览（GLB）…", f"{len(groups)} 个材质分区" if has_custom_ams else "")

    # Multi-material GLB in meters & glTF 2.0 Y-up (Rx -90° from Z-up printing coords, matching Blender export_yup=True)
    zup_to_yup = trimesh.transformations.rotation_matrix(-math.pi / 2.0, [1, 0, 0])
    scene = trimesh.Scene()
    for idx, g in enumerate(groups):
        gm = g["mesh"].copy()
        gm.apply_scale(0.001)
        gm.apply_transform(zup_to_yup)
        r, gg, b = _hex_to_rgb(g.get("color_hex") or DEFAULT_STUDIO_HEX)
        metallic, roughness = _material_pbr_params(g.get("subtype") or "", g.get("material") or "")
        try:
            mat = trimesh.visual.material.PBRMaterial(
                name=f"ams_slot_{g.get('ams_slot', 1)}_{idx}",
                baseColorFactor=[r, gg, b, 255],
                metallicFactor=metallic,
                roughnessFactor=roughness,
            )
            gm.visual = trimesh.visual.TextureVisuals(material=mat)
        except Exception:
            pass
        scene.add_geometry(gm, node_name=f"part_{idx + 1}", geom_name=f"geom_{idx + 1}")
    scene.export(str(glb_path))

    if progress_cb:
        progress_cb(86, "正在打包 Bambu Studio 3MF 文件…", "含 AMS 挤出机配色映射" if has_custom_ams else "")

    try:
        _write_multicolor_bambu_3mf(groups, threemf_path, title=label, palette=palette)
    except Exception:
        mesh.export(str(threemf_path), file_type="3mf")

    if progress_cb:
        progress_cb(94, "正在渲染 4 视角预览图…", "")
    _render_fast_4view_png(mesh, preview_path, groups=groups)

    core.write_json(ver_dir / "metrics.json", metrics)
    if ams_colors:
        core.write_json(ver_dir / "colors.json", ams_colors)
    return metrics


def _blender_bin() -> str | None:
    return shutil.which("printlab-blender") or shutil.which("blender")


def _run_blender_op(input_stl: Path, output_stl: Path, op: dict) -> None:
    bpath = _blender_bin()
    if not bpath:
        raise core.WorkflowError("当前环境未安装 Blender，无法执行布尔打孔 / 3D 刻字 / 抽壳操作")

    op_json = json.dumps(op, ensure_ascii=False)
    script = f"""
import bpy, json, math, sys
from mathutils import Vector

op = json.loads({op_json!r})
in_stl = {str(input_stl)!r}
out_stl = {str(output_stl)!r}

bpy.ops.wm.read_factory_settings(use_empty=True)
if hasattr(bpy.ops.wm, "stl_import"):
    bpy.ops.wm.stl_import(filepath=in_stl)
else:
    bpy.ops.import_mesh.stl(filepath=in_stl)

objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
if not objs:
    raise RuntimeError("No mesh imported in Blender")
target = objs[0]
bpy.context.view_layer.objects.active = target
target.select_set(True)

def bbox(obj):
    pts = [obj.matrix_world @ Vector(c) for c in obj.bound_box]
    xs = [p.x for p in pts]; ys = [p.y for p in pts]; zs = [p.z for p in pts]
    return (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))

op_type = op.get("type")

if op_type == "drill_hole":
    minx, maxx, miny, maxy, minz, maxz = bbox(target)
    cx, cy, cz = (minx+maxx)/2.0, (miny+maxy)/2.0, (minz+maxz)/2.0
    dx, dy, dz = max(1.0, maxx-minx), max(1.0, maxy-miny), max(1.0, maxz-minz)
    axis = str(op.get("axis") or "z").lower()
    diam = max(0.8, float(op.get("diameter_mm") or 4.0))
    shape = str(op.get("shape") or "cylinder").lower()
    hx = float(op["x_mm"]) if op.get("x_mm") is not None else cx
    hy = float(op["y_mm"]) if op.get("y_mm") is not None else cy
    hz = float(op["z_mm"]) if op.get("z_mm") is not None else cz
    depth = float(op["depth_mm"]) if op.get("depth_mm") is not None else (max(dx, dy, dz) + 20.0)

    if shape == "box":
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(hx, hy, hz))
        cutter = bpy.context.active_object
        if axis == "x":
            cutter.scale = (depth, diam, diam)
        elif axis == "y":
            cutter.scale = (diam, depth, diam)
        else:
            cutter.scale = (diam, diam, depth)
    else:
        bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=diam/2.0, depth=depth, location=(hx, hy, hz))
        cutter = bpy.context.active_object
        if axis == "x":
            cutter.rotation_euler = (0.0, math.radians(90.0), 0.0)
        elif axis == "y":
            cutter.rotation_euler = (math.radians(90.0), 0.0, 0.0)

    bpy.context.view_layer.objects.active = target
    mod = target.modifiers.new(name="HoleBool", type="BOOLEAN")
    mod.operation = "DIFFERENCE"
    mod.solver = "EXACT"
    mod.object = cutter
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(cutter, do_unlink=True)

elif op_type == "add_text":
    minx, maxx, miny, maxy, minz, maxz = bbox(target)
    cx, cy, cz = (minx+maxx)/2.0, (miny+maxy)/2.0, (minz+maxz)/2.0
    txt = str(op.get("text") or "BAMBU").strip()[:32] or "BAMBU"
    mode = str(op.get("mode") or "emboss").lower()
    face = str(op.get("face") or "top").lower()
    size_mm = max(3.0, min(80.0, float(op.get("size_mm") or 10.0)))
    depth_mm = max(0.4, min(15.0, float(op.get("depth_mm") or 1.6)))

    bpy.ops.object.text_add(location=(0, 0, 0))
    tobj = bpy.context.active_object
    tobj.data.body = txt
    tobj.data.size = size_mm
    tobj.data.align_x = "CENTER"
    tobj.data.align_y = "CENTER"
    tobj.data.extrude = depth_mm
    bpy.ops.object.convert(target="MESH")
    tobj = bpy.context.active_object

    if face == "front":
        tobj.rotation_euler = (math.radians(90.0), 0.0, 0.0)
        tobj.location = (cx, miny, cz)
    elif face == "back":
        tobj.rotation_euler = (math.radians(90.0), 0.0, math.radians(180.0))
        tobj.location = (cx, maxy, cz)
    elif face == "bottom":
        tobj.rotation_euler = (math.radians(180.0), 0.0, 0.0)
        tobj.location = (cx, cy, minz)
    else:  # top
        tobj.location = (cx, cy, maxz)

    bpy.context.view_layer.objects.active = target
    mod = target.modifiers.new(name="TextBool", type="BOOLEAN")
    mod.operation = "DIFFERENCE" if mode == "engrave" else "UNION"
    mod.solver = "EXACT"
    mod.object = tobj
    bpy.ops.object.modifier_apply(modifier=mod.name)
    bpy.data.objects.remove(tobj, do_unlink=True)

elif op_type == "hollow_shell":
    thick = max(0.8, min(20.0, float(op.get("wall_thickness_mm") or 2.4)))
    mod = target.modifiers.new(name="Solidify", type="SOLIDIFY")
    mod.thickness = thick
    mod.offset = -1.0
    bpy.ops.object.modifier_apply(modifier=mod.name)

else:
    raise RuntimeError(f"Unsupported Blender op: {{op_type}}")

bpy.ops.object.select_all(action="DESELECT")
target.select_set(True)
bpy.context.view_layer.objects.active = target
if hasattr(bpy.ops.wm, "stl_export"):
    bpy.ops.wm.stl_export(filepath=out_stl, export_selected_objects=True)
else:
    bpy.ops.export_mesh.stl(filepath=out_stl, use_selection=True)
"""
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as tf:
        tf.write(script)
        script_path = Path(tf.name)
    try:
        proc = subprocess.run(
            [bpath, "--background", "--python-exit-code", "1", "--python", str(script_path)],
            capture_output=True,
            text=True,
            timeout=90,
        )
        if proc.returncode != 0 or not output_stl.is_file():
            err_tail = (proc.stderr or proc.stdout or "").strip()[-400:]
            raise core.WorkflowError(f"Blender 几何操作执行失败：{err_tail or '未知错误'}")
    finally:
        try:
            script_path.unlink()
        except OSError:
            pass


def _apply_single_op(mesh: Any, op: dict) -> tuple[Any, str]:
    _, trimesh = _require_mesh_libs()
    otype = str(op.get("type") or "").strip().lower()
    if otype == "scale":
        extents = [float(x) for x in mesh.bounding_box.extents]
        if op.get("scale_xyz") and isinstance(op["scale_xyz"], list) and len(op["scale_xyz"]) == 3:
            sx, sy, sz = [max(0.05, min(20.0, float(v))) for v in op["scale_xyz"]]
            mesh.apply_scale([sx, sy, sz])
            desc = f"三轴缩放 ({sx:.2f}×, {sy:.2f}×, {sz:.2f}×)"
        elif any(op.get(k) is not None for k in ("target_x_mm", "target_y_mm", "target_z_mm")):
            keep = bool(op.get("keep_aspect", True))
            tx = float(op["target_x_mm"]) if op.get("target_x_mm") is not None else None
            ty = float(op["target_y_mm"]) if op.get("target_y_mm") is not None else None
            tz = float(op["target_z_mm"]) if op.get("target_z_mm") is not None else None
            if keep:
                if tz is not None and extents[2] > 0:
                    f = tz / extents[2]
                elif tx is not None and extents[0] > 0:
                    f = tx / extents[0]
                elif ty is not None and extents[1] > 0:
                    f = ty / extents[1]
                else:
                    f = 1.0
                f = max(0.05, min(20.0, f))
                mesh.apply_scale(f)
                desc = f"等比缩放 ×{f:.2f}"
            else:
                sx = max(0.05, min(20.0, tx / extents[0])) if (tx and extents[0] > 0) else 1.0
                sy = max(0.05, min(20.0, ty / extents[1])) if (ty and extents[1] > 0) else 1.0
                sz = max(0.05, min(20.0, tz / extents[2])) if (tz and extents[2] > 0) else 1.0
                mesh.apply_scale([sx, sy, sz])
                desc = f"非等比缩放 ({sx:.2f}×, {sy:.2f}×, {sz:.2f}×)"
        else:
            f = max(0.05, min(20.0, float(op.get("factor") or 1.0)))
            mesh.apply_scale(f)
            desc = f"整体等比缩放 ×{f:.2f}"
        return _center_and_ground(mesh), desc

    if otype == "rotate":
        axis_name = str(op.get("axis") or "z").lower()
        deg = float(op.get("degrees") or 90.0)
        axis_vec = {"x": [1, 0, 0], "y": [0, 1, 0], "z": [0, 0, 1]}.get(axis_name, [0, 0, 1])
        mat = trimesh.transformations.rotation_matrix(math.radians(deg), axis_vec, point=mesh.centroid)
        mesh.apply_transform(mat)
        return _center_and_ground(mesh), f"绕 {axis_name.upper()} 轴旋转 {deg:g}°"

    if otype == "auto_orient_flat":
        return _center_and_ground(mesh), "自动居中并平放贴合热床（Z=0）"

    if otype == "mirror":
        axis_name = str(op.get("axis") or "x").lower()
        scale_vec = {"x": [-1, 1, 1], "y": [1, -1, 1], "z": [1, 1, -1]}.get(axis_name, [-1, 1, 1])
        mesh.apply_scale(scale_vec)
        mesh.invert()
        return _center_and_ground(mesh), f"沿 {axis_name.upper()} 轴镜像翻转"

    if otype == "cut_plane":
        axis_name = str(op.get("axis") or "z").lower()
        idx = {"x": 0, "y": 1, "z": 2}.get(axis_name, 2)
        keep = str(op.get("keep") or "above").lower()
        bmin, bmax = float(mesh.bounds[0][idx]), float(mesh.bounds[1][idx])
        span = max(0.1, bmax - bmin)
        if op.get("ratio") is not None:
            ratio = max(0.02, min(0.98, float(op["ratio"])))
            coord = bmin + span * ratio
        else:
            off = float(op.get("offset_mm") if op.get("offset_mm") is not None else 2.0)
            coord = (bmin + off) if off >= 0 else (bmax + off)
            coord = max(bmin + 0.1, min(bmax - 0.1, coord))
        origin = [0.0, 0.0, 0.0]
        origin[idx] = coord
        normal = [0.0, 0.0, 0.0]
        normal[idx] = 1.0 if keep == "above" else -1.0
        sliced = _safe_slice_mesh_plane(mesh, plane_normal=normal, plane_origin=origin, cap=True)
        if sliced is None or len(sliced.faces) == 0:
            raise core.WorkflowError("切割位置超出模型范围，导致结果为空")
        return _center_and_ground(sliced), f"沿 {axis_name.upper()}={coord:.1f}mm 平面切割并保留{'上方/正向' if keep == 'above' else '下方/负向'}"

    if otype == "add_base":
        shape = str(op.get("shape") or "cylinder").lower()
        thick = max(0.6, min(30.0, float(op.get("thickness_mm") or 3.0)))
        margin = max(0.0, min(40.0, float(op.get("margin_mm") if op.get("margin_mm") is not None else 4.0)))
        ext = mesh.bounding_box.extents
        if shape == "rect":
            base = trimesh.creation.box(extents=[float(ext[0]) + margin * 2, float(ext[1]) + margin * 2, thick])
        else:
            rad = max(float(ext[0]), float(ext[1])) / 2.0 + margin
            base = trimesh.creation.cylinder(radius=rad, height=thick, sections=64)
        base = _center_and_ground(base)
        # Overlap by 0.2mm into model bottom so slicer treats it as one fused solid
        lifted = mesh.copy()
        lifted.apply_translation([0.0, 0.0, thick - 0.2])
        combined = trimesh.util.concatenate([base, lifted])
        return _center_and_ground(combined), f"底部新增 {thick:g}mm 厚{'矩形' if shape == 'rect' else '圆形'}底座（外扩 {margin:g}mm）"

    if otype == "repair_mesh":
        mesh.remove_unreferenced_vertices()
        mesh.merge_vertices()
        trimesh.repair.fix_winding(mesh)
        trimesh.repair.fix_inversion(mesh)
        trimesh.repair.fill_holes(mesh)
        return _center_and_ground(mesh), f"网格修复与补洞完成（当前水密：{'是' if mesh.is_watertight else '部分修复'}）"

    if otype == "smooth":
        iters = max(1, min(20, int(op.get("iterations") or 4)))
        lamb = max(0.05, min(0.8, float(op.get("factor") or 0.4)))
        trimesh.smoothing.filter_taubin(mesh, lamb=lamb, nu=-lamb * 1.04, iterations=iters)
        return _center_and_ground(mesh), f"表面平滑处理（Taubin {iters} 次迭代）"

    if otype in {"drill_hole", "add_text", "hollow_shell"}:
        with tempfile.TemporaryDirectory(prefix="printlab-edit-") as td:
            in_stl = Path(td) / "in.stl"
            out_stl = Path(td) / "out.stl"
            mesh.export(str(in_stl))
            _run_blender_op(in_stl, out_stl, op)
            res_mesh = _load_mesh_from_file(out_stl)
        if otype == "drill_hole":
            desc = f"布尔打孔（{op.get('diameter_mm', 4)}mm，沿 {str(op.get('axis', 'z')).upper()} 轴）"
        elif otype == "add_text":
            desc = f"表面{'刻字' if op.get('mode') == 'engrave' else '浮雕文字'}「{op.get('text', 'BAMBU')}」（{op.get('face', 'top')} 面）"
        else:
            desc = f"网格抽壳 / 加厚壁厚（{op.get('wall_thickness_mm', 2.4)}mm）"
        return _center_and_ground(res_mesh), desc

    raise core.WorkflowError(f"不支持的 3D 编辑操作：{otype}")


def _apply_paint_ams_op(op: dict, palette: dict) -> tuple[dict | None, str]:
    """Normalize a `paint_ams` operation into a version `ams_colors` spec + human description."""
    mode = str(op.get("mode") or "solid").strip().lower()
    if mode in {"clear", "reset", "none"}:
        return None, "已重置为默认预览色（清除 AMS 配色）"

    if mode == "solid":
        info = _resolve_slot_info(
            op.get("ams_slot"),
            op.get("color_hex"),
            palette,
            name=op.get("filament_name"),
            material=op.get("material"),
            subtype=op.get("subtype"),
        )
        spec = {"mode": "solid", "assignments": [{**info, "region": "整体模型"}]}
        return spec, f"整体应用 AMS {info['slot_label']} 配色（{info['filament_name']}）"

    if mode == "height_bands":
        raw_bands = op.get("bands") or op.get("assignments") or []
        if not isinstance(raw_bands, list) or not raw_bands:
            raise core.WorkflowError("按高度分层配色需要至少提供 1 个高度分层")
        assignments = []
        labels = []
        for idx, b in enumerate(raw_bands[:8], start=1):
            if not isinstance(b, dict):
                continue
            info = _resolve_slot_info(
                b.get("ams_slot"),
                b.get("color_hex"),
                palette,
                name=b.get("filament_name"),
                material=b.get("material"),
                subtype=b.get("subtype"),
            )
            entry = {**info, "region": str(b.get("region") or f"分层 {idx}")}
            if b.get("z_max_mm") is not None:
                entry["z_max_mm"] = round(float(b["z_max_mm"]), 2)
                labels.append(f"≤{entry['z_max_mm']}mm→{info['slot_label']}")
            else:
                pct = max(1.0, min(100.0, float(b.get("z_max_pct") if b.get("z_max_pct") is not None else (idx * 100.0 / len(raw_bands)))))
                entry["z_max_pct"] = round(pct, 1)
                labels.append(f"≤{pct:g}%→{info['slot_label']}")
            assignments.append(entry)
        if not assignments:
            raise core.WorkflowError("未找到有效的高度分层配色配置")
        return {"mode": "height_bands", "assignments": assignments}, f"按高度分层 AMS 配色（{', '.join(labels)}）"

    if mode == "parts":
        raw_parts = op.get("parts") or op.get("assignments") or []
        part_slots = op.get("part_slots")
        assignments = []
        if isinstance(raw_parts, list) and raw_parts:
            for idx, p in enumerate(raw_parts[:12], start=1):
                if not isinstance(p, dict):
                    continue
                info = _resolve_slot_info(
                    p.get("ams_slot"),
                    p.get("color_hex"),
                    palette,
                    name=p.get("filament_name"),
                    material=p.get("material"),
                    subtype=p.get("subtype"),
                )
                assignments.append({**info, "part_index": idx, "region": str(p.get("region") or f"部件 {idx}")})
        elif isinstance(part_slots, list) and part_slots:
            for idx, sl in enumerate(part_slots[:12], start=1):
                info = _resolve_slot_info(int(sl), None, palette)
                assignments.append({**info, "part_index": idx, "region": f"部件 {idx}"})
        if not assignments:
            raise core.WorkflowError("按部件配色需要提供至少 1 个部件的 AMS 槽位")
        summary = ", ".join(f"{a['region']}→{a['slot_label']}" for a in assignments[:4])
        return {"mode": "parts", "assignments": assignments}, f"按部件独立 AMS 配色（{summary}）"

    raise core.WorkflowError(f"不支持的 AMS 配色模式：{mode}")


def _hydrate_session(data: dict) -> dict:
    sid = data["id"]
    cur_rev = data.get("current_revision") or "v000"
    versions = []
    for v in data.get("versions") or []:
        rev = v["revision"]
        sp = v.get("split_state")
        if isinstance(sp, dict) and sp.get("is_split"):
            parts_hyd = []
            for pt in sp.get("parts") or []:
                idx = int(pt.get("index") or (len(parts_hyd) + 1))
                parts_hyd.append(
                    {
                        **pt,
                        "stl_url": f"/api/editor/sessions/{sid}/files/{rev}/parts/part_{idx:02d}.stl",
                        "threemf_url": f"/api/editor/sessions/{sid}/files/{rev}/parts/part_{idx:02d}.3mf",
                    }
                )
            sp = {
                **sp,
                "parts": parts_hyd,
                "zip_url": f"/api/editor/sessions/{sid}/files/{rev}/parts_all.zip",
            }
        versions.append(
            {
                **v,
                "split_state": sp,
                "glb_url": f"/api/editor/sessions/{sid}/files/{rev}/model.glb?t={v.get('created_at', '')}",
                "stl_url": f"/api/editor/sessions/{sid}/files/{rev}/model.stl",
                "threemf_url": f"/api/editor/sessions/{sid}/files/{rev}/model.3mf",
                "preview_url": f"/api/editor/sessions/{sid}/files/{rev}/preview.png?t={v.get('created_at', '')}",
            }
        )
    cur_obj = next((v for v in versions if v["revision"] == cur_rev), versions[-1] if versions else None)
    return {
        **data,
        "versions": versions,
        "current": cur_obj,
        "print_authorized": False,
    }


def list_sessions() -> list[dict]:
    root = _editor_root()
    rows = []
    for d in root.iterdir():
        if not d.is_dir():
            continue
        meta = core.read_json(d / "session.json", None)
        if isinstance(meta, dict) and meta.get("id"):
            hyd = _hydrate_session(meta)
            cur = hyd.get("current") or {}
            rows.append(
                {
                    "id": hyd["id"],
                    "name": hyd.get("name") or hyd["id"],
                    "source_filename": hyd.get("source_filename"),
                    "current_revision": hyd.get("current_revision"),
                    "version_count": len(hyd.get("versions") or []),
                    "dimensions_mm": (cur.get("metrics") or {}).get("dimensions_mm"),
                    "ams_colors": cur.get("ams_colors"),
                    "is_split": bool((cur.get("split_state") or {}).get("is_split")),
                    "updated_at": hyd.get("updated_at"),
                }
            )
    rows.sort(key=lambda r: r.get("updated_at") or "", reverse=True)
    return rows


def get_session(session_id: str) -> dict:
    sdir = _session_dir(session_id)
    meta = core.read_json(sdir / "session.json", None)
    if not isinstance(meta, dict):
        raise core.WorkflowError(f"未找到 3D 编辑会话：{session_id}")
    return _hydrate_session(meta)


def import_model_file(
    *,
    filename: str,
    source_path: Path,
    name: str = "",
    source_project_id: str | None = None,
    job_id: str | None = None,
) -> dict:
    """Memory-safe import from an on-disk file (supports up to 150MB 3MF/STL & Bambu multi-color paint_color)."""
    def _prog(pct: int, stage: str, detail: str = "") -> None:
        set_progress(job_id, pct, stage, detail)

    if not source_path.is_file():
        raise core.WorkflowError("导入源文件不存在")
    size_bytes = source_path.stat().st_size
    if size_bytes <= 0 or size_bytes > MAX_IMPORT_BYTES:
        err_msg = f"导入文件大小需在 1B 到 {MAX_IMPORT_BYTES // (1024 * 1024)}MB 之间"
        set_progress(job_id, 100, "导入失败", err_msg, done=True, error=err_msg)
        raise core.WorkflowError(err_msg)

    clean_fname = Path(filename or source_path.name or "imported.3mf").name
    ext = Path(clean_fname).suffix.lower()
    if ext not in ALLOWED_IMPORT_EXTS:
        err_msg = f"仅支持导入 .3mf / .stl / .obj / .glb / .ply 模型（当前：{ext or '无后缀'}）"
        set_progress(job_id, 100, "导入失败", err_msg, done=True, error=err_msg)
        raise core.WorkflowError(err_msg)

    _prog(15, "正在流式解析 3D 网格与多色材质…", f"{clean_fname} ({size_bytes / (1024 * 1024):.1f} MB)")

    with core.lock("model-editor"):
        sid = _allocate_session_id()
        sdir = _session_dir(sid)
        sdir.mkdir(parents=True, exist_ok=True)
        orig_path = sdir / f"source{ext}"
        shutil.copy2(source_path, orig_path)

        try:
            palette = get_ams_palette()
            face_extruders = None
            imported_colors = None
            orig_faces = None

            if ext == ".3mf":
                mesh, face_extruders, imported_colors, orig_faces = _stream_parse_3mf_with_colors(orig_path, palette)
            else:
                mesh = _load_mesh_from_file(orig_path)
                orig_faces = int(len(mesh.faces))

            detail_txt = f"{len(mesh.faces):,} 三角面"
            if orig_faces and orig_faces > len(mesh.faces):
                detail_txt = f"原 {orig_faces:,} 面 → 优化预览 {len(mesh.faces):,} 面"
            _prog(45, "正在居中贴合热床并构建多色材质…", detail_txt)
            mesh = _center_and_ground(mesh)

            v0_dir = sdir / "v000"
            stem = (name or Path(clean_fname).stem).strip() or sid
            metrics = _export_version_artifacts(
                mesh,
                v0_dir,
                label=stem,
                ams_colors=imported_colors,
                face_extruders=face_extruders,
                original_triangles=orig_faces,
                progress_cb=_prog,
            )
            del mesh, face_extruders
            gc.collect()
        except Exception as exc:
            shutil.rmtree(sdir, ignore_errors=True)
            set_progress(job_id, 100, "导入失败", str(exc), done=True, error=str(exc))
            raise

        now_iso = core.now()
        color_tag = ""
        if imported_colors:
            n_cols = len(imported_colors.get("assignments") or [])
            color_tag = f"（已识别 {n_cols} 色）" if n_cols > 1 else "（含原 3MF 配色）"
        meta = {
            "schema_version": 1,
            "id": sid,
            "name": stem,
            "source_filename": clean_fname,
            "source_project_id": source_project_id,
            "current_revision": "v000",
            "created_at": now_iso,
            "updated_at": now_iso,
            "analysis": None,
            "versions": [
                {
                    "revision": "v000",
                    "parent": None,
                    "label": "导入原模型" + color_tag,
                    "prompt": "",
                    "summary": f"已导入 {clean_fname}" + (f"（原 {orig_faces:,} 面已自动优化预览）" if orig_faces and orig_faces > metrics["triangles"] else ""),
                    "ops": [],
                    "ams_colors": imported_colors,
                    "split_state": None,
                    "metrics": metrics,
                    "created_at": now_iso,
                }
            ],
        }
        core.write_json(sdir / "session.json", meta)
        set_progress(job_id, 100, "导入完成", f"{stem} · {metrics['triangles']:,} 三角面{color_tag}", done=True)
        return _hydrate_session(meta)


def import_model_bytes(
    *,
    filename: str,
    raw_bytes: bytes,
    name: str = "",
    source_project_id: str | None = None,
    job_id: str | None = None,
) -> dict:
    if not raw_bytes or len(raw_bytes) > MAX_IMPORT_BYTES:
        err_msg = f"导入文件大小需在 1B 到 {MAX_IMPORT_BYTES // (1024 * 1024)}MB 之间"
        set_progress(job_id, 100, "导入失败", err_msg, done=True, error=err_msg)
        raise core.WorkflowError(err_msg)
    clean_ext = Path(filename or "imported.3mf").suffix.lower() or ".3mf"
    with tempfile.NamedTemporaryFile(suffix=clean_ext, delete=False) as tf:
        tf.write(raw_bytes)
        tmp_path = Path(tf.name)
    try:
        return import_model_file(
            filename=filename,
            source_path=tmp_path,
            name=name,
            source_project_id=source_project_id,
            job_id=job_id,
        )
    finally:
        tmp_path.unlink(missing_ok=True)


def import_from_project(project_id: str, revision: str | None = None, *, job_id: str | None = None) -> dict:
    set_progress(job_id, 8, "正在读取项目模型文件…", project_id)
    pp = core.project_path(project_id)
    proj = core.read_json(pp / "project.json")
    rev = revision or proj.get("current_revision") or "v001"
    exp_dir = pp / "Exports" / rev
    cand = next((p for p in (exp_dir / "model.3mf", exp_dir / "model.stl", exp_dir / "model.glb") if p.is_file()), None)
    if cand is None:
        err_msg = f"项目 {project_id} 版本 {rev} 尚未构建出可编辑的 3MF/STL 模型"
        set_progress(job_id, 100, "导入失败", err_msg, done=True, error=err_msg)
        raise core.WorkflowError(err_msg)
    return import_model_file(
        filename=f"{proj.get('name') or project_id}-{rev}{cand.suffix}",
        source_path=cand,
        name=f"{proj.get('name') or project_id} ({rev})",
        source_project_id=project_id,
        job_id=job_id,
    )


def _assert_not_split_locked(ver: dict | None) -> None:
    if isinstance(ver, dict) and isinstance(ver.get("split_state"), dict) and ver["split_state"].get("is_split"):
        raise core.WorkflowError(
            "当前版本已完成拆件锁定（最终步骤），拆件后不能再修改整体模型。请先点击「取消拆件」或通过「版本历史 / 修改日志」回到拆件前的版本。"
        )


def apply_operations(
    session_id: str,
    *,
    operations: list[dict],
    prompt: str = "",
    explanation: str = "",
    base_revision: str | None = None,
    job_id: str | None = None,
) -> dict:
    if not operations:
        raise core.WorkflowError("请提供至少一项 3D 编辑操作")

    def _prog(pct: int, stage: str, detail: str = "") -> None:
        set_progress(job_id, pct, stage, detail)

    _prog(12, "正在加载基础 3D 网格…", session_id)
    with core.lock(f"model-editor-{session_id}"):
        sdir = _session_dir(session_id)
        meta = core.read_json(sdir / "session.json", None)
        if not isinstance(meta, dict):
            raise core.WorkflowError(f"未找到编辑会话：{session_id}")

        parent_rev = base_revision or meta.get("current_revision") or "v000"
        parent_ver = next((v for v in meta.get("versions", []) if v.get("revision") == parent_rev), None)
        _assert_not_split_locked(parent_ver)

        parent_stl = sdir / parent_rev / "model.stl"
        if not parent_stl.is_file():
            raise core.WorkflowError(f"未找到基础版本 {parent_rev} 的网格文件")

        try:
            np, _ = _require_mesh_libs()
            mesh = _load_mesh_from_file(parent_stl)
            before_metrics = compute_mesh_metrics(mesh)
            palette = get_ams_palette()
            ams_colors = (parent_ver or {}).get("ams_colors")
            parent_fe_path = sdir / parent_rev / "face_extruders.npy"
            face_extruders = np.load(str(parent_fe_path)) if parent_fe_path.is_file() else None
            topology_preserved = True

            op_descriptions: list[str] = []
            ops_slice = operations[:10]
            for idx, op in enumerate(ops_slice, start=1):
                otype = str(op.get("type") or "").strip().lower()
                _prog(
                    18 + int(40 * idx / max(1, len(ops_slice))),
                    f"正在执行第 {idx}/{len(ops_slice)} 步操作…",
                    otype,
                )
                if otype == "paint_ams":
                    ams_colors, desc = _apply_paint_ams_op(op, palette)
                    face_extruders = None
                    op_descriptions.append(desc)
                else:
                    if otype not in {"scale", "rotate", "auto_orient_flat", "mirror", "smooth"}:
                        topology_preserved = False
                    mesh, desc = _apply_single_op(mesh, op)
                    op_descriptions.append(desc)

            if not topology_preserved or face_extruders is None or len(face_extruders) != len(mesh.faces):
                face_extruders = None
                if isinstance(ams_colors, dict) and ams_colors.get("mode") == "imported_paint":
                    ams_colors = None

            existing_nums = [int(v["revision"][1:]) for v in meta.get("versions", []) if re.fullmatch(r"v\d+", v.get("revision", ""))]
            next_rev = f"v{max(existing_nums, default=0) + 1:03d}"
            ver_dir = sdir / next_rev
            after_metrics = _export_version_artifacts(
                mesh,
                ver_dir,
                label=f"{meta.get('name') or session_id}-{next_rev}",
                ams_colors=ams_colors,
                face_extruders=face_extruders,
                progress_cb=_prog,
            )
            core.write_json(ver_dir / "ops.json", {"prompt": prompt, "explanation": explanation, "ops": operations})

            now_iso = core.now()
            ver_record = {
                "revision": next_rev,
                "parent": parent_rev,
                "label": "；".join(op_descriptions)[:80],
                "prompt": prompt,
                "summary": explanation or "；".join(op_descriptions),
                "op_descriptions": op_descriptions,
                "ops": operations,
                "ams_colors": ams_colors,
                "split_state": None,
                "before_dimensions_mm": before_metrics["dimensions_mm"],
                "metrics": after_metrics,
                "created_at": now_iso,
            }
            meta["versions"].append(ver_record)
            meta["current_revision"] = next_rev
            meta["updated_at"] = now_iso
            core.write_json(sdir / "session.json", meta)
            set_progress(job_id, 100, "修改完成", f"已生成版本 {next_rev}", done=True)
            return _hydrate_session(meta)
        except Exception as exc:
            set_progress(job_id, 100, "修改失败", str(exc), done=True, error=str(exc))
            raise


def checkout_revision(session_id: str, revision: str) -> dict:
    with core.lock(f"model-editor-{session_id}"):
        sdir = _session_dir(session_id)
        meta = core.read_json(sdir / "session.json", None)
        if not isinstance(meta, dict):
            raise core.WorkflowError(f"未找到编辑会话：{session_id}")
        if not any(v.get("revision") == revision for v in meta.get("versions", [])):
            raise core.WorkflowError(f"版本 {revision} 不存在")
        meta["current_revision"] = revision
        meta["updated_at"] = core.now()
        core.write_json(sdir / "session.json", meta)
        return _hydrate_session(meta)


def delete_session(session_id: str) -> dict:
    with core.lock("model-editor"):
        sdir = _session_dir(session_id)
        if not sdir.is_dir():
            raise core.WorkflowError(f"未找到编辑会话：{session_id}")
        shutil.rmtree(sdir)
        return {"deleted_id": session_id, "sessions": list_sessions(), "print_authorized": False}


def analyze_session(session_id: str, *, notes: str = "") -> dict:
    """Run AI multimodal printability & modification analysis on the current edited version."""
    sess = get_session(session_id)
    cur = sess.get("current") or {}
    rev = cur.get("revision") or "v000"
    metrics = cur.get("metrics") or {}
    sdir = _session_dir(session_id)
    preview_png = sdir / rev / "preview.png"

    cfg = ai._require_cfg()
    palette = get_ams_palette()
    ams_summary = "、".join(
        f"{s['label']}={s['name']}({s['color_hex']})"
        for s in palette.get("ams_slots", [])
        if s.get("loaded")
    ) or "未检测到在机 AMS 耗材"
    sys_prompt = (
        "你是 Bambu Lab P1S 3D 打印制造专家。请结合用户的 3D 模型四视角渲染图、精确几何指标和当前 AMS 装料，"
        "给出中文可打印性评估与可直接执行的 3D 修改/配色建议。严格返回合法 JSON：\n"
        '{"summary":"简明识别这是什么模型及结构特点","printability_score":85,'
        '"strengths":["优点1"],"issues":["风险1"],'
        '"slicer_tips":["层高/支撑/填充/摆放建议"],'
        '"suggested_edits":[{"title":"简短按钮名(6-12字)","prompt":"可直接交给 AI 3D 编辑执行的中文指令"}]}'
    )
    user_text = (
        f"模型名称：{sess['name']}（版本 {rev}，源文件 {sess.get('source_filename')}）\n"
        f"当前 AMS 在机耗材：{ams_summary}\n"
        f"实测几何数据：\n{json.dumps(metrics, ensure_ascii=False, indent=2)}\n"
        + (f"用户补充关注：{notes.strip()}\n" if notes.strip() else "")
        + "请重点检查 P1S（256×256×256mm、0.4mm喷嘴、Textured PEI板）可打印性、悬垂、底面贴合、水密性，并给出 3~4 条可一键执行的修改建议（包含几何优化和可选的 AMS 配色建议）。"
    )
    user_content: list[dict] = [{"type": "text", "text": user_text}]
    if preview_png.is_file():
        b64 = base64.b64encode(preview_png.read_bytes()).decode("ascii")
        user_content.append({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}})

    raw, _ = ai._chat_completion(
        cfg,
        model=cfg.get("vision_model") or cfg["text_model"],
        messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_content}],
        temperature=0.2,
        json_mode=True,
    )
    parsed = ai._extract_json_object(raw)
    analysis = {
        "revision": rev,
        "analyzed_at": core.now(),
        "model": cfg.get("vision_model") or cfg["text_model"],
        "summary": str(parsed.get("summary") or "").strip(),
        "printability_score": max(0, min(100, int(parsed.get("printability_score") or 80))),
        "strengths": [str(x).strip() for x in (parsed.get("strengths") or []) if str(x).strip()],
        "issues": [str(x).strip() for x in (parsed.get("issues") or []) if str(x).strip()],
        "slicer_tips": [str(x).strip() for x in (parsed.get("slicer_tips") or []) if str(x).strip()],
        "suggested_edits": [
            {"title": str(x.get("title") or "").strip(), "prompt": str(x.get("prompt") or "").strip()}
            for x in (parsed.get("suggested_edits") or [])
            if isinstance(x, dict) and x.get("prompt")
        ][:5],
    }

    with core.lock(f"model-editor-{session_id}"):
        meta = core.read_json(sdir / "session.json")
        meta["analysis"] = analysis
        meta["updated_at"] = core.now()
        core.write_json(sdir / "session.json", meta)
        return _hydrate_session(meta)


def ai_edit_session(session_id: str, *, prompt: str, job_id: str | None = None) -> dict:
    """Translate user's natural-language Chinese edit request into real geometry/AMS ops and apply immediately."""
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        raise core.WorkflowError("请输入你希望 AI 如何修改该 3D 模型")

    set_progress(job_id, 8, "正在让 AI 规划 3D 几何与 AMS 配色方案…", clean_prompt[:40])
    sess = get_session(session_id)
    cur = sess.get("current") or {}
    _assert_not_split_locked(cur)
    metrics = cur.get("metrics") or {}
    cfg = ai._require_cfg()
    palette = get_ams_palette()
    ams_lines = "\n".join(
        f"  - 槽位 {s['slot']} ({s['label']}): {s['name']} | 颜色 {s['color_hex']} | 材质 {s['material']} {s['subtype']} | {'已装料' if s['loaded'] else '空槽'}"
        for s in palette.get("ams_slots", [])
    )

    sys_prompt = """你是 3D 模型几何编辑与 Bambu Lab AMS 配色工程师。根据当前模型的精确尺寸指标、AMS 耗材槽位和用户的中文指令，输出要执行的操作 JSON。
严格只输出合法 JSON：
{"explanation": "用中文简明说明即将进行的修改、尺寸变化或 AMS 配色方案", "operations": [{"type": "...", ...}]}

支持的操作类型（可组合多步）：
1. scale: 缩放
   - 等比倍率：{"type":"scale","factor":1.5}
   - 目标尺寸(mm)：{"type":"scale","target_z_mm":120,"keep_aspect":true} （也支持 target_x_mm / target_y_mm，keep_aspect=false 可单轴拉伸）
   - 三轴倍率：{"type":"scale","scale_xyz":[1.0,1.0,1.2]}
2. rotate: 旋转
   - {"type":"rotate","axis":"x"|"y"|"z","degrees":90}
3. auto_orient_flat: 居中贴地（Z=0）
   - {"type":"auto_orient_flat"}
4. mirror: 镜像
   - {"type":"mirror","axis":"x"|"y"|"z"}
5. cut_plane: 平面切割/切平底面/裁切半边
   - {"type":"cut_plane","axis":"z","offset_mm":2.0,"keep":"above"} （正 offset_mm 从最小端算起，负值从最大端算起；也可用 ratio: 0.5）
6. add_base: 底部加底座
   - {"type":"add_base","shape":"cylinder"|"rect","thickness_mm":3.0,"margin_mm":4.0}
7. drill_hole: 布尔打孔（圆孔/方孔）
   - {"type":"drill_hole","axis":"z"|"y"|"x","diameter_mm":4.0,"shape":"cylinder"|"box","x_mm":0,"y_mm":0,"z_mm":null,"depth_mm":null}
   - 注意当前模型居中在 X=0, Y=0，底面在 Z=0，顶面在 Z=dimensions_mm[2]。
8. add_text: 表面浮雕或凹刻文字（英文/数字效果最佳）
   - {"type":"add_text","text":"BAMBU","mode":"emboss"|"engrave","face":"top"|"front"|"back"|"bottom","size_mm":10,"depth_mm":1.5}
9. hollow_shell: 抽壳/设定壁厚
   - {"type":"hollow_shell","wall_thickness_mm":2.4}
10. repair_mesh: 网格修复与补洞
   - {"type":"repair_mesh"}
11. smooth: 平滑表面
   - {"type":"smooth","iterations":4,"factor":0.4}
12. paint_ams: 为 3D 模型赋予 Bambu AMS 颜色（会直接渲染到 3D 预览并写入导出 3MF 的挤出机映射！）
   - 整体单色：{"type":"paint_ams","mode":"solid","ams_slot":2}（可选指定 color_hex:"#F72323"）
   - 按高度分层多色（最适合单模型分底座/主体/顶部换色）：
     {"type":"paint_ams","mode":"height_bands","bands":[{"region":"底座","z_max_mm":5.0,"ams_slot":2},{"region":"主体","z_max_pct":100,"ams_slot":1}]}
   - 按独立部件多色（当模型含多个连通部件时）：
     {"type":"paint_ams","mode":"parts","part_slots":[1,2]}
   - 清除配色：{"type":"paint_ams","mode":"clear"}

规则：
- 所有坐标与尺寸单位均为毫米（mm），严禁超过 P1S 打印空间（256×256×256mm）除非用户明确要求。
- 若用户提到某种颜色（如红色、白色、蓝色）或 AMS 槽位号，请优先匹配上方实际已装料的 AMS 槽位号。
- 严格把自然语言转化为真实可执行的 operations 数组（至少 1 项）。"""

    user_msg = (
        f"当前模型：{sess['name']}（版本 {cur.get('revision')}）\n"
        f"当前尺寸（宽X × 深Y × 高Z）：{metrics.get('dimensions_mm')} mm\n"
        f"当前边界：min={metrics.get('bounds_min_mm')} mm, max={metrics.get('bounds_max_mm')} mm\n"
        f"独立部件数：{metrics.get('components', 1)}，水密：{metrics.get('watertight')}，悬垂占比：{metrics.get('overhang_ratio_pct')}%\n"
        f"当前打印机 AMS 耗材槽位：\n{ams_lines}\n\n"
        f"用户修改指令：{clean_prompt}"
    )

    plan_model = cfg.get("vision_model") or cfg["text_model"]
    try:
        raw, _ = ai._chat_completion(
            cfg,
            model=plan_model,
            messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_msg}],
            temperature=0.1,
            json_mode=True,
        )
        parsed = ai._extract_json_object(raw)
        ops = [x for x in (parsed.get("operations") or []) if isinstance(x, dict) and x.get("type")]
        if not ops:
            raise core.WorkflowError("AI 未能解析出可执行的 3D 几何或配色步骤，请尝试更具体地描述尺寸、结构或 AMS 颜色要求")
        explanation = str(parsed.get("explanation") or "").strip()
    except Exception as exc:
        set_progress(job_id, 100, "规划失败", str(exc), done=True, error=str(exc))
        raise

    return apply_operations(
        session_id,
        operations=ops,
        prompt=clean_prompt,
        explanation=explanation,
        job_id=job_id,
    )


_SPLIT_PREVIEW_PALETTE = [
    "#3B82F6",
    "#10B981",
    "#F59E0B",
    "#EC4899",
    "#8B5CF6",
    "#06B6D4",
    "#EF4444",
    "#84CC16",
]


def _make_cylinder_along_normal(radius: float, length: float, normal: Any, center: Any):
    """Create a 3D cylinder centered at `center`, oriented along an arbitrary unit `normal` vector."""
    np, trimesh = _require_mesh_libs()
    n = np.asarray(normal, dtype=np.float64)
    n_len = float(np.linalg.norm(n))
    n = n / n_len if n_len > 1e-8 else np.array([0.0, 0.0, 1.0])
    cyl = trimesh.creation.cylinder(radius=max(0.6, radius), height=max(1.0, length), sections=32)
    z_vec = np.array([0.0, 0.0, 1.0])
    dot = float(np.dot(z_vec, n))
    if dot < -0.9999:
        cyl.apply_transform(trimesh.transformations.rotation_matrix(math.pi, [1, 0, 0]))
    elif dot < 0.9999:
        mat = trimesh.geometry.align_vectors(z_vec, n)
        cyl.apply_transform(mat)
    cyl.apply_translation(np.asarray(center, dtype=np.float64))
    return cyl


def _resolve_cut_plane_frame(pl: dict, base_bounds: Any, base_dims: Any) -> dict:
    """Convert a simple or oblique/localized cutting plane dict into exact 3D printing Z-up vectors."""
    np, trimesh = _require_mesh_libs()
    ax = str(pl.get("axis") or "z").lower()
    if ax not in {"x", "y", "z"}:
        ax = "z"
    ax_idx = {"x": 0, "y": 1, "z": 2}[ax]
    max_span = max(1.0, float(np.max(base_dims)))

    # Position ratios (0..1 across model bbox; backward-compatible with single `ratio`)
    ratio = float(pl.get("ratio") if pl.get("ratio") is not None else 0.5)
    px = float(pl["pos_x"]) if pl.get("pos_x") is not None else (ratio if ax == "x" else 0.5)
    py = float(pl["pos_y"]) if pl.get("pos_y") is not None else (ratio if ax == "y" else 0.5)
    pz = float(pl["pos_z"]) if pl.get("pos_z") is not None else (ratio if ax == "z" else 0.5)
    px = max(0.02, min(0.98, px))
    py = max(0.02, min(0.98, py))
    pz = max(0.02, min(0.98, pz))
    origin = np.array(
        [
            float(base_bounds[0][0] + base_dims[0] * px),
            float(base_bounds[0][1] + base_dims[1] * py),
            float(base_bounds[0][2] + base_dims[2] * pz),
        ],
        dtype=np.float64,
    )

    # Compute orthonormal (u_axis, v_axis, normal) frame
    if isinstance(pl.get("normal"), list) and len(pl["normal"]) == 3:
        normal = np.asarray(pl["normal"], dtype=np.float64)
        n_norm = float(np.linalg.norm(normal))
        normal = normal / n_norm if n_norm > 1e-8 else np.array([0.0, 0.0, 1.0])
        if isinstance(pl.get("u_axis"), list) and len(pl["u_axis"]) == 3:
            u_raw = np.asarray(pl["u_axis"], dtype=np.float64)
            u_raw = u_raw - float(np.dot(u_raw, normal)) * normal
            u_len = float(np.linalg.norm(u_raw))
            u_axis = u_raw / u_len if u_len > 1e-8 else None
        else:
            u_axis = None
        if u_axis is None:
            ref = np.array([1.0, 0.0, 0.0]) if abs(normal[0]) < 0.85 else np.array([0.0, 1.0, 0.0])
            u_axis = np.cross(ref, normal)
            u_axis /= float(np.linalg.norm(u_axis)) or 1.0
        v_axis = np.cross(normal, u_axis)
        v_axis /= float(np.linalg.norm(v_axis)) or 1.0
    else:
        if ax == "x":
            base_mat = trimesh.transformations.rotation_matrix(math.radians(90.0), [0, 1, 0])[:3, :3]
        elif ax == "y":
            base_mat = trimesh.transformations.rotation_matrix(math.radians(-90.0), [1, 0, 0])[:3, :3]
        else:
            base_mat = np.eye(3, dtype=np.float64)

        rx = math.radians(float(pl.get("rot_x") or 0.0))
        ry = math.radians(float(pl.get("rot_y") or 0.0))
        rz = math.radians(float(pl.get("rot_z") or 0.0))
        rot_mat = trimesh.transformations.euler_matrix(rx, ry, rz, "sxyz")[:3, :3]
        frame = rot_mat @ base_mat
        u_axis = frame[:, 0]
        v_axis = frame[:, 1]
        normal = frame[:, 2]

    if bool(pl.get("flip_normal")):
        normal = -normal
        v_axis = -v_axis

    size_u = max(0.12, min(1.5, float(pl.get("size_u") if pl.get("size_u") is not None else 1.2)))
    size_v = max(0.12, min(1.5, float(pl.get("size_v") if pl.get("size_v") is not None else 1.2)))
    raw_scope = str(pl.get("cut_scope") or "").lower()
    if raw_scope in {"local", "full"}:
        cut_scope = raw_scope
    else:
        cut_scope = "local" if (size_u < 0.98 or size_v < 0.98) else "full"

    width_mm = round(max(4.0, max_span * size_u), 2)
    height_mm = round(max(4.0, max_span * size_v), 2)
    return {
        "axis": ax,
        "axis_idx": ax_idx,
        "origin": origin,
        "normal": normal,
        "u_axis": u_axis,
        "v_axis": v_axis,
        "size_u": round(size_u, 3),
        "size_v": round(size_v, 3),
        "width_mm": width_mm,
        "height_mm": height_mm,
        "cut_scope": cut_scope,
        "rot_x": round(float(pl.get("rot_x") or 0.0), 1),
        "rot_y": round(float(pl.get("rot_y") or 0.0), 1),
        "rot_z": round(float(pl.get("rot_z") or 0.0), 1),
    }


def _drop_tiny_debris(mesh: Any) -> Any:
    """Remove tiny disconnected surface slivers left by oblique cuts or Booleans (no networkx dependency)."""
    np, trimesh = _require_mesh_libs()
    if mesh is None or len(mesh.faces) < 24 or len(mesh.faces) > 150_000:
        return mesh
    try:
        comps = trimesh.graph.connected_components(mesh.face_adjacency, nodes=np.arange(len(mesh.faces)))
        if len(comps) <= 1:
            return mesh
        total_faces = len(mesh.faces)
        max_f = max(len(c) for c in comps)
        keep_idx = []
        verts = np.asarray(mesh.vertices, dtype=np.float64)
        faces = np.asarray(mesh.faces, dtype=np.int64)
        for c in comps:
            nf = len(c)
            if nf == max_f:
                keep_idx.append(c)
                continue
            sub_v = verts[faces[c].ravel()]
            max_dim = float(np.max(sub_v.max(axis=0) - sub_v.min(axis=0)))
            # Keep genuine sub-parts (>= 2.5% faces & >= 3.5mm), drop tiny Boolean/texture shards
            if nf >= max(16, int(total_faces * 0.025)) and max_dim >= 3.5:
                keep_idx.append(c)
        if not keep_idx or len(keep_idx) == len(comps):
            return mesh
        return _fast_submesh(mesh, np.concatenate(keep_idx))
    except Exception:
        return mesh


def _blender_seam_split(
    mesh: Any,
    *,
    origin: Any,
    normal: Any,
    u_axis: Any,
    v_axis: Any,
    width_mm: float,
    height_mm: float,
    cut_scope: str,
) -> tuple[Any | None, Any | None]:
    """True topological local/full seam-bisect split in Blender bmesh:
    - Bisects ONLY along the cutting plane (and strictly inside the (width_mm x height_mm) rectangle when cut_scope=='local').
    - NEVER creates artificial side-wall cuts like a Boolean box would.
    - Splits edges along the cut seam, separates connected topological shells, drops tiny surface slivers, and caps both halves watertight."""
    bpath = _blender_bin()
    if not bpath or len(mesh.faces) > 160_000:
        return None, None
    with tempfile.TemporaryDirectory(prefix="printlab-seamsplit-") as td:
        in_stl = Path(td) / "in.stl"
        out_lo = Path(td) / "lo.stl"
        out_hi = Path(td) / "hi.stl"
        mesh.export(str(in_stl))
        script = f"""
import bpy, bmesh
from mathutils import Vector

bpy.ops.wm.read_factory_settings(use_empty=True)
imp = bpy.ops.wm.stl_import if hasattr(bpy.ops.wm, "stl_import") else bpy.ops.import_mesh.stl
imp(filepath={str(in_stl)!r})
objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
if not objs:
    raise RuntimeError("no_mesh")
obj = objs[0]

origin = Vector({[float(x) for x in origin]!r})
normal = Vector({[float(x) for x in normal]!r}).normalized()
u_axis = Vector({[float(x) for x in u_axis]!r}).normalized()
v_axis = Vector({[float(x) for x in v_axis]!r}).normalized()
half_u = {float(width_mm) / 2.0!r}
half_v = {float(height_mm) / 2.0!r}
is_local = {bool(cut_scope == "local")!r}

bm = bmesh.new()
bm.from_mesh(obj.data)
bmesh.ops.remove_doubles(bm, verts=bm.verts[:], dist=1e-4)
bm.verts.ensure_lookup_table()
bm.edges.ensure_lookup_table()
bm.faces.ensure_lookup_table()

if is_local:
    sel_faces = set()
    sel_edges = set()
    sel_verts = set()
    margin = 1.5
    for f in bm.faces:
        ds = [(v.co - origin).dot(normal) for v in f.verts]
        if min(ds) <= 0.6 and max(ds) >= -0.6:
            # Check face centroid OR exact plane-edge intersection points inside rectangle (works for both dense sculpts & low-poly boxes!)
            hit = False
            rel_c = f.calc_center_median() - origin
            if abs(rel_c.dot(u_axis)) <= half_u + margin and abs(rel_c.dot(v_axis)) <= half_v + margin:
                hit = True
            else:
                for e in f.edges:
                    d0 = (e.verts[0].co - origin).dot(normal)
                    d1 = (e.verts[1].co - origin).dot(normal)
                    if (d0 <= 0.0 <= d1) or (d1 <= 0.0 <= d0):
                        denom = d1 - d0
                        t = (-d0 / denom) if abs(denom) > 1e-8 else 0.5
                        p_int = e.verts[0].co.lerp(e.verts[1].co, max(0.0, min(1.0, t))) - origin
                        if abs(p_int.dot(u_axis)) <= half_u + margin and abs(p_int.dot(v_axis)) <= half_v + margin:
                            hit = True
                            break
            if hit:
                sel_faces.add(f)
                for e in f.edges:
                    sel_edges.add(e)
                for v in f.verts:
                    sel_verts.add(v)
    geom = list(sel_verts) + list(sel_edges) + list(sel_faces)
else:
    geom = bm.verts[:] + bm.edges[:] + bm.faces[:]

if not geom:
    raise RuntimeError("empty_local_geom")

ret = bmesh.ops.bisect_plane(
    bm,
    geom=geom,
    plane_co=origin,
    plane_no=normal,
    clear_inner=False,
    clear_outer=False,
)
cut_edges = [e for e in ret.get("geom_cut", []) if isinstance(e, bmesh.types.BMEdge) and e.is_valid]
if not cut_edges:
    raise RuntimeError("no_cut_edges")

bmesh.ops.split_edges(bm, edges=cut_edges)
bm.faces.ensure_lookup_table()
total_faces = len(bm.faces)

# Separate into topologically connected face shells via BFS
visited = set()
components = []
for f in bm.faces:
    if f in visited:
        continue
    comp = []
    stack = [f]
    visited.add(f)
    while stack:
        cur = stack.pop()
        comp.append(cur)
        for e in cur.edges:
            for nf in e.link_faces:
                if nf not in visited:
                    visited.add(nf)
                    stack.append(nf)
    components.append(comp)

components.sort(key=len, reverse=True)
min_comp_faces = max(4, min(30, int(total_faces * 0.015)))

def comp_max_extent(comp):
    vs = list({{v for f in comp for v in f.verts}})
    xs = [v.co.x for v in vs]; ys = [v.co.y for v in vs]; zs = [v.co.z for v in vs]
    return max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))

sig = [c for c in components if len(c) >= min_comp_faces and comp_max_extent(c) >= 3.5]
if len(sig) < 2:
    raise RuntimeError("did_not_separate")

lo_faces = []
hi_faces = []
for comp in sig:
    verts_c = list({{v for f in comp for v in f.verts}})
    near_ds = []
    all_ds = []
    for v in verts_c:
        rel = v.co - origin
        d = rel.dot(normal)
        all_ds.append(d)
        if abs(d) <= 4.0 and (not is_local or (abs(rel.dot(u_axis)) <= half_u + 3.0 and abs(rel.dot(v_axis)) <= half_v + 3.0)):
            near_ds.append(d)
    score = (sum(near_ds) / len(near_ds)) if near_ds else (sum(all_ds) / len(all_ds))
    if score < 0.0:
        lo_faces.extend(comp)
    else:
        hi_faces.extend(comp)

if not lo_faces or not hi_faces:
    raise RuntimeError("same_side_components")

bm.faces.ensure_lookup_table()
for i, f in enumerate(bm.faces):
    f.index = i

def export_subset(keep_faces, out_path):
    keep_idx = {{f.index for f in keep_faces}}
    bm2 = bm.copy()
    bm2.faces.ensure_lookup_table()
    del_f = [f for f in bm2.faces if f.index not in keep_idx]
    bmesh.ops.delete(bm2, geom=del_f, context="FACES")
    del_v = [v for v in bm2.verts if not v.link_faces]
    if del_v:
        bmesh.ops.delete(bm2, geom=del_v, context="VERTS")
    open_edges = [e for e in bm2.edges if e.is_boundary]
    if open_edges:
        try:
            bmesh.ops.holes_fill(bm2, edges=open_edges, sides=0)
        except Exception:
            try:
                bmesh.ops.triangle_fill(bm2, edges=open_edges)
            except Exception:
                pass
    bmesh.ops.triangulate(bm2, faces=bm2.faces[:])
    bmesh.ops.recalc_face_normals(bm2, faces=bm2.faces[:])
    me = bpy.data.meshes.new("Part")
    bm2.to_mesh(me)
    bm2.free()
    o2 = bpy.data.objects.new("Part", me)
    bpy.context.collection.objects.link(o2)
    bpy.ops.object.select_all(action="DESELECT")
    o2.select_set(True)
    bpy.context.view_layer.objects.active = o2
    if hasattr(bpy.ops.wm, "stl_export"):
        bpy.ops.wm.stl_export(filepath=out_path, export_selected_objects=True)
    else:
        bpy.ops.export_mesh.stl(filepath=out_path, use_selection=True)

export_subset(lo_faces, {str(out_lo)!r})
export_subset(hi_faces, {str(out_hi)!r})
bm.free()
"""
        sp = Path(td) / "seamsplit.py"
        sp.write_text(script, encoding="utf-8")
        try:
            proc = subprocess.run(
                [bpath, "--background", "--python-exit-code", "1", "--python", str(sp)],
                capture_output=True,
                text=True,
                timeout=60,
            )
            if proc.returncode == 0 and out_lo.is_file() and out_hi.is_file():
                lo_m = _load_mesh_from_file(out_lo)
                hi_m = _load_mesh_from_file(out_hi)
                if len(lo_m.faces) >= 4 and len(hi_m.faces) >= 4:
                    return lo_m, hi_m
        except Exception:
            pass
    return None, None


def _compute_oblique_cross_section_centers(
    mesh: Any,
    *,
    origin: Any,
    normal: Any,
    u_axis: Any,
    v_axis: Any,
    width_mm: float,
    height_mm: float,
    cut_scope: str,
    connector_type: str,
    pin_diam: float,
    pin_depth: float,
) -> tuple[list[list[float]], float, float]:
    """Find safe pin centers, clamped diameter, and clamped depth inside an arbitrary oblique cut cross-section."""
    np, _ = _require_mesh_libs()
    verts = np.asarray(mesh.vertices, dtype=np.float64)
    rel = verts - np.asarray(origin, dtype=np.float64)
    n_proj = rel @ np.asarray(normal, dtype=np.float64)
    span_n = max(1.0, float(np.max(n_proj) - np.min(n_proj)))
    tol = max(0.8, span_n * 0.045)
    mask = np.abs(n_proj) <= tol

    u_proj_all = rel @ np.asarray(u_axis, dtype=np.float64)
    v_proj_all = rel @ np.asarray(v_axis, dtype=np.float64)
    if cut_scope == "local":
        mask = mask & (np.abs(u_proj_all) <= width_mm / 2.0 + 0.5) & (np.abs(v_proj_all) <= height_mm / 2.0 + 0.5)

    u_vals = u_proj_all[mask]
    v_vals = v_proj_all[mask]
    if len(u_vals) < 6:
        u_vals = u_proj_all
        v_vals = v_proj_all

    u_min, u_max = float(np.percentile(u_vals, 8)), float(np.percentile(u_vals, 92))
    v_min, v_max = float(np.percentile(v_vals, 8)), float(np.percentile(v_vals, 92))
    u_span = max(2.0, u_max - u_min)
    v_span = max(2.0, v_max - v_min)
    u_mid = (u_min + u_max) / 2.0
    v_mid = (v_min + v_max) / 2.0

    min_span = min(u_span, v_span)
    eff_diam = max(2.0, min(float(pin_diam), min_span * 0.34))
    eff_depth = max(2.0, min(float(pin_depth), span_n * 0.22))

    if connector_type == "snap_peg" and max(u_span, v_span) >= eff_diam * 3.0:
        if u_span >= v_span:
            off = min(u_span * 0.26, max(eff_diam * 1.1, u_span * 0.22))
            pts_uv = [(u_mid - off, v_mid), (u_mid + off, v_mid)]
        else:
            off = min(v_span * 0.26, max(eff_diam * 1.1, v_span * 0.22))
            pts_uv = [(u_mid, v_mid - off), (u_mid, v_mid + off)]
    else:
        pts_uv = [(u_mid, v_mid)]

    orig_v = np.asarray(origin, dtype=np.float64)
    ua = np.asarray(u_axis, dtype=np.float64)
    va = np.asarray(v_axis, dtype=np.float64)
    centers = [(orig_v + u * ua + v * va).tolist() for u, v in pts_uv]
    return centers, round(eff_diam, 2), round(eff_depth, 2)


def _blender_subtract_sockets(target_mesh: Any, socket_meshes: list[Any]) -> Any:
    """Subtract cylindrical socket cavities from mating split part via Blender 4.3.2 Exact Boolean."""
    bpath = _blender_bin()
    if not bpath or not socket_meshes or len(target_mesh.faces) > 120_000:
        return target_mesh
    _, trimesh = _require_mesh_libs()
    combined_cutters = socket_meshes[0] if len(socket_meshes) == 1 else trimesh.util.concatenate(socket_meshes)
    with tempfile.TemporaryDirectory(prefix="printlab-socket-") as td:
        in_stl = Path(td) / "target.stl"
        cut_stl = Path(td) / "cutters.stl"
        out_stl = Path(td) / "out.stl"
        target_mesh.export(str(in_stl))
        combined_cutters.export(str(cut_stl))
        script = f"""
import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
imp = bpy.ops.wm.stl_import if hasattr(bpy.ops.wm, "stl_import") else bpy.ops.import_mesh.stl
imp(filepath={str(in_stl)!r})
target = [o for o in bpy.context.scene.objects if o.type == "MESH"][0]
imp(filepath={str(cut_stl)!r})
cutter = [o for o in bpy.context.scene.objects if o.type == "MESH" and o != target][0]
bpy.context.view_layer.objects.active = target
mod = target.modifiers.new(name="SocketBool", type="BOOLEAN")
mod.operation = "DIFFERENCE"
mod.solver = "EXACT"
mod.use_self = True
mod.use_hole_tolerant = True
mod.object = cutter
bpy.ops.object.modifier_apply(modifier=mod.name)
bpy.data.objects.remove(cutter, do_unlink=True)
bpy.ops.object.select_all(action="DESELECT")
target.select_set(True)
bpy.context.view_layer.objects.active = target
exp = bpy.ops.wm.stl_export if hasattr(bpy.ops.wm, "stl_export") else bpy.ops.export_mesh.stl
exp(filepath={str(out_stl)!r}, export_selected_objects=True) if hasattr(bpy.ops.wm, "stl_export") else exp(filepath={str(out_stl)!r}, use_selection=True)
"""
        sp = Path(td) / "sock.py"
        sp.write_text(script, encoding="utf-8")
        try:
            proc = subprocess.run(
                [bpath, "--background", "--python-exit-code", "1", "--python", str(sp)],
                capture_output=True,
                text=True,
                timeout=45,
            )
            if proc.returncode == 0 and out_stl.is_file():
                res = _load_mesh_from_file(out_stl)
                if len(res.faces) > 0:
                    return res
        except Exception:
            pass
    return target_mesh


def _plan_split_with_ai(
    sess: dict,
    *,
    prompt: str,
    target_parts: int | None,
    custom_planes: list[dict] | None,
    connector_type: str,
) -> dict:
    """Use configured AI model to plan optimal cut planes (or analyze user's custom 3D cuts) & assembly notes."""
    cur = sess.get("current") or {}
    metrics = cur.get("metrics") or {}
    dims = metrics.get("dimensions_mm") or [50.0, 50.0, 50.0]

    def _preserve_custom_planes(raw_list: list[dict]) -> list[dict]:
        norm_p = []
        for p in raw_list[:5]:
            if not isinstance(p, dict):
                continue
            ax = str(p.get("axis") or "z").lower()
            if ax not in {"x", "y", "z"}:
                ax = "z"
            entry = {
                **p,
                "axis": ax,
                "ratio": round(max(0.05, min(0.95, float(p.get("ratio") if p.get("ratio") is not None else 0.5))), 3),
                "reason": str(p.get("reason") or "用户自定义 3D 切割面"),
            }
            norm_p.append(entry)
        return norm_p

    # Deterministic fallback if AI unavailable or fails
    def _fallback_plan() -> dict:
        if custom_planes:
            norm_p = _preserve_custom_planes(custom_planes)
            return {
                "planes": norm_p,
                "connector_type": connector_type,
                "pin_diameter_mm": 5.0,
                "pin_depth_mm": 5.0,
                "part_names": [f"零件 {i + 1}" for i in range(len(norm_p) + 1)],
                "ai_analysis": f"已按你指定的 {len(norm_p)} 个 3D 自定义切面（支持斜切与局部裁切）完成拆件，并在切面垂直方向自动生成拼装定位连接结构（公差 0.25mm）。",
            }
        n_parts = max(2, min(6, int(target_parts or 2)))
        longest_idx = int(max(range(3), key=lambda i: float(dims[i])))
        ax = ("x", "y", "z")[longest_idx]
        planes = [
            {"axis": ax, "ratio": round(i / n_parts, 3), "reason": f"沿最长轴 {ax.upper()} 均匀分段"}
            for i in range(1, n_parts)
        ]
        return {
            "planes": planes,
            "connector_type": connector_type,
            "pin_diameter_mm": 5.0,
            "pin_depth_mm": 5.0,
            "part_names": [f"分件 {i + 1}" for i in range(n_parts)],
            "ai_analysis": f"已沿最长轴 {ax.upper()} 自动拆分为 {n_parts} 个易打印分件，切面自带拼装定位销结构。",
        }

    try:
        cfg = ai._require_cfg()
    except Exception:
        return _fallback_plan()

    sys_prompt = (
        "你是 3D 打印结构拆件与拼装设计专家（Bambu Lab P1S 256×256×256mm）。\n"
        "请根据模型尺寸、用户的拆件需求或用户自定义 3D 切割面，输出最优拆件规划 JSON：\n"
        '{"planes":[{"axis":"z"|"x"|"y","ratio":0.5,"reason":"切面理由"}],'
        '"connector_type":"snap_peg"|"dowel_pin"|"none",'
        '"pin_diameter_mm":5.0,"pin_depth_mm":5.0,'
        '"part_names":["底座部件","主体部件"],'
        '"ai_analysis":"简明中文拆件分析、摆放打印方向与拼装说明"}'
        "\n规则：ratio 必须在 0.12~0.88 之间；最多 4 个切面；如果用户已经提供自定义切面 custom_planes，请严格保留用户的切面坐标，重点优化连接结构尺寸、零件命名和拼装说明。"
    )
    user_msg = (
        f"模型名称：{sess.get('name')}\n"
        f"当前尺寸（宽X × 深Y × 高Z）：{dims} mm\n"
        f"悬垂占比：{metrics.get('overhang_ratio_pct')}%，适配 P1S 热床：{metrics.get('fits_p1s_bed')}\n"
        f"期望拆件数量：{target_parts or 'AI自动判断'}\n"
        f"期望连接方式：{connector_type}\n"
        + (f"用户已手动设置的 3D 切割面：{json.dumps(custom_planes, ensure_ascii=False)}\n" if custom_planes else "")
        + (f"用户拆件要求：{prompt}\n" if prompt else "")
    )
    try:
        raw, _ = ai._chat_completion(
            cfg,
            model=cfg.get("vision_model") or cfg["text_model"],
            messages=[{"role": "system", "content": sys_prompt}, {"role": "user", "content": user_msg}],
            temperature=0.15,
            json_mode=True,
        )
        parsed = ai._extract_json_object(raw)
        if custom_planes:
            planes = _preserve_custom_planes(custom_planes)
        else:
            planes = []
            for p in (parsed.get("planes") or [])[:4]:
                if not isinstance(p, dict):
                    continue
                ax = str(p.get("axis") or "z").lower()
                if ax not in {"x", "y", "z"}:
                    continue
                ratio = max(0.10, min(0.90, float(p.get("ratio") if p.get("ratio") is not None else 0.5)))
                planes.append({"axis": ax, "ratio": round(ratio, 3), "reason": str(p.get("reason") or "AI 推荐切面")})
        if not planes:
            return _fallback_plan()
        rec_conn = str(parsed.get("connector_type") or connector_type).lower()
        if rec_conn not in {"snap_peg", "dowel_pin", "none"}:
            rec_conn = connector_type
        return {
            "planes": planes,
            "connector_type": connector_type if connector_type in {"snap_peg", "dowel_pin", "none"} else rec_conn,
            "pin_diameter_mm": max(2.5, min(12.0, float(parsed.get("pin_diameter_mm") or 5.0))),
            "pin_depth_mm": max(2.5, min(14.0, float(parsed.get("pin_depth_mm") or 5.0))),
            "part_names": [str(x).strip() for x in (parsed.get("part_names") or []) if str(x).strip()],
            "ai_analysis": str(parsed.get("ai_analysis") or "AI 已完成拆件结构规划与连接销设计。").strip(),
        }
    except Exception:
        return _fallback_plan()


def split_session(
    session_id: str,
    *,
    prompt: str = "",
    target_parts: int | None = None,
    planes: list[dict] | None = None,
    connector_type: str = "snap_peg",
    clearance_mm: float = 0.25,
    pin_diameter_mm: float = 5.0,
    pin_depth_mm: float = 5.0,
    job_id: str | None = None,
) -> dict:
    """Final-step 3D model splitting with real pin-and-socket connectors, individual part exports, and edit lock."""
    def _prog(pct: int, stage: str, detail: str = "") -> None:
        set_progress(job_id, pct, stage, detail)

    _prog(8, "正在由 AI 分析最优拆件方案与连接结构…", prompt[:40] if prompt else "")
    sess_preview = get_session(session_id)
    cur_preview = sess_preview.get("current") or {}
    _assert_not_split_locked(cur_preview)

    plan = _plan_split_with_ai(
        sess_preview,
        prompt=(prompt or "").strip(),
        target_parts=target_parts,
        custom_planes=planes,
        connector_type=(connector_type or "snap_peg").lower(),
    )
    use_planes = plan["planes"]
    eff_conn = (connector_type or plan["connector_type"] or "snap_peg").lower()
    eff_pin_d = float(pin_diameter_mm or plan["pin_diameter_mm"] or 5.0)
    eff_pin_h = float(pin_depth_mm or plan["pin_depth_mm"] or 5.0)
    eff_clear = max(0.1, min(0.8, float(clearance_mm or 0.25)))

    with core.lock(f"model-editor-{session_id}"):
        sdir = _session_dir(session_id)
        meta = core.read_json(sdir / "session.json", None)
        if not isinstance(meta, dict):
            raise core.WorkflowError(f"未找到编辑会话：{session_id}")
        parent_rev = meta.get("current_revision") or "v000"
        parent_ver = next((v for v in meta.get("versions", []) if v.get("revision") == parent_rev), None)
        _assert_not_split_locked(parent_ver)

        parent_stl = sdir / parent_rev / "model.stl"
        if not parent_stl.is_file():
            raise core.WorkflowError(f"未找到基础版本 {parent_rev} 的网格文件")

        try:
            np, trimesh = _require_mesh_libs()
            _prog(22, "正在加载模型并沿切面精确拆分网格…", f"{len(use_planes)} 个切割面")
            base_mesh = _load_mesh_from_file(parent_stl)
            base_bounds = base_mesh.bounds.copy()
            base_dims = base_bounds[1] - base_bounds[0]

            # Maintain list of pieces: each item is {"mesh": Trimesh, "offset_vec": [dx, dy, dz]}
            pieces: list[dict] = [{"mesh": base_mesh, "explode": np.zeros(3, dtype=np.float64)}]
            resolved_planes = []
            connector_notes = []

            for p_idx, pl in enumerate(use_planes, start=1):
                frame = _resolve_cut_plane_frame(pl, base_bounds, base_dims)
                origin = frame["origin"]
                normal = frame["normal"]
                u_axis = frame["u_axis"]
                v_axis = frame["v_axis"]
                width_mm = frame["width_mm"]
                height_mm = frame["height_mm"]
                cut_scope = frame["cut_scope"]
                max_diag = float(np.linalg.norm(base_dims)) + 10.0

                resolved_planes.append(
                    {
                        **pl,
                        "axis": frame["axis"],
                        "origin_mm": [round(float(x), 2) for x in origin],
                        "normal": [round(float(x), 4) for x in normal],
                        "rot_x": frame["rot_x"],
                        "rot_y": frame["rot_y"],
                        "rot_z": frame["rot_z"],
                        "width_mm": width_mm,
                        "height_mm": height_mm,
                        "cut_scope": cut_scope,
                    }
                )

                scope_tag = f"局部斜切 {width_mm:.0f}×{height_mm:.0f}mm" if cut_scope == "local" else "全截面切割"
                _prog(
                    25 + int(40 * p_idx / max(1, len(use_planes))),
                    f"正在执行第 {p_idx}/{len(use_planes)} 个切面（{scope_tag}）并生成垂直连接销…",
                    f"角度 ({frame['rot_x']}°, {frame['rot_y']}°, {frame['rot_z']}°)",
                )

                next_pieces: list[dict] = []
                for item in pieces:
                    pm = item["mesh"]
                    # Check whether piece vertices actually straddle this oblique plane
                    rel_v = np.asarray(pm.vertices, dtype=np.float64) - origin
                    n_dists = rel_v @ normal
                    n_min, n_max = float(np.min(n_dists)), float(np.max(n_dists))
                    if n_min >= -0.8 or n_max <= 0.8:
                        shift = normal * (4.0 if n_min >= -0.8 else -4.0)
                        next_pieces.append({"mesh": pm, "explode": item["explode"] + shift})
                        continue

                    low_part = None
                    high_part = None
                    used_local = cut_scope == "local"

                    # Primary path: true topological seam-bisect split (NO fake Boolean box walls, NO slivers!)
                    low_part, high_part = _blender_seam_split(
                        pm,
                        origin=origin,
                        normal=normal,
                        u_axis=u_axis,
                        v_axis=v_axis,
                        width_mm=width_mm,
                        height_mm=height_mm,
                        cut_scope=cut_scope,
                    )

                    # Only fall back to infinite plane slicing when cut_scope == "full" (NEVER expand a local cut to an infinite plane!)
                    if (low_part is None or high_part is None) and cut_scope == "full":
                        low_part = _safe_slice_mesh_plane(pm, plane_normal=(-normal).tolist(), plane_origin=origin.tolist(), cap=True)
                        high_part = _safe_slice_mesh_plane(pm, plane_normal=normal.tolist(), plane_origin=origin.tolist(), cap=True)

                    if low_part is None or len(low_part.faces) < 4 or high_part is None or len(high_part.faces) < 4:
                        next_pieces.append(item)
                        continue

                    low_part = _drop_tiny_debris(low_part)
                    high_part = _drop_tiny_debris(high_part)
                    # Skip degenerate grazing cuts where one side is a tiny sliver (< 2.5% faces or < 3.5mm)
                    min_dim_lo = float(np.max(low_part.bounding_box.extents))
                    min_dim_hi = float(np.max(high_part.bounding_box.extents))
                    if min_dim_lo < 3.5 or min_dim_hi < 3.5 or len(low_part.faces) < 12 or len(high_part.faces) < 12:
                        next_pieces.append(item)
                        continue

                    if eff_conn in {"dowel_pin", "snap_peg"}:
                        centers, real_d, real_h = _compute_oblique_cross_section_centers(
                            pm,
                            origin=origin,
                            normal=normal,
                            u_axis=u_axis,
                            v_axis=v_axis,
                            width_mm=width_mm,
                            height_mm=height_mm,
                            cut_scope="local" if used_local else "full",
                            connector_type=eff_conn,
                            pin_diam=eff_pin_d,
                            pin_depth=eff_pin_h,
                        )
                        pins = []
                        sockets = []
                        for c in centers:
                            c_arr = np.asarray(c, dtype=np.float64)
                            # Male pin extends perpendicular to oblique cut plane into high_part (+normal)
                            c_pin = c_arr + normal * ((real_h - 1.2) / 2.0)
                            pins.append(_make_cylinder_along_normal(real_d / 2.0, real_h + 1.2, normal, c_pin))
                            # Female socket cuts perpendicular into high_part (+normal) with +clearance radius
                            c_sock = c_arr + normal * ((real_h + 0.6) / 2.0 - 0.4)
                            sockets.append(_make_cylinder_along_normal(real_d / 2.0 + eff_clear, real_h + 1.4, normal, c_sock))
                        low_part = trimesh.util.concatenate([low_part, *pins])
                        high_part = _drop_tiny_debris(_blender_subtract_sockets(high_part, sockets))
                        connector_notes.append(
                            f"切面 #{p_idx}（{'局部斜切 ' + f'{width_mm:.0f}×{height_mm:.0f}mm' if used_local else '全截面'}）："
                            f"{len(centers)} 根垂直 Ø{real_d}×{real_h}mm 定位销（单边公差 {eff_clear}mm）"
                        )

                    next_pieces.append({"mesh": low_part, "explode": item["explode"] - normal * 4.5})
                    next_pieces.append({"mesh": high_part, "explode": item["explode"] + normal * 4.5})

                pieces = next_pieces

            if len(pieces) < 2:
                raise core.WorkflowError("当前切割面未能将模型拆分为多个零件，请调整切面位置重试")

            existing_nums = [int(v["revision"][1:]) for v in meta.get("versions", []) if re.fullmatch(r"v\d+", v.get("revision", ""))]
            next_rev = f"v{max(existing_nums, default=0) + 1:03d}"
            ver_dir = sdir / next_rev
            parts_dir = ver_dir / "parts"
            parts_dir.mkdir(parents=True, exist_ok=True)

            _prog(74, "正在导出独立零件文件与爆炸图 3D 预览…", f"共 {len(pieces)} 个零件")
            palette = get_ams_palette()
            scene = trimesh.Scene()
            exploded_groups = []
            plate_groups = []
            parts_meta = []
            cursor_x = 0.0

            for idx, item in enumerate(pieces, start=1):
                raw_m = item["mesh"]
                pname = (plan["part_names"][idx - 1] if idx - 1 < len(plan["part_names"]) else f"零件 {idx}")
                pcolor = _SPLIT_PREVIEW_PALETTE[(idx - 1) % len(_SPLIT_PREVIEW_PALETTE)]

                # Individual printable part: centered at X=0, Y=0, grounded Z=0
                part_grounded = _center_and_ground(raw_m.copy())
                p_stl = parts_dir / f"part_{idx:02d}.stl"
                p_3mf = parts_dir / f"part_{idx:02d}.3mf"
                part_grounded.export(str(p_stl))
                _write_multicolor_bambu_3mf(
                    [{"mesh": part_grounded, "name": pname, "ams_slot": ((idx - 1) % 4) + 1, "color_hex": pcolor, "material": "PLA"}],
                    p_3mf,
                    title=f"{meta.get('name') or session_id}-{pname}",
                    palette=palette,
                )

                p_dims = [round(float(x), 2) for x in part_grounded.bounding_box.extents]
                parts_meta.append(
                    {
                        "index": idx,
                        "name": pname,
                        "color_hex": pcolor,
                        "dimensions_mm": p_dims,
                        "triangles": int(len(part_grounded.faces)),
                        "fits_p1s_bed": bool(p_dims[0] <= P1S_BUILD_MM[0] and p_dims[1] <= P1S_BUILD_MM[1] and p_dims[2] <= P1S_BUILD_MM[2]),
                    }
                )

                # Exploded 3D viewport preview (slightly separated along cut normals so pins & seams are clearly visible)
                exp_m = raw_m.copy()
                exp_m.apply_translation(item["explode"])
                exploded_groups.append(
                    {"mesh": exp_m, "name": pname, "ams_slot": ((idx - 1) % 4) + 1, "color_hex": pcolor, "material": "PLA"}
                )
                glb_m = exp_m.copy()
                glb_m.apply_scale(0.001)
                glb_m.apply_transform(trimesh.transformations.rotation_matrix(-math.pi / 2.0, [1, 0, 0]))
                r, gg, b = _hex_to_rgb(pcolor)
                try:
                    mat = trimesh.visual.material.PBRMaterial(
                        name=f"split_part_{idx}",
                        baseColorFactor=[r, gg, b, 255],
                        metallicFactor=0.04,
                        roughnessFactor=0.52,
                    )
                    glb_m.visual = trimesh.visual.TextureVisuals(material=mat)
                except Exception:
                    pass
                scene.add_geometry(glb_m, node_name=f"split_part_{idx}", geom_name=f"split_geom_{idx}")

                # Plate layout for combined multi-part 3MF (laid side-by-side with 12mm gap for Bambu Studio)
                laid = part_grounded.copy()
                laid.apply_translation([cursor_x + p_dims[0] / 2.0, 0.0, 0.0])
                cursor_x += p_dims[0] + 12.0
                plate_groups.append(
                    {"mesh": laid, "name": pname, "ams_slot": ((idx - 1) % 4) + 1, "color_hex": pcolor, "material": "PLA"}
                )

            scene.export(str(ver_dir / "model.glb"))
            combined_exploded = trimesh.util.concatenate([g["mesh"] for g in exploded_groups])
            combined_exploded.export(str(ver_dir / "model.stl"))

            _prog(86, "正在打包合并 3MF 与全部零件 ZIP 压缩包…", "")
            _write_multicolor_bambu_3mf(
                plate_groups,
                ver_dir / "model.3mf",
                title=f"{meta.get('name') or session_id}-拆件合集",
                palette=palette,
                separate_objects=True,
            )

            # Package all individual parts + assembly guide into parts_all.zip
            guide_lines = [
                f"模型名称：{meta.get('name') or session_id}",
                f"拆件数量：{len(parts_meta)} 个零件",
                f"连接结构：{eff_conn}（单边间隙公差 {eff_clear} mm）",
                "",
                "AI 拆件与拼装说明：",
                plan["ai_analysis"],
                "",
                "连接销明细：",
                *(connector_notes or ["纯平面粘接（无定位销）"]),
                "",
                "零件清单：",
                *(f"- part_{p['index']:02d}: {p['name']} ({p['dimensions_mm'][0]}×{p['dimensions_mm'][1]}×{p['dimensions_mm'][2]} mm)" for p in parts_meta),
            ]
            with zipfile.ZipFile(ver_dir / "parts_all.zip", "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("assembly_guide.txt", "\n".join(guide_lines).encode("utf-8"))
                for p in parts_meta:
                    idx = p["index"]
                    zf.write(parts_dir / f"part_{idx:02d}.3mf", arcname=f"part_{idx:02d}_{p['name']}.3mf")
                    zf.write(parts_dir / f"part_{idx:02d}.stl", arcname=f"part_{idx:02d}_{p['name']}.stl")

            _prog(94, "正在渲染拆件爆炸图预览…", "")
            _render_fast_4view_png(combined_exploded, ver_dir / "preview.png", groups=exploded_groups)
            after_metrics = compute_mesh_metrics(base_mesh)
            core.write_json(ver_dir / "metrics.json", after_metrics)

            split_state = {
                "is_split": True,
                "locked_from_parent": parent_rev,
                "part_count": len(parts_meta),
                "connector_type": eff_conn,
                "clearance_mm": eff_clear,
                "pin_diameter_mm": eff_pin_d,
                "pin_depth_mm": eff_pin_h,
                "planes": resolved_planes,
                "connector_notes": connector_notes,
                "ai_analysis": plan["ai_analysis"],
                "parts": parts_meta,
            }
            now_iso = core.now()
            ver_record = {
                "revision": next_rev,
                "parent": parent_rev,
                "label": f"自动拆件（{len(parts_meta)} 件 · {'含连接销' if eff_conn != 'none' else '平面切分'}）",
                "prompt": prompt,
                "summary": plan["ai_analysis"],
                "op_descriptions": [f"已拆分为 {len(parts_meta)} 个零件（最终步骤锁定）"],
                "ops": [{"type": "auto_split", "planes": resolved_planes, "connector_type": eff_conn}],
                "ams_colors": None,
                "split_state": split_state,
                "metrics": after_metrics,
                "created_at": now_iso,
            }
            meta["versions"].append(ver_record)
            meta["current_revision"] = next_rev
            meta["updated_at"] = now_iso
            core.write_json(sdir / "session.json", meta)
            set_progress(job_id, 100, "拆件完成", f"已生成 {len(parts_meta)} 个带连接结构零件", done=True)
            return _hydrate_session(meta)
        except Exception as exc:
            set_progress(job_id, 100, "拆件失败", str(exc), done=True, error=str(exc))
            raise


def unsplit_session(session_id: str) -> dict:
    """Cancel split lock by switching back to the pre-split parent version."""
    with core.lock(f"model-editor-{session_id}"):
        sdir = _session_dir(session_id)
        meta = core.read_json(sdir / "session.json", None)
        if not isinstance(meta, dict):
            raise core.WorkflowError(f"未找到编辑会话：{session_id}")
        cur_rev = meta.get("current_revision") or "v000"
        cur_ver = next((v for v in meta.get("versions", []) if v.get("revision") == cur_rev), None)
        sp = (cur_ver or {}).get("split_state")
        if not isinstance(sp, dict) or not sp.get("is_split"):
            return _hydrate_session(meta)
        target_rev = sp.get("locked_from_parent") or cur_ver.get("parent") or "v000"
        if not any(v.get("revision") == target_rev for v in meta.get("versions", [])):
            target_rev = "v000"
        meta["current_revision"] = target_rev
        meta["updated_at"] = core.now()
        core.write_json(sdir / "session.json", meta)
        return _hydrate_session(meta)


def resolve_version_file(session_id: str, revision: str, filename: str) -> Path:
    allowed_top = {"model.glb", "model.stl", "model.3mf", "preview.png", "parts_all.zip"}
    is_part_file = bool(re.fullmatch(r"parts/part_\d{2}\.(stl|3mf)", str(filename or "")))
    if filename not in allowed_top and not is_part_file:
        raise core.WorkflowError("不允许下载该文件")
    if not re.fullmatch(r"v\d{3}", str(revision or "")):
        raise core.WorkflowError("无效的版本号")
    sdir = _session_dir(session_id)
    fp = core.safe_path(sdir, f"{revision}/{filename}")
    return fp
