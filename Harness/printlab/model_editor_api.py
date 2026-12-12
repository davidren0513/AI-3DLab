"""Phase 3: Same-origin API endpoints for importing existing 3MF/STL models & AI 3D Live Editing."""
from __future__ import annotations

import asyncio
import base64
from pathlib import Path
import tempfile
from urllib.parse import quote, unquote

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from . import core, model_editor
from .prepared_api import _session

router = APIRouter(prefix="/api/editor")


class ImportUploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=240)
    data_base64: str = Field(min_length=16, max_length=65_000_000)
    name: str = Field(default="", max_length=120)
    job_id: str | None = Field(default=None, max_length=64)


class ImportProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    project_id: str = Field(min_length=1, max_length=32)
    revision: str | None = Field(default=None, max_length=16)
    job_id: str | None = Field(default=None, max_length=64)


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notes: str = Field(default="", max_length=2000)


class AIEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1, max_length=4000)
    job_id: str | None = Field(default=None, max_length=64)


class ManualOpsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    operations: list[dict] = Field(min_length=1, max_length=10)
    explanation: str = Field(default="", max_length=400)
    job_id: str | None = Field(default=None, max_length=64)


class CheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str = Field(min_length=4, max_length=16)


class SplitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(default="", max_length=2000)
    target_parts: int | None = Field(default=None, ge=2, le=8)
    planes: list[dict] | None = Field(default=None, max_length=5)
    connector_type: str = Field(default="snap_peg", max_length=32)
    clearance_mm: float = Field(default=0.25, ge=0.1, le=0.8)
    pin_diameter_mm: float = Field(default=5.0, ge=2.0, le=14.0)
    pin_depth_mm: float = Field(default=5.0, ge=2.0, le=16.0)
    job_id: str | None = Field(default=None, max_length=64)


def _err(exc: core.WorkflowError) -> HTTPException:
    msg = str(exc)
    return HTTPException(404 if "未找到" in msg else 400, msg)


@router.get("/ams-palette")
def get_ams_palette():
    return {**model_editor.get_ams_palette(), "print_authorized": False}


@router.get("/progress/{job_id}")
def get_job_progress(job_id: str):
    return model_editor.get_progress(job_id)


@router.get("/sessions")
def list_sessions():
    return {
        "sessions": model_editor.list_sessions(),
        "ams_palette": model_editor.get_ams_palette(),
        "print_authorized": False,
    }


@router.get("/sessions/{session_id}")
def get_session(session_id: str):
    try:
        return {"session": model_editor.get_session(session_id), "print_authorized": False}
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/import/upload-binary")
async def import_upload_binary(
    request: Request,
    filename: str = Query(default="imported.3mf", min_length=1, max_length=240),
    name: str = Query(default="", max_length=120),
    job_id: str | None = Query(default=None, max_length=64),
):
    """Streaming disk-backed binary upload (up to 150MB, zero RAM buffering, real XHR upload.onprogress)."""
    _session(request, write=True)
    clean_fname = unquote(filename).strip() or "imported.3mf"
    clean_name = unquote(name).strip()
    ext = Path(clean_fname).suffix.lower() or ".3mf"

    tmp_path: Path | None = None
    total_written = 0
    try:
        with tempfile.NamedTemporaryFile(prefix="printlab-upload-", suffix=ext, delete=False) as tf:
            tmp_path = Path(tf.name)
            async for chunk in request.stream():
                if not chunk:
                    continue
                total_written += len(chunk)
                if total_written > model_editor.MAX_IMPORT_BYTES:
                    raise HTTPException(
                        413,
                        f"文件大小超过限制（最大支持 {model_editor.MAX_IMPORT_BYTES // (1024 * 1024)} MB）",
                    )
                tf.write(chunk)
        if total_written <= 0:
            raise HTTPException(400, "上传文件为空")

        sess = await asyncio.to_thread(
            model_editor.import_model_file,
            filename=clean_fname,
            source_path=tmp_path,
            name=clean_name,
            job_id=job_id,
        )
        return {"session": sess, "sessions": model_editor.list_sessions(), "print_authorized": False}
    except core.WorkflowError as exc:
        raise _err(exc) from exc
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)


