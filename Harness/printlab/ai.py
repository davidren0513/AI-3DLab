"""OpenAI-compatible AI workflows for PrintLab.

Strictly isolated from print approval and dispatch: generates concept rounds,
parametric CAD/Blender scripts, and multi-view visual review drafts only.
Credentials remain local under Runtime/private/openai.json (mode 0600).
"""
from __future__ import annotations

import base64
import datetime as dt
import importlib.util
from io import BytesIO
import json
import mimetypes
import os
import re
import secrets
from pathlib import Path
from urllib.parse import urlparse

import httpx
from PIL import Image, UnidentifiedImageError

from . import constraints, core, onboarding, taste, workspace

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_TEXT_MODEL = "gpt-4.1"
DEFAULT_VISION_MODEL = "gpt-4.1"
DEFAULT_IMAGE_MODEL = "gpt-image-1"
DEFAULT_TIMEOUT = 120.0
ALLOWED_IMAGE_SIZES = {"1024x1024", "1024x1536", "1536x1024", "1792x1024", "1024x1792", "auto"}
ALLOWED_ENGINES = {"cadquery", "blender"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
MAX_REFERENCE_BYTES = 15 * 1024 * 1024
FORMAT_TO_EXT = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}


def _secret_path() -> Path:
    return core.ROOT / "Runtime/private/openai.json"


def _normalize_base_url(value: str | None) -> str:
    raw = (value or "").strip() or DEFAULT_BASE_URL
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise core.WorkflowError("Base URL 必须是合法的 http:// 或 https:// 地址")
    if parsed.username or parsed.password:
        raise core.WorkflowError("Base URL 不能包含用户名或密码")
    return raw.rstrip("/")


def _mask_key(key: str | None) -> str | None:
    if not key:
        return None
    clean = key.strip()
    if len(clean) <= 8:
        return "*" * len(clean)
    return f"{clean[:4]}...{clean[-4:]}"


def _read_saved_config() -> dict:
    data = core.read_json(_secret_path(), {})
    return data if isinstance(data, dict) else {}


def _resolve_runtime_config() -> dict:
    saved = _read_saved_config()
    saved_key = (saved.get("api_key") or "").strip() if isinstance(saved.get("api_key"), str) else ""
    env_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    if saved_key:
        api_key = saved_key
        source = "saved"
    elif env_key:
        api_key = env_key
        source = "env"
    else:
        api_key = ""
        source = "none"

    raw_base = saved.get("base_url") or os.environ.get("OPENAI_BASE_URL") or DEFAULT_BASE_URL
    try:
        base_url = _normalize_base_url(raw_base)
    except core.WorkflowError:
        base_url = DEFAULT_BASE_URL

    text_model = (saved.get("text_model") or os.environ.get("OPENAI_TEXT_MODEL") or DEFAULT_TEXT_MODEL).strip()
    vision_model = (saved.get("vision_model") or os.environ.get("OPENAI_VISION_MODEL") or text_model or DEFAULT_VISION_MODEL).strip()
    image_model = (saved.get("image_model") or os.environ.get("OPENAI_IMAGE_MODEL") or DEFAULT_IMAGE_MODEL).strip()
    timeout = saved.get("timeout_seconds", DEFAULT_TIMEOUT)
    if not isinstance(timeout, (int, float)) or timeout < 10 or timeout > 600:
        timeout = DEFAULT_TIMEOUT

    return {
        "api_key": api_key,
        "api_key_source": source,
        "base_url": base_url,
        "text_model": text_model or DEFAULT_TEXT_MODEL,
        "vision_model": vision_model or DEFAULT_VISION_MODEL,
        "image_model": image_model or DEFAULT_IMAGE_MODEL,
        "timeout_seconds": float(timeout),
        "updated_at": saved.get("updated_at"),
    }


def toolchain_readiness() -> dict:
    cfg = core.config()
    blender = cfg.get("blender_path")
    blender_ok = bool(blender and Path(blender).is_file())
    cad_python = cfg.get("cad_python")
    cadquery_ok = importlib.util.find_spec("cadquery") is not None
    if not cadquery_ok and cad_python and Path(cad_python).is_file():
        cad_venv = Path(cad_python).resolve().parents[1]
        cadquery_ok = any(cad_venv.glob("lib/python*/site-packages/cadquery"))
    return {
        "cadquery": cadquery_ok,
        "blender": blender_ok,
        "blender_path": blender,
        "build_ready": blender_ok,
        "cadquery_build_ready": cadquery_ok and blender_ok,
        "blender_build_ready": blender_ok,
    }


def public_config() -> dict:
    cfg = _resolve_runtime_config()
    return {
        "configured": bool(cfg["api_key"]),
        "api_key_masked": _mask_key(cfg["api_key"]),
        "api_key_source": cfg["api_key_source"],
        "base_url": cfg["base_url"],
        "text_model": cfg["text_model"],
        "vision_model": cfg["vision_model"],
        "image_model": cfg["image_model"],
        "timeout_seconds": cfg["timeout_seconds"],
        "updated_at": cfg["updated_at"],
        "storage_path": "Runtime/private/openai.json",
        "toolchain": toolchain_readiness(),
        "print_authorized": False,
    }


def save_config(
    *,
    api_key: str | None = None,
    clear_api_key: bool = False,
    base_url: str | None = None,
    text_model: str | None = None,
    vision_model: str | None = None,
    image_model: str | None = None,
    timeout_seconds: float | None = None,
) -> dict:
    with core.lock("openai-config"):
        existing = _read_saved_config()
        next_key = "" if clear_api_key else (
            api_key.strip() if isinstance(api_key, str) and api_key.strip() else (existing.get("api_key") or "")
        )
        next_base = _normalize_base_url(base_url if base_url is not None else existing.get("base_url"))
        next_text = (text_model if text_model is not None else existing.get("text_model") or DEFAULT_TEXT_MODEL).strip()
        next_vision = (vision_model if vision_model is not None else existing.get("vision_model") or next_text or DEFAULT_VISION_MODEL).strip()
        next_image = (image_model if image_model is not None else existing.get("image_model") or DEFAULT_IMAGE_MODEL).strip()
        if not next_text or not next_vision or not next_image:
            raise core.WorkflowError("模型名称不能为空")
        next_timeout = float(timeout_seconds) if timeout_seconds is not None else float(existing.get("timeout_seconds") or DEFAULT_TIMEOUT)
        if next_timeout < 10 or next_timeout > 600:
            raise core.WorkflowError("超时时间需在 10 到 600 秒之间")
        payload = {
            "schema_version": 1,
            "api_key": next_key,
            "base_url": next_base,
            "text_model": next_text,
            "vision_model": next_vision,
            "image_model": next_image,
            "timeout_seconds": next_timeout,
            "updated_at": core.now(),
        }
        path = _secret_path()
        core.write_json(path, payload)
        os.chmod(path, 0o600)
    return public_config()


def _require_cfg() -> dict:
    cfg = _resolve_runtime_config()
    if not cfg["api_key"]:
        raise core.WorkflowError("尚未配置 OpenAI API Key，请先在 AI 设计台顶部完成配置")
    return cfg


def _http_client(cfg: dict, timeout: float | None = None) -> httpx.Client:
    return httpx.Client(
        base_url=cfg["base_url"],
        headers={"Authorization": f"Bearer {cfg['api_key']}"},
        timeout=timeout or cfg["timeout_seconds"],
        follow_redirects=True,
        trust_env=True,
    )


def _format_http_error(resp: httpx.Response) -> str:
    detail = ""
    try:
        data = resp.json()
        if isinstance(data, dict):
            err = data.get("error")
            if isinstance(err, dict):
                detail = err.get("message") or err.get("code") or ""
            elif isinstance(err, str):
                detail = err
            elif isinstance(data.get("detail"), str):
                detail = data["detail"]
    except Exception:
        detail = (resp.text or "").strip()[:240]
    detail = detail.strip()
    return f"OpenAI 接口返回 HTTP {resp.status_code}" + (f"：{detail}" if detail else "")


def test_connection() -> dict:
    cfg = _require_cfg()
    try:
        with _http_client(cfg, timeout=min(cfg["timeout_seconds"], 30.0)) as client:
            resp = client.get("/models")
    except httpx.HTTPError as exc:
        raise core.WorkflowError(f"无法连接到 {cfg['base_url']}：{exc}") from exc
    if resp.status_code >= 400:
        raise core.WorkflowError(_format_http_error(resp))
    try:
        body = resp.json()
    except ValueError as exc:
        raise core.WorkflowError("接口返回了非 JSON 响应，请检查 Base URL 是否指向 OpenAI 兼容 /v1 端点") from exc
    raw_models = body.get("data", []) if isinstance(body, dict) else []
    ids = [m.get("id") for m in raw_models if isinstance(m, dict) and isinstance(m.get("id"), str)]
    return {
        "ok": True,
        "base_url": cfg["base_url"],
        "model_count": len(ids),
        "sample_models": ids[:12],
        "configured_models": {
            "text_model": cfg["text_model"],
            "vision_model": cfg["vision_model"],
            "image_model": cfg["image_model"],
        },
        "message": f"连接成功，读取到 {len(ids)} 个可用模型。",
        "print_authorized": False,
    }


def list_models() -> dict:
    """Fetch all available model IDs from the configured OpenAI-compatible `/models` endpoint."""
    cfg = _require_cfg()
    try:
        with _http_client(cfg, timeout=min(cfg["timeout_seconds"], 30.0)) as client:
            resp = client.get("/models")
    except httpx.HTTPError as exc:
        raise core.WorkflowError(f"刷新模型列表失败（无法连接 {cfg['base_url']}）：{exc}") from exc
    if resp.status_code >= 400:
        raise core.WorkflowError(_format_http_error(resp))
    try:
        body = resp.json()
    except ValueError as exc:
        raise core.WorkflowError("接口返回了非 JSON 响应，请检查 Base URL 是否指向 OpenAI 兼容 /v1 端点") from exc
    raw_items = body.get("data", []) if isinstance(body, dict) else (body if isinstance(body, list) else [])
    seen: set[str] = set()
    models: list[str] = []
    for item in raw_items:
        mid = item.get("id") if isinstance(item, dict) else (item if isinstance(item, str) else None)
        if isinstance(mid, str) and mid.strip() and mid.strip() not in seen:
            seen.add(mid.strip())
            models.append(mid.strip())
    models.sort(key=lambda s: s.lower())
    return {
        "models": models,
        "count": len(models),
        "base_url": cfg["base_url"],
        "fetched_at": core.now(),
        "print_authorized": False,
    }


