#!/usr/bin/env python3
"""Two-way auto-sync between local macOS Bambu Studio user filament presets
and PrintLab Studio on OpenWrt (http://192.168.10.1:8018).

Uses Apple-signed `/usr/bin/curl` so macOS Sequoia launchd agents keep native
Local Network permission without prompting.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

DEFAULT_STUDIO_URL = os.environ.get("PRINTLAB_SYNC_URL", "http://192.168.10.1:8018").rstrip("/")
DEFAULT_BAMBU_DIR = Path.home() / "Library/Application Support/BambuStudio/user"
DEFAULT_STATE_FILE = Path(__file__).resolve().parents[1] / "Runtime/private/filament-sync-state.json"

BASE_SETTING_ID_MAP = {
    "PLA": "GFSL99",
    "PETG": "GFSG99",
    "ABS": "GFSB99",
    "ASA": "GFSB98",
    "TPU": "GFSU99",
}


def _curl_bin() -> str:
    return "/usr/bin/curl" if Path("/usr/bin/curl").is_file() else "curl"


def _find_user_filament_dir(bambu_user_dir: Path) -> tuple[str, Path] | tuple[None, None]:
    if not bambu_user_dir.is_dir():
        return None, None
    for user_dir in sorted(bambu_user_dir.iterdir()):
        if not user_dir.is_dir() or user_dir.name.startswith("."):
            continue
        fdir = user_dir / "filament"
        if fdir.is_dir():
            return user_dir.name, fdir
    return None, None


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def collect_local_filaments(fdir: Path) -> dict[str, dict]:
    if not fdir or not fdir.is_dir():
        return {}
    out: dict[str, dict] = {}
    for p in sorted(fdir.rglob("*.json")):
        if p.name.startswith(".") or not p.is_file() or p.is_symlink():
            continue
        rel = p.relative_to(fdir).as_posix()
        try:
            raw_text = p.read_text(encoding="utf-8")
            parsed = json.loads(raw_text)
        except Exception:
            continue
        if not isinstance(parsed, dict):
            continue
        if not (parsed.get("name") or parsed.get("filament_id") or parsed.get("inherits")):
            continue
        st = p.stat()
        out[rel] = {
            "filename": rel,
            "path": p,
            "content": parsed,
            "sha256": _sha256_file(p),
            "mtime_ms": int(st.st_mtime * 1000),
        }
    return out


def _write_bambu_info(json_path: Path, user_id: str, raw: dict, mtime_s: int, existed: bool) -> None:
    info_path = json_path.with_suffix(".info")
    existing_setting_id = ""
    if info_path.is_file():
        for ln in info_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if ln.startswith("setting_id"):
                existing_setting_id = ln.split("=", 1)[-1].strip()
    if not existing_setting_id:
        digest = hashlib.sha1((raw.get("name") or json_path.stem).encode("utf-8")).hexdigest()[:14]
        existing_setting_id = f"PFUS{digest}"
    ftype = raw.get("filament_type")
    mat = (ftype[0] if isinstance(ftype, list) and ftype else str(ftype or "PLA")).upper()
    base_id = BASE_SETTING_ID_MAP.get(mat, "GFSL99")
    sync_info = "update" if existed else "create"
    info_text = (
        f"sync_info = {sync_info}\n"
        f"user_id = {user_id}\n"
        f"setting_id = {existing_setting_id}\n"
        f"base_id = {base_id}\n"
        f"updated_time = {int(mtime_s)}\n"
    )
    info_path.write_text(info_text, encoding="utf-8")


def fetch_server_catalog(studio_url: str, timeout: int = 15) -> dict:
    proc = subprocess.run(
        [_curl_bin(), "-fsS", "--max-time", str(timeout), f"{studio_url}/api/workflow/slicer/filaments?include_raw=1"],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"curl GET catalog failed ({proc.returncode})")
    return json.loads(proc.stdout)


def push_to_studio(studio_url: str, items: list[dict], *, timeout: int = 20) -> dict:
    curl = _curl_bin()
    with tempfile.TemporaryDirectory(prefix="printlab-sync-") as td:
        cookie_jar = Path(td) / "cookies.txt"
        payload_file = Path(td) / "payload.json"

        s_proc = subprocess.run(
            [curl, "-fsS", "--max-time", str(timeout), "-c", str(cookie_jar), f"{studio_url}/api/prepared/session"],
            capture_output=True,
            text=True,
        )
        if s_proc.returncode != 0:
            raise RuntimeError(s_proc.stderr.strip() or f"curl session failed ({s_proc.returncode})")
        csrf = (json.loads(s_proc.stdout) or {}).get("csrf_token") or ""
        if not csrf:
            raise RuntimeError("Missing csrf_token")

        payload_file.write_text(
            json.dumps({"files": items, "replace_missing": False}, ensure_ascii=False),
            encoding="utf-8",
        )
        p_proc = subprocess.run(
            [
                curl,
                "-fsS",
                "--max-time",
                str(timeout),
                "-b",
                str(cookie_jar),
                "-H",
                "Content-Type: application/json",
                "-H",
                f"Origin: {studio_url}",
                "-H",
                f"X-PrintLab-CSRF: {csrf}",
                "--data-binary",
                f"@{payload_file}",
                f"{studio_url}/api/workflow/slicer/filaments/sync",
            ],
            capture_output=True,
            text=True,
        )
        if p_proc.returncode != 0:
            raise RuntimeError(p_proc.stderr.strip() or f"curl sync failed ({p_proc.returncode})")
        return json.loads(p_proc.stdout)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=DEFAULT_STUDIO_URL, help="PrintLab Studio base URL")
    parser.add_argument("--bambu-dir", type=Path, default=DEFAULT_BAMBU_DIR, help="Bambu Studio user directory")
    parser.add_argument("--state-file", type=Path, default=DEFAULT_STATE_FILE, help="Local sync state file")
    parser.add_argument("--force", action="store_true", help="Force push local files")
    args = parser.parse_args()

    studio_url = args.url.rstrip("/")
    user_id, fdir = _find_user_filament_dir(args.bambu_dir)
    if not user_id or not fdir:
        print("No local Bambu Studio user filament directory found; skipping.")
        return 0

    try:
        catalog = fetch_server_catalog(studio_url)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"Two-way sync deferred (server unreachable): {exc}", file=sys.stderr)
        return 1

    server_presets = catalog.get("custom_presets") or []
    tombstones = catalog.get("tombstones") or {}
    server_map = {p["rel_path"]: p for p in server_presets if p.get("rel_path") and isinstance(p.get("raw"), dict)}
    local_map = collect_local_filaments(fdir)

    pulled = 0
    deleted_local = 0

    # 1. Pull newer/missing profiles from OpenWrt Web Studio -> Mac Bambu Studio
    for rel, sp in server_map.items():
        local = local_map.get(rel)
        server_mtime_ms = int(sp.get("mtime_ms") or 0)
        needs_pull = local is None or (
            sp.get("sha256") != local["sha256"] and server_mtime_ms > local["mtime_ms"] + 2000
        )
        if needs_pull:
            target = (fdir / rel).resolve()
            if not target.is_relative_to(fdir.resolve()):
                continue
            existed = target.is_file()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(sp["raw"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            ts = (server_mtime_ms / 1000.0) if server_mtime_ms > 0 else time.time()
            os.utime(target, (ts, ts))
            _write_bambu_info(target, user_id, sp["raw"], int(ts), existed)
            pulled += 1

    # 2. Apply web deletions locally (unless user recreated a newer file locally >2s after deletion)
    for rel, del_ms in tombstones.items():
        local = local_map.get(rel)
        if local and local["mtime_ms"] <= int(del_ms) + 500:
            local["path"].unlink(missing_ok=True)
            local["path"].with_suffix(".info").unlink(missing_ok=True)
            deleted_local += 1

    # Re-scan after pull/delete so we never bounce pulled files back up
    if pulled or deleted_local:
        local_map = collect_local_filaments(fdir)

    # 3. Push newer/missing local Bambu Studio profiles -> OpenWrt Web Studio
    to_push = []
    for rel, loc in local_map.items():
        tomb_ms = int(tombstones.get(rel) or 0)
        if tomb_ms and loc["mtime_ms"] <= tomb_ms + 1500:
            continue
        sp = server_map.get(rel)
        if args.force or sp is None or (loc["sha256"] != sp.get("sha256") and loc["mtime_ms"] > int(sp.get("mtime_ms") or 0) + 2000):
            to_push.append({"filename": rel, "content": loc["content"], "mtime_ms": loc["mtime_ms"]})

    pushed = 0
    enriched = 0
    if to_push:
        try:
            res = push_to_studio(studio_url, to_push)
            pushed = int(res.get("synced_count") or 0)
            enriched = int(res.get("enriched_spools") or 0)
        except (OSError, RuntimeError, ValueError) as exc:
            print(f"Push deferred: {exc}", file=sys.stderr)
            return 1

    args.state_file.parent.mkdir(parents=True, exist_ok=True)
    args.state_file.write_text(
        json.dumps(
            {
                "url": studio_url,
                "pulled": pulled,
                "deleted_local": deleted_local,
                "pushed": pushed,
                "enriched_spools": enriched,
                "local_count": len(local_map),
                "server_count": len(server_map),
                "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    if pulled or pushed or deleted_local:
        print(
            f"Two-way sync complete: pulled={pulled}, deleted_local={deleted_local}, "
            f"pushed={pushed}, enriched_spools={enriched}."
        )
    else:
        print(f"Two-way sync up to date ({len(local_map)} profiles in sync).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
