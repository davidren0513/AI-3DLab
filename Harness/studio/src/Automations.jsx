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
} from 'lucide-react';
import { requestJson } from './request-json';
import './automations.css';

const TRIGGER_OPTIONS = [
  { value: 'print_started', label: '打印开始（事件）', group: 'event' },
  { value: 'print_finished', label: '打印完成（事件）', group: 'event' },
  { value: 'print_paused', label: '打印暂停（事件）', group: 'event' },
  { value: 'print_failed', label: '打印异常 / HMS 告警（事件）', group: 'event' },
  { value: 'printing_interval', label: '打印中定时循环（周期）', group: 'schedule' },
  { value: 'daily_schedule', label: '每日定时执行（定时）', group: 'schedule' },
  { value: 'filament_low', label: '单卷耗材不足（阈值）', group: 'threshold' },
  { value: 'stock_low', label: '材质库存不足（阈值）', group: 'threshold' },
  { value: 'ams_humidity_high', label: 'AMS 湿度过高（阈值）', group: 'threshold' },
  { value: 'sdcard_usage_high', label: 'SD 卡空间占用过高（阈值）', group: 'threshold' },
];

const QUICK_TEMPLATES = [
  {
    chip: '🌙 每天 23:00 自动关灯',
    name: '每天 23:00 自动关闭机箱灯',
    description: '夜间打印机空闲时自动关灯。',
    cooldown_seconds: 3600,
    trigger: { type: 'daily_schedule', time: '23:00', only_when_idle: true, tz_offset_hours: 8 },
    actions: [{ type: 'chamber_light', on: false }],
  },
  {
    chip: '📸 打印中每 15 分钟发图',
    name: '打印中每 15 分钟发实时照片',
    description: '仅在打印进行中推送摄像头实拍图与进度。',
    cooldown_seconds: 60,
    trigger: { type: 'printing_interval', interval_seconds: 900 },
    actions: [
      {
        type: 'wechat_notify',
        attach_camera: true,
        message: '📸 进度播报：{task}\n进度 {progress}%（{layer}）｜剩余 {remaining_min} 分钟\n喷嘴 {nozzle}°C｜热床 {bed}°C',
      },
    ],
  },
  {
    chip: '✅ 完工提醒 + 自动关灯',
    name: '打印完成微信发图并关灯',
    description: '成品完成后先拍照推送微信，再关闭机箱照明灯。',
    cooldown_seconds: 60,
    trigger: { type: 'print_finished' },
    actions: [
      {
        type: 'wechat_notify',
        attach_camera: true,
        message: '✅ 成品已完工：{task}\n层数 {layer}｜即将自动关闭机箱灯（{time}）',
      },
      { type: 'chamber_light', on: false },
    ],
  },
  {
    chip: '⚠️ 打印异常 / HMS 告警',
    name: '打印失败或 HMS 故障立即告警',
    description: '检测到打印失败或新增 HMS 告警时，立即抓拍画面推送微信。',
    cooldown_seconds: 300,
    trigger: { type: 'print_failed' },
    actions: [
      {
        type: 'wechat_notify',
        attach_camera: true,
        message: '🚨 P1S 打印异常告警！\n{reason}\n当前任务：{task}（进度 {progress}%）',
      },
    ],
  },
  {
    chip: '📦 PLA 库存不足提醒',
    name: 'PLA 可用库存不足提醒',
    description: '当 PLA 可用料卷（在用 + 未拆封）少于 2 卷时提醒补货。',
    cooldown_seconds: 86400,
    trigger: { type: 'stock_low', material: 'PLA', min_spools: 2 },
    actions: [
      {
        type: 'wechat_notify',
        attach_camera: false,
        message: '📦 耗材库存预警\n{reason}\n请及时采购补充。',
      },
    ],
  },
  {
    chip: '💧 AMS 湿度过高提醒',
    name: 'AMS 内部湿度超 40% 提醒',
    description: 'AMS 湿度偏高时提醒更换干燥剂或烘料。',
    cooldown_seconds: 43200,
    trigger: { type: 'ams_humidity_high', max_humidity_percent: 40 },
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
    case 'wechat_notify':
      return act.attach_camera ? '微信带图推送' : '微信文本提醒';
    case 'chamber_light':
      return act.on ? '开启机箱灯' : '关闭机箱灯';
    case 'print_speed':
      return `速度 → ${SPEED_NAMES[act.level] || act.level}`;
    case 'fan_speed':
      return `${FAN_NAMES[act.fan] || act.fan} → ${act.percent}%`;
    case 'sync_ams':
      return '同步 AMS 耗材';
    default:
      return act.type;
  }
}

