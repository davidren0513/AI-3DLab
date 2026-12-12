"""WeChat bidirectional bridge endpoints (AstrBot -> PrintLab + Web Studio config)."""
from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from . import core, wechat_bridge
from .prepared_api import _session

router = APIRouter(prefix="/api/wechat")


class WechatConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool | None = None
    allowed_umos: list[str] | None = Field(default=None, max_length=20)
    default_role: Literal["sarah", "mike"] | None = None
    fast_model: str | None = Field(default=None, max_length=120)
    studio_public_url: str | None = Field(default=None, max_length=300)
    rotate_token: StrictBool = False


class WechatImageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    filename: str = Field(default="wechat.jpg", max_length=200)
    data_base64: str = Field(min_length=16, max_length=18_000_000)
    mime: str = Field(default="image/jpeg", max_length=64)


class WechatChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    umo: str = Field(min_length=3, max_length=300)
    sender_id: str = Field(default="", max_length=200)
    sender_name: str = Field(default="", max_length=120)
    text: str = Field(default="", max_length=6000)
    role: Literal["sarah", "mike"] | None = None
    quick_action: Literal["status", "snapshot", "light_on", "light_off", "help"] | None = None
    images: list[WechatImageInput] = Field(default_factory=list, max_length=4)


def _extract_bearer(request: Request) -> str:
    auth = (request.headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return (request.headers.get("x-bambulab-bridge-token") or "").strip()


@router.get("/config")
def get_wechat_config():
    return wechat_bridge.public_config()


@router.put("/config")
def update_wechat_config(body: WechatConfigUpdate, request: Request):
    _session(request, write=True)
    try:
        return wechat_bridge.save_config(**body.model_dump())
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/chat")
async def wechat_chat(body: WechatChatRequest, request: Request):
    token = _extract_bearer(request)
    try:
        cfg = wechat_bridge.verify_bridge_auth(token, body.umo)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc

    try:
        return await asyncio.to_thread(
            wechat_bridge.handle_wechat_message,
            umo=body.umo,
            text=body.text,
            role=body.role,
            images=[im.model_dump() for im in body.images],
            quick_action=body.quick_action,
            sender_name=body.sender_name,
            studio_public_url=cfg.get("studio_public_url"),
        )
    except core.WorkflowError as exc:
        raise HTTPException(400, str(exc)) from exc
