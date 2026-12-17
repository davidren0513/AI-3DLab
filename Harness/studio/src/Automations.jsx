import React, { useEffect, useState } from 'react';
import {
  Zap,
  Plus,
  Play,
  Pencil,
  Trash2,
  RefreshCw,
  CheckCircle2,
  AlertCircle,
  Clock,
  Bell,
  Lightbulb,
  Gauge,
  Wind,
  X,
  Sparkles,
  ScrollText,
  ArrowRight,
  Camera,
  Timer,
  Thermometer,
  PauseCircle,
  HardDrive,
  Globe,
  ArrowUp,
  ArrowDown,
  Filter,
} from 'lucide-react';
import { requestJson } from './request-json';
import './automations.css';

const TRIGGER_OPTIONS = [
  { value: 'print_started', label: '打印开始（事件）', group: 'event' },
  { value: 'print_finished', label: '打印完成（事件）', group: 'event' },
  { value: 'print_paused', label: '打印暂停（事件）', group: 'event' },
  { value: 'print_failed', label: '打印异常 / HMS 告警（事件）', group: 'event' },
  { value: 'progress_reached', label: '打印进度达到指定 %（节点）', group: 'event' },
  { value: 'layer_reached', label: '打印到达指定层数（节点）', group: 'event' },
  { value: 'bed_cooled', label: '完工后热床冷却至目标温度（节点）', group: 'event' },
  { value: 'nozzle_temp_high', label: '喷嘴温度超过阈值（阈值）', group: 'threshold' },
  { value: 'printing_interval', label: '打印中定时循环（周期）', group: 'schedule' },
  { value: 'daily_schedule', label: '每日定时执行（定时）', group: 'schedule' },
  { value: 'filament_low', label: '单卷耗材不足（阈值）', group: 'threshold' },
  { value: 'stock_low', label: '材质库存不足（阈值）', group: 'threshold' },
  { value: 'ams_humidity_high', label: 'AMS 湿度过高（阈值）', group: 'threshold' },
  { value: 'sdcard_usage_high', label: 'SD 卡空间占用过高（阈值）', group: 'threshold' },
];

const DELAY_PRESETS = [
  [5, '5 秒'],
  [30, '30 秒'],
  [60, '1 分钟'],
  [180, '3 分钟'],
  [300, '5 分钟'],
  [600, '10 分钟'],
  [1800, '30 分钟'],
];

const SD_CLEANUP_LABELS = {
  ipcam_7d: '7 天前监控录像',
  timelapse_30d: '30 天前延时摄影',
  models_30d: '30 天前切片缓存',
};

const QUICK_TEMPLATES = [
  {
    chip: '⏱️ 首层 3 分钟后拍照检查',
    name: '打印开始 3 分钟后开灯拍照检查首层',
    description: '打印启动后延迟 180 秒等首层铺完，自动开灯、延迟 3 秒对焦并抓拍微信推送。',
    cooldown_seconds: 300,
    trigger: { type: 'print_started' },
    conditions: {},
    actions: [
      { type: 'delay', seconds: 180 },
      { type: 'chamber_light', on: true },
      { type: 'delay', seconds: 3 },
      {
        type: 'wechat_notify',
        attach_camera: true,
        message: '🔍 首层巡检：{task}\n当前进度 {progress}%（{layer}）｜喷嘴 {nozzle}°C｜热床 {bed}°C',
      },
    ],
  },
  {
    chip: '✅ 完工发图 → 延迟 5 分钟关灯',
    name: '打印完成发图，延迟 5 分钟关灯关风扇',
    description: '成品完工先拍照推送，延迟 300 秒留出散热观察时间后自动关闭机箱灯和排风扇。',
    cooldown_seconds: 60,
    trigger: { type: 'print_finished' },
    conditions: {},
    actions: [
      {
        type: 'wechat_notify',
        attach_camera: true,
        message: '✅ 成品已完工：{task}\n层数 {layer}｜5 分钟后将自动关灯关排风（{time}）',
      },
      { type: 'delay', seconds: 300 },
      { type: 'chamber_light', on: false },
      { type: 'fan_speed', fan: 'chamber', percent: 0 },
    ],
  },
  {
    chip: '❄️ 完工热床冷却提醒取件',
    name: '完工后热床降至 35°C 提醒取件',
    description: '打印完成后自动监控热床温度，冷却至 35°C 以下立即通知取件并关灯。',
    cooldown_seconds: 120,
    trigger: { type: 'bed_cooled', max_bed_temp: 35 },
    conditions: {},
    actions: [
      {
        type: 'wechat_notify',
        attach_camera: false,
        message: '❄️ 可以轻松取件了！\n{reason}\n当前热床 {bed}°C（{time}）',
      },
      { type: 'chamber_light', on: false },
    ],
  },
  {
    chip: '🔇 夜间到第 3 层切静音',
    name: '夜间打印至第 3 层自动切静音档',
    description: '仅在 22:00 - 07:00 生效：首层稳固后自动切换到 50% 静音模式降噪。',
    cooldown_seconds: 300,
    trigger: { type: 'layer_reached', target_layer: 3 },
    conditions: { time_window: { start: '22:00', end: '07:00' } },
    actions: [{ type: 'print_speed', level: 1 }],
  },
  {
    chip: '🎯 进度 50% 半程拍照',
    name: '打印到达 50% 半程拍照播报',
    description: '每个任务进度到达 50% 时自动推送实时进度与照片，确认中途无炒面。',
    cooldown_seconds: 300,
    trigger: { type: 'progress_reached', target_percent: 50 },
    conditions: {},
    actions: [
      {
        type: 'wechat_notify',
        attach_camera: true,
        message: '🎯 打印已过半：{task}\n进度 {progress}%（{layer}）｜预计剩余 {remaining_min} 分钟',
      },
    ],
  },
  {
    chip: '🌙 每天 23:00 自动关灯',
    name: '每天 23:00 自动关闭机箱灯',
    description: '夜间打印机空闲时自动关灯。',
    cooldown_seconds: 3600,
    trigger: { type: 'daily_schedule', time: '23:00', only_when_idle: true, tz_offset_hours: 8 },
    conditions: {},
    actions: [{ type: 'chamber_light', on: false }],
  },
  {
    chip: '📸 打印中每 15 分钟发图',
    name: '打印中每 15 分钟发实时照片',
    description: '仅在打印进行中推送摄像头实拍图与进度。',
    cooldown_seconds: 60,
    trigger: { type: 'printing_interval', interval_seconds: 900 },
    conditions: {},
    actions: [
      {
        type: 'wechat_notify',
        attach_camera: true,
        message: '📸 进度播报：{task}\n进度 {progress}%（{layer}）｜剩余 {remaining_min} 分钟\n喷嘴 {nozzle}°C｜热床 {bed}°C',
      },
    ],
  },
  {
    chip: '🧹 SD 卡超容自动清理',
    name: 'SD 卡超 20 GB 自动清理 7 天前监控',
    description: 'SD 卡占用过高时自动清理 7 天前监控录像并推送释放结果。',
    cooldown_seconds: 43200,
    trigger: { type: 'sdcard_usage_high', max_gb: 20 },
    conditions: {},
    actions: [
      { type: 'sd_cleanup', mode: 'ipcam_7d' },
      {
        type: 'wechat_notify',
        attach_camera: false,
        message: '🧹 SD 卡空间自动维护完成\n{reason}',
      },
    ],
  },
  {
    chip: '⚠️ 打印异常 / HMS 告警',
    name: '打印失败或 HMS 故障立即告警',
    description: '检测到打印失败或新增 HMS 告警时，立即抓拍画面推送微信。',
    cooldown_seconds: 300,
    trigger: { type: 'print_failed' },
    conditions: {},
    actions: [
      {
        type: 'wechat_notify',
        attach_camera: true,
        message: '🚨 P1S 打印异常告警！\n{reason}\n当前任务：{task}（进度 {progress}%）',
      },
    ],
  },
  {
    chip: '💧 AMS 湿度过高提醒',
    name: 'AMS 内部湿度超 40% 提醒',
    description: 'AMS 湿度偏高时提醒更换干燥剂或烘料。',
    cooldown_seconds: 43200,
    trigger: { type: 'ams_humidity_high', max_humidity_percent: 40 },
    conditions: {},
    actions: [
      {
        type: 'wechat_notify',
        attach_camera: false,
        message: '💧 AMS 湿度提醒\n{reason}',
      },
    ],
  },
];

