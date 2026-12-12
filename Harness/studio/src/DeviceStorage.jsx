import React, { useEffect, useState } from 'react';
import {
  HardDrive,
  Trash2,
  RefreshCw,
  CheckCircle2,
  AlertCircle,
  Sparkles,
  Box,
  FolderOpen,
  FileArchive,
  CheckSquare,
  Square,
  ArrowRight,
} from 'lucide-react';
import { requestJson } from './request-json';
import SdStorageBar from './SdStorageBar';
import './device-storage.css';

let _stCsrf = '';

async function writeStorage(url, body) {
  const send = (tok) =>
    requestJson(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-PrintLab-CSRF': tok },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  if (!_stCsrf) {
    const s = await requestJson('/api/prepared/session');
    _stCsrf = s.csrf_token || '';
  }
  try {
    return await send(_stCsrf);
  } catch (err) {
    if (String(err?.message || '').includes('403')) {
      const s = await requestJson('/api/prepared/session');
      _stCsrf = s.csrf_token || '';
      return send(_stCsrf);
    }
    throw err;
  }
}

function fmtSize(bytes) {
  const n = Number(bytes || 0);
  if (n <= 0) return '0 B';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(2)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function fmtTime(t) {
  if (!t) return '—';
  const d = new Date(t);
  return Number.isNaN(+d)
    ? '—'
    : d.toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export default function DeviceStorage({ onNavigate, onRefresh }) {
  const [data, setData] = useState(null);
  const [filter, setFilter] = useState('all'); // 'all' | 'editor_session' | 'project' | 'cache_file'
  const [selected, setSelected] = useState(() => new Set());
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  async function load() {
    setLoading(true);
    try {
      const res = await requestJson('/api/storage/overview');
      setData(res);
      setError('');
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, []);

  const items = data?.items || [];
  const filtered = filter === 'all' ? items : items.filter((it) => it.category === filter);
  const selectedItems = items.filter((it) => selected.has(it.key));
  const selectedBytes = selectedItems.reduce((sum, it) => sum + Number(it.size_bytes || 0), 0);
  const allVisibleSelected = filtered.length > 0 && filtered.every((it) => selected.has(it.key));

  function toggleOne(key) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  }

  function toggleAllVisible() {
    setSelected((prev) => {
      const next = new Set(prev);
      if (allVisibleSelected) {
        filtered.forEach((it) => next.delete(it.key));
      } else {
        filtered.forEach((it) => next.add(it.key));
      }
      return next;
    });
  }

  async function handleBatchDelete() {
    if (!selectedItems.length || busy) return;
    const hasProj = selectedItems.some((x) => x.category === 'project');
    const ok = window.confirm(
      `确认永久删除选中的 ${selectedItems.length} 项资源（共释放 ${fmtSize(selectedBytes)}）？` +
        (hasProj ? '\n注意：选中项包含 AI 设计台项目，删除后不可恢复。' : '')
    );
    if (!ok) return;
    setBusy('delete');
    setError('');
    setNotice('');
    try {
      const res = await writeStorage('/api/storage/delete', {
        items: selectedItems.map((it) => ({ category: it.category, id: it.id })),
      });
      setData(res.overview);
      setSelected(new Set());
      setNotice(`已清理 ${res.deleted_count} 项资源，共释放 ${fmtSize(res.freed_bytes)} 存储空间。`);
      if (hasProj && typeof onRefresh === 'function') onRefresh();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handlePurgeCache() {
    if (busy) return;
    const ok = window.confirm('确认一键清理构建日志、炒面抓拍、微信参考图与切片临时缓存？不会删除模型与项目。');
    if (!ok) return;
    setBusy('cache');
    setError('');
    setNotice('');
    try {
      const res = await writeStorage('/api/storage/purge-cache');
      setData(res.overview);
      setSelected(new Set());
      setNotice(`缓存清理完成：共删除 ${res.deleted_count} 项，释放 ${fmtSize(res.freed_bytes)}。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  const disk = data?.disk;
  const summary = data?.summary;

  return (
    <div className="ds-page">
      <header className="page-heading">
        <div>
          <span className="eyebrow">DEVICE STORAGE & RESOURCE MANAGER</span>
          <h1>设备资源</h1>
          <p>统一查看宿主机磁盘占用，批量清理上传的 3MF/STL 模型、AI 生成项目文件与临时缓存。</p>
        </div>
        <div className="ds-head-actions">
          <button type="button" className="button secondary" disabled={!!busy} onClick={handlePurgeCache}>
            <FileArchive size={16} />
            {busy === 'cache' ? '清理缓存中…' : '一键清缓存'}
          </button>
          <button type="button" className="button secondary" disabled={loading || !!busy} onClick={load}>
            <RefreshCw size={16} />
            刷新空间
          </button>
        </div>
      </header>

      {notice && (
        <div className="ds-banner ok" role="status">
          <CheckCircle2 size={17} />
          <span>{notice}</span>
        </div>
      )}
      {error && (
        <div className="ds-banner err" role="alert">
          <AlertCircle size={17} />
          <span>{error}</span>
        </div>
      )}

      <SdStorageBar />

      {disk && summary && (
        <section className="ds-overview-card">
          <div className="ds-disk-head">
            <div className="ds-disk-title">
              <HardDrive size={20} />
              <div>
                <strong>宿主机数据盘（OpenWrt 存储卷）</strong>
                <span>
                  已用 {fmtSize(disk.used_bytes)} / 总计 {fmtSize(disk.total_bytes)}（剩余可用 {fmtSize(disk.free_bytes)}）
                </span>
              </div>
            </div>
            <span className={`ds-disk-pct ${disk.used_percent >= 85 ? 'warn' : ''}`}>{disk.used_percent}%</span>
          </div>
          <div className="ds-disk-bar">
            <div className="ds-disk-bar-fill" style={{ width: `${Math.min(100, disk.used_percent)}%` }} />
          </div>
          <div className="ds-stat-grid">
            <div className="ds-stat">
              <span>工作室总占用</span>
              <strong>{fmtSize(summary.app_total_bytes)}</strong>
            </div>
            <div className="ds-stat">
              <span>3D 编辑导入模型</span>
              <strong>{fmtSize(summary.editor_bytes)}</strong>
            </div>
            <div className="ds-stat">
              <span>AI 设计台项目</span>
              <strong>{fmtSize(summary.project_bytes)}</strong>
            </div>
            <div className="ds-stat">
              <span>缓存与抓拍日志</span>
              <strong>{fmtSize(summary.cache_bytes)}</strong>
            </div>
          </div>
        </section>
      )}

      <div className="ds-toolbar">
        <div className="filter-tabs" role="group" aria-label="资源分类">
          {[
            ['all', `全部 (${items.length})`],
            ['editor_session', `3D 编辑导入 (${items.filter((x) => x.category === 'editor_session').length})`],
            ['project', `AI 设计项目 (${items.filter((x) => x.category === 'project').length})`],
            ['cache_file', `缓存与日志 (${items.filter((x) => x.category === 'cache_file').length})`],
          ].map(([k, label]) => (
            <button key={k} type="button" className={filter === k ? 'selected' : ''} onClick={() => setFilter(k)}>
              {label}
            </button>
          ))}
        </div>

        <div className="ds-batch-actions">
          <button type="button" className="button secondary" disabled={!filtered.length} onClick={toggleAllVisible}>
            {allVisibleSelected ? <CheckSquare size={15} /> : <Square size={15} />}
            {allVisibleSelected ? '取消全选' : '全选当前'}
          </button>
          <button
            type="button"
            className="button primary ds-danger-btn"
            disabled={!selectedItems.length || !!busy}
            onClick={handleBatchDelete}
          >
            <Trash2 size={15} />
            {busy === 'delete'
              ? '正在删除…'
              : selectedItems.length
                ? `批量删除 ${selectedItems.length} 项（${fmtSize(selectedBytes)}）`
                : '批量删除'}
          </button>
        </div>
      </div>

      {loading && !data ? (
        <p className="muted">正在扫描设备存储占用…</p>
      ) : filtered.length === 0 ? (
        <div className="ds-empty">
          <HardDrive size={30} strokeWidth={1.3} />
          <p>当前分类下没有占用空间的文件。</p>
        </div>
      ) : (
        <div className="ds-list">
          {filtered.map((it) => {
            const checked = selected.has(it.key);
            return (
              <div
                key={it.key}
                className={`ds-row ${checked ? 'checked' : ''}`}
                onClick={() => toggleOne(it.key)}
              >
                <button
                  type="button"
                  className="ds-check-btn"
                  aria-label={checked ? '取消勾选' : '勾选'}
                  onClick={(e) => {
                    e.stopPropagation();
                    toggleOne(it.key);
                  }}
                >
                  {checked ? <CheckSquare size={18} /> : <Square size={18} />}
                </button>
                <div className="ds-thumb">
                  {it.preview_url ? (
                    <img src={it.preview_url} alt="" loading="lazy" />
                  ) : it.category === 'editor_session' ? (
                    <Box size={20} />
                  ) : it.category === 'project' ? (
                    <Sparkles size={20} />
                  ) : (
                    <FolderOpen size={20} />
                  )}
                </div>
                <div className="ds-row-info">
                  <div className="ds-row-top">
                    <strong>{it.name}</strong>
                    <span className={`ds-cat-pill ${it.category}`}>{it.category_label}</span>
                  </div>
                  <p>{it.subtitle}</p>
                </div>
                <div className="ds-row-meta">
                  <strong>{fmtSize(it.size_bytes)}</strong>
                  <span>{fmtTime(it.updated_at)}</span>
                </div>
              </div>
            );
          })}
        </div>
      )}

      <div className="ds-sd-tip">
        <span>如需清理打印机本体 SD 卡里的历史切片与延时摄影视频，可前往「打印历史」批量删除。</span>
        <button type="button" className="text-link" onClick={() => onNavigate?.('history')}>
          前往打印历史 <ArrowRight size={15} />
        </button>
      </div>
    </div>
  );
}
