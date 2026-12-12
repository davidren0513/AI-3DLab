import React, { useEffect, useState } from 'react';
import { HardDrive, RefreshCw, Trash2, CheckCircle2, AlertCircle, ChevronDown, ChevronUp } from 'lucide-react';
import { requestJson } from './request-json';
import './sd-storage-bar.css';

let _sdCsrf = '';

async function postSdCleanup(mode) {
  const send = (tok) =>
    requestJson('/api/device/lan/sd-storage/cleanup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-PrintLab-CSRF': tok },
      body: JSON.stringify({ mode }),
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

  const categories = data?.categories || [];
  const candidates = data?.cleanup_candidates || {};
  const largest = data?.largest_files || [];
  const totalBytes = Number(data?.total_used_bytes || 0);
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
                : `已扫描 ${data?.total_files ?? 0} 个文件，合计占用 ${fmtSize(totalBytes)}`}
            </span>
          </div>
        </div>
        <div className="sdbar-head-right">
          {!unavailable && totalBytes > 0 && <strong className="sdbar-total">{fmtSize(totalBytes)}</strong>}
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
          <div className="sdbar-track" role="img" aria-label="SD 卡分类占比条">
            {totalBytes > 0 ? (
              categories
                .filter((c) => c.bytes > 0)
                .map((c) => (
                  <div
                    key={c.key}
                    className="sdbar-seg"
                    style={{
                      width: `${Math.max(1.5, c.percent)}%`,
                      backgroundColor: c.color,
                    }}
                    title={`${c.label}：${fmtSize(c.bytes)}（${c.percent}% · ${c.count} 个文件）`}
                  />
                ))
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
                      {c.count} 项 · {c.percent}%
                    </small>
                  </strong>
                </div>
              </div>
            ))}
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