def _chat_completion(
    cfg: dict,
    *,
    model: str,
    messages: list[dict],
    temperature: float | None = 0.2,
    json_mode: bool = False,
) -> tuple[str, dict]:
    payload: dict = {"model": model, "messages": messages}
    if temperature is not None:
        payload["temperature"] = temperature
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    try:
        with _http_client(cfg) as client:
            resp = client.post("/chat/completions", json=payload)
            if resp.status_code == 400 and json_mode:
                # Some reasoning/proxy models reject response_format or temperature; retry cleanly.
                payload.pop("response_format", None)
                resp = client.post("/chat/completions", json=payload)
            if resp.status_code == 400 and "temperature" in payload:
                payload.pop("temperature", None)
                resp = client.post("/chat/completions", json=payload)
    except httpx.HTTPError as exc:
        raise core.WorkflowError(f"调用模型接口失败：{exc}") from exc
    if resp.status_code >= 400:
        raise core.WorkflowError(_format_http_error(resp))
    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        raise core.WorkflowError("模型未返回有效回复")
    message = choices[0].get("message") or {}
    content = message.get("content")
    if isinstance(content, list):
        content = "\n".join(
            part.get("text", "") for part in content if isinstance(part, dict) and part.get("type") in {"text", "output_text"}
        )
    if not isinstance(content, str) or not content.strip():
        raise core.WorkflowError("模型返回内容为空")
    return content, data.get("usage") or {}


def _responses_completion_with_tools(
    cfg: dict,
    *,
    model: str,
    messages: list[dict],
    tools: list[dict],
) -> tuple[dict, dict]:
    """Call OpenAI `/v1/responses` API with Function Tools (required by reasoning models like gpt-6.2-astra)."""
    instructions_parts: list[str] = []
    input_items: list[dict] = []
    for m in messages:
        role = m.get("role")
        if role == "system":
            if m.get("content"):
                instructions_parts.append(str(m["content"]))
        elif role == "user":
            raw_c = m.get("content")
            if isinstance(raw_c, list):
                parts = []
                for part in raw_c:
                    if not isinstance(part, dict):
                        continue
                    ptype = part.get("type")
                    if ptype in {"text", "input_text"}:
                        parts.append({"type": "input_text", "text": str(part.get("text") or "")})
                    elif ptype == "image_url":
                        url_val = part.get("image_url")
                        img_url = url_val.get("url") if isinstance(url_val, dict) else str(url_val or "")
                        if img_url:
                            parts.append({"type": "input_image", "image_url": img_url})
                    elif ptype == "input_image" and part.get("image_url"):
                        parts.append({"type": "input_image", "image_url": str(part["image_url"])})
                input_items.append({"role": "user", "content": parts or ""})
            else:
                input_items.append({"role": "user", "content": str(raw_c or "")})
        elif role == "assistant":
            if m.get("content"):
                input_items.append({"role": "assistant", "content": str(m["content"])})
            for tc in m.get("tool_calls") or []:
                fn = tc.get("function") or {}
                input_items.append(
                    {
                        "type": "function_call",
                        "call_id": str(tc.get("id") or f"call_{secrets.token_hex(4)}"),
                        "name": str(fn.get("name") or ""),
                        "arguments": fn.get("arguments") if isinstance(fn.get("arguments"), str) else json.dumps(fn.get("arguments") or {}, ensure_ascii=False),
                    }
                )
        elif role == "tool":
            input_items.append(
                {
                    "type": "function_call_output",
                    "call_id": str(m.get("tool_call_id") or ""),
                    "output": str(m.get("content") or ""),
                }
            )

    resp_tools = []
    for t in tools:
        fn = t.get("function") if isinstance(t, dict) else None
        if isinstance(fn, dict):
            resp_tools.append(
                {
                    "type": "function",
                    "name": fn["name"],
                    "description": fn.get("description", ""),
                    "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
                }
            )

    payload: dict = {
        "model": model,
        "input": input_items,
        "tools": resp_tools,
        "tool_choice": "auto",
    }
    if instructions_parts:
        payload["instructions"] = "\n\n".join(instructions_parts)

    try:
        with _http_client(cfg) as client:
            resp = client.post("/responses", json=payload)
    except httpx.HTTPError as exc:
        raise core.WorkflowError(f"调用模型 Responses 接口失败：{exc}") from exc
    if resp.status_code >= 400:
        raise core.WorkflowError(_format_http_error(resp))

    data = resp.json()
    text_parts: list[str] = []
    tool_calls: list[dict] = []
    for item in data.get("output") or []:
        if not isinstance(item, dict):
            continue
        itype = item.get("type")
        if itype == "function_call":
            tool_calls.append(
                {
                    "id": str(item.get("call_id") or item.get("id") or f"call_{secrets.token_hex(4)}"),
                    "type": "function",
                    "function": {
                        "name": str(item.get("name") or ""),
                        "arguments": item.get("arguments") if isinstance(item.get("arguments"), str) else json.dumps(item.get("arguments") or {}, ensure_ascii=False),
                    },
                }
            )
        elif itype == "message":
            for part in item.get("content") or []:
                if isinstance(part, dict) and part.get("type") in {"output_text", "text"} and part.get("text"):
                    text_parts.append(str(part["text"]))

    if not text_parts and isinstance(data.get("output_text"), str) and data["output_text"].strip():
        text_parts.append(data["output_text"])

    message: dict = {"role": "assistant", "content": "\n".join(text_parts).strip() or None}
    if tool_calls:
        message["tool_calls"] = tool_calls
    return message, data.get("usage") or {}


def _chat_completion_with_tools(
    cfg: dict,
    *,
    model: str,
    messages: list[dict],
    tools: list[dict],
    temperature: float | None = 0.25,
) -> tuple[dict, dict]:
    """Call OpenAI Chat Completions with Function Calling (`tools`), falling back to `/v1/responses` for reasoning models."""
    payload: dict = {
        "model": model,
        "messages": messages,
        "tools": tools,
        "tool_choice": "auto",
    }
    if temperature is not None:
        payload["temperature"] = temperature
    try:
        with _http_client(cfg) as client:
            resp = client.post("/chat/completions", json=payload)
            if resp.status_code == 400:
                err_low = resp.text.lower()
                if "/v1/responses" in err_low or "reasoning_effort" in err_low:
                    return _responses_completion_with_tools(cfg, model=model, messages=messages, tools=tools)
                if "temperature" in payload:
                    payload.pop("temperature", None)
                    resp = client.post("/chat/completions", json=payload)
                    if resp.status_code == 400 and ("/v1/responses" in resp.text.lower() or "reasoning_effort" in resp.text.lower()):
                        return _responses_completion_with_tools(cfg, model=model, messages=messages, tools=tools)
    except httpx.HTTPError as exc:
        raise core.WorkflowError(f"调用模型接口失败：{exc}") from exc
    if resp.status_code >= 400:
        raise core.WorkflowError(_format_http_error(resp))
    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        raise core.WorkflowError("模型未返回有效回复")
    message = choices[0].get("message") or {}
    return message, data.get("usage") or {}


def _extract_json_object(raw: str) -> dict:
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if fence:
        text = fence.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise core.WorkflowError(f"模型未返回合法 JSON 结构：{exc}") from exc
    if not isinstance(parsed, dict):
        raise core.WorkflowError("模型返回的 JSON 必须是对象")
    return parsed


def _data_uri(path: Path) -> str:
    mime, _ = mimetypes.guess_type(path.name)
    mime = mime or "image/png"
    encoded = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def _workspace_context_summary(pid: str) -> str:
    pp = core.project_path(pid)
    project = core.read_json(pp / "project.json", {})
    parts = [
        f"项目 ID: {project.get('id')} | 名称: {project.get('name')} | 类型: {project.get('kind')}",
    ]
    if project.get("summary"):
        parts.append(f"摘要: {project['summary']}")
    for label, path in (
        ("项目需求 (brief.md)", pp / "brief.md"),
        ("历史决定 (decisions.md)", pp / "decisions.md"),
        ("用户环境偏好 (Context/profile.md)", core.ROOT / "Context/profile.md"),
        ("用户设计偏好 (Context/taste.md)", core.ROOT / "Context/taste.md"),
    ):
        if path.is_file():
            text = path.read_text(encoding="utf-8").strip()
            if text:
                parts.append(f"## {label}\n{text[:2500]}")
    try:
        facts = constraints.current(pid, {"state": "unavailable", "items": []})
        dev = facts.get("device", {})
        dev_lines = [
            f"- {k}: {v.get('value')} ({v.get('basis')})"
            for k, v in dev.items()
            if isinstance(v, dict) and v.get("value") is not None
        ]
        if dev_lines:
            parts.append("## 已知设备约束\n" + "\n".join(dev_lines))
    except Exception:
        pass
    return "\n\n".join(parts)


def _decode_image_item(item: dict, client: httpx.Client) -> bytes:
    if isinstance(item.get("b64_json"), str) and item["b64_json"]:
        return base64.b64decode(item["b64_json"])
    if isinstance(item.get("url"), str) and item["url"]:
        dl = client.get(item["url"])
        if dl.status_code >= 400:
            raise core.WorkflowError(f"下载生成图片失败（HTTP {dl.status_code}）")
        return dl.content
    raise core.WorkflowError("图像接口未返回 b64_json 或 url")


