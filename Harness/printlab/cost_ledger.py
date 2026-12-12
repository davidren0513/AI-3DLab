"""Print Cost Ledger — material, electricity, depreciation, and quote analytics.

Aggregates real print records from P1S SD history, local project print jobs, and manual
ledger entries. Supports per-material pricing (CNY/kg), electricity rate (CNY/kWh),
P1S average wattage, per-record overrides (weight/duration/material/tag/quote/note),
lazy slicer metadata sync from SD `.3mf` files, and Excel-ready UTF-8-SIG CSV export.
Strictly read-only toward the printer (`print_authorized: False`).
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
import secrets
import struct
import zlib
from pathlib import Path

from . import core, history, lan_history

DEFAULT_RATES = {
    "currency": "¥",
    "electricity_per_kwh": 0.60,
    "printer_watts": 110.0,
    "depreciation_per_hour": 0.0,
    "default_material": "PLA",
    "material_prices_per_kg": {
        "PLA": 65.0,
        "PLA Silk": 85.0,
        "PLA Matte": 75.0,
        "PETG": 75.0,
        "TPU": 110.0,
        "ABS": 85.0,
        "ASA": 95.0,
        "PA": 220.0,
        "Support": 120.0,
        "Other": 75.0,
    },
}

TAG_LABELS = {
    "personal": "自用",
    "client": "代打",
    "failed": "失败报废",
    "test": "测试件",
}

_MATERIAL_PATTERNS = [
    (re.compile(r"pla[\s_\-]*silk", re.I), "PLA Silk"),
    (re.compile(r"pla[\s_\-]*matte", re.I), "PLA Matte"),
    (re.compile(r"\bpetg\b|petg", re.I), "PETG"),
    (re.compile(r"\btpu\b|tpu", re.I), "TPU"),
    (re.compile(r"\basa\b|asa", re.I), "ASA"),
    (re.compile(r"\babs\b|abs", re.I), "ABS"),
    (re.compile(r"\bpa[\-_\s]?cf\b|\bnylon\b|\bpa\d", re.I), "PA"),
    (re.compile(r"support", re.I), "Support"),
    (re.compile(r"\bpla\b|pla", re.I), "PLA"),
]


def _ledger_path() -> Path:
    return core.ROOT / "Library/Ledger/cost-ledger.json"


def _default_state() -> dict:
    return {
        "schema_version": 1,
        "rates": {
            **DEFAULT_RATES,
            "material_prices_per_kg": dict(DEFAULT_RATES["material_prices_per_kg"]),
        },
        "overrides": {},
        "manual_entries": [],
        "updated_at": core.now(),
    }


def _load_state() -> dict:
    raw = core.read_json(_ledger_path(), {})
    if not isinstance(raw, dict):
        return _default_state()
    state = _default_state()
    raw_rates = raw.get("rates") if isinstance(raw.get("rates"), dict) else {}
    prices = dict(DEFAULT_RATES["material_prices_per_kg"])
    if isinstance(raw_rates.get("material_prices_per_kg"), dict):
        for k, v in raw_rates["material_prices_per_kg"].items():
            name = str(k or "").strip()
            if not name:
                continue
            try:
                val = float(v)
                if 0.0 <= val <= 100000.0:
                    prices[name] = round(val, 2)
            except (TypeError, ValueError):
                pass
    state["rates"] = {
        "currency": str(raw_rates.get("currency") or "¥")[:8],
        "electricity_per_kwh": _clamp_float(raw_rates.get("electricity_per_kwh"), 0.60, 0.0, 100.0),
        "printer_watts": _clamp_float(raw_rates.get("printer_watts"), 110.0, 0.0, 5000.0),
        "depreciation_per_hour": _clamp_float(raw_rates.get("depreciation_per_hour"), 0.0, 0.0, 1000.0),
        "default_material": str(raw_rates.get("default_material") or "PLA")[:40],
        "material_prices_per_kg": prices,
    }
    state["overrides"] = raw.get("overrides") if isinstance(raw.get("overrides"), dict) else {}
    state["manual_entries"] = raw.get("manual_entries") if isinstance(raw.get("manual_entries"), list) else []
    state["updated_at"] = raw.get("updated_at") or core.now()
    return state


def _save_state(state: dict) -> None:
    state["updated_at"] = core.now()
    core.write_json(_ledger_path(), state)


def _clamp_float(val, default: float, lo: float, hi: float) -> float:
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    return round(max(lo, min(hi, f)), 4)


def _infer_material(name: str, fallback: str = "PLA") -> str:
    text = str(name or "")
    for pat, label in _MATERIAL_PATTERNS:
        if pat.search(text):
            return label
    return fallback


def _price_for_material(rates: dict, material: str) -> float:
    prices = rates.get("material_prices_per_kg") or {}
    if material in prices:
        return float(prices[material])
    low = material.lower()
    for k, v in prices.items():
        if k.lower() == low:
            return float(v)
    for k, v in prices.items():
        if k.lower() in low:
            return float(v)
    return float(prices.get("Other", 75.0))


def _iso_month(ts: str | None) -> str:
    if not ts:
        return "未知月份"
    s = str(ts).strip()
    if len(s) >= 7 and s[4] == "-":
        return s[:7]
    return "未知月份"


def _compute_cost(
    *,
    weight_g: float | None,
    duration_seconds: int | None,
    unit_price_per_kg: float,
    rates: dict,
    client_quote: float | None = None,
) -> dict:
    w = float(weight_g) if weight_g is not None and float(weight_g) >= 0 else None
    dur = int(duration_seconds) if duration_seconds is not None and int(duration_seconds) >= 0 else None

    mat_cost = round((w / 1000.0) * unit_price_per_kg, 2) if w is not None else 0.0
    hours = (dur / 3600.0) if dur is not None else 0.0
    kwh = round(hours * (float(rates["printer_watts"]) / 1000.0), 4) if dur is not None else 0.0
    elec_cost = round(kwh * float(rates["electricity_per_kwh"]), 2) if dur is not None else 0.0
    dep_cost = round(hours * float(rates["depreciation_per_hour"]), 2) if dur is not None else 0.0
    total_cost = round(mat_cost + elec_cost + dep_cost, 2)
    priced = (w is not None and w > 0) or (dur is not None and dur > 0)

    quote_val = None
    profit_val = None
    if client_quote is not None:
        try:
            quote_val = round(float(client_quote), 2)
            profit_val = round(quote_val - total_cost, 2)
        except (TypeError, ValueError):
            pass

    return {
        "material_cost": mat_cost,
        "electricity_kwh": kwh,
        "electricity_cost": elec_cost,
        "depreciation_cost": dep_cost,
        "total_cost": total_cost,
        "client_quote": quote_val,
        "profit": profit_val,
        "priced": priced,
    }


def _collect_local_project_jobs() -> list[dict]:
    """Read local Project/Pxxx/Print/J.../job.json print records."""
    rows: list[dict] = []
    proj_root = core.ROOT / "Project"
    if not proj_root.is_dir():
        return rows
    for pj in sorted(proj_root.glob("*/Print/*/job.json")):
        data = core.read_json(pj, {})
        if not isinstance(data, dict):
            continue
        if data.get("trial_only") is True:
            continue
        jid = str(data.get("id") or pj.parent.name)
        pid = str(data.get("project_id") or pj.parent.parent.parent.name.split("-", 1)[0])
        est = data.get("estimates") if isinstance(data.get("estimates"), dict) else {}
        weight_g = est.get("weight_grams")
        dur_s = est.get("prediction_seconds")
        status = str(data.get("state") or data.get("status") or "completed").lower()
        created_at = data.get("submitted_at") or data.get("created_at") or data.get("updated_at")
        mats = data.get("sliced_filament_types")
        mat_name = None
        if isinstance(mats, list) and mats:
            mat_name = str(mats[0])
        elif isinstance(data.get("mapping"), dict) and data["mapping"].get("material"):
            mat_name = str(data["mapping"]["material"])
        rows.append(
            {
                "id": f"job-{pid}-{jid}",
                "name": str(data.get("name") or f"{pid} · {jid}"),
                "raw_filename": str(data.get("remote_filename") or data.get("slice_file") or ""),
                "source": "project_job",
                "source_label": f"工作台项目 ({pid})",
                "project_id": pid,
                "date": created_at,
                "status": status,
                "default_tag": "failed" if status == "failed" else "personal",
                "material": mat_name,
                "weight_g": float(weight_g) if weight_g is not None else None,
                "duration_seconds": int(dur_s) if dur_s is not None else None,
            }
        )
    return rows


def _collect_sd_history_items() -> list[dict]:
    """Read SD card print history records without crashing if printer is offline."""
    try:
        hist = history.view(force=False)
    except Exception:
        hist = {}
    items = hist.get("items") if isinstance(hist, dict) and isinstance(hist.get("items"), list) else []
    meta_cache = lan_history._read_meta_cache()
    rows: list[dict] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        if it.get("id") == "live-current":
            continue
        rid = str(it.get("id") or "")
        if not rid:
            continue
        folder = it.get("sd_folder") or "/cache"
        fname = it.get("raw_filename") or it.get("name") or ""
        fsize = it.get("file_size") or 0
        cache_key = f"{folder}/{fname}:{fsize}"
        meta = meta_cache.get(cache_key) if isinstance(meta_cache.get(cache_key), dict) else {}

        weight = it.get("reported_weight_grams")
        if weight is None and meta.get("weight_grams") is not None:
            weight = meta.get("weight_grams")
        dur = it.get("duration_seconds")
        if dur is None and meta.get("duration_seconds") is not None:
            dur = meta.get("duration_seconds")
        mat = meta.get("filament_type")

        status = str(it.get("status") or "completed").lower()
        rows.append(
            {
                "id": rid,
                "name": str(it.get("name") or fname or rid),
                "raw_filename": str(fname),
                "source": "p1s_sdcard",
                "source_label": "P1S SD 卡",
                "project_id": it.get("project_id"),
                "date": it.get("started_at") or it.get("created_at"),
                "status": status,
                "default_tag": "failed" if status == "failed" else "personal",
                "material": mat,
                "weight_g": float(weight) if weight is not None else None,
                "duration_seconds": int(dur) if dur is not None else None,
            }
        )
    return rows


def overview(*, month: str | None = None) -> dict:
    """Return full print cost ledger, KPIs, material breakdown, and monthly summary."""
    state = _load_state()
    rates = state["rates"]
    overrides = state["overrides"]
    default_mat = rates.get("default_material") or "PLA"

    sd_rows = _collect_sd_history_items()
    sd_stems = {lan_history._clean_print_name(r["raw_filename"])[0].lower() for r in sd_rows if r.get("raw_filename")}

    combined_raw: list[dict] = list(sd_rows)
    for jr in _collect_local_project_jobs():
        j_stem = lan_history._clean_print_name(jr["raw_filename"])[0].lower() if jr.get("raw_filename") else ""
        if j_stem and j_stem in sd_stems:
            continue
        combined_raw.append(jr)

    for me in state["manual_entries"]:
        if not isinstance(me, dict) or not me.get("id"):
            continue
        combined_raw.append(
            {
                "id": str(me["id"]),
                "name": str(me.get("name") or "手动记录"),
                "raw_filename": "",
                "source": "manual",
                "source_label": "手动记账",
                "project_id": None,
                "date": me.get("date") or me.get("created_at"),
                "status": "completed",
                "default_tag": str(me.get("tag") or "personal"),
                "material": me.get("material") or default_mat,
                "weight_g": me.get("weight_g"),
                "duration_seconds": me.get("duration_seconds"),
                "unit_price_per_kg": me.get("unit_price_per_kg"),
                "client_quote": me.get("client_quote"),
                "note": me.get("note") or "",
            }
        )

    all_records: list[dict] = []
    for base in combined_raw:
        rid = base["id"]
        ov = overrides.get(rid) if isinstance(overrides.get(rid), dict) else {}
        if ov.get("hidden") is True:
            continue

        mat = str(ov.get("material") or base.get("material") or _infer_material(base["name"], default_mat)).strip() or default_mat
        weight_g = ov["weight_g"] if "weight_g" in ov and ov["weight_g"] is not None else base.get("weight_g")
        dur_s = ov["duration_seconds"] if "duration_seconds" in ov and ov["duration_seconds"] is not None else base.get("duration_seconds")
        tag = str(ov.get("tag") or base.get("default_tag") or "personal")
        if tag not in TAG_LABELS:
            tag = "personal"

        custom_price = ov.get("unit_price_per_kg") if "unit_price_per_kg" in ov else base.get("unit_price_per_kg")
        unit_price = float(custom_price) if custom_price is not None else _price_for_material(rates, mat)
        client_quote = ov.get("client_quote") if "client_quote" in ov else base.get("client_quote")
        note = str(ov.get("note") if "note" in ov else base.get("note") or "").strip()

        calc = _compute_cost(
            weight_g=weight_g,
            duration_seconds=dur_s,
            unit_price_per_kg=unit_price,
            rates=rates,
            client_quote=client_quote,
        )
        rec_month = _iso_month(base.get("date"))
        all_records.append(
            {
                "id": rid,
                "name": base["name"],
                "raw_filename": base.get("raw_filename") or "",
                "source": base["source"],
                "source_label": base["source_label"],
                "project_id": base.get("project_id"),
                "date": base.get("date"),
                "month": rec_month,
                "tag": tag,
                "tag_label": TAG_LABELS[tag],
                "material": mat,
                "weight_g": round(float(weight_g), 2) if weight_g is not None else None,
                "duration_seconds": int(dur_s) if dur_s is not None else None,
                "unit_price_per_kg": round(unit_price, 2),
                "has_override": bool(ov),
                "note": note,
                **calc,
            }
        )

    all_records.sort(key=lambda r: (r.get("date") or "", r["id"]), reverse=True)

    # Monthly aggregates across ALL records (for dropdown & trend)
    month_map: dict[str, dict] = {}
    for r in all_records:
        m = r["month"]
        if m not in month_map:
            month_map[m] = {
                "month": m,
                "total_cost": 0.0,
                "material_cost": 0.0,
                "electricity_cost": 0.0,
                "weight_g": 0.0,
                "count": 0,
            }
        mb = month_map[m]
        mb["total_cost"] = round(mb["total_cost"] + r["total_cost"], 2)
        mb["material_cost"] = round(mb["material_cost"] + r["material_cost"], 2)
        mb["electricity_cost"] = round(mb["electricity_cost"] + r["electricity_cost"], 2)
        mb["weight_g"] = round(mb["weight_g"] + (r["weight_g"] or 0.0), 2)
        mb["count"] += 1
    by_month = sorted(month_map.values(), key=lambda x: x["month"], reverse=True)

    clean_month = (month or "").strip()
    if clean_month and clean_month != "all":
        records = [r for r in all_records if r["month"] == clean_month]
    else:
        records = all_records

    now_month = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m")
    this_month_recs = [r for r in all_records if r["month"] == now_month]

    total_cost = round(sum(r["total_cost"] for r in records), 2)
    material_cost = round(sum(r["material_cost"] for r in records), 2)
    electricity_cost = round(sum(r["electricity_cost"] for r in records), 2)
    depreciation_cost = round(sum(r["depreciation_cost"] for r in records), 2)
    total_weight_g = round(sum(r["weight_g"] or 0.0 for r in records), 2)
    total_duration_s = int(sum(r["duration_seconds"] or 0 for r in records))
    total_kwh = round(sum(r["electricity_kwh"] for r in records), 3)
    priced_records = [r for r in records if r["priced"]]
    failed_records = [r for r in records if r["tag"] == "failed"]
    client_records = [r for r in records if r["tag"] == "client" and r["client_quote"] is not None]

    # Material breakdown
    mat_map: dict[str, dict] = {}
    for r in records:
        m = r["material"]
        if m not in mat_map:
            mat_map[m] = {"material": m, "weight_g": 0.0, "material_cost": 0.0, "total_cost": 0.0, "count": 0}
        b = mat_map[m]
        b["weight_g"] = round(b["weight_g"] + (r["weight_g"] or 0.0), 2)
        b["material_cost"] = round(b["material_cost"] + r["material_cost"], 2)
        b["total_cost"] = round(b["total_cost"] + r["total_cost"], 2)
        b["count"] += 1
    by_material = sorted(mat_map.values(), key=lambda x: (x["total_cost"], x["weight_g"], x["count"]), reverse=True)
    for b in by_material:
        b["percent"] = round((b["total_cost"] / total_cost) * 100.0, 1) if total_cost > 0 else 0.0

    return {
        "rates": rates,
        "filter_month": clean_month or "all",
        "current_month": now_month,
        "summary": {
            "total_cost": total_cost,
            "material_cost": material_cost,
            "electricity_cost": electricity_cost,
            "depreciation_cost": depreciation_cost,
            "this_month_cost": round(sum(r["total_cost"] for r in this_month_recs), 2),
            "this_month_count": len(this_month_recs),
            "total_weight_g": total_weight_g,
            "total_duration_seconds": total_duration_s,
            "total_kwh": total_kwh,
            "record_count": len(records),
            "priced_count": len(priced_records),
            "unpriced_count": len(records) - len(priced_records),
            "avg_cost_per_print": round(total_cost / len(priced_records), 2) if priced_records else 0.0,
            "failed_cost": round(sum(r["total_cost"] for r in failed_records), 2),
            "failed_count": len(failed_records),
            "client_revenue": round(sum(r["client_quote"] or 0.0 for r in client_records), 2),
            "client_profit": round(sum(r["profit"] or 0.0 for r in client_records), 2),
        },
        "by_material": by_material,
        "by_month": by_month,
        "records": records,
        "updated_at": state["updated_at"],
        "print_authorized": False,
    }


def update_rates(
    *,
    electricity_per_kwh: float | None = None,
    printer_watts: float | None = None,
    depreciation_per_hour: float | None = None,
    default_material: str | None = None,
    material_prices_per_kg: dict[str, float] | None = None,
) -> dict:
    with core.lock("cost-ledger"):
        state = _load_state()
        r = state["rates"]
        if electricity_per_kwh is not None:
            r["electricity_per_kwh"] = _clamp_float(electricity_per_kwh, r["electricity_per_kwh"], 0.0, 100.0)
        if printer_watts is not None:
            r["printer_watts"] = _clamp_float(printer_watts, r["printer_watts"], 0.0, 5000.0)
        if depreciation_per_hour is not None:
            r["depreciation_per_hour"] = _clamp_float(depreciation_per_hour, r["depreciation_per_hour"], 0.0, 1000.0)
        if default_material is not None and default_material.strip():
            r["default_material"] = default_material.strip()[:40]
        if isinstance(material_prices_per_kg, dict):
            next_prices = dict(r.get("material_prices_per_kg") or {})
            for k, v in material_prices_per_kg.items():
                name = str(k or "").strip()[:40]
                if not name:
                    continue
                next_prices[name] = _clamp_float(v, 75.0, 0.0, 100000.0)
            r["material_prices_per_kg"] = next_prices
        state["rates"] = r
        _save_state(state)
    return overview()


def update_record_override(record_id: str, patch: dict) -> dict:
    rid = str(record_id or "").strip()
    if not rid or len(rid) > 120:
        raise core.WorkflowError("无效的账本记录 ID")
    with core.lock("cost-ledger"):
        state = _load_state()
        cur = dict(state["overrides"].get(rid) or {})
        if "material" in patch and patch["material"] is not None:
            cur["material"] = str(patch["material"]).strip()[:40]
        if "weight_g" in patch:
            cur["weight_g"] = None if patch["weight_g"] is None else _clamp_float(patch["weight_g"], 0.0, 0.0, 100000.0)
        if "duration_seconds" in patch:
            cur["duration_seconds"] = None if patch["duration_seconds"] is None else max(0, min(8640000, int(patch["duration_seconds"])))
        if "unit_price_per_kg" in patch:
            cur["unit_price_per_kg"] = None if patch["unit_price_per_kg"] is None else _clamp_float(patch["unit_price_per_kg"], 65.0, 0.0, 100000.0)
        if "tag" in patch and patch["tag"] is not None:
            t = str(patch["tag"]).strip()
            if t not in TAG_LABELS:
                raise core.WorkflowError("不支持的分类标签")
            cur["tag"] = t
        if "client_quote" in patch:
            cur["client_quote"] = None if patch["client_quote"] is None else _clamp_float(patch["client_quote"], 0.0, 0.0, 1000000.0)
        if "note" in patch and patch["note"] is not None:
            cur["note"] = str(patch["note"]).strip()[:300]
        if "hidden" in patch and patch["hidden"] is not None:
            cur["hidden"] = bool(patch["hidden"])
        state["overrides"][rid] = cur
        _save_state(state)
    return overview()


def add_manual_entry(
    *,
    name: str,
    material: str = "PLA",
    weight_g: float = 0.0,
    duration_minutes: float = 0.0,
    unit_price_per_kg: float | None = None,
    tag: str = "personal",
    client_quote: float | None = None,
    note: str = "",
    date: str | None = None,
) -> dict:
    clean_name = str(name or "").strip()
    if not clean_name:
        raise core.WorkflowError("请填写打印件名称")
    if tag not in TAG_LABELS:
        raise core.WorkflowError("不支持的分类标签")
    entry_id = f"man-{secrets.token_hex(5)}"
    entry = {
        "id": entry_id,
        "name": clean_name[:120],
        "material": (str(material or "PLA").strip() or "PLA")[:40],
        "weight_g": _clamp_float(weight_g, 0.0, 0.0, 100000.0),
        "duration_seconds": max(0, int(round(float(duration_minutes or 0.0) * 60.0))),
        "unit_price_per_kg": None if unit_price_per_kg is None else _clamp_float(unit_price_per_kg, 65.0, 0.0, 100000.0),
        "tag": tag,
        "client_quote": None if client_quote is None else _clamp_float(client_quote, 0.0, 0.0, 1000000.0),
        "note": str(note or "").strip()[:300],
        "date": (date or "").strip() or core.now(),
        "created_at": core.now(),
    }
    with core.lock("cost-ledger"):
        state = _load_state()
        state["manual_entries"].insert(0, entry)
        _save_state(state)
    return {"entry": entry, "overview": overview(), "print_authorized": False}


def delete_manual_entry(entry_id: str) -> dict:
    eid = str(entry_id or "").strip()
    with core.lock("cost-ledger"):
        state = _load_state()
        before = len(state["manual_entries"])
        state["manual_entries"] = [e for e in state["manual_entries"] if e.get("id") != eid]
        if len(state["manual_entries"]) == before:
            raise core.WorkflowError("未找到该手动记账记录")
        state["overrides"].pop(eid, None)
        _save_state(state)
    return {"deleted_id": eid, "overview": overview(), "print_authorized": False}


def _parse_duration_str(text: str) -> int | None:
    """Parse Bambu gcode duration strings like '2h 15m 30s', '45m 12s', '1d 2h 3m'."""
    total = 0
    matched = False
    for pat, mult in ((r"(\d+)\s*d", 86400), (r"(\d+)\s*h", 3600), (r"(\d+)\s*m(?!s)", 60), (r"(\d+)\s*s", 1)):
        m = re.search(pat, text, re.I)
        if m:
            total += int(m.group(1)) * mult
            matched = True
    return total if matched and total > 0 else None


def parse_gcode_header_cost_meta(gcode_head: str) -> dict:
    """Extract real weight (g), duration (s), and filament_type from Bambu Studio plate_*.gcode header."""
    out: dict = {}
    usage = lan_history.parse_gcode_header_filament_usage(gcode_head)
    if usage.get("total_g"):
        out["weight_grams"] = usage["total_g"]

    for line in gcode_head.splitlines()[:220]:
        s = line.strip()
        if not s.startswith(";"):
            continue
        low = s.lower()
        if "duration_seconds" not in out and ("total estimated time:" in low or "estimated printing time" in low):
            rhs = s.split("total estimated time:", 1)[1] if "total estimated time:" in low else (s.split("=", 1)[1] if "=" in s else s)
            secs = _parse_duration_str(rhs)
            if secs:
                out["duration_seconds"] = secs
        if "filament_type" not in out and re.match(r"^;\s*filament_type\s*=", low):
            rhs = s.split("=", 1)[1].strip()
            first = rhs.split(";")[0].split(",")[0].strip().strip('"')
            if first:
                out["filament_type"] = first
    return out


def sync_sd_slicer_metadata(*, limit: int = 12) -> dict:
    """Lazily read first ~360KB of uncached SD `.3mf` files to populate real slicer weight/duration/material."""
    hist = history.view(force=False)
    items = hist.get("items") if isinstance(hist, dict) and isinstance(hist.get("items"), list) else []
    meta_cache = lan_history._read_meta_cache()

    candidates: list[tuple[str, str, int, str]] = []
    for it in items:
        if not it.get("is_3mf") or it.get("source") != "p1s_sdcard":
            continue
        folder = str(it.get("sd_folder") or "/cache")
        fname = str(it.get("raw_filename") or "")
        size = int(it.get("file_size") or 0)
        if not fname:
            continue
        ck = f"{folder}/{fname}:{size}"
        existing = meta_cache.get(ck) if isinstance(meta_cache.get(ck), dict) else {}
        if existing.get("weight_grams") is not None and existing.get("duration_seconds") is not None:
            continue
        candidates.append((folder, fname, size, ck))
        if len(candidates) >= max(1, min(30, int(limit))):
            break

    synced = 0
    failed = 0
    if candidates:
        ftps = None
        try:
            ftps, _ = lan_history._ftps_connect(timeout=15.0)
            for folder, fname, _size, ck in candidates:
                buf = bytearray()
                try:
                    lan_history._ftps_stream_file(
                        ftps,
                        f"{folder.rstrip('/')}/{fname}",
                        buf.extend,
                        max_bytes=380_000,
                    )
                except Exception:
                    failed += 1
                    continue

                parsed: dict = {}
                pos = 0
                while True:
                    idx = buf.find(b"PK\x03\x04", pos)
                    if idx < 0 or idx + 30 > len(buf):
                        break
                    _v, _f, comp, _mt, _md, _c, _cs, _us, nlen, xlen = struct.unpack_from("<HHHHHIIIHH", buf, idx + 4)
                    ds = idx + 30 + nlen + xlen
                    if ds > len(buf):
                        break
                    entry_name = bytes(buf[idx + 30 : idx + 30 + nlen]).decode("utf-8", "replace")
                    if entry_name.startswith("Metadata/plate_") and entry_name.endswith(".gcode"):
                        try:
                            if comp == 8:
                                dec = zlib.decompressobj(-zlib.MAX_WBITS)
                                head_txt = dec.decompress(bytes(buf[ds:]), 28672).decode("utf-8", "replace")
                            else:
                                head_txt = bytes(buf[ds : ds + 28672]).decode("utf-8", "replace")
                            parsed = parse_gcode_header_cost_meta(head_txt)
                        except Exception:
                            pass
                        break
                    pos = idx + 4

                if parsed:
                    lan_history._save_meta_entry(ck, {**(meta_cache.get(ck) or {}), **parsed})
                    synced += 1
                else:
                    failed += 1
        except Exception as exc:
            raise core.WorkflowError(f"连接 P1S 同步切片用量失败：{exc}") from exc
        finally:
            if ftps is not None:
                try:
                    ftps.close()
                except Exception:
                    pass

    return {
        "scanned": len(candidates),
        "synced": synced,
        "failed": failed,
        "overview": overview(),
        "print_authorized": False,
    }


def export_csv(*, month: str | None = None) -> bytes:
    """Export filtered ledger records as UTF-8-SIG CSV for Excel/Numbers."""
    data = overview(month=month)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "日期",
            "任务名称",
            "来源",
            "分类标签",
            "材料",
            "耗材用量(g)",
            "打印时长(分钟)",
            "材料单价(元/kg)",
            "材料成本(元)",
            "电费成本(元)",
            "折旧成本(元)",
            "总成本(元)",
            "代打报价(元)",
            "毛利(元)",
            "备注",
        ]
    )
    for r in data["records"]:
        dur_min = round(r["duration_seconds"] / 60.0, 1) if r.get("duration_seconds") is not None else ""
        writer.writerow(
            [
                (r.get("date") or "")[:19].replace("T", " "),
                r["name"],
                r["source_label"],
                r["tag_label"],
                r["material"],
                "" if r.get("weight_g") is None else r["weight_g"],
                dur_min,
                r["unit_price_per_kg"],
                r["material_cost"],
                r["electricity_cost"],
                r["depreciation_cost"],
                r["total_cost"],
                "" if r.get("client_quote") is None else r["client_quote"],
                "" if r.get("profit") is None else r["profit"],
                r.get("note") or "",
            ]
        )
    return buf.getvalue().encode("utf-8-sig")
