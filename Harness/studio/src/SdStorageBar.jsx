import React, { useEffect, useState } from 'react';
import { HardDrive, RefreshCw, Trash2, CheckCircle2, AlertCircle, ChevronDown, ChevronUp, SlidersHorizontal } from 'lucide-react';
import { requestJson } from './request-json';
import './sd-storage-bar.css';

const SD_CAPACITY_PRESETS = [32, 64, 128, 256, 512];

let _sdCsrf = '';

async function writeSdApi(url, method, body) {
  const send = (tok) =>
    requestJson(url, {
      method,
      headers: { 'Content-Type': 'application/json', 'X-PrintLab-CSRF': tok },
      body: JSON.stringify(body),
    });
  if (!_sdCsrf) {
    const s = await requestJson('/api/prepared/session');
    _sdCsrf = s.csrf_token || '';
  }
  try {
    return await send(_sdCsrf);
  } catch (err) {
    if (String(err?.message || '').includes('403')) {
      const s = await requestJson('/api/prepared/session');
      _sdCsrf = s.csrf_token || '';
      return send(_sdCsrf);
    }
    throw err;
  }
}

function postSdCleanup(mode) {
  return writeSdApi('/api/device/lan/sd-storage/cleanup', 'POST', { mode });
}

function saveSdCapacity(capacityGb) {
  return writeSdApi('/api/device/lan/sd-storage/capacity', 'PUT', { capacity_gb: capacityGb });
}

