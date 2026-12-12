import React, { useEffect, useState } from 'react';
import {
  ShieldAlert,
  ShieldCheck,
  ScanEye,
  Settings2,
  Send,
  CheckCircle2,
  AlertCircle,
  X,
  LoaderCircle,
  PauseCircle,
  RefreshCw,
} from 'lucide-react';
import { requestJson } from './request-json';

async function callGuardApi(url, method, body) {
  const session = await requestJson('/api/prepared/session');
  return requestJson(url, {
    method,
    headers: {
      'Content-Type': 'application/json',
      'X-PrintLab-CSRF': session.csrf_token,
    },
    body: body ? JSON.stringify(body) : undefined,
  });
}

function fmtTime(iso) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(+d)) return iso;
  return d.toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit' });
}

const VERDICT_META = {
  normal: { label: '画面正常', cls: 'ok' },
  suspect: { label: '疑似异常', cls: 'warn' },
  failure: { label: '确认翻车', cls: 'err' },
};

export default function PrintGuard({ device }) {
  const isLan = device?.connection_mode === 'direct_lan';
  const isOnline = device?.state === 'online';

  const [state, setState] = useState(null);
  const [modalOpen, setModalOpen] = useState(false);
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  // Editable config fields
  const [enabled, setEnabled] = useState(false);
  const [visionModel, setVisionModel] = useState('gpt-4.1-mini');
  const [availableModels, setAvailableModels] = useState([]);
  const [customModelMode, setCustomModelMode] = useState(false);
  const [intervalSec, setIntervalSec] = useState(180);
  const [threshold, setThreshold] = useState(2);
  const [minConf, setMinConf] = useState(0.7);
  const [cooldown, setCooldown] = useState(600);
  const [autoPause, setAutoPause] = useState(false);
  const [astrEnabled, setAstrEnabled] = useState(true);
  const [astrUrl, setAstrUrl] = useState('http://192.168.10.1:6185');
  const [astrKey, setAstrKey] = useState('');
  const [astrUmo, setAstrUmo] = useState('');
  const [astrImage, setAstrImage] = useState(true);

  const hydrateForm = (cfg) => {
    if (!cfg) return;
    setEnabled(Boolean(cfg.enabled));
    setVisionModel(cfg.vision_model || 'gpt-4.1-mini');
    setIntervalSec(Number(cfg.interval_seconds || 180));
    setThreshold(Number(cfg.consecutive_threshold || 2));
    setMinConf(Number(cfg.min_confidence ?? 0.7));
    setCooldown(Number(cfg.alert_cooldown_seconds || 600));
    setAutoPause(Boolean(cfg.auto_pause_p1s));
    setAstrEnabled(Boolean(cfg.astrbot_enabled));
    setAstrUrl(cfg.astrbot_url || 'http://192.168.10.1:6185');
    setAstrKey('');
    setAstrUmo(cfg.astrbot_umo || '');
    setAstrImage(cfg.astrbot_attach_image !== false);
  };

  const loadGuard = () => {
    requestJson('/api/device/lan/guard')
      .then((res) => {
        setState(res);
      })
      .catch(() => {});
  };

  useEffect(() => {
    if (!isLan) return;
    loadGuard();
    const onRef = () => loadGuard();
    window.addEventListener('printlab:refresh', onRef);
    return () => window.removeEventListener('printlab:refresh', onRef);
  }, [isLan]);

  const fetchModels = async (silent = false) => {
    if (!silent) {
      setBusy('models');
      setError('');
    }
    try {
      const res = await requestJson('/api/ai/models');
      const list = Array.isArray(res?.models) ? res.models : [];
      setAvailableModels(list);
      if (!silent) {
        setNotice(`已从 OpenAI 接口刷新 ${list.length} 个可用模型。`);
      }
    } catch (err) {
      if (!silent) setError(err.message);
    } finally {
      if (!silent) setBusy('');
    }
  };

  const openModal = () => {
    hydrateForm(state?.config);
    setError('');
    setNotice('');
    setCustomModelMode(false);
    setModalOpen(true);
    if (availableModels.length === 0) {
      fetchModels(true);
    }
  };

  async function handleSaveConfig(e) {
    e.preventDefault();
    if (busy) return;
    setBusy('save');
    setError('');
    setNotice('');
    try {
      const payload = {
        enabled,
        vision_model: visionModel.trim() || 'gpt-4.1-mini',
        interval_seconds: Number(intervalSec),
        consecutive_threshold: Number(threshold),
        min_confidence: Number(minConf),
        alert_cooldown_seconds: Number(cooldown),
        auto_pause_p1s: autoPause,
        astrbot_enabled: astrEnabled,
        astrbot_url: astrUrl.trim(),
        astrbot_umo: astrUmo.trim(),
        astrbot_attach_image: astrImage,
      };
      if (astrKey.trim()) {
        payload.astrbot_api_key = astrKey.trim();
      }
      const res = await callGuardApi('/api/device/lan/guard/config', 'PUT', payload);
      setState(res);
      setAstrKey('');
      setNotice('AI 翻车守护与 AstrBot 推送配置已保存。');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleCheckNow() {
    if (busy) return;
    setBusy('check');
    setError('');
    setNotice('');
    try {
      const res = await callGuardApi('/api/device/lan/guard/check-now', 'POST', {});
      setState(res.status);
      const c = res.check;
      setNotice(
        `检测完成：${c.summary}（${c.defect_label} · 置信度 ${Math.round((c.confidence || 0) * 100)}%，模型 ${c.vision_model}）`,
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleTestAstrbot() {
    if (busy) return;
    setBusy('test-astrbot');
    setError('');
    setNotice('');
    try {
      const res = await callGuardApi('/api/device/lan/guard/test-astrbot', 'POST', {});
      setNotice(
        `测试消息已通过 AstrBot 发出（${res.attached_image ? '已附带 P1S 实时截图' : '纯文本'}${res.image_note ? `；${res.image_note}` : ''}）。请检查你的聊天窗口。`,
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  if (!isLan) return null;

  const cfg = state?.config || {};
  const latest = state?.latest || null;
  const history = state?.history || [];
  const latestMeta = latest ? VERDICT_META[latest.verdict] || VERDICT_META.normal : null;

  return (
    <section className="pguard-card" aria-label="AI 打印翻车炒面守护">
      <div className="dcam-head">
        <div className="dcam-title">
          {cfg.enabled ? <ShieldCheck size={19} /> : <ShieldAlert size={19} />}
          <div>
            <h2>AI 翻车炒面守护（OpenAI Vision + AstrBot）</h2>
            <p>
              当前巡检模型：<strong>{cfg.vision_model || 'gpt-4.1-mini'}</strong>（复用 AI 设计台同一 API Key）· 仅在打印中自动巡检，待机零消耗。
            </p>
          </div>
          <span className={`dcam-pill ${cfg.enabled ? 'live' : ''}`}>
            <span className="dcam-dot" />
            {cfg.enabled ? `守护已开启 · 每 ${cfg.interval_seconds} 秒` : '自动巡检未开启'}
          </span>
        </div>

        <div className="dcam-actions">
          <button
            type="button"
            className="button primary"
            disabled={!isOnline || Boolean(busy)}
            onClick={handleCheckNow}
          >
            {busy === 'check' ? <LoaderCircle size={15} className="spin" /> : <ScanEye size={15} />}
            {busy === 'check' ? '正在分析画面…' : '立即检测当前画面'}
          </button>
          <button type="button" className="button secondary" onClick={openModal}>
            <Settings2 size={15} />
            巡检与 AstrBot 配置
          </button>
        </div>
      </div>

      {notice && !modalOpen && (
        <div className="lan-banner success" role="status">
          <CheckCircle2 size={16} />
          <span>{notice}</span>
        </div>
      )}
      {error && !modalOpen && (
        <div className="lan-banner error" role="alert">
          <AlertCircle size={16} />
          <span>{error}</span>
        </div>
      )}

      {latest ? (
        <div className={`pguard-latest ${latestMeta.cls}`}>
          {latest.evidence_url && (
            <a href={latest.evidence_url} target="_blank" rel="noreferrer" className="pguard-thumb">
              <img src={latest.evidence_url} alt="最近一次 AI 巡检画面" />
            </a>
          )}
          <div className="pguard-latest-body">
            <div className="pguard-latest-top">
              <span className={`pguard-verdict ${latestMeta.cls}`}>{latestMeta.label}</span>
              <strong>{latest.summary}</strong>
              <span className="pguard-meta">
                {latest.defect_label} · 置信度 {Math.round((latest.confidence || 0) * 100)}% · {fmtTime(latest.at)}
              </span>
            </div>
            <p>{latest.detail}</p>
            <div className="pguard-badges">
              <span>检测方式：{latest.manual ? '手动即检' : '打印中自动巡检'}</span>
              <span>机器状态：{latest.printer_state}</span>
              {latest.alert?.sent && <span className="ok">已推送 AstrBot{latest.alert.attached_image ? '（含现场图）' : ''}</span>}
              {latest.paused?.paused && (
                <span className="warn">
                  <PauseCircle size={13} style={{ verticalAlign: '-2px', marginRight: 3 }} />
                  已自动暂停 P1S
                </span>
              )}
            </div>
          </div>
        </div>
      ) : (
        <div className="pguard-empty">
          还没有 AI 巡检记录。点击右上角「立即检测当前画面」可直接用你的 OpenAI Vision 模型实测一次，或在「巡检与 AstrBot 配置」中开启自动守护。
        </div>
      )}

      {history.length > 1 && (
        <div className="pguard-history">
          {history.slice(1, 6).map((row, idx) => {
            const vm = VERDICT_META[row.verdict] || VERDICT_META.normal;
            return (
              <div className="pguard-row" key={`${row.at}-${idx}`}>
                <span className={`pguard-verdict ${vm.cls}`}>{vm.label}</span>
                <strong>{row.summary}</strong>
                <span>
                  {Math.round((row.confidence || 0) * 100)}% · {fmtTime(row.at)}
                </span>
                {row.evidence_url && (
                  <a href={row.evidence_url} target="_blank" rel="noreferrer" className="text-link">
                    查看截图
                  </a>
                )}
              </div>
            );
          })}
        </div>
      )}

      {modalOpen && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && !busy && setModalOpen(false)}>
          <section className="modal modal-wide pguard-modal" role="dialog" aria-modal="true" aria-label="AI 翻车守护与 AstrBot 推送配置">
            <div className="modal-heading">
              <h2>AI 翻车守护 &amp; AstrBot 推送配置</h2>
              <button type="button" className="icon-button" aria-label="关闭" onClick={() => setModalOpen(false)}>
                <X size={20} />
              </button>
            </div>

            {notice && (
              <div className="lan-banner success" role="status" style={{ marginBottom: 10 }}>
                <CheckCircle2 size={16} />
                <span>{notice}</span>
              </div>
            )}
            {error && (
              <div className="lan-banner error" role="alert" style={{ marginBottom: 10 }}>
                <AlertCircle size={16} />
                <span>{error}</span>
              </div>
            )}

            <form className="pguard-form" onSubmit={handleSaveConfig}>
              <div className="pguard-section">
                <h3>1. OpenAI Vision 定时巡检</h3>
                <label className="pguard-check">
                  <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
                  <span>开启自动巡检守护（仅在 P1S 状态为 RUNNING 打印中时抓拍分析，待机零消耗）</span>
                </label>

                <div className="pguard-model-row">
                  <label className="field" style={{ flex: 1 }}>
                    巡检视觉模型（复用 AI 设计台同一 API Key，推荐 gpt-4.1-mini）
                    {!customModelMode && availableModels.length > 0 ? (
                      <select value={visionModel} onChange={(e) => setVisionModel(e.target.value)}>
                        {!availableModels.includes(visionModel) && visionModel && (
                          <option value={visionModel}>{visionModel}（当前已选）</option>
                        )}
                        {!availableModels.includes('gpt-4.1-mini') && visionModel !== 'gpt-4.1-mini' && (
                          <option value="gpt-4.1-mini">gpt-4.1-mini（推荐）</option>
                        )}
                        {availableModels.map((m) => (
                          <option key={m} value={m}>
                            {m}
                          </option>
                        ))}
                      </select>
                    ) : (
                      <input
                        value={visionModel}
                        onChange={(e) => setVisionModel(e.target.value)}
                        placeholder="gpt-4.1-mini"
                      />
                    )}
                  </label>
                  <div className="pguard-model-btns">
                    <button
                      type="button"
                      className="button secondary"
                      disabled={Boolean(busy)}
                      onClick={() => fetchModels(false)}
                    >
                      <RefreshCw size={14} className={busy === 'models' ? 'spin' : ''} />
                      {busy === 'models' ? '刷新中…' : `刷新模型${availableModels.length ? `（${availableModels.length}）` : ''}`}
                    </button>
                    {availableModels.length > 0 && (
                      <button
                        type="button"
                        className="button secondary"
                        onClick={() => setCustomModelMode((v) => !v)}
                      >
                        {customModelMode ? '下拉选择' : '手动输入'}
                      </button>
                    )}
                  </div>
                </div>

                <div className="pguard-grid">
                  <label className="field">
                    巡检间隔（秒）
                    <input type="number" min={30} max={3600} value={intervalSec} onChange={(e) => setIntervalSec(e.target.value)} />
                  </label>
                  <label className="field">
                    连续确认次数（防误报）
                    <input type="number" min={1} max={5} value={threshold} onChange={(e) => setThreshold(e.target.value)} />
                  </label>
                  <label className="field">
                    翻车置信度阈值（0.4~0.98）
                    <input type="number" min={0.4} max={0.98} step={0.05} value={minConf} onChange={(e) => setMinConf(e.target.value)} />
                  </label>
                  <label className="field">
                    告警冷却时间（秒）
                    <input type="number" min={60} max={7200} value={cooldown} onChange={(e) => setCooldown(e.target.value)} />
                  </label>
                </div>

                <label className="pguard-check warn-box">
                  <input type="checkbox" checked={autoPause} onChange={(e) => setAutoPause(e.target.checked)} />
                  <span>
                    <strong>连续确认翻车时自动暂停 P1S 打印</strong>（仅发送 MQTT 暂停指令，绝不自动恢复或重启）
                  </span>
                </label>
              </div>

              <div className="pguard-section">
                <h3>2. AstrBot 主动推送告警</h3>
                <label className="pguard-check">
                  <input type="checkbox" checked={astrEnabled} onChange={(e) => setAstrEnabled(e.target.checked)} />
                  <span>确认翻车时通过 AstrBot OpenAPI 推送告警到手机 / 群聊</span>
                </label>

                <div className="pguard-grid">
                  <label className="field">
                    AstrBot 服务地址（已预填软路由本机）
                    <input
                      value={astrUrl}
                      onChange={(e) => setAstrUrl(e.target.value)}
                      placeholder="http://192.168.10.1:6185"
                    />
                  </label>
                  <label className="field">
                    AstrBot OpenAPI Key {cfg.astrbot_api_key_configured ? `（已保存 ${cfg.astrbot_api_key_masked}）` : ''}
                    <input
                      type="password"
                      value={astrKey}
                      onChange={(e) => setAstrKey(e.target.value)}
                      placeholder={cfg.astrbot_api_key_configured ? '留空保持已保存的 Key' : 'abk_...（在 AstrBot 设置 → OpenAPI 创建，勾选 im 与 file 权限）'}
                    />
                  </label>
                </div>

                <label className="field">
                  目标会话 UMO（unified_msg_origin）
                  <input
                    value={astrUmo}
                    onChange={(e) => setAstrUmo(e.target.value)}
                    placeholder="例如：aiocqhttp:GroupMessage:123456789 或从 AstrBot 日志/会话列表复制"
                  />
                </label>

                <label className="pguard-check">
                  <input type="checkbox" checked={astrImage} onChange={(e) => setAstrImage(e.target.checked)} />
                  <span>推送告警时附带 P1S 现场截图（需 API Key 勾选 file 权限；未勾选时自动降级为纯文本）</span>
                </label>
              </div>

              <div className="dcam-actions" style={{ justifyContent: 'flex-end', marginTop: 6 }}>
                <button
                  type="button"
                  className="button secondary"
                  disabled={Boolean(busy)}
                  onClick={handleTestAstrbot}
                >
                  <Send size={15} />
                  {busy === 'test-astrbot' ? '发送测试中…' : '发一条测试推送到 AstrBot'}
                </button>
                <button type="submit" className="button primary" disabled={Boolean(busy)}>
                  {busy === 'save' ? '保存中…' : '保存配置'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
    </section>
  );
}
