"""Persistent local Filament Library with automatic Bambu AMS sync and empty-spool lifecycle.

Stores all user spools and storage boxes in Library/Materials/spools-library.json.
- Any spool seen in AMS is automatically added and kept up-to-date.
- Official RFID remaining percentages refresh remaining weight automatically.
- Third-party spools (remain == -1) preserve user-entered/weighed amounts without fabricating values.
- Spools that reach 0% / 0g transition to `empty_spool` and are preserved until the user deletes or refills them.
"""
from __future__ import annotations

import datetime as dt
import math
import re
from pathlib import Path

from . import core

LIBRARY_REL = "Library/Materials/spools-library.json"
DEFAULT_BOXES = [
    {
        "id": "box-ams-a",
        "name": "AMS A 在机盒",
        "kind": "ams",
        "capacity": 4,
        "description": "连接在打印机上的 AMS 4 槽供料盒，自动实时同步装料与温湿度",
        "built_in": True,
        "humidity": None,
        "humidity_raw": None,
        "temp_c": None,
    },
    {
        "id": "box-dry-a",
        "name": "常用防潮箱 A",
        "kind": "drybox",
        "capacity": 6,
        "description": "日常主力 PLA / PETG 防潮收纳盒",
        "built_in": False,
    },
    {
        "id": "box-dry-b",
        "name": "备用密封盒 B",
        "kind": "drybox",
        "capacity": 6,
        "description": "TPU / ABS / ASA / 支撑料及备用卷",
        "built_in": False,
    },
    {
        "id": "box-unopened",
        "name": "未拆封库存区",
        "kind": "unopened_stock",
        "capacity": 24,
        "description": "真空未拆封全新耗材库存，拆封后可一键移入防潮盒或装入 AMS",
        "built_in": False,
    },
    {
        "id": "box-empty",
        "name": "空盘待处理区",
        "kind": "empty_bin",
        "capacity": 24,
        "description": "已用完的耗材保留空盘，由你决定删除空盘或重新补料",
        "built_in": True,
    },
]

STANDARD_MATERIALS = ("PLA", "PETG", "TPU", "ABS", "ASA", "PA", "PC", "PVA", "Support", "Other")

COLOR_PALETTE = [
    ("纯白", (245, 245, 245)),
    ("象牙白", (235, 228, 212)),
    ("炭黑", (28, 30, 34)),
    ("深空灰", (92, 98, 108)),
    ("浅灰", (176, 182, 190)),
    ("烈焰红", (235, 38, 38)),
    ("酒红", (148, 28, 42)),
    ("珊瑚粉", (240, 128, 140)),
    ("活力橙", (242, 120, 28)),
    ("柠檬黄", (244, 212, 42)),
    ("暖金", (212, 168, 56)),
    ("草绿", (56, 178, 76)),
    ("墨绿", (26, 98, 62)),
    ("薄荷青", (68, 206, 188)),
    ("天空蓝", (56, 168, 242)),
    ("钴蓝", (40, 80, 224)),
    ("深海蓝", (22, 46, 124)),
    ("薰衣草紫", (142, 92, 224)),
    ("棕色", (134, 84, 48)),
]


def _library_path() -> Path:
    return core.ROOT / LIBRARY_REL


def _normalize_hex(raw: str | None) -> str:
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", (raw or "").strip())
    if len(cleaned) >= 6:
        return "#" + cleaned[:6].upper()
    return "#94A3B8"


def _guess_color_name(hex_color: str) -> str:
    h = _normalize_hex(hex_color).lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    best_name, best_dist = "自定义色", 1e18
    for name, (cr, cg, cb) in COLOR_PALETTE:
        dist = (r - cr) ** 2 + (g - cg) ** 2 + (b - cb) ** 2
        if dist < best_dist:
            best_name, best_dist = name, dist
    return best_name


def _normalize_material(raw: str | None) -> str:
    val = (raw or "").strip()
    if not val:
        return "Other"
    upper = val.upper()
    for std in ("PLA", "PETG", "TPU", "ABS", "ASA", "PVA", "PC", "PA"):
        if upper == std or upper.startswith(std + "-") or upper.startswith(std + " "):
            return std
    if "SUPPORT" in upper:
        return "Support"
    return val[:24]


def _compute_status(remaining_grams: float | None, remaining_percent: int | None, current_status: str = "active", unopened: bool = False) -> str:
    if unopened:
        return "unopened"
    if remaining_percent is not None and remaining_percent <= 0:
        return "empty_spool"
    if remaining_grams is not None and remaining_grams <= 0:
        return "empty_spool"
    if current_status == "empty_spool" and remaining_percent is None and remaining_grams is None:
        return "empty_spool"
    if (remaining_percent is not None and remaining_percent <= 20) or (remaining_grams is not None and remaining_grams <= 150):
        return "low"
    return "active"


def _default_state() -> dict:
    return {
        "schema_version": 1,
        "next_spool_seq": 1,
        "updated_at": core.now(),
        "last_ams_sync_at": None,
        "boxes": [dict(b) for b in DEFAULT_BOXES],
        "spools": [],
    }


_PROTECTED_BOX_KINDS = {"ams", "empty_bin"}
_REUSABLE_STORAGE_KINDS = {"drybox", "cabinet", "shelf"}
_REMOVABLE_DEFAULT_IDS = {"box-dry-a", "box-dry-b", "box-unopened"}


def _is_reusable_storage_box(box_id: str | None, boxes_by_id: dict[str, dict]) -> bool:
    if not box_id or box_id not in boxes_by_id:
        return False
    return str(boxes_by_id[box_id].get("kind") or "") in _REUSABLE_STORAGE_KINDS


def _pick_return_box_id(
    data: dict,
    boxes_by_id: dict[str, dict],
    *,
    vacated_box_id: str | None = None,
    preferred_box_id: str | None = None,
    exclude_spool_id: str | None = None,
) -> str:
    """Choose the physical storage box for a spool unloaded/displaced from AMS.

    Priority:
    1) The reusable storage box (`drybox`/`cabinet`/`shelf`) just vacated by the incoming spool in the same AMS slot.
    2) The unloaded spool's own `previous_box_id` if it is a reusable storage box with remaining capacity.
    3) Any other reusable storage box with remaining capacity (ordered by box kind/name).
    4) `previous_box_id` (even if full) or fallback drybox.
    """
    if _is_reusable_storage_box(vacated_box_id, boxes_by_id):
        return str(vacated_box_id)

    counts: dict[str, int] = {}
    for s in data.get("spools", []):
        if exclude_spool_id and s.get("id") == exclude_spool_id:
            continue
        bid = s.get("box_id")
        if bid:
            counts[bid] = counts.get(bid, 0) + 1

    def _has_room(bid: str) -> bool:
        cap = int(boxes_by_id[bid].get("capacity") or 0)
        return cap <= 0 or counts.get(bid, 0) < cap

    if _is_reusable_storage_box(preferred_box_id, boxes_by_id) and _has_room(str(preferred_box_id)):
        return str(preferred_box_id)

    for b in sorted(data.get("boxes", []), key=_box_sort_key):
        bid = b.get("id")
        if _is_reusable_storage_box(bid, boxes_by_id) and _has_room(str(bid)):
            return str(bid)

    if _is_reusable_storage_box(preferred_box_id, boxes_by_id):
        return str(preferred_box_id)

    return _fallback_storage_box_id(data)
_BOX_KIND_ORDER = {
    "ams": 0,
    "drybox": 1,
    "unopened_stock": 2,
    "cabinet": 3,
    "shelf": 4,
    "empty_bin": 5,
}


def _box_sort_key(box: dict) -> tuple:
    kind = str(box.get("kind") or "drybox")
    rank = _BOX_KIND_ORDER.get(kind, 99)
    name = re.sub(r"\s+", "", str(box.get("name") or "")).lower()
    parts = [
        (0, int(tok)) if tok.isdigit() else (1, tok)
        for tok in re.split(r"(\d+)", name)
        if tok
    ]
    return (rank, parts, str(box.get("id") or ""))


