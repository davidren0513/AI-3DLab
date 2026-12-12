import React, { useEffect, useState } from 'react';
import {
  Lightbulb,
  Gauge,
  Wind,
  Pause,
  Play,
  Square,
  Wifi,
  HardDrive,
  ShieldCheck,
  AlertTriangle,
  Thermometer,
  CheckCircle2,
  AlertCircle,
} from 'lucide-react';
import { requestJson } from './request-json';

const SPEED_LEVELS = [
  { level: 1, label: '静音', pct: '50%', mag: 50 },
  { level: 2, label: '标准', pct: '100%', mag: 100 },
  { level: 3, label: '运动', pct: '124%', mag: 124 },
  { level: 4, label: '狂暴', pct: '166%', mag: 166 },
];

const FAN_CHANNELS = [
  { key: 'part', telemetryKey: 'part_cooling', label: '模型冷却风扇' },
  { key: 'aux', telemetryKey: 'aux', label: '辅助部件风扇' },
  { key: 'chamber', telemetryKey: 'chamber', label: '腔室排风扇' },
];

let _dcCsrfToken = '';

async function postControl(path, body) {
  const sendWith = (token) =>
    requestJson(path, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-PrintLab-CSRF': token,
      },
      body: JSON.stringify(body),
    });
  if (!_dcCsrfToken) {
    const session = await requestJson('/api/prepared/session');
    _dcCsrfToken = session.csrf_token || '';
  }
  try {
    return await sendWith(_dcCsrfToken);
  } catch (err) {
    if (String(err?.message || '').includes('403') || String(err?.message || '').includes('CSRF')) {
      const session = await requestJson('/api/prepared/session');
      _dcCsrfToken = session.csrf_token || '';
      return sendWith(_dcCsrfToken);
    }
    throw err;
  }
}

