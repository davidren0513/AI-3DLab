# 新手从 0 到 1 完整配置指引（含 AstrBot 微信对接 & ZeroTier 外网访问）

这份教程面向**完全零基础的新手**，带你从准备工具开始，一步步完成 **AI-3DLab** 的私有化部署、拓竹 P1S 局域网直连、**AstrBot 微信双向 AI 控制与炒面告警推送**，以及通过 **ZeroTier 虚拟局域网**实现手机/外出电脑安全远程访问。

> 作者：**David Ren**（[github.com/davidren0513](https://github.com/davidren0513)） · 上游架构参考：[AFangTeam/PrintLab](https://github.com/AFangTeam/PrintLab)
>
> **不想手动敲命令？** 可直接复制 [README.md · 让 AI 帮你一键部署](../README.md#-方式零直接让-ai-帮你一键部署推荐复制提示词即可) 中的提示词发给 Antigravity / Codex / Claude Code / Cursor，让 AI 自动读本教程并替你完成安装与检查！

---

## 一、开始前需要准备的工具与账号清单

你可以先对照下表准备所需环境（带「可选」的可以等核心功能跑通后再配）：

| 工具 / 服务 | 作用说明 | 获取方式 / 推荐环境 | 必需性 |
| --- | --- | --- | --- |
| **Docker & Docker Compose** | 一键运行工作室服务端（及 AstrBot） | OpenWrt 软路由 / 群晖・绿联・威联通 NAS / Linux 主机 / Mac Docker Desktop | **必需**（推荐） |
| **拓竹打印机（如 P1S + AMS）** | 局域网直连目标硬件 | 需与宿主机在同一局域网，并在屏幕开启「局域网仅限模式 + 开发者模式」 | **必需** |
| **OpenAI API Key** | 驱动 AI 助理顾问、AI 概念图/CAD 建模、AI 炒面监工与微信语义路由 | [OpenAI 官方](https://platform.openai.com/) 或任意兼容 OpenAI 协议的 API 中转商 | **必需** |
| **Bambu Studio** | 接收网页一键导出的 `.3mf` 切片打印，支持同步自定义耗材 | [Bambu Studio 官网](https://bambulab.com/zh-cn/download/studio)（Mac / Windows） | **必需** |
| **AstrBot** | 开源多平台机器人框架，打通**微信炒面告警推送**与**微信 `/bambu` 双向控机建模** | [GitHub: AstrBotDevs/AstrBot](https://github.com/AstrBotDevs/AstrBot)（Docker 部署） | 强烈推荐 |
| **ZeroTier** | 免费虚拟局域网（SD-WAN）组网工具，**无需公网 IP 即可外网安全访问工作室** | [ZeroTier 官网](https://www.zerotier.com/)（宿主机 + 手机/电脑客户端） | 强烈推荐（外网访问） |

---

## 二、第 1 步：用 Docker 部署 AI-3DLab

### 1. 拉取代码并创建环境配置文件
SSH 登录你的宿主机（OpenWrt 软路由 / NAS / Linux），执行：

```bash
git clone https://github.com/davidren0513/AI-3DLab.git
cd AI-3DLab
cp docker.env.example .env
```

### 2. 编辑 `.env`（新手推荐配置）
打开 `.env`，重点核对以下几项：

```env
# 监听地址：
# - 仅纯内网使用可填宿主机局域网 IP（如 192.168.10.1）
# - 如果后续要配合 ZeroTier 外网访问，建议填 0.0.0.0（同时监听局域网和 ZeroTier 虚拟网卡）
PRINTLAB_BIND_IP=0.0.0.0
PRINTLAB_PORT=8018

# 允许局域网私网 IP（10.x / 172.16.x / 192.168.x）安全访问（兼容 ZeroTier 默认网段）
PRINTLAB_ALLOW_PRIVATE_LAN=1

# 开启容器内 CadQuery 建模引擎 + Blender 无头渲染与 3D 拆件（强烈建议设为 1）
PRINTLAB_INSTALL_CAD=1
PRINTLAB_INSTALL_BLENDER=1
```

> **提示**：首次构建安装 CadQuery 与 Blender 大约需要 3–8 分钟（取决于网络速度），之后更新代码几乎秒级增量构建。

### 3. 启动容器并验证
```bash
docker compose up -d --build
docker ps --filter name=printlab-studio
```
看到状态显示 `Up ... (healthy)` 后，在局域网浏览器打开：
`http://<你的宿主机IP>:8018`

**本步验收标准**：浏览器能正常打开 **AI-3DLab** 首页，左上角显示蓝青色立方体 Logo。

![AI-3DLab 首页总览](screenshots/01-overview.png)

---

## 三、第 2 步：配置 OpenAI API 与模型

1. 点击左侧菜单 **「AI 设计台」**，再点击右上角 **「API 配置」** 按钮弹出设置窗口。
2. 填入你的 **OpenAI API Key** 与 **Base URL**（官方为 `https://api.openai.com/v1`，中转服务填中转商提供的 `/v1` 地址）。
3. 点击 **「刷新模型列表」**，拉取可用模型后按场景选择并保存：
   - **文本 / CAD 代码模型**：推荐 `gpt-4.1` 或更强旗舰模型（负责 AI 助理顾问与 CAD 代码生成）
   - **多视角视觉审查模型**：推荐支持视觉的旗舰模型
   - **图像生成模型**：推荐 `gpt-image-1`（用于概念图与三视图）
4. 点击 **「测试连接」** 提示成功即可。

**本步验收标准**：点击左侧 **「AI助理顾问」**，右上角显示绿色 `OpenAI 已就绪`。

![AI 设计台与 API 配置入口](screenshots/03-ai-studio.png)

![AI 助理顾问已就绪界面](screenshots/02-ai-advisor.png)

---

## 四、第 3 步：配置拓竹 P1S 局域网直连与开发者模式

> 本工作室直接通过局域网协议连接打印机（MQTT `8883` + FTPS `990` + Camera `6000`），**不需要**安装第三方 Bambuddy，也不会依赖云端延迟。

### 1. 在打印机屏幕上开启局域网 + 开发者模式
以 **Bambu Lab P1S** 为例：
1. 在打印机屏幕进入：**设置（齿轮图标）→ 网络（WLAN）**。
2. 记录屏幕显示的 **IP 地址**（例如 `192.168.10.152`）和 **8 位访问码（Access Code）**。
3. 向下滚动开启 **「仅局域网模式（LAN Only Mode）」**。
4. 继续向下开启 **「开发者模式（Developer Mode）」**（**非常重要**！开启后才允许网页与微信远程改写 AMS 耗材颜色、开关灯、调风扇与打印中跳过零件；不开启则会触发固件 `84033543` 安全拦截）。
5. 进入 **设置 → 设备**，记录你的 **打印机序列号（Serial Number，15 位字母数字）**。

> **小贴士**：建议在路由器后台给打印机分配「静态 DHCP IP」，防止路由器重启后打印机 IP 变化导致失联。

### 2. 在工作室网页填写直连信息
1. 点击左侧 **「设备」**，点击右上角 **「局域网直连配置」**。
2. 依次填入 **打印机 IP**、**8 位访问码**、**序列号**，勾选启用后保存并点击 **「测试连接」**。

**本步验收标准**：
- 「设备」页显示 `P1S 在线`，喷嘴/热床温度与 AMS 槽位实时刷新；
- 点击「开灯 / 关灯」响应迅速；摄像头卡片能正常看到机内实时画面。

![P1S 设备实时状态与快捷控制](screenshots/05-device-control.png)

![拟物耗材库与 AMS 实时槽位](screenshots/06-filament-vault.png)

---

## 五、第 4 步：对接 AstrBot 实现微信告警推送与双向 AI 控机

借助 GitHub 开源项目 **[AstrBot](https://github.com/AstrBotDevs/AstrBot)**，你可以实现两大酷炫能力：
1. **主动推送（单向告警）**：AI 炒面监工发现异常时，自动暂停 P1S 并把**机内实拍图 + 诊断结果**发到你微信；自动化规则也能定时发打印进度图、完工提醒、耗材不足与 SD 卡满载提醒。
2. **微信双向控机与发图建模**：在微信发 `/bambu 看一下打印机现在的照片`、`/bambu 把灯关了`、`/bambu 清理 2026-11-01 之前的延时视频`，甚至直接发一张图片让 AI 建模并把 3D 渲染预览图发回微信！

### 4.1 部署 AstrBot（与工作室同宿主机最省心）
在你的软路由 / NAS / Linux 上用 Docker 启动 AstrBot（默认 Web 管理端口 `6185`）：

```bash
mkdir -p ~/astrbot/data
docker run -d \
  --name astrbot \
  --restart unless-stopped \
  -p 6185:6185 \
  -v ~/astrbot/data:/AstrBot/data \
  soulter/astrbot:latest
```

启动后访问 `http://<宿主机IP>:6185`（默认初始账号密码通常为 `astrbot` / `astrbot`，首次登录请务必修改密码）。

### 4.2 在 AstrBot 中接入微信并获取你的 `UMO`
1. 在 AstrBot 后台进入 **「消息平台」**，按 [AstrBot 官方文档](https://astrbot.app/) 接入你使用的微信适配器（如 `weixin_oc` / 企业微信 / 个人微信插件等），确认机器人在微信里能正常回复你的消息。
2. 在微信中直接给你的机器人发送指令：
   ```text
   /sid
   ```
3. 机器人会返回一段会话信息，复制其中的 **`UMO`**（格式类似 `weixin_personal_xxxx:FriendMessage:xxxxxxxx@im.wechat`）。**这个 UMO 既是你的接收地址，也是最高权限白名单 ID！**

### 4.3 开启 AstrBot 主动推送（用于炒面告警 & 自动化通知）
1. 在 AstrBot 后台 **「系统设置 / API 设置」** 中查看或生成一个 **AstrBot API Key**（部分版本可在 AstrBot 配置文件或管理端 API 密钥页找到）。
2. 回到 **AI-3DLab**，点击 **「设备」→「AI 炒面监工」→「监工与推送配置」**：
   - 视觉检测模型：推荐选 `gpt-4.1-mini`（便宜、速度快、识别炒面准确）
   - 开启 **「AstrBot 微信推送」**
   - **AstrBot 地址**：填 `http://<AstrBot宿主机IP>:6185`
   - **AstrBot API Key**：填入刚才获取的密钥
   - **目标会话 UMO**：粘贴上一步 `/sid` 获取的完整 UMO
   - 勾选 **「附带摄像头实拍图」** 并保存。
3. 点击 **「发送测试推送」**，确认微信立刻收到一条图文测试消息！

### 4.4 安装本项目的 AstrBot 双向控制插件
本仓库已自带开箱即用的插件目录：`Integrations/astrbot_plugin_bambulab`。

1. 将插件目录复制到 AstrBot 的插件目录中：
   ```bash
   cp -r ./Integrations/astrbot_plugin_bambulab ~/astrbot/data/plugins/
   ```
2. 查看工作室自动生成的安全鉴权密钥 `bridge_token`：
   ```bash
   cat ./docker-data/Runtime/private/wechat-bridge.json
   ```
   复制其中的 `bridge_token` 字段值（同时确保该文件中的 `allowed_umos` 包含你的 UMO；若为空，也可在保存一次炒面监工 UMO 后自动同步）。
3. 重启 AstrBot 使插件加载：
   ```bash
   docker restart astrbot
   ```
4. 打开 AstrBot 后台 **「插件管理」**，找到 **「AI-3DLab 3D 打印工作室助手（`astrbot_plugin_bambulab`）」**，点击 **配置**：
   - `studio_url`：填 `http://<工作室宿主机IP>:8018`（若两者在同一台宿主机，也可填宿主机局域网 IP）
   - `bridge_token`：粘贴刚刚查到的 `bridge_token`
   - `allowed_umos`：添加你的 `UMO`（**安全必填**，留空将拒绝所有人访问）
   - `default_role`：保持默认 `sarah`（对应统一的「AI 助理顾问」）
   - 保存配置。

### 4.5 微信实测体验
在微信里直接给机器人发以下消息试试：
- `/bambu 看一下打印机现在的照片` → 立刻抓拍并传回 P1S 机内实时照片
- `/bambu 把打印机的灯关了` → 立刻关机箱照明灯并回执
- `/bambu 把灯打开再拍张照看看进度` → 单句话自动拆解执行多个连续动作
- `/bambu 清理 2026-11-01 之前的延时视频` → 生成 **6 位确认码**，你核对无误后回复 `确认 <6位码>` 才会真正删除
- **发一张参考图 + 文字** `/bambu 照这张图做一个高 90mm 的笔筒` → 自动新建项目、生成概念图/CAD 并把 3D 渲染预览图发回微信

> **安全提醒**：微信端永远不会直接触发实体开打，高危删除与停止打印均强制要求 6 位确认码二次确认。

---

## 六、第 5 步：使用 ZeroTier 组建虚拟局域网（外网 / 手机安全远程访问）

### 为什么推荐 ZeroTier，而不推荐路由器端口映射？
本工作室具备直接操控实体打印机、读写摄像头画面、删除 SD 卡文件与调用付费 OpenAI API 的权限，**强烈不建议**直接把 `8018` 端口通过路由器端口转发暴露到公网！

使用 **[ZeroTier](https://www.zerotier.com/)** 组建点对点加密的虚拟局域网后：
- 不需要公网 IP，也不用在公网暴露任何端口；
- 只有经过你在 ZeroTier 后台手动批准（`Auth`）的手机和电脑，才能连入这个私密虚拟内网；
- 个人免费版支持多达 10–25 台设备，家用工作室绰绰有余！

### 5.1 创建你的私密 ZeroTier 网络
1. 访问 [ZeroTier Central](https://my.zerotier.com/) 注册并登录免费账号。
2. 点击 **「Create A Network」**，页面会生成一个 16 位的 **Network ID**（例如 `8056c2e21c000001`），记下这串 ID。
3. 点进该网络设置页：
   - **Access Control**：保持默认的 **`Private`**（私有网络，未批准设备无法进入）。
   - **IPv4 Auto-Assign**：选择一个私有网段（如 `10.147.x.x` 或 `192.168.191.x`，均在工作室默认的私网白名单内，免去额外配置）。

### 5.2 让工作室宿主机加入 ZeroTier 网络
根据你的宿主机类型，任选其一操作：

#### 情况 A：OpenWrt 软路由
1. 在 OpenWrt 后台 **「系统 → 软件包」** 搜索安装 `zerotier`（或命令行执行 `opkg update && opkg install zerotier`）。
2. 若安装了 LuCI 界面（`luci-app-zerotier`），直接在 **「VPN → ZeroTier」** 填入 16 位 Network ID、勾选「启用」与「自动允许客户端 NAT」并保存。
3. 或通过 SSH 命令行加入：
   ```bash
   uci set zerotier.sample_config.enabled='1'
   uci add_list zerotier.sample_config.join='<你的16位Network_ID>'
   uci commit zerotier
   /etc/init.d/zerotier restart
   ```
4. 在 OpenWrt **「网络 → 防火墙」** 中，将 ZeroTier 虚拟接口（通常以 `zt` 开头）加入 `lan` 区域，或放行入站到 `8018` 端口。

#### 情况 B：Ubuntu / Debian / 树莓派 / 通用 Linux 主机
```bash
curl -s https://install.zerotier.com | sudo bash
sudo zerotier-cli join <你的16位Network_ID>
```

#### 情况 C：群晖 / 绿联 / 威联通 NAS（Docker 方式）
```bash
docker run -d \
  --name zerotier \
  --restart unless-stopped \
  --device /dev/net/tun \
  --net host \
  --cap-add NET_ADMIN \
  --cap-add SYS_ADMIN \
  -v ~/zerotier-one:/var/lib/zerotier-one \
  zerotier/zerotier:latest <你的16位Network_ID>
```

### 5.3 在 ZeroTier 后台批准宿主机并记录虚拟 IP
1. 回到 [ZeroTier Central](https://my.zerotier.com/) 你的网络页面，滑到下方的 **Members（成员列表）**。
2. 勾选宿主机左侧的 **`Auth?`** 复选框，并在 Name 栏备注为 `PrintLab-Server`。
3. 稍等几秒，**Managed IPs** 栏会自动分配一个虚拟局域网 IP（例如 `10.147.20.10`），记下它！

### 5.4 核对工作室 `.env` 监听设置
确保你的 `.env` 中配置了：
```env
PRINTLAB_BIND_IP=0.0.0.0
PRINTLAB_ALLOW_PRIVATE_LAN=1
```
> 若你手动为 ZeroTier 选择了**非标准私网段**的 IP，请把虚拟 IP 加入 `.env`：`PRINTLAB_ALLOWED_HOSTS=10.147.20.10:8018`。修改 `.env` 后执行 `docker compose up -d` 生效。

### 5.5 手机与外出电脑安装 ZeroTier 并连接
1. **iPhone / iPad**：在 App Store 搜索安装 **ZeroTier One**；
   **Android**：在 Google Play 或官网下载安装 **ZeroTier One**；
   **Mac / Windows**：在 [ZeroTier Download](https://www.zerotier.com/download/) 下载安装客户端。
2. 打开客户端，点击 **Add Network / Join Network**，输入同一个 **16 位 Network ID** 并开启连接开关。
3. 回到 ZeroTier Central 网页的 **Members** 列表，勾选你手机/电脑左侧的 **`Auth?`** 批准入网。

### 5.6 手机 4G/5G 外网实测验收
1. 关闭手机 Wi-Fi（切到 4G/5G 移动流量），确认 ZeroTier 开关处于已连接状态。
2. 手机浏览器输入：`http://<宿主机ZeroTier虚拟IP>:8018`（例如 `http://10.147.20.10:8018`）。
3. 建议将该网址 **「添加到手机主屏幕」**，配合工作室内置的**手机底部 5 键快捷导航栏**，就像原生 App 一样随时随地看 P1S 摄像头、调灯光风扇、打印中跳过故障零件、查看成本账本！

<p align="center">
  <img src="screenshots/10-mobile-overview.png" alt="手机端总览界面" width="38%" />
  &nbsp;&nbsp;&nbsp;&nbsp;
  <img src="screenshots/11-mobile-advisor.png" alt="手机端 AI 助理顾问" width="38%" />
</p>

---

## 七、第 6 步（可选）：Mac Bambu Studio 自定义耗材自动双向同步

如果你在 Mac 上使用 Bambu Studio 并希望网页耗材库的自定义耗材配置与 Mac 端保持完全一致，可使用仓库内置同步脚本 [scripts/sync_bambu_filaments.py](../scripts/sync_bambu_filaments.py)：

```bash
# 手动执行一次双向同步（把 IP 换为你的工作室局域网 IP）
PRINTLAB_SYNC_URL="http://<宿主机IP>:8018" python3 scripts/sync_bambu_filaments.py

# 或安装为 macOS 后台定时自动同步任务（launchd）
PRINTLAB_SYNC_URL="http://<宿主机IP>:8018" python3 scripts/sync_bambu_filaments.py --install-launchd
```

---

## 八、新手常见问题排查（FAQ）

| 常见现象 | 可能原因 | 解决方法 |
| --- | --- | --- |
| 拖动耗材到 AMS 或开灯提示错误码 **`84033543`** | P1S 固件安全控制拦截了局域网 MQTT 写入 | 在 P1S 屏幕进入「设置 → 网络」同时开启 **仅局域网模式 + 开发者模式** |
| 网页操作提示 **`403 Forbidden`** | 访问的域名/IP 不在允许列表中 | 检查 `.env` 中 `PRINTLAB_ALLOW_PRIVATE_LAN=1`；若使用自定义域名或非私网段，填入 `PRINTLAB_ALLOWED_HOSTS` |
| 手机连上 ZeroTier 但打不开 `8018` 端口 | 宿主机仅绑定了物理 LAN IP 或防火墙拦截了 `zt*` 接口 | 确认 `.env` 中 `PRINTLAB_BIND_IP=0.0.0.0` 并重启容器；OpenWrt 需将 `zt*` 接口加入 `lan` 防火墙区域 |
| 微信发 `/bambu` 机器人没反应或拒绝 | `allowed_umos` 未配置或 `bridge_token` 不一致 | 微信发 `/sid` 核对 UMO，确认 AstrBot 插件与 `wechat-bridge.json` 中的 Token 与 UMO 完全一致 |
| 微信收不到打印/炒面主动推送（报 `weixin_oc ... ret=-2 / prepare failed`） | `weixin_oc` 协议要求约 24 小时内有用户互动刷新 `context_token` | **临时恢复**：在微信给机器人随便发一条消息即可刷新令牌；**永久解决**：改用「企业微信自建应用（`wecom`）+ 微信插件」接入 AstrBot，在普通微信里永久无 24h 限制接收推送 |
| AI 设计台无法直接构建 CAD 或 3D 拆件报错 | Docker 构建时未开启 CAD/Blender 参数 | 在 `.env` 设置 `PRINTLAB_INSTALL_CAD=1` 与 `PRINTLAB_INSTALL_BLENDER=1`，重新运行 `docker compose up -d --build` |
| 点击「发送到 Bambu Studio」浏览器无反应 | 本机尚未安装 Bambu Studio 或未关联 URL 协议 | 先在电脑安装官方 Bambu Studio 并启动过一次；或直接点击「下载 3MF」手动拖入切片软件 |