def _fallback_storage_box_id(data: dict, *, prefer_unopened: bool = False) -> str:
    """Pick an existing storage box ID cleanly even if user renamed or deleted default boxes."""
    boxes = data.get("boxes") or []
    if prefer_unopened:
        for b in boxes:
            if b.get("kind") == "unopened_stock":
                return b["id"]
    for b in boxes:
        if b.get("kind") in {"drybox", "shelf", "cabinet"}:
            return b["id"]
    for b in boxes:
        if b.get("kind") not in _PROTECTED_BOX_KINDS:
            return b["id"]
    # If user deleted every non-AMS storage box, create a clean fallback box on demand
    fallback = {
        "id": "box-storage-default",
        "name": "默认收纳盒",
        "kind": "unopened_stock" if prefer_unopened else "drybox",
        "capacity": 12,
        "description": "自动补建的收纳盒，可随时修改或删除",
        "built_in": False,
    }
    insert_at = max(0, len(boxes) - 1)
    boxes.insert(insert_at, fallback)
    return fallback["id"]


def _load() -> dict:
    path = _library_path()
    data = core.read_json(path, None)
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        data = _default_state()
    removed_defaults = set(data.get("removed_default_boxes") or [])
    if not isinstance(data.get("boxes"), list):
        data["boxes"] = []
    # Unlock previously hardcoded default storage boxes so users can edit/delete them
    for b in data["boxes"]:
        if isinstance(b, dict) and b.get("id") in _REMOVABLE_DEFAULT_IDS and b.get("built_in"):
            b["built_in"] = False
    existing_box_ids = {b.get("id") for b in data.get("boxes", []) if isinstance(b, dict)}
    for default_box in DEFAULT_BOXES:
        if default_box["id"] in removed_defaults and default_box["kind"] not in _PROTECTED_BOX_KINDS:
            continue
        if default_box["id"] not in existing_box_ids:
            if default_box["id"] == "box-unopened":
                empty_idx = next((i for i, b in enumerate(data["boxes"]) if b.get("id") == "box-empty"), len(data["boxes"]))
                data["boxes"].insert(empty_idx, dict(default_box))
            else:
                data["boxes"].append(dict(default_box))
    if not isinstance(data.get("spools"), list):
        data["spools"] = []
    if not isinstance(data.get("next_spool_seq"), int) or data["next_spool_seq"] < 1:
        nums = []
        for sp in data["spools"]:
            m = re.fullmatch(r"SP(\d+)", str(sp.get("id") or ""))
            if m:
                nums.append(int(m.group(1)))
        data["next_spool_seq"] = max(nums, default=0) + 1
    return data


def _save(data: dict) -> dict:
    data["updated_at"] = core.now()
    path = _library_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    core.write_json(path, data)
    return data


def _allocate_spool_id(data: dict) -> str:
    seq = int(data.get("next_spool_seq") or 1)
    used = {sp.get("id") for sp in data.get("spools", [])}
    while f"SP{seq:03d}" in used:
        seq += 1
    data["next_spool_seq"] = seq + 1
    return f"SP{seq:03d}"


def _valid_rfid_uuid(raw: str | None) -> str | None:
    clean = re.sub(r"[^0-9A-Fa-f]", "", (raw or "").strip())
    if len(clean) >= 16 and set(clean) != {"0"}:
        return clean.upper()
    return None


# Drying cycle defaults (days) assuming semi-sealed drybox / AMS with desiccant.
# Adjusted dynamically by storage box kind (`drybox`/`ams`: 1.0x, `cabinet`: 0.7x, `shelf`: 0.45x).
_DRYING_BASE_PROFILE: dict[str, tuple[int, str, str]] = {
    "PLA": (45, "50–55°C", "6–8h"),
    "PLA_SILK": (30, "50–55°C", "6–8h"),
    "PETG": (21, "60–65°C", "6–8h"),
    "ABS": (30, "75–80°C", "6–8h"),
    "ASA": (30, "75–80°C", "6–8h"),
    "PC": (14, "80–85°C", "8h"),
    "TPU": (10, "65–70°C", "6–8h"),
    "PA": (5, "80–90°C", "8–12h"),
    "PVA": (7, "50–55°C", "6–8h"),
    "SUPPORT": (7, "50–55°C", "6–8h"),
}

_BOX_DRYING_FACTOR: dict[str, float] = {
    "drybox": 1.0,
    "ams": 1.0,
    "cabinet": 0.7,
    "shelf": 0.45,
}


def _compute_drying_status(
    sp: dict,
    boxes_by_id: dict[str, dict],
    now_utc: dt.datetime | None = None,
) -> dict:
    """Compute real-time moisture/drying countdown for a spool based on material, subtype & box kind."""
    status = sp.get("status")
    box_obj = boxes_by_id.get(sp.get("box_id") or "") or {}
    box_kind = str(box_obj.get("kind") or "drybox")

    mat = str(sp.get("material") or "PLA").strip().upper()
    sub = str(sp.get("subtype") or "").strip().lower()
    if mat == "PLA" and ("silk" in sub or "丝绸" in sub):
        base_days, rec_temp, rec_hours = _DRYING_BASE_PROFILE["PLA_SILK"]
    else:
        base_days, rec_temp, rec_hours = _DRYING_BASE_PROFILE.get(mat, (30, "55–60°C", "6–8h"))

    factor = _BOX_DRYING_FACTOR.get(box_kind, 1.0)
    custom_days = sp.get("dry_cycle_days")
    if isinstance(custom_days, (int, float)) and custom_days >= 1:
        cycle_days = max(1, int(round(float(custom_days))))
    else:
        cycle_days = max(1, int(round(base_days * factor)))

    if status in {"unopened", "empty_spool"} or box_kind in {"unopened_stock", "empty_bin"}:
        return {
            "applicable": False,
            "state": "unopened" if status == "unopened" else "na",
            "cycle_days": cycle_days,
            "days_elapsed": 0.0,
            "days_remaining": float(cycle_days),
            "percent_remaining": 100,
            "last_dried_at": sp.get("last_dried_at"),
            "due_at": None,
            "recommended_temp_c": rec_temp,
            "recommended_hours": rec_hours,
        }

    ref_now = now_utc or dt.datetime.now(dt.timezone.utc)
    anchor_raw = sp.get("last_dried_at") or sp.get("first_seen_at") or sp.get("updated_at")
    anchor_dt = ref_now
    if anchor_raw:
        try:
            anchor_dt = dt.datetime.fromisoformat(str(anchor_raw).replace("Z", "+00:00"))
            if anchor_dt.tzinfo is None:
                anchor_dt = anchor_dt.replace(tzinfo=dt.timezone.utc)
        except ValueError:
            anchor_dt = ref_now

    elapsed_days = max(0.0, (ref_now - anchor_dt).total_seconds() / 86400.0)
    remaining_days = max(0.0, cycle_days - elapsed_days)
    pct_rem = max(0, min(100, int(round((remaining_days / cycle_days) * 100.0)))) if cycle_days > 0 else 0
    warn_window = max(2.0, cycle_days * 0.2)
    if remaining_days <= 0.0:
        dstate = "damp"
    elif remaining_days <= warn_window:
        dstate = "warning"
    else:
        dstate = "dry"

    due_dt = anchor_dt + dt.timedelta(days=cycle_days)
    return {
        "applicable": True,
        "state": dstate,
        "cycle_days": cycle_days,
        "days_elapsed": round(elapsed_days, 1),
        "days_remaining": round(remaining_days, 1),
        "percent_remaining": pct_rem,
        "last_dried_at": anchor_dt.isoformat(),
        "due_at": due_dt.isoformat(),
        "recommended_temp_c": rec_temp,
        "recommended_hours": rec_hours,
    }


def _build_view(data: dict) -> dict:
    spools = data.get("spools", [])
    boxes = sorted(data.get("boxes", []), key=_box_sort_key)
    boxes_by_id = {b["id"]: b for b in boxes}
    now_utc = dt.datetime.now(dt.timezone.utc)
    categories: dict[str, int] = {}
    in_ams = 0
    low_count = 0
    empty_count = 0
    unopened_count = 0
    active_count = 0
    damp_count = 0
    enriched_spools: list[dict] = []
    for sp in spools:
        drying = _compute_drying_status(sp, boxes_by_id, now_utc=now_utc)
        sp_out = {**sp, "drying": drying}
        enriched_spools.append(sp_out)
        mat = sp.get("material") or "Other"
        categories[mat] = categories.get(mat, 0) + 1
        if sp.get("ams_slot"):
            in_ams += 1
        if drying.get("applicable") and drying.get("state") == "damp":
            damp_count += 1
        st = sp.get("status")
        if st == "empty_spool":
            empty_count += 1
        elif st == "unopened":
            unopened_count += 1
        elif st == "low":
            low_count += 1
            active_count += 1
        else:
            active_count += 1

    return {
        "schema_version": 1,
        "updated_at": data.get("updated_at"),
        "last_ams_sync_at": data.get("last_ams_sync_at"),
        "boxes": boxes,
        "spools": enriched_spools,
        "categories": sorted(categories.items(), key=lambda kv: (-kv[1], kv[0])),
        "summary": {
            "total": len(enriched_spools),
            "active": active_count,
            "unopened": unopened_count,
            "in_ams": in_ams,
            "low": low_count,
            "empty_spools": empty_count,
            "damp": damp_count,
            "material_types": len(categories),
            "box_count": len(boxes),
        },
        "storage_path": LIBRARY_REL,
        "print_authorized": False,
    }


