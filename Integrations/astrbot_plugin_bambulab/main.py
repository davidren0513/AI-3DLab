"""AstrBot v4 Star plugin for BambuLab 3D Print Studio (bidirectional WeChat AI & control)."""
from __future__ import annotations

import base64
import re
import time
from typing import Any

import aiohttp

from astrbot.api import AstrBotConfig, logger
from astrbot.api.event import AstrMessageEvent, MessageChain, filter
from astrbot.api.message_components import Image, Plain
from astrbot.api.star import Context, Star

_CONFIRM_RE = re.compile(r"^(?:确认|confirm)\s+([A-Za-z0-9_-]{4,24})$", re.IGNORECASE)
_CANCEL_RE = re.compile(r"^(?:取消|cancel)\s+([A-Za-z0-9_-]{4,24})$", re.IGNORECASE)
_KEYWORD_PREFIX_RE = re.compile(
    r"^(?:打印机|p1s|拓竹|bambu|ams|耗材库|建模|3d建模|做个模型|帮我建模|清理历史|清理延时|看一眼|看看打印机|查一下打印|查打印)",
    re.IGNORECASE,
)
_IMAGE_MODEL_HINT_RE = re.compile(r"(?:建模|3d|模型|三视图|打印|复刻|做成|改一下)", re.IGNORECASE)
_RECENT_IMAGE_TTL_SECONDS = 180.0


