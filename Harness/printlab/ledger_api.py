"""Same-origin API endpoints for Print Cost Ledger & CSV export."""
from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from . import core, cost_ledger
from .prepared_api import _session

router = APIRouter(prefix="/api/ledger")


class RatesUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    electricity_per_kwh: float | None = Field(default=None, ge=0.0, le=100.0)
    printer_watts: float | None = Field(default=None, ge=0.0, le=5000.0)
    depreciation_per_hour: float | None = Field(default=None, ge=0.0, le=1000.0)
    default_material: str | None = Field(default=None, max_length=40)
    material_prices_per_kg: dict[str, float] | None = None


class RecordOverrideBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    material: str | None = Field(default=None, max_length=40)
    weight_g: float | None = Field(default=None, ge=0.0, le=100000.0)
    duration_seconds: int | None = Field(default=None, ge=0, le=8640000)
    unit_price_per_kg: float | None = Field(default=None, ge=0.0, le=100000.0)
    tag: Literal["personal", "client", "failed", "test"] | None = None
    client_quote: float | None = Field(default=None, ge=0.0, le=1000000.0)
    note: str | None = Field(default=None, max_length=300)
    hidden: StrictBool | None = None


class ManualEntryBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    material: str = Field(default="PLA", max_length=40)
    weight_g: float = Field(default=0.0, ge=0.0, le=100000.0)
    duration_minutes: float = Field(default=0.0, ge=0.0, le=144000.0)
    unit_price_per_kg: float | None = Field(default=None, ge=0.0, le=100000.0)
    tag: Literal["personal", "client", "failed", "test"] = "personal"
    client_quote: float | None = Field(default=None, ge=0.0, le=1000000.0)
    note: str = Field(default="", max_length=300)
    date: str | None = Field(default=None, max_length=40)


class SyncMetaBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    limit: int = Field(default=12, ge=1, le=30)


@router.get("/overview")
async def get_ledger_overview(month: str | None = Query(default=None, max_length=16)):
    return await asyncio.to_thread(cost_ledger.overview, month=month)


@router.put("/rates")
def put_ledger_rates(body: RatesUpdateBody, request: Request):
    _session(request, write=True)
    try:
        return cost_ledger.update_rates(**body.model_dump())
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.patch("/records/{record_id}")
def patch_ledger_record(record_id: str, body: RecordOverrideBody, request: Request):
    _session(request, write=True)
    try:
        return cost_ledger.update_record_override(record_id, body.model_dump(exclude_unset=True))
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/manual")
def post_manual_entry(body: ManualEntryBody, request: Request):
    _session(request, write=True)
    try:
        return cost_ledger.add_manual_entry(**body.model_dump())
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.delete("/manual/{entry_id}")
def delete_manual_entry(entry_id: str, request: Request):
    _session(request, write=True)
    try:
        return cost_ledger.delete_manual_entry(entry_id)
    except core.WorkflowError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/sync-metadata")
async def post_sync_sd_metadata(body: SyncMetaBody, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(cost_ledger.sync_sd_slicer_metadata, limit=body.limit)
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/export.csv")
async def get_ledger_export_csv(month: str | None = Query(default=None, max_length=16)):
    data = await asyncio.to_thread(cost_ledger.export_csv, month=month)
    suffix = month if (month and month != "all") else "all"
    filename = f"bambulab-cost-ledger-{suffix}.csv"
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