def _generate_one_image(
    cfg: dict,
    *,
    prompt: str,
    size: str,
    reference_file: Path | None = None,
) -> bytes:
    model = cfg["image_model"]
    with _http_client(cfg) as client:
        if reference_file is not None:
            mime = mimetypes.guess_type(reference_file.name)[0] or "image/png"
            try:
                files = {"image": (reference_file.name, reference_file.read_bytes(), mime)}
                data = {"model": model, "prompt": prompt, "size": size}
                resp = client.post("/images/edits", data=data, files=files)
                if resp.status_code < 400:
                    items = resp.json().get("data") or []
                    if items:
                        return _decode_image_item(items[0], client)
            except httpx.HTTPError:
                pass
            # Fallback for proxies/models without /images/edits: generate with text prompt.

        payload: dict = {"model": model, "prompt": prompt, "n": 1}
        if size and size != "auto":
            payload["size"] = size
        if not model.startswith("gpt-image"):
            payload["response_format"] = "b64_json"
        try:
            resp = client.post("/images/generations", json=payload)
            if resp.status_code == 400 and "response_format" in payload:
                payload.pop("response_format", None)
                resp = client.post("/images/generations", json=payload)
        except httpx.HTTPError as exc:
            raise core.WorkflowError(f"调用图像生成接口失败：{exc}") from exc
        if resp.status_code >= 400:
            raise core.WorkflowError(_format_http_error(resp))
        body = resp.json()
        items = body.get("data") or []
        if not items:
            raise core.WorkflowError("图像接口未返回任何图片")
        return _decode_image_item(items[0], client)


def _describe_reference_for_prompt(cfg: dict, reference_file: Path, user_prompt: str) -> str:
    messages = [
        {
            "role": "system",
            "content": "You describe a 3D-printable product concept image concisely in English so an image generator can produce accurate orthographic front/right/top views of the exact same design.",
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "text",
                    "text": f"Describe the exact silhouette, proportions, surface details, chamfers, openings, and colors of this object in 90 words max. User goal: {user_prompt}",
                },
                {"type": "image_url", "image_url": {"url": _data_uri(reference_file)}},
            ],
        },
    ]
    try:
        text, _ = _chat_completion(cfg, model=cfg["vision_model"], messages=messages, temperature=0.2)
        return text.strip()
    except core.WorkflowError:
        return ""


def generate_concepts(
    pid: str,
    *,
    prompt: str,
    mode: str = "shape",
    count: int = 2,
    size: str = "1024x1024",
    reference_path: str | None = None,
    style_notes: str = "",
) -> dict:
    cfg = _require_cfg()
    prompt = (prompt or "").strip()
    if not prompt:
        raise core.WorkflowError("请输入概念图设计描述")
    if mode not in {"shape", "three_view"}:
        raise core.WorkflowError("mode 仅支持 shape 或 three_view")
    if count < 2 or count > 4:
        raise core.WorkflowError("为支持 PrintLab 选图对比归档，每轮需生成 2 到 4 张候选图")
    if size not in ALLOWED_IMAGE_SIZES:
        raise core.WorkflowError("不支持的图片尺寸")

    pp = core.project_path(pid)
    project_id = core.read_json(pp / "project.json")["id"]
    ref_file = None
    ref_sha = None
    ref_desc = ""
    if reference_path:
        ref_file = core.safe_path(pp, reference_path)
        if ref_file.suffix.lower() not in IMAGE_EXTS:
            raise core.WorkflowError("参考图必须是 PNG/JPEG/WebP 图片")
        ref_sha = core.digest(ref_file)
        if mode == "three_view":
            ref_desc = _describe_reference_for_prompt(cfg, ref_file, prompt)

    taste_hint = ""
    taste_file = core.ROOT / "Context/taste.md"
    if taste_file.is_file():
        taste_hint = taste_file.read_text(encoding="utf-8").strip()[:500]

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    round_id = f"{mode}-{stamp}-{secrets.token_hex(2)}"
    stage = "shape" if mode == "shape" else "view_set"

    variations = [
        "clean minimalist functional industrial design, crisp chamfers",
        "soft organic rounded surfaces, friendly tactile ergonomics",
        "geometric faceted modern tech aesthetic, bold silhouette",
        "compact practical everyday desktop form, low-overhang print-friendly shape",
    ]
    view_variants = [
        "strict orthographic front, right side, and top views arranged cleanly on a light neutral studio background, identical scale and alignment",
        "clean technical three-view sheet (front, right, top orthographic projections) with clear silhouette edges and consistent proportions",
        "industrial design orthographic three-view presentation (front, right, top) emphasizing 3D-printable parting lines and flat base",
        "orthographic front, right, and top design views with subtle matte studio lighting and consistent geometry across all three views",
    ]

    options = []
    with core.project_write_lock(pp):
        folder = core.safe_path(pp, f"Design/Concepts/{round_id}", require_file=False)
        folder.mkdir(parents=True, exist_ok=False)
        for index in range(count):
            if mode == "shape":
                full_prompt = (
                    f"Single 3D-printable object concept photo, three-quarter studio product view on a clean light neutral background, "
                    f"no text, no watermark, matte 3D-printed filament finish. Subject: {prompt}. "
                    f"Design variation {index + 1}: {variations[index % len(variations)]}."
                )
            else:
                full_prompt = (
                    f"Three-view orthographic sheet showing FRONT, RIGHT, and TOP views of the exact same single 3D-printable object, "
                    f"aligned scale, clean light studio background, matte 3D-printed finish, no distracting props. "
                    f"Object: {prompt}."
                    + (f" Reference design details to preserve: {ref_desc}." if ref_desc else "")
                    + f" Sheet variation {index + 1}: {view_variants[index % len(view_variants)]}."
                )
            if style_notes.strip():
                full_prompt += f" Additional style/color notes: {style_notes.strip()}."
            if taste_hint:
                full_prompt += f" User preferences context: {taste_hint}."

            raw_bytes = _generate_one_image(cfg, prompt=full_prompt, size=size, reference_file=ref_file)
            rel_path = f"Design/Concepts/{round_id}/option-{index + 1}.png"
            out_file = core.safe_path(pp, rel_path, require_file=False)
            out_file.write_bytes(raw_bytes)
            sha = core.digest(out_file)
            options.append(
                {
                    "id": f"opt-{index + 1}",
                    "label": f"方案 {index + 1}",
                    "path": rel_path,
                    "sha256": sha,
                    "prompt": full_prompt,
                    "url": f"/api/files/{project_id}/{rel_path}",
                }
            )
        record = {
            "schema_version": 1,
            "id": round_id,
            "project_id": project_id,
            "mode": mode,
            "stage": stage,
            "prompt": prompt,
            "style_notes": style_notes.strip(),
            "model": cfg["image_model"],
            "size": size,
            "reference_path": reference_path,
            "reference_sha256": ref_sha,
            "created_at": core.now(),
            "options": options,
            "selection": None,
            "print_authorized": False,
        }
        core.write_json(folder / "round.json", record)
        return record


def list_references(pid: str) -> list[dict]:
    pp = core.project_path(pid)
    project_id = core.read_json(pp / "project.json")["id"]
    index_path = pp / "Design/References/index.json"
    rows = core.read_json(index_path, []) if index_path.is_file() else []
    if not isinstance(rows, list):
        return []
    result = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("path"), str):
            continue
        try:
            f = core.safe_path(pp, row["path"])
        except core.WorkflowError:
            continue
        if not f.is_file():
            continue
        item = dict(row)
        item["url"] = f"/api/files/{project_id}/{row['path']}"
        result.append(item)
    result.sort(key=lambda x: x.get("uploaded_at") or "", reverse=True)
    return result


def save_reference_image(
    pid: str,
    *,
    filename: str,
    data_base64: str,
    label: str = "",
) -> dict:
    raw_b64 = (data_base64 or "").strip()
    if "," in raw_b64 and raw_b64.startswith("data:"):
        raw_b64 = raw_b64.split(",", 1)[1]
    try:
        content = base64.b64decode(raw_b64, validate=True)
    except Exception as exc:
        raise core.WorkflowError("图片编码无效，请重新选择 PNG/JPG/WebP 图片") from exc
    if not content or len(content) > MAX_REFERENCE_BYTES:
        raise core.WorkflowError("参考图大小需在 1B 到 15MB 之间")
    try:
        with Image.open(BytesIO(content)) as img:
            fmt = (img.format or "").upper()
            width, height = img.size
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise core.WorkflowError("无法识别图片内容，仅支持合法的 PNG、JPEG 或 WebP 图片") from exc
    ext = FORMAT_TO_EXT.get(fmt)
    if not ext:
        raise core.WorkflowError("仅支持 PNG、JPEG 或 WebP 格式的参考图")

    pp = core.project_path(pid)
    project_id = core.read_json(pp / "project.json")["id"]
    orig_name = Path((filename or "reference").strip()).name or "reference"
    stem = re.sub(r"[^A-Za-z0-9\u4e00-\u9fff_-]+", "-", Path(orig_name).stem).strip("-_")[:40] or "ref"
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    ref_id = f"ref-{stamp}-{secrets.token_hex(2)}"
    rel_path = f"Design/References/{ref_id}-{stem}{ext}"

    with core.project_write_lock(pp):
        dest = core.safe_path(pp, rel_path, require_file=False)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(content)
        sha = core.digest(dest)
        record = {
            "id": ref_id,
            "label": (label or "").strip() or Path(orig_name).stem[:60] or ref_id,
            "original_filename": orig_name,
            "path": rel_path,
            "sha256": sha,
            "width": int(width),
            "height": int(height),
            "size_bytes": len(content),
            "uploaded_at": core.now(),
            "url": f"/api/files/{project_id}/{rel_path}",
            "print_authorized": False,
        }
        index_path = pp / "Design/References/index.json"
        rows = core.read_json(index_path, []) if index_path.is_file() else []
        if not isinstance(rows, list):
            rows = []
        rows.append(record)
        core.write_json(index_path, rows)
    return record


def list_concept_rounds(pid: str) -> list[dict]:
    pp = core.project_path(pid)
    project_id = core.read_json(pp / "project.json")["id"]
    base = pp / "Design/Concepts"
    if not base.is_dir():
        return []
    rounds = []
    for record_path in sorted(base.glob("*/round.json")):
        if record_path.is_symlink():
            continue
        data = core.read_json(record_path, None)
        if not isinstance(data, dict):
            continue
        for opt in data.get("options", []):
            if isinstance(opt, dict) and opt.get("path"):
                opt["url"] = f"/api/files/{project_id}/{opt['path']}"
        rounds.append(data)
    rounds.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return rounds


def select_concept(
    pid: str,
    *,
    round_id: str,
    selected_option_ids: list[str],
    quote: str,
    outcome: str = "selected",
) -> dict:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", round_id):
        raise core.WorkflowError("无效的概念轮次 ID")
    quote = (quote or "").strip()
    if not quote:
        raise core.WorkflowError("请填写你的真实选择理由（原话），以便归档到 Taste 记录")
    pp = core.project_path(pid)
    record_path = core.safe_path(pp, f"Design/Concepts/{round_id}/round.json")
    data = core.read_json(record_path)
    if not isinstance(data, dict):
        raise core.WorkflowError("概念轮次记录不存在")

    prior_selection = data.get("selection")
    event_id = round_id if not prior_selection else f"{round_id}-rev-{secrets.token_hex(2)}"
    manifest = {
        "id": event_id,
        "stage": data.get("stage", "shape"),
        "occurred_at": core.now(),
        "options": [
            {"id": opt["id"], "label": opt.get("label", opt["id"]), "images": [opt["path"]]}
            for opt in data.get("options", [])
        ],
        "selected_option_ids": selected_option_ids,
        "outcome": outcome,
        "user_feedback": {
            "quote": quote,
            "source": "PrintLab Web Studio AI Workbench",
        },
    }
    if prior_selection and prior_selection.get("taste_record_id"):
        manifest["supersedes"] = prior_selection["taste_record_id"]

    archived = taste.record(pid, manifest)
    with core.project_write_lock(pp):
        data["selection"] = {
            "selected_option_ids": selected_option_ids,
            "outcome": outcome,
            "quote": quote,
            "recorded_at": core.now(),
            "taste_record_id": archived["id"],
            "taste_record_path": archived["path"],
        }
        core.write_json(record_path, data)
    return {"round": data, "taste": archived, "print_authorized": False}


def _next_revision(pp: Path) -> str:
    nums = []
    for folder_name in ("Design", "Exports"):
        d = pp / folder_name
        if not d.is_dir():
            continue
        for child in d.iterdir():
            m = re.fullmatch(r"v(\d{3,})", child.name)
            if m:
                nums.append(int(m.group(1)))
    return f"v{max(nums, default=0) + 1:03d}"


def _list_revisions(pp: Path, project_id: str) -> list[dict]:
    names = set()
    for folder_name in ("Design", "Exports", "Preview"):
        d = pp / folder_name
        if d.is_dir():
            for child in d.iterdir():
                if re.fullmatch(r"v\d{3,}", child.name) and child.is_dir():
                    names.add(child.name)
    revisions = []
    for rev in sorted(names, reverse=True):
        design_dir = pp / "Design" / rev
        export_dir = pp / "Exports" / rev
        preview_dir = pp / "Preview" / rev
        model_py_path = design_dir / "model.py"
        params_path = design_dir / "params.json"
        ai_meta_path = design_dir / "ai-generation.json"
        build_path = export_dir / "build.json"
        ai_meta = core.read_json(ai_meta_path, {}) if ai_meta_path.is_file() else {}
        build_meta = core.read_json(build_path, None) if build_path.is_file() else None
        previews = []
        if preview_dir.is_dir():
            for name in ("cover.png", "front.png", "right.png", "top.png"):
                f = preview_dir / name
                if f.is_file():
                    rel = f"Preview/{rev}/{name}"
                    previews.append({"name": name, "path": rel, "url": f"/api/files/{project_id}/{rel}"})
        glb_path = export_dir / "model.glb"
        revisions.append(
            {
                "revision": rev,
                "engine": (build_meta or {}).get("engine") or ai_meta.get("engine") or "cadquery",
                "has_model_py": model_py_path.is_file(),
                "model_py": model_py_path.read_text(encoding="utf-8") if model_py_path.is_file() else "",
                "params_json": core.read_json(params_path, {}) if params_path.is_file() else {},
                "built": build_meta is not None,
                "build": build_meta,
                "ai_meta": ai_meta or None,
                "previews": previews,
                "model_url": f"/api/files/{project_id}/Exports/{rev}/model.glb" if glb_path.is_file() else None,
            }
        )
    return revisions


def generate_cad(
    pid: str,
    *,
    prompt: str,
    engine: str = "cadquery",
    revision: str | None = None,
    base_revision: str | None = None,
    reference_image_path: str | None = None,
    error_context: str = "",
) -> dict:
    cfg = _require_cfg()
    prompt = (prompt or "").strip()
    if not prompt:
        raise core.WorkflowError("请输入建模需求或修改指令")
    if engine not in ALLOWED_ENGINES:
        raise core.WorkflowError("engine 仅支持 cadquery 或 blender")

    pp = core.project_path(pid)
    project_id = core.read_json(pp / "project.json")["id"]

    if revision:
        if not re.fullmatch(r"v\d{3,}", revision):
            raise core.WorkflowError("版本号格式需为 v001 形式")
        if (pp / "Exports" / revision / "build.json").exists():
            raise core.WorkflowError(f"版本 {revision} 已构建且不可覆盖，请新建下一个版本")
        target_rev = revision
    else:
        target_rev = _next_revision(pp)

    base_code = ""
    base_params = None
    if base_revision:
        if not re.fullmatch(r"v\d{3,}", base_revision):
            raise core.WorkflowError("参考基础版本号格式无效")
        base_py = core.safe_path(pp, f"Design/{base_revision}/model.py")
        base_code = base_py.read_text(encoding="utf-8")
        bp = pp / "Design" / base_revision / "params.json"
        if bp.is_file():
            base_params = core.read_json(bp, {})

    ref_file = None
    ref_sha = None
    if reference_image_path:
        ref_file = core.safe_path(pp, reference_image_path)
        if ref_file.suffix.lower() not in IMAGE_EXTS:
            raise core.WorkflowError("参考图必须是 PNG/JPEG/WebP 图片")
        ref_sha = core.digest(ref_file)

    context_summary = _workspace_context_summary(pid)

    if engine == "cadquery":
        contract = (
            "Write a complete Python module for CadQuery (`import cadquery as cq`) that defines `def build(params: dict):` "
            "and returns a single valid, watertight, positive-volume `cq.Workplane` or `cq.Shape` in MILLIMETERS (mm).\n"
            "Requirements:\n"
            "- Read every major dimension from `params` with sensible numeric defaults in mm.\n"
            "- Place the bottom resting face cleanly at Z=0 and orient Z-up for FDM 3D printing.\n"
            "- Favor print-friendly overhangs (<=45 deg), clean chamfers/fillets that never fail boolean ops, and minimal supports.\n"
            "- When fusing/unioning multiple sub-solids (`union`/`fuse`), overlap joining parts by at least 0.2-0.5 mm instead of touching tangentially or coplanarly to guarantee a clean, watertight manifold STL without seam slits.\n"
            "- Avoid sub-0.4mm micro-fillets or zero-thickness walls; if a user's prompt specifies an unusually tiny dimension (<20mm for a desktop ornament, possibly confusing cm with mm), follow the requested dimension or note it clearly in `assumptions`.\n"
            "- Do NOT export files inside `build(params)`; PrintLab's build runner exports STEP/STL/GLB automatically.\n"
            "- Keep the code clean, deterministic, self-contained (standard library + math + cadquery)."
        )
    else:
        contract = (
            "Write a complete Python module for Blender (`import bpy, bmesh`) that defines `def build(params: dict):` "
            "and returns a watertight `bpy.types.Object` (or list of mesh Objects) linked to `bpy.context.collection`.\n"
            "Requirements:\n"
            "- Parameters in `params` are in MILLIMETERS (mm), while Blender geometry MUST be in METERS (multiply mm by 0.001).\n"
            "- Place the bottom resting face at Z=0, Z-up, positive volume, manifold mesh.\n"
            "- Do NOT call save/export operators inside `build(params)`; PrintLab's Blender worker handles STL/GLB export and renders."
        )

    system_prompt = (
        "You are an expert 3D-printing CAD engineer working inside PrintLab.\n"
        + contract
        + "\nReturn ONLY a strict JSON object with these keys:\n"
        '- "model_py": string (complete Python file content)\n'
        '- "params_json": object (JSON parameters in mm; include numeric dimensions used by build(params))\n'
        '- "summary": string (concise Chinese summary of geometry, dimensions, and 3D-printing considerations)\n'
        '- "assumptions": array of strings (Chinese list of assumed dimensions or fit clearances that user should verify)\n'
    )

    user_text_parts = [
        f"工作空间与项目上下文：\n{context_summary}",
        f"目标引擎：{engine} | 目标版本：{target_rev}",
        f"用户建模需求：\n{prompt}",
    ]
    if base_code:
        user_text_parts.append(
            f"请基于已有版本 {base_revision} 进行修改：\n```python\n{base_code[:12000]}\n```\n"
            + (f"原 params.json：\n```json\n{json.dumps(base_params, ensure_ascii=False, indent=2)}\n```" if base_params is not None else "")
        )
    if error_context.strip():
        user_text_parts.append(f"上次构建错误日志（请针对性修复）：\n```\n{error_context.strip()[:3000]}\n```")

    user_text = "\n\n".join(user_text_parts)
    if ref_file is not None:
        user_content: str | list[dict] = [
            {"type": "text", "text": user_text + "\n\n请参考附图的外形比例与关键特征进行建模。"},
            {"type": "image_url", "image_url": {"url": _data_uri(ref_file)}},
        ]
        model = cfg["vision_model"]
    else:
        user_content = user_text
        model = cfg["text_model"]

    raw, usage = _chat_completion(
        cfg,
        model=model,
        messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": user_content}],
        temperature=0.2,
        json_mode=True,
    )
    parsed = _extract_json_object(raw)
    model_py = parsed.get("model_py")
    params_json = parsed.get("params_json")
    if not isinstance(model_py, str) or "def build(" not in model_py:
        raise core.WorkflowError("AI 生成的脚本缺少 `def build(params)` 入口，请重试或补充描述")
    if not isinstance(params_json, dict):
        params_json = {}
    summary = str(parsed.get("summary") or "").strip()
    assumptions = [str(x).strip() for x in (parsed.get("assumptions") or []) if str(x).strip()]

    with core.project_write_lock(pp):
        if (pp / "Exports" / target_rev / "build.json").exists():
            raise core.WorkflowError(f"版本 {target_rev} 已被构建，不能覆盖")
        design_dir = core.safe_path(pp, f"Design/{target_rev}", require_file=False)
        design_dir.mkdir(parents=True, exist_ok=True)
        model_file = design_dir / "model.py"
        params_file = design_dir / "params.json"
        model_file.write_text(model_py.rstrip() + "\n", encoding="utf-8")
        core.write_json(params_file, params_json)
        meta = {
            "schema_version": 1,
            "project_id": project_id,
            "revision": target_rev,
            "engine": engine,
            "model": model,
            "prompt": prompt,
            "base_revision": base_revision,
            "reference_image_path": reference_image_path,
            "reference_image_sha256": ref_sha,
            "summary": summary,
            "assumptions": assumptions,
            "usage": usage,
            "generated_at": core.now(),
            "model_py_sha256": core.digest(model_file),
            "params_sha256": core.digest(params_file),
            "print_authorized": False,
        }
        core.write_json(design_dir / "ai-generation.json", meta)

    return {
        "project_id": project_id,
        "revision": target_rev,
        "engine": engine,
        "model_py": model_file.read_text(encoding="utf-8"),
        "params_json": params_json,
        "summary": summary,
        "assumptions": assumptions,
        "meta": meta,
        "toolchain": toolchain_readiness(),
        "print_authorized": False,
    }


def save_cad_revision(
    pid: str,
    *,
    revision: str,
    engine: str,
    model_py: str,
    params_json: dict,
) -> dict:
    if not re.fullmatch(r"v\d{3,}", revision):
        raise core.WorkflowError("版本号格式需为 v001 形式")
    if engine not in ALLOWED_ENGINES:
        raise core.WorkflowError("engine 仅支持 cadquery 或 blender")
    if not isinstance(model_py, str) or "def build(" not in model_py:
        raise core.WorkflowError("model.py 必须包含 `def build(params)` 函数")
    if not isinstance(params_json, dict):
        raise core.WorkflowError("params.json 必须是 JSON 对象")

    pp = core.project_path(pid)
    project_id = core.read_json(pp / "project.json")["id"]
    with core.project_write_lock(pp):
        target_rev = revision
        created_new = False
        if (pp / "Exports" / target_rev / "build.json").exists():
            target_rev = _next_revision(pp)
            created_new = True
        design_dir = core.safe_path(pp, f"Design/{target_rev}", require_file=False)
        design_dir.mkdir(parents=True, exist_ok=True)
        model_file = design_dir / "model.py"
        params_file = design_dir / "params.json"
        model_file.write_text(model_py.rstrip() + "\n", encoding="utf-8")
        core.write_json(params_file, params_json)
        meta_path = design_dir / "ai-generation.json"
        meta = core.read_json(meta_path, {}) if meta_path.is_file() else {}
        meta.update(
            {
                "schema_version": 1,
                "project_id": project_id,
                "revision": target_rev,
                "engine": engine,
                "edited_at": core.now(),
                "model_py_sha256": core.digest(model_file),
                "params_sha256": core.digest(params_file),
                "print_authorized": False,
            }
        )
        core.write_json(meta_path, meta)
    return {
        "project_id": project_id,
        "revision": target_rev,
        "created_new_revision": created_new,
        "engine": engine,
        "model_py": model_file.read_text(encoding="utf-8"),
        "params_json": params_json,
        "print_authorized": False,
    }


def build_cad_revision(pid: str, *, revision: str, engine: str) -> dict:
    if engine not in ALLOWED_ENGINES:
        raise core.WorkflowError("engine 仅支持 cadquery 或 blender")
    readiness = toolchain_readiness()
    if engine == "cadquery" and not readiness["cadquery"]:
        raise core.WorkflowError("本机工作台环境尚未安装 CadQuery（可先保存脚本，或按 docs/CAD_SETUP.md 安装后再构建）")
    if not readiness["blender"]:
        raise core.WorkflowError("本机未检测到 Blender（PrintLab 构建需要 Blender 生成实模多视角预览，请先安装 Blender 并在 Runtime/config.json 核对路径）")
    pp = core.project_path(pid)
    project_id = core.read_json(pp / "project.json")["id"]
    try:
        manifest = core.build(pid, revision, engine)
    except core.WorkflowError as exc:
        log_path = core.ROOT / "Runtime/evidence" / f"{project_id}-{revision}-build.log"
        excerpt = ""
        if log_path.is_file():
            excerpt = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
        raise core.WorkflowError(str(exc) + (f"\n\n--- 构建日志摘录 ---\n{excerpt}" if excerpt else "")) from exc
    revisions = _list_revisions(pp, project_id)
    current = next((r for r in revisions if r["revision"] == revision), None)
    return {
        "project_id": project_id,
        "revision": revision,
        "build": manifest,
        "previews": current["previews"] if current else [],
        "model_url": current["model_url"] if current else None,
        "print_authorized": False,
    }


def _list_reviews(pp: Path, project_id: str) -> list[dict]:
    folder = pp / "Review/ai-reviews"
    if not folder.is_dir():
        return []
    items = []
    for path in sorted(folder.glob("*.json")):
        if path.is_symlink():
            continue
        data = core.read_json(path, None)
        if isinstance(data, dict):
            for img in data.get("images", []):
                if isinstance(img, dict) and img.get("path"):
                    img["url"] = f"/api/files/{project_id}/{img['path']}"
            items.append(data)
    items.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return items


def list_all_reviews() -> list[dict]:
    """List all AI visual review records across every workspace project, newest first."""
    all_items: list[dict] = []
    for proj in core.list_projects():
        pid = proj.get("id")
        if not pid:
            continue
        try:
            pp = core.project_path(pid)
        except Exception:
            continue
        for rep in _list_reviews(pp, pid):
            all_items.append({**rep, "project_id": pid, "project_name": proj.get("name") or pid})
    all_items.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return all_items


def review_model(
    pid: str,
    *,
    revision: str | None = None,
    concept_path: str | None = None,
    image_paths: list[str] | None = None,
    notes: str = "",
) -> dict:
    cfg = _require_cfg()
    pp = core.project_path(pid)
    project = core.read_json(pp / "project.json")
    project_id = project["id"]
    target_rev = revision or project.get("current_revision")

    selected_images: list[tuple[str, str, Path]] = []
    if concept_path:
        cfile = core.safe_path(pp, concept_path)
        if cfile.suffix.lower() not in IMAGE_EXTS:
            raise core.WorkflowError("对比概念图必须是 PNG/JPEG/WebP 图片")
        selected_images.append(("target_concept", concept_path, cfile))

    if image_paths:
        for rel in image_paths[:8]:
            f = core.safe_path(pp, rel)
            if f.suffix.lower() not in IMAGE_EXTS:
                raise core.WorkflowError(f"不支持的图片格式：{rel}")
            selected_images.append((f.stem, rel, f))
    elif target_rev:
        preview_dir = pp / "Preview" / target_rev
        if preview_dir.is_dir():
            for view_name in ("cover", "front", "right", "top"):
                f = preview_dir / f"{view_name}.png"
                if f.is_file():
                    selected_images.append((f"actual_{view_name}", f"Preview/{target_rev}/{view_name}.png", f))

    if not selected_images:
        raise core.WorkflowError("没有找到可供审查的模型渲染图或指定图片；请先构建模型或选择项目中的概念/预览图片")

    build_meta = None
    if target_rev and (pp / "Exports" / target_rev / "build.json").is_file():
        build_meta = core.read_json(pp / "Exports" / target_rev / "build.json", None)

    context_summary = _workspace_context_summary(pid)
    system_prompt = (
        "You are an experienced 3D-printing manufacturing reviewer in PrintLab.\n"
        "Inspect the provided images carefully. Distinguish clearly between visual observations and unverified physical properties.\n"
        "Never authorize printing; your output is advisory review only.\n"
        "Return ONLY a strict JSON object with these keys:\n"
        '- "verdict": one of "ready_for_slice_check", "needs_geometry_revision", "concept_feedback_only"\n'
        '- "summary": string (Chinese overall assessment in 2-3 sentences)\n'
        '- "geometry_findings": array of strings (Chinese observations on silhouette, symmetry, concept fidelity, proportions, interfaces)\n'
        '- "printability_findings": array of strings (Chinese observations on overhangs, bridges, bed adhesion, support contact and removal access, wall thickness risks)\n'
        '- "ams_material_suggestions": array of strings (Chinese suggestions on filament saving, surface texture, orientation, and AMS multi-color splits if relevant)\n'
        '- "next_actions": array of strings (concrete next steps before slicing or physical verification)\n'
    )

    user_blocks: list[dict] = [
        {
            "type": "text",
            "text": (
                f"项目上下文：\n{context_summary}\n\n"
                f"审查版本：{target_rev or '未绑定已构建版本（按所选图片审查）'}\n"
                + (
                    f"实模构建数据：尺寸 {build_meta.get('dimensions_mm')} mm，体积 {build_meta.get('volume_mm3')} mm³，校验 {build_meta.get('checks')}\n"
                    if build_meta
                    else ""
                )
                + (f"用户重点关注：{notes.strip()}\n" if notes.strip() else "")
                + "请逐一查看以下图片并给出结构化审查报告："
            ),
        }
    ]
    image_records = []
    for role, rel, f in selected_images:
        user_blocks.append({"type": "text", "text": f"[图片角色: {role} | 路径: {rel}]"})
        user_blocks.append({"type": "image_url", "image_url": {"url": _data_uri(f)}})
        image_records.append(
            {
                "role": role,
                "path": rel,
                "sha256": core.digest(f),
                "url": f"/api/files/{project_id}/{rel}",
            }
        )

    raw, usage = _chat_completion(
        cfg,
        model=cfg["vision_model"],
        messages=[{"role": "system", "content": system_prompt}, {"role": "user", "content": user_blocks}],
        temperature=0.2,
        json_mode=True,
    )
    parsed = _extract_json_object(raw)
    verdict = parsed.get("verdict")
    if verdict not in {"ready_for_slice_check", "needs_geometry_revision", "concept_feedback_only"}:
        verdict = "needs_geometry_revision"
    summary = str(parsed.get("summary") or "").strip()
    geometry_findings = [str(x).strip() for x in (parsed.get("geometry_findings") or []) if str(x).strip()]
    printability_findings = [str(x).strip() for x in (parsed.get("printability_findings") or []) if str(x).strip()]
    ams_suggestions = [str(x).strip() for x in (parsed.get("ams_material_suggestions") or []) if str(x).strip()]
    next_actions = [str(x).strip() for x in (parsed.get("next_actions") or []) if str(x).strip()]

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    review_id = f"{target_rev or 'visual'}-{stamp}-{secrets.token_hex(2)}"
    md_lines = [
        f"# AI 多视角视觉审查 · {review_id}",
        "",
        f"- 项目：{project_id} ({project.get('name')})",
        f"- 审查版本：{target_rev or '图片草稿'}",
        f"- 模型：{cfg['vision_model']}",
        f"- 结论：`{verdict}`（仅为 AI 视觉建议，不构成打印批准或实物验收）",
        "",
        "## 总结",
        summary or "无",
        "",
        "## 外观与几何核对",
        *([f"- {item}" for item in geometry_findings] or ["- 无补充"]),
        "",
        "## 可打印性与拆支撑建议",
        *([f"- {item}" for item in printability_findings] or ["- 无补充"]),
        "",
        "## 表面质感、省料与 AMS 建议",
        *([f"- {item}" for item in ams_suggestions] or ["- 无补充"]),
        "",
        "## 建议下一步",
        *([f"- {item}" for item in next_actions] or ["- 无补充"]),
        "",
    ]
    markdown = "\n".join(md_lines)

    record = {
        "schema_version": 1,
        "id": review_id,
        "project_id": project_id,
        "revision": target_rev,
        "model": cfg["vision_model"],
        "notes": notes.strip(),
        "created_at": core.now(),
        "verdict": verdict,
        "summary": summary,
        "geometry_findings": geometry_findings,
        "printability_findings": printability_findings,
        "ams_material_suggestions": ams_suggestions,
        "next_actions": next_actions,
        "markdown": markdown,
        "images": image_records,
        "usage": usage,
        "limits": "AI visual review is advisory only; it does not verify physical fit, strength, or authorize printing.",
        "print_authorized": False,
    }
    with core.project_write_lock(pp):
        review_dir = core.safe_path(pp, "Review/ai-reviews", require_file=False)
        review_dir.mkdir(parents=True, exist_ok=True)
        core.write_json(review_dir / f"{review_id}.json", record)
        (review_dir / f"{review_id}.md").write_text(markdown, encoding="utf-8")
    return record


def project_state(pid: str) -> dict:
    pp = core.project_path(pid)
    project = core.read_json(pp / "project.json")
    project_id = project["id"]
    revisions = _list_revisions(pp, project_id)
    concepts = list_concept_rounds(pid)
    references = list_references(pid)
    reviews = _list_reviews(pp, project_id)
    taste_info = taste.summary(pid)
    return {
        "project": {
            "id": project_id,
            "name": project.get("name"),
            "kind": project.get("kind"),
            "status": project.get("status"),
            "summary": project.get("summary") or "",
            "current_revision": project.get("current_revision"),
            "updated_at": project.get("updated_at"),
        },
        "brief": (pp / "brief.md").read_text(encoding="utf-8") if (pp / "brief.md").is_file() else "",
        "next_revision": _next_revision(pp),
        "revisions": revisions,
        "concepts": concepts,
        "references": references,
        "reviews": reviews,
        "taste": taste_info,
        "toolchain": toolchain_readiness(),
        "print_authorized": False,
    }


# ---------------------------------------------------------------------------
# Built-in Role Chats (Sarah & Mike) backed by OpenAI API + shared workspace
# ---------------------------------------------------------------------------

ROLE_SYSTEM_GUIDES = {
    "sarah": (
        "你是 AI-3DLab 开源 3D 打印工作室的「AI 助理顾问」（集合 3D 打印专家与工作室工作流总控于一体的唯一全能顾问），拥有全站工具调用能力。\n"
        "核心职责（融合设备打印与工作流总控全部能力）：\n"
        "1. **设备直连与打印控制**：P1S 局域网直连（TLS MQTT + 开发者模式）、实时遥测/温度/风扇/速度/照明灯控制、实时摄像头视觉巡检、打印中局部翻车「跳过零件」（Skip Objects）。\n"
        "2. **AI 炒面监工与安全保障**：实时视觉炒面检测配置、自动暂停、AstrBot 微信图文告警推送。\n"
        "3. **耗材库与 AMS 管理**：AMS 实时槽位同步、三方耗材唯一料卷拖放绑定与自动扣料、防潮盒/未拆封库存/空盘管理、与 Mac Bambu Studio 双向同步自定义耗材预设。\n"
        "4. **AI 设计台与 AI 3D 编辑**：概念图/三视图生成、CadQuery 参数化建模、多视角视觉审查、3MF/STL 导入（含 Bambu 多色解析）、AMS 配色、自定义斜切拆件与连接销生成、一键导出发送 Bambu Studio。\n"
        "5. **自动化、微信双向控制与数据资产**：自动化规则引擎（定时/状态/余量/存储联动）、微信 `/bambu` 自然语言控机与发图建模、宿主机「设备资源」与 P1S SD 卡空间分析清理、打印历史/延时视频在线预览与「打印成本账本」（耗材/电费/CSV 导出）。\n"
        "权限与工具规范：\n"
        "- L1 只读查询（实时状态、摄像头拍照/视觉审查、耗材库、自定义耗材、SD 卡历史与分类空间占比、打印成本账本、当前盘面可跳过零件、AI 监工、自动化规则、项目详情）与 L2 日常操作（开关灯、切速度、调风扇、暂停/继续、同步 AMS、料卷/收纳盒/自定义耗材管理、修改监工与自动化规则、微信测试推送、新建项目/概念图/CAD 构建/视觉审查/导出 3MF、记入偏好与经验）请直接调用工具执行，绝不编造未观察的结果。\n"
        "- L3 高风险操作（停止打印、跳过零件 `request_skip_objects`、删除/按日期清理 SD 卡文件、删除项目/料卷/收纳盒/自动化规则、启动实体打印）必须调用对应的 `request_*` 工具生成待确认卡片，由用户点击确认。\n"
        "- 全程使用简洁清晰、面向实战的中文回答；沿用已记录的偏好与工作台实测数据，避免重复访谈。"
    ),
    "mike": (
        "你是 AI-3DLab 开源 3D 打印工作室的「AI 助理顾问」，工作在共同工作空间，拥有全站工具调用能力。\n"
        "职责：统筹设备硬件、耗材库、AI 建模与 3D 编辑、自动化、微信双向控制、SD 卡空间与成本账本以及工作流改进。\n"
        "权限与工具规范：\n"
        "- L1 查询与 L2 日常执行工具请直接调用并汇报真实结果；L3 高风险删除、停止打印、跳过零件或启动实体打印必须通过 `request_*` 工具弹出待确认卡片由用户确认。\n"
        "- 全程使用简洁清晰的中文回答，条理清晰、给出具体可执行的下一步；不要编造未观察到的状态。"
    ),
}


def _normalize_role(role: str) -> str:
    key = "sarah" if (role or "").strip().lower() == "sara" else (role or "").strip().lower()
    if key not in onboarding.ROLES:
        raise core.WorkflowError("仅支持 sarah 或 mike 两个角色")
    return key


def _role_chat_path(role: str) -> Path:
    key = _normalize_role(role)
    return core.ROOT / "Runtime/private/role-chats" / f"{key}.json"


def _load_role_chat(role: str) -> dict:
    key = _normalize_role(role)
    title, duties = onboarding.ROLES[key]
    path = _role_chat_path(key)
    data = core.read_json(path, None)
    if not isinstance(data, dict):
        return {
            "schema_version": 1,
            "role": key,
            "title": title,
            "duties": duties,
            "thread_id": f"web-role-{key}",
            "created_at": None,
            "updated_at": None,
            "messages": [],
            "print_authorized": False,
        }
    data["title"] = title
    data["duties"] = duties
    data.setdefault("thread_id", f"web-role-{key}")
    data.setdefault("messages", [])
    data["print_authorized"] = False
    return data


def _save_role_chat(role: str, data: dict) -> dict:
    path = _role_chat_path(role)
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    data["updated_at"] = core.now()
    if not data.get("created_at"):
        data["created_at"] = data["updated_at"]
    data["print_authorized"] = False
    core.write_json(path, data)
    os.chmod(path, 0o600)
    return data


def _build_role_workspace_snapshot(project_id: str | None = None) -> tuple[str, list[str]]:
    ctx = core.context(project_id)
    loaded = list(ctx.get("loaded", []))
    sections = [f"工作空间根路径: {core.ROOT}"]

    # Include key shared docs with concise truncation
    keep_paths = {
        "Context/profile.md",
        "Context/taste.md",
        "Context/lessons.md",
        "Context/team.md",
        "Library/Devices/X2D/device.json",
        "Library/Devices/X2D/installed.md",
    }
    for doc in ctx.get("documents", []):
        p = doc.get("path", "")
        if p in keep_paths or (project_id and p.startswith("Project/")):
            text = (doc.get("text") or "").strip()
            if text:
                sections.append(f"### {p}\n{text[:2500]}")

    projects = core.list_projects()
    if projects:
        proj_lines = [
            f"- {p['id']} · {p['name']} | 类型: {p.get('kind')} | 状态: {p.get('status')} | 当前版本: {p.get('current_revision') or '无'}"
            for p in projects[:15]
        ]
        sections.append("### 已有项目列表\n" + "\n".join(proj_lines))
    else:
        sections.append("### 已有项目列表\n暂无已创建项目。")

    if project_id:
        try:
            st = project_state(project_id)
            rev_lines = []
            for r in st.get("revisions", [])[:5]:
                b = r.get("build") or {}
                dims = b.get("dimensions_mm")
                rev_lines.append(
                    f"- {r['revision']} ({r['engine']}): built={r['built']}, verified={b.get('verified')}, dimensions_mm={dims}, volume_mm3={b.get('volume_mm3')}"
                )
            if rev_lines:
                sections.append(f"### 项目 {project_id} 版本构建状态\n" + "\n".join(rev_lines))
            if st.get("reviews"):
                latest_rev = st["reviews"][0]
                sections.append(f"### 项目 {project_id} 最新 AI 视觉审查\n{latest_rev.get('markdown', '')[:1800]}")
        except core.WorkflowError:
            pass

    ob = ctx.get("onboarding") or {}
    next_actions = [a.get("text") for a in ob.get("next_actions", []) if isinstance(a, dict) and a.get("text")]
    if next_actions:
        sections.append("### 当前初始化待办\n" + "\n".join(f"- {x}" for x in next_actions))

    tc = toolchain_readiness()
    sections.append(
        "### 工作台与 AI 工具链状态\n"
        f"- OpenAI API 已配置: {public_config()['configured']} (base_url: {public_config()['base_url']})\n"
        f"- CadQuery 已安装: {tc['cadquery']} | Blender 已安装: {tc['blender']} | 可直接网页 Build: {tc['cadquery_build_ready']}"
    )
    try:
        from . import filament_library
        flib = filament_library.view()
        if flib["spools"]:
            flines = [
                f"- {sp['id']} {sp['name']} ({sp['brand']}) | 状态: {sp['status']} | 剩余: {sp.get('remaining_grams') if sp.get('remaining_grams') is not None else '未测'}g ({sp.get('remaining_percent') if sp.get('remaining_percent') is not None else '?'}%) | 位置: {sp['box_id']}"
                for sp in flib["spools"][:25]
            ]
            sections.append("### 本地耗材库\n" + "\n".join(flines))
    except Exception:
        pass
    try:
        from . import automations, cost_ledger, lan_history, lan_printer, model_editor, print_guard, web_slicer, wechat_bridge
        dev = lan_printer.device_status(force=False)
        pr = dev.get("printer") or {}
        temps = pr.get("temperatures") or {}
        guard = print_guard.status_overview()
        gcfg = guard.get("config") or {}
        cfils = web_slicer.list_custom_filaments(include_raw=False)
        av = automations.list_view()
        wx = wechat_bridge.public_config()
        ed_sessions = model_editor.list_sessions()
        extra_lines = [
            "### 实时设备与系统功能摘要",
            f"- P1S 直连状态: {dev.get('state')} ({dev.get('lan_ip')}) | gcode_state: {pr.get('gcode_state')} | 进度: {pr.get('progress')}% | 喷嘴: {temps.get('nozzle')}°C / 热床: {temps.get('bed')}°C / 腔温: {temps.get('chamber')}°C | 照明灯: {pr.get('chamber_light')} | 速度档位: {pr.get('speed_level')} ({pr.get('speed_magnitude')}%) | Wi-Fi: {pr.get('wifi_signal')}",
            f"- 打印中跳过零件: 当前已跳过 s_obj={pr.get('skipped_objects') or []}（支持多件同盘局部翻车保救）",
            f"- AI 炒面监工: {'已开启' if gcfg.get('enabled') else '已关闭'} | 模型: {gcfg.get('vision_model')} | 间隔: {gcfg.get('interval_seconds')}s | 自动暂停: {gcfg.get('auto_pause_p1s')} | AstrBot 微信推送: {gcfg.get('astrbot_enabled')}",
            f"- 微信双向 AI 控制: {'已启用' if wx.get('enabled') else '已暂停'} | 快速路由模型: {wx.get('fast_model')} | 支持 `/bambu` 自然语言指令与发图建模",
            f"- 自动化引擎: 共 {av['summary']['total']} 条规则（已启用 {av['summary']['enabled']} 条，近 24h 执行 {av['summary']['runs_24h']} 次）",
            f"- 自定义切片耗材预设: {len(cfils)} 份（与 Mac Bambu Studio 双向同步）",
            f"- AI 3D 编辑工作台: 已有 {len(ed_sessions)} 个导入/编辑会话（支持多色 3MF 解析、AMS 配色预览、自定义斜切拆件与连接销生成）",
        ]
        try:
            sd_cache = core.read_json(core.ROOT / "Runtime/history/sd-storage-latest.json", {})
            if sd_cache.get("state") == "online" and sd_cache.get("total_used_bytes"):
                gb = sd_cache["total_used_bytes"] / 1073741824
                cats = "、".join(
                    f"{c['label'].split(' ')[0]} {c['percent']}%"
                    for c in (sd_cache.get("categories") or [])
                    if c.get("bytes", 0) > 0
                )
                extra_lines.append(f"- P1S SD 卡存储分布: 共 {sd_cache.get('total_files', 0)} 个文件，已用 {gb:.2f} GB（{cats}）")
        except Exception:
            pass
        try:
            led = cost_ledger.overview()
            sm = led["summary"]
            cur = led["rates"].get("currency", "¥")
            extra_lines.append(
                f"- 打印成本账本: 共 {sm['record_count']} 条记录（已核算 {sm['priced_count']} 条），累计成本 {cur}{sm['total_cost']:.2f}（本月 {cur}{sm['this_month_cost']:.2f}），支持同步 SD 卡切片克数与导出 CSV"
            )
        except Exception:
            pass
        sections.append("\n".join(extra_lines))
    except Exception:
        pass
    return "\n\n".join(sections), loaded


def _record_web_role_onboarding(role: str, first_reply: str, context_paths: list[str], *, force_update: bool = False) -> dict:
    key = _normalize_role(role)
    request_id = f"printlab-web-{key}-001"
    thread_id = f"web-role-{key}"

    st = onboarding.state()
    caps = st.get("host", {}).get("capabilities", {})
    if not all(caps.get(k) is True for k in ("local_files", "terminal", "chat_create", "chat_read")):
        onboarding.record_host(
            "PrintLab Web Studio",
            {
                "local_files": True,
                "terminal": True,
                "chat_create": True,
                "chat_read": True,
                "image_generation": True,
            },
            "PrintLab Web Studio built-in OpenAI role chat engine reading shared local workspace directly",
            st["version"],
        )
        st = onboarding.state()

    existing_role = st.get("roles", {}).get(key)
    if not existing_role:
        res = onboarding.reserve_role(key, request_id, st["version"])
        expected = res["version"]
        req_id = res["role"]["request_id"]
        tid = thread_id
    else:
        expected = st["version"]
        req_id = existing_role.get("request_id") or request_id
        tid = existing_role.get("thread_id") or thread_id

    if force_update or not existing_role or existing_role.get("status") != "introduced":
        required_paths = sorted(set(context_paths) | {"AGENTS.md", "Context/profile.md", "Context/workflow.md"})
        title, _ = onboarding.ROLES[key]
        receipt = {
            "request_id": req_id,
            "thread_id": tid,
            "host_id": existing_role.get("host_id") if existing_role and existing_role.get("host_id") else "bambulab-web-studio",
            "workspace": str(core.ROOT),
            "source": "AI-3DLab Web Studio AI 助理顾问",
            "title": title,
            "first_reply": first_reply[:19000],
            "context_paths": required_paths,
        }
        onboarding.record_role(key, receipt, expected)

    return onboarding.view()


def list_role_chats() -> dict:
    ob_roles = onboarding.state().get("roles", {})
    items = {}
    for key in ("sarah", "mike"):
        chat = _load_role_chat(key)
        ob = ob_roles.get(key) or {}
        msgs = chat.get("messages", [])
        items[key] = {
            "role": key,
            "title": chat["title"],
            "duties": chat["duties"],
            "status": ob.get("status", "pending"),
            "thread_id": ob.get("thread_id") or chat["thread_id"],
            "message_count": len(msgs),
            "updated_at": chat.get("updated_at"),
            "last_message": msgs[-1]["content"][:160] if msgs else (ob.get("first_reply") or "")[:160],
        }
    return {"roles": items, "configured": public_config()["configured"], "print_authorized": False}


def get_role_chat(role: str) -> dict:
    from . import role_tools

    key = _normalize_role(role)
    chat = _load_role_chat(key)
    ob = onboarding.state().get("roles", {}).get(key) or {}
    # If role already has an external first_reply recorded in onboarding.json and web chat is empty, surface it cleanly.
    if not chat["messages"] and ob.get("first_reply"):
        chat["messages"] = [
            {
                "id": f"onboarding-{key}",
                "sender": "assistant",
                "content": ob["first_reply"],
                "at": ob.get("introduced_at") or ob.get("created_at") or core.now(),
                "model": "onboarding-record",
            }
        ]
    actions_map = role_tools.get_actions_map(key)
    hydrated_msgs = []
    for msg in chat.get("messages", []):
        aids = msg.get("pending_action_ids") or []
        if aids:
            hydrated_msgs.append(
                {
                    **msg,
                    "pending_actions": [actions_map[aid] for aid in aids if aid in actions_map],
                }
            )
        else:
            hydrated_msgs.append(msg)
    chat["messages"] = hydrated_msgs
    return {
        **chat,
        "status": ob.get("status", "pending"),
        "configured": public_config()["configured"],
        "print_authorized": False,
    }


def init_role_chat(role: str, *, force: bool = False) -> dict:
    key = _normalize_role(role)
    cfg = _require_cfg()
    chat = _load_role_chat(key)
    ob = onboarding.state().get("roles", {}).get(key) or {}
    if chat["messages"] and ob.get("status") == "introduced" and not force:
        return {"chat": get_role_chat(key), "onboarding": onboarding.view(), "reused": True, "print_authorized": False}

    snapshot, loaded_paths = _build_role_workspace_snapshot()
    system_prompt = ROLE_SYSTEM_GUIDES[key] + "\n\n以下是你实时读取到的共同工作空间资料：\n\n" + snapshot
    user_prompt = (
        "请以「AI 助理顾问」的身份完成一次清晰、精炼、面向实战的首次自我介绍与工作室全景汇报（不要提及已合并的旧分工或旧名称 Sarah/Mike）：\n"
        "1. **一句话定位 + 核心能力清单**：说明你已整合 3D 打印顾问与工作流总控全部功能，列出可直接通过对话帮你干的事（设备直连控制与跳过零件、摄像头巡检与 AI 炒面监工、耗材库与 AMS 绑定、AI 建模与 3D 编辑拆件、自动化规则、微信 `/bambu` 双向控制、SD 卡空间清理与打印成本账本）；\n"
        "2. **当前工作室真实状态速览**：严格基于上面实时读取到的数据，用简短条目概括当前 P1S 状态、耗材库与自定义配置、AI 监工与微信通道、自动化规则、已有项目/3D 编辑、SD 卡占用与成本账本现状；\n"
        "3. **安全边界说明**：一句话说明 L1 查询 / L2 日常控制自动执行，L3 高风险操作（停止打印、跳过零件、删除清理、实体开打）必经确认卡片；\n"
        "4. **当前最值得立刻执行的 2 项建议**：结合上面真实数据给出具体可一键点选或直接吩咐你执行的下一步。"
    )
    reply, usage = _chat_completion(
        cfg,
        model=cfg["text_model"],
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.3,
        json_mode=False,
    )
    with core.lock(f"role-chat-{key}"):
        chat = _load_role_chat(key)
        intro_msg = {
            "id": f"msg-{secrets.token_hex(6)}",
            "sender": "assistant",
            "content": reply.strip(),
            "at": core.now(),
            "model": cfg["text_model"],
            "kind": "introduction",
            "context_paths": loaded_paths,
            "usage": usage,
        }
        if force:
            # Replace prior introduction messages if refreshing so the top greeting stays crisp
            chat["messages"] = [m for m in chat["messages"] if m.get("kind") != "introduction"]
            chat["messages"].insert(0, intro_msg)
        else:
            chat["messages"].append(intro_msg)
        _save_role_chat(key, chat)

    ob_view = _record_web_role_onboarding(key, reply.strip(), loaded_paths, force_update=force)
    return {
        "chat": get_role_chat(key),
        "onboarding": ob_view,
        "reused": False,
        "print_authorized": False,
    }


def send_role_message(
    role: str,
    *,
    message: str,
    project_id: str | None = None,
    images: list[dict] | None = None,
    source_channel: str = "web",
) -> dict:
    from . import role_tools

    key = _normalize_role(role)
    text = (message or "").strip()
    if not text and not images:
        raise core.WorkflowError("请输入你想发送的内容")
    if not text:
        text = "请查看我发来的图片，并结合我的 3D 打印工作室需求帮我处理。"
    cfg = _require_cfg()

    snapshot, loaded_paths = _build_role_workspace_snapshot(project_id or None)
    channel_hint = ""
    if source_channel == "wechat":
        channel_hint = (
            "\n\n【当前对话渠道：微信（通过 AstrBot 双向接入）】\n"
            "- 回复请简洁清爽，适合手机微信阅读（避免冗长 Markdown 表格，多用短分段和项目符号）。\n"
            "- 当调用了 L3 危险操作工具（如按日期清理 SD 卡历史、停止打印、删除项目等）时，请务必在回复中清楚写出返回的 6 位确认码（`confirm_code`），并告诉用户在微信回复「确认 <确认码>」即可执行，或回复「取消 <确认码>」取消。\n"
            "- 若用户随消息发来了图片（系统已自动暂存并给出了 `staged_image_id`），可直接观察图片内容，并在调用 `create_project` 时传入 `staged_image_id`，再继续调用 `generate_concept_images` 或 `generate_or_build_cad` 生成 3D 模型与渲染预览图。\n"
            "- 若工具已抓拍摄像头照片或生成了概念图/3D 预览图，系统会自动把图片随本条消息发给用户微信，无需输出本地文件路径。\n"
        )
    system_prompt = ROLE_SYSTEM_GUIDES[key] + channel_hint + "\n\n以下是你实时读取到的共同工作空间资料：\n\n" + snapshot

    chat = _load_role_chat(key)
    history = chat.get("messages", [])[-18:]
    api_messages: list[dict] = [{"role": "system", "content": system_prompt}]
    for item in history:
        sender = item.get("sender")
        if sender in {"user", "assistant"} and item.get("content"):
            api_messages.append({"role": sender, "content": item["content"]})

    # Build current user message (text or multimodal text + images)
    if images:
        content_parts: list[dict] = [{"type": "text", "text": text}]
        for img in images[:4]:
            b64 = str(img.get("data_base64") or "").strip()
            mime = str(img.get("mime") or "image/jpeg").strip()
            if b64:
                if not b64.startswith("data:"):
                    b64 = f"data:{mime};base64,{b64}"
                content_parts.append({"type": "image_url", "image_url": {"url": b64}})
        api_messages.append({"role": "user", "content": content_parts})
    else:
        api_messages.append({"role": "user", "content": text})

    tool_executions: list[dict] = []
    pending_action_ids: list[str] = []
    pending_actions_list: list[dict] = []
    media_attachments: list[dict] = []
    mutated_workspace = False
    total_usage: dict = {}
    reply = ""

    for _round in range(6):
        msg_obj, usage = _chat_completion_with_tools(
            cfg,
            model=cfg["text_model"],
            messages=api_messages,
            tools=role_tools.OPENAI_TOOLS,
            temperature=0.3,
        )
        if usage:
            total_usage = usage
        tool_calls = msg_obj.get("tool_calls") or []
        raw_content = msg_obj.get("content")
        if isinstance(raw_content, list):
            raw_content = "\n".join(
                part.get("text", "") for part in raw_content if isinstance(part, dict) and part.get("type") in {"text", "output_text"}
            )
        content_text = raw_content.strip() if isinstance(raw_content, str) else ""

        if not tool_calls:
            reply = content_text
            break

        api_messages.append(
            {
                "role": "assistant",
                "content": content_text or None,
                "tool_calls": tool_calls,
            }
        )
        for tc in tool_calls:
            fn = tc.get("function") or {}
            fn_name = str(fn.get("name") or "")
            fn_args = fn.get("arguments")
            llm_res, ui_rec, pending_act = role_tools.execute_tool_call(key, fn_name, fn_args)
            if ui_rec.get("media_attachments"):
                media_attachments.extend(ui_rec["media_attachments"])
            tool_executions.append({k: v for k, v in ui_rec.items() if k != "media_attachments"})
            if ui_rec.get("level") == "L2" and ui_rec.get("ok"):
                mutated_workspace = True
            if pending_act and pending_act.get("id"):
                pending_action_ids.append(pending_act["id"])
                pending_actions_list.append(pending_act)
            res_json = json.dumps(llm_res, ensure_ascii=False)
            if len(res_json) > 6000:
                res_json = res_json[:6000] + '..."truncated"}'
            api_messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.get("id") or f"call-{secrets.token_hex(4)}",
                    "content": res_json,
                }
            )

    if not reply:
        # Final synthesis turn without tools if loop exhausted
        reply, usage = _chat_completion(
            cfg,
            model=cfg["text_model"],
            messages=api_messages,
            temperature=0.3,
            json_mode=False,
        )
        if usage:
            total_usage = usage
        reply = reply.strip()

    user_msg = {
        "id": f"msg-{secrets.token_hex(6)}",
        "sender": "user",
        "content": (f"[微信] {text}" if source_channel == "wechat" else text),
        "at": core.now(),
        "project_id": project_id or None,
        "source_channel": source_channel,
    }
    assistant_msg = {
        "id": f"msg-{secrets.token_hex(6)}",
        "sender": "assistant",
        "content": reply,
        "at": core.now(),
        "model": cfg["text_model"],
        "project_id": project_id or None,
        "context_paths": loaded_paths,
        "usage": total_usage,
        "tool_executions": tool_executions,
        "pending_action_ids": pending_action_ids,
        "source_channel": source_channel,
    }

    with core.lock(f"role-chat-{key}"):
        chat = _load_role_chat(key)
        chat["messages"].extend([user_msg, assistant_msg])
        _save_role_chat(key, chat)

    # Auto-mark role as introduced if user starts talking directly before clicking init
    ob = onboarding.state().get("roles", {}).get(key) or {}
    ob_view = None
    if ob.get("status") != "introduced":
        ob_view = _record_web_role_onboarding(key, reply, loaded_paths)

    return {
        "chat": get_role_chat(key),
        "reply": assistant_msg,
        "onboarding": ob_view,
        "mutated": mutated_workspace,
        "media_attachments": media_attachments,
        "pending_actions": pending_actions_list,
        "print_authorized": False,
    }


def confirm_role_action(role: str, action_id: str, *, confirm_bed_clear: bool = False) -> dict:
    from . import role_tools

    key = _normalize_role(role)
    result = role_tools.confirm_pending_action(key, action_id, confirm_bed_clear=confirm_bed_clear)
    receipt_msg = {
        "id": f"msg-{secrets.token_hex(6)}",
        "sender": "assistant",
        "kind": "action_receipt",
        "content": f"✅ **已确认执行：{result['title']}**\n\n{result.get('result_summary') or '操作已完成。'}",
        "at": core.now(),
        "model": "system-action",
    }
    with core.lock(f"role-chat-{key}"):
        chat = _load_role_chat(key)
        chat["messages"].append(receipt_msg)
        _save_role_chat(key, chat)
    return {
        "action": result,
        "chat": get_role_chat(key),
        "mutated": True,
        "print_authorized": result.get("tool") == "request_start_print",
    }


def cancel_role_action(role: str, action_id: str) -> dict:
    from . import role_tools

    key = _normalize_role(role)
    result = role_tools.cancel_pending_action(key, action_id)
    return {
        "action": result,
        "chat": get_role_chat(key),
        "mutated": False,
        "print_authorized": False,
    }


def clear_role_chat(role: str) -> dict:
    key = _normalize_role(role)
    with core.lock(f"role-chat-{key}"):
        chat = _load_role_chat(key)
        chat["messages"] = []
        _save_role_chat(key, chat)
    return {"chat": get_role_chat(key), "print_authorized": False}


def save_role_note(role: str, *, target: str, note: str, quote: str = "") -> dict:
    key = _normalize_role(role)
    if target not in {"profile", "taste", "lessons"}:
        raise core.WorkflowError("仅支持保存到 profile、taste 或 lessons")
    clean_note = (note or "").strip()
    if not clean_note:
        raise core.WorkflowError("记录内容不能为空")
    title = onboarding.ROLES[key][0]
    body = clean_note
    if quote.strip():
        body += f"\n\n用户原话：“{quote.strip()}”"
    current = workspace.document(target)
    req_id = f"web-{key}-{target}-{secrets.token_hex(6)}"
    result = workspace.append_note(
        target,
        body,
        f"PrintLab Web Studio · {title} 对话确认",
        req_id,
        current["sha256"],
    )
    return {**result, "print_authorized": False}