const TEMPLATE_VARS = [
  ['{task}', '任务名'],
  ['{progress}', '进度%'],
  ['{layer}', '层数'],
  ['{remaining_min}', '剩余分钟'],
  ['{nozzle}', '喷嘴°C'],
  ['{bed}', '热床°C'],
  ['{reason}', '触发原因'],
  ['{time}', '当前时间'],
];

const SPEED_NAMES = { 1: '静音 50%', 2: '标准 100%', 3: '运动 124%', 4: '狂暴 166%' };
const FAN_NAMES = { part: '模型冷却风扇', aux: '辅助风扇', chamber: '腔室排风扇' };

async function writeAuto(url, method, body) {
  const session = await requestJson('/api/prepared/session');
  return requestJson(url, {
    method,
    headers: {
      'Content-Type': 'application/json',
      'X-PrintLab-CSRF': session.csrf_token,
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

function fmtTime(t) {
  if (!t) return '尚无记录';
  const d = new Date(t);
  return Number.isNaN(+d) ? '未知' : d.toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

function fmtDelay(seconds) {
  const s = Math.max(1, Number(seconds || 1));
  if (s >= 3600 && s % 3600 === 0) return `${s / 3600} 小时`;
  if (s >= 60 && s % 60 === 0) return `${s / 60} 分钟`;
  if (s >= 60) return `${Math.floor(s / 60)} 分 ${s % 60} 秒`;
  return `${s} 秒`;
}

function conditionsSummary(cond) {
  if (!cond || typeof cond !== 'object') return '';
  const parts = [];
  if (cond.time_window?.start && cond.time_window?.end) {
    parts.push(`仅 ${cond.time_window.start}–${cond.time_window.end}`);
  }
  if (cond.printer_state === 'printing') parts.push('仅打印中');
  if (cond.printer_state === 'idle') parts.push('仅空闲时');
  return parts.join(' · ');
}

function triggerSummary(trig) {
  if (!trig) return '未配置触发器';
  switch (trig.type) {
    case 'print_started':
      return '当 P1S 开始打印新任务时';
    case 'print_finished':
      return '当 P1S 完成当前打印任务时';
    case 'print_paused':
      return '当 P1S 进入暂停状态时';
    case 'print_failed':
      return '当 P1S 打印失败或出现新 HMS 告警时';
    case 'progress_reached':
      return `当打印进度达到 ${trig.target_percent ?? 50}% 时（每任务一次）`;
    case 'layer_reached':
      return `当打印到达第 ${trig.target_layer ?? 3} 层时（每任务一次）`;
    case 'bed_cooled':
      return `当完工后热床冷却至 ≤ ${trig.max_bed_temp ?? 35}°C 时`;
    case 'nozzle_temp_high':
      return `当喷嘴温度达到 ≥ ${trig.min_nozzle_temp ?? 260}°C 时`;
    case 'printing_interval': {
      const sec = Number(trig.interval_seconds || 1800);
      return sec >= 60 ? `打印进行中 · 每隔 ${Math.round(sec / 60)} 分钟` : `打印进行中 · 每隔 ${sec} 秒`;
    }
    case 'daily_schedule':
      return `每天 ${trig.time || '23:00'}${trig.only_when_idle ? '（仅空闲时执行）' : ''}`;
    case 'filament_low':
      return `在用耗材剩余 ≤ ${trig.threshold_grams ?? 150}g 或 ≤ ${trig.threshold_percent ?? 15}%`;
    case 'stock_low':
      return `${trig.material === 'ALL' ? '全部材质' : trig.material || 'PLA'} 可用库存 < ${trig.min_spools ?? 2} 卷`;
    case 'ams_humidity_high':
      return `AMS 内部湿度 ≥ ${trig.max_humidity_percent ?? 40}%`;
    case 'sdcard_usage_high':
      return `P1S SD 卡缓存与延时占用 ≥ ${trig.max_gb ?? 6} GB`;
    default:
      return trig.type;
  }
}

function triggerGroup(ttype) {
  const found = TRIGGER_OPTIONS.find((o) => o.value === ttype);
  return found?.group || 'event';
}

function actionLabel(act) {
  switch (act.type) {
    case 'delay':
      return `延迟 ${fmtDelay(act.seconds)}`;
    case 'wechat_notify':
      return act.attach_camera ? '微信带图推送' : '微信文本提醒';
    case 'webhook':
      return 'Webhook 推送';
    case 'chamber_light':
      return act.on ? '开启机箱灯' : '关闭机箱灯';
    case 'print_speed':
      return `速度 → ${SPEED_NAMES[act.level] || act.level}`;
    case 'fan_speed':
      return `${FAN_NAMES[act.fan] || act.fan} → ${act.percent}%`;
    case 'set_bed_temp':
      return `热床 → ${act.temp ?? 0}°C`;
    case 'set_nozzle_temp':
      return `喷嘴 → ${act.temp ?? 0}°C`;
    case 'pause_print':
      return '暂停打印';
    case 'sync_ams':
      return '同步 AMS 耗材';
    case 'sd_cleanup':
      return `清理 ${SD_CLEANUP_LABELS[act.mode] || act.mode}`;
    default:
      return act.type;
  }
}

function defaultTrigger(type) {
  switch (type) {
    case 'progress_reached':
      return { type, target_percent: 50 };
    case 'layer_reached':
      return { type, target_layer: 3 };
    case 'bed_cooled':
      return { type, max_bed_temp: 35 };
    case 'nozzle_temp_high':
      return { type, min_nozzle_temp: 260 };
    case 'printing_interval':
      return { type, interval_seconds: 1800 };
    case 'daily_schedule':
      return { type, time: '23:00', only_when_idle: true, tz_offset_hours: 8 };
    case 'filament_low':
      return { type, threshold_grams: 150, threshold_percent: 15 };
    case 'stock_low':
      return { type, material: 'PLA', min_spools: 2 };
    case 'ams_humidity_high':
      return { type, max_humidity_percent: 40 };
    case 'sdcard_usage_high':
      return { type, max_gb: 6.0 };
    default:
      return { type };
  }
}

function defaultAction(type) {
  switch (type) {
    case 'delay':
      return { type, seconds: 60 };
    case 'webhook':
      return {
        type,
        url: '',
        message: '📢 AI-3DLab 自动化提醒：{reason}\n任务：{task}｜进度 {progress}%（{time}）',
      };
    case 'chamber_light':
      return { type, on: false };
    case 'print_speed':
      return { type, level: 1 };
    case 'fan_speed':
      return { type, fan: 'chamber', percent: 0 };
    case 'set_bed_temp':
      return { type, temp: 0 };
    case 'set_nozzle_temp':
      return { type, temp: 0 };
    case 'pause_print':
      return { type };
    case 'sync_ams':
      return { type };
    case 'sd_cleanup':
      return { type, mode: 'ipcam_7d' };
    default:
      return {
        type: 'wechat_notify',
        attach_camera: true,
        message: '📢 AI-3DLab 自动化提醒：{reason}\n任务：{task}｜进度 {progress}%（{time}）',
      };
  }
}

export default function Automations({ onNavigate }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [subTab, setSubTab] = useState('rules');
  const [confirmDeleteId, setConfirmDeleteId] = useState('');

  // Editor modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [form, setForm] = useState({
    name: '',
    description: '',
    enabled: true,
    cooldown_seconds: 300,
    trigger: defaultTrigger('print_finished'),
    conditions: {},
    actions: [defaultAction('wechat_notify')],
  });

  async function load(silent = false) {
    if (!silent) setLoading(true);
    try {
      const res = await requestJson('/api/automations');
      setData(res);
      setError('');
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    const onRef = () => load(true);
    window.addEventListener('printlab:refresh', onRef);
    return () => window.removeEventListener('printlab:refresh', onRef);
  }, []);

  useEffect(() => {
    if (!modalOpen) return;
    const onKey = (e) => {
      if (e.key === 'Escape') setModalOpen(false);
    };
    document.addEventListener('keydown', onKey);
    document.body.style.overflow = 'hidden';
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = '';
    };
  }, [modalOpen]);

  function openNewModal(template = null) {
    setEditingId(null);
    if (template) {
      setForm({
        name: template.name,
        description: template.description || '',
        enabled: true,
        cooldown_seconds: template.cooldown_seconds ?? 300,
        trigger: { ...template.trigger },
        conditions: template.conditions ? JSON.parse(JSON.stringify(template.conditions)) : {},
        actions: template.actions.map((a) => ({ ...a })),
      });
    } else {
      setForm({
        name: '',
        description: '',
        enabled: true,
        cooldown_seconds: 300,
        trigger: defaultTrigger('daily_schedule'),
        conditions: {},
        actions: [defaultAction('chamber_light')],
      });
    }
    setModalOpen(true);
  }

  function openEditModal(rule) {
    setEditingId(rule.id);
    setForm({
      name: rule.name || '',
      description: rule.description || '',
      enabled: Boolean(rule.enabled),
      cooldown_seconds: rule.cooldown_seconds ?? 300,
      trigger: { ...(rule.trigger || defaultTrigger('print_finished')) },
      conditions: rule.conditions ? JSON.parse(JSON.stringify(rule.conditions)) : {},
      actions: (rule.actions || [defaultAction('wechat_notify')]).map((a) => ({ ...a })),
    });
    setModalOpen(true);
  }

  async function handleSave(e) {
    e.preventDefault();
    if (busy) return;
    setBusy('save');
    setError('');
    setNotice('');
    try {
      const url = editingId ? `/api/automations/rules/${encodeURIComponent(editingId)}` : '/api/automations/rules';
      const method = editingId ? 'PUT' : 'POST';
      const res = await writeAuto(url, method, form);
      setData(res.overview);
      setModalOpen(false);
      setNotice(`已保存自动化规则「${res.rule.name}」。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleToggle(rule) {
    if (busy) return;
    setBusy(`toggle:${rule.id}`);
    setError('');
    try {
      const res = await writeAuto(`/api/automations/rules/${encodeURIComponent(rule.id)}/toggle`, 'PATCH', {
        enabled: !rule.enabled,
      });
      setData(res.overview);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleTest(rule) {
    if (busy) return;
    setBusy(`test:${rule.id}`);
    setError('');
    setNotice('');
    try {
      const res = await writeAuto(`/api/automations/rules/${encodeURIComponent(rule.id)}/test`, 'POST', {});
      setData(res.overview);
      const details = (res.log?.results || []).map((r) => `${r.ok ? '✓' : '✗'} ${r.detail}`).join('；');
      if (res.log?.ok) {
        setNotice(`试跑成功「${rule.name}」：${details}`);
      } else {
        setError(`试跑部分失败「${rule.name}」：${details}`);
      }
    } catch (err) {
      setError(`试跑失败：${err.message}`);
    } finally {
      setBusy('');
    }
  }

  async function handleDelete(rule) {
    if (busy) return;
    setBusy(`del:${rule.id}`);
    setError('');
    setNotice('');
    try {
      const res = await writeAuto(`/api/automations/rules/${encodeURIComponent(rule.id)}`, 'DELETE');
      setData(res.overview);
      setConfirmDeleteId('');
      setNotice(`已删除规则「${rule.name}」。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleClearLogs() {
    if (busy) return;
    setBusy('clear-logs');
    try {
      await writeAuto('/api/automations/logs/clear', 'POST', {});
      await load(true);
      setNotice('已清空执行日志。');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleCancelDelayed(jobId) {
    if (busy) return;
    setBusy(`cancel:${jobId}`);
    setError('');
    try {
      const res = await writeAuto(`/api/automations/delayed/${encodeURIComponent(jobId)}/cancel`, 'POST', {});
      setData(res.overview);
      setNotice('已发送取消信号给进行中的延迟自动化任务。');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  function moveAction(idx, delta) {
    setForm((prev) => {
      const target = idx + delta;
      if (target < 0 || target >= prev.actions.length) return prev;
      const next = [...prev.actions];
      const [item] = next.splice(idx, 1);
      next.splice(target, 0, item);
      return { ...prev, actions: next };
    });
  }

  function updateAction(idx, patch) {
    setForm((prev) => ({
      ...prev,
      actions: prev.actions.map((a, i) => (i === idx ? { ...a, ...patch } : a)),
    }));
  }

  function changeActionType(idx, nextType) {
    setForm((prev) => ({
      ...prev,
      actions: prev.actions.map((a, i) => (i === idx ? defaultAction(nextType) : a)),
    }));
  }

  function appendVarToAction(idx, token) {
    setForm((prev) => ({
      ...prev,
      actions: prev.actions.map((a, i) => (i === idx ? { ...a, message: `${a.message || ''}${token}` } : a)),
    }));
  }

  const rules = data?.rules || [];
  const logs = data?.logs || [];
  const pendingDelayed = data?.runtime?.pending_delayed || [];
  const summary = data?.summary || { total: 0, enabled: 0, runs_24h: 0 };
  const sdBytes = data?.runtime?.last_sd_total_bytes;

  return (
    <div className="auto-page">
      <header className="page-heading">
        <div>
          <span className="eyebrow">SMART AUTOMATION ENGINE</span>
          <h1>自动化中心</h1>
          <p>
            基于 P1S 实时状态、进度/层数/冷却节点、时间段条件与延迟编排自动联动设备及微信/Webhook 推送；也可以在「AI 助理顾问」直接一句话让 AI 帮你创建。
          </p>
        </div>
        <div className="auto-head-actions">
          <button type="button" className="button secondary" onClick={() => onNavigate('onboarding')}>
            <Sparkles size={16} />
            让 AI 创建规则
          </button>
          <button type="button" className="button secondary" disabled={loading} onClick={() => load()}>
            <RefreshCw size={16} className={loading ? 'spin' : ''} />
            刷新
          </button>
          <button type="button" className="button primary" onClick={() => openNewModal()}>
            <Plus size={17} />
            新建自动化
          </button>
        </div>
      </header>

      {/* KPI Strip */}
      <section className="auto-stats-strip">
        <div className="auto-stat">
          <strong>{summary.total}</strong>
          <span>自动化规则总数</span>
        </div>
        <div className="auto-stat ok">
          <strong>{summary.enabled}</strong>
          <span>当前运行中</span>
        </div>
        <div className="auto-stat">
          <strong>{summary.runs_24h}</strong>
          <span>近 24 小时执行次数</span>
        </div>
        <button className={`auto-stat link-stat ${data?.astrbot_ready ? 'ok' : 'warn'}`} onClick={() => onNavigate('device')}>
          <strong>{data?.astrbot_ready ? '已就绪' : '待配置'}</strong>
          <span>
            微信推送通道（AstrBot） <ArrowRight size={13} />
          </span>
        </button>
      </section>

      {notice && (
        <div className="auto-banner ok" role="status">
          <CheckCircle2 size={17} />
          <span>{notice}</span>
          <button className="icon-button" onClick={() => setNotice('')} aria-label="关闭">
            <X size={15} />
          </button>
        </div>
      )}
      {error && (
        <div className="auto-banner err" role="alert">
          <AlertCircle size={17} />
          <span>{error}</span>
          <button className="icon-button" onClick={() => setError('')} aria-label="关闭">
            <X size={15} />
          </button>
        </div>
      )}

      {pendingDelayed.length > 0 && (
        <section className="auto-pending-panel" role="status">
          <div className="auto-pending-title">
            <Timer size={16} />
            <strong>正在等待延迟执行的任务（{pendingDelayed.length}）</strong>
          </div>
          <div className="auto-pending-list">
            {pendingDelayed.map((job) => (
              <div key={job.job_id} className="auto-pending-row">
                <div>
                  <strong>{job.rule_name}</strong>
                  <span>{job.current_step} · 总延迟 {fmtDelay(job.total_delay_seconds)}</span>
                </div>
                <button
                  type="button"
                  className="auto-mini-btn ghost-danger"
                  disabled={busy === `cancel:${job.job_id}`}
                  onClick={() => handleCancelDelayed(job.job_id)}
                >
                  取消等待
                </button>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* Quick Preset Bar */}
      <section className="auto-presets-bar">
        <span className="auto-presets-label">
          <Zap size={15} /> 常用场景一键新建：
        </span>
        <div className="auto-presets-chips">
          {QUICK_TEMPLATES.map((tpl, idx) => (
            <button key={idx} type="button" className="auto-preset-chip" onClick={() => openNewModal(tpl)}>
              {tpl.chip}
            </button>
          ))}
        </div>
      </section>

      {/* Sub-tabs */}
      <div className="auto-subtabs-bar">
        <div className="detail-tabs" role="tablist">
          <button
            role="tab"
            aria-selected={subTab === 'rules'}
            className={subTab === 'rules' ? 'selected' : ''}
            onClick={() => setSubTab('rules')}
          >
            <Zap size={15} /> 规则列表 <span>{rules.length}</span>
          </button>
          <button
            role="tab"
            aria-selected={subTab === 'logs'}
            className={subTab === 'logs' ? 'selected' : ''}
            onClick={() => setSubTab('logs')}
          >
            <ScrollText size={15} /> 执行日志 <span>{logs.length}</span>
          </button>
        </div>
        <div className="auto-rt-meta">
          <span>后台调度：{data?.runtime?.started ? '运行中（每 20s 检测）' : '待启动'}</span>
          {sdBytes != null && <span>· SD 卡已统计 {(sdBytes / 1073741824).toFixed(2)} GB</span>}
        </div>
      </div>

      {loading && !data ? (
        <p className="muted">正在读取自动化规则…</p>
      ) : subTab === 'rules' ? (
        rules.length ? (
          <div className="auto-grid">
            {rules.map((rule) => {
              const grp = triggerGroup(rule.trigger?.type);
              const testing = busy === `test:${rule.id}`;
              const toggling = busy === `toggle:${rule.id}`;
              const lastLog = logs.find((l) => l.rule_id === rule.id);
              return (
                <article key={rule.id} className={`auto-card ${rule.enabled ? 'is-enabled' : 'is-disabled'}`}>
                  <div className="auto-card-top">
                    <div className="auto-card-badges">
                      <span className={`auto-type-pill grp-${grp}`}>
                        {grp === 'event' ? '事件触发' : grp === 'schedule' ? '定时周期' : '阈值告警'}
                      </span>
                      <span className="auto-id-chip">{rule.id}</span>
                    </div>
                    <label className="auto-switch" title={rule.enabled ? '点击停用' : '点击启用'}>
                      <input
                        type="checkbox"
                        checked={Boolean(rule.enabled)}
                        disabled={toggling}
                        onChange={() => handleToggle(rule)}
                      />
                      <span className="auto-slider" />
                    </label>
                  </div>

                  <h3>{rule.name}</h3>
                  {rule.description && <p className="auto-card-desc">{rule.description}</p>}

                  <div className="auto-condition-row">
                    <Clock size={14} />
                    <span>{triggerSummary(rule.trigger)}</span>
                  </div>
                  {conditionsSummary(rule.conditions) && (
                    <div className="auto-guard-pill">
                      <Filter size={12} />
                      <span>前置条件：{conditionsSummary(rule.conditions)}</span>
                    </div>
                  )}

                  <div className="auto-actions-chips">
                    {(rule.actions || []).map((act, idx) => (
                      <span key={idx} className={`auto-action-chip ${act.type === 'delay' ? 'is-delay' : ''}`}>
                        {act.type === 'delay' ? (
                          <Timer size={13} />
                        ) : act.type === 'wechat_notify' ? (
                          act.attach_camera ? <Camera size={13} /> : <Bell size={13} />
                        ) : act.type === 'webhook' ? (
                          <Globe size={13} />
                        ) : act.type === 'chamber_light' ? (
                          <Lightbulb size={13} />
                        ) : act.type === 'print_speed' ? (
                          <Gauge size={13} />
                        ) : act.type === 'fan_speed' ? (
                          <Wind size={13} />
                        ) : act.type === 'set_bed_temp' || act.type === 'set_nozzle_temp' ? (
                          <Thermometer size={13} />
                        ) : act.type === 'pause_print' ? (
                          <PauseCircle size={13} />
                        ) : act.type === 'sd_cleanup' ? (
                          <HardDrive size={13} />
                        ) : (
                          <RefreshCw size={13} />
                        )}
                        {actionLabel(act)}
                      </span>
                    ))}
                  </div>

                  <div className="auto-card-foot">
                    <span className="auto-last-run">
                      {lastLog ? `上次执行：${fmtTime(lastLog.at)}（${lastLog.ok ? '成功' : '失败'}）` : '尚未触发过'}
                    </span>
                    <div className="auto-card-btns">
                      <button
                        type="button"
                        className="auto-mini-btn"
                        disabled={!!busy}
                        onClick={() => handleTest(rule)}
                        title="立刻执行一次该规则的全部动作以验证效果"
                      >
                        <Play size={13} />
                        {testing ? '执行中…' : '立即试跑'}
                      </button>
                      <button type="button" className="auto-mini-btn" disabled={!!busy} onClick={() => openEditModal(rule)}>
                        <Pencil size={13} />
                        编辑
                      </button>
                      {confirmDeleteId === rule.id ? (
                        <button
                          type="button"
                          className="auto-mini-btn danger"
                          disabled={!!busy}
                          onClick={() => handleDelete(rule)}
                        >
                          确认删
                        </button>
                      ) : (
                        <button
                          type="button"
                          className="auto-mini-btn ghost-danger"
                          disabled={!!busy}
                          onClick={() => setConfirmDeleteId(rule.id)}
                          aria-label="删除规则"
                        >
                          <Trash2 size={13} />
                        </button>
                      )}
                    </div>
                  </div>
                </article>
              );
            })}
          </div>
        ) : (
          <div className="empty-state">
            <Zap size={34} strokeWidth={1.3} />
            <h3>还没有自动化规则</h3>
            <p>点击上方任意模板，或点「新建自动化」即可快速创建。</p>
          </div>
        )
      ) : (
        <section className="auto-logs-panel">
          <div className="auto-logs-head">
            <span>最近保留最多 120 条自动化执行记录</span>
            {logs.length > 0 && (
              <button className="button secondary auto-compact-btn" disabled={!!busy} onClick={handleClearLogs}>
                <Trash2 size={14} />
                清空日志
              </button>
            )}
          </div>
          {logs.length ? (
            <div className="auto-logs-list">
              {logs.map((row) => (
                <article key={row.id} className={`auto-log-row ${row.ok ? 'ok' : 'err'}`}>
                  <div className="auto-log-top">
                    <div className="auto-log-title">
                      {row.ok ? <CheckCircle2 size={16} /> : <AlertCircle size={16} />}
                      <strong>{row.rule_name}</strong>
                      <span className="auto-log-tag">{row.manual ? '手动试跑' : '自动触发'}</span>
                    </div>
                    <span className="auto-log-time">{fmtTime(row.at)}</span>
                  </div>
                  <p className="auto-log-reason">{row.reason}</p>
                  <ul className="auto-log-results">
                    {(row.results || []).map((r, i) => (
                      <li key={i} className={r.ok ? 'ok' : 'err'}>
                        <span>{r.ok ? '✓' : '✗'}</span>
                        <span>{r.detail}</span>
                      </li>
                    ))}
                  </ul>
                </article>
              ))}
            </div>
          ) : (
            <div className="empty-state">
              <ScrollText size={32} strokeWidth={1.3} />
              <h3>暂无执行记录</h3>
              <p>规则被自动触发或点击「立即试跑」后，这里会记录每次执行结果。</p>
            </div>
          )}
        </section>
      )}

      {/* Create / Edit Rule Modal */}
      {modalOpen && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setModalOpen(false)}>
          <section className="modal modal-wide auto-modal" role="dialog" aria-modal="true" aria-label={editingId ? '编辑自动化规则' : '新建自动化规则'}>
            <div className="modal-heading">
              <h2>{editingId ? '编辑自动化规则' : '新建自动化规则'}</h2>
              <button className="icon-button" type="button" onClick={() => setModalOpen(false)} aria-label="关闭">
                <X size={20} />
              </button>
            </div>

            <form className="auto-form" onSubmit={handleSave}>
              <div className="auto-form-row2">
                <label className="field">
                  规则名称
                  <input
                    required
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                    placeholder="例如：每天 23:00 自动关灯"
                  />
                </label>
                <label className="field">
                  冷却防重时间（秒，0 表示不限）
                  <input
                    type="number"
                    min={0}
                    max={604800}
                    value={form.cooldown_seconds}
                    onChange={(e) => setForm({ ...form, cooldown_seconds: Number(e.target.value) })}
                  />
                </label>
              </div>

              <label className="field">
                规则说明（可选）
                <input
                  value={form.description}
                  onChange={(e) => setForm({ ...form, description: e.target.value })}
                  placeholder="简要说明这条自动化的用途"
                />
              </label>

              {/* Trigger Config */}
              <div className="auto-section-box">
                <h3>1. 当满足以下触发条件时</h3>
                <label className="field">
                  触发器类型
                  <select
                    value={form.trigger.type}
                    onChange={(e) => setForm({ ...form, trigger: defaultTrigger(e.target.value) })}
                  >
                    {TRIGGER_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </label>

                {form.trigger.type === 'printing_interval' && (
                  <label className="field">
                    播报间隔（秒，如 900 = 15 分钟，1800 = 30 分钟）
                    <input
                      type="number"
                      min={30}
                      max={86400}
                      value={form.trigger.interval_seconds ?? 1800}
                      onChange={(e) =>
                        setForm({ ...form, trigger: { ...form.trigger, interval_seconds: Number(e.target.value) } })
                      }
                    />
                  </label>
                )}

                {form.trigger.type === 'daily_schedule' && (
                  <div className="auto-form-row2">
                    <label className="field">
                      每天执行时间（北京时间 24 小时制）
                      <input
                        type="time"
                        required
                        value={form.trigger.time || '23:00'}
                        onChange={(e) =>
                          setForm({ ...form, trigger: { ...form.trigger, time: e.target.value } })
                        }
                      />
                    </label>
                    <label className="auto-checkbox-field">
                      <input
                        type="checkbox"
                        checked={Boolean(form.trigger.only_when_idle)}
                        onChange={(e) =>
                          setForm({ ...form, trigger: { ...form.trigger, only_when_idle: e.target.checked } })
                        }
                      />
                      <span>仅在打印机空闲时执行（打印中不打扰）</span>
                    </label>
                  </div>
                )}

                {form.trigger.type === 'filament_low' && (
                  <div className="auto-form-row2">
                    <label className="field">
                      剩余克数低于等于（g）
                      <input
                        type="number"
                        min={10}
                        max={900}
                        value={form.trigger.threshold_grams ?? 150}
                        onChange={(e) =>
                          setForm({ ...form, trigger: { ...form.trigger, threshold_grams: Number(e.target.value) } })
                        }
                      />
                    </label>
                    <label className="field">
                      或剩余百分比低于等于（%）
                      <input
                        type="number"
                        min={1}
                        max={80}
                        value={form.trigger.threshold_percent ?? 15}
                        onChange={(e) =>
                          setForm({ ...form, trigger: { ...form.trigger, threshold_percent: Number(e.target.value) } })
                        }
                      />
                    </label>
                  </div>
                )}

                {form.trigger.type === 'stock_low' && (
                  <div className="auto-form-row2">
                    <label className="field">
                      监控材质
                      <select
                        value={form.trigger.material || 'PLA'}
                        onChange={(e) =>
                          setForm({ ...form, trigger: { ...form.trigger, material: e.target.value } })
                        }
                      >
                        <option value="PLA">PLA</option>
                        <option value="PETG">PETG</option>
                        <option value="TPU">TPU</option>
                        <option value="ABS">ABS</option>
                        <option value="ALL">全部材质合计</option>
                      </select>
                    </label>
                    <label className="field">
                      可用卷数少于（卷）即提醒
                      <input
                        type="number"
                        min={1}
                        max={50}
                        value={form.trigger.min_spools ?? 2}
                        onChange={(e) =>
                          setForm({ ...form, trigger: { ...form.trigger, min_spools: Number(e.target.value) } })
                        }
                      />
                    </label>
                  </div>
                )}

                {form.trigger.type === 'ams_humidity_high' && (
                  <label className="field">
                    AMS 湿度达到或超过（%）即提醒
                    <input
                      type="number"
                      min={15}
                      max={90}
                      value={form.trigger.max_humidity_percent ?? 40}
                      onChange={(e) =>
                        setForm({ ...form, trigger: { ...form.trigger, max_humidity_percent: Number(e.target.value) } })
                      }
                    />
                  </label>
                )}

                {form.trigger.type === 'progress_reached' && (
                  <label className="field">
                    打印进度达到（%），每轮打印触发一次
                    <input
                      type="number"
                      min={1}
                      max={99}
                      value={form.trigger.target_percent ?? 50}
                      onChange={(e) =>
                        setForm({ ...form, trigger: { ...form.trigger, target_percent: Number(e.target.value) } })
                      }
                    />
                  </label>
                )}

                {form.trigger.type === 'layer_reached' && (
                  <label className="field">
                    打印到达指定层数（例如第 3 层首层完成），每轮打印触发一次
                    <input
                      type="number"
                      min={1}
                      max={50000}
                      value={form.trigger.target_layer ?? 3}
                      onChange={(e) =>
                        setForm({ ...form, trigger: { ...form.trigger, target_layer: Number(e.target.value) } })
                      }
                    />
                  </label>
                )}

                {form.trigger.type === 'bed_cooled' && (
                  <label className="field">
                    完工后热床冷却至低于等于（°C）时触发
                    <input
                      type="number"
                      min={15}
                      max={70}
                      value={form.trigger.max_bed_temp ?? 35}
                      onChange={(e) =>
                        setForm({ ...form, trigger: { ...form.trigger, max_bed_temp: Number(e.target.value) } })
                      }
                    />
                  </label>
                )}

                {form.trigger.type === 'nozzle_temp_high' && (
                  <label className="field">
                    喷嘴温度达到或超过（°C）时触发
                    <input
                      type="number"
                      min={50}
                      max={310}
                      value={form.trigger.min_nozzle_temp ?? 260}
                      onChange={(e) =>
                        setForm({ ...form, trigger: { ...form.trigger, min_nozzle_temp: Number(e.target.value) } })
                      }
                    />
                  </label>
                )}

                {form.trigger.type === 'sdcard_usage_high' && (
                  <label className="field">
                    SD 卡缓存与延时视频占用达到（GB）即提醒
                    <input
                      type="number"
                      step="0.5"
                      min={0.5}
                      max={256}
                      value={form.trigger.max_gb ?? 6.0}
                      onChange={(e) =>
                        setForm({ ...form, trigger: { ...form.trigger, max_gb: Number(e.target.value) } })
                      }
                    />
                  </label>
                )}
              </div>

              {/* Optional Conditions */}
              <div className="auto-section-box">
                <h3>2. 附加生效条件（可选，不设则全天候生效）</h3>
                <div className="auto-form-row3">
                  <label className="field">
                    设备状态限定
                    <select
                      value={form.conditions?.printer_state || 'any'}
                      onChange={(e) => {
                        const val = e.target.value;
                        const next = { ...(form.conditions || {}) };
                        if (val === 'any') delete next.printer_state;
                        else next.printer_state = val;
                        setForm({ ...form, conditions: next });
                      }}
                    >
                      <option value="any">不限设备状态</option>
                      <option value="printing">仅在打印进行中生效</option>
                      <option value="idle">仅在打印机空闲时生效</option>
                    </select>
                  </label>
                  <label className="field">
                    生效起始时间（支持跨午夜）
                    <input
                      type="time"
                      value={form.conditions?.time_window?.start || ''}
                      onChange={(e) => {
                        const start = e.target.value;
                        const end = form.conditions?.time_window?.end || '';
                        const next = { ...(form.conditions || {}) };
                        if (!start && !end) delete next.time_window;
                        else next.time_window = { start: start || '00:00', end: end || '23:59' };
                        setForm({ ...form, conditions: next });
                      }}
                    />
                  </label>
                  <label className="field">
                    生效结束时间
                    <input
                      type="time"
                      value={form.conditions?.time_window?.end || ''}
                      onChange={(e) => {
                        const end = e.target.value;
                        const start = form.conditions?.time_window?.start || '';
                        const next = { ...(form.conditions || {}) };
                        if (!start && !end) delete next.time_window;
                        else next.time_window = { start: start || '00:00', end: end || '23:59' };
                        setForm({ ...form, conditions: next });
                      }}
                    />
                  </label>
                </div>
              </div>

              {/* Actions Builder */}
              <div className="auto-section-box">
                <div className="auto-section-head">
                  <h3>3. 按顺序执行以下动作（支持插入多段延迟）</h3>
                  <div style={{ display: 'flex', gap: 6 }}>
                    <button
                      type="button"
                      className="auto-mini-btn"
                      disabled={form.actions.length >= 12}
                      onClick={() => setForm({ ...form, actions: [...form.actions, defaultAction('delay')] })}
                    >
                      <Timer size={13} /> 插入延迟
                    </button>
                    <button
                      type="button"
                      className="auto-mini-btn"
                      disabled={form.actions.length >= 12}
                      onClick={() => setForm({ ...form, actions: [...form.actions, defaultAction('chamber_light')] })}
                    >
                      <Plus size={13} /> 添加动作
                    </button>
                  </div>
                </div>

                {form.actions.map((act, idx) => (
                  <div className={`auto-action-editor ${act.type === 'delay' ? 'is-delay' : ''}`} key={idx}>
                    <div className="auto-action-editor-top">
                      <span className="auto-step-num">#{idx + 1}</span>
                      <select value={act.type} onChange={(e) => changeActionType(idx, e.target.value)}>
                        <option value="delay">⏱️ 延迟等待（秒 / 分钟）</option>
                        <option value="wechat_notify">微信推送提醒（AstrBot）</option>
                        <option value="webhook">自定义 Webhook 推送（企微/Bark/飞书/钉钉）</option>
                        <option value="chamber_light">开关机箱照明灯</option>
                        <option value="print_speed">切换打印速度档位</option>
                        <option value="fan_speed">调节打印机风扇</option>
                        <option value="set_bed_temp">设置热床目标温度</option>
                        <option value="set_nozzle_temp">设置喷嘴目标温度</option>
                        <option value="pause_print">暂停当前打印</option>
                        <option value="sync_ams">同步 AMS 耗材库</option>
                        <option value="sd_cleanup">自动清理 SD 卡旧文件</option>
                      </select>
                      <div className="auto-step-ops">
                        <button
                          type="button"
                          className="auto-mini-btn"
                          disabled={idx === 0}
                          title="上移步骤"
                          onClick={() => moveAction(idx, -1)}
                        >
                          <ArrowUp size={13} />
                        </button>
                        <button
                          type="button"
                          className="auto-mini-btn"
                          disabled={idx === form.actions.length - 1}
                          title="下移步骤"
                          onClick={() => moveAction(idx, 1)}
                        >
                          <ArrowDown size={13} />
                        </button>
                        {form.actions.length > 1 && (
                          <button
                            type="button"
                            className="auto-mini-btn ghost-danger"
                            title="删除步骤"
                            onClick={() => setForm({ ...form, actions: form.actions.filter((_, i) => i !== idx) })}
                          >
                            <Trash2 size={13} />
                          </button>
                        )}
                      </div>
                    </div>

                    {act.type === 'delay' && (
                      <div className="auto-delay-editor">
                        <div className="auto-delay-input-row">
                          <input
                            type="number"
                            min={1}
                            max={86400}
                            value={act.seconds ?? 60}
                            onChange={(e) => updateAction(idx, { seconds: Math.max(1, Number(e.target.value) || 1) })}
                          />
                          <span className="muted">秒（约 {fmtDelay(act.seconds ?? 60)}，等待结束后自动刷新打印机状态与抓拍图）</span>
                        </div>
                        <div className="auto-var-row">
                          {DELAY_PRESETS.map(([sec, lbl]) => (
                            <button
                              key={sec}
                              type="button"
                              className={`auto-var-chip ${Number(act.seconds) === sec ? 'active' : ''}`}
                              onClick={() => updateAction(idx, { seconds: sec })}
                            >
                              {lbl}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    {act.type === 'wechat_notify' && (
                      <>
                        <textarea
                          rows={3}
                          required
                          value={act.message || ''}
                          onChange={(e) => updateAction(idx, { message: e.target.value })}
                          placeholder="输入推送到微信的文案，可点击下方变量插入实时数据…"
                        />
                        <div className="auto-var-row">
                          {TEMPLATE_VARS.map(([tok, lbl]) => (
                            <button
                              key={tok}
                              type="button"
                              className="auto-var-chip"
                              onClick={() => appendVarToAction(idx, tok)}
                            >
                              +{lbl}
                            </button>
                          ))}
                        </div>
                        <label className="auto-checkbox-field" style={{ marginTop: 6 }}>
                          <input
                            type="checkbox"
                            checked={Boolean(act.attach_camera)}
                            onChange={(e) => updateAction(idx, { attach_camera: e.target.checked })}
                          />
                          <span>推送时自动抓拍并附带 P1S 实时摄像头照片</span>
                        </label>
                      </>
                    )}

                    {act.type === 'webhook' && (
                      <>
                        <input
                          type="url"
                          required
                          value={act.url || ''}
                          onChange={(e) => updateAction(idx, { url: e.target.value })}
                          placeholder="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=..."
                        />
                        <textarea
                          rows={2}
                          required
                          value={act.message || ''}
                          onChange={(e) => updateAction(idx, { message: e.target.value })}
                          placeholder="输入 Webhook 通知正文（自动适配企业微信群机器人 / 钉钉 / 飞书 / 通用 JSON）"
                        />
                        <div className="auto-var-row">
                          {TEMPLATE_VARS.map(([tok, lbl]) => (
                            <button
                              key={tok}
                              type="button"
                              className="auto-var-chip"
                              onClick={() => appendVarToAction(idx, tok)}
                            >
                              +{lbl}
                            </button>
                          ))}
                        </div>
                      </>
                    )}

                    {act.type === 'chamber_light' && (
                      <select
                        value={act.on ? 'on' : 'off'}
                        onChange={(e) => updateAction(idx, { on: e.target.value === 'on' })}
                      >
                        <option value="off">关闭机箱照明灯</option>
                        <option value="on">开启机箱照明灯</option>
                      </select>
                    )}

                    {act.type === 'print_speed' && (
                      <select
                        value={act.level || 2}
                        onChange={(e) => updateAction(idx, { level: Number(e.target.value) })}
                      >
                        <option value={1}>静音 (50%)</option>
                        <option value={2}>标准 (100%)</option>
                        <option value={3}>运动 (124%)</option>
                        <option value={4}>狂暴 (166%)</option>
                      </select>
                    )}

                    {act.type === 'fan_speed' && (
                      <div className="auto-form-row2">
                        <select
                          value={act.fan || 'chamber'}
                          onChange={(e) => updateAction(idx, { fan: e.target.value })}
                        >
                          <option value="part">模型冷却风扇</option>
                          <option value="aux">辅助部件风扇</option>
                          <option value="chamber">腔室排风扇</option>
                        </select>
                        <input
                          type="number"
                          min={0}
                          max={100}
                          value={act.percent ?? 0}
                          onChange={(e) => updateAction(idx, { percent: Number(e.target.value) })}
                          placeholder="0-100%"
                        />
                      </div>
                    )}

                    {act.type === 'set_bed_temp' && (
                      <div className="auto-delay-input-row">
                        <input
                          type="number"
                          min={0}
                          max={110}
                          value={act.temp ?? 0}
                          onChange={(e) => updateAction(idx, { temp: Number(e.target.value) })}
                        />
                        <span className="muted">°C（填 0 表示关闭热床加热）</span>
                      </div>
                    )}

                    {act.type === 'set_nozzle_temp' && (
                      <div className="auto-delay-input-row">
                        <input
                          type="number"
                          min={0}
                          max={300}
                          value={act.temp ?? 0}
                          onChange={(e) => updateAction(idx, { temp: Number(e.target.value) })}
                        />
                        <span className="muted">°C（填 0 表示关闭喷嘴加热）</span>
                      </div>
                    )}

                    {act.type === 'pause_print' && (
                      <p className="muted" style={{ fontSize: 12.5, margin: 0 }}>
                        向 P1S 发送暂停指令（仅暂停进行中的打印，绝不会自动启动打印）。
                      </p>
                    )}

                    {act.type === 'sd_cleanup' && (
                      <select
                        value={act.mode || 'ipcam_7d'}
                        onChange={(e) => updateAction(idx, { mode: e.target.value })}
                      >
                        <option value="ipcam_7d">清理 7 天前监控录像（/ipcam）</option>
                        <option value="timelapse_30d">清理 30 天前延时摄影（/timelapse）</option>
                        <option value="models_30d">清理 30 天前切片缓存（/cache，自动保护当前任务）</option>
                      </select>
                    )}

                    {act.type === 'sync_ams' && (
                      <p className="muted" style={{ fontSize: 12.5, margin: 0 }}>
                        将强制拉取 P1S 当前 AMS 装料与 RFID 余量并更新耗材库。
                      </p>
                    )}
                  </div>
                ))}
              </div>

              <div className="auto-modal-foot">
                <label className="auto-checkbox-field">
                  <input
                    type="checkbox"
                    checked={Boolean(form.enabled)}
                    onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
                  />
                  <span>保存后立即启用</span>
                </label>
                <div style={{ display: 'flex', gap: 10 }}>
                  <button type="button" className="button secondary" onClick={() => setModalOpen(false)}>
                    取消
                  </button>
                  <button type="submit" className="button primary" disabled={busy === 'save'}>
                    {busy === 'save' ? '保存中…' : '保存自动化'}
                  </button>
                </div>
              </div>
            </form>
          </section>
        </div>
      )}
    </div>
  );
}