function fmtSize(bytes) {
  const n = Number(bytes || 0);
  if (n <= 0) return '0 B';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

export default function SdStorageBar({ onCleaned }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busyMode, setBusyMode] = useState('');
  const [showLargest, setShowLargest] = useState(false);
  const [showCapEditor, setShowCapEditor] = useState(false);
  const [capInput, setCapInput] = useState('');
  const [savingCap, setSavingCap] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  async function load(force = false) {
    setLoading(true);
    try {
      const res = await requestJson(force ? '/api/device/lan/sd-storage?force=1' : '/api/device/lan/sd-storage');
      setData(res);
      setError('');
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load(false);
  }, []);

  async function handleCleanup(mode, label, count, bytes) {
    if (busyMode || count <= 0) return;
    const ok = window.confirm(
      `确认从 P1S SD 卡永久清理「${label}」共 ${count} 个文件（约释放 ${fmtSize(bytes)}）？\n正在打印的任务文件会自动跳过保护。`
    );
    if (!ok) return;
    setBusyMode(mode);
    setNotice('');
    setError('');
    try {
      const res = await postSdCleanup(mode);
      if (res.breakdown) setData(res.breakdown);
      setNotice(
        `已完成「${label}」清理：删除 ${res.deleted_count} 个文件，释放约 ${fmtSize(res.freed_bytes)}` +
          (res.failed_count ? `（${res.failed_count} 个删除失败）` : '。')
      );
      if (typeof onCleaned === 'function') onCleaned(res);
    } catch (err) {
      setError(`SD 卡清理失败：${err.message}`);
    } finally {
      setBusyMode('');
    }
  }

  async function handleSetCapacity(val) {
    setSavingCap(true);
    setError('');
    setNotice('');
    try {
      const res = await saveSdCapacity(val);
      setData(res);
      setShowCapEditor(false);
      setCapInput('');
      setNotice(val ? `已将 SD 卡标称总容量设为 ${val} GB。` : '已恢复自动估算 SD 卡容量。');
    } catch (err) {
      setError(`保存 SD 卡容量失败：${err.message}`);
    } finally {
      setSavingCap(false);
    }
  }

  const categories = data?.categories || [];
  const candidates = data?.cleanup_candidates || {};
  const largest = data?.largest_files || [];
  const totalBytes = Number(data?.total_used_bytes || 0);
  const capacityGb = Number(data?.capacity_gb || 0);
  const capacityBytes = Number(data?.capacity_bytes || 0);
  const freeBytes = Number(data?.free_bytes || 0);
  const usedPercent = Number(data?.used_percent || 0);
  const freePercent = Number(data?.free_percent || 0);
  const isEstimatedCap = data?.capacity_source !== 'configured';
  const unavailable = data && data.state !== 'online';

  return (
    <section className="sdbar-card" aria-label="P1S SD 卡存储占用分布">
      <div className="sdbar-head">
        <div className="sdbar-title">
          <HardDrive size={19} />
          <div>
            <strong>
              P1S 打印机 SD 卡存储分布
              {data?.lan_ip ? <span className="sdbar-ip">{data.lan_ip}</span> : null}
            </strong>
            <span>
              {loading && !data
                ? '正在通过 FTPS 扫描 SD 卡目录…'
                : unavailable
                ? data?.message || '当前无法连接 P1S SD 卡'
                : `总容量 ${capacityGb} GB${isEstimatedCap ? '（自动估算，可点击修改）' : ''} · 已用 ${fmtSize(totalBytes)}（${usedPercent}%）· 剩余 ${fmtSize(freeBytes)} · 共 ${data?.total_files ?? 0} 个文件`}
            </span>
          </div>
        </div>
        <div className="sdbar-head-right">
          {!unavailable && capacityGb > 0 && (
            <div className="sdbar-total-wrap">
              <strong className="sdbar-total">
                {fmtSize(totalBytes)}
                <small> / {capacityGb} GB</small>
              </strong>
              <button
                type="button"
                className="sdbar-cap-btn"
                title="设置实际 SD 卡总容量"
                onClick={() => {
                  setCapInput(String(capacityGb || 32));
                  setShowCapEditor((v) => !v);
                }}
              >
                <SlidersHorizontal size={12} />
                容量
              </button>
            </div>
          )}
          <button
            type="button"
            className="button secondary sdbar-refresh"
            disabled={loading || !!busyMode}
            onClick={() => load(true)}
          >
            <RefreshCw size={14} className={loading ? 'spin' : ''} />
            刷新 SD 卡
          </button>
        </div>
      </div>

      {showCapEditor && !unavailable && (
        <div className="sdbar-cap-bar">
          <span className="sdbar-cap-label">选择您的 P1S SD 卡标称总容量：</span>
          <div className="sdbar-cap-presets">
            {SD_CAPACITY_PRESETS.map((gb) => (
              <button
                key={gb}
                type="button"
                className={`sdbar-cap-chip ${capacityGb === gb && !isEstimatedCap ? 'active' : ''}`}
                disabled={savingCap}
                onClick={() => handleSetCapacity(gb)}
              >
                {gb} GB
              </button>
            ))}
          </div>
          <form
            className="sdbar-cap-custom"
            onSubmit={(e) => {
              e.preventDefault();
              const num = Number(capInput);
              if (Number.isFinite(num) && num >= 4 && num <= 2048) {
                handleSetCapacity(num);
              }
            }}
          >
            <input
              type="number"
              min="4"
              max="2048"
              step="1"
              value={capInput}
              onChange={(e) => setCapInput(e.target.value)}
              placeholder="自定义 GB"
            />
            <button type="submit" className="button primary sdbar-cap-save" disabled={savingCap}>
              保存
            </button>
          </form>
        </div>
      )}

      {notice && (
        <div className="sdbar-banner ok" role="status">
          <CheckCircle2 size={15} />
          <span>{notice}</span>
        </div>
      )}
      {error && (
        <div className="sdbar-banner err" role="alert">
          <AlertCircle size={15} />
          <span>{error}</span>
        </div>
      )}

      {data && !unavailable && (
        <>
          <div
            className="sdbar-track"
            role="img"
            aria-label={`SD 卡总容量 ${capacityGb} GB，已用 ${fmtSize(totalBytes)}（${usedPercent}%），剩余 ${fmtSize(freeBytes)}`}
          >
            {totalBytes > 0 ? (
              <>
                {categories
                  .filter((c) => c.bytes > 0)
                  .map((c) => {
                    const widthPct = capacityBytes > 0 ? Number(c.capacity_percent || 0) : Number(c.percent || 0);
                    return (
                      <div
                        key={c.key}
                        className="sdbar-seg"
                        style={{
                          width: `${Math.max(1.2, widthPct)}%`,
                          backgroundColor: c.color,
                        }}
                        title={`${c.label}：${fmtSize(c.bytes)}（占总容量 ${c.capacity_percent ?? c.percent}% · 占已用 ${c.percent}% · ${c.count} 个文件）`}
                      />
                    );
                  })}
                {freeBytes > 0 && (
                  <div
                    className="sdbar-seg-free"
                    style={{ flex: 1 }}
                    title={`剩余可用空间：${fmtSize(freeBytes)}（${freePercent}%）`}
                  />
                )}
              </>
            ) : (
              <div className="sdbar-empty-fill" />
            )}
          </div>

          <div className="sdbar-legend">
            {categories.map((c) => (
              <div key={c.key} className="sdbar-legend-item">
                <span className="sdbar-dot" style={{ backgroundColor: c.color }} />
                <div className="sdbar-legend-text">
                  <span className="sdbar-cat-name">{c.label}</span>
                  <strong>
                    {fmtSize(c.bytes)}
                    <small>
                      {c.count} 项 · 占卡 {c.capacity_percent ?? c.percent}%
                    </small>
                  </strong>
                </div>
              </div>
            ))}
            {capacityGb > 0 && (
              <div className="sdbar-legend-item is-free">
                <span className="sdbar-dot is-free" />
                <div className="sdbar-legend-text">
                  <span className="sdbar-cat-name">剩余可用空间</span>
                  <strong>
                    {fmtSize(freeBytes)}
                    <small>
                      共 {capacityGb} GB · 剩 {freePercent}%
                    </small>
                  </strong>
                </div>
              </div>
            )}
          </div>

          <div className="sdbar-footer">
            <div className="sdbar-cleanup-group">
              {[
                ['models_30d', candidates.models_30d],
                ['timelapse_30d', candidates.timelapse_30d],
                ['ipcam_7d', candidates.ipcam_7d],
              ].map(([mode, info]) => {
                const cnt = info?.count || 0;
                const sz = info?.bytes || 0;
                return (
                  <button
                    key={mode}
                    type="button"
                    className="sdbar-clean-btn"
                    disabled={cnt <= 0 || !!busyMode}
                    onClick={() => handleCleanup(mode, info?.label || mode, cnt, sz)}
                  >
                    <Trash2 size={13} />
                    {busyMode === mode
                      ? '清理中…'
                      : cnt > 0
                      ? `清理${info.label}（${cnt} 项 · ${fmtSize(sz)}）`
                      : `无${info?.label || ''}`}
                  </button>
                );
              })}
            </div>

            {largest.length > 0 && (
              <button
                type="button"
                className="sdbar-toggle-top"
                onClick={() => setShowLargest((v) => !v)}
              >
                {showLargest ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                {showLargest ? '收起最大文件' : `查看最占空间文件 (${largest.length})`}
              </button>
            )}
          </div>

          {showLargest && largest.length > 0 && (
            <div className="sdbar-largest">
              {largest.map((f, idx) => (
                <div key={`${f.folder}/${f.name}-${idx}`} className="sdbar-largest-row">
                  <span className="sdbar-rank">#{idx + 1}</span>
                  <div className="sdbar-file-meta">
                    <strong>{f.name}</strong>
                    <span>{f.folder}</span>
                  </div>
                  <span className="sdbar-file-size">{fmtSize(f.size)}</span>
                </div>
              ))}
            </div>
          )}
        </>
      )}
    </section>
  );
}
