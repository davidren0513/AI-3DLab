import React, { useMemo, useState } from 'react';
import {
  BookOpen,
  Sparkles,
  Wand2,
  Bot,
  Printer,
  Package,
  Clock3,
  Zap,
  HardDrive,
  ShieldCheck,
  ArrowRight,
  Search,
  ExternalLink,
  Smartphone,
  Scissors,
  Wallet,
  MessageCircle,
  CheckCircle2,
  HeartHandshake,
} from 'lucide-react';
import './user-guide.css';

const CATEGORIES = [
  ['all', '全部模块'],
  ['start', '新手起步'],
  ['design', 'AI 设计与 3D 编辑'],
  ['device', '设备、监工与跳过零件'],
  ['assets', '耗材、历史与账本'],
  ['auto', '自动化与微信'],
  ['safety', '安全与致谢'],
];

const QUICK_STEPS = [
  {
    step: '01',
    title: '配置 OpenAI 接口',
    desc: '进入「AI 设计台」点击右上角「API 配置」，填入 API Key 与 Base URL，点击「刷新模型列表」选择文本/图像/视觉模型。',
    route: 'ai',
    cta: '前往 AI 设计台',
  },
  {
    step: '02',
    title: '连接 P1S 局域网直连',
    desc: '在 P1S 屏幕开启「局域网仅限模式 + 开发者模式」，进入「设备」页填写 IP、8 位访问码与序列号并测试连接。',
    route: 'device',
    cta: '前往设备配置',
  },
  {
    step: '03',
    title: '启用 AI 助理顾问与微信',
    desc: '打开「AI助理顾问」直接用自然语言控机、巡检、查账本与管理耗材；微信绑定 AstrBot 后支持 /bambu 远程联动。',
    route: 'onboarding',
    cta: '打开 AI助理顾问',
  },
];

