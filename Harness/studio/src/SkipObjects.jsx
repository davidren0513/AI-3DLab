import React, { useEffect, useState } from 'react';
import {
  Scissors,
  RefreshCw,
  AlertTriangle,
  CheckCircle2,
  Ban,
  CheckSquare,
  Square,
  ShieldAlert,
  X,
} from 'lucide-react';
import { requestJson } from './request-json';
import './skip-objects.css';

let _skipCsrf = '';

async function postSkipObjects(objectIds) {
  const send = (tok) =>
    requestJson('/api/device/lan/skip-objects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-PrintLab-CSRF': tok },
      body: JSON.stringify({ object_ids: objectIds, confirmed: true }),
    });
  if (!_skipCsrf) {
    const s = await requestJson('/api/prepared/session');
    _skipCsrf = s.csrf_token || '';
  }
  try {
    return await send(_skipCsrf);
  } catch (err) {
    if (String(err?.message || '').includes('403')) {
      const s = await requestJson('/api/prepared/session');
      _skipCsrf = s.csrf_token || '';
      return send(_skipCsrf);
    }
    throw err;
  }
}

export default function SkipObjects({ device, onRefresh }) {
  const [info, setInfo] = useState(null);
  const [loading, setLoading] = useState(false);
  const [selectedIds, setSelectedIds] = useState(() => new Set());
  const [manualInput, setManualInput] = useState('');
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [sending, setSending] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  const isLan = device?.connection_mode === 'direct_lan';
  const gcodeState = String(device?.printer?.gcode_state || '').toUpperCase();
  const isPrinting = device?.state === 'online' && ['RUNNING', 'PAUSE', 'PREPARE'].includes(gcodeState);

  async function load(force = false) {
    if (!isLan) return;
    setLoading(true);
    try {
      const res = await requestJson(force ? '/api/device/lan/skip-objects?force=1' : '/api/device/lan/skip-objects');
      setInfo(res);
      setError('');
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load(false);
  }, [isLan, gcodeState, device?.printer?.current_print]);

  if (!isLan) return null;

  const objects = info?.objects || [];
  const skippedIds = info?.skipped_ids || [];
  const canSkip = Boolean(info?.can_skip ?? isPrinting);

  function toggleObject(id, alreadySkipped) {
    if (alreadySkipped || !canSkip) return;
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function parseTargetIds() {
    const ids = new Set(selectedIds);
    if (manualInput.trim()) {
      for (const tok of manualInput.split(/[\s,，;；]+/)) {
        const n = Number(tok.trim());
        if (Number.isInteger(n) && n > 0) ids.add(n);
      }
    }
    return [...ids].sort((a, b) => a - b);
  }

  const pendingIds = parseTargetIds();
  const pendingNames = pendingIds.map((id) => {
    const found = objects.find((o) => o.id === id);
    return found ? `${found.name} (#${id})` : `零件 #${id}`;
  });

  async function executeSkip() {
    if (!pendingIds.length || sending) return;
    setSending(true);
    setError('');
    setNotice('');
    try {
      const res = await postSkipObjects(pendingIds);
      setConfirmOpen(false);
      setSelectedIds(new Set());
      setManualInput('');
      setNotice(
        `已向 P1S 下发跳过指令：新增跳过 ${res.newly_skipped_ids.map((x) => `#${x}`).join('、')}（当前累计已跳过：${res.skipped_ids.map((x) => `#${x}`).join('、')}）。`
      );
      await load(true);
      if (typeof onRefresh === 'function') onRefresh();
    } catch (err) {
      setError(err.message);
      setConfirmOpen(false);
    } finally {
      setSending(false);
    }
  }

  return (
    <section className="skip-card" aria-label="打印中跳过零件">
      <div className="skip-head">
        <div className="skip-title">
          <Scissors size={19} />
          <div>
            <strong>
              打印中「跳过零件」
              <span className={`skip-pill ${canSkip ? 'active' : 'idle'}`}>
                {canSkip ? `打印中 · ${info?.gcode_state || gcodeState}` : '空闲待命'}
              </span>
            </strong>
            <span>
              {info?.active_job_name
                ? `当前任务：${info.active_job_name}${info?.progress != null ? ` · ${info.progress}%` : ''}`
                : '多件同盘打印时，若单个零件翘边或炒面，可跳过该零件保全其余模型。'}
            </span>
          </div>
        </div>
        <button type="button" className="button secondary skip-refresh" disabled={loading} onClick={() => load(true)}>
          <RefreshCw size={14} className={loading ? 'spin' : ''} />
          刷新盘面
        </button>
      </div>

      {notice && (
        <div className="skip-banner ok" role="status">
          <CheckCircle2 size={16} />
          <span>{notice}</span>
        </div>
      )}
      {error && (
        <div className="skip-banner err" role="alert">
          <AlertTriangle size={16} />
          <span>{error}</span>
        </div>
      )}

      {!canSkip ? (
        <div className="skip-idle-box">
          <ShieldAlert size={18} />
          <div>
            <p>{info?.message || '当前打印机未在执行打印任务。多件打印开始后，这里会自动加载热床俯视图与可点击零件清单。'}</p>
            <small>基于 Bambu LAN MQTT `skip_objects` 协议（已开启开发者模式生效），绝不自动触发打印。</small>
          </div>
        </div>
      ) : (
        <div className="skip-active-grid">
          {info?.plate_preview_url && (
            <div className="skip-plate-stage">
              <div className="skip-plate-canvas">
                <img src={info.plate_preview_url} alt="当前打印盘俯视图" />
                {objects.map((obj) => {
                  if (!obj.bbox_pct) return null;
                  const isSelected = selectedIds.has(obj.id);
                  return (
                    <button
                      key={obj.id}
                      type="button"
                      className={`skip-bbox ${obj.skipped ? 'is-skipped' : isSelected ? 'is-selected' : ''}`}
                      style={{
                        left: `${obj.bbox_pct.left}%`,
                        top: `${obj.bbox_pct.top}%`,
                        width: `${obj.bbox_pct.width}%`,
                        height: `${obj.bbox_pct.height}%`,
                      }}
                      title={`${obj.name} (#${obj.id})${obj.skipped ? ' · 已跳过' : ' · 点击勾选跳过'}`}
                      disabled={obj.skipped}
                      onClick={() => toggleObject(obj.id, obj.skipped)}
                    >
                      <span>#{obj.id}</span>
                    </button>
                  );
                })}
              </div>
              <small>点击俯视图框选或右侧列表选择故障零件</small>
            </div>
          )}

          <div className="skip-panel">
            <p className="skip-desc">{info?.message}</p>

            {objects.length > 0 && (
              <div className="skip-list">
                {objects.map((obj) => {
                  const checked = selectedIds.has(obj.id);
                  return (
                    <button
                      key={obj.id}
                      type="button"
                      className={`skip-obj-row ${obj.skipped ? 'skipped' : checked ? 'selected' : ''}`}
                      disabled={obj.skipped}
                      onClick={() => toggleObject(obj.id, obj.skipped)}
                    >
                      <span className="skip-obj-check">
                        {obj.skipped ? <Ban size={16} /> : checked ? <CheckSquare size={16} /> : <Square size={16} />}
                      </span>
                      <div className="skip-obj-meta">
                        <strong>{obj.name}</strong>
                        <span>identify_id: {obj.id}</span>
                      </div>
                      <span className="skip-obj-tag">
                        {obj.skipped ? '已跳过' : checked ? '待跳过' : '正常打印'}
                      </span>
                    </button>
                  );
                })}
              </div>
            )}

            <div className="skip-manual-row">
              <input
                type="text"
                value={manualInput}
                onChange={(e) => setManualInput(e.target.value)}
                placeholder="手动输入切片 identify_id（逗号分隔，如 2, 5）"
                aria-label="手动输入零件 identify_id"
              />
              <button
                type="button"
                className="button primary skip-submit-btn"
                disabled={!pendingIds.length || sending}
                onClick={() => setConfirmOpen(true)}
              >
                <Ban size={15} />
                跳过选中零件 ({pendingIds.length})
              </button>
            </div>

            {skippedIds.length > 0 && (
              <p className="skip-history-line">当前任务已跳过 ID：{skippedIds.map((x) => `#${x}`).join('、')}</p>
            )}
          </div>
        </div>
      )}

      {confirmOpen && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && !sending && setConfirmOpen(false)}>
          <section className="modal" role="dialog" aria-modal="true" aria-label="确认跳过打印零件">
            <div className="modal-heading">
              <h2>确认跳过以下零件？</h2>
              <button className="icon-button" disabled={sending} onClick={() => setConfirmOpen(false)} aria-label="关闭">
                <X size={20} />
              </button>
            </div>
            <div className="skip-confirm-warn">
              <AlertTriangle size={20} />
              <div>
                <strong>此操作在当前打印任务中不可撤销</strong>
                <p>跳过后，P1S 将不再为这些零件挤出材料，但同盘其余未选中的零件会继续完成打印。</p>
              </div>
            </div>
            <ul className="skip-confirm-list">
              {pendingNames.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
            <div className="skip-confirm-actions">
              <button type="button" className="button secondary" disabled={sending} onClick={() => setConfirmOpen(false)}>
                取消
              </button>
              <button type="button" className="button primary danger-btn" disabled={sending} onClick={executeSkip}>
                <Ban size={16} />
                {sending ? '正在发送 MQTT 指令…' : '确认立即跳过'}
              </button>
            </div>
          </section>
        </div>
      )}
    </section>
  );
}
