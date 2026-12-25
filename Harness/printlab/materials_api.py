"""Same-origin Filament Library endpoints with automatic AMS synchronization."""
from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from . import core, filament_library, lan_printer
from .prepared_api import _session

router = APIRouter(prefix="/api/materials/library")


class SpoolCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    material: str = Field(min_length=1, max_length=32)
    color_hex: str = Field(min_length=4, max_length=16)
    color_hexes: list[str] | None = Field(default=None, max_length=8)
    color_style: str | None = Field(default=None, max_length=24)
    color_name: str = Field(default="", max_length=40)
    brand: str = Field(default="", max_length=60)
    subtype: str = Field(default="", max_length=40)
    name: str = Field(default="", max_length=120)
    box_id: str = Field(default="box-dry-a", max_length=64)
    nominal_weight_g: float = Field(default=1000.0, gt=0, le=10000)
    remaining_grams: float | None = Field(default=None, ge=0, le=10000)
    remaining_percent: int | None = Field(default=None, ge=0, le=100)
    nozzle_temp_min: int | None = Field(default=None, ge=0, le=400)
    nozzle_temp_max: int | None = Field(default=None, ge=0, le=400)
    tray_info_idx: str | None = Field(default=None, max_length=64)
    slicer_profile: str | None = Field(default=None, max_length=160)
    unopened: StrictBool = False
    notes: str = Field(default="", max_length=500)


class SpoolUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, max_length=120)
    brand: str | None = Field(default=None, max_length=60)
    material: str | None = Field(default=None, max_length=32)
    subtype: str | None = Field(default=None, max_length=40)
    color_hex: str | None = Field(default=None, max_length=16)
    color_hexes: list[str] | None = Field(default=None, max_length=8)
    color_style: str | None = Field(default=None, max_length=24)
    color_name: str | None = Field(default=None, max_length=40)
    box_id: str | None = Field(default=None, max_length=64)
    nominal_weight_g: float | None = Field(default=None, gt=0, le=10000)
    remaining_grams: float | None = Field(default=None, ge=0, le=10000)
    remaining_percent: int | None = Field(default=None, ge=0, le=100)
    nozzle_temp_min: int | None = Field(default=None, ge=0, le=400)
    nozzle_temp_max: int | None = Field(default=None, ge=0, le=400)
    tray_info_idx: str | None = Field(default=None, max_length=64)
    slicer_profile: str | None = Field(default=None, max_length=160)
    notes: str | None = Field(default=None, max_length=500)


class SpoolUse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    used_grams: float = Field(gt=0, le=10000)
    note: str = Field(default="", max_length=300)


class SpoolEmpty(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(default="", max_length=300)


class SpoolRefill(BaseModel):
    model_config = ConfigDict(extra="forbid")
    weight_g: float | None = Field(default=None, gt=0, le=10000)
    box_id: str | None = Field(default=None, max_length=64)


class SpoolDryReset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: str = Field(default="", max_length=300)


class SpoolUnseal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    box_id: str = Field(default="box-dry-a", max_length=64)


class SpoolMove(BaseModel):
    model_config = ConfigDict(extra="forbid")
    box_id: str = Field(min_length=1, max_length=64)
    ams_slot_number: int | None = Field(default=None, ge=1, le=4)
    push_to_printer: StrictBool = True


class BoxCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=60)
    kind: Literal["drybox", "unopened_stock", "shelf", "cabinet"] = "drybox"
    capacity: int = Field(default=6, ge=1, le=64)
    description: str = Field(default="", max_length=200)


class BoxUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str | None = Field(default=None, min_length=1, max_length=60)
    kind: Literal["drybox", "unopened_stock", "shelf", "cabinet"] | None = None
    capacity: int | None = Field(default=None, ge=1, le=64)
    description: str | None = Field(default=None, max_length=200)


def _err(exc: core.WorkflowError) -> HTTPException:
    msg = str(exc)
    return HTTPException(404 if "未找到" in msg else 400, msg)


@router.get("")
def get_library():
    return filament_library.view()


@router.post("/sync-ams")
async def sync_ams(request: Request):
    _session(request, write=True)
    if not lan_printer.is_enabled():
        raise HTTPException(400, "尚未启用局域网直连打印机，请先在「设备」页面配置打印机 IP 和访问码")
    status = await asyncio.to_thread(lan_printer.device_status, force=True)
    if status.get("state") != "online" or not isinstance(status.get("printer"), dict):
        raise HTTPException(409, status.get("message") or "无法连接打印机获取 AMS 状态")
    return filament_library.sync_from_device(status["printer"], status.get("updated_at"))


@router.post("/spools")
def create_spool(body: SpoolCreate, request: Request):
    _session(request, write=True)
    try:
        return filament_library.add_spool(**body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.patch("/spools/{spool_id}")
def edit_spool(spool_id: str, body: SpoolUpdate, request: Request):
    _session(request, write=True)
    try:
        return filament_library.update_spool(spool_id, **body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/spools/{spool_id}/use")
def use_spool(spool_id: str, body: SpoolUse, request: Request):
    _session(request, write=True)
    try:
        return filament_library.log_usage(spool_id, **body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/spools/{spool_id}/mark-empty")
def empty_spool(spool_id: str, body: SpoolEmpty, request: Request):
    _session(request, write=True)
    try:
        return filament_library.mark_empty(spool_id, **body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/spools/{spool_id}/unseal")
def unseal_spool(spool_id: str, body: SpoolUnseal, request: Request):
    _session(request, write=True)
    try:
        return filament_library.unseal_spool(spool_id, **body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/spools/{spool_id}/move")
async def move_spool(spool_id: str, body: SpoolMove, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(
            filament_library.move_spool,
            spool_id,
            box_id=body.box_id,
            ams_slot_number=body.ams_slot_number,
            push_to_printer=body.push_to_printer,
        )
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/spools/{spool_id}/refill")
def refill_spool(spool_id: str, body: SpoolRefill, request: Request):
    _session(request, write=True)
    try:
        return filament_library.refill_spool(spool_id, **body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/spools/{spool_id}/dry-reset")
def dry_reset_spool(spool_id: str, body: SpoolDryReset, request: Request):
    _session(request, write=True)
    try:
        return filament_library.reset_drying(spool_id, **body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.delete("/spools/{spool_id}")
def remove_spool(spool_id: str, request: Request):
    _session(request, write=True)
    try:
        return filament_library.delete_spool(spool_id)
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/boxes")
def create_box(body: BoxCreate, request: Request):
    _session(request, write=True)
    try:
        return filament_library.add_box(**body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.patch("/boxes/{box_id}")
def edit_box(box_id: str, body: BoxUpdate, request: Request):
    _session(request, write=True)
    try:
        return filament_library.update_box(box_id, **body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.delete("/boxes/{box_id}")
def remove_box(box_id: str, request: Request):
    _session(request, write=True)
    try:
        return filament_library.delete_box(box_id)
    except core.WorkflowError as exc:
        raise _err(exc) from exc
