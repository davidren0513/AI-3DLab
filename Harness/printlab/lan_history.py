"""Direct LAN Bambu Lab P1S print history & timelapse reader over read-only FTPS (990) + MQTT.

Reads `/cache` (.3mf & .gcode files) and `/timelapse` (.avi + thumbnails) directly
from the printer's micro-SD card, merges live MQTT print progress and local project
links, and caches thumbnails/metadata lazily on disk so `/api/history` stays fast
and never requires Bambuddy. Strictly read-only (`print_authorized: False`).
"""
from __future__ import annotations

import datetime as dt
import ftplib
import hashlib
import io
import json
import os
import re
import socket
import ssl
import struct
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path
from urllib.parse import quote

from . import core, lan_printer

FTPS_PORT = 990
HISTORY_CACHE_TTL_SECONDS = 180.0
MAX_3MF_THUMB_SCAN_BYTES = 512 * 1024
_ftps_thumb_sem = threading.Semaphore(2)

_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_LIST_RE = re.compile(
    r"^(?P<perm>[d\-l][rwxst\-]{9})\s+\d+\s+\S+\s+\S+\s+(?P<size>\d+)\s+"
    r"(?P<mon>[A-Za-z]{3})\s+(?P<day>\d{1,2})\s+(?P<yt>\d{4}|\d{1,2}:\d{2})\s+(?P<name>.+)$"
)


class _ImplicitFTPS(ftplib.FTP_TLS):
    def connect(self, host="", port=FTPS_PORT, timeout=-999, source_address=None):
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
        self.file = self.sock.makefile("r", encoding="utf-8", errors="replace")
        self.welcome = self.getresp()
        return self.welcome

    def ntransfercmd(self, cmd, rest=None):
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if self._prot_p:
            conn = self.context.wrap_socket(conn, server_hostname=self.host, session=self.sock.session)
        return conn, size


def _ftps_connect(timeout: float = 10.0) -> tuple[_ImplicitFTPS, str]:
    cfg = lan_printer._read_raw_config()
    if not cfg.get("enabled") or not cfg.get("ip"):
        raise core.WorkflowError("尚未启用局域网直连打印机")
    access = (cfg.get("access_code") or "").strip()
    if not access:
        raise core.WorkflowError("缺少局域网访问码（Access Code），无法读取打印机 SD 卡历史")
    ip = str(cfg["ip"]).strip()
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    ftps = _ImplicitFTPS(context=ctx)
    ftps.connect(ip, FTPS_PORT, timeout=timeout)
    ftps.login("bblp", access)
    ftps.prot_p()
    return ftps, ip


def _parse_list_line(line: str, now_utc: dt.datetime | None = None) -> dict | None:
    m = _LIST_RE.match(line.strip())
    if not m:
        return None
    if m.group("perm").startswith("d"):
        return None
    name = m.group("name").strip()
    if not name or name in {".", ".."}:
        return None
    size = int(m.group("size"))
    mon = _MONTHS.get(m.group("mon").lower(), 1)
    day = int(m.group("day"))
    yt = m.group("yt")
    ref = now_utc or dt.datetime.now(dt.timezone.utc)
    try:
        if ":" in yt:
            hh, mm = [int(x) for x in yt.split(":", 1)]
            year = ref.year
            stamp = dt.datetime(year, mon, day, hh, mm, tzinfo=dt.timezone.utc)
            if stamp > ref + dt.timedelta(days=2):
                stamp = stamp.replace(year=year - 1)
        else:
            stamp = dt.datetime(int(yt), mon, day, 12, 0, tzinfo=dt.timezone.utc)
        iso = stamp.isoformat()
    except ValueError:
        iso = None
    return {"name": name, "size": size, "timestamp": iso}


def _list_dir(ftps: _ImplicitFTPS, folder: str) -> list[dict]:
    raw: list[str] = []
    try:
        ftps.retrlines(f"LIST {folder}", raw.append)
    except Exception:
        return []
    now_utc = dt.datetime.now(dt.timezone.utc)
    rows = []
    for ln in raw:
        parsed = _parse_list_line(ln, now_utc=now_utc)
        if parsed:
            rows.append(parsed)
    return rows


def _clean_print_name(filename: str) -> tuple[str, int | None]:
    stem = filename
    plate_num = None
    m_plate = re.search(r"_plate_(\d+)(?:\.gcode(?:\.3mf)?)?$", stem, re.I)
    if m_plate:
        plate_num = int(m_plate.group(1))
        stem = stem[: m_plate.start()]
    for suffix in (".gcode.3mf", ".3mf", ".gcode"):
        if stem.lower().endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    return stem.strip(" _-") or filename, plate_num


def _parse_timelapse_stamp(filename: str) -> str | None:
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})-(\d{2})", filename)
    if not m:
        return None
    try:
        vals = [int(x) for x in m.groups()]
        return dt.datetime(*vals, tzinfo=dt.timezone.utc).isoformat()
    except ValueError:
        return None


def _meta_cache_path() -> Path:
    return core.ROOT / "Runtime/history/lan-meta-cache.json"


def _thumb_cache_dir() -> Path:
    return core.ROOT / "Library/References/PrintHistory/LanThumbs"


def _read_meta_cache() -> dict:
    data = core.read_json(_meta_cache_path(), {})
    return data if isinstance(data, dict) else {}


def _save_meta_entry(cache_key: str, meta: dict) -> None:
    with core.lock("lan-history-meta"):
        cur = _read_meta_cache()
        cur[cache_key] = meta
        core.write_json(_meta_cache_path(), cur)


def _local_projects_by_id() -> dict[str, dict]:
    out = {}
    proj_root = core.ROOT / "Project"
    if not proj_root.is_dir():
        return out
    for pj in proj_root.glob("*/project.json"):
        data = core.read_json(pj, {})
        if data.get("id"):
            out[str(data["id"]).upper()] = data
    return out


def _safe_sd_filename(filename: str) -> str:
    clean = (filename or "").strip()
    if not clean or "/" in clean or "\\" in clean or clean in {".", ".."} or "\x00" in clean:
        raise core.WorkflowError("无效的 SD 卡文件名")
    return clean


def validate_sd_download(folder: str, filename: str) -> str:
    clean_file = _safe_sd_filename(filename)
    if folder not in {"/cache", "/", "/timelapse"}:
        raise core.WorkflowError("不支持的 SD 卡目录")
    if not clean_file.lower().endswith((".3mf", ".gcode", ".avi", ".mp4")):
        raise core.WorkflowError("仅允许下载 .3mf / .gcode / .avi / .mp4 文件")
    return clean_file


def _extract_png_from_zip_prefix(buf: bytes | bytearray) -> bytes | None:
    """Scan a streaming ZIP prefix for an embedded Bambu plate PNG without downloading the whole archive."""
    targets = ("Metadata/plate_1.png", "Metadata/plate_1_small.png", "Metadata/top_1.png")
    pos = 0
    while True:
        idx = buf.find(b"PK\x03\x04", pos)
        if idx < 0 or idx + 30 > len(buf):
            return None
        _ver, _flags, comp, _mt, _md, _crc, _csize, _usize, nlen, xlen = struct.unpack_from(
            "<HHHHHIIIHH", buf, idx + 4
        )
        data_start = idx + 30 + nlen + xlen
        if data_start > len(buf):
            return None
        name = bytes(buf[idx + 30 : idx + 30 + nlen]).decode("utf-8", "replace")
        if name in targets:
            if comp == 0:
                if buf[data_start : data_start + 8] == b"\x89PNG\r\n\x1a\n":
                    iend = buf.find(b"IEND\xaeB\x60\x82", data_start)
                    if iend > data_start:
                        return bytes(buf[data_start : iend + 8])
            elif comp == 8:
                dec = zlib.decompressobj(-zlib.MAX_WBITS)
                try:
                    out = dec.decompress(bytes(buf[data_start:]))
                    if dec.eof and out[:8] == b"\x89PNG\r\n\x1a\n":
                        return out
                except zlib.error:
                    pass
        pos = idx + 4


