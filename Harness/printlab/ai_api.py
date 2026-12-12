"""Same-origin OpenAI AI studio endpoints. Secrets remain server-side; never prints."""
from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from . import ai, core
from .prepared_api import _session

router = APIRouter(prefix="/api/ai")


class AIConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_key: str | None = Field(default=None, max_length=512)
    clear_api_key: StrictBool = False
    base_url: str | None = Field(default=None, max_length=512)
    text_model: str | None = Field(default=None, max_length=160)
    vision_model: str | None = Field(default=None, max_length=160)
    image_model: str | None = Field(default=None, max_length=160)
    timeout_seconds: float | None = Field(default=None, ge=10, le=600)


class NewAIProject(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    kind: Literal["functional", "sculpture"] = "functional"
    brief: str = Field(default="", max_length=4000)
    summary: str = Field(default="", max_length=400)


class ConceptGenerate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1, max_length=4000)
    mode: Literal["shape", "three_view"] = "shape"
    count: int = Field(default=2, ge=2, le=4)
    size: str = Field(default="1024x1024", max_length=32)
    reference_path: str | None = Field(default=None, max_length=400)
    style_notes: str = Field(default="", max_length=1000)


class ConceptSelect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected_option_ids: list[str] = Field(default_factory=list, max_length=8)
    quote: str = Field(min_length=1, max_length=1000)
    outcome: Literal["selected", "none", "deferred"] = "selected"


class ReferenceUpload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(min_length=1, max_length=200)
    data_base64: str = Field(min_length=16, max_length=22_000_000)
    label: str = Field(default="", max_length=120)


class CadGenerate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1, max_length=6000)
    engine: Literal["cadquery", "blender"] = "cadquery"
    revision: str | None = Field(default=None, max_length=16)
    base_revision: str | None = Field(default=None, max_length=16)
    reference_image_path: str | None = Field(default=None, max_length=400)
    error_context: str = Field(default="", max_length=6000)


class CadSave(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str = Field(min_length=4, max_length=16)
    engine: Literal["cadquery", "blender"] = "cadquery"
    model_py: str = Field(min_length=1, max_length=120000)
    params_json: dict = Field(default_factory=dict)


class CadBuild(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str = Field(min_length=4, max_length=16)
    engine: Literal["cadquery", "blender"] = "cadquery"


class VisualReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: str | None = Field(default=None, max_length=16)
    concept_path: str | None = Field(default=None, max_length=400)
    image_paths: list[str] | None = Field(default=None, max_length=8)
    notes: str = Field(default="", max_length=2000)


class RoleInitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    force: StrictBool = False


class RoleMessageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=6000)
    project_id: str | None = Field(default=None, max_length=32)


class RoleNoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: Literal["profile", "taste", "lessons"]
    note: str = Field(min_length=1, max_length=4000)
    quote: str = Field(default="", max_length=1000)


def _raise_workflow(exc: core.WorkflowError) -> HTTPException:
    msg = str(exc)
    status = 404 if "not found" in msg.lower() else 400
    return HTTPException(status, msg)


@router.get("/config")
def get_config():
    return ai.public_config()


@router.get("/models")
async def get_models():
    try:
        return await asyncio.to_thread(ai.list_models)
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


@router.put("/config")
def update_config(body: AIConfigUpdate, request: Request):
    _session(request, write=True)
    try:
        return ai.save_config(**body.model_dump())
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


@router.post("/config/test")
async def test_config(request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(ai.test_connection)
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/projects")
def create_project(body: NewAIProject, request: Request):
    _session(request, write=True)
    try:
        return core.new_project(
            body.name.strip(),
            kind=body.kind,
            brief=body.brief.strip(),
            summary_text=body.summary.strip(),
        )
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/reviews")
def list_all_reviews():
    return {"reviews": ai.list_all_reviews(), "print_authorized": False}


@router.get("/projects/{pid}/state")
def get_project_state(pid: str):
    try:
        return ai.project_state(pid)
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


@router.post("/projects/{pid}/references")
def upload_reference(pid: str, body: ReferenceUpload, request: Request):
    _session(request, write=True)
    try:
        return ai.save_reference_image(pid, **body.model_dump())
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


@router.post("/projects/{pid}/concepts")
async def create_concepts(pid: str, body: ConceptGenerate, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(ai.generate_concepts, pid, **body.model_dump())
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


@router.post("/projects/{pid}/concepts/{round_id}/select")
def confirm_concept(pid: str, round_id: str, body: ConceptSelect, request: Request):
    _session(request, write=True)
    try:
        return ai.select_concept(pid, round_id=round_id, **body.model_dump())
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


@router.post("/projects/{pid}/cad/generate")
async def generate_cad(pid: str, body: CadGenerate, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(ai.generate_cad, pid, **body.model_dump())
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


@router.post("/projects/{pid}/cad/save")
def save_cad(pid: str, body: CadSave, request: Request):
    _session(request, write=True)
    try:
        return ai.save_cad_revision(pid, **body.model_dump())
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


@router.post("/projects/{pid}/cad/build")
async def build_cad(pid: str, body: CadBuild, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(ai.build_cad_revision, pid, **body.model_dump())
    except core.WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/projects/{pid}/review")
async def run_review(pid: str, body: VisualReviewRequest, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(ai.review_model, pid, **body.model_dump())
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


@router.get("/roles")
def get_roles():
    return ai.list_role_chats()


@router.get("/roles/{role}/chat")
def get_role_chat(role: str):
    try:
        return ai.get_role_chat(role)
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


@router.post("/roles/{role}/init")
async def init_role(role: str, body: RoleInitRequest, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(ai.init_role_chat, role, force=body.force)
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


@router.post("/roles/{role}/message")
async def post_role_message(role: str, body: RoleMessageRequest, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(
            ai.send_role_message, role, message=body.message, project_id=body.project_id
        )
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


@router.post("/roles/{role}/clear")
def clear_role(role: str, request: Request):
    _session(request, write=True)
    try:
        return ai.clear_role_chat(role)
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


@router.post("/roles/{role}/save-note")
def save_role_note(role: str, body: RoleNoteRequest, request: Request):
    _session(request, write=True)
    try:
        return ai.save_role_note(role, **body.model_dump())
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


class RoleActionConfirmRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm_bed_clear: StrictBool = False


@router.post("/roles/{role}/actions/{action_id}/confirm")
async def confirm_role_action(role: str, action_id: str, body: RoleActionConfirmRequest, request: Request):
    _session(request, write=True)
    try:
        return await asyncio.to_thread(
            ai.confirm_role_action,
            role,
            action_id,
            confirm_bed_clear=body.confirm_bed_clear,
        )
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc


@router.post("/roles/{role}/actions/{action_id}/cancel")
def cancel_role_action(role: str, action_id: str, request: Request):
    _session(request, write=True)
    try:
        return ai.cancel_role_action(role, action_id)
    except core.WorkflowError as exc:
        raise _raise_workflow(exc) from exc