const GUIDE_SECTIONS = [
  {
    id: 'advisor',
    category: 'start',
    icon: Bot,
    badge: '核心总控',
    title: 'AI 助理顾问（全站一站式对话）',
    route: 'onboarding',
    routeLabel: '打开 AI助理顾问',
    summary: '集合 3D 打印顾问与工作流设计师的全部功能，在一个对话窗口内直接调用全站 L1 / L2 / L3 工具。',
    points: [
      'L1 只读查询（自动执行）：查询 P1S 实时状态、AMS 余量、摄像头实拍视觉检查、SD 卡分类占用、打印成本账本、盘面可跳过零件与自动化状态。',
      'L2 日常操作（自动执行并出回执）：开关照明灯、切换打印速度、调节三路风扇、暂停/继续打印、同步与管理耗材库、修改 AI 监工与自动化规则、新建项目并导出 3MF。',
      'L3 高风险操作（必经确认卡）：停止打印、跳过故障零件、按日期清理 SD 卡、删除项目/料卷/规则、启动实体打印——只生成待确认卡片，等你点击后才执行。',
      '支持在消息下方一键「记入共同偏好」或「记入打印经验」，长期沉淀你的使用习惯。',
    ],
    tips: '快捷口令示例：「看一眼摄像头实时画面，热床干净吗？」「分析 P1S SD 卡空间占用和本月打印成本账本」',
  },
  {
    id: 'ai-studio',
    category: 'design',
    icon: Sparkles,
    badge: '从 0 到 1 建模',
    title: 'AI 设计台（概念图 → 三视图 → CadQuery 建模）',
    route: 'ai',
    routeLabel: '进入 AI 设计台',
    summary: '用自然语言描述需求，自动生成概念图与参考三视图，编写参数化 CAD 模型并完成多视角 AI 视觉审查。',
    points: [
      'API 配置收纳于右上角弹出窗口，支持随时刷新 OpenAI 兼容接口的可用模型列表。',
      '生成三视图时支持上传或复用已有概念图作为参考图，保持造型一致性。',
      '内置 CadQuery + Blender 构建与多视角渲染，可在「多视角视觉审查」中查看跨项目全部历史审查记录。',
      '模型检查通过后，支持一键导出 `.3mf` 并直接唤起本地 Bambu Studio 导入切片。',
    ],
  },
  {
    id: 'editor',
    category: 'design',
    icon: Wand2,
    badge: '导入 / 上色 / 拆件',
    title: 'AI 3D 编辑（多色 3MF 解析 & 高自由度斜切拆件）',
    route: 'editor',
    routeLabel: '打开 AI 3D 编辑',
    summary: '支持导入现有 3MF / STL / GLB 模型，实时预览多色与 AMS 配色，并支持自由斜切与带连接销拆件。',
    points: [
      '支持最高 150 MB 模型流式上传与实时进度条，自动解码 Bambu Studio 多色涂色（paint_color）并按热床坐标系摆正视图。',
      '整体 AMS 上色 0ms 客户端实时变色预览，满意后再点击「确认 AI 上色」或下载确认弹窗正式导出多色 3MF。',
      '拆件支持 AI 对话自动拆件，或添加自定义 3D 切面进行「平移 / 旋转斜切 / 缩放切面范围」的局部精准切割。',
      '采用真实网格拓扑无缝切割算法，自动封口保持水密并生成垂直于切面的连接销/卡扣；拆件为最后一步并自动锁定，可通过修改日志随时回退。',
    ],
  },
  {
    id: 'device',
    category: 'device',
    icon: Printer,
    badge: '硬件直连',
    title: '设备（P1S 直连控制、摄像头与 AI 炒面监工）',
    route: 'device',
    routeLabel: '前往设备页',
    summary: '局域网直连 P1S（TLS MQTT 8883 + Camera 6000），无需依赖云端或额外中转，响应迅速。',
    points: [
      '右上角「局域网直连配置」弹窗管理 IP、8 位访问码与序列号；P1S 屏幕需开启「局域网仅限模式 + 开发者模式」。',
      '快捷控制栏 0ms 乐观状态切换：机箱照明灯、四档速度（静音/标准/运动/狂暴）、三路风扇及暂停/继续/停止。',
      '内置机内摄像头实时抓拍与流式监控画面，方便随时检查首层与喷头状态。',
      'AI 炒面监工：支持定时调用视觉模型（如 gpt-4.1-mini）巡检，达到连续告警阈值可自动暂停 P1S 并通过 AstrBot 微信推送实拍图文告警。',
    ],
  },
  {
    id: 'skip-objects',
    category: 'device',
    icon: Scissors,
    badge: '翻车保救',
    title: '打印中「跳过零件」（Skip Objects）',
    route: 'device',
    routeLabel: '查看设备跳过面板',
    summary: '多件同盘打印时，若单个零件翘边或炒面，可跳过该零件保全同盘其余模型。',
    points: [
      '打印进行中自动解析当前 `.3mf` 的 `slice_info.config` 与 `plate_1.json`，叠加显示热床俯视图与可点击零件边界框。',
      '支持在俯视图直接框选、列表多选或手动输入 `identify_id` 兜底，并实时同步打印机已跳过列表（`s_obj`）。',
      '发送 MQTT `skip_objects` 前强制弹出不可撤销确认弹窗，也可在「AI助理顾问」对话中发起 L3 跳过申请。',
    ],
  },
  {
    id: 'materials',
    category: 'assets',
    icon: Package,
    badge: 'AMS 唯一料卷',
    title: '耗材库（拟物分盒、拖放绑定与自定义预设同步）',
    route: 'materials',
    routeLabel: '打开耗材库',
    summary: '统一管理 AMS 在机料卷、防潮箱、未拆封库存与空盘待处理区，并与 Mac Bambu Studio 双向同步自定义耗材。',
    points: [
      '拟物料盘界面按拓竹官方系列（PLA Basic/Matte/Silk/丝绸双色多色/金属星空夜光/PETG HF/工程料共 140 色）提供色板，支持单色/双色自由取色与真实双色/多色料盘预览；材质/品牌/子系列均为可搜索可新增下拉框。',
      '收纳盒自动按 AMS → 密封防潮箱 → 未拆封库存 → 展示柜 → 料架 → 空盘区排序；支持自定义增删改收纳盒，用完的料卷自动留存空盘区等你决定是否删除。',
      '支持鼠标跨盒拖放：将库存三方耗材拖入 AMS 槽位即可保持唯一性绑定，并将颜色/材质/温度与关联切片配置下发写入 P1S，打印完工自动扣减对应料卷余量。',
      '自定义耗材预设支持网页新增、一键复制新建与编辑，自动与 Mac 端 Bambu Studio 保持一致同步。',
    ],
  },
  {
    id: 'history-ledger',
    category: 'assets',
    icon: Wallet,
    badge: '历史 + SD 卡 + 账本',
    title: '打印历史、SD 卡存储分布与打印成本账本',
    route: 'history',
    routeLabel: '打开打印历史与账本',
    summary: '顶部双标签切换「打印记录与 SD 卡」和「打印成本账本」，同时掌控打印回放、卡内空间与每件打印成本。',
    points: [
      '打印记录支持每页 10 / 20 条分页、批量删除、重发 Bambu Studio 以及延时摄影视频在线 0.5×/1×/2× 倍速流式播放。',
      'P1S SD 卡总容量与存储分布条：支持设置实际卡容量（32/64/128/256/512 GB 或自定义），按总容量比例直观展示切片模型（/cache）、延时摄影（/timelapse）、监控录像（/ipcam）、缓存日志与剩余可用空间，列出 Top 8 大文件并支持一键清理过期文件。',
      '打印成本账本：配置各类耗材单价（元/kg）、电费（元/度）、P1S 功耗与折旧；点击「同步切片用量」自动提取 SD 卡 3MF 真实克数与耗时，支持标注自用/代打报价毛利/失败报废，并一键导出 Excel 兼容 CSV 账单。',
    ],
  },
  {
    id: 'storage',
    category: 'assets',
    icon: HardDrive,
    badge: '空间管家',
    title: '设备资源（宿主机磁盘 + P1S SD 卡双视图）',
    route: 'storage',
    routeLabel: '管理设备资源',
    summary: '集中查看 OpenWrt 宿主机数据盘与 P1S 打印机 SD 卡空间，避免大体积 3MF 与缓存堆积。',
    points: [
      '分类统计 3D 编辑导入会话、AI 设计台项目与临时日志抓拍缓存，支持批量勾选删除与一键清缓存。',
      '顶部联动展示 P1S SD 卡分类存储条，一站式清理宿主机与打印机两端空间。',
    ],
  },
  {
    id: 'automations-wechat',
    category: 'auto',
    icon: Zap,
    badge: 'AstrBot 微信联动',
    title: '自动化中心 & AstrBot 微信双向对接',
    route: 'automations',
    routeLabel: '前往自动化中心',
    summary: '借助开源 AstrBot 框架实现 24 小时自动值守、炒面图文微信推送与微信 /bambu 自然语言控机建模。',
    points: [
      'Docker 部署 AstrBot（端口 6185）并接入微信平台后，微信发送 `/sid` 获取会话 `UMO`；在「设备 → AI 炒面监工」填入 AstrBot 地址、API Key 与 UMO 即可开启图文推送。',
      '将仓库自带的 `Integrations/astrbot_plugin_bambulab` 复制到 AstrBot 插件目录并重启，配置 `studio_url`、`bridge_token`（见 `Runtime/private/wechat-bridge.json`）与 `allowed_umos` 白名单即可启用双向控制。',
      '自动化中心支持 14 种触发器（含打印进度 %、层数节点、完工热床冷却、喷嘴高温）、时间段/设备状态前置条件与 11 种动作；可在动作链中插入多段非阻塞「延迟等待」（等待结束后自动刷新实时状态与抓拍图），并支持自定义 Webhook（企微机器人/钉钉/飞书）、热床/喷嘴调温、暂停打印与自动清理 SD 卡。',
      '微信发送 `/bambu + 自然语言` 控机或直接发图让 AI 建模并回传预览图；高危删除与停打需回复微信 6 位确认码执行。',
    ],
    tips: '微信常用指令：/bambu 看一下打印机现在的照片 · /bambu 把打印机的灯关了 · /bambu 照这张图做一个高 90mm 的笔筒',
  },
  {
    id: 'remote-zerotier',
    category: 'safety',
    icon: Smartphone,
    badge: '外网安全访问',
    title: 'ZeroTier 虚拟局域网远程访问 & 安全边界',
    route: 'overview',
    routeLabel: '返回总览',
    summary: '无需公网 IP、切勿直接端口映射！推荐使用 ZeroTier 组建私密虚拟局域网，在外用手机流量安全操控家中工作室。',
    points: [
      '在 ZeroTier Central 注册免费账号并创建私有网络（Private），记录 16 位 Network ID（默认分配 10.x / 192.168.x 私网段，工作室已内置白名单兼容）。',
      '在宿主机（OpenWrt / Linux / NAS Docker）安装 ZeroTier 并加入该 Network ID，回到网页勾选 Auth? 批准入网，记录宿主机虚拟 IP，并确保 `.env` 中 `PRINTLAB_BIND_IP=0.0.0.0`。',
      '在手机安装 ZeroTier One 客户端加入同一 Network ID 并网页授权，切到 4G/5G 流量访问 `http://<宿主机ZeroTier_IP>:8018`，建议「添加到主屏幕」。',
      '安全红线：所有 AI 对话、自动化与微信指令绝不自动启动实体打印，全部写接口受同源 CSRF 令牌与显式二次确认保护。',
    ],
    tips: '完整从 0 到 1 图文命令教程请查看仓库文档 docs/BEGINNER_GUIDE.md。',
  },
];