def _ftps_stream_file(ftps: _ImplicitFTPS, remote: str, on_chunk, *, stop_check=None, max_bytes: int | None = None) -> int:
    """Read a remote file over implicit FTPS without calling SSLSocket.unwrap() (which hangs on P1S)."""
    ftps.voidcmd("TYPE I")
    conn, _ = ftps.ntransfercmd(f"RETR {remote}")
    total = 0
    stopped_early = False
    try:
        while True:
            if max_bytes is not None and total >= max_bytes:
                stopped_early = True
                break
            chunk = conn.recv(32768)
            if not chunk:
                break
            total += len(chunk)
            on_chunk(chunk)
            if stop_check is not None and stop_check():
                stopped_early = True
                break
    finally:
        try:
            conn.close()
        except Exception:
            pass
    if not stopped_early:
        try:
            ftps.voidresp()
        except Exception:
            pass
    return total


def view(force: bool = False) -> dict:
    cache_path = core.ROOT / "Runtime/history/lan-latest.json"
    with core.lock("lan-print-history"):
        cached = core.read_json(cache_path, {})
        stamp = cached.get("updated_at")
        if not force and stamp:
            try:
                parsed = dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
                age = (dt.datetime.now(dt.timezone.utc) - parsed).total_seconds()
                if 0 <= age < HISTORY_CACHE_TTL_SECONDS and isinstance(cached.get("items"), list):
                    return cached
            except ValueError:
                pass

        ftps = None
        try:
            ftps, ip = _ftps_connect(timeout=10.0)
            cache_entries = _list_dir(ftps, "/cache")
            root_entries = _list_dir(ftps, "/")
            tl_entries = _list_dir(ftps, "/timelapse")
            tl_thumbs = {e["name"] for e in _list_dir(ftps, "/timelapse/thumbnail")}
        except Exception as exc:
            if cached.get("items"):
                return {**cached, "stale": True, "message": f"读取 P1S SD 卡失败（{exc}），当前显示上次缓存记录。"}
            return {
                "state": "unavailable",
                "source": "direct_lan",
                "stale": True,
                "items": [],
                "timelapses": [],
                "counts": {"records": 0, "prints": 0, "external": 0, "linked": 0, "completed": 0, "timelapses": 0},
                "message": f"暂时无法从 P1S SD 卡读取打印历史：{exc}",
            }
        finally:
            if ftps is not None:
                try:
                    ftps.close()
                except Exception:
                    pass

        projects = _local_projects_by_id()
        meta_cache = _read_meta_cache()
        items: list[dict] = []

        # Combine /cache and root .3mf/.gcode files, deduplicating sibling .3mf + _plate_N.gcode pairs
        raw_print_files = [("/cache", e) for e in cache_entries] + [("/", e) for e in root_entries]
        threemf_by_key: dict[tuple[str, str], dict] = {}
        gcode_entries: list[tuple[str, dict, str, int | None]] = []

        for folder, entry in raw_print_files:
            fname = entry["name"]
            low = fname.lower()
            if entry["size"] <= 0:
                continue
            if not (low.endswith(".3mf") or low.endswith(".gcode")):
                continue
            clean_name, plate_num = _clean_print_name(fname)
            if low.endswith(".3mf"):
                key = (folder, clean_name.lower())
                existing = threemf_by_key.get(key)
                if not existing or (entry["timestamp"] or "") > (existing["entry"]["timestamp"] or ""):
                    threemf_by_key[key] = {
                        "folder": folder,
                        "entry": entry,
                        "clean_name": clean_name,
                        "plate_num": plate_num,
                        "sibling_gcodes": [],
                        "sibling_gcode_bytes": 0,
                    }
            else:
                gcode_entries.append((folder, entry, clean_name, plate_num))

        # Merge sibling .gcode timestamps/plate numbers into their matching .3mf card
        standalone_gcodes: list[tuple[str, dict, str, int | None]] = []
        for folder, entry, clean_name, plate_num in gcode_entries:
            key = (folder, clean_name.lower())
            parent = threemf_by_key.get(key)
            if parent is not None:
                if (entry["timestamp"] or "") > (parent["entry"]["timestamp"] or ""):
                    parent["entry"] = {**parent["entry"], "timestamp": entry["timestamp"]}
                if plate_num and not parent["plate_num"]:
                    parent["plate_num"] = plate_num
                parent["sibling_gcodes"].append(entry["name"])
                parent["sibling_gcode_bytes"] += int(entry["size"] or 0)
            else:
                standalone_gcodes.append((folder, entry, clean_name, plate_num))

        merged_records: list[tuple[str, dict, str, int | None, bool, list[str], int]] = [
            (
                v["folder"],
                v["entry"],
                v["clean_name"],
                v["plate_num"],
                True,
                v["sibling_gcodes"],
                v["sibling_gcode_bytes"],
            )
            for v in threemf_by_key.values()
        ] + [
            (folder, entry, clean_name, plate_num, False, [], 0)
            for folder, entry, clean_name, plate_num in standalone_gcodes
        ]

        seen_ids: set[str] = set()
        for folder, entry, clean_name, plate_num, is_3mf, sibling_gcodes, sibling_gcode_bytes in merged_records:
            fname = entry["name"]
            key_str = f"{folder}/{fname}:{entry['size']}"
            rid = "sd-" + hashlib.sha1(key_str.encode("utf-8")).hexdigest()[:12]
            if rid in seen_ids:
                continue
            seen_ids.add(rid)

            # Match workspace project ID (e.g. P001_v002...)
            proj_match = None
            m_pid = re.match(r"^(P\d{3,4})[_\-\s]", fname, re.I)
            if m_pid and m_pid.group(1).upper() in projects:
                proj_match = projects[m_pid.group(1).upper()]

            meta = meta_cache.get(key_str) or {}
            thumb_url = None
            if is_3mf:
                q_folder = quote(folder, safe="")
                q_file = quote(fname, safe="")
                thumb_url = f"/api/device/lan/history/thumb?folder={q_folder}&file={q_file}&size={entry['size']}"

            download_url = f"/api/device/lan/history/file/{quote(fname, safe='')}?folder={quote(folder, safe='')}"
            items.append(
                {
                    "id": rid,
                    "name": clean_name + (f" · 第 {plate_num} 盘" if plate_num else ""),
                    "raw_filename": fname,
                    "sd_folder": folder,
                    "sibling_gcodes": sibling_gcodes,
                    "file_size": entry["size"],
                    "total_sd_bytes": int(entry["size"] or 0) + int(sibling_gcode_bytes or 0),
                    "is_3mf": is_3mf,
                    "has_3mf": is_3mf,
                    "is_print_event": True,
                    "status": "completed",
                    "origin": "linked_project" if proj_match else "external",
                    "project_id": proj_match["id"] if proj_match else None,
                    "project_name": proj_match.get("name") if proj_match else None,
                    "started_at": entry["timestamp"],
                    "created_at": entry["timestamp"],
                    "duration_seconds": meta.get("duration_seconds"),
                    "reported_weight_grams": meta.get("weight_grams"),
                    "progress": None,
                    "archive_id": None,
                    "archive_photo_url": thumb_url,
                    "model_preview": {"url": thumb_url, "kind": "sliced_plate"} if thumb_url else None,
                    "download_url": download_url,
                    "source": "p1s_sdcard",
                }
            )

        # Sort newest first
        items.sort(key=lambda r: (r.get("started_at") or "", r.get("raw_filename") or ""), reverse=True)

        # Check live MQTT state to highlight an active print at the top
        try:
            live_dev = lan_printer.device_status(force=False)
            pr = live_dev.get("printer") or {}
            gstate = str(pr.get("gcode_state") or pr.get("state") or "").upper()
            cur_print = pr.get("current_print") or ""
            if live_dev.get("state") == "online" and gstate in {"RUNNING", "PAUSE", "PREPARE"} and cur_print:
                items.insert(
                    0,
                    {
                        "id": "live-current",
                        "name": str(cur_print),
                        "raw_filename": str(cur_print),
                        "sd_folder": "/cache",
                        "file_size": None,
                        "is_3mf": False,
                        "has_3mf": False,
                        "is_print_event": True,
                        "status": "paused" if gstate == "PAUSE" else "printing",
                        "origin": "external",
                        "project_id": None,
                        "project_name": None,
                        "started_at": live_dev.get("updated_at"),
                        "created_at": live_dev.get("updated_at"),
                        "duration_seconds": None,
                        "reported_weight_grams": None,
                        "progress": pr.get("progress"),
                        "archive_id": None,
                        "archive_photo_url": "/api/device/lan/camera/snapshot",
                        "model_preview": {"url": "/api/device/lan/camera/snapshot", "kind": "sliced_plate"},
                        "download_url": None,
                        "source": "p1s_live_mqtt",
                    },
                )
        except Exception:
            pass

        # Collect timelapse videos + thumbnails
        timelapses: list[dict] = []
        for entry in tl_entries:
            fname = entry["name"]
            if not fname.lower().endswith((".avi", ".mp4")):
                continue
            stem = fname.rsplit(".", 1)[0]
            thumb_name = f"{stem}.jpg"
            has_thumb = thumb_name in tl_thumbs
            ts = _parse_timelapse_stamp(fname) or entry["timestamp"]
            timelapses.append(
                {
                    "id": "tl-" + hashlib.sha1(fname.encode("utf-8")).hexdigest()[:10],
                    "name": fname,
                    "raw_filename": fname,
                    "sd_folder": "/timelapse",
                    "thumb_filename": thumb_name if has_thumb else None,
                    "size": entry["size"],
                    "created_at": ts,
                    "thumb_url": (
                        f"/api/device/lan/history/timelapse-thumb?file={quote(thumb_name, safe='')}"
                        if has_thumb
                        else None
                    ),
                    "download_url": f"/api/device/lan/history/file/{quote(fname, safe='')}?folder=%2Ftimelapse",
                    "preview_url": f"/api/device/lan/history/timelapse-stream?file={quote(fname, safe='')}",
                }
            )
        timelapses.sort(key=lambda r: r.get("created_at") or "", reverse=True)

        dates = [r["started_at"] for r in items if r.get("started_at")]
        result = {
            "state": "current",
            "source": "direct_lan",
            "lan_ip": ip,
            "stale": False,
            "updated_at": core.now(),
            "items": items,
            "timelapses": timelapses,
            "counts": {
                "records": len(items),
                "prints": len(items),
                "external": sum(1 for r in items if r["origin"] == "external"),
                "linked": sum(1 for r in items if r["origin"] == "linked_project"),
                "completed": sum(1 for r in items if r["status"] == "completed"),
                "timelapses": len(timelapses),
            },
            "coverage": {
                "from": min(dates) if dates else None,
                "cloud_history_synced": False,
                "source_label": f"P1S 局域网直连 SD 卡（{ip}）",
            },
            "message": f"已直连读取 P1S SD 卡 {len(items)} 条打印文件与 {len(timelapses)} 条延时摄影。",
            "print_authorized": False,
        }
        core.write_json(cache_path, result)
        return result


def get_sd_3mf_thumbnail(folder: str, filename: str, size: int = 0) -> Path:
    """Lazily extract and permanently cache Metadata/plate_1[_small].png from a P1S SD-card .3mf."""
    clean_file = _safe_sd_filename(filename)
    if folder not in {"/cache", "/"}:
        raise core.WorkflowError("不支持的 SD 卡目录")
    if not clean_file.lower().endswith(".3mf"):
        raise core.WorkflowError("仅支持从 .3mf 文件提取模型预览图")

    cache_key = f"{folder}/{clean_file}:{size}"
    digest_key = hashlib.sha1(cache_key.encode("utf-8")).hexdigest()[:16]
    tdir = _thumb_cache_dir()
    tdir.mkdir(parents=True, exist_ok=True)
    cached_png = tdir / f"{digest_key}.png"
    missing_marker = tdir / f"{digest_key}.none"

    if cached_png.is_file():
        return cached_png
    if missing_marker.is_file():
        raise core.WorkflowError("该 3MF 文件未包含内置缩略图")

    with _ftps_thumb_sem:
        if cached_png.is_file():
            return cached_png
        ftps = None
        buf = bytearray()
        png_bytes: bytes | None = None

        def _check_found() -> bool:
            nonlocal png_bytes
            png_bytes = _extract_png_from_zip_prefix(buf)
            return png_bytes is not None

        try:
            ftps, _ = _ftps_connect(timeout=12.0)
            remote = f"{folder.rstrip('/')}/{clean_file}"
            _ftps_stream_file(
                ftps,
                remote,
                buf.extend,
                stop_check=_check_found,
                max_bytes=MAX_3MF_THUMB_SCAN_BYTES,
            )
        except Exception as exc:
            raise core.WorkflowError(f"从 P1S 读取 {clean_file} 失败：{exc}") from exc
        finally:
            if ftps is not None:
                try:
                    ftps.close()
                except Exception:
                    pass

        meta_out: dict = {}
        # If the whole small 3MF fit in the prefix, also extract slice_info.config & fallback PNG
        if png_bytes is None or len(buf) < MAX_3MF_THUMB_SCAN_BYTES:
            try:
                with zipfile.ZipFile(io.BytesIO(buf)) as z:
                    names = set(z.namelist())
                    if png_bytes is None:
                        for cand in ("Metadata/plate_1.png", "Metadata/plate_1_small.png", "Metadata/top_1.png"):
                            if cand in names:
                                png_bytes = z.read(cand)
                                break
                    if "Metadata/slice_info.config" in names:
                        root = ET.fromstring(z.read("Metadata/slice_info.config"))
                        for md in root.findall(".//plate/metadata"):
                            k, v = md.get("key"), md.get("value")
                            if k == "prediction" and "duration_seconds" not in meta_out:
                                try:
                                    meta_out["duration_seconds"] = int(float(v))
                                except (TypeError, ValueError):
                                    pass
                            elif k == "weight" and "weight_grams" not in meta_out:
                                try:
                                    meta_out["weight_grams"] = round(float(v), 2)
                                except (TypeError, ValueError):
                                    pass
            except (zipfile.BadZipFile, ET.ParseError):
                pass

        if meta_out:
            _save_meta_entry(cache_key, meta_out)
        if not png_bytes:
            missing_marker.write_text("none", encoding="utf-8")
            raise core.WorkflowError("该 3MF 文件未包含内置缩略图")

        tmp = cached_png.with_suffix(".tmp")
        tmp.write_bytes(png_bytes)
        tmp.replace(cached_png)
        return cached_png


def get_timelapse_thumbnail(filename: str) -> Path:
    """Fetch and permanently cache a tiny JPEG thumbnail from P1S `/timelapse/thumbnail/`."""
    clean_file = _safe_sd_filename(filename)
    if not clean_file.lower().endswith((".jpg", ".jpeg", ".png")):
        raise core.WorkflowError("无效的延时摄影缩略图文件名")
    tdir = _thumb_cache_dir() / "timelapse"
    tdir.mkdir(parents=True, exist_ok=True)
    digest_key = hashlib.sha1(clean_file.encode("utf-8")).hexdigest()[:16]
    cached = tdir / f"{digest_key}.jpg"
    if cached.is_file():
        return cached

    with _ftps_thumb_sem:
        if cached.is_file():
            return cached
        ftps = None
        buf = bytearray()
        try:
            ftps, _ = _ftps_connect(timeout=10.0)
            _ftps_stream_file(ftps, f"/timelapse/thumbnail/{clean_file}", buf.extend)
        except Exception as exc:
            raise core.WorkflowError(f"读取延时摄影缩略图失败：{exc}") from exc
        finally:
            if ftps is not None:
                try:
                    ftps.close()
                except Exception:
                    pass
        data = bytes(buf)
        if not data:
            raise core.WorkflowError("缩略图为空")
        tmp = cached.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(cached)
        return cached