def view() -> dict:
    with core.lock("filament-library"):
        data = _load()
        return _build_view(data)


def _tray_fingerprint(material: str | None, color_hex: str | None, info_idx: str | None = "") -> str:
    return f"{_normalize_material(material)}|{_normalize_hex(color_hex)}|{(info_idx or '').strip()}"


def sync_from_device(normalized_printer: dict, observed_iso: str | None = None) -> dict:
    """Sync live Bambu AMS/external slots into the persistent filament library."""
    observed = observed_iso or core.now()
    ams_units = normalized_printer.get("ams") or []
    added, updated, emptied, unloaded = [], [], [], []

    with core.lock("filament-library"):
        data = _load()
        boxes_by_id = {b["id"]: b for b in data["boxes"]}
        spools = data["spools"]

        # Ensure an AMS box exists for each detected AMS unit
        active_slot_keys: set[str] = set()
        seen_spool_ids: set[str] = set()
        vacated_box_by_slot: dict[str, str] = {}

        for unit in ams_units:
            if not isinstance(unit, dict):
                continue
            uid = int(unit.get("id") or 0)
            ams_label = f"AMS {chr(65 + uid)}"
            box_id = f"box-ams-{chr(97 + uid)}"
            if box_id not in boxes_by_id:
                new_box = {
                    "id": box_id,
                    "name": f"{ams_label} 在机盒",
                    "kind": "ams",
                    "capacity": 4,
                    "description": f"连接在打印机上的 {ams_label} 4 槽供料盒，自动实时同步装料与温湿度",
                    "built_in": True,
                }
                data["boxes"].insert(0, new_box)
                boxes_by_id[box_id] = new_box
            boxes_by_id[box_id]["humidity"] = unit.get("humidity")
            boxes_by_id[box_id]["humidity_raw"] = unit.get("humidity_raw")
            boxes_by_id[box_id]["temp_c"] = unit.get("temp")

            for tray in unit.get("tray") or []:
                if not isinstance(tray, dict):
                    continue
                tid = int(tray.get("id") or 0)
                slot_no = tid + 1
                tray_type = (tray.get("tray_type") or "").strip()
                if not tray.get("exists") or not tray_type:
                    continue

                slot_key = f"{uid}:{tid}"
                active_slot_keys.add(slot_key)

                mat = _normalize_material(tray_type)
                subtype = (tray.get("tray_sub_brands") or "").strip()
                color_hex = _normalize_hex(tray.get("tray_color"))
                rfid_uuid = _valid_rfid_uuid(tray.get("tray_uuid"))
                info_idx = (tray.get("tray_info_idx") or "").strip()
                remain = tray.get("remain")
                has_rfid_remain = isinstance(remain, int) and 0 <= remain <= 100
                tray_weight = tray.get("tray_weight")
                nominal_g = float(tray_weight) if isinstance(tray_weight, (int, float)) and tray_weight >= 100 else 1000.0
                slot_obj = {
                    "ams_id": uid,
                    "ams_label": ams_label,
                    "tray_id": tid,
                    "slot_number": slot_no,
                    "slot_key": slot_key,
                }
                cur_fp = _tray_fingerprint(mat, color_hex, info_idx)

                # If this slot has a user-manually-bound third-party spool (no RFID), respect it while:
                #   1) P1S now reports the dragged spool's own material+color (synced!), OR
                #   2) P1S still reports the pre-drag stale fingerprint (e.g. P1S Firmware 84033543 Auth Control blocked MQTT write), OR
                #   3) Within 20s propagation grace window.
                # Official Bambu RFID chips ALWAYS take precedence.
                if not rfid_uuid:
                    manual_sp = next(
                        (
                            s
                            for s in spools
                            if not s.get("rfid_uuid")
                            and (s.get("ams_slot") or {}).get("slot_key") == slot_key
                            and s.get("manual_ams_bound_at")
                            and s.get("id") not in seen_spool_ids
                        ),
                        None,
                    )
                    if manual_sp is not None:
                        matches_manual = (
                            manual_sp.get("material") == mat
                            and manual_sp.get("color_hex") == color_hex
                        )
                        ignored_fps = manual_sp.get("manual_ams_ignored_fps") or []
                        in_grace = False
                        try:
                            import datetime as _dt
                            bdt = _dt.datetime.fromisoformat(str(manual_sp["manual_ams_bound_at"]).replace("Z", "+00:00"))
                            in_grace = (_dt.datetime.now(_dt.timezone.utc) - bdt).total_seconds() < 20
                        except ValueError:
                            pass
                        if matches_manual:
                            manual_sp.pop("manual_ams_ignored_fps", None)
                            manual_sp["manual_ams_pushed"] = True
                            manual_sp["last_seen_in_ams_at"] = observed
                            seen_spool_ids.add(manual_sp["id"])
                            continue
                        if cur_fp in ignored_fps or in_grace:
                            manual_sp["last_seen_in_ams_at"] = observed
                            seen_spool_ids.add(manual_sp["id"])
                            continue

                # Match existing spool: 1) RFID UUID -> 2) current slot + material + color -> 3) idle spool with same fingerprint
                match = None
                if rfid_uuid:
                    match = next((s for s in spools if s.get("rfid_uuid") == rfid_uuid), None)
                    # Official RFID chip inserted into this slot overrides any previous manual third-party binding
                    for other in spools:
                        if other is not match and (other.get("ams_slot") or {}).get("slot_key") == slot_key:
                            other.pop("manual_ams_bound_at", None)
                            other.pop("manual_ams_ignored_fps", None)
                            other.pop("manual_ams_pushed", None)
                if match is None:
                    match = next(
                        (
                            s
                            for s in spools
                            if (s.get("ams_slot") or {}).get("slot_key") == slot_key
                            and s.get("material") == mat
                            and s.get("color_hex") == color_hex
                            and s.get("id") not in seen_spool_ids
                        ),
                        None,
                    )
                if match is None:
                    match = next(
                        (
                            s
                            for s in spools
                            if not s.get("ams_slot")
                            and s.get("status") != "empty_spool"
                            and s.get("material") == mat
                            and s.get("color_hex") == color_hex
                            and (not info_idx or not s.get("tray_info_idx") or s.get("tray_info_idx") == info_idx)
                            and s.get("id") not in seen_spool_ids
                        ),
                        None,
                    )

                if match is None:
                    sp_id = _allocate_spool_id(data)
                    color_name = _guess_color_name(color_hex)
                    brand = "Bambu Lab" if rfid_uuid else "第三方 / 未标注"
                    rem_pct = int(remain) if has_rfid_remain else None
                    rem_g = round(nominal_g * rem_pct / 100.0, 1) if rem_pct is not None else None
                    rem_src = "ams_rfid" if has_rfid_remain else "unknown"
                    status = _compute_status(rem_g, rem_pct)
                    title_parts = [mat] + ([subtype] if subtype else []) + [color_name]
                    match = {
                        "id": sp_id,
                        "name": " · ".join(title_parts),
                        "brand": brand,
                        "material": mat,
                        "subtype": subtype,
                        "color_hex": color_hex,
                        "color_name": color_name,
                        "nominal_weight_g": nominal_g,
                        "remaining_grams": rem_g,
                        "remaining_percent": rem_pct,
                        "remaining_source": rem_src,
                        "status": status,
                        "box_id": "box-empty" if status == "empty_spool" else box_id,
                        "previous_box_id": _fallback_storage_box_id(data),
                        "ams_slot": slot_obj,
                        "rfid_uuid": rfid_uuid,
                        "tray_info_idx": info_idx,
                        "nozzle_temp_min": tray.get("nozzle_temp_min"),
                        "nozzle_temp_max": tray.get("nozzle_temp_max"),
                        "origin": "ams_auto",
                        "notes": "",
                        "first_seen_at": observed,
                        "last_seen_in_ams_at": observed,
                        "updated_at": observed,
                        "usage_log": [
                            {
                                "at": observed,
                                "kind": "ams_auto_added",
                                "remaining_grams": rem_g,
                                "remaining_percent": rem_pct,
                                "source": rem_src,
                                "note": f"自动从 {ams_label} 槽位 {slot_no} 识别入库",
                            }
                        ],
                    }
                    spools.append(match)
                    _apply_slicer_profile_metadata(match, info_idx)
                    added.append(sp_id)
                else:
                    changed = False
                    if match.get("ams_slot") != slot_obj:
                        prev_box_id = match.get("box_id")
                        if _is_reusable_storage_box(prev_box_id, boxes_by_id):
                            match["previous_box_id"] = prev_box_id
                            vacated_box_by_slot[slot_key] = str(prev_box_id)
                        match["ams_slot"] = slot_obj
                        changed = True
                    if match.get("status") == "unopened":
                        match["status"] = "active"
                        changed = True
                    if match.get("status") != "empty_spool" and match.get("box_id") != box_id:
                        match["box_id"] = box_id
                        changed = True
                    if rfid_uuid and not match.get("rfid_uuid"):
                        match["rfid_uuid"] = rfid_uuid
                        if match.get("brand") == "第三方 / 未标注":
                            match["brand"] = "Bambu Lab"
                        changed = True
                    if info_idx and match.get("tray_info_idx") != info_idx:
                        match["tray_info_idx"] = info_idx
                        changed = True
                    if _apply_slicer_profile_metadata(match, info_idx or match.get("tray_info_idx")):
                        changed = True
                    if tray.get("nozzle_temp_min"):
                        match["nozzle_temp_min"] = tray.get("nozzle_temp_min")
                    if tray.get("nozzle_temp_max"):
                        match["nozzle_temp_max"] = tray.get("nozzle_temp_max")
                    match["last_seen_in_ams_at"] = observed

                    if has_rfid_remain:
                        nom = float(match.get("nominal_weight_g") or nominal_g or 1000.0)
                        new_pct = int(remain)
                        new_g = round(nom * new_pct / 100.0, 1)
                        prev_pct = match.get("remaining_percent")
                        if prev_pct != new_pct or match.get("remaining_source") != "ams_rfid":
                            match["remaining_percent"] = new_pct
                            match["remaining_grams"] = new_g
                            match["remaining_source"] = "ams_rfid"
                            new_status = _compute_status(new_g, new_pct)
                            match["status"] = new_status
                            if new_status == "empty_spool":
                                match["box_id"] = "box-empty"
                                emptied.append(match["id"])
                            log = match.setdefault("usage_log", [])
                            log.append(
                                {
                                    "at": observed,
                                    "kind": "ams_rfid_sync",
                                    "remaining_grams": new_g,
                                    "remaining_percent": new_pct,
                                    "source": "ams_rfid",
                                    "note": f"AMS 实时更新余量 {new_pct}%（约 {new_g}g）",
                                }
                            )
                            del log[:-30]
                            changed = True
                    if changed:
                        match["updated_at"] = observed
                        updated.append(match["id"])
                seen_spool_ids.add(match["id"])

        # Handle spools that were previously in AMS but have been removed
        if ams_units:
            import datetime as _dt
            _now_utc = _dt.datetime.now(_dt.timezone.utc)
            for sp in spools:
                slot = sp.get("ams_slot")
                if slot and sp.get("id") not in seen_spool_ids:
                    # Grace window (20s) after user drags a third-party spool into AMS while P1S MQTT propagates
                    bound_at = sp.get("manual_ams_bound_at")
                    if bound_at and not sp.get("rfid_uuid"):
                        try:
                            bdt = _dt.datetime.fromisoformat(str(bound_at).replace("Z", "+00:00"))
                            if (_now_utc - bdt).total_seconds() < 20:
                                continue
                        except ValueError:
                            pass
                    old_slot_key = str(slot.get("slot_key") or "")
                    old_slot_no = slot.get("slot_number")
                    old_ams_label = slot.get("ams_label") or "AMS"
                    sp["ams_slot"] = None
                    if sp.get("status") == "empty_spool":
                        sp["box_id"] = "box-empty"
                    else:
                        vacated_bid = vacated_box_by_slot.get(old_slot_key)
                        ret_box = _pick_return_box_id(
                            data,
                            boxes_by_id,
                            vacated_box_id=vacated_bid,
                            preferred_box_id=sp.get("previous_box_id"),
                            exclude_spool_id=sp.get("id"),
                        )
                        boxes_by_id = {b["id"]: b for b in data["boxes"]}
                        sp["box_id"] = ret_box
                        sp["previous_box_id"] = ret_box
                        ret_name = boxes_by_id.get(ret_box, {}).get("name") or ret_box
                        note_text = (
                            f"从 {old_ams_label} 槽位 {old_slot_no} 换出，放回腾空的 {ret_name}"
                            if vacated_bid and ret_box == vacated_bid
                            else f"从 {old_ams_label} 槽位 {old_slot_no} 取出，归入 {ret_name}"
                        )
                        sp.setdefault("usage_log", []).append(
                            {
                                "at": observed,
                                "kind": "ams_unloaded",
                                "remaining_grams": sp.get("remaining_grams"),
                                "remaining_percent": sp.get("remaining_percent"),
                                "source": "ams_sync",
                                "note": note_text,
                            }
                        )
                        del sp["usage_log"][:-30]
                    sp["updated_at"] = observed
                    unloaded.append(sp["id"])

        data["last_ams_sync_at"] = observed
        _save(data)
        return {
            "library": _build_view(data),
            "sync": {
                "added": added,
                "updated": updated,
                "emptied": emptied,
                "unloaded": unloaded,
                "synced_at": observed,
            },
            "print_authorized": False,
        }