export default function UserGuide({ onNavigate }) {
  const [cat, setCat] = useState('all');
  const [query, setQuery] = useState('');

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return GUIDE_SECTIONS.filter((sec) => {
      if (cat !== 'all' && sec.category !== cat) return false;
      if (!q) return true;
      const hay = `${sec.title} ${sec.summary} ${sec.badge} ${sec.points.join(' ')} ${sec.tips || ''}`.toLowerCase();
      return hay.includes(q);
    });
  }, [cat, query]);

  return (
    <div className="guide-page">
      <header className="page-heading">
        <div>
          <span className="eyebrow">USER GUIDE · AI-3DLAB</span>
          <h1>使用指南</h1>
          <p>
            按当前已上线的全部功能整理，涵盖局域网直连、AI 助理顾问、AI 设计与 3D 拆件编辑、耗材库、炒面监工、跳过零件、自动化、微信控机与成本账本。
          </p>
        </div>
        <div className="device-heading-actions">
          <button type="button" className="button primary" onClick={() => onNavigate('onboarding')}>
            <Bot size={16} />
            直接问 AI助理顾问
          </button>
        </div>
      </header>

      {/* Open-source acknowledgement banner (crediting AFangTeam/PrintLab) */}
      <section className="guide-credit-card" aria-label="开源借鉴与致谢">
        <div className="guide-credit-icon" aria-hidden="true">
          <HeartHandshake size={22} />
        </div>
        <div className="guide-credit-body">
          <div className="guide-credit-head">
            <strong>开源作者与架构致谢</strong>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
              <a
                className="guide-ext-link"
                href="https://github.com/davidren0513"
                target="_blank"
                rel="noreferrer"
              >
                David Ren (@davidren0513)
                <ExternalLink size={14} />
              </a>
              <a
                className="guide-ext-link"
                href="https://github.com/AFangTeam/PrintLab"
                target="_blank"
                rel="noreferrer"
              >
                上游参考 · AFangTeam/PrintLab
                <ExternalLink size={14} />
              </a>
            </div>
          </div>
          <p>
            本项目由 <strong>David Ren（<a href="https://github.com/davidren0513" target="_blank" rel="noreferrer">github.com/davidren0513</a>）</strong> 深度重构并开源维护；部分基础工作空间架构、共享资料沉淀规范（<code>Context/</code>、<code>Library/</code>、<code>Project/</code>）及「绝不自动触发实体打印」的安全审批理念，借鉴参考了{' '}
            <strong>AFang 的 GitHub 开源项目（AFangTeam/PrintLab）</strong>。在此基础上全面新增了局域网直连、OpenAI 原生设计与 3D 斜切拆件、AI 炒面监工、拟物耗材库、自动化引擎、微信双向控制、SD 卡空间分析、打印成本账本与手机端交互优化。
          </p>
        </div>
      </section>

      {/* 3-step quick start */}
      <section className="guide-quickstart" aria-label="三步快速上手">
        <div className="guide-block-head">
          <BookOpen size={18} />
          <h2>三步快速上手</h2>
        </div>
        <div className="guide-step-grid">
          {QUICK_STEPS.map((s) => (
            <article key={s.step} className="guide-step-card">
              <span className="guide-step-num">{s.step}</span>
              <h3>{s.title}</h3>
              <p>{s.desc}</p>
              <button type="button" className="text-link guide-jump" onClick={() => onNavigate(s.route)}>
                {s.cta}
                <ArrowRight size={15} />
              </button>
            </article>
          ))}
        </div>
      </section>

      {/* Filter + search toolbar */}
      <div className="collection-toolbar guide-toolbar">
        <div className="filter-tabs" role="group" aria-label="指南模块分类">
          {CATEGORIES.map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={cat === key ? 'selected' : ''}
              onClick={() => setCat(key)}
            >
              {label}
            </button>
          ))}
        </div>
        <label className="search-box">
          <Search size={17} />
          <input
            aria-label="搜索使用指南"
            placeholder="搜索功能关键词（如 跳过零件 / 微信 / 拆件 / 账本）"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
      </div>

      {/* Feature Guide Cards */}
      {filtered.length === 0 ? (
        <div className="empty-state">
          <Search size={30} />
          <h3>没有找到匹配的使用说明</h3>
          <p>试试换个关键词，或切换回「全部模块」。</p>
        </div>
      ) : (
        <div className="guide-cards-grid">
          {filtered.map((sec) => {
            const Icon = sec.icon;
            return (
              <article key={sec.id} className="guide-card">
                <div className="guide-card-top">
                  <div className="guide-card-icon">
                    <Icon size={20} />
                  </div>
                  <div className="guide-card-heading">
                    <span className="guide-badge">{sec.badge}</span>
                    <h3>{sec.title}</h3>
                  </div>
                </div>
                <p className="guide-card-summary">{sec.summary}</p>
                <ul className="guide-card-list">
                  {sec.points.map((pt, i) => (
                    <li key={i}>
                      <CheckCircle2 size={14} />
                      <span>{pt}</span>
                    </li>
                  ))}
                </ul>
                {sec.tips && (
                  <div className="guide-tip-box">
                    <MessageCircle size={14} />
                    <span>{sec.tips}</span>
                  </div>
                )}
                <div className="guide-card-foot">
                  <button type="button" className="button secondary guide-go-btn" onClick={() => onNavigate(sec.route)}>
                    {sec.routeLabel}
                    <ArrowRight size={15} />
                  </button>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {/* Mobile quick tip footer */}
      <section className="guide-mobile-note">
        <Smartphone size={18} />
        <div>
          <strong>手机端快捷提示</strong>
          <p>
            手机浏览时可直接通过页面底部导航栏在「总览 / AI 顾问 / 设备 / 耗材库」之间单手切换，点击右下角「更多」即可呼出全部菜单（含 AI 设计台、3D 编辑、自动化、打印历史账本与本指南）。
          </p>
        </div>
      </section>
    </div>
  );
}