function defaultTrigger(type) {
  switch (type) {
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
    case 'chamber_light':
      return { type, on: false };
    case 'print_speed':
      return { type, level: 1 };
    case 'fan_speed':
      return { type, fan: 'chamber', percent: 0 };
    case 'sync_ams':
      return { type };
    default:
      return {
        type: 'wechat_notify',
        attach_camera: true,
        message: '📢 BambuLab 自动化提醒：{reason}\n任务：{task}｜进度 {progress}%（{time}）',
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
        actions: template.actions.map((a) => ({ ...a })),
      });
    } else {
      setForm({
        name: '',
        description: '',
        enabled: true,
        cooldown_seconds: 300,
        trigger: defaultTrigger('daily_schedule'),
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
  const summary = data?.summary || { total: 0, enabled: 0, runs_24h: 0 };
  const sdBytes = data?.runtime?.last_sd_total_bytes;

  return (
    <div className="auto-page">
      <header className="page-heading">
        <div>
          <span className="eyebrow">SMART AUTOMATION ENGINE</span>
          <h1>自动化中心</h1>
          <p>
            基于 P1S 实时状态、定时器与耗材/SD 卡阈值自动联动设备与微信图文推送；支持手动编排，也可以在「配置与队伍」直接一句话让 AI 帮你创建。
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

                  <div className="auto-actions-chips">
                    {(rule.actions || []).map((act, idx) => (
                      <span key={idx} className="auto-action-chip">
                        {act.type === 'wechat_notify' ? (
                          act.attach_camera ? <Camera size={13} /> : <Bell size={13} />
                        ) : act.type === 'chamber_light' ? (
                          <Lightbulb size={13} />
                        ) : act.type === 'print_speed' ? (
                          <Gauge size={13} />
                        ) : act.type === 'fan_speed' ? (
                          <Wind size={13} />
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

              {/* Actions Builder */}
              <div className="auto-section-box">
                <div className="auto-section-head">
                  <h3>2. 按顺序执行以下动作</h3>
                  <button
                    type="button"
                    className="auto-mini-btn"
                    disabled={form.actions.length >= 8}
                    onClick={() => setForm({ ...form, actions: [...form.actions, defaultAction('chamber_light')] })}
                  >
                    <Plus size={13} /> 添加动作
                  </button>
                </div>

                {form.actions.map((act, idx) => (
                  <div className="auto-action-editor" key={idx}>
                    <div className="auto-action-editor-top">
                      <select value={act.type} onChange={(e) => changeActionType(idx, e.target.value)}>
                        <option value="wechat_notify">微信推送提醒（AstrBot）</option>
                        <option value="chamber_light">开关机箱照明灯</option>
                        <option value="print_speed">切换打印速度档位</option>
                        <option value="fan_speed">调节打印机风扇</option>
                        <option value="sync_ams">同步 AMS 耗材库</option>
                      </select>
                      {form.actions.length > 1 && (
                        <button
                          type="button"
                          className="auto-mini-btn ghost-danger"
                          onClick={() => setForm({ ...form, actions: form.actions.filter((_, i) => i !== idx) })}
                        >
                          <Trash2 size={13} />
                        </button>
                      )}
                    </div>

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
