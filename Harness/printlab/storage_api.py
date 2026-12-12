"""Device storage & resource manager API: inspect disk usage and batch-delete 3MF imports, AI projects, and caches."""
from __future__ import annotations

import datetime as dt
import os
import re
import shutil
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from . import core, model_editor
from .prepared_api import _session

router = APIRouter(prefix="/api/storage")

_CACHE_GROUPS = [
    ("evidence", "构建日志与诊断证据", "Runtime/evidence"),
    ("print_guard", "炒面监测抓拍记录", "Runtime/print_guard"),
    ("wechat_uploads", "微信上传参考图缓存", "Runtime/wechat_uploads"),
    ("slicer_cache", "切片临时缓存", "Library/Slicer"),
]


class DeleteItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    category: str = Field(min_length=1, max_length=32)
    id: str = Field(min_length=1, max_length=240)


class BatchDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[DeleteItem] = Field(min_length=1, max_length=200)


def _dir_size_and_files(path: Path) -> tuple[int, int]:
    if not path.exists():
        return 0, 0
    if path.is_file():
        try:
            return path.stat().st_size, 1
        except OSError:
            return 0, 0
    total = 0
    count = 0
    for root, _, files in os.walk(path):
        for fn in files:
            try:
                total += (Path(root) / fn).stat().st_size
                count += 1
            except OSError:
                continue
    return total, count


def _mtime_iso(path: Path) -> str:
    try:
        return dt.datetime.fromtimestamp(path.stat().st_mtime, tz=dt.timezone.utc).isoformat()
    except OSError:
        return ""


def build_storage_overview() -> dict:
    root = core.ROOT
    root.mkdir(parents=True, exist_ok=True)
    du = shutil.disk_usage(root)

    items: list[dict] = []
    editor_bytes = 0
    project_bytes = 0
    cache_bytes = 0

    # 1. AI 3D Editor Sessions (Library/ModelEditor/EDxxx)
    ed_root = root / model_editor.EDITOR_DIR_REL
    if ed_root.is_dir():
        for d in sorted(ed_root.iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True):
            if not d.is_dir() or not re.fullmatch(r"ED\d+", d.name):
                continue
            sz, fcnt = _dir_size_and_files(d)
            editor_bytes += sz
            meta = core.read_json(d / "session.json", {}) or {}
            cur_rev = meta.get("current_revision") or "v000"
            ver_count = len(meta.get("versions") or [])
            src_name = meta.get("source_filename") or ""
            preview_url = (
                f"/api/editor/sessions/{d.name}/files/{cur_rev}/preview.png"
                if (d / cur_rev / "preview.png").is_file()
                else ""
            )
            items.append(
                {
                    "key": f"editor_session:{d.name}",
                    "category": "editor_session",
                    "category_label": "3D 编辑导入模型",
                    "id": d.name,
                    "name": meta.get("name") or d.name,
                    "subtitle": f"{src_name} · {ver_count} 个版本 · {fcnt} 个文件".strip(" ·"),
                    "size_bytes": sz,
                    "file_count": fcnt,
                    "updated_at": meta.get("updated_at") or _mtime_iso(d),
                    "preview_url": preview_url,
                }
            )

    # 2. AI Studio Projects (Project/Pxxx)
    proj_root = root / "Project"
    if proj_root.is_dir():
        for d in sorted(proj_root.iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True):
            if not d.is_dir():
                continue
            pj = core.read_json(d / "project.json", None)
            if not isinstance(pj, dict) or not pj.get("id"):
                continue
            sz, fcnt = _dir_size_and_files(d)
            project_bytes += sz
            pid = pj["id"]
            cur_rev = pj.get("current_revision") or ""
            preview_url = ""
            if cur_rev and (d / "Preview" / cur_rev / "cover.png").is_file():
                preview_url = f"/api/projects/{pid}/files/Preview/{cur_rev}/cover.png"
            items.append(
                {
                    "key": f"project:{d.name}",
                    "category": "project",
                    "category_label": "AI 设计台项目",
                    "id": d.name,
                    "project_id": pid,
                    "name": f"{pid} · {pj.get('name') or d.name}",
                    "subtitle": f"当前版本 {cur_rev or '无'} · 含概念图/模型/预览共 {fcnt} 个文件",
                    "size_bytes": sz,
                    "file_count": fcnt,
                    "updated_at": pj.get("updated_at") or _mtime_iso(d),
                    "preview_url": preview_url,
                }
            )

    # 3. Runtime & Slicer Caches
    for grp_id, grp_label, rel in _CACHE_GROUPS:
        gpath = root / rel
        if not gpath.is_dir():
            continue
        for entry in sorted(gpath.iterdir(), key=lambda p: p.stat().st_mtime if p.exists() else 0, reverse=True):
            sz, fcnt = _dir_size_and_files(entry)
            if sz <= 0 and fcnt == 0:
                continue
            cache_bytes += sz
            rel_id = f"{grp_id}/{entry.name}"
            items.append(
                {
                    "key": f"cache_file:{rel_id}",
                    "category": "cache_file",
                    "category_label": grp_label,
                    "id": rel_id,
                    "name": entry.name,
                    "subtitle": f"{grp_label} · {fcnt} 个文件",
                    "size_bytes": sz,
                    "file_count": fcnt,
                    "updated_at": _mtime_iso(entry),
                    "preview_url": "",
                }
            )

    items.sort(key=lambda x: x["size_bytes"], reverse=True)
    app_total = editor_bytes + project_bytes + cache_bytes
    return {
        "disk": {
            "total_bytes": du.total,
            "used_bytes": du.used,
            "free_bytes": du.free,
            "used_percent": round(du.used / max(1, du.total) * 100.0, 1),
        },
        "summary": {
            "app_total_bytes": app_total,
            "editor_bytes": editor_bytes,
            "project_bytes": project_bytes,
            "cache_bytes": cache_bytes,
            "item_count": len(items),
        },
        "items": items,
        "print_authorized": False,
    }


