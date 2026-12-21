<p align="center">
  <img src="Harness/studio/public/logo-full.svg" alt="AI-3DLab" width="320" />
</p>

<h1 align="center">AI-3DLab</h1>

<p align="center">
  <strong>源码公开的全栈 AI 3D 打印工作室（原生适配拓竹 Bambu Lab P1S + AMS 局域网直连）</strong><br/>
  局域网直连 · OpenAI 原生设计建模 · 多色 3MF 斜切拆件 · AI 炒面监工 · 打印中跳过零件 · 拟物耗材库 · 微信双向控机 · 打印成本账本 · Docker 私有化部署
</p>

<p align="center">
  <a href="https://github.com/davidren0513"><img src="https://img.shields.io/badge/Maintainer-David%20Ren%20(@davidren0513)-0066e6?style=flat-square&logo=github" alt="Author" /></a>
  <a href="LICENSE.md"><img src="https://img.shields.io/badge/PrintLab-PolyForm%20Noncommercial%201.0.0-0ea5e9?style=flat-square" alt="PrintLab 非商用许可" /></a>
  <a href="NOTICE.txt"><img src="https://img.shields.io/badge/Original%20additions-MITNC--1.0-b42318?style=flat-square" alt="独立原创部分 MITNC-1.0" /></a>
  <img src="https://img.shields.io/badge/Docker-OpenWrt%20%2F%20NAS%20%2F%20Linux-2496ed?style=flat-square&logo=docker&logoColor=white" alt="Docker" />
  <img src="https://img.shields.io/badge/Printer-Bambu%20Lab%20P1S%20%2B%20AMS%20(LAN%20Direct)-10b981?style=flat-square" alt="Printer" />
  <img src="https://img.shields.io/badge/Frontend-React%2019%20%2B%20Three.js%20%2B%20Mobile%20Ready-8b5cf6?style=flat-square" alt="Frontend" />
</p>

> **新手必看**：如果你是第一次接触 Docker、拓竹局域网直连、AstrBot 微信对接或 ZeroTier 外网访问，请直接按 **[📘 新手从 0 到 1 完整配置指引（docs/BEGINNER_GUIDE.md）](docs/BEGINNER_GUIDE.md)** 一步步操作，全程保姆级命令与验收检查！