def download_sd_file_to_temp(folder: str, filename: str) -> tuple[Path, str]:
    """Download a file from P1S SD card (`/cache`, `/`, or `/timelapse`) to a temp file for browser download."""
    clean_file = validate_sd_download(folder, filename)

    ftps = None
    fd, tmp_name = tempfile.mkstemp(prefix="bambulab-sd-", suffix=Path(clean_file).suffix)
    tmp_path = Path(tmp_name)
    try:
        ftps, _ = _ftps_connect(timeout=30.0)
        remote = f"{folder.rstrip('/')}/{clean_file}"
        with os.fdopen(fd, "wb") as fh:
            _ftps_stream_file(ftps, remote, fh.write)
        return tmp_path, clean_file
    except Exception as exc:
        tmp_path.unlink(missing_ok=True)
        raise core.WorkflowError(f"下载 SD 卡文件失败：{exc}") from exc
    finally:
        if ftps is not None:
            try:
                ftps.close()
            except Exception:
                pass


def delete_sd_items(targets: list[dict]) -> dict:
    """Batch-delete print history (.3mf / .gcode + paired gcodes) or timelapse videos from P1S SD card."""
    if not targets:
        raise core.WorkflowError("请至少选择一条要删除的记录")
    if len(targets) > 200:
        raise core.WorkflowError("单次最多批量删除 200 条记录")

    # Safety: refuse to delete a file currently being printed
    active_stem = None
    try:
        live = lan_printer.device_status(force=False)
        pr = live.get("printer") or {}
        gstate = str(pr.get("gcode_state") or pr.get("state") or "").upper()
        if live.get("state") == "online" and gstate in {"RUNNING", "PAUSE", "PREPARE"}:
            cur = str(pr.get("current_print") or "").strip()
            if cur:
                active_stem = _clean_print_name(cur)[0].lower()
    except Exception:
        pass

    validated: list[dict] = []
    for raw in targets:
        folder = str(raw.get("folder") or "/cache").strip()
        filename = validate_sd_download(folder, str(raw.get("filename") or ""))
        if active_stem and _clean_print_name(filename)[0].lower() == active_stem:
            raise core.WorkflowError(f"「{filename}」正在打印中，不能删除")
        siblings = []
        for s in raw.get("sibling_gcodes") or []:
            if isinstance(s, str) and s.strip():
                siblings.append(validate_sd_download(folder, s.strip()))
        thumb_name = None
        if folder == "/timelapse" and isinstance(raw.get("thumb_filename"), str) and raw["thumb_filename"].strip():
            thumb_name = _safe_sd_filename(raw["thumb_filename"].strip())
        validated.append(
            {
                "folder": folder,
                "filename": filename,
                "size": int(raw.get("size") or 0),
                "sibling_gcodes": siblings,
                "thumb_filename": thumb_name,
            }
        )

    deleted: list[dict] = []
    failed: list[dict] = []
    freed_bytes = 0
    tdir = _thumb_cache_dir()

    with core.lock("lan-print-history"):
        ftps = None
        try:
            ftps, ip = _ftps_connect(timeout=20.0)
            for item in validated:
                folder = item["folder"]
                fname = item["filename"]
                remote = f"{folder.rstrip('/')}/{fname}"
                try:
                    ftps.delete(remote)
                except Exception as exc:
                    failed.append({"folder": folder, "filename": fname, "error": str(exc)})
                    continue

                deleted_extras: list[str] = []
                for sib in item["sibling_gcodes"]:
                    try:
                        ftps.delete(f"{folder.rstrip('/')}/{sib}")
                        deleted_extras.append(sib)
                    except Exception:
                        pass

                if item["thumb_filename"]:
                    try:
                        ftps.delete(f"/timelapse/thumbnail/{item['thumb_filename']}")
                    except Exception:
                        pass
                    tl_key = hashlib.sha1(item["thumb_filename"].encode("utf-8")).hexdigest()[:16]
                    (tdir / "timelapse" / f"{tl_key}.jpg").unlink(missing_ok=True)
                elif fname.lower().endswith(".3mf") and item["size"] > 0:
                    ck = hashlib.sha1(f"{folder}/{fname}:{item['size']}".encode("utf-8")).hexdigest()[:16]
                    (tdir / f"{ck}.png").unlink(missing_ok=True)
                    (tdir / f"{ck}.none").unlink(missing_ok=True)

                freed_bytes += item["size"]
                deleted.append({"folder": folder, "filename": fname, "extras": deleted_extras})
        finally:
            if ftps is not None:
                try:
                    ftps.close()
                except Exception:
                    pass

        # Invalidate cached listing so next refresh reflects deletions immediately
        (core.ROOT / "Runtime/history/lan-latest.json").unlink(missing_ok=True)

    return {
        "deleted": deleted,
        "failed": failed,
        "deleted_count": len(deleted),
        "failed_count": len(failed),
        "freed_bytes": freed_bytes,
        "print_authorized": False,
    }


def parse_gcode_header_filament_usage(gcode_head: str) -> dict:
    """Parse per-slot filament gram usage from Bambu Studio plate_*.gcode header comments."""
    weights: list[float] = []
    slots: list[int] = []
    for line in gcode_head.splitlines()[:160]:
        s = line.strip()
        if not s.startswith(";"):
            continue
        low = s.lower()
        if "total filament weight [g]" in low and ":" in s:
            rhs = s.split(":", 1)[1]
            for part in rhs.replace(";", ",").split(","):
                try:
                    w = float(part.strip())
                    if w > 0:
                        weights.append(round(w, 2))
                except ValueError:
                    pass
        elif re.match(r"^;\s*filament\s*:\s*[\d,\s]+$", low):
            rhs = s.split(":", 1)[1]
            for part in rhs.split(","):
                if part.strip().isdigit():
                    slots.append(int(part.strip()))
    filaments: list[dict] = []
    for idx, w in enumerate(weights):
        slot_no = slots[idx] if idx < len(slots) else (idx + 1)
        filaments.append({"slot_number": slot_no, "used_g": w})
    return {"filaments": filaments, "total_g": round(sum(weights), 2)}


def extract_3mf_filament_usage(task_name: str, *, folder: str = "/cache") -> dict | None:
    """Fast-stream only the first ~320 KB of a P1S SD-card .3mf to extract per-slot gram usage (~1.5s)."""
    clean_task = (task_name or "").strip()
    if not clean_task:
        return None
    target_stem = _clean_print_name(clean_task)[0].lower()

    ftps = None
    try:
        ftps, _ = _ftps_connect(timeout=12.0)
        entries = _list_dir(ftps, folder)
        # Prefer exact .3mf filename, then stem match
        cand = None
        for e in entries:
            fn = e["name"]
            if not fn.lower().endswith(".3mf"):
                continue
            if fn.lower() == f"{clean_task.lower()}.3mf" or fn.lower() == clean_task.lower():
                cand = fn
                break
            if _clean_print_name(fn)[0].lower() == target_stem:
                cand = fn
        if not cand:
            return None

        buf = bytearray()
        _ftps_stream_file(ftps, f"{folder.rstrip('/')}/{cand}", buf.extend, max_bytes=360_000)
    except Exception:
        return None
    finally:
        if ftps is not None:
            try:
                ftps.close()
            except Exception:
                pass

    pos = 0
    while True:
        idx = buf.find(b"PK\x03\x04", pos)
        if idx < 0 or idx + 30 > len(buf):
            break
        _v, _f, comp, _mt, _md, _c, _cs, _us, nlen, xlen = struct.unpack_from("<HHHHHIIIHH", buf, idx + 4)
        ds = idx + 30 + nlen + xlen
        if ds > len(buf):
            break
        name = bytes(buf[idx + 30 : idx + 30 + nlen]).decode("utf-8", "replace")
        if name.startswith("Metadata/plate_") and name.endswith(".gcode"):
            try:
                if comp == 8:
                    dec = zlib.decompressobj(-zlib.MAX_WBITS)
                    head_txt = dec.decompress(bytes(buf[ds:]), 20480).decode("utf-8", "replace")
                else:
                    head_txt = bytes(buf[ds : ds + 20480]).decode("utf-8", "replace")
                parsed = parse_gcode_header_filament_usage(head_txt)
                if parsed["filaments"]:
                    return {**parsed, "filename": cand}
            except Exception:
                pass
            break
        pos = idx + 4
    return None


