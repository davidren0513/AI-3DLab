"""Same-origin project web slicing, 3D G-code preview, custom filament CRUD,
confirmed LAN print & physical review endpoints."""
from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from . import core, print_workflow, web_slicer
from .prepared_api import _session

router = APIRouter(prefix="/api/workflow")


class WebSliceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str | None = Field(default=None, max_length=16)
    machine_preset: str | None = Field(default=None, max_length=120)
    process_preset: str | None = Field(default=None, max_length=120)
    filament_preset: str | None = Field(default=None, max_length=120)
    bed_type: str = Field(default="Textured PEI Plate", max_length=80)
    support_mode: Literal["none", "tree_auto", "normal_auto"] = "none"
    infill_percent: int = Field(default=15, ge=0, le=100)
    wall_loops: int = Field(default=2, ge=1, le=10)
    brim_mode: Literal["auto_brim", "no_brim", "outer_only"] = "auto_brim"
    ams_slot: int | None = Field(default=None, ge=0, le=15)
    spool_id: str | None = Field(default=None, max_length=32)
    copies: int = Field(default=1, ge=1, le=25)
    rotation_z: float = Field(default=0.0, ge=-360.0, le=360.0)
    scale_percent: float = Field(default=100.0, ge=10.0, le=300.0)
    spacing_mm: float = Field(default=6.0, ge=2.0, le=40.0)


class FilamentProfileItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=5, max_length=260)
    content: str | dict
    mtime_ms: int | None = Field(default=None, ge=0)


class SyncFilamentsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    files: list[FilamentProfileItem] = Field(min_length=1, max_length=200)
    replace_missing: bool = False


class CustomFilamentUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    vendor: str = Field(default="", max_length=80)
    material: Literal["PLA", "PETG", "ABS", "ASA", "TPU", "PA", "PC"] = "PLA"
    inherits: str = Field(default="", max_length=120)
    nozzle_temp: int = Field(default=215, ge=150, le=320)
    nozzle_temp_initial: int | None = Field(default=None, ge=150, le=320)
    bed_temp: int = Field(default=55, ge=0, le=130)
    bed_temp_initial: int | None = Field(default=None, ge=0, le=130)
    flow_ratio: float = Field(default=0.98, ge=0.5, le=1.5)
    max_volumetric_speed: float = Field(default=21.0, ge=1.0, le=60.0)
    filament_id: str | None = Field(default=None, max_length=32)
    original_id: str | None = Field(default=None, max_length=120)


class SliceUpload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=5, max_length=240)
    data_base64: str = Field(min_length=32, max_length=165_000_000)
    revision: str | None = Field(default=None, max_length=16)
    plate: int = Field(default=1, ge=1, le=20)
    note: str = Field(default="", max_length=500)


class StartPrintRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_bed_clear: Literal[True]
    confirm_printer_model: str = Field(min_length=2, max_length=80)
    confirm_job_sha256: str = Field(min_length=32, max_length=128)
    use_ams: bool = True
    ams_slot: int | None = Field(default=None, ge=0, le=15)
    bed_leveling: bool = True
    timelapse: bool = False


class PhysicalReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str | None = Field(default=None, max_length=16)
    outcome: Literal["accepted", "needs_changes"] = "accepted"
    notes: str = Field(min_length=1, max_length=4000)
    spool_id: str | None = Field(default=None, max_length=32)
    used_grams: float | None = Field(default=None, gt=0, le=10000)


def _err(exc: core.WorkflowError) -> HTTPException:
    msg = str(exc)
    return HTTPException(404 if "not found" in msg.lower() else 400, msg)


@router.get("/slicer/options")
def get_slicer_options():
    return web_slicer.slicer_options()


@router.get("/slicer/filaments")
def list_slicer_filaments(include_raw: bool = Query(default=False)):
    return web_slicer.custom_filaments_catalog(include_raw=include_raw)


@router.post("/slicer/filaments")
def upsert_slicer_filament(body: CustomFilamentUpsert, request: Request):
    _session(request, write=True)
    try:
        return web_slicer.save_custom_filament(**body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.delete("/slicer/filaments/{profile_id:path}")
def remove_slicer_filament(profile_id: str, request: Request):
    _session(request, write=True)
    try:
        return web_slicer.delete_custom_filament(profile_id)
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/slicer/filaments/sync")
async def sync_slicer_filaments(body: SyncFilamentsRequest, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(
            web_slicer.sync_custom_filaments,
            [item.model_dump() for item in body.files],
            replace_missing=body.replace_missing,
        )
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.get("/projects/{pid}/export-3mf")
async def export_project_3mf(pid: str, revision: str | None = Query(default=None, max_length=16)):
    try:
        path, filename = await asyncio.to_thread(print_workflow.export_model_3mf, pid, revision=revision)
    except core.WorkflowError as exc:
        raise _err(exc) from exc
    return FileResponse(path, media_type="model/3mf", filename=filename)


@router.api_route("/projects/{pid}/revisions/{revision}/{filename}", methods=["GET", "HEAD"])
async def export_project_3mf_named(pid: str, revision: str, filename: str):
    if not filename.lower().endswith(".3mf"):
        raise HTTPException(404, "Only .3mf model exports are served at this endpoint")
    try:
        path, download_name = await asyncio.to_thread(print_workflow.export_model_3mf, pid, revision=revision)
    except core.WorkflowError as exc:
        raise _err(exc) from exc
    return FileResponse(path, media_type="model/3mf", filename=download_name)


@router.post("/projects/{pid}/slice")
async def run_web_slice(pid: str, body: WebSliceRequest, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(web_slicer.slice_project_web, pid, **body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.get("/projects/{pid}/jobs/{jid}/preview-data")
async def get_job_preview_data(pid: str, jid: str):
    try:
        return await asyncio.to_thread(web_slicer.get_job_gcode_preview, pid, jid)
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/projects/{pid}/slice-upload")
async def upload_slice(pid: str, body: SliceUpload, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(print_workflow.upload_sliced_3mf, pid, **body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/projects/{pid}/jobs/{jid}/upload-sd")
async def upload_sd(pid: str, jid: str, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(print_workflow.upload_job_to_printer_sd, pid, jid)
    except core.WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/projects/{pid}/jobs/{jid}/start-print")
async def start_print(pid: str, jid: str, body: StartPrintRequest, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(print_workflow.start_print_job, pid, jid, **body.model_dump())
    except core.WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/projects/{pid}/physical-review")
def physical_review(pid: str, body: PhysicalReview, request: Request):
    _session(request, write=True)
    try:
        return print_workflow.record_physical_review(pid, **body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc
