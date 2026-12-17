"""Same-origin direct LAN printer configuration & read-only telemetry endpoints."""
from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from . import core, lan_camera, lan_history, lan_printer, print_guard
from .prepared_api import _session

router = APIRouter(prefix="/api/device/lan")


class LanConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool = True
    ip: str | None = Field(default=None, max_length=64)
    port: int | None = Field(default=None, ge=1, le=65535)
    serial: str | None = Field(default=None, max_length=64)
    access_code: str | None = Field(default=None, max_length=64)
    clear_access_code: StrictBool = False
    model: str | None = Field(default=None, max_length=120)
    name: str | None = Field(default=None, max_length=120)
    bambuddy_url: str | None = Field(default=None, max_length=256)


@router.get("")
def get_lan_config():
    return lan_printer.public_config()


@router.put("")
def update_lan_config(body: LanConfigUpdate, request: Request):
    _session(request, write=True)
    try:
        return lan_printer.save_config(**body.model_dump())
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/test")
async def test_lan_connection(request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(lan_printer.test_connection)
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/camera/snapshot")
async def get_camera_snapshot():
    try:
        jpg = await asyncio.to_thread(lan_camera.capture_snapshot)
    except core.WorkflowError as exc:
        raise HTTPException(503, str(exc)) from exc
    return Response(
        content=jpg,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store, max-age=0"},
    )


class PrintGuardConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool | None = None
    vision_model: str | None = Field(default=None, max_length=160)
    interval_seconds: int | None = Field(default=None, ge=30, le=3600)
    consecutive_threshold: int | None = Field(default=None, ge=1, le=5)
    min_confidence: float | None = Field(default=None, ge=0.4, le=0.98)
    auto_pause_p1s: StrictBool | None = None
    alert_cooldown_seconds: int | None = Field(default=None, ge=60, le=7200)
    astrbot_enabled: StrictBool | None = None
    astrbot_url: str | None = Field(default=None, max_length=256)
    astrbot_api_key: str | None = Field(default=None, max_length=256)
    clear_astrbot_api_key: StrictBool = False
    astrbot_umo: str | None = Field(default=None, max_length=256)
    astrbot_attach_image: StrictBool | None = None


@router.get("/camera/stream")
def get_camera_stream():
    try:
        lan_camera._camera_credentials()
    except core.WorkflowError as exc:
        raise HTTPException(503, str(exc)) from exc
    return StreamingResponse(
        lan_camera.iter_mjpeg_chunks(),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store, max-age=0", "X-Accel-Buffering": "no"},
    )


@router.get("/guard")
def get_print_guard():
    return print_guard.status_overview()


@router.put("/guard/config")
def update_print_guard_config(body: PrintGuardConfigUpdate, request: Request):
    _session(request, write=True)
    try:
        return print_guard.save_config(**body.model_dump())
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/guard/check-now")
async def check_print_guard_now(request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(print_guard.run_check, manual=True)
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/guard/test-astrbot")
async def test_print_guard_astrbot(request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(print_guard.send_test_astrbot_push)
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/guard/evidence/{filename}")
def get_guard_evidence(filename: str):
    try:
        path = print_guard.evidence_file(filename)
    except core.WorkflowError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path, media_type="image/jpeg")


@router.get("/history/thumb")
async def get_lan_history_thumb(
    file: str = Query(min_length=3, max_length=260),
    folder: str = Query(default="/cache", max_length=32),
    size: int = Query(default=0, ge=0),
):
    try:
        path = await asyncio.to_thread(lan_history.get_sd_3mf_thumbnail, folder, file, size)
    except core.WorkflowError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/history/timelapse-thumb")
async def get_lan_timelapse_thumb(file: str = Query(min_length=3, max_length=260)):
    try:
        path = await asyncio.to_thread(lan_history.get_timelapse_thumbnail, file)
    except core.WorkflowError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/history/timelapse-stream")
def stream_lan_timelapse(
    file: str = Query(min_length=3, max_length=260),
    fps: float = Query(default=20.0, ge=1.0, le=60.0),
    loop: bool = Query(default=True),
):
    try:
        lan_history.validate_sd_download("/timelapse", file)
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc
    return StreamingResponse(
        lan_history.stream_timelapse_mjpeg(file, fps=fps, loop=loop),
        media_type="multipart/x-mixed-replace; boundary=frame",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.api_route("/history/file/{filename}", methods=["GET", "HEAD"])
async def download_lan_history_file(
    filename: str,
    request: Request,
    background: BackgroundTasks,
    folder: str = Query(default="/cache", max_length=32),
):
    try:
        clean_name = lan_history.validate_sd_download(folder, filename)
    except core.WorkflowError as exc:
        raise HTTPException(404, str(exc)) from exc
    media = "model/3mf" if clean_name.lower().endswith(".3mf") else "application/octet-stream"
    if request.method == "HEAD":
        return Response(status_code=200, headers={"Content-Type": media})
    try:
        tmp_path, clean_name = await asyncio.to_thread(lan_history.download_sd_file_to_temp, folder, filename)
    except core.WorkflowError as exc:
        raise HTTPException(404, str(exc)) from exc
    background.add_task(tmp_path.unlink, missing_ok=True)
    return FileResponse(tmp_path, media_type=media, filename=clean_name)


class HistoryDeleteItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    folder: str = Field(default="/cache", max_length=32)
    filename: str = Field(min_length=1, max_length=260)
    size: int = Field(default=0, ge=0)
    sibling_gcodes: list[str] = Field(default_factory=list, max_length=16)
    thumb_filename: str | None = Field(default=None, max_length=260)


class HistoryDeleteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[HistoryDeleteItem] = Field(min_length=1, max_length=200)


@router.post("/history/delete")
async def delete_lan_history_items(body: HistoryDeleteRequest, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(
            lan_history.delete_sd_items, [i.model_dump() for i in body.items]
        )
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


class LightControlBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    on: StrictBool


class SpeedControlBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    level: int = Field(ge=1, le=4)


class FanControlBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fan: Literal["part", "aux", "chamber"]
    percent: int = Field(ge=0, le=100)


class JobControlBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["pause", "resume", "stop"]


@router.post("/control/light")
async def control_lan_light(body: LightControlBody, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(lan_printer.set_chamber_light, body.on)
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/control/speed")
async def control_lan_speed(body: SpeedControlBody, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(lan_printer.set_print_speed, body.level)
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/control/fan")
async def control_lan_fan(body: FanControlBody, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(lan_printer.set_fan_speed, body.fan, body.percent)
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/control/job")
async def control_lan_job(body: JobControlBody, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(lan_printer.control_active_job, body.action)
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


# ---------------------------------------------------------------------------
# Phase 4: SD Card Storage Breakdown & Quick Cleanup + Skip Objects
# ---------------------------------------------------------------------------

class SdCleanupBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["models_30d", "timelapse_30d", "ipcam_7d"]


class SdCapacityBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    capacity_gb: float | None = Field(default=None, ge=4, le=2048)


class SkipObjectsBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    object_ids: list[int] = Field(min_length=1, max_length=64)
    confirmed: StrictBool


@router.get("/sd-storage")
async def get_lan_sd_storage(force: bool = False):
    return await asyncio.to_thread(lan_history.sd_storage_breakdown, force)


@router.put("/sd-storage/capacity")
async def set_lan_sd_capacity(body: SdCapacityBody, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(lan_history.set_sd_capacity_gb, body.capacity_gb)
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/sd-storage/cleanup")
async def cleanup_lan_sd_storage(body: SdCleanupBody, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(lan_history.quick_cleanup_sd, body.mode)
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/skip-objects")
async def get_lan_skip_objects(force: bool = False):
    return await asyncio.to_thread(lan_history.active_plate_objects, force=force)


@router.get("/skip-objects/plate-preview")
def get_lan_skip_plate_preview():
    try:
        path = lan_history.active_plate_preview_path()
    except core.WorkflowError as exc:
        raise HTTPException(404, str(exc)) from exc
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.post("/skip-objects")
async def post_lan_skip_objects(body: SkipObjectsBody, request: Request):
    _session(request, write=True)
    if not body.confirmed:
        raise HTTPException(400, "跳过零件不可撤销，请勾选确认后再执行")
    try:
        return await asyncio.to_thread(lan_printer.skip_objects, body.object_ids)
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc
