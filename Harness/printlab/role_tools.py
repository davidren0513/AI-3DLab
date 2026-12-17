"""Full-site OpenAI Function Calling toolset for Sarah & Mike role chats.

Three-tier permission model:
- L1 (Read-only): Auto-executed immediately (telemetry, camera vision, library, history, projects, guard).
- L2 (Routine controls & config): Auto-executed with structured UI receipts (LED, speed, fans, pause/resume,
  filament CRUD/drag-move, custom filament sync, print guard config/check/push, AI design/CAD/review, 3MF export).
- L3 (High-risk / destructive / physical print start): NEVER auto-executed. Creates a persisted pending
  confirmation card (`Runtime/private/role-pending-actions.json`, 0600) requiring explicit user click in UI.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import secrets
from pathlib import Path
from urllib.parse import quote

from . import (
    automations,
    core,
    cost_ledger,
    filament_library,
    lan_camera,
    lan_history,
    lan_printer,
    print_guard,
    print_workflow,
    project_delete,
    web_slicer,
)

PENDING_TTL_SECONDS = 30 * 60

TOOL_META: dict[str, tuple[str, str]] = {
    # L1
    "get_printer_status": ("L1", "查询 P1S 实时状态"),
    "capture_camera_snapshot": ("L1", "抓拍 P1S 摄像头实时照片"),
    "inspect_camera_snapshot": ("L1", "查看 P1S 摄像头实时画面"),
    "get_filament_library": ("L1", "查询耗材库与 AMS 装料"),
    "get_custom_filaments": ("L1", "查询自定义耗材配置"),
    "get_print_history": ("L1", "查询 SD 卡打印历史与延时摄影"),
    "get_sd_storage_summary": ("L1", "统计 P1S SD 卡分类存储占用"),
    "get_cost_ledger_overview": ("L1", "查询打印成本账本汇总"),
    "get_skip_objects_status": ("L1", "查询当前打印盘零件与跳过状态"),
    "get_print_guard_status": ("L1", "查询 AI 炒面监工状态"),
    "get_project_detail": ("L1", "查询项目详情与版本状态"),
    "list_automations": ("L1", "查询自动化规则与执行日志"),
    # L2
    "set_chamber_light": ("L2", "开关机箱照明灯"),
    "set_print_speed": ("L2", "切换打印速度档位"),
    "set_fan_speed": ("L2", "调节打印机风扇转速"),
    "pause_or_resume_print": ("L2", "暂停 / 继续当前打印"),
    "sync_ams_filaments": ("L2", "同步 AMS 耗材到耗材库"),
    "manage_filament_spool": ("L2", "更新耗材库料卷"),
    "create_filament_box": ("L2", "新建耗材收纳盒"),
    "save_custom_filament_profile": ("L2", "保存自定义耗材配置"),
    "update_print_guard_config": ("L2", "修改 AI 炒面监工配置"),
    "run_print_guard_check_now": ("L2", "立即执行一次 AI 监工检测"),
    "send_astrbot_test_push": ("L2", "发送微信告警测试推送"),
    "create_project": ("L2", "新建作品项目"),
    "generate_concept_images": ("L2", "生成 AI 概念图 / 三视图"),
    "generate_or_build_cad": ("L2", "生成并构建 3D CAD 模型"),
    "run_visual_review": ("L2", "运行 AI 多视角视觉审查"),
    "export_project_3mf": ("L2", "导出 3MF（发送到 Bambu Studio）"),
    "save_workspace_note": ("L2", "记入共同偏好或经验"),
    "upsert_automation_rule": ("L2", "新建或修改自动化规则"),
    "test_automation_rule": ("L2", "立即试跑一条自动化规则"),
    # L3
    "request_stop_print": ("L3", "申请停止当前打印"),
    "request_delete_history_items": ("L3", "申请删除 SD 卡历史/延时视频"),
    "request_cleanup_history_before": ("L3", "申请按日期清理 SD 卡历史与延时视频"),
    "request_delete_project": ("L3", "申请删除作品项目"),
    "request_delete_filament_spool": ("L3", "申请删除耗材料卷/空盘"),
    "request_delete_filament_box": ("L3", "申请删除耗材收纳盒"),
    "request_delete_automation_rule": ("L3", "申请删除自动化规则"),
    "request_skip_objects": ("L3", "申请跳过当前打印盘零件"),
    "request_start_print": ("L3", "申请发送实体打印"),
}


def _fn(name: str, description: str, properties: dict, required: list[str] | None = None) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required or [],
            },
        },
    }


OPENAI_TOOLS: list[dict] = [
    # ---- L1: Read-only queries ----
    _fn(
        "get_printer_status",
        "读取 P1S 打印机实时状态（温度、目标温度、腔温、进度、层数、机箱照明灯、打印速度档位、三路风扇转速、Wi-Fi、SD 卡、HMS 故障与 AMS 槽位）。",
        {"force": {"type": "boolean", "description": "是否绕过缓存强制实时拉取，默认 false"}},
    ),
    _fn(
        "capture_camera_snapshot",
        "直接抓拍 P1S 打印机实时监控摄像头照片并发送给用户查看（无需 AI 审查时优先用此工具，速度更快）。",
        {"caption": {"type": "string", "description": "图片配文说明（可选）"}},
    ),
    _fn(
        "inspect_camera_snapshot",
        "抓拍 P1S 当前实时监控摄像头画面并用视觉模型观察热床、喷头与模型打印情况，同时附带实拍图。",
        {"question": {"type": "string", "description": "希望重点观察的问题，如热床是否干净、首层是否翘边或炒面"}},
    ),
    _fn(
        "get_filament_library",
        "读取本地耗材库全部收纳盒（AMS、防潮盒、未拆封库存、空盘区）和所有耗材料卷的材质、颜色、余量与位置。",
        {},
    ),
    _fn(
        "get_custom_filaments",
        "读取已同步的自定义切片耗材配置文件（与 Mac Bambu Studio 双向同步）。",
        {},
    ),
    _fn(
        "get_print_history",
        "读取 P1S SD 卡打印历史（/cache）与延时摄影视频（/timelapse）列表，可按关键词筛选。",
        {
            "limit": {"type": "integer", "description": "最多返回条数，默认 15，最大 40"},
            "filter_kind": {"type": "string", "enum": ["all", "3mf", "timelapse"], "description": "筛选类型"},
            "query": {"type": "string", "description": "文件名关键词筛选"},
        },
    ),
    _fn(
        "get_sd_storage_summary",
        "统计 P1S SD 卡当前占用情况：打印历史文件数与体积、延时视频数与体积、最早和最新日期。",
        {"force": {"type": "boolean", "description": "是否强制重新扫描 SD 卡，默认 false"}},
    ),
    _fn(
        "get_print_guard_status",
        "读取 AI 炒面/翻车监工的当前配置（是否开启、模型、间隔、连续阈值、自动暂停、AstrBot 微信推送状态）和最近检测记录。",
        {},
    ),
    _fn(
        "get_project_detail",
        "读取指定作品项目（如 P001）的需求、版本、CAD 构建验证结果、导出文件和视觉审查记录。",
        {"project_id": {"type": "string", "description": "项目 ID，例如 P001"}},
        ["project_id"],
    ),
    _fn(
        "list_automations",
        "读取当前所有自动化规则（定时关灯、打印开始/完成提醒、打印中定时发图、耗材/库存/AMS 湿度/SD 卡提醒等）与最近执行日志。",
        {},
    ),
    # ---- L2: Safe routine actions ----
    _fn(
        "set_chamber_light",
        "开启或关闭 P1S 打印机机箱照明灯。",
        {"on": {"type": "boolean", "description": "true 开灯，false 关灯"}},
        ["on"],
    ),
    _fn(
        "set_print_speed",
        "切换 P1S 打印速度档位：1=静音(50%)、2=标准(100%)、3=运动(124%)、4=狂暴(166%)。",
        {"level": {"type": "integer", "enum": [1, 2, 3, 4], "description": "速度档位 1-4"}},
        ["level"],
    ),
    _fn(
        "set_fan_speed",
        "调节 P1S 风扇转速百分比（0-100）。",
        {
            "fan": {"type": "string", "enum": ["part", "aux", "chamber"], "description": "part=模型冷却, aux=辅助风扇, chamber=腔室排风"},
            "percent": {"type": "integer", "description": "目标转速百分比 0-100"},
        },
        ["fan", "percent"],
    ),
    _fn(
        "pause_or_resume_print",
        "暂停正在运行的打印任务（pause），或继续当前已暂停的任务（resume）。仅对已运行/已暂停任务生效，绝不从空闲状态开打新任务。",
        {"action": {"type": "string", "enum": ["pause", "resume"]}},
        ["action"],
    ),
    _fn(
        "sync_ams_filaments",
        "立即从 P1S 强制拉取最新 AMS 装料与 RFID 余量并同步进耗材库。",
        {},
    ),
    _fn(
        "manage_filament_spool",
        "管理耗材库料卷（非删除操作）：add 新增料卷、update 修改/称重校准、move 跨收纳盒移动、use 扣减克数、unseal 拆封启封、mark_empty 标为空盘、refill 补料新卷。",
        {
            "action": {"type": "string", "enum": ["add", "update", "move", "use", "unseal", "mark_empty", "refill"]},
            "spool_id": {"type": "string", "description": "料卷 ID（如 SP001），除 add 外必填"},
            "material": {"type": "string", "description": "材质，如 PLA / PETG / TPU"},
            "brand": {"type": "string", "description": "品牌，如 Bambu Lab / JAYO / CAILAB"},
            "subtype": {"type": "string", "description": "子类型，如 Basic / Silk / PLA+ / HF"},
            "color_hex": {"type": "string", "description": "十六进制颜色，如 #F72323"},
            "color_name": {"type": "string", "description": "颜色名称，如 烈焰红"},
            "name": {"type": "string", "description": "自定义料卷名称"},
            "box_id": {"type": "string", "description": "目标收纳盒 ID（如 box-dry-a / box-dry-b / box-unopened / box-empty / box-ams-a）"},
            "ams_slot_number": {"type": "integer", "enum": [1, 2, 3, 4], "description": "当 action=move 且 box_id=box-ams-a 时指定装入的 AMS 槽位号 1-4，自动推送配置到 P1S"},
            "nominal_weight_g": {"type": "number", "description": "标称净重（g），默认 1000"},
            "remaining_grams": {"type": "number", "description": "当前剩余克数（g）"},
            "remaining_percent": {"type": "integer", "description": "当前剩余百分比 0-100"},
            "used_grams": {"type": "number", "description": "消耗克数（action=use 时必填）"},
            "unopened": {"type": "boolean", "description": "是否为未拆封库存（action=add 时可选）"},
            "note": {"type": "string", "description": "备注"},
        },
        ["action"],
    ),
    _fn(
        "create_filament_box",
        "新建一个耗材收纳盒（防潮盒 / 未拆封库存 / 货架 / 收纳柜）。",
        {
            "name": {"type": "string", "description": "收纳盒名称，如 米桶干燥箱 3 号"},
            "kind": {"type": "string", "enum": ["drybox", "unopened_stock", "shelf", "cabinet"]},
            "capacity": {"type": "integer", "description": "容量卷数，默认 6"},
            "description": {"type": "string", "description": "简介"},
        },
        ["name"],
    ),
    _fn(
        "save_custom_filament_profile",
        "新增或修改自定义切片耗材配置（喷嘴温度、热床温度、流量比例、最大体积速度），保存后将自动双向同步至 Mac Bambu Studio。",
        {
            "name": {"type": "string", "description": "配置名称，如 JAYO PLA+ 215C"},
            "vendor": {"type": "string", "description": "品牌"},
            "material": {"type": "string", "description": "材质，如 PLA / PETG / TPU"},
            "inherits": {"type": "string", "description": "继承基线，如 Generic PLA"},
            "nozzle_temp": {"type": "integer", "description": "喷嘴温度 (°C)"},
            "bed_temp": {"type": "integer", "description": "热床温度 (°C)"},
            "flow_ratio": {"type": "number", "description": "流量比例，如 0.98"},
            "max_volumetric_speed": {"type": "number", "description": "最大体积速度 (mm³/s)，如 21"},
        },
        ["name"],
    ),
    _fn(
        "update_print_guard_config",
        "修改 AI 炒面/翻车监工设置（开关、检测间隔秒数、连续失败阈值、置信度门槛、自动暂停开关、视觉模型、微信推送开关）。",
        {
            "enabled": {"type": "boolean"},
            "interval_seconds": {"type": "integer", "description": "检测间隔秒数（30-1800）"},
            "consecutive_threshold": {"type": "integer", "description": "连续判定异常次数阈值（1-5）"},
            "min_confidence": {"type": "number", "description": "最小告警置信度（0.5-0.98）"},
            "auto_pause_p1s": {"type": "boolean", "description": "确认翻车时是否自动暂停 P1S"},
            "vision_model": {"type": "string", "description": "视觉检测模型，如 gpt-4.1-mini"},
            "astrbot_enabled": {"type": "boolean", "description": "是否启用 AstrBot 微信推送"},
        },
    ),
    _fn(
        "run_print_guard_check_now",
        "立即抓拍当前 P1S 画面并执行一次 AI 炒面/异常检测。",
        {},
    ),
    _fn(
        "send_astrbot_test_push",
        "抓取当前 P1S 画面并向用户的微信（AstrBot）发送一条测试推送消息。",
        {},
    ),
    _fn(
        "create_project",
        "在工作台创建一个新的 3D 打印作品项目（自动分配 P00x）。若用户随微信发来了参考图，传入 staged_image_id 可自动归档到项目参考图目录。",
        {
            "name": {"type": "string", "description": "作品名称"},
            "kind": {"type": "string", "enum": ["functional", "sculpture"], "description": "functional=实用品，sculpture=造型摆件"},
            "brief": {"type": "string", "description": "需求说明、用途、尺寸与设计要求"},
            "staged_image_id": {"type": "string", "description": "用户上传的暂存图片 ID（如有，自动存为项目参考图）"},
        },
        ["name"],
    ),
    _fn(
        "generate_concept_images",
        "在 AI 设计台为指定项目生成概念图或标准三视图（每轮 2-4 张）。",
        {
            "project_id": {"type": "string"},
            "prompt": {"type": "string", "description": "详细画面与结构描述"},
            "mode": {"type": "string", "enum": ["shape", "three_view"], "description": "shape=形态概念图，three_view=正/侧/顶三视图"},
            "count": {"type": "integer", "description": "生成张数 2-4，默认 2"},
            "reference_path": {"type": "string", "description": "项目内参考图相对路径，如 Design/References/ref-xxx.jpg（可选）"},
        },
        ["project_id", "prompt"],
    ),
    _fn(
        "generate_or_build_cad",
        "为指定项目生成参数化 CAD 代码（CadQuery/Blender）并可选立即构建验证（导出 STL/GLB 与三视图预览）。",
        {
            "project_id": {"type": "string"},
            "prompt": {"type": "string", "description": "建模需求或尺寸/结构修改指令"},
            "engine": {"type": "string", "enum": ["cadquery", "blender"], "description": "默认 cadquery"},
            "base_revision": {"type": "string", "description": "基于哪个已有版本修改，如 v001"},
            "reference_image_path": {"type": "string", "description": "项目内参考图相对路径（如用户上传的参考图或概念图，可选）"},
            "auto_build": {"type": "boolean", "description": "生成代码后是否立即运行 Build 构建模型，默认 true"},
        },
        ["project_id", "prompt"],
    ),
    _fn(
        "run_visual_review",
        "对指定项目的已构建版本运行 AI 多视角制造审查。",
        {
            "project_id": {"type": "string"},
            "revision": {"type": "string", "description": "版本号，如 v002；留空默认最新版本"},
            "notes": {"type": "string", "description": "额外关注点"},
        },
        ["project_id"],
    ),
    _fn(
        "export_project_3mf",
        "导出指定项目的标准 .3mf 模型文件，并在回复中生成「一键发送到 Bambu Studio」与下载链接。",
        {
            "project_id": {"type": "string"},
            "revision": {"type": "string", "description": "版本号，留空默认当前版本"},
        },
        ["project_id"],
    ),
    _fn(
        "save_workspace_note",
        "将已确认的用户偏好、品味或打印经验通过版本校验持久化写入工作空间（Context/profile.md、taste.md 或 lessons.md）。",
        {
            "target": {"type": "string", "enum": ["profile", "taste", "lessons"]},
            "note": {"type": "string", "description": "要保存的清晰结论"},
            "quote": {"type": "string", "description": "用户原话（可选）"},
        },
        ["target", "note"],
    ),
    _fn(
        "upsert_automation_rule",
        "新建或更新一条自动化规则（如定时关灯、打印中每 X 秒/分钟微信发图提醒、打印开始/完成提醒、耗材不足/库存不足/AMS 湿度高/SD 卡占用高提醒）。",
        {
            "rule_id": {"type": "string", "description": "更新已有规则时传入 rule_id，新建留空"},
            "name": {"type": "string", "description": "规则名称"},
            "description": {"type": "string", "description": "规则说明"},
            "enabled": {"type": "boolean", "description": "是否启用，默认 true"},
            "trigger": {
                "type": "object",
                "description": "触发条件对象，必须含 type（print_started / print_finished / print_paused / print_failed / progress_reached / layer_reached / bed_cooled / nozzle_temp_high / printing_interval / daily_schedule / filament_low / stock_low / ams_humidity_high / sdcard_usage_high）及对应参数如 time:'23:00'、only_when_idle、interval_seconds、target_percent、target_layer、max_bed_temp、min_nozzle_temp、threshold_grams、threshold_percent、material、min_spools、max_humidity_percent、max_gb",
            },
            "conditions": {
                "type": "object",
                "description": "可选前置条件对象，如 time_window:{start:'22:00', end:'07:00'}、printer_state:'printing'|'idle'|'any'",
            },
            "actions": {
                "type": "array",
                "description": "动作数组（最多 12 步，按顺序执行），每项含 type（delay / wechat_notify / webhook / chamber_light / print_speed / fan_speed / set_bed_temp / set_nozzle_temp / pause_print / sync_ams / sd_cleanup）及参数如 seconds、message、attach_camera、url、on、level、fan、percent、temp、mode",
                "items": {"type": "object"},
            },
            "cooldown_seconds": {"type": "integer", "description": "防重复冷却秒数，默认 300"},
        },
        ["name", "trigger", "actions"],
    ),
    _fn(
        "test_automation_rule",
        "立即手动试跑一条已存在的自动化规则，验证其微信推送或设备控制动作。",
        {"rule_id": {"type": "string", "description": "规则 ID"}},
        ["rule_id"],
    ),
    # ---- L3: High-risk / destructive / physical print start (creates confirmation card) ----
    _fn(
        "request_stop_print",
        "【高风险 · L3 需用户点击确认】申请终止当前正在进行的打印任务。不会直接停止，只会生成待确认卡片供用户点击确认。",
        {"reason": {"type": "string", "description": "停止原因"}},
        ["reason"],
    ),
    _fn(
        "request_delete_history_items",
        "【高风险 · L3 需用户确认】申请从 P1S SD 卡永久删除指定的打印历史或延时摄影文件。不会直接删除，先生成待确认卡片/确认码。",
        {
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "folder": {"type": "string", "enum": ["/cache", "/", "/timelapse"]},
                        "filename": {"type": "string"},
                        "sibling_gcodes": {"type": "array", "items": {"type": "string"}},
                        "thumb_filename": {"type": "string"},
                        "size": {"type": "integer"},
                    },
                    "required": ["folder", "filename"],
                },
            },
            "reason": {"type": "string"},
        },
        ["items", "reason"],
    ),
    _fn(
        "request_cleanup_history_before",
        "【高风险 · L3 需用户确认】按截止日期筛选并申请清理 P1S SD 卡上指定日期（YYYY-MM-DD）之前的历史打印文件（/cache）和/或延时摄影视频（/timelapse）。自动统计数量与可释放体积并生成待确认卡片与微信确认码。",
        {
            "before_date": {"type": "string", "description": "截止日期（不含当天），格式 YYYY-MM-DD，例如 2026-11-01"},
            "include_prints": {"type": "boolean", "description": "是否清理 /cache 打印历史文件（.3mf 与配套 .gcode），默认 true"},
            "include_timelapses": {"type": "boolean", "description": "是否清理 /timelapse 延时摄影视频与缩略图，默认 true"},
            "reason": {"type": "string", "description": "清理原因"},
        },
        ["before_date"],
    ),
    _fn(
        "request_delete_project",
        "【高风险 · L3 需用户点击确认】申请永久删除某个本地项目及其全部文件。先生成待确认卡片。",
        {
            "project_id": {"type": "string"},
            "reason": {"type": "string"},
        },
        ["project_id", "reason"],
    ),
    _fn(
        "request_delete_filament_spool",
        "【高风险 · L3 需用户点击确认】申请删除耗材库中的某个料卷或空盘记录。先生成待确认卡片。",
        {
            "spool_id": {"type": "string"},
            "reason": {"type": "string"},
        },
        ["spool_id", "reason"],
    ),
    _fn(
        "request_delete_filament_box",
        "【高风险 · L3 需用户点击确认】申请删除一个空的自定义耗材收纳盒。先生成待确认卡片。",
        {
            "box_id": {"type": "string"},
            "reason": {"type": "string"},
        },
        ["box_id", "reason"],
    ),
    _fn(
        "request_delete_automation_rule",
        "【高风险 · L3 需用户点击确认】申请删除一条自动化规则。先生成待确认卡片。",
        {
            "rule_id": {"type": "string"},
            "reason": {"type": "string"},
        },
        ["rule_id", "reason"],
    ),
    _fn(
        "get_cost_ledger_overview",
        "查询打印成本账本统计汇总（累计总成本、本月花费、耗材克数与电费明细、失败损耗、材料占比与当前单价设置）。",
        {
            "month": {"type": "string", "description": "可选按月份筛选，格式 YYYY-MM，留空表示全部月份"},
        },
    ),
    _fn(
        "get_skip_objects_status",
        "查询 P1S 当前正在打印任务的盘面零件清单（identify_id、零件名、是否已跳过）及已跳过的 s_obj 列表。",
        {
            "force": {"type": "boolean", "description": "是否强制重新读取实时遥测与盘面元数据，默认 false"},
        },
    ),
    _fn(
        "request_skip_objects",
        "【高风险 · L3 需用户点击确认】申请跳过 P1S 当前打印盘上的指定故障零件（不可撤销）。先生成待确认卡片。",
        {
            "object_ids": {
                "type": "array",
                "items": {"type": "integer"},
                "description": "要跳过的零件 identify_id 整数列表",
            },
            "reason": {"type": "string", "description": "跳过原因，如局部炒面/翘边"},
        },
        ["object_ids"],
    ),
    _fn(
        "request_start_print",
        "【高风险 · L3 需用户点击确认并核对热床】申请将已切片完成的打印任务下发到 P1S 启动实体打印。绝不自动启动，先生成含热床核对项的待确认卡片。",
        {
            "project_id": {"type": "string"},
            "job_id": {"type": "string", "description": "已切片任务 ID"},
            "use_ams": {"type": "boolean", "description": "是否使用 AMS，默认 true"},
            "ams_slot": {"type": "integer", "description": "0-based AMS 槽位索引（0=槽位1, 1=槽位2, 2=槽位3, 3=槽位4）"},
            "bed_leveling": {"type": "boolean", "description": "是否开启自动调平，默认 true"},
            "timelapse": {"type": "boolean", "description": "是否录制延时摄影，默认 false"},
            "reason": {"type": "string"},
        },
        ["project_id", "job_id"],
    ),
]


# ---------------------------------------------------------------------------
# Pending L3 Confirmation Action Store (0600 private JSON, 30-min TTL)
# ---------------------------------------------------------------------------

def _pending_path() -> Path:
    return core.ROOT / "Runtime/private/role-pending-actions.json"


def _load_pending_store() -> dict:
    data = core.read_json(_pending_path(), {"schema_version": 1, "actions": {}})
    if not isinstance(data, dict) or not isinstance(data.get("actions"), dict):
        return {"schema_version": 1, "actions": {}}
    return data


def _save_pending_store(data: dict) -> None:
    p = _pending_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    # Keep at most the newest 80 actions to avoid unbounded growth
    actions = data.get("actions") or {}
    if len(actions) > 80:
        ordered = sorted(actions.items(), key=lambda kv: kv[1].get("created_at") or "", reverse=True)[:80]
        data["actions"] = dict(ordered)
    core.write_json(p, data)
    os.chmod(p, 0o600)


def _is_expired(action: dict) -> bool:
    stamp = action.get("created_at")
    if not stamp:
        return True
    try:
        created = dt.datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
        return (dt.datetime.now(dt.timezone.utc) - created).total_seconds() > PENDING_TTL_SECONDS
    except ValueError:
        return True


_CONFIRM_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _gen_confirm_code(existing_codes: set[str]) -> str:
    for _ in range(30):
        code = "".join(secrets.choice(_CONFIRM_ALPHABET) for _ in range(6))
        if code not in existing_codes:
            return code
    return secrets.token_hex(3).upper()


def _create_pending_action(
    *,
    role: str,
    tool: str,
    title: str,
    summary: str,
    details: list[str],
    payload: dict,
    requires_bed_clear: bool = False,
) -> dict:
    with core.lock("role-pending-actions"):
        store = _load_pending_store()
        used_codes = {
            str(a.get("confirm_code") or "").upper()
            for a in (store.get("actions") or {}).values()
            if a.get("status") == "pending"
        }
        act = {
            "id": f"act-{secrets.token_hex(6)}",
            "confirm_code": _gen_confirm_code(used_codes),
            "role": role,
            "tool": tool,
            "level": "L3",
            "title": title,
            "summary": summary,
            "details": details,
            "payload": payload,
            "requires_bed_clear": bool(requires_bed_clear),
            "status": "pending",
            "created_at": core.now(),
            "resolved_at": None,
            "result_summary": None,
            "error": None,
        }
        store["actions"][act["id"]] = act
        _save_pending_store(store)
    return _public_action(act)


def _public_action(act: dict) -> dict:
    status = act.get("status")
    if status == "pending" and _is_expired(act):
        status = "expired"
    return {
        "id": act["id"],
        "confirm_code": act.get("confirm_code") or "",
        "role": act["role"],
        "tool": act["tool"],
        "level": "L3",
        "title": act["title"],
        "summary": act["summary"],
        "details": act.get("details") or [],
        "requires_bed_clear": bool(act.get("requires_bed_clear")),
        "can_confirm_in_wechat": not bool(act.get("requires_bed_clear")),
        "status": status,
        "created_at": act.get("created_at"),
        "resolved_at": act.get("resolved_at"),
        "result_summary": act.get("result_summary"),
        "error": act.get("error"),
    }


def _find_action_by_code(code: str) -> dict | None:
    clean = str(code or "").strip().upper()
    if not clean:
        return None
    store = _load_pending_store()
    for act in (store.get("actions") or {}).values():
        if str(act.get("confirm_code") or "").upper() == clean or act.get("id") == code.strip():
            return act
    return None


def confirm_pending_action_by_code(code: str, *, source: str = "wechat") -> dict:
    act = _find_action_by_code(code)
    if not act:
        raise core.WorkflowError(f"未找到确认码「{code}」对应的待确认操作（可能已过期或输入有误）")
    if act.get("requires_bed_clear") and source == "wechat":
        raise core.WorkflowError("安全边界：启动实体打印（需核对热床已清理）仅支持在网页工作台勾选确认，不能在微信通过文字确认码启动。")
    return confirm_pending_action(act["role"], act["id"], confirm_bed_clear=False)


def cancel_pending_action_by_code(code: str) -> dict:
    act = _find_action_by_code(code)
    if not act:
        raise core.WorkflowError(f"未找到确认码「{code}」对应的待确认操作")
    return cancel_pending_action(act["role"], act["id"])


def get_actions_map(role: str | None = None) -> dict[str, dict]:
    store = _load_pending_store()
    out = {}
    for aid, act in store.get("actions", {}).items():
        if role and act.get("role") != role:
            continue
        out[aid] = _public_action(act)
    return out


def cancel_pending_action(role: str, action_id: str) -> dict:
    with core.lock("role-pending-actions"):
        store = _load_pending_store()
        act = store["actions"].get(action_id)
        if not act or act.get("role") != role:
            raise core.WorkflowError("未找到对应的待确认操作")
        if act["status"] != "pending":
            raise core.WorkflowError(f"该操作当前状态为 {act['status']}，无需重复取消")
        act["status"] = "cancelled"
        act["resolved_at"] = core.now()
        act["result_summary"] = "用户已取消执行"
        _save_pending_store(store)
        return _public_action(act)


def confirm_pending_action(role: str, action_id: str, *, confirm_bed_clear: bool = False) -> dict:
    with core.lock("role-pending-actions"):
        store = _load_pending_store()
        act = store["actions"].get(action_id)
        if not act or act.get("role") != role:
            raise core.WorkflowError("未找到对应的待确认操作")
        if act["status"] != "pending":
            raise core.WorkflowError(f"该操作已处理（当前状态：{act['status']}），不能重复执行")
        if _is_expired(act):
            act["status"] = "expired"
            act["resolved_at"] = core.now()
            _save_pending_store(store)
            raise core.WorkflowError("该确认卡已超过 30 分钟有效期，请让 AI 重新发起")
        if act.get("requires_bed_clear") and not confirm_bed_clear:
            raise core.WorkflowError("启动实体打印前必须先勾选确认打印板已清理")
        tool = act["tool"]
        payload = dict(act.get("payload") or {})

    # Execute outside the pending-store lock so long FTPS/MQTT calls don't stall other requests
    try:
        summary = _run_confirmed_l3(tool, payload, confirm_bed_clear=confirm_bed_clear)
        new_status = "executed"
        err_msg = None
    except Exception as exc:
        summary = None
        new_status = "failed"
        err_msg = str(exc)

    with core.lock("role-pending-actions"):
        store = _load_pending_store()
        act = store["actions"].get(action_id)
        if act:
            act["status"] = new_status
            act["resolved_at"] = core.now()
            act["result_summary"] = summary
            act["error"] = err_msg
            _save_pending_store(store)
            pub = _public_action(act)
        else:
            pub = {"id": action_id, "status": new_status, "result_summary": summary, "error": err_msg}

    if new_status == "failed":
        raise core.WorkflowError(err_msg or "执行失败")
    return pub


def _run_confirmed_l3(tool: str, payload: dict, *, confirm_bed_clear: bool) -> str:
    if tool == "request_stop_print":
        res = lan_printer.control_active_job("stop")
        return f"已向 P1S（{res['printer_ip']}）发送停止打印指令（原状态：{res['previous_state']}）。"

    if tool in {"request_delete_history_items", "request_cleanup_history_before"}:
        res = lan_history.delete_sd_items(payload["items"])
        mb = round((res.get("freed_bytes") or 0) / 1048576, 1)
        return f"已从 P1S SD 卡删除 {res['deleted_count']} 条文件（约释放 {mb} MB，失败 {res['failed_count']} 条）。"

    if tool == "request_delete_project":
        pid = payload["project_id"]
        project_delete.delete(pid, pid)
        return f"已永久删除项目 {pid} 及其本地项目文件。"

    if tool == "request_delete_filament_spool":
        sid = payload["spool_id"]
        filament_library.delete_spool(sid)
        return f"已从耗材库删除料卷 {sid}。"

    if tool == "request_delete_filament_box":
        bid = payload["box_id"]
        filament_library.delete_box(bid)
        return f"已删除收纳盒 {bid}。"

    if tool == "request_delete_automation_rule":
        rid = payload["rule_id"]
        automations.delete_rule(rid)
        return f"已删除自动化规则 {rid}。"

    if tool == "request_skip_objects":
        res = lan_printer.skip_objects(payload["object_ids"])
        return (
            f"已向 P1S 下发跳过零件指令：新增跳过 {', '.join('#' + str(x) for x in res['newly_skipped_ids'])}，"
            f"当前任务累计跳过：{', '.join('#' + str(x) for x in res['skipped_ids'])}。"
        )

    if tool == "request_start_print":
        res = print_workflow.start_print_job(
            payload["project_id"],
            payload["job_id"],
            confirm_bed_clear=confirm_bed_clear,
            confirm_printer_model=payload["printer_model"],
            confirm_job_sha256=payload["job_sha256"],
            use_ams=bool(payload.get("use_ams", True)),
            ams_slot=int(payload.get("ams_slot", 0)),
            bed_leveling=bool(payload.get("bed_leveling", True)),
            timelapse=bool(payload.get("timelapse", False)),
        )
        return f"已下发打印任务 {payload['job_id']} 至 {payload['printer_model']}（状态：{res['job']['state']}）。"

    raise core.WorkflowError(f"不支持的确认操作类型：{tool}")


# ---------------------------------------------------------------------------
# Tool Dispatcher (called inside OpenAI Function Calling loop)
# ---------------------------------------------------------------------------

def _fmt_bytes(n: int) -> str:
    if n >= 1048576:
        return f"{n / 1048576:.1f} MB"
    if n > 0:
        return f"{max(1, round(n / 1024))} KB"
    return "0 KB"


def _save_temp_camera_jpeg(jpg: bytes) -> Path:
    snap_dir = core.ROOT / "Runtime/camera-snapshots"
    snap_dir.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d-%H%M%S")
    dest = snap_dir / f"cam-{ts}-{secrets.token_hex(3)}.jpg"
    dest.write_bytes(jpg)
    files = sorted(snap_dir.glob("cam-*.jpg"), key=lambda p: p.stat().st_mtime, reverse=True)
    for old in files[12:]:
        try:
            old.unlink()
        except OSError:
            pass
    return dest


def _parse_iso_dt(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed
    except ValueError:
        return None


def execute_tool_call(role: str, tool_name: str, raw_args: dict | str | None) -> tuple[dict, dict, dict | None]:
    """Execute one LLM tool call.

    Returns:
      - llm_result: JSON-serializable dict returned to the LLM as role='tool' content
      - ui_record: compact receipt shown inside the chat bubble
      - pending_action: public L3 action card dict if an L3 tool queued a confirmation, else None
    """
    from . import ai

    level, label = TOOL_META.get(tool_name, ("L1", tool_name))
    if isinstance(raw_args, str):
        try:
            args = json.loads(raw_args) if raw_args.strip() else {}
        except ValueError:
            args = {}
    elif isinstance(raw_args, dict):
        args = raw_args
    else:
        args = {}

    links: dict = {}
    media_attachments: list[dict] = []
    pending_action: dict | None = None
    try:
        # ---- L1: Read-Only ----
        if tool_name == "get_printer_status":
            dev = lan_printer.device_status(force=bool(args.get("force", False)))
            pr = dev.get("printer") or {}
            out = {
                "state": dev.get("state"),
                "lan_ip": dev.get("lan_ip"),
                "updated_at": dev.get("updated_at"),
                "gcode_state": pr.get("gcode_state"),
                "current_print": pr.get("current_print"),
                "progress": pr.get("progress"),
                "remaining_time_min": pr.get("remaining_time"),
                "layer": f"{pr.get('layer_num')}/{pr.get('total_layers')}" if pr.get("total_layers") else None,
                "temperatures": pr.get("temperatures"),
                "chamber_light": pr.get("chamber_light"),
                "speed_level": pr.get("speed_level"),
                "speed_magnitude": pr.get("speed_magnitude"),
                "fans": pr.get("fans"),
                "wifi_signal": pr.get("wifi_signal"),
                "sdcard": pr.get("sdcard"),
                "hms_errors": pr.get("hms_errors"),
                "ams_slots": dev.get("material_slots", {}).get("modules", []),
            }
            summary = f"{dev.get('state')} · {pr.get('gcode_state') or '未知'} · 喷嘴 {pr.get('temperatures', {}).get('nozzle')}°C / 热床 {pr.get('temperatures', {}).get('bed')}°C / 灯 {pr.get('chamber_light') or '未知'}"

        elif tool_name == "capture_camera_snapshot":
            jpg = lan_camera.capture_snapshot()
            snap_path = _save_temp_camera_jpeg(jpg)
            cap = str(args.get("caption") or "P1S 实时摄像头画面").strip()
            media_attachments.append({"path": str(snap_path), "mime": "image/jpeg", "caption": cap})
            out = {"snapshot_bytes": len(jpg), "captured_at": core.now(), "caption": cap}
            summary = f"已抓拍 P1S 实时摄像头画面（{len(jpg) // 1024} KB）"

        elif tool_name == "inspect_camera_snapshot":
            jpg = lan_camera.capture_snapshot()
            snap_path = _save_temp_camera_jpeg(jpg)
            media_attachments.append({"path": str(snap_path), "mime": "image/jpeg", "caption": "P1S 实时画面"})
            cfg = ai._require_cfg()
            q = str(args.get("question") or "请简明描述当前 P1S 热床、打印件与喷头状态，判断是否有异常。").strip()
            b64 = base64.b64encode(jpg).decode("ascii")
            vision_reply, _ = ai._chat_completion(
                cfg,
                model=cfg.get("vision_model") or cfg["text_model"],
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": q},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
                        ],
                    }
                ],
                temperature=0.2,
                json_mode=False,
            )
            out = {"snapshot_bytes": len(jpg), "visual_analysis": vision_reply.strip()}
            summary = f"已抓拍 P1S 实时画面（{len(jpg) // 1024} KB）并完成视觉观察"

        elif tool_name == "get_filament_library":
            lib = filament_library.view()
            out = {
                "summary": lib["summary"],
                "last_ams_sync_at": lib.get("last_ams_sync_at"),
                "boxes": [{"id": b["id"], "name": b["name"], "kind": b["kind"], "capacity": b["capacity"]} for b in lib["boxes"]],
                "spools": [
                    {
                        "id": s["id"],
                        "name": s["name"],
                        "brand": s["brand"],
                        "material": s["material"],
                        "subtype": s.get("subtype"),
                        "color_name": s.get("color_name"),
                        "color_hex": s.get("color_hex"),
                        "status": s["status"],
                        "box_id": s["box_id"],
                        "remaining_grams": s.get("remaining_grams"),
                        "remaining_percent": s.get("remaining_percent"),
                        "ams_slot": s.get("ams_slot"),
                    }
                    for s in lib["spools"]
                ],
            }
            summary = f"共 {lib['summary']['total']} 卷耗材（AMS 在机 {lib['summary']['in_ams']} / 未拆封 {lib['summary'].get('unopened', 0)} / 空盘 {lib['summary']['empty_spools']}）"

        elif tool_name == "get_custom_filaments":
            rows = web_slicer.list_custom_filaments(include_raw=False)
            out = {"count": len(rows), "filaments": rows[:40]}
            summary = f"共读取 {len(rows)} 份自定义切片耗材配置"

        elif tool_name == "get_print_history":
            hist = lan_history.view(force=False)
            limit = max(1, min(40, int(args.get("limit") or 15)))
            kind = str(args.get("filter_kind") or "all")
            q = str(args.get("query") or "").strip().lower()
            if kind == "timelapse":
                rows = [
                    {
                        "name": t["name"],
                        "folder": t.get("sd_folder", "/timelapse"),
                        "filename": t.get("raw_filename", t["name"]),
                        "thumb_filename": t.get("thumb_filename"),
                        "size": t.get("size"),
                        "created_at": t.get("created_at"),
                    }
                    for t in hist.get("timelapses", [])
                    if not q or q in t["name"].lower()
                ][:limit]
                out = {"kind": "timelapse", "total": len(hist.get("timelapses", [])), "items": rows}
                summary = f"读取到 {len(rows)} / {len(hist.get('timelapses', []))} 条延时摄影"
            else:
                src = hist.get("items", [])
                if kind == "3mf":
                    src = [r for r in src if r.get("has_3mf")]
                if q:
                    src = [r for r in src if q in f"{r.get('name', '')} {r.get('raw_filename', '')}".lower()]
                rows = [
                    {
                        "name": r["name"],
                        "folder": r.get("sd_folder", "/cache"),
                        "filename": r.get("raw_filename"),
                        "sibling_gcodes": r.get("sibling_gcodes") or [],
                        "size": r.get("total_sd_bytes") or r.get("file_size"),
                        "has_3mf": r.get("has_3mf"),
                        "started_at": r.get("started_at"),
                        "status": r.get("status"),
                    }
                    for r in src[:limit]
                ]
                out = {"kind": kind, "total_prints": len(hist.get("items", [])), "total_timelapses": len(hist.get("timelapses", [])), "items": rows}
                summary = f"读取到 {len(rows)} 条打印历史（SD 卡共 {len(hist.get('items', []))} 条）"

        elif tool_name == "get_sd_storage_summary":
            bd = lan_history.sd_storage_breakdown(force=bool(args.get("force", False)))
            total_b = int(bd.get("total_used_bytes") or 0)
            cats = bd.get("categories") or []
            out = {
                "state": bd.get("state"),
                "lan_ip": bd.get("lan_ip"),
                "total_files": bd.get("total_files", 0),
                "total_used_bytes": total_b,
                "total_size": f"{total_b / 1073741824:.2f} GB" if total_b >= 1073741824 else _fmt_bytes(total_b),
                "categories": [
                    {
                        "key": c["key"],
                        "label": c["label"],
                        "size": _fmt_bytes(int(c["bytes"])),
                        "count": c["count"],
                        "percent": c["percent"],
                    }
                    for c in cats
                ],
                "cleanup_candidates": bd.get("cleanup_candidates") or {},
                "largest_files": (bd.get("largest_files") or [])[:5],
            }
            cat_brief = "、".join(f"{c['label'].split(' ')[0]} {c['percent']}%" for c in cats if c.get("bytes", 0) > 0)
            summary = f"P1S SD 卡共 {bd.get('total_files', 0)} 个文件，已用 {out['total_size']}（{cat_brief or '暂无占用'}）"
            links = {"navigate_route": "storage"}

        elif tool_name == "get_cost_ledger_overview":
            month_arg = str(args.get("month") or "").strip() or None
            ov = cost_ledger.overview(month=month_arg)
            sm = ov["summary"]
            out = {
                "filter_month": ov["filter_month"],
                "rates": ov["rates"],
                "summary": sm,
                "by_material": (ov.get("by_material") or [])[:6],
                "recent_records": [
                    {
                        "name": r["name"],
                        "date": r.get("date"),
                        "material": r["material"],
                        "weight_g": r.get("weight_g"),
                        "total_cost": r["total_cost"],
                        "tag": r["tag_label"],
                    }
                    for r in (ov.get("records") or [])[:8]
                ],
            }
            cur = ov["rates"].get("currency", "¥")
            summary = (
                f"账本共 {sm['record_count']} 条记录（已核算 {sm['priced_count']} 条），"
                f"累计成本 {cur}{sm['total_cost']:.2f}（本月 {cur}{sm['this_month_cost']:.2f}，耗材 {sm['total_weight_g']:.1f}g）"
            )
            links = {"navigate_route": "history"}

        elif tool_name == "get_skip_objects_status":
            sk = lan_history.active_plate_objects(force=bool(args.get("force", False)))
            out = {
                "printer_online": sk["printer_online"],
                "gcode_state": sk["gcode_state"],
                "can_skip": sk["can_skip"],
                "active_job_name": sk.get("active_job_name"),
                "skipped_ids": sk.get("skipped_ids") or [],
                "objects": [{"id": o["id"], "name": o["name"], "skipped": o["skipped"]} for o in (sk.get("objects") or [])],
                "message": sk.get("message"),
            }
            summary = sk.get("message") or f"设备状态 {sk['gcode_state']}，识别零件 {len(out['objects'])} 个"
            links = {"navigate_route": "device"}

        elif tool_name == "get_print_guard_status":
            st = print_guard.status_overview()
            out = {
                "config": st["config"],
                "runtime": st["runtime"],
                "recent_checks": (st.get("history") or [])[:5],
            }
            summary = f"监工{'已开启' if st['config'].get('enabled') else '已关闭'} · 模型 {st['config'].get('vision_model')} · 间隔 {st['config'].get('interval_seconds')}s"

        elif tool_name == "get_project_detail":
            pid = str(args.get("project_id") or "").strip()
            st = ai.project_state(pid)
            out = {
                "project": st["project"],
                "brief": (st.get("brief") or "")[:1200],
                "revisions": [
                    {
                        "revision": r["revision"],
                        "engine": r["engine"],
                        "built": r["built"],
                        "verified": (r.get("build") or {}).get("verified"),
                        "dimensions_mm": (r.get("build") or {}).get("dimensions_mm"),
                    }
                    for r in st.get("revisions", [])
                ],
                "concept_rounds": len(st.get("concepts") or []),
                "reviews": len(st.get("reviews") or []),
            }
            summary = f"已读取 {st['project']['id']} · {st['project']['name']}（版本 {st['project'].get('current_revision') or '无'}）"

        elif tool_name == "list_automations":
            av = automations.list_view()
            out = {
                "summary": av["summary"],
                "astrbot_ready": av["astrbot_ready"],
                "rules": av["rules"],
                "recent_logs": av["logs"][:8],
            }
            summary = f"共 {av['summary']['total']} 条自动化规则（已启用 {av['summary']['enabled']} 条，近 24h 执行 {av['summary']['runs_24h']} 次）"

        # ---- L2: Routine Actions ----
        elif tool_name == "set_chamber_light":
            on = bool(args.get("on"))
            res = lan_printer.set_chamber_light(on)
            out = res
            summary = f"已{'开启' if on else '关闭'} P1S 机箱照明灯"

        elif tool_name == "set_print_speed":
            lvl = int(args.get("level"))
            res = lan_printer.set_print_speed(lvl)
            out = res
            summary = f"已切换 P1S 打印速度为 {res['speed_label']}"

        elif tool_name == "set_fan_speed":
            fan = str(args.get("fan"))
            pct = int(args.get("percent"))
            res = lan_printer.set_fan_speed(fan, pct)
            fan_cn = {"part": "模型冷却风扇", "aux": "辅助风扇", "chamber": "腔室排风扇"}.get(fan, fan)
            out = res
            summary = f"已将{fan_cn}调至 {res['percent']}%"

        elif tool_name == "pause_or_resume_print":
            act = str(args.get("action") or "").lower()
            if act not in {"pause", "resume"}:
                raise core.WorkflowError("仅支持 pause 或 resume")
            res = lan_printer.control_active_job(act)
            out = res
            summary = f"已向 P1S 发送{'暂停' if act == 'pause' else '继续'}打印指令"

        elif tool_name == "sync_ams_filaments":
            status = lan_printer.device_status(force=True)
            if status.get("state") != "online" or not isinstance(status.get("printer"), dict):
                raise core.WorkflowError(status.get("message") or "打印机当前离线，无法同步 AMS")
            res = filament_library.sync_from_device(status["printer"], status.get("updated_at"))
            out = {"sync": res["sync"], "summary": res["library"]["summary"]}
            summary = f"AMS 同步完成（新增 {len(res['sync']['added'])} / 更新 {len(res['sync']['updated'])}）"

        elif tool_name == "manage_filament_spool":
            act = str(args.get("action") or "")
            sid = str(args.get("spool_id") or "").strip()
            if act == "add":
                res = filament_library.add_spool(
                    material=str(args.get("material") or "PLA"),
                    color_hex=str(args.get("color_hex") or "#94A3B8"),
                    color_name=str(args.get("color_name") or ""),
                    brand=str(args.get("brand") or ""),
                    subtype=str(args.get("subtype") or ""),
                    name=str(args.get("name") or ""),
                    box_id=str(args.get("box_id") or ("box-unopened" if args.get("unopened") else "box-dry-a")),
                    nominal_weight_g=float(args.get("nominal_weight_g") or 1000.0),
                    remaining_grams=args.get("remaining_grams"),
                    remaining_percent=args.get("remaining_percent"),
                    unopened=bool(args.get("unopened", False)),
                    notes=str(args.get("note") or ""),
                )
                sp = res["spool"]
                out = {"spool": sp}
                summary = f"已入库 {sp['id']} · {sp['name']}"
            elif act == "update":
                res = filament_library.update_spool(
                    sid,
                    name=args.get("name"),
                    brand=args.get("brand"),
                    material=args.get("material"),
                    subtype=args.get("subtype"),
                    color_hex=args.get("color_hex"),
                    color_name=args.get("color_name"),
                    box_id=args.get("box_id"),
                    nominal_weight_g=args.get("nominal_weight_g"),
                    remaining_grams=args.get("remaining_grams"),
                    remaining_percent=args.get("remaining_percent"),
                    notes=args.get("note"),
                )
                sp = res["spool"]
                out = {"spool": sp}
                summary = f"已更新料卷 {sp['id']} · {sp['name']}"
            elif act == "move":
                res = filament_library.move_spool(
                    sid,
                    box_id=str(args.get("box_id") or ""),
                    ams_slot_number=int(args["ams_slot_number"]) if args.get("ams_slot_number") is not None else None,
                    push_to_printer=True,
                )
                sp = res["spool"]
                out = {"spool": sp, "printer_synced": res.get("printer_synced"), "evicted_spool_name": res.get("evicted_spool_name")}
                if res.get("printer_synced"):
                    summary = f"已将 {sp['id']} 装入 {sp['box_id']} 槽位 {args.get('ams_slot_number')} 并同步配置到 P1S"
                else:
                    summary = f"已将 {sp['id']} 移至 {sp['box_id']}"
            elif act == "use":
                res = filament_library.log_usage(sid, used_grams=float(args.get("used_grams") or 0), note=str(args.get("note") or ""))
                sp = res["spool"]
                out = {"spool": sp}
                summary = f"已扣减 {sid} 消耗 {args.get('used_grams')}g，剩余 {sp.get('remaining_grams')}g"
            elif act == "unseal":
                res = filament_library.unseal_spool(sid, box_id=str(args.get("box_id") or "box-dry-a"))
                sp = res["spool"]
                out = {"spool": sp}
                summary = f"已拆封 {sp['id']} 并移入 {sp['box_id']}"
            elif act == "mark_empty":
                res = filament_library.mark_empty(sid, note=str(args.get("note") or ""))
                out = {"spool": res["spool"]}
                summary = f"已将 {sid} 标记为空盘并保留待处理"
            elif act == "refill":
                res = filament_library.refill_spool(sid, weight_g=args.get("nominal_weight_g"), box_id=args.get("box_id"))
                sp = res["spool"]
                out = {"spool": sp}
                summary = f"已为 {sp['id']} 补充新卷（{sp.get('remaining_grams')}g）"
            else:
                raise core.WorkflowError(f"不支持的耗材操作：{act}")

        elif tool_name == "create_filament_box":
            res = filament_library.add_box(
                name=str(args.get("name") or ""),
                kind=str(args.get("kind") or "drybox"),
                capacity=int(args.get("capacity") or 6),
                description=str(args.get("description") or ""),
            )
            out = {"box": res["box"]}
            summary = f"已新建收纳盒「{res['box']['name']}」"

        elif tool_name == "save_custom_filament_profile":
            res = web_slicer.save_custom_filament(
                name=str(args.get("name") or ""),
                vendor=str(args.get("vendor") or ""),
                material=str(args.get("material") or "PLA"),
                inherits=str(args.get("inherits") or ""),
                nozzle_temp=int(args.get("nozzle_temp") or 215),
                bed_temp=int(args.get("bed_temp") or 55),
                flow_ratio=float(args.get("flow_ratio") or 0.98),
                max_volumetric_speed=float(args.get("max_volumetric_speed") or 20.0),
            )
            out = {"preset": res["preset"]}
            summary = f"已保存自定义耗材「{res['preset']['id']}」（将自动同步至 Mac Bambu Studio）"

        elif tool_name == "update_print_guard_config":
            allowed = {
                k: args[k]
                for k in ("enabled", "interval_seconds", "consecutive_threshold", "min_confidence", "auto_pause_p1s", "vision_model", "astrbot_enabled")
                if k in args and args[k] is not None
            }
            if not allowed:
                raise core.WorkflowError("请至少提供一项要修改的 AI 监工参数")
            res = print_guard.save_config(**allowed)
            out = {"config": res["config"]}
            summary = f"已更新 AI 监工配置（{', '.join(f'{k}={v}' for k, v in allowed.items())}）"

        elif tool_name == "run_print_guard_check_now":
            res = print_guard.run_check(manual=True)
            chk = res.get("check") or {}
            out = {"check": chk}
            summary = f"监工检测完成：{chk.get('verdict')}（置信度 {chk.get('confidence')}）· {chk.get('summary') or ''}"

        elif tool_name == "send_astrbot_test_push":
            res = print_guard.send_test_astrbot_push()
            out = res
            summary = "已通过 AstrBot 向微信发送带实时画面的测试推送"

        elif tool_name == "create_project":
            proj = core.new_project(
                str(args.get("name") or "").strip(),
                kind=str(args.get("kind") or "functional"),
                brief=str(args.get("brief") or "").strip(),
            )
            out: dict = {"project": proj}
            staged_id = str(args.get("staged_image_id") or "").strip()
            if staged_id:
                try:
                    from . import wechat_bridge
                    staged_file = wechat_bridge.resolve_staged_image(staged_id)
                    if staged_file and staged_file.is_file():
                        ref_rec = ai.save_reference_image(
                            proj["id"],
                            filename=staged_file.name,
                            data_base64=base64.b64encode(staged_file.read_bytes()).decode("ascii"),
                            label="微信发图参考",
                        )
                        out["reference_image"] = ref_rec
                        out["reference_path"] = ref_rec.get("path")
                except Exception as exc:
                    out["reference_attach_warning"] = str(exc)
            links["navigate_route"] = f"projects/{proj['id']}"
            summary = f"已新建项目 {proj['id']} · {proj['name']}" + (f"（已导入参考图 {out['reference_path']}）" if out.get("reference_path") else "")

        elif tool_name == "generate_concept_images":
            pid = str(args.get("project_id") or "").strip()
            raw_mode = str(args.get("mode") or "shape").strip()
            norm_mode = "three_view" if raw_mode in {"three_view", "orthographic"} else "shape"
            res = ai.generate_concepts(
                pid,
                prompt=str(args.get("prompt") or "").strip(),
                mode=norm_mode,
                count=max(2, min(4, int(args.get("count") or 2))),
                reference_path=str(args.get("reference_path") or "").strip() or None,
            )
            pp = core.project_path(pid)
            for idx, img_item in enumerate((res.get("images") or [])[:3], start=1):
                rel = img_item.get("path")
                if rel:
                    fp = core.safe_path(pp, rel, require_file=False)
                    if fp.is_file():
                        media_attachments.append({"path": str(fp), "mime": "image/png", "caption": f"{pid} 概念图 #{idx}"})
            out = {
                "round_id": res.get("id"),
                "image_count": len(res.get("images") or []),
                "mode": res.get("mode"),
                "image_paths": [im.get("path") for im in (res.get("images") or []) if im.get("path")],
            }
            links["navigate_route"] = f"ai/{pid}"
            summary = f"已为 {pid} 生成 {len(res.get('images') or [])} 张概念图"

        elif tool_name == "generate_or_build_cad":
            pid = str(args.get("project_id") or "").strip()
            eng = str(args.get("engine") or "cadquery")
            gen = ai.generate_cad(
                pid,
                prompt=str(args.get("prompt") or "").strip(),
                engine=eng,
                base_revision=args.get("base_revision") or None,
                reference_image_path=str(args.get("reference_image_path") or "").strip() or None,
            )
            rev = gen["revision"]
            out = {"project_id": pid, "revision": rev, "engine": eng, "generated": True}
            if args.get("auto_build", True):
                bld = ai.build_cad_revision(pid, revision=rev, engine=eng)
                out["built"] = True
                out["verified"] = (bld.get("build") or {}).get("verified")
                out["dimensions_mm"] = (bld.get("build") or {}).get("dimensions_mm")
                pp = core.project_path(pid)
                cover = pp / "Preview" / rev / "cover.png"
                if cover.is_file():
                    media_attachments.append({"path": str(cover), "mime": "image/png", "caption": f"{pid} {rev} 3D 渲染预览"})
                summary = f"已为 {pid} 生成并构建 {rev}（verified={out['verified']}，尺寸 {out['dimensions_mm']}）"
            else:
                summary = f"已为 {pid} 生成 {rev} CAD 脚本（尚未 Build）"
            links["navigate_route"] = f"projects/{pid}"

        elif tool_name == "run_visual_review":
            pid = str(args.get("project_id") or "").strip()
            res = ai.review_model(
                pid,
                revision=args.get("revision") or None,
                notes=str(args.get("notes") or "").strip(),
            )
            out = {"review_id": res.get("id"), "verdict": res.get("verdict"), "summary": (res.get("markdown") or "")[:900]}
            links["navigate_route"] = f"ai/{pid}"
            summary = f"已完成 {pid} 多视角视觉审查（结论：{res.get('verdict')}）"

        elif tool_name == "export_project_3mf":
            pid = str(args.get("project_id") or "").strip()
            rev = args.get("revision") or None
            path, fname = print_workflow.export_model_3mf(pid, revision=rev)
            st = ai.project_state(pid)
            used_rev = rev or st["project"].get("current_revision") or "v001"
            dl_url = f"/api/workflow/projects/{quote(pid, safe='')}/revisions/{quote(used_rev, safe='')}/{quote(fname, safe='')}"
            out = {"project_id": pid, "revision": used_rev, "filename": fname, "download_url": dl_url}
            links["download_url"] = dl_url
            links["bambu_studio_url"] = dl_url
            links["filename"] = fname
            summary = f"已导出 {fname}，可直接点击下方按钮发送到 Bambu Studio"

        elif tool_name == "save_workspace_note":
            target = str(args.get("target") or "profile")
            res = ai.save_role_note(
                role,
                target=target,
                note=str(args.get("note") or ""),
                quote=str(args.get("quote") or ""),
            )
            out = {"saved_path": f"Context/{target}.md", "ok": True}
            summary = f"已通过版本校验写入 Context/{target}.md"

        elif tool_name == "upsert_automation_rule":
            res = automations.save_rule(
                rule_id=args.get("rule_id") or None,
                name=str(args.get("name") or ""),
                description=str(args.get("description") or ""),
                enabled=bool(args.get("enabled", True)),
                trigger=args.get("trigger") or {},
                conditions=args.get("conditions") or None,
                actions=args.get("actions") or [],
                cooldown_seconds=int(args.get("cooldown_seconds") if args.get("cooldown_seconds") is not None else 300),
            )
            rule = res["rule"]
            out = {"rule": rule}
            links["navigate_route"] = "automations"
            summary = f"已保存自动化规则「{rule['name']}」（{'已启用' if rule['enabled'] else '已停用'}）"

        elif tool_name == "test_automation_rule":
            rid = str(args.get("rule_id") or "").strip()
            res = automations.test_run_rule(rid)
            entry = res["log"]
            out = {"log": entry}
            links["navigate_route"] = "automations"
            summary = f"已试跑「{entry['rule_name']}」：{'全部动作成功' if entry['ok'] else '部分动作失败'}"

        # ---- L3: High-Risk / Destructive / Physical Print Start -> Queue Pending Card ----
        elif tool_name == "request_stop_print":
            live = lan_printer.device_status(force=True)
            pr = live.get("printer") or {}
            gstate = str(pr.get("gcode_state") or "").upper()
            if live.get("state") != "online" or gstate not in {"RUNNING", "PAUSE", "PREPARE"}:
                raise core.WorkflowError(f"当前没有正在执行的打印任务（设备状态：{gstate or live.get('state')}）")
            reason = str(args.get("reason") or "用户请求停止当前打印").strip()
            pending_action = _create_pending_action(
                role=role,
                tool=tool_name,
                title="停止当前打印任务",
                summary=f"将向 P1S（{live.get('lan_ip')}）发送强制停止（stop）指令，当前任务将被中断且无法恢复。",
                details=[
                    f"当前任务：{pr.get('current_print') or '未知'}",
                    f"当前状态：{gstate} · 进度 {pr.get('progress')}%",
                    f"操作原因：{reason}",
                ],
                payload={"reason": reason},
            )
            out = {"queued_for_confirmation": True, "action_id": pending_action["id"], "message": "已生成待确认卡片，等待用户在界面点击「确认执行」。"}
            summary = "已生成「停止打印」待确认卡片（等待用户点击确认）"

        elif tool_name == "request_delete_history_items":
            raw_items = args.get("items") or []
            if not isinstance(raw_items, list) or not raw_items:
                raise core.WorkflowError("请提供至少一条要删除的 SD 卡文件信息")
            validated_items = []
            details = []
            total_bytes = 0
            for it in raw_items[:300]:
                folder = str(it.get("folder") or "/cache").strip()
                fname = lan_history.validate_sd_download(folder, str(it.get("filename") or ""))
                sz = int(it.get("size") or 0)
                total_bytes += sz
                validated_items.append(
                    {
                        "folder": folder,
                        "filename": fname,
                        "size": sz,
                        "sibling_gcodes": [s for s in (it.get("sibling_gcodes") or []) if isinstance(s, str)],
                        "thumb_filename": it.get("thumb_filename") or None,
                    }
                )
                details.append(f"{folder}/{fname}" + (f" ({_fmt_bytes(sz)})" if sz else ""))
            reason = str(args.get("reason") or "清理 P1S SD 卡空间").strip()
            pending_action = _create_pending_action(
                role=role,
                tool=tool_name,
                title=f"从 P1S SD 卡永久删除 {len(validated_items)} 条记录",
                summary=f"将永久删除以下 SD 卡文件（含配对 G-code 缓存，预计释放 {_fmt_bytes(total_bytes)}），不可恢复。",
                details=details[:8] + ([f"……及另外 {len(details) - 8} 个文件"] if len(details) > 8 else []) + [f"原因：{reason}"],
                payload={"items": validated_items, "reason": reason},
            )
            out = {
                "queued_for_confirmation": True,
                "action_id": pending_action["id"],
                "confirm_code": pending_action["confirm_code"],
                "count": len(validated_items),
            }
            summary = f"已生成「删除 {len(validated_items)} 条 SD 卡文件」待确认（确认码 {pending_action['confirm_code']}）"

        elif tool_name == "request_cleanup_history_before":
            date_str = str(args.get("before_date") or "").strip()
            try:
                cutoff_date = dt.date.fromisoformat(date_str[:10])
            except ValueError as exc:
                raise core.WorkflowError("日期格式无效，请使用 YYYY-MM-DD（例如 2026-11-01）") from exc
            local_tz = dt.timezone(dt.timedelta(hours=8))
            cutoff_dt = dt.datetime(cutoff_date.year, cutoff_date.month, cutoff_date.day, 0, 0, 0, tzinfo=local_tz)
            include_prints = bool(args.get("include_prints", True))
            include_timelapses = bool(args.get("include_timelapses", True))
            if not include_prints and not include_timelapses:
                raise core.WorkflowError("请至少选择清理打印历史或延时视频中的一项")

            hist = lan_history.view(force=True)
            matched_items: list[dict] = []
            details: list[str] = []
            total_bytes = 0
            print_cnt = 0
            tl_cnt = 0

            if include_prints:
                for it in hist.get("items") or []:
                    cdt = _parse_iso_dt(it.get("created_at") or it.get("started_at"))
                    if cdt is None or cdt >= cutoff_dt:
                        continue
                    folder = str(it.get("sd_folder") or "/cache")
                    raw_fn = str(it.get("raw_filename") or "").strip()
                    if not raw_fn:
                        continue
                    fname = lan_history.validate_sd_download(folder, raw_fn)
                    sz = int(it.get("total_sd_bytes") or it.get("file_size") or 0)
                    total_bytes += sz
                    print_cnt += 1
                    matched_items.append(
                        {
                            "folder": folder,
                            "filename": fname,
                            "size": sz,
                            "sibling_gcodes": [s for s in (it.get("sibling_gcodes") or []) if isinstance(s, str)],
                            "thumb_filename": None,
                        }
                    )
                    details.append(f"[打印] {it.get('created_at', '')[:10]} · {fname} ({_fmt_bytes(sz)})")

            if include_timelapses:
                for tl in hist.get("timelapses") or []:
                    cdt = _parse_iso_dt(tl.get("created_at"))
                    if cdt is None or cdt >= cutoff_dt:
                        continue
                    folder = str(tl.get("sd_folder") or "/timelapse")
                    raw_fn = str(tl.get("raw_filename") or tl.get("name") or "").strip()
                    if not raw_fn:
                        continue
                    fname = lan_history.validate_sd_download(folder, raw_fn)
                    sz = int(tl.get("size") or 0)
                    total_bytes += sz
                    tl_cnt += 1
                    matched_items.append(
                        {
                            "folder": folder,
                            "filename": fname,
                            "size": sz,
                            "sibling_gcodes": [],
                            "thumb_filename": tl.get("thumb_filename") or None,
                        }
                    )
                    details.append(f"[延时] {tl.get('created_at', '')[:10]} · {fname} ({_fmt_bytes(sz)})")

            if not matched_items:
                out = {
                    "queued_for_confirmation": False,
                    "matched_count": 0,
                    "before_date": cutoff_date.isoformat(),
                    "message": f"未找到 {cutoff_date.isoformat()} 之前的历史打印文件或延时视频，无需清理。",
                }
                summary = f"{cutoff_date.isoformat()} 之前没有需要清理的 SD 卡文件"
            else:
                reason = str(args.get("reason") or f"按日期清理 {cutoff_date.isoformat()} 之前的 SD 卡文件").strip()
                scope_parts = []
                if print_cnt:
                    scope_parts.append(f"{print_cnt} 条打印历史")
                if tl_cnt:
                    scope_parts.append(f"{tl_cnt} 条延时视频")
                scope_text = " + ".join(scope_parts)
                pending_action = _create_pending_action(
                    role=role,
                    tool=tool_name,
                    title=f"清理 {cutoff_date.isoformat()} 之前的 SD 卡文件（共 {len(matched_items)} 项）",
                    summary=f"将永久删除 {scope_text}，预计释放 {_fmt_bytes(total_bytes)}，删除后不可恢复。",
                    details=details[:8] + ([f"……及另外 {len(details) - 8} 项"] if len(details) > 8 else []) + [f"原因：{reason}"],
                    payload={"items": matched_items[:300], "before_date": cutoff_date.isoformat(), "reason": reason},
                )
                out = {
                    "queued_for_confirmation": True,
                    "action_id": pending_action["id"],
                    "confirm_code": pending_action["confirm_code"],
                    "before_date": cutoff_date.isoformat(),
                    "print_count": print_cnt,
                    "timelapse_count": tl_cnt,
                    "total_count": len(matched_items),
                    "estimated_freed": _fmt_bytes(total_bytes),
                }
                summary = f"已找到 {cutoff_date.isoformat()} 之前 {scope_text}（预计释放 {_fmt_bytes(total_bytes)}），待确认码 {pending_action['confirm_code']}"

        elif tool_name == "request_delete_project":
            pid = str(args.get("project_id") or "").strip()
            st = ai.project_state(pid)
            proj = st["project"]
            reason = str(args.get("reason") or "用户请求删除项目").strip()
            pending_action = _create_pending_action(
                role=role,
                tool=tool_name,
                title=f"永久删除项目 {proj['id']} · {proj['name']}",
                summary="将永久删除该项目的全部设计文件、预览与记录，不可恢复。",
                details=[f"项目：{proj['id']} · {proj['name']}", f"当前版本：{proj.get('current_revision') or '无'}", f"原因：{reason}"],
                payload={"project_id": proj["id"], "reason": reason},
            )
            out = {"queued_for_confirmation": True, "action_id": pending_action["id"]}
            summary = f"已生成「删除项目 {proj['id']}」待确认卡片"

        elif tool_name == "request_delete_filament_spool":
            sid = str(args.get("spool_id") or "").strip()
            lib = filament_library.view()
            sp = next((s for s in lib["spools"] if s["id"] == sid), None)
            if not sp:
                raise core.WorkflowError(f"未找到料卷 {sid}")
            reason = str(args.get("reason") or "移除已用完空盘或废料卷").strip()
            pending_action = _create_pending_action(
                role=role,
                tool=tool_name,
                title=f"删除耗材料卷 {sp['id']} · {sp['name']}",
                summary="将从耗材库永久移除该料卷及其消耗记录。",
                details=[f"料卷：{sp['id']} · {sp['name']} ({sp['brand']})", f"当前状态：{sp['status']} · 所在盒：{sp['box_id']}", f"原因：{reason}"],
                payload={"spool_id": sid, "reason": reason},
            )
            out = {"queued_for_confirmation": True, "action_id": pending_action["id"]}
            summary = f"已生成「删除料卷 {sid}」待确认卡片"

        elif tool_name == "request_delete_filament_box":
            bid = str(args.get("box_id") or "").strip()
            lib = filament_library.view()
            bx = next((b for b in lib["boxes"] if b["id"] == bid), None)
            if not bx:
                raise core.WorkflowError(f"未找到收纳盒 {bid}")
            if bx.get("kind") in {"ams", "empty_bin"}:
                raise core.WorkflowError("AMS 在机盒与空盘待处理区不允许删除")
            reason = str(args.get("reason") or "删除闲置空收纳盒").strip()
            pending_action = _create_pending_action(
                role=role,
                tool=tool_name,
                title=f"删除耗材收纳盒「{bx['name']}」",
                summary="仅允许删除空收纳盒，删除后不可恢复。",
                details=[f"收纳盒：{bx['name']} ({bid})", f"原因：{reason}"],
                payload={"box_id": bid, "reason": reason},
            )
            out = {"queued_for_confirmation": True, "action_id": pending_action["id"]}
            summary = f"已生成「删除收纳盒 {bx['name']}」待确认卡片"

        elif tool_name == "request_delete_automation_rule":
            rid = str(args.get("rule_id") or "").strip()
            av = automations.list_view()
            rule = next((r for r in av["rules"] if r["id"] == rid), None)
            if not rule:
                raise core.WorkflowError(f"未找到自动化规则 {rid}")
            reason = str(args.get("reason") or "删除自动化规则").strip()
            pending_action = _create_pending_action(
                role=role,
                tool=tool_name,
                title=f"删除自动化规则「{rule['name']}」",
                summary="删除后该规则将不再自动触发。",
                details=[f"规则：{rule['name']} ({rid})", f"原因：{reason}"],
                payload={"rule_id": rid, "reason": reason},
            )
            out = {"queued_for_confirmation": True, "action_id": pending_action["id"]}
            summary = f"已生成「删除自动化规则 {rule['name']}」待确认卡片"

        elif tool_name == "request_skip_objects":
            raw_ids = args.get("object_ids") if isinstance(args.get("object_ids"), list) else []
            clean_ids = sorted({int(x) for x in raw_ids if str(x).isdigit() and int(x) > 0})
            if not clean_ids:
                raise core.WorkflowError("请提供至少一个有效的正整数零件 identify_id")
            live = lan_printer.device_status(force=True)
            pr = live.get("printer") or {}
            gstate = str(pr.get("gcode_state") or "").upper()
            if live.get("state") != "online" or gstate not in {"RUNNING", "PAUSE", "PREPARE"}:
                raise core.WorkflowError(f"当前设备状态为 {gstate or '离线'}，仅在打印进行中才可跳过零件")
            reason = str(args.get("reason") or "局部翻车跳过单个零件").strip()
            pending_action = _create_pending_action(
                role=role,
                tool=tool_name,
                title=f"跳过打印盘零件（{', '.join('#' + str(i) for i in clean_ids)}）",
                summary="此操作在当前打印任务中不可撤销；跳过后其余未选零件将继续打印。",
                details=[
                    f"当前任务：{pr.get('current_print') or '未知'}（状态：{gstate}）",
                    f"待跳过零件 ID：{', '.join('#' + str(i) for i in clean_ids)}",
                    f"原因：{reason}",
                ],
                payload={"object_ids": clean_ids, "reason": reason},
            )
            out = {"queued_for_confirmation": True, "action_id": pending_action["id"]}
            summary = f"已生成「跳过零件 {', '.join('#' + str(i) for i in clean_ids)}」待确认卡片"

        elif tool_name == "request_start_print":
            pid = str(args.get("project_id") or "").strip()
            jid = str(args.get("job_id") or "").strip()
            job_dir = core.job_path(pid, jid)
            job = core.read_json(job_dir / "job.json")
            sha = job.get("artifact_sha256") or ""
            if not sha:
                raise core.WorkflowError("该切片任务缺少校验哈希，请先在工作台核对切片文件")
            live = lan_printer.device_status(force=True)
            model_name = (live.get("printer") or {}).get("model") or "Bambu Lab P1S"
            use_ams = bool(args.get("use_ams", True))
            ams_slot = int(args.get("ams_slot", 0))
            bed_leveling = bool(args.get("bed_leveling", True))
            timelapse = bool(args.get("timelapse", False))
            pending_action = _create_pending_action(
                role=role,
                tool=tool_name,
                title=f"启动实体打印 · {pid} ({job.get('name') or jid})",
                summary="确认后将上传切片至 P1S 并立即启动实体打印，请务必先检查热床已清理、打印板已放好。",
                details=[
                    f"目标设备：{model_name}（当前状态：{(live.get('printer') or {}).get('gcode_state') or live.get('state')}）",
                    f"切片任务：{jid} · 版本 {job.get('revision') or '—'}",
                    f"供料方式：{'AMS 槽位 ' + str(ams_slot + 1) if use_ams else '外挂料盘'}",
                    f"自动调平：{'开启' if bed_leveling else '关闭'} · 延时摄影：{'开启' if timelapse else '关闭'}",
                ],
                payload={
                    "project_id": pid,
                    "job_id": jid,
                    "printer_model": model_name,
                    "job_sha256": sha,
                    "use_ams": use_ams,
                    "ams_slot": ams_slot,
                    "bed_leveling": bed_leveling,
                    "timelapse": timelapse,
                },
                requires_bed_clear=True,
            )
            out = {"queued_for_confirmation": True, "action_id": pending_action["id"]}
            summary = f"已生成「启动实体打印 {pid}」待确认卡片（需勾选热床已清理后确认）"

        else:
            raise core.WorkflowError(f"未知工具：{tool_name}")

        ui_record = {
            "tool": tool_name,
            "level": level,
            "label": label,
            "ok": True,
            "summary": summary,
            "links": links or None,
            "media_attachments": media_attachments or None,
        }
        return {"ok": True, **out}, ui_record, pending_action

    except Exception as exc:
        err_text = str(exc)
        ui_record = {
            "tool": tool_name,
            "level": level,
            "label": label,
            "ok": False,
            "summary": err_text,
            "links": None,
        }
        return {"ok": False, "error": err_text}, ui_record, None
