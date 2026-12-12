# 局域网 Docker 部署指南

本文说明如何将 PrintLab Studio（含 OpenAI「AI 设计台」）部署到局域网内的 Linux 主机或 NAS 的 Docker 环境中。

## 架构与数据持久化

容器默认监听 `0.0.0.0:8018`，并通过 4 个挂载目录保存全部个人数据（镜像重建或升级不会丢失）：

| 宿主机目录 | 容器路径 | 内容 |
| --- | --- | --- |
| `./docker-data/Project` | `/app/Project` | 所有作品项目、AI 概念图、CAD 脚本、构建产物与视觉审查 |
| `./docker-data/Runtime` | `/app/Runtime` | `config.json` 与 `private/openai.json`（权限 `0600`） |
| `./docker-data/Context` | `/app/Context` | 个人偏好（`profile.md`、`taste.md`）与工作流资料 |
| `./docker-data/Library` | `/app/Library` | 设备卡、Taste 选图档案、购物清单与打印历史 |

## 快速启动

1. 将当前仓库同步或克隆到你的局域网 Docker 主机（如 NAS / Ubuntu / Debian）。
2. 复制环境变量模板：
   ```bash
   cp docker.env.example .env
   ```
3. 按需编辑 `.env`（可选填入 `OPENAI_API_KEY` 与 `OPENAI_BASE_URL`，也可以留空，启动后直接在网页「AI 设计台」顶部填写并保存）。
4. 构建并后台启动：
   ```bash
   docker compose up -d --build
   ```
5. 在局域网内任意电脑或平板浏览器访问：
   ```text
   http://<你的局域网IP>:8018
   ```

## 如需在容器内直接构建 STL/GLB（Blender + CadQuery）

默认镜像以轻量为主（不打包 Blender/CadQuery），可直接完成**概念图/三视图生成、Taste 归档、CAD 脚本生成/在线编辑、视觉审查与项目管理**。

如果希望在网页内直接点击 **「执行 PrintLab Build」** 编译 CadQuery/Blender 并渲染四视角实模图，请在 `.env` 中开启：

```bash
PRINTLAB_INSTALL_BLENDER=1
PRINTLAB_INSTALL_CAD=1
```

然后重新构建启动：

```bash
docker compose up -d --build
```

> 说明：`INSTALL_BLENDER=1` 与 `INSTALL_CAD=1` 会显著增加镜像体积与首次构建时间；若宿主机为 ARM64，请确认基础源支持对应架构的 CadQuery / Blender 包。

## 从本机 Mac 迁移已有配置到 Docker

如果你已在 Mac 的 `~/PrintLab` 积累了 `Project/`、`Context/`、`Library/`，只需将其同步到宿主机 `./docker-data/` 对应目录（**不要**复制 Mac 的 `Runtime/venv`，也无需复制本机绝对路径），容器启动脚本会自动重写容器内的 Python/Blender 路径并保留你的项目与偏好记录。

## 局域网安全与反向代理说明

- **同源与 CSRF 保护**：`PRINTLAB_ALLOW_PRIVATE_LAN=1` 仅自动放行私网 IP（`10/8`、`172.16/12`、`192.168/16`、`100.64/10`）和 `.local/.lan/.home/.internal` 内网域名，依然严格校验同源 `Origin`、`Sec-Fetch-Site` 与 `X-PrintLab-CSRF`，不建议直接裸奔暴露到公网。
- **HTTPS 反向代理（Nginx / Caddy / Traefik）**：若通过自定义域名反代访问，请在 `.env` 中设置：
  ```bash
  PRINTLAB_ALLOWED_HOSTS=printlab.yourdomain.com
  PRINTLAB_PROXY_HEADERS=1
  ```
- **实体打印边界**：容器内的 PrintLab 工作台与「AI 设计台」不执行 macOS 本地 Studio 发送助手，也不会触发未经确认的实体打印；你仍可从网页下载工程/模型文件，在本地 Bambu Studio 完成切片与云端发送。
