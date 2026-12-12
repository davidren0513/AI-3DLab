#!/bin/sh
set -eu

ROOT="${PRINTLAB_ROOT:-/app}"
export PRINTLAB_ROOT="$ROOT"
export PYTHONPATH="$ROOT/Harness${PYTHONPATH:+:$PYTHONPATH}"

mkdir -p "$ROOT/Project" "$ROOT/Runtime/private" "$ROOT/Runtime/logs" "$ROOT/Context" "$ROOT/Library"
chmod 700 "$ROOT/Runtime/private"

# Seed shipped reference docs into mounted volumes without overwriting user files.
if [ -d /opt/printlab-seed/Context ]; then
  cp -rn /opt/printlab-seed/Context/. "$ROOT/Context/" 2>/dev/null || true
fi
if [ -d /opt/printlab-seed/Library ]; then
  cp -rn /opt/printlab-seed/Library/. "$ROOT/Library/" 2>/dev/null || true
fi
mkdir -p "$ROOT/Library/References"
if [ ! -f "$ROOT/Library/References/favorites.json" ]; then
  printf '{"schema_version": 1, "items": []}\n' > "$ROOT/Library/References/favorites.json"
fi

# Idempotently initialize any missing workspace files.
python "$ROOT/scripts/init_workspace.py"

# Sync container tool paths and optional LAN/Bambuddy URLs into Runtime/config.json.
python - <<'PY'
import json
import os
import shutil
import sys
from pathlib import Path

root = Path(os.environ.get("PRINTLAB_ROOT", "/app"))
cfg_path = root / "Runtime/config.json"
cfg = json.loads(cfg_path.read_text(encoding="utf-8")) if cfg_path.is_file() else {}
cfg["cad_python"] = sys.executable
blender = shutil.which("printlab-blender") or shutil.which("blender")
if blender:
    cfg["blender_path"] = blender
elif cfg.get("blender_path") and not Path(cfg["blender_path"]).is_file():
    cfg["blender_path"] = None

slicer = shutil.which("printlab-slicer")
if not slicer and Path("/opt/bambu-studio/AppRun").is_file():
    slicer = "/opt/bambu-studio/AppRun"
if slicer:
    cfg["slicer_path"] = slicer
    profiles_dir = Path("/opt/bambu-studio/resources/profiles")
    if profiles_dir.is_dir():
        cfg["slicer_profiles_path"] = str(profiles_dir)
elif cfg.get("slicer_path") and not Path(cfg["slicer_path"]).is_file():
    cfg["slicer_path"] = None

if os.environ.get("PRINTLAB_BAMBUDDY_URL"):
    cfg["bambuddy_url"] = os.environ["PRINTLAB_BAMBUDDY_URL"].strip()
if os.environ.get("PRINTLAB_STUDIO_URL"):
    cfg["studio_url"] = os.environ["PRINTLAB_STUDIO_URL"].strip()

cfg_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
PY

HOST="${PRINTLAB_STUDIO_HOST:-0.0.0.0}"
PORT="${PRINTLAB_STUDIO_PORT:-8018}"

exec python "$ROOT/Harness/serve.py" studio --host "$HOST" --port "$PORT"