class BambuLabPlugin(Star):
    """Bidirectional WeChat bridge to local BambuLab (PrintLab) Studio."""

    def __init__(self, context: Context, config: AstrBotConfig | None = None) -> None:
        super().__init__(context)
        self.config = config or {}
        # Cache recently sent photos per UMO so WeChat users can send a photo first and text right after
        self._recent_images: dict[str, tuple[float, list[dict[str, str]]]] = {}

    def _studio_url(self) -> str:
        return str(self.config.get("studio_url") or "http://192.168.10.1:8018").strip().rstrip("/")

    def _bridge_token(self) -> str:
        return str(self.config.get("bridge_token") or "").strip()

    def _allowed_umos(self) -> set[str]:
        raw = self.config.get("allowed_umos") or []
        if isinstance(raw, str):
            raw = [x.strip() for x in raw.split(",") if x.strip()]
        return {str(u).strip() for u in raw if str(u).strip()}

    def _is_authorized(self, event: AstrMessageEvent) -> bool:
        allowed = self._allowed_umos()
        if not allowed:
            return False
        umo = str(getattr(event, "unified_msg_origin", "") or "").strip()
        return umo in allowed

    def _timeout(self) -> float:
        try:
            return max(15.0, min(600.0, float(self.config.get("timeout_seconds") or 240)))
        except (TypeError, ValueError):
            return 240.0

    async def _extract_images(self, event: AstrMessageEvent) -> list[dict[str, str]]:
        out: list[dict[str, str]] = []
        try:
            comps = event.get_messages() or []
        except Exception:
            comps = []
        idx = 0
        for comp in comps:
            if isinstance(comp, Image):
                idx += 1
                try:
                    b64 = await comp.convert_to_base64()
                    if b64:
                        out.append(
                            {
                                "filename": f"wechat-{idx}.jpg",
                                "data_base64": b64,
                                "mime": "image/jpeg",
                            }
                        )
                except Exception as exc:
                    logger.warning(f"[BambuLab] Failed to decode incoming WeChat image: {exc}")
        return out[:4]

    def _remember_images(self, umo: str, images: list[dict[str, str]]) -> None:
        if umo and images:
            self._recent_images[umo] = (time.monotonic(), images)

    def _consume_recent_images(self, umo: str) -> list[dict[str, str]]:
        item = self._recent_images.get(umo)
        if not item:
            return []
        ts, imgs = item
        if (time.monotonic() - ts) > _RECENT_IMAGE_TTL_SECONDS:
            self._recent_images.pop(umo, None)
            return []
        self._recent_images.pop(umo, None)
        return imgs

    async def _call_studio(
        self,
        event: AstrMessageEvent,
        *,
        text: str = "",
        role: str | None = None,
        quick_action: str | None = None,
        images: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        token = self._bridge_token()
        if not token:
            raise RuntimeError("尚未在 AstrBot 插件配置中填入 bridge_token")
        umo = str(getattr(event, "unified_msg_origin", "") or "").strip()
        sender_id = ""
        sender_name = ""
        try:
            sender_id = str(event.get_sender_id() or "")
            sender_name = str(event.get_sender_name() or "")
        except Exception:
            pass

        payload: dict[str, Any] = {
            "umo": umo,
            "sender_id": sender_id,
            "sender_name": sender_name,
            "text": text,
            "images": images or [],
        }
        if role in {"sarah", "mike"}:
            payload["role"] = role
        if quick_action:
            payload["quick_action"] = quick_action

        url = f"{self._studio_url()}/api/wechat/chat"
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }
        timeout = aiohttp.ClientTimeout(total=self._timeout())
        async with aiohttp.ClientSession(timeout=timeout) as session:
            async with session.post(url, json=payload, headers=headers) as resp:
                data = await resp.json(content_type=None)
                if resp.status >= 400:
                    detail = data.get("detail") if isinstance(data, dict) else str(data)
                    raise RuntimeError(f"工作室接口返回 {resp.status}：{detail}")
                return data if isinstance(data, dict) else {"reply": str(data), "images": []}

    def _build_chain(self, result: dict[str, Any]) -> list[Any]:
        chain: list[Any] = []
        reply = str(result.get("reply") or "").strip()
        if reply:
            chain.append(Plain(reply))
        for im in (result.get("images") or [])[:4]:
            b64 = str(im.get("data_base64") or "").strip()
            if not b64:
                continue
            try:
                raw = base64.b64decode(b64)
                if raw:
                    chain.append(Image.fromBytes(raw))
            except Exception as exc:
                logger.warning(f"[BambuLab] Failed to attach reply image: {exc}")
        if not chain:
            chain.append(Plain("已完成处理。"))
        return chain

    async def _run_and_reply(
        self,
        event: AstrMessageEvent,
        *,
        text: str = "",
        role: str | None = None,
        quick_action: str | None = None,
        images: list[dict[str, str]] | None = None,
        ack_long_task: bool = False,
    ):
        if not self._is_authorized(event):
            yield event.plain_result("⛔ 当前会话不在 BambuLab 工作室白名单内，无权操作打印机。")
            return
        if ack_long_task:
            try:
                await event.send(MessageChain([Plain("⏳ 正在连接 BambuLab 工作室处理中，请稍候…")]))
            except Exception:
                pass
        try:
            res = await self._call_studio(
                event,
                text=text,
                role=role,
                quick_action=quick_action,
                images=images,
            )
            yield event.chain_result(self._build_chain(res))
        except Exception as exc:
            logger.exception("[BambuLab] Bridge call failed")
            yield event.plain_result(f"⚠️ 连接 BambuLab 工作室失败：{exc}")

    # ------------------------------------------------------------------
    # Instant Hardware Shortcuts (0 LLM latency)
    # ------------------------------------------------------------------

    @filter.command("p1s状态", alias={"打印状态", "p1sstatus"})
    async def cmd_status(self, event: AstrMessageEvent):
        """查看 P1S 实时状态、温度、进度、AMS 与摄像头画面"""
        async for r in self._run_and_reply(event, quick_action="status"):
            yield r

    @filter.command("p1s拍照", alias={"看一眼", "p1scam"})
    async def cmd_snapshot(self, event: AstrMessageEvent):
        """立即抓拍 P1S 摄像头实时画面"""
        async for r in self._run_and_reply(event, quick_action="snapshot"):
            yield r

    @filter.command("p1s开灯")
    async def cmd_light_on(self, event: AstrMessageEvent):
        """开启 P1S 机箱照明灯"""
        async for r in self._run_and_reply(event, quick_action="light_on"):
            yield r

    @filter.command("p1s关灯")
    async def cmd_light_off(self, event: AstrMessageEvent):
        """关闭 P1S 机箱照明灯"""
        async for r in self._run_and_reply(event, quick_action="light_off"):
            yield r

    @filter.command("p1s帮助", alias={"bambu帮助"})
    async def cmd_help(self, event: AstrMessageEvent):
        """查看 BambuLab 微信助手指令说明"""
        async for r in self._run_and_reply(event, quick_action="help"):
            yield r

    @filter.command("p1s确认")
    async def cmd_confirm(self, event: AstrMessageEvent, code: str = ""):
        """确认执行高危操作（/p1s确认 6位确认码）"""
        clean = (code or "").strip()
        if not clean:
            yield event.plain_result("请附带 6 位确认码，例如：确认 A7F3C2")
            return
        async for r in self._run_and_reply(event, text=f"确认 {clean}"):
            yield r

    @filter.command("p1s取消")
    async def cmd_cancel(self, event: AstrMessageEvent, code: str = ""):
        """取消待确认的高危操作（/p1s取消 6位确认码）"""
        clean = (code or "").strip()
        if not clean:
            yield event.plain_result("请附带 6 位确认码，例如：取消 A7F3C2")
            return
        async for r in self._run_and_reply(event, text=f"取消 {clean}"):
            yield r

    # ------------------------------------------------------------------
    # Full AI Agent Commands (/bambu <自然语言> primary + aliases)
    # ------------------------------------------------------------------

    @filter.command("bambu", alias={"p1s", "打印", "3d", "建模", "sarah", "mike"})
    async def cmd_agent(self, event: AstrMessageEvent):
        """用自然语言操控 BambuLab 打印机与工作室（/bambu + 任意自然语言或带图建模）"""
        event.stop_event()
        raw_msg = (event.get_message_str() or "").strip()
        m = re.match(r"^/?(bambu|p1s|打印|3d|建模|sarah|mike)\s*(.*)$", raw_msg, re.IGNORECASE | re.DOTALL)
        cmd_tok = (m.group(1).lower() if m else "bambu")
        body = (m.group(2).strip() if m else raw_msg)
        role = "mike" if cmd_tok == "mike" else ("sarah" if cmd_tok in {"sarah", "建模", "3d"} else None)

        if body in {"帮助", "help", "?"}:
            async for r in self._run_and_reply(event, quick_action="help"):
                yield r
            return

        umo = str(getattr(event, "unified_msg_origin", "") or "").strip()
        imgs = await self._extract_images(event)
        if not imgs and (cmd_tok in {"建模", "3d"} or _IMAGE_MODEL_HINT_RE.search(body)):
            imgs = self._consume_recent_images(umo)

        if not body and not imgs:
            async for r in self._run_and_reply(event, quick_action="help"):
                yield r
            return

        if cmd_tok == "建模" and body and not body.startswith("建模"):
            body = f"帮我做 3D 建模：{body}"

        # Only send progress notice for genuinely heavy modeling / image-generation tasks
        is_heavy = bool(imgs) or bool(_IMAGE_MODEL_HINT_RE.search(body))
        async for r in self._run_and_reply(event, text=body, role=role, images=imgs, ack_long_task=is_heavy):
            yield r

    # ------------------------------------------------------------------
    # Smart Passive Listener: Confirm Codes, Recent Photo Memory, Keyword Routing
    # ------------------------------------------------------------------

    @filter.event_message_type(filter.EventMessageType.ALL)
    async def on_any_message(self, event: AstrMessageEvent):
        if not self._is_authorized(event):
            return
        raw_text = (event.get_message_str() or "").strip()
        # Support `/bambu看一下...` without a space between `/bambu` and Chinese text!
        if raw_text.startswith("/"):
            m_nospace = re.match(r"^/(bambu|p1s|打印|3d|建模|sarah|mike)([^\s].+)$", raw_text, re.IGNORECASE | re.DOTALL)
            if m_nospace:
                cmd_tok = m_nospace.group(1).lower()
                body = m_nospace.group(2).strip()
                # Skip dedicated sub-commands like `/p1s状态`, `/p1s拍照`, `/p1s开灯`, `/p1s关灯`, `/p1s帮助`, `/p1s确认`, `/p1s取消`
                if cmd_tok == "p1s" and body.split()[0] in {"状态", "status", "拍照", "cam", "开灯", "关灯", "帮助", "确认", "取消"}:
                    return
                if cmd_tok == "bambu" and body.split()[0] in {"帮助", "help"}:
                    return
                event.stop_event()
                role = "mike" if cmd_tok == "mike" else ("sarah" if cmd_tok in {"sarah", "建模", "3d"} else None)
                umo = str(getattr(event, "unified_msg_origin", "") or "").strip()
                imgs = await self._extract_images(event)
                if not imgs and (cmd_tok in {"建模", "3d"} or _IMAGE_MODEL_HINT_RE.search(body)):
                    imgs = self._consume_recent_images(umo)
                if cmd_tok == "建模" and body and not body.startswith("建模"):
                    body = f"帮我做 3D 建模：{body}"
                is_heavy = bool(imgs) or bool(_IMAGE_MODEL_HINT_RE.search(body))
                async for r in self._run_and_reply(event, text=body, role=role, images=imgs, ack_long_task=is_heavy):
                    yield r
            return

        umo = str(getattr(event, "unified_msg_origin", "") or "").strip()
        imgs = await self._extract_images(event)

        # 1. Pure image with no text: remember for 3 minutes in case user sends modeling text next
        if imgs and not raw_text:
            self._remember_images(umo, imgs)
            return

        # 2. Direct L3 confirm/cancel replies: `确认 A7F3C2` / `取消 A7F3C2`
        if not imgs and (_CONFIRM_RE.match(raw_text) or _CANCEL_RE.match(raw_text)):
            event.stop_event()
            async for r in self._run_and_reply(event, text=raw_text):
                yield r
            return

        # 3. Direct mode OR smart keyword/image-modeling routing
        direct_mode = bool(self.config.get("direct_mode", False))
        auto_keywords = bool(self.config.get("auto_route_keywords", True))
        should_route = False
        if direct_mode:
            should_route = True
        elif auto_keywords:
            if imgs and _IMAGE_MODEL_HINT_RE.search(raw_text):
                should_route = True
            elif _KEYWORD_PREFIX_RE.match(raw_text):
                should_route = True

        if not should_route:
            return

        if not imgs and _IMAGE_MODEL_HINT_RE.search(raw_text):
            imgs = self._consume_recent_images(umo)

        event.stop_event()
        is_heavy = bool(imgs) or bool(_IMAGE_MODEL_HINT_RE.search(raw_text)) or ("清理" in raw_text)
        async for r in self._run_and_reply(event, text=raw_text, images=imgs, ack_long_task=is_heavy):
            yield r

    # ------------------------------------------------------------------
    # Native AstrBot LLM Tool (lets casual WeChat chats invoke BambuLab Studio!)
    # ------------------------------------------------------------------

    @filter.llm_tool(name="bambulab_studio")
    async def tool_bambulab_studio(self, event: AstrMessageEvent, instruction: str) -> str:
        """操控或查询用户的 Bambu Lab P1S 3D 打印机与 BambuLab 3D 设计工作室（查状态、看实时摄像头、开关灯、改速度风扇、查耗材库、建自动化规则、发图或文字 3D 建模、按日期清理 SD 卡历史打印文件或延时视频）。

        Args:
            instruction(string): 用户的完整 3D 打印、设备控制、SD 卡清理或 3D 建模需求描述。
        """
        if not self._is_authorized(event):
            return "当前微信会话不在 BambuLab 工作室授权白名单内，无法执行此操作。"
        umo = str(getattr(event, "unified_msg_origin", "") or "").strip()
        imgs = await self._extract_images(event)
        if not imgs:
            imgs = self._consume_recent_images(umo)
        try:
            res = await self._call_studio(event, text=instruction, images=imgs)
        except Exception as exc:
            return f"调用 BambuLab 工作室失败：{exc}"

        # Deliver any captured camera / 3D render images directly to the user in WeChat
        for im in (res.get("images") or [])[:4]:
            b64 = str(im.get("data_base64") or "").strip()
            if not b64:
                continue
            try:
                raw = base64.b64decode(b64)
                if raw:
                    await event.send(MessageChain([Image.fromBytes(raw)]))
            except Exception as exc:
                logger.warning(f"[BambuLab] Failed to push image from llm_tool: {exc}")
        return str(res.get("reply") or "已完成处理。")
