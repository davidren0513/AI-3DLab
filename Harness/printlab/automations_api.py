"""Same-origin REST endpoints for BambuLab Studio Automations."""
from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from . import automations, core
from .prepared_api import _session

router = APIRouter(prefix="/api/automations")


class AutomationRuleUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=240)
    enabled: StrictBool = True
    trigger: dict[str, Any]
    conditions: dict[str, Any] | None = None
    actions: list[dict[str, Any]] = Field(min_length=1, max_length=12)
    cooldown_seconds: int = Field(default=300, ge=0, le=7 * 86400)


class AutomationToggle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool


def _err(exc: core.WorkflowError) -> HTTPException:
    msg = str(exc)
    return HTTPException(404 if "未找到" in msg else 400, msg)


@router.get("")
def get_automations():
    return automations.list_view()


@router.post("/rules")
def create_rule(body: AutomationRuleUpsert, request: Request):
    _session(request, write=True)
    try:
        return automations.save_rule(**body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.put("/rules/{rule_id}")
def update_rule(rule_id: str, body: AutomationRuleUpsert, request: Request):
    _session(request, write=True)
    try:
        return automations.save_rule(rule_id=rule_id, **body.model_dump())
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.patch("/rules/{rule_id}/toggle")
def toggle_rule(rule_id: str, body: AutomationToggle, request: Request):
    _session(request, write=True)
    try:
        return automations.toggle_rule(rule_id, body.enabled)
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.delete("/rules/{rule_id}")
def delete_rule(rule_id: str, request: Request):
    _session(request, write=True)
    try:
        return automations.delete_rule(rule_id)
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/rules/{rule_id}/test")
async def test_rule(rule_id: str, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(automations.test_run_rule, rule_id)
    except core.WorkflowError as exc:
        raise _err(exc) from exc


@router.post("/logs/clear")
def clear_logs(request: Request):
    _session(request, write=True)
    return automations.clear_logs()


@router.post("/delayed/{job_id}/cancel")
def cancel_delayed(job_id: str, request: Request):
    _session(request, write=True)
    try:
        return automations.cancel_delayed_job(job_id)
    except core.WorkflowError as exc:
        raise _err(exc) from exc