def _timelapse_cache_dir() -> Path:
    return core.ROOT / "Runtime/history/timelapse-cache"


def _prune_timelapse_cache(max_files: int = 6, max_bytes: int = 250 * 1024 * 1024) -> None:
    cdir = _timelapse_cache_dir()
    if not cdir.is_dir():
        return
    files = [p for p in cdir.glob("*.avi") if p.is_file()]
    files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    total = 0
    for idx, p in enumerate(files):
        sz = p.stat().st_size
        if idx >= max_files or (total + sz > max_bytes and idx > 0):
            p.unlink(missing_ok=True)
        else:
            total += sz


def iter_avi_jpeg_frames(chunk_iter):
    """Incrementally extract raw JPEG frames from a Bambu MJPG AVI byte stream."""
    buf = bytearray()
    for chunk in chunk_iter:
        if not chunk:
            continue
        buf.extend(chunk)
        while True:
            idx_db = buf.find(b"00db")
            idx_dc = buf.find(b"00dc")
            if idx_db >= 0 and idx_dc >= 0:
                pos = min(idx_db, idx_dc)
            else:
                pos = idx_db if idx_db >= 0 else idx_dc

            if pos >= 0:
                if pos > 0:
                    del buf[:pos]
                if len(buf) < 8:
                    break
                frame_len = struct.unpack_from("<I", buf, 4)[0]
                # Guard against corrupt length; valid 720p/1080p JPEG frame is <= 4 MB
                if frame_len == 0 or frame_len > 4 * 1024 * 1024:
                    del buf[:4]
                    continue
                total_needed = 8 + frame_len + (frame_len & 1)
                if len(buf) < total_needed:
                    break
                frame = bytes(buf[8 : 8 + frame_len])
                del buf[:total_needed]
                if frame[:2] == b"\xff\xd8":
                    yield frame
                continue

            # No RIFF video chunk header yet — trim leading header noise safely
            if len(buf) > 16:
                del buf[:-8]
            break


def stream_timelapse_mjpeg(filename: str, *, fps: float = 20.0, loop: bool = True):
    """Yield multipart/x-mixed-replace MJPEG frames for inline browser preview of a P1S AVI timelapse.

    Streams frame 1 live from FTPS in ~1-2s while caching the AVI locally so replay/speed control is instant.
    """
    clean_file = validate_sd_download("/timelapse", filename)
    if not clean_file.lower().endswith(".avi"):
        raise core.WorkflowError("在线流式预览仅支持 P1S .avi 延时摄影文件")
    rate = max(1.0, min(60.0, float(fps or 20.0)))
    interval = 1.0 / rate

    cdir = _timelapse_cache_dir()
    cdir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(clean_file.encode("utf-8")).hexdigest()[:16]
    cached_avi = cdir / f"{digest}.avi"

    def _emit(frame: bytes) -> bytes:
        return (
            b"--frame\r\n"
            b"Content-Type: image/jpeg\r\n"
            + f"Content-Length: {len(frame)}\r\n\r\n".encode("ascii")
            + frame
            + b"\r\n"
        )

    def _stream_from_local():
        try:
            os.utime(cached_avi, None)
        except OSError:
            pass
        while True:
            sent_any = False
            with cached_avi.open("rb") as fh:
                def _file_chunks():
                    while True:
                        blk = fh.read(65536)
                        if not blk:
                            break
                        yield blk

                for frame in iter_avi_jpeg_frames(_file_chunks()):
                    t0 = time.monotonic()
                    sent_any = True
                    yield _emit(frame)
                    wait = interval - (time.monotonic() - t0)
                    if wait > 0:
                        time.sleep(wait)
            if not loop or not sent_any:
                break

    if cached_avi.is_file() and cached_avi.stat().st_size > 1024:
        yield from _stream_from_local()
        return

    # Live stream from P1S FTPS while recording to a temp file for subsequent instant replays
    ftps = None
    conn = None
    tmp_path = cdir / f".{digest}.{os.getpid()}.{threading.get_ident()}.tmp"
    completed = False
    try:
        ftps, _ = _ftps_connect(timeout=15.0)
        ftps.voidcmd("TYPE I")
        conn, _ = ftps.ntransfercmd(f"RETR /timelapse/{clean_file}")
        with tmp_path.open("wb") as out_fh:
            def _ftps_chunks():
                nonlocal completed
                while True:
                    blk = conn.recv(32768)
                    if not blk:
                        completed = True
                        break
                    out_fh.write(blk)
                    yield blk

            for frame in iter_avi_jpeg_frames(_ftps_chunks()):
                t0 = time.monotonic()
                yield _emit(frame)
                wait = interval - (time.monotonic() - t0)
                if wait > 0:
                    time.sleep(wait)
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        if ftps is not None:
            try:
                ftps.close()
            except Exception:
                pass
        if completed and tmp_path.is_file() and tmp_path.stat().st_size > 1024:
            try:
                tmp_path.replace(cached_avi)
                _prune_timelapse_cache()
            except OSError:
                tmp_path.unlink(missing_ok=True)
        else:
            tmp_path.unlink(missing_ok=True)

    if loop and cached_avi.is_file() and cached_avi.stat().st_size > 1024:
        yield from _stream_from_local()


# ---------------------------------------------------------------------------
# Phase 4: SD Card Storage Breakdown Visualization & Quick Cleanup
# ---------------------------------------------------------------------------

SD_STORAGE_CACHE_TTL_SECONDS = 60.0
_SD_CATEGORY_META = [
    ("models", "切片模型 (.3mf / .gcode)", "#3b82f6"),
    ("timelapse", "延时摄影 (/timelapse)", "#8b5cf6"),
    ("ipcam", "监控录像 (/ipcam)", "#f59e0b"),
    ("cache_misc", "缓存与日志", "#06b6d4"),
    ("other", "其它文件", "#64748b"),
]


def _list_dir_with_subdirs(ftps: _ImplicitFTPS, folder: str) -> tuple[list[dict], list[str]]:
    """List regular files and immediate subdirectory names in an FTPS folder."""
    raw: list[str] = []
    try:
        ftps.retrlines(f"LIST {folder}", raw.append)
    except Exception:
        return [], []
    now_utc = dt.datetime.now(dt.timezone.utc)
    files: list[dict] = []
    subdirs: list[str] = []
    for ln in raw:
        m = _LIST_RE.match(ln.strip())
        if not m:
            continue
        name = m.group("name").strip()
        if not name or name in {".", ".."}:
            continue
        if m.group("perm").startswith("d"):
            subdirs.append(name)
            continue
        parsed = _parse_list_line(ln, now_utc=now_utc)
        if parsed:
            files.append(parsed)
    return files, subdirs


def _classify_sd_file(folder: str, filename: str) -> str:
    low_dir = (folder or "/").strip().lower()
    low_name = (filename or "").strip().lower()
    if low_dir.startswith("/timelapse"):
        return "timelapse"
    if low_dir.startswith("/ipcam"):
        return "ipcam"
    if low_name.endswith((".3mf", ".gcode")):
        return "models"
    if low_dir.startswith(("/cache", "/logger", "/recorder")):
        return "cache_misc"
    return "other"


def _entry_age_days(timestamp_iso: str | None, now_utc: dt.datetime) -> float | None:
    if not timestamp_iso:
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(timestamp_iso).replace("Z", "+00:00"))
        return max(0.0, (now_utc - parsed).total_seconds() / 86400.0)
    except ValueError:
        return None


_SD_STANDARD_CAPACITIES_GB = (32, 64, 128, 256, 512, 1024)


def _sd_capacity_config_path() -> Path:
    return core.ROOT / "Context/sd-card-config.json"


def _load_configured_sd_capacity_gb() -> float | None:
    cfg = core.read_json(_sd_capacity_config_path(), {})
    if isinstance(cfg, dict):
        val = cfg.get("capacity_gb")
        if isinstance(val, (int, float)) and 4 <= float(val) <= 2048:
            return round(float(val), 1)
    return None