def _bind_custom_profile(sp: dict, slicer_profile: str | None = None, tray_info_idx: str | None = None) -> None:
    """Resolve and attach custom slicer profile metadata (`tray_info_idx`, nozzle temps) onto a spool."""
    if tray_info_idx is not None:
        sp["tray_info_idx"] = str(tray_info_idx).strip()
    if slicer_profile is not None:
        clean_prof = str(slicer_profile).strip()
        sp["slicer_profile"] = clean_prof or None
        if clean_prof:
            try:
                from . import web_slicer
                for p in web_slicer.list_custom_filaments(include_raw=False):
                    if p.get("id") == clean_prof or p.get("name") == clean_prof:
                        if p.get("filament_id"):
                            sp["tray_info_idx"] = str(p["filament_id"]).strip()
                        if p.get("vendor") and (not sp.get("brand") or sp.get("brand") in {"未标注品牌", "第三方 / 未标注"}):
                            sp["brand"] = str(p["vendor"]).strip()
                        nt = p.get("nozzle_temp")
                        if nt and str(nt).isdigit():
                            tval = int(nt)
                            if not sp.get("nozzle_temp_min"):
                                sp["nozzle_temp_min"] = max(170, tval - 20)
                            if not sp.get("nozzle_temp_max"):
                                sp["nozzle_temp_max"] = min(310, tval + 20)
                        break
            except Exception:
                pass
    elif sp.get("tray_info_idx"):
        _apply_slicer_profile_metadata(sp, sp.get("tray_info_idx"))


def _normalize_color_hexes(raw_hexes: list[str] | None, primary_hex: str) -> list[str]:
    out: list[str] = []
    if isinstance(raw_hexes, list):
        for item in raw_hexes[:8]:
            if item is None:
                continue
            s = str(item).strip()
            if not s:
                continue
            nh = _normalize_hex(s)
            if not out or out[-1] != nh:
                out.append(nh)
    if not out:
        out = [primary_hex]
    return out


def _normalize_color_style(raw_style: str | None, color_hexes: list[str]) -> str:
    allowed = {"solid", "dual", "multi", "silk", "matte", "translucent", "marble", "sparkle", "glow"}
    val = (raw_style or "").strip().lower()
    if val in allowed:
        return val
    if len(color_hexes) >= 3:
        return "multi"
    if len(color_hexes) == 2:
        return "dual"
    return "solid"


