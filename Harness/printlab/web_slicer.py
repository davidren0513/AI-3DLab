"""Headless Bambu Studio web slicing, multi-copy plate arrangement,
G-code 3D preview parser, and two-way custom filament profile sync.

Slicing NEVER triggers physical printing (`print_authorized: False`).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json
import math
import os
import re
import secrets
import subprocess
import time
import uuid
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from . import core, machine_profiles, platforms, slicer_guard

_PRESET_CACHE: dict[tuple[str, str, str], tuple[list[dict], list[dict]]] = {}

MAX_SYNC_FILES = 200
MAX_PROFILE_BYTES = 512 * 1024
P1S_PLATE_MM = (256.0, 256.0, 256.0)
P1S_USABLE_XY_MM = 236.0  # Safe margin inside 256x256 keeping clear of cutter zone

CURATED_PROCESS_PRESETS = [
    ("0.20mm Standard @BBL X1C", "0.20mm Standard @BBL P1P", "0.20 mm 标准（日常推荐）"),
    ("0.16mm Optimal @BBL X1C", "0.16mm Optimal @BBL P1P", "0.16 mm 均衡（细节与速度兼顾）"),
    ("0.16mm High Quality @BBL X1C", "0.16mm High Quality @BBL P1P", "0.16 mm 高质量（表面更细腻）"),
    ("0.12mm Fine @BBL X1C", "0.12mm Fine @BBL P1P", "0.12 mm 精细（手办与精致件）"),
    ("0.20mm Strength @BBL X1C", "0.20mm Strength @BBL P1P", "0.20 mm 强化（承重结构件）"),
    ("0.24mm Draft @BBL X1C", "0.24mm Draft @BBL P1P", "0.24 mm 快速草稿（试装打样）"),
]

PREFERRED_FILAMENT_PREFIXES = [
    "Generic PLA",
    "Bambu PLA Basic",
    "Bambu PLA Matte",
    "Bambu PLA Silk",
    "Bambu PLA Tough",
    "Generic PETG",
    "Bambu PETG HF",
    "Generic ABS",
    "Generic ASA",
    "Generic TPU",
]

BED_TYPES = [
    {"id": "Textured PEI Plate", "label": "纹理 PEI 板（Textured PEI · P1S 标配）"},
    {"id": "Smooth PEI Plate / High Temp Plate", "label": "光面 PEI / 高温板"},
    {"id": "Cool Plate SuperTack", "label": "SuperTack 低温增粘板"},
    {"id": "Engineering Plate", "label": "工程板"},
]

SUPPORT_MODES = [
    {"id": "none", "label": "关闭支撑（无悬垂时最省料）"},
    {"id": "tree_auto", "label": "自动树状支撑（推荐 · 易拆省料）"},
    {"id": "normal_auto", "label": "自动普通支撑（大面积平底悬垂）"},
]

BRIM_MODES = [
    {"id": "auto_brim", "label": "自动裙边（默认）"},
    {"id": "no_brim", "label": "无裙边"},
    {"id": "outer_only", "label": "仅外圈裙边（防细高件翘边）"},
]

GCODE_FEATURE_META = [
    {"id": 0, "key": "outer_wall", "label": "外壁", "color": "#f97316"},
    {"id": 1, "key": "inner_wall", "label": "内壁", "color": "#facc15"},
    {"id": 2, "key": "surface", "label": "顶底面/桥接", "color": "#fb923c"},
    {"id": 3, "key": "infill", "label": "内部填充", "color": "#ef4444"},
    {"id": 4, "key": "support", "label": "支撑结构", "color": "#22c55e"},
    {"id": 5, "key": "brim", "label": "裙边/擦料", "color": "#38bdf8"},
]


def custom_filaments_dir() -> Path:
    return core.ROOT / "Library/Materials/slicer-filaments"


def _tombstones_path() -> Path:
    return custom_filaments_dir() / ".tombstones.json"


def _read_tombstones() -> dict[str, int]:
    data = core.read_json(_tombstones_path(), {})
    if not isinstance(data, dict):
        return {}
    return {str(k): int(v) for k, v in data.items() if isinstance(v, (int, float))}


def _write_tombstones(data: dict[str, int]) -> None:
    path = _tombstones_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    core.write_json(path, data)


def _custom_dir_signature() -> str:
    root = custom_filaments_dir()
    if not root.is_dir():
        return "empty"
    parts = []
    for p in sorted(root.rglob("*.json")):
        if p.name.startswith(".") or not p.is_file() or p.is_symlink():
            continue
        st = p.stat()
        parts.append(f"{p.relative_to(root).as_posix()}:{st.st_size}:{int(st.st_mtime_ns)}")
    return hashlib.sha1("\n".join(parts).encode("utf-8")).hexdigest()


def _load_resolver_cls():
    spec = importlib.util.spec_from_file_location(
        "printlab_profile_resolver", Path(__file__).parents[1] / "resolve_bambu_profiles.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ProfileResolver


def _slicer_binary() -> Path | None:
    cfg = core.config()
    raw = cfg.get("slicer_path") or platforms.tool_defaults().get("slicer_path")
    if raw and Path(raw).is_file():
        return Path(raw)
    for candidate in ("/usr/local/bin/printlab-slicer", "/opt/bambu-studio/AppRun"):
        if Path(candidate).is_file():
            return Path(candidate)
    return None


def _profiles_root() -> Path | None:
    cfg = core.config()
    candidates = []
    if cfg.get("slicer_profiles_path"):
        candidates.append(Path(cfg["slicer_profiles_path"]))
    candidates.append(Path("/opt/bambu-studio/resources/profiles"))
    candidates.append(platforms.profile_directory(cfg))
    for path in candidates:
        if (path / "BBL/machine").is_dir() and (path / "BBL/process").is_dir() and (path / "BBL/filament").is_dir():
            return path
    return None


def _first_str(value) -> str:
    if isinstance(value, list) and value:
        return str(value[0] or "").strip()
    if isinstance(value, str):
        return value.strip()
    return ""


def _guess_material(name: str) -> str:
    upper = (name or "").upper()
    for mat in ("PETG", "PLA", "ABS", "ASA", "TPU", "PA", "PC"):
        if mat in upper:
            return mat
    return "PLA"


def _extract_subtype(name: str, vendor: str, material: str) -> str:
    clean = re.sub(r"\s*@.*$", "", (name or "").strip()).strip()
    if vendor:
        clean = re.sub(rf"^{re.escape(vendor)}\s*", "", clean, flags=re.IGNORECASE).strip()
    if material:
        clean = re.sub(rf"^{re.escape(material)}\s*", "", clean, flags=re.IGNORECASE).strip()
    clean = re.sub(r"\s+", " ", clean).strip(" -·")
    return clean


def _extract_vendor(name: str, raw_vendor: str) -> str:
    if raw_vendor and raw_vendor.lower() not in {"generic", "user", "unknown"}:
        return raw_vendor
    clean = re.sub(r"\s*@.*$", "", (name or "").strip()).strip()
    parts = clean.split()
    if parts:
        first = parts[0]
        if first.upper() not in {"PLA", "PETG", "ABS", "ASA", "TPU", "PA", "PC", "GENERIC"}:
            return first
    return raw_vendor or ""


def list_custom_filaments(*, include_raw: bool = False) -> list[dict]:
    root = custom_filaments_dir()
    if not root.is_dir():
        return []
    rows: list[dict] = []
    seen: set[str] = set()
    for p in sorted(root.rglob("*.json")):
        if p.name.startswith(".") or not p.is_file() or p.is_symlink():
            continue
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or p.stem).strip()
        if not name or name in seen:
            continue
        seen.add(name)
        st = p.stat()
        mtime_ms = int(st.st_mtime * 1000)
        mat = _first_str(raw.get("filament_type")) or _guess_material(name)
        vendor = _extract_vendor(name, _first_str(raw.get("filament_vendor")))
        subtype = _extract_subtype(name, vendor, mat)
        fid = str(raw.get("filament_id") or "").strip()
        nozzle_temp = _first_str(raw.get("nozzle_temperature"))
        nozzle_temp_initial = _first_str(raw.get("nozzle_temperature_initial_layer")) or nozzle_temp
        bed_temp = _first_str(raw.get("textured_plate_temp"))
        bed_temp_initial = _first_str(raw.get("textured_plate_temp_initial_layer")) or bed_temp
        flow_ratio = _first_str(raw.get("filament_flow_ratio"))
        max_vol_speed = _first_str(raw.get("filament_max_volumetric_speed"))
        display_short = re.sub(r"\s*@Bambu Lab P1S 0\.4 nozzle$", "", name).strip()
        entry = {
            "id": name,
            "label": f"★ {display_short}" + (f" ({nozzle_temp}°C)" if nozzle_temp else ""),
            "short_name": display_short,
            "material": mat,
            "vendor": vendor,
            "subtype": subtype,
            "filament_id": fid,
            "inherits": str(raw.get("inherits") or "").strip(),
            "nozzle_temp": nozzle_temp,
            "nozzle_temp_initial": nozzle_temp_initial,
            "bed_temp": bed_temp,
            "bed_temp_initial": bed_temp_initial,
            "flow_ratio": flow_ratio,
            "max_volumetric_speed": max_vol_speed,
            "source": "custom",
            "rel_path": p.relative_to(root).as_posix(),
            "abs_path": str(p),
            "mtime_ms": mtime_ms,
            "sha256": core.digest(p),
        }
        if include_raw:
            entry["raw"] = raw
        rows.append(entry)
    rows.sort(key=lambda r: (0 if r["filament_id"] else 1, r["short_name"].lower()))
    return rows


def find_filament_by_info_idx(info_idx: str | None) -> dict | None:
    """Resolve an AMS `tray_info_idx` (e.g. `Pe990916`, `P751d07e`, `GFL99`, `GFA00`) to a filament profile."""
    key = (info_idx or "").strip()
    if not key:
        return None
    for item in list_custom_filaments():
        if item.get("filament_id") and item["filament_id"].lower() == key.lower():
            return item
    opts = slicer_options()
    for item in opts.get("filament_presets") or []:
        if item.get("filament_id") and item["filament_id"].lower() == key.lower():
            return item
    return None


def _safe_rel_json_path(filename: str) -> Path:
    raw = str(filename or "").replace("\\", "/").strip().lstrip("/")
    parts = [seg for seg in raw.split("/") if seg and seg not in {".", ".."}]
    if not parts or not parts[-1].lower().endswith(".json") or parts[-1].startswith("."):
        raise core.WorkflowError(f"无效的耗材配置文件名：{filename}")
    if len(parts) >= 2 and parts[-2] == "base":
        rel = Path("base") / parts[-1]
    else:
        rel = Path(parts[-1])
    return rel


def _safe_profile_filename(name: str) -> str:
    clean = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", (name or "").strip())
    clean = re.sub(r"\s+", " ", clean).strip(" .")
    if not clean:
        raise core.WorkflowError("耗材配置名称不能为空")
    return f"{clean[:120]}.json"


def save_custom_filament(
    *,
    name: str,
    vendor: str = "",
    material: str = "PLA",
    inherits: str = "",
    nozzle_temp: int = 215,
    nozzle_temp_initial: int | None = None,
    bed_temp: int = 55,
    bed_temp_initial: int | None = None,
    flow_ratio: float = 0.98,
    max_volumetric_speed: float = 21.0,
    filament_id: str | None = None,
    original_id: str | None = None,
) -> dict:
    """Create or update a Bambu Studio compatible custom filament JSON from Web Studio."""
    clean_name = (name or "").strip()
    if not clean_name:
        raise core.WorkflowError("请输入耗材配置名称")
    mat = (material or "PLA").strip().upper()
    if mat not in {"PLA", "PETG", "ABS", "ASA", "TPU", "PA", "PC"}:
        raise core.WorkflowError("不支持的耗材类型")
    if not 150 <= int(nozzle_temp) <= 320:
        raise core.WorkflowError("喷嘴温度需在 150~320 °C 之间")
    nt_init = int(nozzle_temp_initial if nozzle_temp_initial is not None else nozzle_temp)
    if not 150 <= nt_init <= 320:
        raise core.WorkflowError("首层喷嘴温度需在 150~320 °C 之间")
    if not 0 <= int(bed_temp) <= 130:
        raise core.WorkflowError("热床温度需在 0~130 °C 之间")
    bt_init = int(bed_temp_initial if bed_temp_initial is not None else bed_temp)
    if not 0 <= bt_init <= 130:
        raise core.WorkflowError("首层热床温度需在 0~130 °C 之间")
    if not 0.5 <= float(flow_ratio) <= 1.5:
        raise core.WorkflowError("流量比例需在 0.50~1.50 之间")
    if not 1.0 <= float(max_volumetric_speed) <= 60.0:
        raise core.WorkflowError("最大体积速度需在 1~60 mm³/s 之间")

    default_inherits = {
        "PLA": "Generic PLA",
        "PETG": "Generic PETG",
        "ABS": "Generic ABS",
        "ASA": "Generic ASA",
        "TPU": "Generic TPU",
    }.get(mat, "Generic PLA")
    chosen_inherits = (inherits or "").strip() or default_inherits

    dest_root = custom_filaments_dir()
    dest_root.mkdir(parents=True, exist_ok=True)

    with core.lock("slicer-filaments"):
        existing_list = list_custom_filaments(include_raw=True)
        existing = None
        lookup_key = (original_id or clean_name).strip()
        for row in existing_list:
            if row["id"] == lookup_key or (filament_id and row.get("filament_id") == filament_id.strip()):
                existing = row
                break

        if existing:
            payload = dict(existing.get("raw") or {})
            target_path = Path(existing["abs_path"])
            # Preserve existing inherits if it was a standalone base profile (79 keys, empty inherits)
            if "inherits" in payload and not payload.get("inherits") and not (inherits or "").strip():
                chosen_inherits = ""
        else:
            payload = {
                "from": "User",
                "version": "2.0.0.0",
                "compatible_printers": ["Bambu Lab P1S 0.4 nozzle"],
            }
            fname = _safe_profile_filename(clean_name)
            target_path = (dest_root / fname).resolve()

        fid = (filament_id or payload.get("filament_id") or f"P{secrets.token_hex(4)[:7]}").strip()
        payload.update(
            {
                "from": "User",
                "name": clean_name,
                "inherits": chosen_inherits,
                "filament_id": fid,
                "filament_type": [mat],
                "filament_vendor": [(vendor or "").strip() or "User"],
                "nozzle_temperature": [str(int(nozzle_temp))],
                "nozzle_temperature_initial_layer": [str(nt_init)],
                "textured_plate_temp": [str(int(bed_temp))],
                "textured_plate_temp_initial_layer": [str(bt_init)],
                "filament_flow_ratio": [f"{float(flow_ratio):.3f}".rstrip("0").rstrip(".")],
                "filament_max_volumetric_speed": [f"{float(max_volumetric_speed):.1f}".rstrip("0").rstrip(".")],
            }
        )
        if not payload.get("compatible_printers"):
            payload["compatible_printers"] = ["Bambu Lab P1S 0.4 nozzle"]

        # Handle rename cleanly
        if existing and existing["id"] != clean_name:
            old_path = Path(existing["abs_path"])
            old_rel = existing["rel_path"]
            subdir = "base" if old_rel.startswith("base/") else ""
            new_path = (dest_root / subdir / _safe_profile_filename(clean_name)).resolve()
            if old_path != new_path:
                old_path.unlink(missing_ok=True)
                tombs = _read_tombstones()
                tombs[old_rel] = int(time.time() * 1000)
                _write_tombstones(tombs)
                target_path = new_path

        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        # Clear any tombstone for this rel_path
        rel_str = target_path.relative_to(dest_root.resolve()).as_posix()
        tombs = _read_tombstones()
        if rel_str in tombs:
            del tombs[rel_str]
            _write_tombstones(tombs)

    _PRESET_CACHE.clear()
    enriched = 0
    try:
        from . import filament_library

        enriched = filament_library.enrich_from_slicer_profiles()
    except Exception:
        pass

    custom = list_custom_filaments()
    saved = next((c for c in custom if c["id"] == clean_name), None)
    return {
        "preset": saved,
        "custom_presets": custom,
        "custom_count": len(custom),
        "enriched_spools": enriched,
        "print_authorized": False,
    }


def delete_custom_filament(profile_id: str) -> dict:
    key = (profile_id or "").strip()
    if not key:
        raise core.WorkflowError("缺少待删除的耗材配置名称")
    with core.lock("slicer-filaments"):
        existing = next(
            (r for r in list_custom_filaments() if r["id"] == key or r.get("filament_id") == key or r.get("rel_path") == key),
            None,
        )
        if not existing:
            raise core.WorkflowError(f"未找到自定义耗材配置「{key}」")
        Path(existing["abs_path"]).unlink(missing_ok=True)
        tombs = _read_tombstones()
        tombs[existing["rel_path"]] = int(time.time() * 1000)
        _write_tombstones(tombs)
    _PRESET_CACHE.clear()
    custom = list_custom_filaments()
    return {
        "deleted_id": existing["id"],
        "deleted_rel_path": existing["rel_path"],
        "custom_presets": custom,
        "custom_count": len(custom),
        "print_authorized": False,
    }


def custom_filaments_catalog(*, include_raw: bool = False) -> dict:
    custom = list_custom_filaments(include_raw=include_raw)
    return {
        "custom_presets": custom,
        "custom_count": len(custom),
        "tombstones": _read_tombstones(),
        "server_time_ms": int(time.time() * 1000),
        "print_authorized": False,
    }


def sync_custom_filaments(files: list[dict], *, replace_missing: bool = False) -> dict:
    """Two-way safe sync of Bambu Studio user filament JSON files into Library/Materials/slicer-filaments/."""
    if not isinstance(files, list):
        raise core.WorkflowError("缺少待同步的耗材配置文件列表")
    if len(files) > MAX_SYNC_FILES:
        raise core.WorkflowError(f"单次最多同步 {MAX_SYNC_FILES} 份耗材配置")

    dest_root = custom_filaments_dir()
    dest_root.mkdir(parents=True, exist_ok=True)

    written_paths: set[Path] = set()
    synced_names: list[str] = []
    kept_newer: list[str] = []
    skipped: list[dict] = []

    with core.lock("slicer-filaments"):
        tombs = _read_tombstones()
        tombs_changed = False

        for item in files:
            if not isinstance(item, dict):
                continue
            fname = str(item.get("filename") or "").strip()
            incoming_mtime = item.get("mtime_ms")
            incoming_mtime_ms = int(incoming_mtime) if isinstance(incoming_mtime, (int, float)) and incoming_mtime > 0 else None
            raw_content = item.get("content")
            if isinstance(raw_content, dict):
                parsed = raw_content
            elif isinstance(raw_content, str):
                if len(raw_content.encode("utf-8")) > MAX_PROFILE_BYTES:
                    skipped.append({"filename": fname, "reason": "超过 512 KB 上限"})
                    continue
                try:
                    parsed = json.loads(raw_content)
                except ValueError as exc:
                    skipped.append({"filename": fname, "reason": f"JSON 解析失败：{exc}"})
                    continue
            else:
                skipped.append({"filename": fname, "reason": "内容为空"})
                continue

            if not isinstance(parsed, dict) or not (parsed.get("name") or parsed.get("filament_id") or parsed.get("inherits")):
                skipped.append({"filename": fname, "reason": "不是有效的 Bambu Studio 耗材配置 JSON"})
                continue

            try:
                rel = _safe_rel_json_path(fname)
            except core.WorkflowError as exc:
                skipped.append({"filename": fname, "reason": str(exc)})
                continue

            rel_posix = rel.as_posix()
            target = (dest_root / rel).resolve()
            if not target.is_relative_to(dest_root.resolve()):
                skipped.append({"filename": fname, "reason": "路径越界"})
                continue

            # Respect newer web deletion tombstone
            if rel_posix in tombs and incoming_mtime_ms is not None and incoming_mtime_ms <= tombs[rel_posix] + 1500:
                kept_newer.append(rel_posix)
                continue

            # Respect newer web edit when caller passes mtime_ms
            if target.is_file() and incoming_mtime_ms is not None:
                server_mtime_ms = int(target.stat().st_mtime * 1000)
                if server_mtime_ms > incoming_mtime_ms + 2000:
                    written_paths.add(target)
                    kept_newer.append(rel_posix)
                    continue

            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(parsed, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            if incoming_mtime_ms is not None:
                ts = incoming_mtime_ms / 1000.0
                os.utime(target, (ts, ts))
            if rel_posix in tombs:
                del tombs[rel_posix]
                tombs_changed = True
            written_paths.add(target)
            synced_names.append(str(parsed.get("name") or rel.stem))

        if tombs_changed:
            _write_tombstones(tombs)

        removed = 0
        if replace_missing and written_paths:
            for existing in list(dest_root.rglob("*.json")):
                if existing.name.startswith("."):
                    continue
                if existing.is_file() and existing.resolve() not in written_paths:
                    existing.unlink(missing_ok=True)
                    removed += 1

    _PRESET_CACHE.clear()

    enriched = 0
    try:
        from . import filament_library

        enriched = filament_library.enrich_from_slicer_profiles()
    except Exception:
        pass

    custom = list_custom_filaments()
    return {
        "synced_count": len(synced_names),
        "kept_newer_on_server": kept_newer,
        "removed_count": removed,
        "skipped": skipped,
        "enriched_spools": enriched,
        "custom_count": len(custom),
        "custom_presets": custom,
        "synced_at": core.now(),
        "print_authorized": False,
    }


def _default_machine_name(profiles_root: Path, preferred_model: str = "Bambu Lab P1S") -> str | None:
    mdir = profiles_root / "BBL/machine"
    target = machine_profiles.model_id(preferred_model)
    preferred_file = mdir / "Bambu Lab P1S 0.4 nozzle.json"
    if target == "P1S" and preferred_file.is_file():
        return preferred_file.stem
    for p in sorted(mdir.glob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if d.get("instantiation") != "true":
            continue
        if machine_profiles.model_id(d.get("printer_model")) == target and "0.4" in p.stem:
            return d.get("name") or p.stem
    if preferred_file.is_file():
        return preferred_file.stem
    return None


def _discover_process_presets(profiles_root: Path) -> list[dict]:
    pdir = profiles_root / "BBL/process"
    presets = []
    for primary, fallback, label in CURATED_PROCESS_PRESETS:
        chosen = None
        if (pdir / f"{primary}.json").is_file():
            chosen = primary
        elif (pdir / f"{fallback}.json").is_file():
            chosen = fallback
        if chosen:
            presets.append({"id": chosen, "label": label})
    if not presets:
        for p in sorted(pdir.glob("*0.20mm*.json"))[:6]:
            presets.append({"id": p.stem, "label": p.stem})
    return presets


def _discover_filament_presets(profiles_root: Path, machine_name: str) -> list[dict]:
    custom = list_custom_filaments()
    seen: set[str] = {c["id"] for c in custom}

    fdir = profiles_root / "BBL/filament"
    Resolver = _load_resolver_cls()
    resolver = Resolver(fdir)

    official: list[dict] = []
    for p in sorted(fdir.glob("*.json")):
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            continue
        if raw.get("instantiation") != "true":
            continue
        name = raw.get("name") or p.stem
        if name in seen:
            continue
        compat = raw.get("compatible_printers")
        resolved_cache = None
        if compat is None:
            if not any(name.startswith(pref) for pref in PREFERRED_FILAMENT_PREFIXES):
                continue
            try:
                resolved_cache = resolver.resolve(name)
                compat = resolved_cache.get("compatible_printers")
            except Exception:
                continue
        if compat:
            if machine_name not in compat:
                continue
        else:
            if "@" in name and not any(tag in name for tag in ("@BBL X1C", "@BBL P1P", "@BBL P1S", "@base")):
                continue
        seen.add(name)
        mat = _first_str(raw.get("filament_type")) or _guess_material(name)
        fid = str(raw.get("filament_id") or "").strip()
        vendor = _first_str(raw.get("filament_vendor"))
        nozzle_temp = _first_str(raw.get("nozzle_temperature"))
        if resolved_cache is None and any(name.startswith(pref) for pref in PREFERRED_FILAMENT_PREFIXES):
            try:
                resolved_cache = resolver.resolve(name)
            except Exception:
                resolved_cache = None
        if resolved_cache:
            fid = fid or str(resolved_cache.get("filament_id") or "").strip()
            vendor = vendor or _first_str(resolved_cache.get("filament_vendor"))
            mat = mat or _first_str(resolved_cache.get("filament_type"))
            nozzle_temp = nozzle_temp or _first_str(resolved_cache.get("nozzle_temperature"))
        official.append(
            {
                "id": name,
                "label": name,
                "short_name": re.sub(r"\s*@.*$", "", name).strip(),
                "material": mat or _guess_material(name),
                "vendor": vendor or ("Bambu Lab" if name.startswith("Bambu ") else "Generic"),
                "subtype": _extract_subtype(name, vendor, mat),
                "filament_id": fid,
                "nozzle_temp": nozzle_temp,
                "source": "official",
            }
        )

    def _rank(item: dict) -> tuple[int, int, str]:
        nm = item["id"]
        for idx, pref in enumerate(PREFERRED_FILAMENT_PREFIXES):
            if nm == pref or nm.startswith(pref + " @"):
                return (0, idx, nm)
            if nm.startswith(pref):
                return (1, idx, nm)
        return (2, 99, nm)

    official.sort(key=_rank)
    return custom + official[:30]


def slicer_options() -> dict:
    slicer = _slicer_binary()
    profiles = _profiles_root()
    custom_list = list_custom_filaments()
    if not slicer or not profiles:
        return {
            "available": False,
            "slicer_path": str(slicer) if slicer else None,
            "profiles_path": str(profiles) if profiles else None,
            "message": "容器内尚未安装无头切片引擎，请开启 PRINTLAB_INSTALL_SLICER=1 重新构建镜像。",
            "machine": None,
            "process_presets": [],
            "filament_presets": custom_list,
            "custom_filament_count": len(custom_list),
            "plate_mm": list(P1S_PLATE_MM),
            "bed_types": BED_TYPES,
            "support_modes": SUPPORT_MODES,
            "brim_modes": BRIM_MODES,
        }

    card = core.read_json(core.ROOT / "Library/Devices/X2D/device.json", {})
    model = card.get("model") or "Bambu Lab P1S"
    machine_name = _default_machine_name(profiles, model) or "Bambu Lab P1S 0.4 nozzle"
    sig = _custom_dir_signature()
    cache_key = (str(profiles), machine_name, sig)
    if cache_key not in _PRESET_CACHE:
        _PRESET_CACHE.clear()
        _PRESET_CACHE[cache_key] = (
            _discover_process_presets(profiles),
            _discover_filament_presets(profiles, machine_name),
        )
    process_presets, filament_presets = _PRESET_CACHE[cache_key]
    return {
        "available": True,
        "slicer_path": str(slicer),
        "profiles_path": str(profiles),
        "machine": machine_name,
        "printer_model": model,
        "plate_mm": list(P1S_PLATE_MM),
        "process_presets": process_presets,
        "filament_presets": filament_presets,
        "custom_filament_count": len(custom_list),
        "bed_types": BED_TYPES,
        "support_modes": SUPPORT_MODES,
        "brim_modes": BRIM_MODES,
        "defaults": {
            "process_preset": process_presets[0]["id"] if process_presets else None,
            "filament_preset": filament_presets[0]["id"] if filament_presets else None,
            "bed_type": "Textured PEI Plate",
            "support_mode": "none",
            "infill_percent": 15,
            "wall_loops": 2,
            "brim_mode": "auto_brim",
            "copies": 1,
            "rotation_z": 0,
            "scale_percent": 100,
            "spacing_mm": 6,
        },
        "print_authorized": False,
    }


def _arrange_mesh_for_plate(
    source_stl: Path,
    out_stl: Path,
    *,
    copies: int = 1,
    rotation_z: float = 0.0,
    scale_percent: float = 100.0,
    spacing_mm: float = 6.0,
) -> dict:
    """Apply scale, Z-rotation, and multi-copy grid arrangement inside P1S 256x256 mm build plate."""
    import numpy as np
    import trimesh

    loaded = trimesh.load(str(source_stl), force="mesh")
    if isinstance(loaded, trimesh.Scene):
        mesh = loaded.to_geometry()
    else:
        mesh = loaded.copy()

    if abs(scale_percent - 100.0) > 1e-3:
        mesh.apply_scale(float(scale_percent) / 100.0)

    if abs(rotation_z % 360.0) > 1e-3:
        rad = math.radians(float(rotation_z))
        rot = trimesh.transformations.rotation_matrix(rad, [0.0, 0.0, 1.0])
        mesh.apply_transform(rot)

    bounds = mesh.bounds
    size = bounds[1] - bounds[0]
    w, d, h = float(size[0]), float(size[1]), float(size[2])
    if h > 250.0:
        raise core.WorkflowError(f"模型高度 {h:.1f} mm 超出 P1S 最大打印高度（250 mm），请缩小比例。")
    if w > P1S_USABLE_XY_MM or d > P1S_USABLE_XY_MM:
        raise core.WorkflowError(f"单件尺寸 {w:.1f}×{d:.1f} mm 超出 P1S 单盘可用范围（{P1S_USABLE_XY_MM:.0f}×{P1S_USABLE_XY_MM:.0f} mm）。")

    # Center base mesh at X=0, Y=0, Z_min=0
    cx = (bounds[0][0] + bounds[1][0]) / 2.0
    cy = (bounds[0][1] + bounds[1][1]) / 2.0
    zmin = bounds[0][2]
    mesh.apply_translation([-cx, -cy, -zmin])

    n = max(1, int(copies))
    gap = max(2.0, float(spacing_mm))

    # Pick the most compact grid (cols x rows) fitting inside P1S_USABLE_XY_MM
    best_grid = None
    best_score = float("inf")
    for cols in range(1, n + 1):
        rows = math.ceil(n / cols)
        tot_w = cols * w + (cols - 1) * gap
        tot_d = rows * d + (rows - 1) * gap
        if tot_w <= P1S_USABLE_XY_MM and tot_d <= P1S_USABLE_XY_MM:
            score = max(tot_w, tot_d) + abs(tot_w - tot_d) * 0.25
            if score < best_score:
                best_score = score
                best_grid = (cols, rows, tot_w, tot_d)

    if best_grid is None:
        max_cols = max(1, int((P1S_USABLE_XY_MM + gap) // (w + gap)))
        max_rows = max(1, int((P1S_USABLE_XY_MM + gap) // (d + gap)))
        max_fit = max_cols * max_rows
        raise core.WorkflowError(
            f"当前单件尺寸 {w:.1f}×{d:.1f} mm（间距 {gap:.0f} mm），P1S 单盘最多摆放 {max_fit} 个，无法放下 {n} 个。请减少份数或调整缩放。"
        )

    cols, rows, tot_w, tot_d = best_grid
    placements = []
    meshes = []
    start_x = -tot_w / 2.0 + w / 2.0
    start_y = -tot_d / 2.0 + d / 2.0

    for idx in range(n):
        r = idx // cols
        c = idx % cols
        # Center the last row if partially filled
        items_in_row = cols if r < rows - 1 else (n - r * cols)
        row_w = items_in_row * w + (items_in_row - 1) * gap
        row_start_x = -row_w / 2.0 + w / 2.0
        ox = row_start_x + c * (w + gap)
        oy = start_y + r * (d + gap)
        inst = mesh.copy()
        inst.apply_translation([ox, oy, 0.0])
        meshes.append(inst)
        placements.append({"index": idx + 1, "x_mm": round(128.0 + ox, 2), "y_mm": round(128.0 + oy, 2)})

    combined = meshes[0] if len(meshes) == 1 else trimesh.util.concatenate(meshes)
    out_stl.parent.mkdir(parents=True, exist_ok=True)
    combined.export(str(out_stl))
    return {
        "copies": n,
        "cols": cols,
        "rows": rows,
        "rotation_z": float(rotation_z),
        "scale_percent": float(scale_percent),
        "spacing_mm": gap,
        "single_size_mm": [round(w, 2), round(d, 2), round(h, 2)],
        "footprint_mm": [round(tot_w, 2), round(tot_d, 2), round(h, 2)],
        "placements": placements,
    }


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


def _extract_plate_preview(archive_path: Path, dest_path: Path, plate: int = 1) -> bool:
    candidates = [f"Metadata/plate_{plate}.png", f"Metadata/top_{plate}.png"]
    try:
        with zipfile.ZipFile(archive_path) as z:
            names = set(z.namelist())
            for name in candidates:
                if name in names:
                    data = z.read(name)
                    if data and len(data) <= 20 * 1024 * 1024:
                        dest_path.write_bytes(data)
                        return True
    except (zipfile.BadZipFile, OSError):
        return False
    return False


def _feature_id_for_comment(label: str) -> int:
    low = (label or "").strip().lower()
    if "support" in low:
        return 4
    if "skirt" in low or "brim" in low or "prime tower" in low or "wipe" in low:
        return 5
    if "outer wall" in low or "overhang" in low:
        return 0
    if "inner wall" in low or "vertical shell" in low:
        return 1
    if "top surface" in low or "bottom surface" in low or "solid infill" in low or "bridge" in low:
        return 2
    if "infill" in low:
        return 3
    return 0


_NUM_RE = re.compile(r"([XYZEFGIJ])([-+]?\d*\.?\d+)")


def parse_gcode_preview(archive_path: Path, *, plate: int = 1, max_segments: int = 45000) -> dict:
    """Parse real sliced G-code (`Metadata/plate_<n>.gcode`) into a compact 3D layer preview payload."""
    gcode_member = f"Metadata/plate_{plate}.gcode"
    try:
        with zipfile.ZipFile(archive_path) as z:
            if gcode_member not in z.namelist():
                raise core.WorkflowError(f"切片包中缺少 {gcode_member}")
            text = z.read(gcode_member).decode("utf-8", errors="replace")
    except (zipfile.BadZipFile, OSError) as exc:
        raise core.WorkflowError(f"读取切片 G-code 失败：{exc}") from exc

    layers: list[dict] = []
    cur_layer: dict | None = None
    cur_z = 0.2
    cur_x = 0.0
    cur_y = 0.0
    cur_e = 0.0
    abs_xyz = True
    rel_e = True  # Bambu Studio defaults to M83 relative extrusion
    in_body = False
    feature_id = 0

    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    total_raw_segments = 0

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith(";"):
            if line.startswith("; CHANGE_LAYER"):
                in_body = True
                cur_layer = {"i": len(layers) + 1, "z": round(cur_z, 3), "segs": []}
                layers.append(cur_layer)
            elif line.startswith("; Z_HEIGHT:"):
                try:
                    cur_z = float(line.split(":", 1)[1].strip())
                    if cur_layer is not None:
                        cur_layer["z"] = round(cur_z, 3)
                except ValueError:
                    pass
            elif line.startswith("; FEATURE:") or line.startswith("; TYPE:"):
                feature_id = _feature_id_for_comment(line.split(":", 1)[1])
            continue

        if ";" in line:
            line = line.split(";", 1)[0].strip()
        if not line:
            continue

        code = line.split()[0].upper()
        if code == "G90":
            abs_xyz = True
            continue
        if code == "G91":
            abs_xyz = False
            continue
        if code == "M82":
            rel_e = False
            continue
        if code == "M83":
            rel_e = True
            continue
        if code == "G92":
            for axis, val in _NUM_RE.findall(line[3:]):
                if axis == "E":
                    cur_e = float(val)
            continue
        if code not in {"G0", "G1", "G2", "G3"}:
            continue

        params = {axis: float(val) for axis, val in _NUM_RE.findall(line[2:])}
        nx = (params["X"] if abs_xyz else cur_x + params["X"]) if "X" in params else cur_x
        ny = (params["Y"] if abs_xyz else cur_y + params["Y"]) if "Y" in params else cur_y
        nz = (params["Z"] if abs_xyz else cur_z + params["Z"]) if "Z" in params else cur_z

        extruding = False
        if "E" in params:
            ev = params["E"]
            if rel_e:
                extruding = ev > 1e-6
                cur_e += ev
            else:
                extruding = ev > cur_e + 1e-6
                cur_e = ev

        moved_xy = abs(nx - cur_x) > 1e-4 or abs(ny - cur_y) > 1e-4
        if in_body and extruding and moved_xy and code in {"G1", "G2", "G3"}:
            if cur_layer is None:
                cur_layer = {"i": 1, "z": round(nz or cur_z, 3), "segs": []}
                layers.append(cur_layer)
            if 0.0 <= cur_x <= 256.0 and 0.0 <= cur_y <= 256.0 and 0.0 <= nx <= 256.0 and 0.0 <= ny <= 256.0:
                if code in {"G2", "G3"} and ("I" in params or "J" in params):
                    # Approximate arc with short polyline chords
                    cx = cur_x + params.get("I", 0.0)
                    cy = cur_y + params.get("J", 0.0)
                    r = math.hypot(cur_x - cx, cur_y - cy)
                    a0 = math.atan2(cur_y - cy, cur_x - cx)
                    a1 = math.atan2(ny - cy, nx - cx)
                    if code == "G2":
                        while a1 >= a0:
                            a1 -= 2.0 * math.pi
                    else:
                        while a1 <= a0:
                            a1 += 2.0 * math.pi
                    steps = max(2, min(10, int(abs(a1 - a0) * max(r, 1.0) / 1.5) + 1))
                    px, py = cur_x, cur_y
                    for k in range(1, steps + 1):
                        ang = a0 + (a1 - a0) * (k / steps)
                        qx = nx if k == steps else cx + r * math.cos(ang)
                        qy = ny if k == steps else cy + r * math.sin(ang)
                        cur_layer["segs"].append((feature_id, round(px, 2), round(py, 2), round(qx, 2), round(qy, 2)))
                        total_raw_segments += 1
                        px, py = qx, qy
                else:
                    cur_layer["segs"].append((feature_id, round(cur_x, 2), round(cur_y, 2), round(nx, 2), round(ny, 2)))
                    total_raw_segments += 1

                z_val = cur_layer["z"]
                min_x = min(min_x, cur_x, nx)
                max_x = max(max_x, cur_x, nx)
                min_y = min(min_y, cur_y, ny)
                max_y = max(max_y, cur_y, ny)
                min_z = min(min_z, z_val)
                max_z = max(max_z, z_val)

        cur_x, cur_y, cur_z = nx, ny, nz

    non_empty = [ly for ly in layers if ly["segs"]]
    stride = max(1, math.ceil(total_raw_segments / max(1, max_segments)))
    out_layers = []
    emitted = 0
    for idx, ly in enumerate(non_empty, start=1):
        segs = ly["segs"]
        if stride > 1 and len(segs) > stride:
            picked = segs[::stride]
        else:
            picked = segs
        flat: list = []
        for t, x1, y1, x2, y2 in picked:
            flat.extend((t, x1, y1, x2, y2))
        emitted += len(picked)
        out_layers.append({"i": idx, "z": ly["z"], "s": flat})

    if not out_layers:
        bounds = {"min": [0.0, 0.0, 0.0], "max": [0.0, 0.0, 0.0]}
    else:
        bounds = {
            "min": [round(min_x, 2), round(min_y, 2), round(min_z, 2)],
            "max": [round(max_x, 2), round(max_y, 2), round(max_z, 2)],
        }

    return {
        "schema_version": 1,
        "plate_mm": list(P1S_PLATE_MM),
        "total_layers": len(out_layers),
        "raw_segment_count": total_raw_segments,
        "segment_count": emitted,
        "bounds_mm": bounds,
        "features": GCODE_FEATURE_META,
        "layers": out_layers,
    }


def get_job_gcode_preview(pid: str, jid: str) -> dict:
    """Return cached 3D G-code toolpath preview data for a sliced print job."""
    jd = core.job_path(pid, jid)
    job = core.read_json(jd / "job.json")
    artifact = core.safe_path(jd, job.get("artifact") or "")
    sha = job.get("artifact_sha256") or core.digest(artifact)
    cache_path = jd / "gcode-preview.json"

    if cache_path.is_file():
        cached = core.read_json(cache_path, {})
        if isinstance(cached, dict) and cached.get("artifact_sha256") == sha and cached.get("layers") is not None:
            return cached

    data = parse_gcode_preview(artifact, plate=int(job.get("plate") or 1))
    data["job_id"] = job["id"]
    data["project_id"] = job["project_id"]
    data["artifact_sha256"] = sha
    core.write_json(cache_path, data)
    return data


def _resolve_profile_to(
    profiles_dir: Path,
    profile_name: str,
    output_path: Path,
    *,
    overrides: dict | None = None,
) -> dict:
    Resolver = _load_resolver_cls()
    resolver = Resolver(profiles_dir)
    try:
        resolved = resolver.resolve(profile_name)
    except ValueError as exc:
        raise core.WorkflowError(f"无法解析官方切片配置「{profile_name}」：{exc}") from exc
    if overrides:
        resolved.update(overrides)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(resolved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    receipt = {
        "schema_version": 1,
        "profile": profile_name,
        "output_sha256": core.digest(output_path),
        "source_files": list(resolver.sources.values()),
        "overrides": overrides or {},
    }
    output_path.with_suffix(".sources.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return resolved


def _resolve_filament_to(official_filament_dir: Path, profile_name: str, output_path: Path) -> dict:
    """Resolve either a user-synced custom filament profile OR an official bundled filament profile."""
    custom_match = next((c for c in list_custom_filaments() if c["id"] == profile_name), None)
    if not custom_match:
        return _resolve_profile_to(official_filament_dir, profile_name, output_path)

    custom_path = Path(custom_match["abs_path"])
    raw = json.loads(custom_path.read_text(encoding="utf-8"))
    inherits = str(raw.get("inherits") or "").strip()

    Resolver = _load_resolver_cls()
    resolver = Resolver(official_filament_dir)

    base_data: dict = {}
    if inherits:
        try:
            base_data = resolver.resolve(inherits)
        except ValueError:
            base_data = {}
    if not base_data:
        mat = _first_str(raw.get("filament_type")) or _guess_material(profile_name)
        fallback_name = {
            "PETG": "Generic PETG",
            "ABS": "Generic ABS",
            "ASA": "Generic ASA",
            "TPU": "Generic TPU",
        }.get(mat.upper(), "Generic PLA")
        try:
            base_data = resolver.resolve(fallback_name)
        except ValueError:
            base_data = {}

    merged = dict(base_data)
    for k, v in raw.items():
        if k in {"inherits", "include"}:
            continue
        merged[k] = v
    merged["name"] = profile_name

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    receipt = {
        "schema_version": 1,
        "profile": profile_name,
        "source": "custom_bambu_studio",
        "custom_file": custom_match["rel_path"],
        "custom_sha256": core.digest(custom_path),
        "inherits": inherits or None,
        "output_sha256": core.digest(output_path),
        "source_files": list(resolver.sources.values()),
    }
    output_path.with_suffix(".sources.json").write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return merged


def slice_project_web(
    pid: str,
    *,
    revision: str | None = None,
    machine_preset: str | None = None,
    process_preset: str | None = None,
    filament_preset: str | None = None,
    bed_type: str = "Textured PEI Plate",
    support_mode: str = "none",
    infill_percent: int = 15,
    wall_loops: int = 2,
    brim_mode: str = "auto_brim",
    ams_slot: int | None = None,
    spool_id: str | None = None,
    copies: int = 1,
    rotation_z: float = 0.0,
    scale_percent: float = 100.0,
    spacing_mm: float = 6.0,
) -> dict:
    slicer = _slicer_binary()
    profiles = _profiles_root()
    if not slicer or not profiles:
        raise core.WorkflowError("容器内尚未安装无头 Bambu Studio 切片引擎，暂不支持网页一键切片。")

    if support_mode not in {"none", "tree_auto", "normal_auto"}:
        raise core.WorkflowError("不支持的支撑模式")
    if brim_mode not in {"auto_brim", "no_brim", "outer_only"}:
        raise core.WorkflowError("不支持的裙边模式")
    if not 0 <= int(infill_percent) <= 100:
        raise core.WorkflowError("填充率需在 0% 到 100% 之间")
    if not 1 <= int(wall_loops) <= 10:
        raise core.WorkflowError("壁厚层数需在 1 到 10 层之间")
    if ams_slot is not None and not 0 <= int(ams_slot) <= 15:
        raise core.WorkflowError("AMS 槽位索引无效")
    if not 1 <= int(copies) <= 25:
        raise core.WorkflowError("单盘打印份数需在 1 到 25 个之间")
    if not 10.0 <= float(scale_percent) <= 300.0:
        raise core.WorkflowError("缩放比例需在 10% 到 300% 之间")
    if not 2.0 <= float(spacing_mm) <= 40.0:
        raise core.WorkflowError("件间距需在 2 到 40 mm 之间")

    pp = core.project_path(pid)
    project = core.read_json(pp / "project.json")
    project_id = project["id"]
    rev = revision or project.get("current_revision")
    if not rev:
        raise core.WorkflowError("该项目尚未生成模型版本，请先在 AI 设计台构建模型。")

    source_stl = core.safe_path(pp, f"Exports/{rev}/model.stl")
    manifest = core.read_json(pp / f"Exports/{rev}/build.json", {})
    if manifest.get("verified") is not True:
        raise core.WorkflowError(f"版本 {rev} 尚未通过几何水密与体积校验，请先修复后再切片。")

    opts = slicer_options()
    chosen_machine = machine_preset or opts.get("machine") or "Bambu Lab P1S 0.4 nozzle"
    chosen_process = process_preset or (opts["defaults"]["process_preset"] if opts.get("defaults") else None)
    chosen_filament = filament_preset or (opts["defaults"]["filament_preset"] if opts.get("defaults") else None)
    if not chosen_process or not chosen_filament:
        raise core.WorkflowError("未找到可用的官方工艺或耗材切片预设，请检查容器切片配置目录。")

    process_overrides = {
        "curr_bed_type": bed_type or "Textured PEI Plate",
        "enable_support": "1" if support_mode != "none" else "0",
        "sparse_infill_density": f"{int(infill_percent)}%",
        "wall_loops": str(int(wall_loops)),
        "brim_type": brim_mode,
    }
    if support_mode == "tree_auto":
        process_overrides["support_type"] = "tree(auto)"
    elif support_mode == "normal_auto":
        process_overrides["support_type"] = "normal(auto)"

    with core.project_write_lock(pp):
        jid = "J" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
        jd = core.safe_path(pp, f"Print/{jid}", require_file=False)
        prof_dir = jd / "Profiles"
        prof_dir.mkdir(parents=True, exist_ok=False)

        m_path = prof_dir / "00-machine.json"
        p_path = prof_dir / "01-process.json"
        f_path = prof_dir / "02-filament.json"
        plate_layout = None
        slice_input_stl = source_stl
        try:
            _resolve_profile_to(profiles / "BBL/machine", chosen_machine, m_path)
            _resolve_profile_to(profiles / "BBL/process", chosen_process, p_path, overrides=process_overrides)
            _resolve_filament_to(profiles / "BBL/filament", chosen_filament, f_path)
            if int(copies) > 1 or abs(float(rotation_z) % 360.0) > 1e-3 or abs(float(scale_percent) - 100.0) > 1e-3:
                arranged_stl = jd / "Input/arranged.stl"
                plate_layout = _arrange_mesh_for_plate(
                    source_stl,
                    arranged_stl,
                    copies=int(copies),
                    rotation_z=float(rotation_z),
                    scale_percent=float(scale_percent),
                    spacing_mm=float(spacing_mm),
                )
                slice_input_stl = arranged_stl
        except Exception:
            for item in jd.rglob("*"):
                if item.is_file():
                    item.unlink(missing_ok=True)
            for sub in sorted(jd.rglob("*"), reverse=True):
                if sub.is_dir():
                    try:
                        sub.rmdir()
                    except OSError:
                        pass
            try:
                jd.rmdir()
            except OSError:
                pass
            raise

        artifact_name = "sliced.gcode.3mf"
        out_path = jd / artifact_name
        cmd = [
            str(slicer),
            "--load-settings",
            f"{m_path};{p_path}",
            "--load-filaments",
            str(f_path),
            "--arrange",
            "1",
            "--slice",
            "1",
            "--export-3mf",
            str(out_path),
            str(slice_input_stl),
        ]

        now_iso = core.now()
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
        except subprocess.TimeoutExpired as exc:
            raise core.WorkflowError("网页切片超时（超过 5 分钟），模型面数可能过高。") from exc

        log_text = (proc.stdout or "") + ("\n" if proc.stdout and proc.stderr else "") + (proc.stderr or "")
        (jd / "slicing.log").write_text(log_text, encoding="utf-8")

        if proc.returncode != 0 or not out_path.is_file():
            tail = "\n".join(line for line in log_text.splitlines()[-10:] if line.strip())
            raise core.WorkflowError(f"切片引擎执行失败（exit {proc.returncode}）：{tail or '请查看 slicing.log'}")

        core.validate_3mf(out_path, plate=1)
        meta = core.slice_metadata(out_path, plate=1)
        startup_audit = None
        try:
            startup_audit = slicer_guard.assert_safe_archive(out_path, plate=1)
        except core.WorkflowError as exc:
            startup_audit = {"warning": str(exc)}

        filaments = _parse_sliced_filaments(out_path, plate=1)
        preview_ok = _extract_plate_preview(out_path, jd / "plate_1.png", plate=1)
        sha = core.digest(out_path)

        # Pre-generate 3D G-code preview cache right after slicing so opening 3D preview is instant
        gcode_preview_meta = None
        try:
            gp = parse_gcode_preview(out_path, plate=1)
            gp["job_id"] = jid
            gp["project_id"] = project_id
            gp["artifact_sha256"] = sha
            core.write_json(jd / "gcode-preview.json", gp)
            gcode_preview_meta = {
                "total_layers": gp["total_layers"],
                "segment_count": gp["segment_count"],
                "bounds_mm": gp["bounds_mm"],
            }
        except Exception:
            gcode_preview_meta = None

        safe_proj = re.sub(r"[^A-Za-z0-9_-]+", "", project_id) or "job"
        copies_suffix = f"_x{int(copies)}" if int(copies) > 1 else ""
        friendly_name = f"{safe_proj}_{rev}_{chosen_process.split(' ')[0]}{copies_suffix}.gcode.3mf"

        cfg = core.config()
        job = {
            "id": jid,
            "name": friendly_name,
            "project_id": project_id,
            "revision": rev,
            "plate": 1,
            "artifact": artifact_name,
            "artifact_sha256": sha,
            "source_hashes": core.revision_files(pp, rev),
            "profile_hashes": {str(x.relative_to(jd)): core.digest(x) for x in prof_dir.iterdir() if x.is_file()},
            "printer_id": cfg.get("printer_id"),
            "bambuddy_url": cfg.get("bambuddy_url"),
            "mapping": {"ams_slot": ams_slot, "spool_id": spool_id},
            "requested_bed_type": bed_type,
            "plate_preview": "plate_1.png" if preview_ok else None,
            "plate_preview_url": f"/api/files/{project_id}/Print/{jid}/plate_1.png" if preview_ok else None,
            "gcode_preview_url": f"/api/workflow/projects/{project_id}/jobs/{jid}/preview-data",
            "gcode_preview_meta": gcode_preview_meta,
            "plate_layout": plate_layout,
            "state": "awaiting_approval",
            "source": "web_studio_slicer",
            "slicer_path": str(slicer),
            "slicer_sha256": core.digest(slicer),
            "slice_options": {
                "machine_preset": chosen_machine,
                "process_preset": chosen_process,
                "filament_preset": chosen_filament,
                "bed_type": bed_type,
                "support_mode": support_mode,
                "infill_percent": int(infill_percent),
                "wall_loops": int(wall_loops),
                "brim_mode": brim_mode,
                "ams_slot": ams_slot,
                "spool_id": spool_id,
                "copies": int(copies),
                "rotation_z": float(rotation_z),
                "scale_percent": float(scale_percent),
                "spacing_mm": float(spacing_mm),
            },
            "created_at": now_iso,
            "updated_at": now_iso,
            "filaments": filaments,
            "startup_audit": startup_audit,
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
        "plate_preview_url": job["plate_preview_url"],
        "gcode_preview_url": job["gcode_preview_url"],
        "print_authorized": False,
    }