export default function DeviceControls({ device, onRefresh }) {
  const [busyTag, setBusyTag] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [confirmStop, setConfirmStop] = useState(false);
  // Instant 0ms optimistic state overlay so clicked buttons switch immediately without waiting for MQTT poll
  const [opt, setOpt] = useState({});

  // Clear matching optimistic overrides once fresher telemetry arrives from server
  const updatedAt = device?.updated_at;
  useEffect(() => {
    setOpt({});
  }, [updatedAt]);

  if (device?.connection_mode !== 'direct_lan') return null;

  const online = device?.state === 'online';
  const pr = device?.printer || {};
  const gstate = String(opt.gcode_state ?? pr.gcode_state ?? '').toUpperCase();
  const isActiveJob = ['RUNNING', 'PAUSE', 'PREPARE'].includes(gstate);
  const isPaused = gstate === 'PAUSE';
  const lightOn = (opt.chamber_light ?? pr.chamber_light) === 'on';
  const speedLevel = opt.speed_level ?? pr.speed_level;
  const speedMag = opt.speed_magnitude ?? pr.speed_magnitude;
  const fans = { ...(pr.fans || {}), ...(opt.fans || {}) };
  const hmsCount = Array.isArray(pr.hms_errors) ? pr.hms_errors.length : 0;

  async function runCmd(tag, path, body, okMsg, optimisticPatch = null) {
    if (!online || busyTag === tag) return;
    const prevOpt = opt;
    if (optimisticPatch) {
      setOpt((cur) => ({
        ...cur,
        ...optimisticPatch,
        fans: optimisticPatch.fans ? { ...(cur.fans || {}), ...optimisticPatch.fans } : cur.fans,
      }));
    }
    setBusyTag(tag);
    setError('');
    setNotice('');
    try {
      await postControl(path, body);
      setNotice(okMsg);
      setConfirmStop(false);
      // Sync overview smoothly in background (backend already patched warm cache in-place on ACK)
      setTimeout(() => onRefresh?.(), 250);
    } catch (e) {
      setOpt(prevOpt);
      setError(e.message);
    } finally {
      setBusyTag('');
    }
  }

  return (
    <section className="dc-panel" aria-label="P1S 实时状态与快捷控制">
      <div className="dc-head">
        <div>
          <span className="eyebrow">DIRECT LAN TELEMETRY &amp; CONTROLS</span>
          <h2>设备快捷控制</h2>
        </div>
        <div className="dc-telemetry-chips">
          {pr.temperatures?.chamber != null && (
            <span className="dc-chip">
              <Thermometer size={14} /> 腔温 {pr.temperatures.chamber} °C
            </span>
          )}
          {pr.layer_num != null && pr.total_layers != null && pr.total_layers > 0 && (
            <span className="dc-chip">
              层数 {pr.layer_num} / {pr.total_layers}
            </span>
          )}
          {pr.wifi_signal && (
            <span className="dc-chip">
              <Wifi size={14} /> {pr.wifi_signal}
            </span>
          )}
          {pr.sdcard != null && (
            <span className="dc-chip">
              <HardDrive size={14} /> SD 卡 {pr.sdcard ? '已就绪' : '未插入'}
            </span>
          )}
          <span className={`dc-chip ${hmsCount > 0 ? 'warn' : 'ok'}`}>
            {hmsCount > 0 ? <AlertTriangle size={14} /> : <ShieldCheck size={14} />}
            {hmsCount > 0 ? `HMS 告警 ${hmsCount} 条` : 'HMS 健康正常'}
          </span>
        </div>
      </div>

      {notice && (
        <div className="dc-banner ok" role="status">
          <CheckCircle2 size={16} />
          <span>{notice}</span>
        </div>
      )}
      {error && (
        <div className="dc-banner err" role="alert">
          <AlertCircle size={16} />
          <span>{error}</span>
        </div>
      )}

      <div className="dc-grid">
        {/* Lighting + Active Print Control */}
        <div className="dc-card">
          <div className="dc-card-title">
            <Lightbulb size={16} />
            <strong>机箱照明与任务控制</strong>
          </div>
          <div className="dc-row">
            <span className="dc-label">机箱照明灯</span>
            <button
              type="button"
              className={`button ${lightOn ? 'primary' : 'secondary'} dc-compact-btn`}
              disabled={!online || busyTag === 'light'}
              onClick={() => {
                const nextOn = !lightOn;
                runCmd(
                  'light',
                  '/api/device/lan/control/light',
                  { on: nextOn },
                  nextOn ? '已开启机箱照明灯' : '已关闭机箱照明灯',
                  { chamber_light: nextOn ? 'on' : 'off' },
                );
              }}
            >
              <Lightbulb size={15} />
              {lightOn ? '已开启 · 点击关闭' : '已关闭 · 点击开启'}
            </button>
          </div>

          <div className="dc-divider" />

          <div className="dc-job-box">
            <div className="dc-job-meta">
              <span className="dc-label">{isActiveJob ? '当前运行任务' : '最近任务'}</span>
              <strong title={pr.current_print || ''}>{pr.current_print || '暂无记录'}</strong>
            </div>
            {isActiveJob ? (
              <div className="dc-job-actions">
                {isPaused ? (
                  <button
                    type="button"
                    className="button primary dc-compact-btn"
                    disabled={!online || busyTag === 'resume'}
                    onClick={() =>
                      runCmd('resume', '/api/device/lan/control/job', { action: 'resume' }, '已发送继续打印指令', {
                        gcode_state: 'RUNNING',
                      })
                    }
                  >
                    <Play size={15} />
                    {busyTag === 'resume' ? '继续中…' : '继续打印'}
                  </button>
                ) : (
                  <button
                    type="button"
                    className="button secondary dc-compact-btn"
                    disabled={!online || busyTag === 'pause'}
                    onClick={() =>
                      runCmd('pause', '/api/device/lan/control/job', { action: 'pause' }, '已发送暂停打印指令', {
                        gcode_state: 'PAUSE',
                      })
                    }
                  >
                    <Pause size={15} />
                    {busyTag === 'pause' ? '暂停中…' : '暂停打印'}
                  </button>
                )}
                {confirmStop ? (
                  <button
                    type="button"
                    className="button danger dc-compact-btn"
                    disabled={!online || busyTag === 'stop'}
                    onClick={() =>
                      runCmd('stop', '/api/device/lan/control/job', { action: 'stop' }, '已发送停止打印指令', {
                        gcode_state: 'FAILED',
                      })
                    }
                  >
                    <Square size={14} />
                    {busyTag === 'stop' ? '停止中…' : '确认终止'}
                  </button>
                ) : (
                  <button
                    type="button"
                    className="button secondary dc-compact-btn"
                    disabled={!online || !!busyTag}
                    onClick={() => setConfirmStop(true)}
                  >
                    <Square size={14} />
                    停止打印
                  </button>
                )}
              </div>
            ) : (
              <span className="dc-idle-hint">设备当前空闲，任务控制仅在打印过程中启用。</span>
            )}
          </div>
        </div>

        {/* Speed Profile */}
        <div className="dc-card">
          <div className="dc-card-title">
            <Gauge size={16} />
            <strong>打印速度档位</strong>
            {speedMag != null && <span className="dc-mini-badge">当前 {speedMag}%</span>}
          </div>
          <div className="dc-speed-grid">
            {SPEED_LEVELS.map(({ level, label, pct, mag }) => (
              <button
                key={level}
                type="button"
                className={`dc-speed-btn ${speedLevel === level ? 'active' : ''}`}
                disabled={!online || busyTag === 'speed'}
                onClick={() =>
                  runCmd('speed', '/api/device/lan/control/speed', { level }, `已切换为「${label} ${pct}」档位`, {
                    speed_level: level,
                    speed_magnitude: mag,
                  })
                }
              >
                <strong>{label}</strong>
                <span>{pct}</span>
              </button>
            ))}
          </div>
          <p className="dc-note">夜间打印可切「静音」降噪；高速度档位建议配合足够熔融温度使用。</p>
        </div>

        {/* Three-Channel Fan Control */}
        <div className="dc-card">
          <div className="dc-card-title">
            <Wind size={16} />
            <strong>三路风扇调节</strong>
          </div>
          <div className="dc-fans-list">
            {FAN_CHANNELS.map(({ key, telemetryKey, label }) => {
              const cur = fans[telemetryKey];
              return (
                <div className="dc-fan-row" key={key}>
                  <div className="dc-fan-label">
                    <span>{label}</span>
                    <strong>{cur != null ? `${cur}%` : '—'}</strong>
                  </div>
                  <div className="dc-fan-presets">
                    {[0, 50, 100].map((pct) => (
                      <button
                        key={pct}
                        type="button"
                        className={`dc-fan-chip ${cur != null && Math.abs(cur - pct) <= 6 ? 'active' : ''}`}
                        disabled={!online || busyTag === `fan:${key}`}
                        onClick={() =>
                          runCmd(
                            `fan:${key}`,
                            '/api/device/lan/control/fan',
                            { fan: key, percent: pct },
                            `已将${label}设为 ${pct}%`,
                            { fans: { [telemetryKey]: pct } },
                          )
                        }
                      >
                        {pct === 0 ? '关' : `${pct}%`}
                      </button>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </section>
  );
}