def add_spool(
    *,
    material: str,
    color_hex: str,
    color_hexes: list[str] | None = None,
    color_style: str | None = None,
    color_name: str = "",
    brand: str = "",
    subtype: str = "",
    name: str = "",
    box_id: str = "box-dry-a",
    nominal_weight_g: float = 1000.0,
    remaining_grams: float | None = None,
    remaining_percent: int | None = None,
    nozzle_temp_min: int | None = None,
    nozzle_temp_max: int | None = None,
    tray_info_idx: str | None = None,
    slicer_profile: str | None = None,
    unopened: bool = False,
    notes: str = "",
) -> dict:
    mat = _normalize_material(material)
    chex = _normalize_hex(color_hex)
    chex_list = _normalize_color_hexes(color_hexes, chex)
    chex = chex_list[0]
    cstyle = _normalize_color_style(color_style, chex_list)
    cname = (color_name or "").strip() or _guess_color_name(chex)
    nom = float(nominal_weight_g or 1000.0)
    if not math.isfinite(nom) or nom <= 0 or nom > 10000:
        raise core.WorkflowError("标称净重需在 1g 到 10000g 之间")

    with core.lock("filament-library"):
        data = _load()
        boxes_by_id = {b["id"]: b for b in data["boxes"]}
        target_box = box_id if box_id in boxes_by_id else _fallback_storage_box_id(data, prefer_unopened=bool(unopened))
        boxes_by_id = {b["id"]: b for b in data["boxes"]}
        is_unopened = bool(unopened or boxes_by_id[target_box].get("kind") == "unopened_stock")
        if is_unopened:
            rem_g = nom
            rem_pct = 100
            rem_src = "manual_estimate"
            if boxes_by_id[target_box].get("kind") != "unopened_stock":
                target_box = _fallback_storage_box_id(data, prefer_unopened=True)
                boxes_by_id = {b["id"]: b for b in data["boxes"]}
        elif remaining_grams is not None:
            rem_g = max(0.0, round(float(remaining_grams), 1))
            rem_pct = max(0, min(100, int(round(rem_g / nom * 100))))
            rem_src = "weighed"
        elif remaining_percent is not None:
            rem_pct = max(0, min(100, int(remaining_percent)))
            rem_g = round(nom * rem_pct / 100.0, 1)
            rem_src = "manual_estimate"
        else:
            rem_g = nom
            rem_pct = 100
            rem_src = "manual_estimate"

        status = _compute_status(rem_g, rem_pct, unopened=is_unopened)
        if status == "empty_spool":
            target_box = "box-empty"
        sp_id = _allocate_spool_id(data)
        now_iso = core.now()
        clean_sub = (subtype or "").strip()
        display_name = (name or "").strip() or " · ".join([p for p in (mat, clean_sub, cname) if p])
        spool = {
            "id": sp_id,
            "name": display_name,
            "brand": (brand or "").strip() or "未标注品牌",
            "material": mat,
            "subtype": clean_sub,
            "color_hex": chex,
            "color_hexes": chex_list,
            "color_style": cstyle,
            "color_name": cname,
            "nominal_weight_g": nom,
            "remaining_grams": rem_g,
            "remaining_percent": rem_pct,
            "remaining_source": rem_src,
            "status": status,
            "box_id": target_box,
            "previous_box_id": target_box if boxes_by_id[target_box].get("kind") in {"drybox", "shelf", "cabinet"} else _fallback_storage_box_id(data),
            "ams_slot": None,
            "rfid_uuid": None,
            "tray_info_idx": (tray_info_idx or "").strip(),
            "slicer_profile": (slicer_profile or "").strip() or None,
            "nozzle_temp_min": nozzle_temp_min,
            "nozzle_temp_max": nozzle_temp_max,
            "origin": "manual",
            "notes": (notes or "").strip(),
            "first_seen_at": now_iso,
            "last_dried_at": None if is_unopened else now_iso,
            "last_seen_in_ams_at": None,
            "updated_at": now_iso,
            "usage_log": [
                {
                    "at": now_iso,
                    "kind": "manual_add_unopened" if is_unopened else "manual_add",
                    "remaining_grams": rem_g,
                    "remaining_percent": rem_pct,
                    "source": rem_src,
                    "note": "登记未拆封全新库存" if is_unopened else "手动入库",
                }
            ],
        }
        _bind_custom_profile(spool, slicer_profile=slicer_profile, tray_info_idx=tray_info_idx)
        data["spools"].append(spool)
        _save(data)
        return {"spool": spool, "library": _build_view(data), "print_authorized": False}


def _find_spool(data: dict, spool_id: str) -> dict:
    for sp in data["spools"]:
        if sp.get("id") == spool_id:
            return sp
    raise core.WorkflowError(f"未找到耗材卷：{spool_id}")


def update_spool(
    spool_id: str,
    *,
    name: str | None = None,
    brand: str | None = None,
    material: str | None = None,
    subtype: str | None = None,
    color_hex: str | None = None,
    color_hexes: list[str] | None = None,
    color_style: str | None = None,
    color_name: str | None = None,
    box_id: str | None = None,
    nominal_weight_g: float | None = None,
    remaining_grams: float | None = None,
    remaining_percent: int | None = None,
    nozzle_temp_min: int | None = None,
    nozzle_temp_max: int | None = None,
    tray_info_idx: str | None = None,
    slicer_profile: str | None = None,
    notes: str | None = None,
) -> dict:
    with core.lock("filament-library"):
        data = _load()
        sp = _find_spool(data, spool_id)
        now_iso = core.now()
        if name is not None and name.strip():
            sp["name"] = name.strip()
        if brand is not None:
            sp["brand"] = brand.strip() or "未标注品牌"
        if material is not None and material.strip():
            sp["material"] = _normalize_material(material)
        if subtype is not None:
            sp["subtype"] = subtype.strip()
        if color_hex is not None and color_hex.strip():
            sp["color_hex"] = _normalize_hex(color_hex)
            if color_hexes is None:
                sp["color_hexes"] = [sp["color_hex"]]
        if color_hexes is not None:
            norm_list = _normalize_color_hexes(color_hexes, sp.get("color_hex") or "#94A3B8")
            sp["color_hexes"] = norm_list
            sp["color_hex"] = norm_list[0]
        if color_style is not None or color_hexes is not None or color_hex is not None:
            cur_list = sp.get("color_hexes") if isinstance(sp.get("color_hexes"), list) else [sp.get("color_hex") or "#94A3B8"]
            sp["color_style"] = _normalize_color_style(color_style, cur_list)
        if color_name is not None and color_name.strip():
            sp["color_name"] = color_name.strip()
        if nominal_weight_g is not None:
            nom = float(nominal_weight_g)
            if not math.isfinite(nom) or nom <= 0 or nom > 10000:
                raise core.WorkflowError("标称净重需在 1g 到 10000g 之间")
            sp["nominal_weight_g"] = nom
        nom = float(sp.get("nominal_weight_g") or 1000.0)

        if remaining_grams is not None:
            rem_g = max(0.0, round(float(remaining_grams), 1))
            rem_pct = max(0, min(100, int(round(rem_g / nom * 100))))
            sp["remaining_grams"] = rem_g
            sp["remaining_percent"] = rem_pct
            sp["remaining_source"] = "weighed"
            sp["status"] = _compute_status(rem_g, rem_pct)
            sp.setdefault("usage_log", []).append(
                {
                    "at": now_iso,
                    "kind": "weighed_update",
                    "remaining_grams": rem_g,
                    "remaining_percent": rem_pct,
                    "source": "weighed",
                    "note": f"手动校准剩余 {rem_g}g ({rem_pct}%)",
                }
            )
            del sp["usage_log"][:-30]
        elif remaining_percent is not None:
            rem_pct = max(0, min(100, int(remaining_percent)))
            rem_g = round(nom * rem_pct / 100.0, 1)
            sp["remaining_percent"] = rem_pct
            sp["remaining_grams"] = rem_g
            sp["remaining_source"] = "manual_estimate"
            sp["status"] = _compute_status(rem_g, rem_pct)

        if box_id is not None:
            boxes_by_id = {b["id"]: b for b in data["boxes"]}
            if box_id not in boxes_by_id:
                raise core.WorkflowError("指定的收纳盒不存在")
            sp["box_id"] = box_id
            box_kind = boxes_by_id[box_id].get("kind")
            if box_kind == "unopened_stock":
                sp["status"] = "unopened"
                sp["remaining_grams"] = nom
                sp["remaining_percent"] = 100
            else:
                if sp.get("status") == "unopened":
                    sp["status"] = _compute_status(sp.get("remaining_grams"), sp.get("remaining_percent"))
                if box_kind not in {"ams", "empty_bin"}:
                    sp["previous_box_id"] = box_id
        if sp.get("status") == "empty_spool":
            sp["box_id"] = "box-empty"
        if notes is not None:
            sp["notes"] = notes.strip()
        if nozzle_temp_min is not None:
            sp["nozzle_temp_min"] = int(nozzle_temp_min)
        if nozzle_temp_max is not None:
            sp["nozzle_temp_max"] = int(nozzle_temp_max)
        if slicer_profile is not None or tray_info_idx is not None:
            _bind_custom_profile(sp, slicer_profile=slicer_profile, tray_info_idx=tray_info_idx)
        sp["updated_at"] = now_iso
        _save(data)
        return {"spool": sp, "library": _build_view(data), "print_authorized": False}