def _attach_sd_capacity(payload: dict) -> dict:
    """Attach total SD card capacity, free space, and per-category share of total capacity."""
    out = dict(payload)
    total_used = max(0, int(out.get("total_used_bytes") or 0))
    configured = _load_configured_sd_capacity_gb()
    if configured is not None:
        cap_gb = configured
        source = "configured"
    else:
        used_gb = total_used / (1024 ** 3)
        cap_gb = next((float(g) for g in _SD_STANDARD_CAPACITIES_GB if g > used_gb * 1.02), float(max(32, int(used_gb) + 32)))
        source = "auto_estimated"

    cap_bytes = int(round(cap_gb * (1024 ** 3)))
    free_bytes = max(0, cap_bytes - total_used)
    used_pct = round(min(100.0, (total_used / cap_bytes) * 100.0), 1) if cap_bytes > 0 else 0.0
    free_pct = round(max(0.0, 100.0 - used_pct), 1)

    cats = []
    for c in out.get("categories") or []:
        c_copy = dict(c)
        c_bytes = max(0, int(c_copy.get("bytes") or 0))
        c_copy["capacity_percent"] = round((c_bytes / cap_bytes) * 100.0, 1) if cap_bytes > 0 else 0.0
        cats.append(c_copy)

    out["categories"] = cats
    out["capacity_gb"] = int(cap_gb) if float(cap_gb).is_integer() else cap_gb
    out["capacity_bytes"] = cap_bytes
    out["capacity_source"] = source
    out["free_bytes"] = free_bytes
    out["used_percent"] = used_pct
    out["free_percent"] = free_pct
    return out


def set_sd_capacity_gb(capacity_gb: float | None) -> dict:
    """Persist user-configured microSD card total capacity (GB), or None to revert to auto estimate."""
    path = _sd_capacity_config_path()
    with core.lock("lan-sd-storage"):
        if capacity_gb is None:
            core.write_json(path, {"capacity_gb": None, "updated_at": core.now()})
        else:
            val = float(capacity_gb)
            if not (4.0 <= val <= 2048.0):
                raise core.WorkflowError("SD 卡总容量需在 4 GB 到 2048 GB 之间")
            clean = int(val) if val.is_integer() else round(val, 1)
            core.write_json(path, {"capacity_gb": clean, "updated_at": core.now()})
        cache_path = core.ROOT / "Runtime/history/sd-storage-latest.json"
        cached = core.read_json(cache_path, {})
        if isinstance(cached.get("categories"), list):
            updated = _attach_sd_capacity(cached)
            core.write_json(cache_path, updated)
            return updated
    return sd_storage_breakdown(force=False)


def _build_sd_breakdown_from_files(all_files: list[dict], *, ip: str = "", now_utc: dt.datetime | None = None) -> dict:
    """Pure aggregation helper for SD storage breakdown (easy to unit test)."""
    ref = now_utc or dt.datetime.now(dt.timezone.utc)
    buckets: dict[str, dict] = {
        key: {"key": key, "label": label, "color": color, "bytes": 0, "count": 0, "percent": 0.0}
        for key, label, color in _SD_CATEGORY_META
    }
    total_bytes = 0
    total_files = 0
    cleanup_stats = {
        "models_30d": {"bytes": 0, "count": 0, "label": "30 天前切片缓存"},
        "timelapse_30d": {"bytes": 0, "count": 0, "label": "30 天前延时摄影"},
        "ipcam_7d": {"bytes": 0, "count": 0, "label": "7 天前监控录像"},
    }
    largest: list[dict] = []

    for item in all_files:
        folder = str(item.get("folder") or "/")
        name = str(item.get("name") or "")
        sz = max(0, int(item.get("size") or 0))
        ts = item.get("timestamp")
        if not name:
            continue
        cat = _classify_sd_file(folder, name)
        buckets[cat]["bytes"] += sz
        buckets[cat]["count"] += 1
        total_bytes += sz
        total_files += 1

        age_days = _entry_age_days(ts, ref)
        low_name = name.lower()
        if folder == "/cache" and low_name.endswith((".3mf", ".gcode")) and age_days is not None and age_days >= 30.0:
            cleanup_stats["models_30d"]["bytes"] += sz
            cleanup_stats["models_30d"]["count"] += 1
        elif folder == "/timelapse" and low_name.endswith((".avi", ".mp4")) and age_days is not None and age_days >= 30.0:
            cleanup_stats["timelapse_30d"]["bytes"] += sz
            cleanup_stats["timelapse_30d"]["count"] += 1
        elif folder.startswith("/ipcam") and low_name.endswith((".mp4", ".avi", ".mkv")) and age_days is not None and age_days >= 7.0:
            cleanup_stats["ipcam_7d"]["bytes"] += sz
            cleanup_stats["ipcam_7d"]["count"] += 1

        largest.append(
            {
                "folder": folder,
                "name": name,
                "size": sz,
                "category": cat,
                "timestamp": ts,
            }
        )

    categories: list[dict] = []
    for key, _, _ in _SD_CATEGORY_META:
        b = buckets[key]
        b["percent"] = round((b["bytes"] / total_bytes) * 100.0, 1) if total_bytes > 0 else 0.0
        categories.append(b)

    largest.sort(key=lambda x: x["size"], reverse=True)
    return _attach_sd_capacity({
        "state": "online",
        "lan_ip": ip,
        "updated_at": core.now(),
        "total_used_bytes": total_bytes,
        "total_files": total_files,
        "categories": categories,
        "cleanup_candidates": cleanup_stats,
        "largest_files": largest[:8],
        "note": "P1S 局域网 FTPS 不返回物理卡标称总容量，默认按常见规格估算（可点击右侧容量标签手动指定您的实际 SD 卡容量）。",
        "print_authorized": False,
    })


def _scan_sd_all_files(ftps: _ImplicitFTPS) -> list[dict]:
    """Scan standard Bambu P1S SD card folders over an open FTPS connection."""
    collected: list[dict] = []
    base_folders = ["/", "/cache", "/model", "/timelapse", "/timelapse/thumbnail", "/logger", "/recorder"]
    for folder in base_folders:
        for e in _list_dir(ftps, folder):
            ts = _parse_timelapse_stamp(e["name"]) if folder == "/timelapse" else None
            collected.append({**e, "folder": folder, "timestamp": ts or e.get("timestamp")})

    # /ipcam may store files directly or inside date subfolders (1 level deep)
    ipcam_files, ipcam_dirs = _list_dir_with_subdirs(ftps, "/ipcam")
    for e in ipcam_files:
        collected.append({**e, "folder": "/ipcam"})
    for sub in ipcam_dirs[:40]:
        sub_path = f"/ipcam/{sub}"
        for e in _list_dir(ftps, sub_path):
            collected.append({**e, "folder": sub_path})
    return collected


def sd_storage_breakdown(force: bool = False) -> dict:
    """Return categorized P1S micro-SD card storage usage (cached 60s)."""
    cache_path = core.ROOT / "Runtime/history/sd-storage-latest.json"
    with core.lock("lan-sd-storage"):
        cached = core.read_json(cache_path, {})
        stamp = cached.get("updated_at")
        if not force and stamp and isinstance(cached.get("categories"), list):
            try:
                parsed = dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
                age = (dt.datetime.now(dt.timezone.utc) - parsed).total_seconds()
                if 0 <= age < SD_STORAGE_CACHE_TTL_SECONDS:
                    return _attach_sd_capacity(cached)
            except ValueError:
                pass

        ftps = None
        try:
            ftps, ip = _ftps_connect(timeout=12.0)
            all_files = _scan_sd_all_files(ftps)
        except Exception as exc:
            if isinstance(cached.get("categories"), list):
                return {**cached, "stale": True, "message": f"刷新 SD 卡空间失败（{exc}），显示上次缓存。"}
            return {
                "state": "unavailable",
                "stale": True,
                "updated_at": core.now(),
                "total_used_bytes": 0,
                "total_files": 0,
                "categories": [
                    {"key": k, "label": l, "color": c, "bytes": 0, "count": 0, "percent": 0.0}
                    for k, l, c in _SD_CATEGORY_META
                ],
                "cleanup_candidates": {
                    "models_30d": {"bytes": 0, "count": 0, "label": "30 天前切片缓存"},
                    "timelapse_30d": {"bytes": 0, "count": 0, "label": "30 天前延时摄影"},
                    "ipcam_7d": {"bytes": 0, "count": 0, "label": "7 天前监控录像"},
                },
                "largest_files": [],
                "message": f"暂时无法读取 P1S SD 卡占用：{exc}",
                "print_authorized": False,
            }
        finally:
            if ftps is not None:
                try:
                    ftps.close()
                except Exception:
                    pass

        result = _build_sd_breakdown_from_files(all_files, ip=ip)
        core.write_json(cache_path, result)
        return result