@router.post("/import/upload")
async def import_upload(body: ImportUploadRequest, request: Request):
    _session(request, write=True)
    raw_b64 = body.data_base64.strip()
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    try:
        raw_bytes = base64.b64decode(raw_b64, validate=True)
    except Exception as exc:
        raise HTTPException(400, "上传文件编码无效") from exc
    try:
        sess = await asyncio.to_thread(
            model_editor.import_model_bytes,
            filename=body.filename,
            raw_bytes=raw_bytes,
            name=body.name,
            job_id=body.job_id,
        )
        return {"session": sess, "sessions": model_editor.list_sessions(), "print_authorized": False}
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/import/project")
async def import_project(body: ImportProjectRequest, request: Request):
    _session(request, write=True)
    try:
        sess = await asyncio.to_thread(
            model_editor.import_from_project,
            body.project_id,
            body.revision,
            job_id=body.job_id,
        )
        return {"session": sess, "sessions": model_editor.list_sessions(), "print_authorized": False}
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/sessions/{session_id}/analyze")
async def analyze(session_id: str, body: AnalyzeRequest, request: Request):
    _session(request, write=True)
    try:
        sess = await asyncio.to_thread(model_editor.analyze_session, session_id, notes=body.notes)
        return {"session": sess, "print_authorized": False}
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/sessions/{session_id}/ai-edit")
async def ai_edit(session_id: str, body: AIEditRequest, request: Request):
    _session(request, write=True)
    try:
        sess = await asyncio.to_thread(
            model_editor.ai_edit_session,
            session_id,
            prompt=body.prompt,
            job_id=body.job_id,
        )
        return {"session": sess, "sessions": model_editor.list_sessions(), "print_authorized": False}
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/sessions/{session_id}/ops")
async def apply_ops(session_id: str, body: ManualOpsRequest, request: Request):
    _session(request, write=True)
    try:
        sess = await asyncio.to_thread(
            model_editor.apply_operations,
            session_id,
            operations=body.operations,
            explanation=body.explanation,
            job_id=body.job_id,
        )
        return {"session": sess, "sessions": model_editor.list_sessions(), "print_authorized": False}
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/sessions/{session_id}/split")
async def split_model(session_id: str, body: SplitRequest, request: Request):
    _session(request, write=True)
    try:
        sess = await asyncio.to_thread(
            model_editor.split_session,
            session_id,
            prompt=body.prompt,
            target_parts=body.target_parts,
            planes=body.planes,
            connector_type=body.connector_type,
            clearance_mm=body.clearance_mm,
            pin_diameter_mm=body.pin_diameter_mm,
            pin_depth_mm=body.pin_depth_mm,
            job_id=body.job_id,
        )
        return {"session": sess, "sessions": model_editor.list_sessions(), "print_authorized": False}
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/sessions/{session_id}/unsplit")
def unsplit_model(session_id: str, request: Request):
    _session(request, write=True)
    try:
        sess = model_editor.unsplit_session(session_id)
        return {"session": sess, "sessions": model_editor.list_sessions(), "print_authorized": False}
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/sessions/{session_id}/checkout")
def checkout(session_id: str, body: CheckoutRequest, request: Request):
    _session(request, write=True)
    try:
        sess = model_editor.checkout_revision(session_id, body.revision)
        return {"session": sess, "print_authorized": False}
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str, request: Request):
    _session(request, write=True)
    try:
        return model_editor.delete_session(session_id)
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.get("/sessions/{session_id}/files/{revision}/{filename:path}")
def get_version_file(session_id: str, revision: str, filename: str):
    try:
        fp = model_editor.resolve_version_file(session_id, revision, filename)
    except core.WorkflowError as exc:
        raise _err(exc) from exc
    media_map = {
        ".glb": "model/gltf-binary",
        ".png": "image/png",
        ".stl": "model/stl",
        ".3mf": "model/3mf",
        ".zip": "application/zip",
    }
    media = media_map.get(fp.suffix.lower(), "application/octet-stream")
    if fp.suffix.lower() in {".glb", ".png"}:
        return FileResponse(fp, media_type=media)
    clean_leaf = Path(filename).name
    dl_name = f"{session_id}-{revision}-{clean_leaf}"
    return FileResponse(
        fp,
        media_type=media,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(dl_name)}"},
    )