def move_spool(
    spool_id: str,
    *,
    box_id: str,
    ams_slot_number: int | None = None,
    push_to_printer: bool = True,
) -> dict:
    """Move a unique spool between storage boxes AND/OR load/unload third-party spools into specific AMS slots 1-4.

    When moving a third-party spool into an AMS slot, any previous third-party occupant in that slot is returned
    to its previous drybox (preserving unique identity) and the spool's color, material, custom profile ID, and
    nozzle temperatures are pushed directly to the P1S AMS slot over LAN MQTT (`ams_filament_setting`).
    """
    printer_push_result: dict | None = None
    printer_push_error: str | None = None
    push_args: dict | None = None

    with core.lock("filament-library"):
        data = _load()
        sp = _find_spool(data, spool_id)
        boxes_by_id = {b["id"]: b for b in data["boxes"]}
        if box_id not in boxes_by_id:
            raise core.WorkflowError("目标收纳盒不存在")
        target_box = boxes_by_id[box_id]
        src_box = boxes_by_id.get(sp.get("box_id") or "")
        target_kind = target_box.get("kind")
        now_iso = core.now()
        nom = float(sp.get("nominal_weight_g") or 1000.0)
        prev_status = sp.get("status")
        evicted_spool_name = None

        # Official Bambu RFID spools are tracked automatically by chip
        if sp.get("rfid_uuid") and (target_kind == "ams" or sp.get("ams_slot")):
            raise core.WorkflowError("拓竹官方 RFID 料卷由芯片自动识别位置，无需手动拖入或拖出 AMS")

        if prev_status == "empty_spool" and target_kind != "empty_bin":
            raise core.WorkflowError("空盘请先点击「补充新卷」后再移入收纳盒或 AMS")

        # Case A: Loading / moving a third-party spool INTO a specific AMS slot (1..4)
        if target_kind == "ams":
            if ams_slot_number is None or int(ams_slot_number) not in {1, 2, 3, 4}:
                raise core.WorkflowError("装入 AMS 时请拖放至具体槽位（槽位 1–4）")
            slot_no = int(ams_slot_number)
            ams_id = int(target_box.get("ams_id") or 0)
            tray_id = slot_no - 1
            slot_key = f"{ams_id}:{tray_id}"

            cur_slot = sp.get("ams_slot") or {}
            if sp.get("box_id") == box_id and cur_slot.get("slot_key") == slot_key:
                # Re-push profile to printer even if already in same slot
                pass
            else:
                # Check existing occupant in target slot
                occupant = next(
                    (
                        other
                        for other in data["spools"]
                        if other["id"] != sp["id"] and (other.get("ams_slot") or {}).get("slot_key") == slot_key
                    ),
                    None,
                )
                if occupant is not None:
                    if occupant.get("rfid_uuid"):
                        raise core.WorkflowError(
                            f"{target_box['name']} 槽位 {slot_no} 当前装有拓竹官方 RFID 料卷「{occupant['name']}」，请先物理取出后再替换"
                        )
                    # Return displaced third-party spool to the box just vacated by incoming spool (or fallback drybox)
                    occ_fp = _tray_fingerprint(occupant.get("material"), occupant.get("color_hex"), occupant.get("tray_info_idx"))
                    prev_ignored = list(occupant.get("manual_ams_ignored_fps") or [])
                    ignored_fps = [fp for fp in dict.fromkeys([occ_fp, *prev_ignored]) if fp][:4]
                    src_box_id = sp.get("box_id")
                    vacated_bid = src_box_id if _is_reusable_storage_box(src_box_id, boxes_by_id) else None
                    ret_box = _pick_return_box_id(
                        data,
                        boxes_by_id,
                        vacated_box_id=vacated_bid,
                        preferred_box_id=occupant.get("previous_box_id"),
                        exclude_spool_id=occupant.get("id"),
                    )
                    boxes_by_id = {b["id"]: b for b in data["boxes"]}
                    occupant["ams_slot"] = None
                    occupant.pop("manual_ams_bound_at", None)
                    occupant.pop("manual_ams_ignored_fps", None)
                    occupant.pop("manual_ams_pushed", None)
                    occupant["box_id"] = ret_box
                    occupant["previous_box_id"] = ret_box
                    occupant["updated_at"] = now_iso
                    occupant.setdefault("usage_log", []).append(
                        {
                            "at": now_iso,
                            "kind": "ams_unloaded",
                            "remaining_grams": occupant.get("remaining_grams"),
                            "remaining_percent": occupant.get("remaining_percent"),
                            "source": "manual",
                            "note": (
                                f"从 {target_box['name']} 槽位 {slot_no} 换出，放回腾空的 {boxes_by_id[ret_box]['name']}"
                                if vacated_bid and ret_box == vacated_bid
                                else f"从 {target_box['name']} 槽位 {slot_no} 换出，退回 {boxes_by_id[ret_box]['name']}"
                            ),
                        }
                    )
                    del occupant["usage_log"][:-30]
                    evicted_spool_name = occupant["name"]
                else:
                    ignored_fps = []

                if src_box and src_box.get("kind") not in {"ams", "empty_bin", "unopened_stock"}:
                    sp["previous_box_id"] = src_box["id"]
                if prev_status == "unopened":
                    if sp.get("remaining_grams") is None:
                        sp["remaining_grams"] = nom
                    if sp.get("remaining_percent") is None:
                        sp["remaining_percent"] = 100
                    sp["status"] = _compute_status(sp.get("remaining_grams"), sp.get("remaining_percent"))
                else:
                    sp["status"] = _compute_status(sp.get("remaining_grams"), sp.get("remaining_percent"))

                sp["box_id"] = box_id
                sp["ams_slot"] = {
                    "ams_id": ams_id,
                    "ams_label": target_box["name"],
                    "tray_id": tray_id,
                    "slot_number": slot_no,
                    "slot_key": slot_key,
                }
                sp["manual_ams_bound_at"] = now_iso
                sp["manual_ams_ignored_fps"] = ignored_fps
                sp["manual_ams_pushed"] = False
                sp["last_seen_in_ams_at"] = now_iso

            _bind_custom_profile(sp, slicer_profile=sp.get("slicer_profile"), tray_info_idx=sp.get("tray_info_idx"))
            note = f"装入 {target_box['name']} 槽位 {slot_no}" + (f"（原卷「{evicted_spool_name}」已退回防潮盒）" if evicted_spool_name else "")
            sp.setdefault("usage_log", []).append(
                {
                    "at": now_iso,
                    "kind": "ams_loaded",
                    "remaining_grams": sp.get("remaining_grams"),
                    "remaining_percent": sp.get("remaining_percent"),
                    "source": "manual",
                    "note": note,
                }
            )
            del sp["usage_log"][:-30]
            sp["updated_at"] = now_iso
            _save(data)

            if push_to_printer:
                push_args = {
                    "ams_id": ams_id,
                    "tray_id": tray_id,
                    "tray_type": sp.get("material") or "PLA",
                    "tray_color": sp.get("color_hex") or "#94A3B8",
                    "tray_info_idx": sp.get("tray_info_idx") or "",
                    "nozzle_temp_min": sp.get("nozzle_temp_min"),
                    "nozzle_temp_max": sp.get("nozzle_temp_max"),
                }
            result_sp = dict(sp)
            lib_view = _build_view(data)

        # Case B: Moving between manual storage boxes OR unloading a third-party spool OUT OF AMS
        else:
            if sp.get("box_id") == box_id and not sp.get("ams_slot"):
                return {"spool": sp, "library": _build_view(data), "printer_synced": False, "print_authorized": False}

            was_in_ams = bool(sp.get("ams_slot"))
            sp["ams_slot"] = None
            sp.pop("manual_ams_bound_at", None)
            sp.pop("manual_ams_ignored_fps", None)
            sp.pop("manual_ams_pushed", None)
            sp["box_id"] = box_id

            if target_kind == "empty_bin":
                if src_box and src_box.get("kind") not in {"ams", "empty_bin"}:
                    sp["previous_box_id"] = src_box["id"]
                sp["remaining_grams"] = 0.0
                sp["remaining_percent"] = 0
                sp["remaining_source"] = "weighed"
                sp["status"] = "empty_spool"
                note = f"拖入 {target_box['name']}，已标记为空盘"
            elif target_kind == "unopened_stock":
                sp["status"] = "unopened"
                sp["remaining_grams"] = nom
                sp["remaining_percent"] = 100
                note = f"移入 {target_box['name']}（未拆封库存）"
            else:
                if prev_status == "unopened":
                    if sp.get("remaining_grams") is None:
                        sp["remaining_grams"] = nom
                    if sp.get("remaining_percent") is None:
                        sp["remaining_percent"] = 100
                    sp["status"] = _compute_status(sp.get("remaining_grams"), sp.get("remaining_percent"))
                    note = f"拆封并移入 {target_box['name']}"
                else:
                    sp["status"] = _compute_status(sp.get("remaining_grams"), sp.get("remaining_percent"))
                    note = f"从 AMS 卸出并放入 {target_box['name']}" if was_in_ams else f"移入 {target_box['name']}"
                sp["previous_box_id"] = box_id

            sp.setdefault("usage_log", []).append(
                {
                    "at": now_iso,
                    "kind": "moved",
                    "remaining_grams": sp.get("remaining_grams"),
                    "remaining_percent": sp.get("remaining_percent"),
                    "source": "manual",
                    "note": note,
                }
            )
            del sp["usage_log"][:-30]
            sp["updated_at"] = now_iso
            _save(data)
            result_sp = dict(sp)
            lib_view = _build_view(data)

    # Push AMS filament profile to P1S outside the file lock so network I/O never blocks library writes
    printer_synced = False
    auth_control_blocked = False
    if push_args is not None:
        try:
            from . import lan_printer
            if lan_printer.is_enabled():
                printer_push_result = lan_printer.set_ams_filament_setting(**push_args)
                if isinstance(printer_push_result, dict) and printer_push_result.get("accepted") is False:
                    printer_synced = False
                    auth_control_blocked = bool(printer_push_result.get("auth_control_blocked"))
                    printer_push_error = printer_push_result.get("error_message") or "打印机拒绝了 AMS 耗材写入指令"
                else:
                    printer_synced = printer_push_result is not None
                    if printer_synced:
                        with core.lock("filament-library"):
                            data2 = _load()
                            for s2 in data2["spools"]:
                                if s2.get("id") == spool_id:
                                    s2["manual_ams_pushed"] = True
                                    break
                            _save(data2)
        except Exception as exc:
            printer_push_error = str(exc)

    return {
        "spool": result_sp,
        "library": lib_view,
        "evicted_spool_name": evicted_spool_name,
        "printer_synced": printer_synced,
        "auth_control_blocked": auth_control_blocked,
        "printer_sync": printer_push_result,
        "printer_sync_error": printer_push_error,
        "print_authorized": False,
    }