def quick_cleanup_sd(mode: str) -> dict:
    """Safely purge aged SD card files by category (`models_30d` | `timelapse_30d` | `ipcam_7d`)."""
    clean_mode = str(mode or "").strip()
    if clean_mode not in {"models_30d", "timelapse_30d", "ipcam_7d"}:
        raise core.WorkflowError("不支持的清理模式（仅支持 models_30d / timelapse_30d / ipcam_7d）")

    active_stem = None
    try:
        live = lan_printer.device_status(force=False)
        pr = live.get("printer") or {}
        gstate = str(pr.get("gcode_state") or pr.get("state") or "").upper()
        if live.get("state") == "online" and gstate in {"RUNNING", "PAUSE", "PREPARE"}:
            cur = str(pr.get("current_print") or "").strip()
            if cur:
                active_stem = _clean_print_name(cur)[0].lower()
    except Exception:
        pass

    now_utc = dt.datetime.now(dt.timezone.utc)
    deleted_count = 0
    failed_count = 0
    freed_bytes = 0

    with core.lock("lan-sd-storage"):
        ftps = None
        try:
            ftps, ip = _ftps_connect(timeout=25.0)
            all_files = _scan_sd_all_files(ftps)
            to_delete: list[dict] = []
            for f in all_files:
                folder = str(f.get("folder") or "/")
                name = str(f.get("name") or "")
                low = name.lower()
                age_days = _entry_age_days(f.get("timestamp"), now_utc)
                if age_days is None:
                    continue
                if clean_mode == "models_30d":
                    if folder == "/cache" and low.endswith((".3mf", ".gcode")) and age_days >= 30.0:
                        if active_stem and _clean_print_name(name)[0].lower() == active_stem:
                            continue
                        to_delete.append(f)
                elif clean_mode == "timelapse_30d":
                    if folder == "/timelapse" and low.endswith((".avi", ".mp4")) and age_days >= 30.0:
                        to_delete.append(f)
                elif clean_mode == "ipcam_7d":
                    if folder.startswith("/ipcam") and low.endswith((".mp4", ".avi", ".mkv")) and age_days >= 7.0:
                        to_delete.append(f)

            remaining_files = list(all_files)
            deleted_keys: set[tuple[str, str]] = set()
            for item in to_delete:
                folder = item["folder"]
                name = item["name"]
                remote = f"{folder.rstrip('/')}/{name}"
                try:
                    ftps.delete(remote)
                    deleted_count += 1
                    freed_bytes += int(item.get("size") or 0)
                    deleted_keys.add((folder, name))
                    if folder == "/timelapse":
                        stem = name.rsplit(".", 1)[0]
                        try:
                            ftps.delete(f"/timelapse/thumbnail/{stem}.jpg")
                            deleted_keys.add(("/timelapse/thumbnail", f"{stem}.jpg"))
                        except Exception:
                            pass
                except Exception:
                    failed_count += 1

            remaining_files = [
                f for f in remaining_files if (str(f.get("folder") or "/"), str(f.get("name") or "")) not in deleted_keys
            ]
            breakdown = _build_sd_breakdown_from_files(remaining_files, ip=ip, now_utc=now_utc)
            core.write_json(core.ROOT / "Runtime/history/sd-storage-latest.json", breakdown)
            (core.ROOT / "Runtime/history/lan-latest.json").unlink(missing_ok=True)
        finally:
            if ftps is not None:
                try:
                    ftps.close()
                except Exception:
                    pass

    return {
        "mode": clean_mode,
        "deleted_count": deleted_count,
        "failed_count": failed_count,
        "freed_bytes": freed_bytes,
        "breakdown": breakdown,
        "print_authorized": False,
    }


# ---------------------------------------------------------------------------
# Phase 4: Active Print Plate Object Inspection (Skip Objects Metadata)
# ---------------------------------------------------------------------------

def _skip_cache_dir() -> Path:
    return core.ROOT / "Runtime/cache/skip-objects"


def parse_3mf_plate_objects(archive_bytes_or_path: bytes | Path, *, plate_num: int = 1) -> dict:
    """Parse printable object list (identify_id, name, bbox) and optional plate preview PNG from a sliced .3mf."""
    objects: list[dict] = []
    bbox_by_id: dict[int, list[float]] = {}
    plate_png: bytes | None = None
    plate_size_mm = 256.0
    selected_plate = max(1, int(plate_num or 1))

    zf_source = io.BytesIO(archive_bytes_or_path) if isinstance(archive_bytes_or_path, (bytes, bytearray)) else archive_bytes_or_path
    with zipfile.ZipFile(zf_source, "r") as zf:
        names = set(zf.namelist())

        # 1. Parse Metadata/plate_{N}.json for 2D bounding boxes
        plate_json_candidates = [f"Metadata/plate_{selected_plate}.json", "Metadata/plate_1.json"]
        for cand in plate_json_candidates:
            if cand in names:
                try:
                    pdata = json.loads(zf.read(cand).decode("utf-8", errors="replace"))
                    if isinstance(pdata, dict):
                        for bo in pdata.get("bbox_objects") or []:
                            if not isinstance(bo, dict):
                                continue
                            oid = lan_printer._to_int(bo.get("id"))
                            bb = bo.get("bbox")
                            if oid is not None and isinstance(bb, list) and len(bb) == 4:
                                try:
                                    bbox_by_id[oid] = [round(float(v), 2) for v in bb]
                                except (TypeError, ValueError):
                                    pass
                except (ValueError, KeyError):
                    pass
                break

        # 2. Parse Metadata/slice_info.config for authoritative identify_id + object names
        if "Metadata/slice_info.config" in names:
            try:
                root = ET.fromstring(zf.read("Metadata/slice_info.config"))
                plates = root.findall(".//plate")
                chosen_plate = None
                for pl in plates:
                    for md in pl.findall("metadata"):
                        if md.get("key") == "index" and str(md.get("value") or "").strip() == str(selected_plate):
                            chosen_plate = pl
                            break
                    if chosen_plate is not None:
                        break
                if chosen_plate is None and plates:
                    chosen_plate = plates[0]
                if chosen_plate is not None:
                    seen_ids: set[int] = set()
                    for obj in chosen_plate.findall("object"):
                        oid = lan_printer._to_int(obj.get("identify_id"))
                        if oid is None or oid <= 0 or oid in seen_ids:
                            continue
                        seen_ids.add(oid)
                        name = (obj.get("name") or "").strip() or f"零件 #{oid}"
                        bb = bbox_by_id.get(oid)
                        norm_bbox = None
                        if bb:
                            # Bambu plate coordinates are [x_min, y_min, x_max, y_max] in mm on 256x256 bed
                            x1, y1, x2, y2 = bb
                            norm_bbox = {
                                "left": round(max(0.0, min(100.0, (x1 / plate_size_mm) * 100.0)), 2),
                                "top": round(max(0.0, min(100.0, (1.0 - y2 / plate_size_mm) * 100.0)), 2),
                                "width": round(max(2.0, min(100.0, ((x2 - x1) / plate_size_mm) * 100.0)), 2),
                                "height": round(max(2.0, min(100.0, ((y2 - y1) / plate_size_mm) * 100.0)), 2),
                            }
                        objects.append(
                            {
                                "id": oid,
                                "name": name,
                                "bbox_mm": bb,
                                "bbox_pct": norm_bbox,
                                "skipped_in_slice": str(obj.get("skipped") or "").lower() == "true",
                            }
                        )
            except ET.ParseError:
                pass

        # 3. Extract plate preview image
        for img_cand in (
            f"Metadata/plate_{selected_plate}.png",
            f"Metadata/top_{selected_plate}.png",
            "Metadata/plate_1.png",
            "Metadata/top_1.png",
            "Metadata/plate_1_small.png",
        ):
            if img_cand in names:
                plate_png = zf.read(img_cand)
                break

    return {
        "plate": selected_plate,
        "objects": objects,
        "has_plate_preview": plate_png is not None,
        "plate_png": plate_png,
    }