> **English Summary**: **AI-3DLab** is an independent, open-source, self-hosted AI 3D printing workbench maintained by **David Ren ([@davidren0513](https://github.com/davidren0513))**, deeply evolved from [AFangTeam/PrintLab](https://github.com/AFangTeam/PrintLab) (not affiliated with Bambu Lab). It replaces external desktop-agent/Bambuddy dependencies with **native OpenAI API integration**, **direct Bambu LAN MQTT/FTPS/Camera connectivity**, **Docker/OpenWrt deployment**, a **unified AI Assistant with 40+ L1/L2/L3 tools**, **2-stage automatic watertight CAD mesh repair**, a **150 MB multi-color 3MF AI 3D Editor with free oblique seam splitting**, **real-time AI Spaghetti Print Guard**, **Skip Objects**, a **skeuomorphic Filament Vault (dual/multi-color spools, 140 official Bambu swatches, creatable dropdowns & unique AMS drag-and-drop)**, an **Automation Engine (non-blocking delays, 14 triggers, 11 actions, conditions & Webhook)**, **AstrBot WeChat bidirectional natural-language control**, **SD Card total-capacity & category analytics**, a **Print Cost Ledger with CSV export**, **ZeroTier remote VPN guidance**, and **mobile-first responsive UX**.

---

## 作者与开源致谢

- **二次开发与维护作者**：**David Ren** — [https://github.com/davidren0513](https://github.com/davidren0513)
- **上游参考与致谢**：本项目的基础工作空间架构、共享上下文文档规范（`Context/`、`Library/`、`Project/`）以及「绝不自动触发实体打印」的安全审批理念，借鉴参考了开源项目 **[AFangTeam/PrintLab](https://github.com/AFangTeam/PrintLab)**（原作者：AFangTeam / 阿方 Eric）。
- **相关开源生态致谢**：[CadQuery](https://github.com/CadQuery/cadquery)、[Blender](https://www.blender.org/)、[Three.js](https://threejs.org/)、[trimesh](https://github.com/mikedh/trimesh)、[AstrBot](https://github.com/AstrBotDevs/AstrBot)、[Bambu Studio](https://github.com/bambulab/BambuStudio)。

---

## 界面预览（桌面端 & 手机端）

### 桌面端核心工作台

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/01-overview.png" alt="总览仪表盘与打印图册" /><br/>
      <strong>总览仪表盘 &amp; P1S 打印图册</strong>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/02-ai-advisor.png" alt="统一 AI 助理顾问" /><br/>
      <strong>AI 助理顾问（统一全站工具对话 + L1/L2/L3 权限）</strong>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/03-ai-studio.png" alt="AI 设计台" /><br/>
      <strong>AI 设计台（概念图 → 三视图 → CadQuery 建模）</strong>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/04-ai-3d-editor.png" alt="AI 3D 编辑工作台" /><br/>
      <strong>AI 3D 编辑（多色 3MF 解析 / AMS 配色 / 自由斜切拆件）</strong>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/05-device-control.png" alt="设备直连与快捷控制" /><br/>
      <strong>P1S 局域网直连、实时控制、摄像头与跳过零件</strong>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/06-filament-vault.png" alt="拟物耗材库" /><br/>
      <strong>拟物耗材库（AMS 拖放唯一绑定 &amp; 自动扣料）</strong>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/07-history-sd.png" alt="打印历史与 SD 卡存储分布" /><br/>
      <strong>打印历史 &amp; P1S SD 卡分类存储占用细化条</strong>
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/08-cost-ledger.png" alt="打印成本账本" /><br/>
      <strong>打印成本账本（料费/电费统计 &amp; 一键导出 CSV）</strong>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/screenshots/09-user-guide.png" alt="内置交互式使用指南" width="88%" /><br/>
  <strong>内置交互式「使用指南」（分类检索 + 一键跳转模块）</strong>
</p>

### 手机端响应式适配（支持 ZeroTier 外网随手控机）

<p align="center">
  <img src="docs/screenshots/10-mobile-overview.png" alt="手机端总览与底部快捷栏" width="36%" />
  &nbsp;&nbsp;&nbsp;&nbsp;
  <img src="docs/screenshots/11-mobile-advisor.png" alt="手机端 AI 助理顾问" width="36%" />
</p>

---

## 基于原版 PrintLab 的全面优化与新增功能总览

相较于原版依赖「桌面端 Codex 对话 + 本地 Bambuddy 服务」的工作台形态，本版本围绕 **「局域网 Docker 独立运行 + 网页/微信一站式掌控 + AI 深度赋能 3D 建模与打印全周期」** 进行了全面重构与功能扩展：

### 原版 vs 本版核心差异对比

| 能力维度 | 原版 PrintLab | 本版 AI-3DLab（by @davidren0513） |
| --- | --- | --- |
| **部署架构** | 依赖 Mac/Windows 本机桌面环境运行 | **原生支持 Docker / OpenWrt 软路由 / NAS 私有化部署**，手机与局域网设备随时访问 |
| **AI 驱动方式** | 依赖外部 Codex / 桌面 Agent 复制粘贴提示词 | **直接内置 OpenAI API（兼容中转/自定义 Base URL）**，网页端一键刷新并自由切换模型 |
| **打印机连接** | 需额外安装并对接 Bambuddy 中转服务 | **原生局域网直连（TLS MQTT 8883 + FTPS 990 + TLS Camera 6000）**，配合开发者模式实现全双向控制 |
| **AI 协作角色** | Sarah + Mike 两个割裂的外部对话提示词 | **重构为统一「AI 助理顾问」内置对话窗口**，集成 40+ 全站工具与 L1/L2/L3 分级确认卡片 |
| **3D 建模与编辑** | 仅支持外部 Text-to-CAD 生成 | **新增「AI 设计台」+「AI 3D 编辑」**：概念图参考三视图、两阶段自动水密网格修复、多色 3MF 解析、0ms AMS 配色、自由 3D 斜切拆件与连接销生成 |
| **打印监控与保救** | 无摄像头、无炒面检测、无跳过零件 | **新增实时摄像头流 + AI 视觉炒面监工（自动暂停 + 微信图文告警）+ 打印中「跳过零件」** |
| **耗材管理** | 只读展示列表 | **重构为拟物「耗材库」**：AMS/防潮盒/未拆封/空盘自动按类排序、双色/多色拟物料盘、140 种拓竹官方系列色板、材质/品牌/子系列可新增下拉框、鼠标拖放唯一绑定 AMS、完工自动扣料、与 Bambu Studio 双向同步 |
| **历史、空间与成本** | 仅显示历史记录列表 | **新增分页、批量删除、延时视频在线倍速播放、SD 卡总容量/分类占用/剩余空间可视化、宿主机「设备资源」与「打印成本账本 + CSV 导出」** |
| **远程与自动化** | 无 | **新增「自动化中心（支持多段延迟、前置条件、14 触发器、11 动作与自定义 Webhook）」+「AstrBot 微信双向自然语言控机 `/bambu`」**（含发图建模与 6 位确认码安全保护） |
| **界面与移动端** | 桌面端固定布局、旧英文外部指南链接 | **Crystal Blue 玻璃拟态视觉重构 + 内置交互式中文「使用指南」+ 手机端底部 5 键快捷导航与全站触控适配** |

---

### 详细新增与优化模块清单

#### 1. 架构重构：OpenAI 原生接入 & Docker / OpenWrt 私有化部署
- **OpenAI API 原生引擎**（`Harness/printlab/ai.py` / `ai_api.py`）：API Key 以 `0600` 权限仅本地存储于 `Runtime/private/openai.json`，支持一键测试连接、动态拉取并选择文本/代码/图像/视觉模型。
- **Docker 一键容器化**（`Dockerfile` / `docker-compose.yml` / `docs/DOCKER.md`）：内置 Python 3.12、FastAPI、CadQuery、trimesh、Blender 4.3（无头软件渲染）与 React 19 前端，完美适配 OpenWrt 软路由、群晖/绿联 NAS 与 Linux 服务器。
- **局域网直连协议栈**（`lan_printer.py` / `lan_history.py` / `lan_camera.py`）：直连 P1S TLS MQTT `8883`（实时遥测与双向控制）、隐式 FTPS `990`（历史/延时视频/3MF 元数据/删除清理）与 TLS Camera `6000`（抓拍与 MJPEG 实时流），网页右上角弹窗一键配置 IP/访问码/序列号。

#### 2. 统一「AI 助理顾问」与三级安全工具体系
- 合并原「配置与队伍」中的 Sarah 与 Mike 双角色，升级为单一 **「AI 助理顾问」**（`Onboarding.jsx` + `role_tools.py`），自动读取实时设备、AMS、监工、自动化、SD 卡与成本账本状态，支持随时一键刷新全景自我介绍。
- **40+ 全站工具 + L1/L2/L3 三级权限模型**：
  - **L1（只读查询）**：自动执行设备状态、摄像头看图、耗材库、自定义预设、SD 卡分类空间、打印成本账本、盘面可跳过零件、监工与自动化查询。
  - **L2（常规操作）**：自动执行开关灯、调速度/风扇、暂停/继续、AMS 同步、料卷/收纳盒/自定义耗材管理、修改监工与自动化、新建项目/生图/CAD 构建/视觉审查/导出 3MF，并输出可追溯回执与直达按钮。
  - **L3（高危与物理边界）**：停止打印、跳过零件、删除/按日期清理 SD 卡、删除项目/料卷/规则、启动实体打印，**绝不擅自执行**，强制弹出待确认卡片由人工点击确认。

#### 3. AI 设计台与工作流体验优化
- API 配置收纳为二级弹窗，保持设计台主区简洁。
- **三视图生成支持参考已有概念图**，显著提升多视角造型一致性。
- **两阶段自动水密修复与中文构建诊断**（`build_model.py` / `core.py`）：自适应收紧 CadQuery STL 离散公差；若遇到 OpenCASCADE 布尔缝隙导致 `watertight=false`，自动依次尝试 Blender `bmesh` 无损拓扑补洞（0.0 mm 尺寸零漂移）与体素流形兜底，并同步更新 GLB/预览图；构建失败时展示直观中文失败项、小尺寸（`< 20 mm`）单位提醒，并允许失败版本直接重试构建。
- **多视角视觉审查历史升级**：支持跨项目查看所有历史审查记录，而非仅展示最新一条。
- **一键发送 Bambu Studio**：生成的 `.3mf` 模型可直接从网页唤起本地 Mac / Windows Bambu Studio 导入切片。

#### 4. 全新「AI 3D 编辑」工作台（导入 / 多色解析 / AMS 配色 / 自由斜切拆件）
- **150 MB 流式进度导入**（`model_editor.py` / `ModelEditor.jsx`）：磁盘流式分块上传 + 实时上传/解析进度条；零 DOM 字节流解析器轻松处理数百万面大型 `.3mf`（实测 45.5 MB / 388 万面无 OOM 稳定解析），并自动对齐 Z-up 热床坐标系与虚拟热床网格。
- **Bambu 多色涂色解码**：原生解析 Bambu Studio `paint_color` 四叉树多色属性，导入即还原多色外观。
- **0ms 实时 AMS 配色**：整体改色即时前端预览，不盲目调用 AI 重建；确认满意后点击「确认 AI 上色」或下载确认弹窗后再生成导出多色 `.3mf`。
- **AI 拆件 + 高自由度自定义 3D 斜切**：
  - 支持 AI 对话拆件，也支持在 3D 视图添加多个切面，利用 Three.js `TransformControls` 进行 **平移（Move）/ 旋转斜切（Rotate）/ 缩放切面范围（Scale）** 局部精准切割。
  - 采用 **Blender `bmesh` 拓扑无缝切割**（`_blender_seam_split`），消除布尔盒假切壁与碎屑，保证每个零件水密封闭，并自动生成垂直于切面的连接销/卡扣。
  - 拆件作为最后一步自动锁定整体编辑，支持取消拆件或通过修改日志一键回退任意历史版本。

#### 5. 设备快捷控制、实时画面、AI 炒面监工与打印中「跳过零件」
- **0ms 乐观响应控机**（`DeviceControls.jsx`）：照明灯、四档速度（静音/标准/运动/狂暴）、三路风扇及暂停/继续/停止即时响应。
- **实时摄像头与 AI 炒面监工**（`DeviceCamera.jsx` / `PrintGuard.jsx` / `print_guard.py`）：支持定时调用视觉模型（如 `gpt-4.1-mini`）巡检打印画面，连续达到异常阈值自动暂停 P1S 并通过 **AstrBot 微信推送图文告警**。
- **打印中「跳过零件」**（`SkipObjects.jsx` / `lan_printer.skip_objects`）：多件同盘打印时自动解析当前 `.3mf` 的 `slice_info.config` + `plate_1.json` + `plate_1.png`，支持热床俯视图直接框选、列表多选或手动 `identify_id` 兜底，经不可撤销二次确认后按 Bambu 累积协议发送 MQTT `skip_objects` 仅跳过故障件。

#### 6. 拟物「耗材库」& 拓竹官方色板 & 双色料盘 & 唯一料卷 AMS 拖放
- **拟物分盒视图与自动按类排序**（`FilamentLibrary.jsx` / `filament_library.py`）：严格按 **AMS 在机盒 → 密封防潮箱 → 未拆封库存 → 耗材展示柜 → 桌面料架 → 空盘待处理区** 顺序及名称自然排序展示，支持自由增删改收纳盒。
- **双色 / 多色拟物料盘 & 拓竹官方 140 色板**：
  - 按拓竹官方系列（`PLA Basic`、`PLA Matte`、`PLA Silk`、`丝绸双色/多色`、`金属/星空/夜光/大理石/木纹`、`PETG HF/透明`、`TPU/ABS/ASA/碳纤` + 自动「已用色」）分类；
  - 支持单色/双色自由取色与双色/多色/丝绸/星空/夜光/透明真实拟物料盘渲染，同步体现在卡片、进度条与材质色带。
- **统一可新增下拉框 & 切片配置联动**：入库/编辑弹窗的「材质分类」「子系列」「品牌」统一为可搜索、可原地新增并记住历史项的现代下拉框；关联已同步的三方自定义切片配置后自动联动回填品牌、材质与子系列。
- **三方耗材唯一性拖放 & 自动扣料**：鼠标将库存料卷拖入 AMS 槽位即完成唯一绑定，并自动通过 P1S 开发者模式将颜色/材料/温度/配置 ID 写入打印机；打印完工自动扣除消耗克数。
- **自定义耗材双向同步**（`CustomFilamentModal.jsx` / `scripts/sync_bambu_filaments.py`）：支持网页新增、一键复制新建与编辑，自动与 Mac 端 Bambu Studio 保持一致同步。

#### 7. 打印历史升级、SD 卡总容量与存储分布条、打印成本账本
- **打印历史增强**（`History.jsx`）：支持每页 10 / 20 条分页、关键词检索、批量删除 SD 卡记录，以及 **延时摄影 `.avi` 在线 0.5×/1×/2× 倍速流式预览**（边下边播 + 本地缓存秒开重播）。
- **P1S SD 卡总容量与存储分布可视化条**（`SdStorageBar.jsx` / `lan_history.py`）：同时展示于「打印历史」与「设备资源」；支持展示 **SD 卡总容量、已用比例与剩余可用空间**（默认智能估算，支持一键设置 `32 / 64 / 128 / 256 / 512 GB` 或自定义实际卡容量），彩色堆叠条按总容量比例呈现切片模型、延时摄影、`/ipcam` 监控录像、缓存日志与剩余空间，列出最占空间 Top 8 文件，支持安全一键清理过期文件（自动保护打印中任务）。
- **打印成本账本**（`CostLedger.jsx` / `cost_ledger.py` / `ledger_api.py`）：
  - 可配置各类材料单价（元/kg）、电费（元/度）、P1S 平均功耗（W）与设备折旧；
  - 支持 **「同步切片用量」** 直接从 SD 卡 `.3mf` 切片头提取真实耗材克数与耗时；
  - 支持标注 `自用` / `代打（含报价与毛利核算）` / `失败报废` / `测试件`、手动记账，以及 **Excel 兼容 UTF-8 BOM 一键导出 CSV 账单**。

#### 8. 自动化引擎（多段延迟 / 前置条件 / Webhook）& AstrBot 微信双向控机
- **自动化中心**（`Automations.jsx` / `automations.py`）：
  - **14 种触发器**：覆盖打印开始/完成/暂停/异常、**打印进度达到指定 %**、**打印到达指定层数**、**完工后热床冷却至目标温度**、**喷嘴高温阈值**、打印中周期循环、每日定时、耗材余量/材质库存/AMS 湿度/SD 卡占用告警；
  - **11 种动作 & 非阻塞多段延迟**：支持在动作链中任意插入 **`delay`（1 秒 – 24 小时）**（后台线程运行不阻塞调度，等待结束后自动刷新实时状态与摄像头抓拍图，支持顶部实时查看与一键取消）、微信图文推送、**自定义 Webhook 推送**（自动适配企业微信群机器人 / 钉钉 / 飞书 / 通用 JSON）、开关灯、调速度/风扇、**热床/喷嘴控温**、**暂停打印**、同步 AMS 与 **自动清理 SD 卡旧文件**；
  - **可选前置条件 & 10 个一键模板**：支持按生效时间段（兼容跨午夜，如 `22:00–07:00`）与设备状态限定执行，支持步骤上下排序与 12 步复合编排。
- **AstrBot 微信插件**（`Integrations/astrbot_plugin_bambulab/` + `wechat_bridge.py`）：支持 `/bambu + 自然语言` 快速意图路由与多动作执行（如「看一下打印机现在的照片」「把灯关了」「清理 2026-11-01 之前的延时视频」）、微信发图直接 AI 建模并回传 3D 渲染预览图，高危操作启用微信 6 位确认码安全校验。

#### 9. 设备资源、全新内置「使用指南」与手机端响应式优化
- **设备资源面板**（`DeviceStorage.jsx` / `storage_api.py`）：宿主机磁盘 + P1S SD 卡双视图，批量清理 3D 编辑导入模型、AI 项目与临时缓存。
- **内置交互式「使用指南」**（`UserGuide.jsx`）：加入左侧主菜单，支持分类筛选、关键词搜索与一键跳转各功能模块。
- **手机端全面优化**（`mobile.css`）：`<= 768px` 自动启用底部 5 键毛玻璃快捷栏（总览 / AI 顾问 / 设备 / 耗材库 / 更多）、全高滑出抽屉与背景遮罩、精简吸顶顶栏、防横向溢出与 iOS 防自动放大，逐页优化卡片、按钮网格与聊天窗口体验。

---

## 新手从 0 到 1 快速部署与全套配置

> 完整图文/命令级零基础教程（含 OpenWrt / Linux / NAS 分平台命令、故障排查表）：👉 **[点击阅读 docs/BEGINNER_GUIDE.md](docs/BEGINNER_GUIDE.md)**

### 🤖 方式零：直接让 AI 帮你一键部署（推荐，复制提示词即可）

如果你正在使用 **Antigravity / Codex / Claude Code / Cursor** 等具备终端操作能力的 AI 编程助手，不需要手动敲命令——直接复制下面任意一段提示词发给它（方括号内按自身情况替换）：

#### 1. Docker / 软路由 / NAS 完整部署提示词（含可选 AstrBot 微信与 ZeroTier 外网）

```text
请帮我部署项目 https://github.com/davidren0513/AI-3DLab 。

部署目标与环境：
- 目标机器：[本机 / 局域网 Linux・NAS・OpenWrt（SSH：root@192.168.x.x，部署目录：/opt/ai-3dlab）]
- 打印机机型：[Bambu Lab P1S + AMS，局域网 IP：192.168.x.x]
- 可选扩展：[需要 / 暂不需要] 顺便部署 AstrBot 对接微信双向控机；[需要 / 暂不需要] 配置 ZeroTier 虚拟局域网用于外网访问

请严格按以下步骤执行：
1. 先克隆或拉取仓库，并完整阅读 README.md、docs/BEGINNER_GUIDE.md 和 docs/DOCKER.md，不要凭猜测修改架构。
2. 检查目标机器的 Docker、Docker Compose、磁盘空间和端口（默认 8018，如启用 AstrBot 还需检查 6185）是否可用；如缺少依赖请先告诉我。
3. 基于 docker.env.example 生成 .env：
   - 开启 PRINTLAB_INSTALL_CAD=1 和 PRINTLAB_INSTALL_BLENDER=1（启用完整参数化建模与 3D 斜切拆件）
   - 保持 PRINTLAB_ALLOW_PRIVATE_LAN=1
   - 若需要 ZeroTier 外网访问，将 PRINTLAB_BIND_IP 设为 0.0.0.0（否则按我的局域网安全需求设置）
4. 执行 docker compose up -d --build 启动服务，并验证容器达到 healthy 状态、/api/health 返回 200 且容器日志无报错。
5. 若我勾选了 AstrBot 微信对接：帮我拉起 soulter/astrbot 容器，将 Integrations/astrbot_plugin_bambulab 复制到插件目录，读取工作室生成的 bridge_token（注意在汇报中脱敏），并一步步指导我在微信发 /sid 获取 UMO 及填写插件配置。
6. 若我勾选了 ZeroTier：按宿主机系统（OpenWrt / Linux / NAS）帮我安装并加入我提供的 16 位 Network ID，提醒我去 ZeroTier Central 勾选 Auth? 授权并检查防火墙放行 8018 端口。
7. 涉及需要我手动操作的步骤（在打印机屏幕开启「仅局域网模式 + 开发者模式」、在网页端填入 OpenAI API Key 与 8 位访问码），请列出清晰的操作清单等我完成。

安全红线：
- 严禁在日志、终端输出或 Git 中明文暴露我的 OpenAI API Key、打印机访问码或 bridge_token；
- 严禁自动触发任何实体打印操作；
- 全部完成后，向我汇报：最终访问地址、容器健康检查结果、已完成模块清单以及需要我手动填写的最后 2 步。
```

#### 2. Mac / Linux 本机快速体验提示词（不用 Docker）

```text
请帮我在当前电脑本地安装并启动 https://github.com/davidren0513/AI-3DLab 。

请按以下要求操作：
1. 先克隆仓库到本地目录（例如 ~/AI-3DLab），阅读 README.md 与 docs/BEGINNER_GUIDE.md。
2. 检查本机 Python（需 3.11+）与 Node.js（需 22+）版本，如满足条件则运行 bash scripts/setup.sh 和 bash scripts/start.sh 启动工作台（默认 http://127.0.0.1:8018）。
3. 验证工作台首页与 /api/health 正常响应，同时检查本机是否已安装 Bambu Studio。
4. 告诉我下一步如何在网页端配置 OpenAI API Key，以及如何在拓竹打印机屏幕上开启「仅局域网模式 + 开发者模式」接入局域网直连。
5. 安全约束：不要自动触发实体打印，不要在输出中泄露任何 API Key 或访问码。
```

---

### 前置工具清单

| 工具 / 服务 | 用途 | 推荐说明 |
| --- | --- | --- |
| **Docker & Docker Compose** | 运行工作室容器（与 AstrBot） | 支持 OpenWrt 软路由 / 群晖・绿联 NAS / Linux / Mac |
| **拓竹打印机（P1S + AMS）** | 局域网直连硬件 | 屏幕开启 **仅局域网模式 + 开发者模式** |
| **OpenAI API Key** | 驱动 AI 顾问、建模、炒面监工与微信路由 | 官方或兼容 OpenAI 协议的中转服务 |
| **Bambu Studio** | 接收一键发送的 `.3mf` 切片与耗材同步 | 安装于本机 Mac / Windows |
| **[AstrBot](https://github.com/AstrBotDevs/AstrBot)** | 微信炒面图文推送 + 微信 `/bambu` 双向控机与发图建模 | Docker 一键部署（可选，强烈推荐） |
| **[ZeroTier](https://www.zerotier.com/)** | 组建私密虚拟局域网，实现外网/手机安全远程访问 | 无需公网 IP 与端口映射（外网访问强烈推荐） |

### 方式一：Docker Compose 部署（推荐，支持 OpenWrt / NAS / Linux）

```bash
git clone https://github.com/davidren0513/AI-3DLab.git
cd AI-3DLab
cp docker.env.example .env
# 在 .env 中建议设置：
#   PRINTLAB_BIND_IP=0.0.0.0        （同时支持物理局域网与 ZeroTier 虚拟网卡）
#   PRINTLAB_INSTALL_CAD=1          （启用 CadQuery 参数化建模）
#   PRINTLAB_INSTALL_BLENDER=1      （启用无头渲染与 3D 拓扑无缝斜切拆件）
docker compose up -d --build
```

启动后浏览器访问 `http://<宿主机IP>:8018`：
1. **配置 OpenAI 接口**：进入 **「AI 设计台」→「API 配置」** 填入 API Key 与 Base URL，刷新并选择模型；
2. **开启 P1S 局域网 + 开发者模式**：在打印机屏幕开启 **设置 → 网络 → 仅局域网模式 + 开发者模式**（避免固件 `84033543` 拦截写入）；
3. **绑定打印机**：进入 **「设备」→「局域网直连配置」** 填入 P1S 局域网 IP、8 位访问码与序列号并测试通过。

### 方式二：本机直接运行（macOS / Linux）

需要 Python 3.11+ 与 Node.js 22+：

```bash
git clone https://github.com/davidren0513/AI-3DLab.git
cd AI-3DLab
bash scripts/setup.sh
bash scripts/start.sh
```

打开 <http://127.0.0.1:8018> 即可使用；更多容器持久化说明见 [Docker 部署指南](docs/DOCKER.md)。

---

### 微信双向对接教程（基于 GitHub 开源项目 AstrBot）

本项目调用 **[AstrBot](https://github.com/AstrBotDevs/AstrBot)** 打通微信告警推送与双向自然语言控机，核心 4 步如下（完整细则见 [新手配置指引 · 第 4 步](docs/BEGINNER_GUIDE.md#五第-4-步对接-astrbot-实现微信告警推送与双向-ai-控机)）：

1. **Docker 部署 AstrBot**（端口 `6185`）：
   ```bash
   mkdir -p ~/astrbot/data
   docker run -d --name astrbot --restart unless-stopped -p 6185:6185 -v ~/astrbot/data:/AstrBot/data soulter/astrbot:latest
   ```
2. **接入微信并获取 `UMO`**：在 AstrBot 后台（`http://<宿主机IP>:6185`）接入你的微信平台适配器，随后在微信里给机器人发 `/sid`，复制返回的 **`UMO`** 字符串。
3. **配置主动告警推送**：在工作室 **「设备」→「AI 炒面监工」** 中开启 AstrBot 推送，填入 AstrBot 地址、AstrBot API Key 与你的 `UMO`，点击「发送测试推送」验证微信收到图文告警。
4. **安装双向控制插件**：将本仓库的 [Integrations/astrbot_plugin_bambulab](Integrations/astrbot_plugin_bambulab) 复制到 `~/astrbot/data/plugins/` 并 `docker restart astrbot`；在 AstrBot 插件配置中填入：
   - `studio_url`：`http://<工作室宿主机IP>:8018`
   - `bridge_token`：从 `./docker-data/Runtime/private/wechat-bridge.json` 中复制
   - `allowed_umos`：填入你的 `UMO` 白名单
   
   配置完成后，即可在微信发送 `/bambu 看一下打印机现在的照片`、`/bambu 把打印机的灯关了`、`/bambu 清理 2026-11-01 之前的延时视频` 或发图让 AI 直接建模！

---

### 外网远程访问推荐：ZeroTier 虚拟局域网

为保障实体打印机与 API Key 安全，**切勿直接将 `8018` 端口映射到公网**。推荐使用免费的 **[ZeroTier](https://www.zerotier.com/)** 创建点对点加密虚拟局域网（完整分平台命令见 [新手配置指引 · 第 5 步](docs/BEGINNER_GUIDE.md#六第-5-步使用-zerotier-组建虚拟局域网外网--手机安全远程访问)）：

1. 登录 [ZeroTier Central](https://my.zerotier.com/) 点击 **Create A Network** 创建私有网络（`Private`），记下 16 位 **Network ID**（默认分配 `10.x` / `192.168.x` 私网段）。
2. 在工作室宿主机安装 ZeroTier 并加入该 Network ID（支持 OpenWrt `opkg install zerotier`、Linux `zerotier-cli join` 或 NAS Docker 运行 `zerotier/zerotier`），回到网页勾选 **`Auth?`** 批准入网并记下宿主机虚拟 IP（如 `10.147.20.10`）。
3. 确认工作室 `.env` 中 `PRINTLAB_BIND_IP=0.0.0.0` 且 `PRINTLAB_ALLOW_PRIVATE_LAN=1`（OpenWrt 防火墙需将 `zt*` 接口放行或归入 `lan` 区域）。
4. 在手机（iOS / Android 搜索 **ZeroTier One**）或外出电脑加入同一 Network ID 并在网页勾选 **`Auth?`** 批准。
5. 手机打开 4G/5G 流量，浏览器访问 `http://<宿主机ZeroTier虚拟IP>:8018`（建议添加到主屏幕），即可随时随地安全看摄像头、控机、跳过零件与管理账本！

---

## 安全边界设计

- **绝不自动触发实体打印**：所有 AI 对话、概念图/CAD 建模、3D 拆件编辑、自动化规则与微信指令均不会擅自启动实体打印；启动打印必须由用户在明确核对热床后手动确认。
- **凭据本地隔离**：OpenAI API Key、P1S 访问码、AstrBot Token 均以 `0600` 权限保存在 `Runtime/private/`（已加入 `.gitignore`），绝不进入 Git 仓库或日志。
- **全站写入防护**：全部修改类 API 强制校验同源 `Origin` + `X-PrintLab-CSRF` 令牌；高危操作（删除、停打、跳过零件、实体开打）额外要求显式二次确认或微信 6 位确认码。

---

## 开发与测试

```bash
# 运行核心后端与新增模块单元测试
Runtime/venv/bin/python -m pytest Harness/tests/test_onboarding.py Harness/tests/test_ai_api.py Harness/tests/test_automations.py Harness/tests/test_filament_library.py Harness/tests/test_wechat_bridge.py Harness/tests/test_model_editor.py Harness/tests/test_phase4.py -v

# 构建前端生产包
cd Harness/studio && npm run build
```

---

## 许可范围与署名

**完整工作室仍受非商用限制。** PrintLab 原有代码和文档，包括修改后保留的上游内容，继续遵循 [PolyForm Noncommercial 1.0.0](LICENSE.md)。再分发时请附上该许可文本或网址，并保留 [NOTICE.txt](NOTICE.txt) 开头的两行必要署名。

**David Ren 的独立原创部分**采用 [MIT + NO CLAUDE（MITNC-1.0）](Harness/LICENSE-MITNC.txt)。范围限于[上游基准版本](https://github.com/davidren0513/AI-3DLab/commit/b8a0e9b5e037edd479210cf2d494ea6a50d39f18)之后新增且有权独立授权的代码和文档，例如[耗材同步脚本](scripts/sync_bambu_filaments.py)和 [Docker 部署指南](docs/DOCKER.md)中的原创内容。混合文件仅对可分离的原创部分适用该许可。再分发时须保留版权声明、许可声明和第 2 条，衍生作品也须遵守该条款。

第三方项目保留各自许可，具体来源见[依赖说明](docs/DEPENDENCIES.md)。

- **二次开发与增强版作者**：David Ren（[https://github.com/davidren0513](https://github.com/davidren0513)）
- **上游原作者**：AFangTeam / 阿方（Eric）（[https://github.com/AFangTeam/PrintLab](https://github.com/AFangTeam/PrintLab)）
- **商标免责声明**：`AI-3DLab` 为独立社区项目，与 Bambu Lab（拓竹科技）无官方隶属、授权或赞助关系；文中提及的 Bambu Lab、P1S、AMS、Bambu Studio 等商标均归其各自所有者所有。