def log_usage(spool_id: str, *, used_grams: float, note: str = "") -> dict:
    used = float(used_grams)
    if not math.isfinite(used) or used <= 0 or used > 10000:
        raise core.WorkflowError("消耗克数需大于 0 且不超过 10000g")
    with core.lock("filament-library"):
        data = _load()
        sp = _find_spool(data, spool_id)
        nom = float(sp.get("nominal_weight_g") or 1000.0)
        base_g = float(sp["remaining_grams"]) if sp.get("remaining_grams") is not None else nom
        rem_g = max(0.0, round(base_g - used, 1))
        rem_pct = max(0, min(100, int(round(rem_g / nom * 100))))
        now_iso = core.now()
        sp["remaining_grams"] = rem_g
        sp["remaining_percent"] = rem_pct
        sp["remaining_source"] = "usage_deducted"
        sp["status"] = _compute_status(rem_g, rem_pct)
        if sp["status"] == "empty_spool":
            sp["box_id"] = "box-empty"
        sp.setdefault("usage_log", []).append(
            {
                "at": now_iso,
                "kind": "usage_deducted",
                "delta_grams": -round(used, 1),
                "remaining_grams": rem_g,
                "remaining_percent": rem_pct,
                "source": "usage_deducted",
                "note": (note or "").strip() or f"记录消耗 {used:.1f}g，剩余 {rem_g}g",
            }
        )
        del sp["usage_log"][:-30]
        sp["updated_at"] = now_iso
        _save(data)
        return {"spool": sp, "library": _build_view(data), "print_authorized": False}


def mark_empty(spool_id: str, *, note: str = "") -> dict:
    with core.lock("filament-library"):
        data = _load()
        sp = _find_spool(data, spool_id)
        now_iso = core.now()
        if sp.get("box_id") and not str(sp.get("box_id")).startswith("box-ams-") and sp.get("box_id") != "box-empty":
            sp["previous_box_id"] = sp["box_id"]
        sp["remaining_grams"] = 0.0
        sp["remaining_percent"] = 0
        sp["remaining_source"] = "weighed"
        sp["status"] = "empty_spool"
        sp["box_id"] = "box-empty"
        sp.setdefault("usage_log", []).append(
            {
                "at": now_iso,
                "kind": "marked_empty",
                "remaining_grams": 0.0,
                "remaining_percent": 0,
                "source": "manual",
                "note": (note or "").strip() or "已用完，保留空盘待决定是否删除",
            }
        )
        del sp["usage_log"][:-30]
        sp["updated_at"] = now_iso
        _save(data)
        return {"spool": sp, "library": _build_view(data), "print_authorized": False}


def unseal_spool(spool_id: str, *, box_id: str = "") -> dict:
    with core.lock("filament-library"):
        data = _load()
        sp = _find_spool(data, spool_id)
        boxes_by_id = {b["id"]: b for b in data["boxes"]}
        target = box_id if box_id in boxes_by_id and boxes_by_id[box_id].get("kind") not in {"unopened_stock", "empty_bin"} else _fallback_storage_box_id(data)
        boxes_by_id = {b["id"]: b for b in data["boxes"]}
        now_iso = core.now()
        nom = float(sp.get("nominal_weight_g") or 1000.0)
        if sp.get("remaining_grams") is None:
            sp["remaining_grams"] = nom
        if sp.get("remaining_percent") is None:
            sp["remaining_percent"] = 100
        sp["status"] = _compute_status(sp.get("remaining_grams"), sp.get("remaining_percent"))
        sp["box_id"] = target
        sp["last_dried_at"] = now_iso
        if not target.startswith("box-ams-"):
            sp["previous_box_id"] = target
        sp.setdefault("usage_log", []).append(
            {
                "at": now_iso,
                "kind": "unsealed",
                "remaining_grams": sp["remaining_grams"],
                "remaining_percent": sp["remaining_percent"],
                "source": "manual",
                "note": f"已拆封启封，移入 {boxes_by_id[target]['name']}",
            }
        )
        del sp["usage_log"][:-30]
        sp["updated_at"] = now_iso
        _save(data)
        return {"spool": sp, "library": _build_view(data), "print_authorized": False}


def reset_drying(spool_id: str, *, note: str = "") -> dict:
    """Reset a spool's drying/moisture countdown to now (e.g. after drying or desiccant refresh)."""
    with core.lock("filament-library"):
        data = _load()
        sp = _find_spool(data, spool_id)
        boxes_by_id = {b["id"]: b for b in data["boxes"]}
        now_iso = core.now()
        sp["last_dried_at"] = now_iso
        sp["updated_at"] = now_iso
        drying = _compute_drying_status(sp, boxes_by_id)
        clean_note = (note or "").strip() or f"已完成干燥重置，重新开始 {drying['cycle_days']} 天防潮倒计时"
        log = sp.setdefault("usage_log", [])
        log.append(
            {
                "at": now_iso,
                "kind": "drying_reset",
                "remaining_grams": sp.get("remaining_grams"),
                "remaining_percent": sp.get("remaining_percent"),
                "source": "manual",
                "note": clean_note,
            }
        )
        del log[:-30]
        _save(data)
        view_data = _build_view(data)
        sp_out = next((s for s in view_data["spools"] if s["id"] == spool_id), {**sp, "drying": drying})
        return {"spool": sp_out, "library": view_data, "print_authorized": False}