def _find_local_project_3mf(task_name: str) -> Path | None:
    stem = _clean_print_name(task_name)[0].lower()
    if not stem:
        return None
    proj_root = core.ROOT / "Project"
    if not proj_root.is_dir():
        return None
    for p in sorted(proj_root.glob("*/Print/*/slice/*.3mf"), key=lambda x: x.stat().st_mtime, reverse=True):
        if _clean_print_name(p.name)[0].lower() == stem:
            return p
    return None


def active_plate_preview_path() -> Path:
    path = _skip_cache_dir() / "plate-preview.png"
    if not path.is_file():
        raise core.WorkflowError("当前没有可用的打印盘预览图")
    return path


def active_plate_objects(*, force: bool = False) -> dict:
    """Inspect active print job objects for Skip Objects UI (merges live MQTT `s_obj` + sliced `.3mf` metadata)."""
    live = lan_printer.device_status(force=force)
    pr = live.get("printer") or {}
    gstate = str(pr.get("gcode_state") or "").upper()
    is_online = live.get("state") == "online"
    is_active = is_online and gstate in {"RUNNING", "PAUSE", "PREPARE"}
    skipped_ids = [int(x) for x in (pr.get("skipped_objects") or []) if isinstance(x, int) and x > 0]
    skipped_set = set(skipped_ids)
    task_name = str(pr.get("subtask_name") or pr.get("gcode_file") or pr.get("current_print") or "").strip()

    base = {
        "printer_online": is_online,
        "gcode_state": gstate or "IDLE",
        "is_active": is_active,
        "can_skip": is_active,
        "active_job_name": task_name or None,
        "progress": pr.get("progress"),
        "layer_num": pr.get("layer_num"),
        "total_layers": pr.get("total_layers"),
        "skipped_ids": sorted(skipped_set),
        "objects": [],
        "plate_preview_url": None,
        "source": "none",
        "message": "",
        "print_authorized": False,
    }

    if not is_online:
        base["message"] = "打印机当前离线，无法获取打印盘零件列表。"
        return base

    if not is_active:
        base["message"] = "当前未在打印中（空闲）。开始多件打印任务后，这里将自动解析盘面零件，支持局部翻车时精准跳过单个零件。"
        return base

    if not task_name:
        base["message"] = "打印任务进行中，但未上报文件名；你仍可直接输入切片 identify_id 手动跳过。"
        return base

    cdir = _skip_cache_dir()
    cdir.mkdir(parents=True, exist_ok=True)
    meta_path = cdir / "active-meta.json"
    preview_path = cdir / "plate-preview.png"
    _, plate_num = _clean_print_name(task_name)
    plate_num = plate_num or 1

    cached = core.read_json(meta_path, {})
    parsed_objects: list[dict] | None = None
    source_label = "cache"
    has_preview = preview_path.is_file()

    if not force and isinstance(cached, dict) and cached.get("task_name") == task_name and isinstance(cached.get("objects"), list):
        parsed_objects = cached["objects"]
        source_label = cached.get("source") or "cache"
        has_preview = bool(cached.get("has_plate_preview")) and preview_path.is_file()
    else:
        # 1. Try local project sliced .3mf first (instant)
        local_3mf = _find_local_project_3mf(task_name)
        if local_3mf is not None:
            try:
                parsed = parse_3mf_plate_objects(local_3mf, plate_num=plate_num)
                parsed_objects = parsed["objects"]
                if parsed.get("plate_png"):
                    preview_path.write_bytes(parsed["plate_png"])
                    has_preview = True
                else:
                    has_preview = False
                source_label = f"local:{local_3mf.name}"
            except Exception:
                parsed_objects = None

        # 2. Fallback: locate matching .3mf on P1S SD card (/cache then /) via FTPS
        if parsed_objects is None:
            target_stem = _clean_print_name(task_name)[0].lower()
            ftps = None
            tmp_path: Path | None = None
            try:
                ftps, _ = _ftps_connect(timeout=15.0)
                cand_folder, cand_file, cand_size = None, None, 0
                for fld in ("/cache", "/"):
                    for e in _list_dir(ftps, fld):
                        fn = e["name"]
                        if not fn.lower().endswith(".3mf"):
                            continue
                        if fn.lower() in {task_name.lower(), f"{task_name.lower()}.3mf"}:
                            cand_folder, cand_file, cand_size = fld, fn, int(e.get("size") or 0)
                            break
                        if _clean_print_name(fn)[0].lower() == target_stem:
                            cand_folder, cand_file, cand_size = fld, fn, int(e.get("size") or 0)
                    if cand_file:
                        break
                if cand_file and cand_size <= 80 * 1024 * 1024:
                    fd, tmp_name = tempfile.mkstemp(prefix="bambulab-skip-", suffix=".3mf")
                    tmp_path = Path(tmp_name)
                    with os.fdopen(fd, "wb") as fh:
                        _ftps_stream_file(ftps, f"{cand_folder.rstrip('/')}/{cand_file}", fh.write)
                    parsed = parse_3mf_plate_objects(tmp_path, plate_num=plate_num)
                    parsed_objects = parsed["objects"]
                    if parsed.get("plate_png"):
                        preview_path.write_bytes(parsed["plate_png"])
                        has_preview = True
                    else:
                        has_preview = False
                    source_label = f"sdcard:{cand_folder.rstrip('/')}/{cand_file}"
            except Exception:
                parsed_objects = []
            finally:
                if tmp_path is not None:
                    tmp_path.unlink(missing_ok=True)
                if ftps is not None:
                    try:
                        ftps.close()
                    except Exception:
                        pass

        core.write_json(
            meta_path,
            {
                "task_name": task_name,
                "source": source_label,
                "objects": parsed_objects or [],
                "has_plate_preview": has_preview,
                "cached_at": core.now(),
            },
        )

    merged_objects: list[dict] = []
    known_ids: set[int] = set()
    for obj in parsed_objects or []:
        oid = int(obj["id"])
        known_ids.add(oid)
        merged_objects.append(
            {
                **obj,
                "skipped": oid in skipped_set or bool(obj.get("skipped_in_slice")),
            }
        )
    # Include any live s_obj IDs not present in slice_info.config
    for oid in sorted(skipped_set):
        if oid not in known_ids:
            merged_objects.append(
                {
                    "id": oid,
                    "name": f"零件 #{oid}",
                    "bbox_mm": None,
                    "bbox_pct": None,
                    "skipped": True,
                }
            )

    base["objects"] = merged_objects
    base["source"] = source_label
    if has_preview:
        ts_bust = int(preview_path.stat().st_mtime) if preview_path.is_file() else 0
        base["plate_preview_url"] = f"/api/device/lan/skip-objects/plate-preview?v={ts_bust}"
    if merged_objects:
        if len(merged_objects) == 1:
            base["message"] = f"已识别当前打印盘共 1 个零件（{merged_objects[0]['name']}）。单件打印时跳过将等效于跳过整个模型。"
        else:
            base["message"] = f"已识别当前打印盘共 {len(merged_objects)} 个零件（已跳过 {len(skipped_set)} 个）。如局部出现炒面/翘边，可勾选对应零件跳过，其余零件继续完成。"
    else:
        base["message"] = "当前打印任务未解析到 .3mf 零件清单（可能为纯 .gcode 或大于 80MB），你仍可手动输入零件 identify_id 发送跳过指令。"
    return base