@router.get("/overview")
def storage_overview():
    return build_storage_overview()


@router.post("/delete")
def batch_delete_storage(body: BatchDeleteRequest, request: Request):
    _session(request, write=True)
    root = core.ROOT
    cache_map = {gid: rel for gid, _, rel in _CACHE_GROUPS}
    deleted = 0
    freed_bytes = 0
    errors: list[str] = []

    for it in body.items:
        cat = it.category.strip()
        ident = it.id.strip()
        try:
            if cat == "editor_session":
                if not re.fullmatch(r"ED\d+", ident):
                    raise core.WorkflowError(f"无效的编辑会话 ID：{ident}")
                target = core.safe_path(root / model_editor.EDITOR_DIR_REL, ident, require_file=False)
                if target.is_dir():
                    sz, _ = _dir_size_and_files(target)
                    shutil.rmtree(target)
                    freed_bytes += sz
                    deleted += 1
            elif cat == "project":
                if "/" in ident or "\\" in ident or ".." in ident:
                    raise core.WorkflowError(f"无效的项目目录：{ident}")
                target = core.safe_path(root / "Project", ident, require_file=False)
                if target.is_dir() and (target / "project.json").is_file():
                    sz, _ = _dir_size_and_files(target)
                    shutil.rmtree(target)
                    freed_bytes += sz
                    deleted += 1
            elif cat == "cache_file":
                if "/" not in ident:
                    raise core.WorkflowError(f"无效的缓存路径：{ident}")
                gid, leaf = ident.split("/", 1)
                base_rel = cache_map.get(gid)
                if not base_rel or "/" in leaf or "\\" in leaf or ".." in leaf:
                    raise core.WorkflowError(f"不允许删除该路径：{ident}")
                target = core.safe_path(root / base_rel, leaf, require_file=False)
                if target.exists():
                    sz, _ = _dir_size_and_files(target)
                    if target.is_dir():
                        shutil.rmtree(target)
                    else:
                        target.unlink()
                    freed_bytes += sz
                    deleted += 1
            else:
                errors.append(f"未知分类：{cat}")
        except Exception as exc:
            errors.append(f"{ident}: {exc}")

    return {
        "deleted_count": deleted,
        "freed_bytes": freed_bytes,
        "errors": errors,
        "overview": build_storage_overview(),
        "print_authorized": False,
    }


@router.post("/purge-cache")
def purge_cache(request: Request):
    _session(request, write=True)
    root = core.ROOT
    deleted = 0
    freed_bytes = 0
    for _, _, rel in _CACHE_GROUPS:
        gpath = root / rel
        if not gpath.is_dir():
            continue
        for entry in list(gpath.iterdir()):
            try:
                sz, _ = _dir_size_and_files(entry)
                if entry.is_dir():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
                freed_bytes += sz
                deleted += 1
            except OSError:
                continue
    return {
        "deleted_count": deleted,
        "freed_bytes": freed_bytes,
        "overview": build_storage_overview(),
        "print_authorized": False,
    }