def refill_spool(spool_id: str, *, weight_g: float | None = None, box_id: str | None = None) -> dict:
    with core.lock("filament-library"):
        data = _load()
        sp = _find_spool(data, spool_id)
        nom = float(weight_g if weight_g is not None else sp.get("nominal_weight_g") or 1000.0)
        if not math.isfinite(nom) or nom <= 0 or nom > 10000:
            raise core.WorkflowError("补料净重需在 1g 到 10000g 之间")
        valid_boxes = {b["id"]: b for b in data["boxes"]}
        target = box_id or sp.get("previous_box_id")
        if not target or target not in valid_boxes or valid_boxes[target].get("kind") in _PROTECTED_BOX_KINDS:
            target = _fallback_storage_box_id(data)
        now_iso = core.now()
        sp["nominal_weight_g"] = nom
        sp["remaining_grams"] = nom
        sp["remaining_percent"] = 100
        sp["remaining_source"] = "manual_estimate"
        sp["status"] = "active"
        sp["box_id"] = target
        sp.setdefault("usage_log", []).append(
            {
                "at": now_iso,
                "kind": "refilled",
                "remaining_grams": nom,
                "remaining_percent": 100,
                "source": "manual",
                "note": f"空盘重新补料 {nom:.0f}g",
            }
        )
        del sp["usage_log"][:-30]
        sp["updated_at"] = now_iso
        _save(data)
        return {"spool": sp, "library": _build_view(data), "print_authorized": False}


def delete_spool(spool_id: str) -> dict:
    with core.lock("filament-library"):
        data = _load()
        before = len(data["spools"])
        data["spools"] = [sp for sp in data["spools"] if sp.get("id") != spool_id]
        if len(data["spools"]) == before:
            raise core.WorkflowError(f"未找到耗材卷：{spool_id}")
        _save(data)
        return {"deleted_id": spool_id, "library": _build_view(data), "print_authorized": False}


def add_box(*, name: str, kind: str = "drybox", capacity: int = 6, description: str = "") -> dict:
    clean_name = (name or "").strip()
    if not clean_name:
        raise core.WorkflowError("收纳盒名称不能为空")
    if kind not in {"drybox", "unopened_stock", "shelf", "cabinet"}:
        kind = "drybox"
    cap = max(1, min(64, int(capacity or 6)))
    with core.lock("filament-library"):
        data = _load()
        slug = re.sub(r"[^a-z0-9]+", "-", clean_name.lower()).strip("-")[:24] or "custom"
        box_id = f"box-{slug}"
        used = {b["id"] for b in data["boxes"]}
        idx = 2
        while box_id in used:
            box_id = f"box-{slug}-{idx}"
            idx += 1
        box = {
            "id": box_id,
            "name": clean_name,
            "kind": kind,
            "capacity": cap,
            "description": (description or "").strip(),
            "built_in": False,
        }
        # Insert before empty bin so empty bin stays last
        insert_at = max(0, len(data["boxes"]) - 1)
        data["boxes"].insert(insert_at, box)
        _save(data)
        return {"box": box, "library": _build_view(data), "print_authorized": False}


def update_box(
    box_id: str,
    *,
    name: str | None = None,
    kind: str | None = None,
    capacity: int | None = None,
    description: str | None = None,
) -> dict:
    with core.lock("filament-library"):
        data = _load()
        box = next((b for b in data["boxes"] if b.get("id") == box_id), None)
        if not box:
            raise core.WorkflowError("未找到该收纳盒")
        if name is not None:
            clean_name = name.strip()
            if not clean_name:
                raise core.WorkflowError("收纳盒名称不能为空")
            box["name"] = clean_name
            # Keep AMS slot labels in sync if user renames an AMS box
            if box.get("kind") == "ams":
                for sp in data["spools"]:
                    if sp.get("box_id") == box_id and isinstance(sp.get("ams_slot"), dict):
                        sp["ams_slot"]["ams_label"] = clean_name
        if kind is not None and box.get("kind") not in _PROTECTED_BOX_KINDS:
            if kind not in {"drybox", "unopened_stock", "shelf", "cabinet"}:
                raise core.WorkflowError("不支持的收纳盒类型")
            prev_kind = box.get("kind")
            box["kind"] = kind
            if prev_kind != kind:
                for sp in data["spools"]:
                    if sp.get("box_id") == box_id and sp.get("status") != "empty_spool":
                        if kind == "unopened_stock":
                            sp["status"] = "unopened"
                        elif prev_kind == "unopened_stock":
                            sp["status"] = _compute_status(sp.get("remaining_grams"), sp.get("remaining_percent"))
        if capacity is not None and box.get("kind") != "ams":
            box["capacity"] = max(1, min(64, int(capacity)))
        if description is not None:
            box["description"] = description.strip()
        _save(data)
        return {"box": box, "library": _build_view(data), "print_authorized": False}


def delete_box(box_id: str) -> dict:
    with core.lock("filament-library"):
        data = _load()
        box = next((b for b in data["boxes"] if b.get("id") == box_id), None)
        if not box:
            raise core.WorkflowError("未找到该收纳盒")
        if box.get("kind") in _PROTECTED_BOX_KINDS:
            raise core.WorkflowError("AMS 在机盒与空盘待处理区为系统功能区，不可删除（但可修改名称和说明）")
        if any(sp.get("box_id") == box_id for sp in data["spools"]):
            raise core.WorkflowError("请先把该盒子里的耗材移到其他盒子后再删除")
        data["boxes"] = [b for b in data["boxes"] if b.get("id") != box_id]
        if box_id in _REMOVABLE_DEFAULT_IDS:
            removed = list(data.get("removed_default_boxes") or [])
            if box_id not in removed:
                removed.append(box_id)
            data["removed_default_boxes"] = removed
        _save(data)
        return {"deleted_box_id": box_id, "library": _build_view(data), "print_authorized": False}


def _apply_slicer_profile_metadata(spool: dict, info_idx: str | None) -> bool:
    """Enrich an AMS spool with synced Bambu Studio custom/official filament profile metadata."""
    key = (info_idx or "").strip()
    if not key:
        return False
    try:
        from . import web_slicer

        prof = web_slicer.find_filament_by_info_idx(key)
    except Exception:
        return False
    if not prof:
        return False

    changed = False
    if spool.get("slicer_profile") != prof.get("id"):
        spool["slicer_profile"] = prof.get("id")
        changed = True

    vendor = (prof.get("vendor") or "").strip()
    subtype = (prof.get("subtype") or "").strip()
    if vendor and spool.get("brand") in {"", None, "第三方 / 未标注", "Generic"}:
        spool["brand"] = vendor
        changed = True
    if subtype and not spool.get("subtype"):
        spool["subtype"] = subtype
        changed = True

    # Upgrade generic auto-generated AMS name (e.g. "PLA · 烈焰红" -> "JAYO PLA+ · 烈焰红")
    mat = (spool.get("material") or prof.get("material") or "PLA").strip()
    color_name = (spool.get("color_name") or _guess_color_name(spool.get("color_hex") or "")).strip()
    generic_default = f"{mat} · {color_name}"
    if spool.get("origin") == "ams_auto" and (not spool.get("name") or spool.get("name") == generic_default):
        label_core = prof.get("short_name") or f"{vendor} {mat} {subtype}".strip()
        # Clean repeated material word like "JAYO PLA PLA+" -> "JAYO PLA+"
        label_core = re.sub(rf"\b({re.escape(mat)})\s+\1(\+?)\b", r"\1\2", label_core, flags=re.IGNORECASE).strip()
        next_name = f"{label_core} · {color_name}" if color_name else label_core
        if next_name and spool.get("name") != next_name:
            spool["name"] = next_name
            changed = True
    return changed


def enrich_from_slicer_profiles() -> int:
    """Re-match existing spools in the library against newly synced slicer filament profiles."""
    updated = 0
    with core.lock("filament-library"):
        data = _load()
        now_iso = core.now()
        for sp in data.get("spools", []):
            if _apply_slicer_profile_metadata(sp, sp.get("tray_info_idx")):
                sp["updated_at"] = now_iso
                updated += 1
        if updated:
            _save(data)
    return updated
