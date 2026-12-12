import React, { useEffect, useMemo, useState } from 'react';
import {
  Wallet,
  Download,
  Settings,
  Plus,
  RefreshCw,
  Edit3,
  Trash2,
  X,
  CheckCircle2,
  AlertCircle,
  Search,
  Sparkles,
} from 'lucide-react';
import { requestJson } from './request-json';
import './cost-ledger.css';

let _ledgerCsrf = '';

async function writeLedger(url, method, body) {
  const send = (tok) =>
    requestJson(url, {
      method,
      headers: { 'Content-Type': 'application/json', 'X-PrintLab-CSRF': tok },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  if (!_ledgerCsrf) {
    const s = await requestJson('/api/prepared/session');
    _ledgerCsrf = s.csrf_token || '';
  }
  try {
    return await send(_ledgerCsrf);
  } catch (err) {
    if (String(err?.message || '').includes('403')) {
      const s = await requestJson('/api/prepared/session');
      _ledgerCsrf = s.csrf_token || '';
      return send(_ledgerCsrf);
    }
    throw err;
  }
}

const MAT_COLORS = ['#3b82f6', '#10b981', '#8b5cf6', '#f59e0b', '#ec4899', '#06b6d4', '#64748b'];
const TAG_OPTIONS = [
  ['personal', '自用'],
  ['client', '代打'],
  ['failed', '失败报废'],
  ['test', '测试件'],
];

function fmtMoney(v, cur = '¥') {
  const n = Number(v || 0);
  return `${cur}${n.toFixed(2)}`;
}

function fmtDur(secs) {
  if (secs == null) return '—';
  const s = Math.max(0, Number(secs));
  if (s < 60) return `${s} 秒`;
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  return h > 0 ? `${h}h ${m}m` : `${m}m`;
}

function fmtWeight(g) {
  if (g == null) return '—';
  const n = Number(g);
  return n >= 1000 ? `${(n / 1000).toFixed(2)} kg` : `${n.toFixed(1)} g`;
}

function fmtDate(t) {
  if (!t) return '—';
  const d = new Date(t);
  return Number.isNaN(+d) ? String(t).slice(0, 10) : d.toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' });
}

export default function CostLedger() {
  const [data, setData] = useState(null);
  const [month, setMonth] = useState('all');
  const [query, setQuery] = useState('');
  const [tagFilter, setTagFilter] = useState('all');
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  // Modals
  const [ratesOpen, setRatesOpen] = useState(false);
  const [ratesDraft, setRatesDraft] = useState(null);
  const [manualOpen, setManualOpen] = useState(false);
  const [manualDraft, setManualDraft] = useState({
    name: '',
    material: 'PLA',
    weight_g: '50',
    duration_minutes: '90',
    tag: 'personal',
    client_quote: '',
    note: '',
  });
  const [editRec, setEditRec] = useState(null);
  const [editDraft, setEditDraft] = useState(null);

  async function load(targetMonth = month) {
    setLoading(true);
    try {
      const qs = targetMonth && targetMonth !== 'all' ? `?month=${encodeURIComponent(targetMonth)}` : '';
      const res = await requestJson(`/api/ledger/overview${qs}`);
      setData(res);
      setError('');
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load(month);
  }, [month]);

  const currency = data?.rates?.currency || '¥';
  const summary = data?.summary || {};
  const byMaterial = data?.by_material || [];
  const byMonth = data?.by_month || [];
  const allRecords = data?.records || [];

  const filteredRecords = useMemo(() => {
    const q = query.trim().toLowerCase();
    return allRecords.filter((r) => {
      if (tagFilter !== 'all' && r.tag !== tagFilter) return false;
      if (!q) return true;
      return `${r.name} ${r.material} ${r.note || ''} ${r.source_label}`.toLowerCase().includes(q);
    });
  }, [allRecords, tagFilter, query]);

  function openRatesModal() {
    const r = data?.rates || {};
    setRatesDraft({
      electricity_per_kwh: String(r.electricity_per_kwh ?? 0.6),
      printer_watts: String(r.printer_watts ?? 110),
      depreciation_per_hour: String(r.depreciation_per_hour ?? 0),
      material_prices_per_kg: { ...(r.material_prices_per_kg || {}) },
    });
    setRatesOpen(true);
  }

  async function saveRates(e) {
    e.preventDefault();
    if (!ratesDraft || busy) return;
    setBusy('rates');
    setError('');
    setNotice('');
    try {
      const matPrices = {};
      for (const [k, v] of Object.entries(ratesDraft.material_prices_per_kg || {})) {
        const num = Number(v);
        if (Number.isFinite(num) && num >= 0) matPrices[k] = num;
      }
      const res = await writeLedger('/api/ledger/rates', 'PUT', {
        electricity_per_kwh: Number(ratesDraft.electricity_per_kwh) || 0,
        printer_watts: Number(ratesDraft.printer_watts) || 0,
        depreciation_per_hour: Number(ratesDraft.depreciation_per_hour) || 0,
        material_prices_per_kg: matPrices,
      });
      setData(res);
      setRatesOpen(false);
      setNotice('已保存材料单价与电费参数，全部打印成本已按最新费率重新计算。');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleSyncMetadata() {
    if (busy) return;
    setBusy('sync');
    setError('');
    setNotice('');
    try {
      const res = await writeLedger('/api/ledger/sync-metadata', 'POST', { limit: 12 });
      setData(res.overview);
      setNotice(
        res.scanned === 0
          ? '所有 SD 卡 3MF 记录的切片重量与时长均已同步完成。'
          : `已扫描 ${res.scanned} 个 SD 卡 3MF 文件，成功提取 ${res.synced} 条真实切片重量与耗时${res.failed ? `（${res.failed} 条未含切片头）` : ''}。`
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function saveManualEntry(e) {
    e.preventDefault();
    if (!manualDraft.name.trim() || busy) return;
    setBusy('manual');
    setError('');
    setNotice('');
    try {
      const payload = {
        name: manualDraft.name.trim(),
        material: manualDraft.material || 'PLA',
        weight_g: Number(manualDraft.weight_g) || 0,
        duration_minutes: Number(manualDraft.duration_minutes) || 0,
        tag: manualDraft.tag || 'personal',
        client_quote: manualDraft.client_quote !== '' ? Number(manualDraft.client_quote) : null,
        note: manualDraft.note || '',
      };
      const res = await writeLedger('/api/ledger/manual', 'POST', payload);
      setData(res.overview);
      setManualOpen(false);
      setManualDraft({ name: '', material: 'PLA', weight_g: '50', duration_minutes: '90', tag: 'personal', client_quote: '', note: '' });
      setNotice(`已记入「${payload.name}」的打印成本。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  function openEditModal(rec) {
    setEditRec(rec);
    setEditDraft({
      material: rec.material || 'PLA',
      weight_g: rec.weight_g == null ? '' : String(rec.weight_g),
      duration_minutes: rec.duration_seconds == null ? '' : String(Math.round(rec.duration_seconds / 60)),
      unit_price_per_kg: String(rec.unit_price_per_kg ?? ''),
      tag: rec.tag || 'personal',
      client_quote: rec.client_quote == null ? '' : String(rec.client_quote),
      note: rec.note || '',
    });
  }

  async function saveEditRecord(e) {
    e.preventDefault();
    if (!editRec || !editDraft || busy) return;
    setBusy('edit');
    setError('');
    setNotice('');
    try {
      const patch = {
        material: editDraft.material,
        weight_g: editDraft.weight_g === '' ? null : Number(editDraft.weight_g),
        duration_seconds: editDraft.duration_minutes === '' ? null : Math.round(Number(editDraft.duration_minutes) * 60),
        unit_price_per_kg: editDraft.unit_price_per_kg === '' ? null : Number(editDraft.unit_price_per_kg),
        tag: editDraft.tag,
        client_quote: editDraft.client_quote === '' ? null : Number(editDraft.client_quote),
        note: editDraft.note,
      };
      const res = await writeLedger(`/api/ledger/records/${encodeURIComponent(editRec.id)}`, 'PATCH', patch);
      setData(res);
      setEditRec(null);
      setNotice(`已更新「${editRec.name}」的成本与标签。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleDeleteManual(rec) {
    if (busy) return;
    const ok = window.confirm(`确认删除手动记账记录「${rec.name}」？`);
    if (!ok) return;
    setBusy(`del-${rec.id}`);
    setError('');
    try {
      const res = await writeLedger(`/api/ledger/manual/${encodeURIComponent(rec.id)}`, 'DELETE');
      setData(res.overview);
      setNotice(`已删除手动记录「${rec.name}」。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  const csvUrl = `/api/ledger/export.csv${month && month !== 'all' ? `?month=${encodeURIComponent(month)}` : ''}`;
  const materialKeys = Object.keys(data?.rates?.material_prices_per_kg || { PLA: 65, PETG: 75, TPU: 110 });

  return (
    <div className="ledger-wrap">
      <div className="ledger-topbar">
        <div className="ledger-title-note">
          <Wallet size={18} />
          <span>
            当前费率：电费 <strong>{currency}{data?.rates?.electricity_per_kwh ?? 0.6}/度</strong> · 功耗{' '}
            <strong>{data?.rates?.printer_watts ?? 110}W</strong>
            {Number(data?.rates?.depreciation_per_hour || 0) > 0
              ? ` · 折旧 ${currency}${data.rates.depreciation_per_hour}/h`
              : ''}
          </span>
        </div>
        <div className="ledger-actions">
          <button type="button" className="button secondary" disabled={!!busy} onClick={handleSyncMetadata}>
            <Sparkles size={15} />
            {busy === 'sync' ? '正在解析 SD 卡 3MF…' : '同步切片用量'}
          </button>
          <button type="button" className="button secondary" disabled={!!busy} onClick={openRatesModal}>
            <Settings size={15} />
            单价与电费
          </button>
          <button type="button" className="button secondary" disabled={!!busy} onClick={() => setManualOpen(true)}>
            <Plus size={15} />
            手动记一笔
          </button>
          <a className="button primary" href={csvUrl} download>
            <Download size={15} />
            导出 CSV 账单
          </a>
        </div>
      </div>

      {notice && (
        <div className="ledger-banner ok" role="status">
          <CheckCircle2 size={16} />
          <span>{notice}</span>
        </div>
      )}
      {error && (
        <div className="ledger-banner err" role="alert">
          <AlertCircle size={16} />
          <span>{error}</span>
        </div>
      )}

      {loading && !data ? (
        <p className="muted">正在统计打印成本账本…</p>
      ) : (
        <>
          <div className="ledger-kpi-grid">
            <div className="ledger-kpi highlight">
              <span>{month === 'all' ? '累计总成本' : `${month} 总成本`}</span>
              <strong>{fmtMoney(summary.total_cost, currency)}</strong>
              <small>
                料费 {fmtMoney(summary.material_cost, currency)} · 电费 {fmtMoney(summary.electricity_cost, currency)}
              </small>
            </div>
            <div className="ledger-kpi">
              <span>本月花费 ({data?.current_month || '本月'})</span>
              <strong>{fmtMoney(summary.this_month_cost, currency)}</strong>
              <small>本月记录 {summary.this_month_count ?? 0} 次</small>
            </div>
            <div className="ledger-kpi">
              <span>累计耗材 / 时长</span>
              <strong>{fmtWeight(summary.total_weight_g)}</strong>
              <small>
                {fmtDur(summary.total_duration_seconds)} · 约 {Number(summary.total_kwh || 0).toFixed(2)} 度电
              </small>
            </div>
            <div className="ledger-kpi">
              <span>平均单件 / 失败损耗</span>
              <strong>{fmtMoney(summary.avg_cost_per_print, currency)}</strong>
              <small>
                失败报废 {summary.failed_count ?? 0} 次（{fmtMoney(summary.failed_cost, currency)}）
              </small>
            </div>
          </div>

          {byMaterial.length > 0 && Number(summary.total_cost || 0) > 0 && (
            <section className="ledger-mat-card">
              <div className="ledger-mat-head">
                <strong>按材料成本分布</strong>
                <span>已核算 {summary.priced_count} 条 · 待补齐用量 {summary.unpriced_count} 条</span>
              </div>
              <div className="ledger-mat-bar">
                {byMaterial
                  .filter((m) => m.total_cost > 0)
                  .map((m, idx) => (
                    <div
                      key={m.material}
                      className="ledger-mat-seg"
                      style={{
                        width: `${Math.max(2, m.percent)}%`,
                        backgroundColor: MAT_COLORS[idx % MAT_COLORS.length],
                      }}
                      title={`${m.material}：${fmtMoney(m.total_cost, currency)}（${m.percent}% · ${fmtWeight(m.weight_g)}）`}
                    />
                  ))}
              </div>
              <div className="ledger-mat-legend">
                {byMaterial.map((m, idx) => (
                  <div key={m.material} className="ledger-mat-item">
                    <span className="ledger-dot" style={{ backgroundColor: MAT_COLORS[idx % MAT_COLORS.length] }} />
                    <span>{m.material}</span>
                    <strong>{fmtMoney(m.total_cost, currency)}</strong>
                    <small>{fmtWeight(m.weight_g)} · {m.percent}%</small>
                  </div>
                ))}
              </div>
            </section>
          )}

          <div className="ledger-toolbar">
            <div className="ledger-filters">
              <select
                className="ledger-select"
                aria-label="按月份筛选"
                value={month}
                onChange={(e) => setMonth(e.target.value)}
              >
                <option value="all">全部月份 ({byMonth.reduce((s, x) => s + x.count, 0)})</option>
                {byMonth.map((m) => (
                  <option key={m.month} value={m.month}>
                    {m.month}（{m.count} 次 · {fmtMoney(m.total_cost, currency)}）
                  </option>
                ))}
              </select>

              <div className="filter-tabs" role="group" aria-label="按分类筛选">
                {[['all', '全部'], ...TAG_OPTIONS].map(([k, label]) => (
                  <button
                    key={k}
                    type="button"
                    className={tagFilter === k ? 'selected' : ''}
                    onClick={() => setTagFilter(k)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>

            <label className="search-box">
              <Search size={16} />
              <input
                placeholder="搜索打印件、材料或备注"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
              />
            </label>
          </div>

          {filteredRecords.length === 0 ? (
            <div className="empty-state">
              <Wallet size={30} />
              <h3>暂无符合条件的账本记录</h3>
              <p>可点击上方「同步切片用量」自动提取 P1S SD 卡打印耗材克数，或点击「手动记一笔」。</p>
            </div>
          ) : (
            <div className="ledger-table-wrap">
              <table className="ledger-table">
                <thead>
                  <tr>
                    <th>日期</th>
                    <th>打印件 / 来源</th>
                    <th>标签</th>
                    <th>材料</th>
                    <th>用料 / 时长</th>
                    <th>料费 + 电费</th>
                    <th>总成本</th>
                    <th>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredRecords.map((r) => (
                    <tr key={r.id}>
                      <td className="num">{fmtDate(r.date)}</td>
                      <td>
                        <div className="ledger-name-cell">
                          <strong>{r.name}</strong>
                          <span>
                            {r.source_label}
                            {r.note ? ` · ${r.note}` : ''}
                          </span>
                        </div>
                      </td>
                      <td>
                        <span className={`ledger-tag tag-${r.tag}`}>{r.tag_label}</span>
                      </td>
                      <td>{r.material}</td>
                      <td className="num">
                        {r.weight_g == null && r.duration_seconds == null ? (
                          <span className="ledger-pending">待同步/编辑</span>
                        ) : (
                          <>
                            {fmtWeight(r.weight_g)}
                            <small className="ledger-sub">{fmtDur(r.duration_seconds)}</small>
                          </>
                        )}
                      </td>
                      <td className="num">
                        {r.priced ? (
                          <>
                            {fmtMoney(r.material_cost, currency)}
                            <small className="ledger-sub">电 {fmtMoney(r.electricity_cost, currency)}</small>
                          </>
                        ) : (
                          '—'
                        )}
                      </td>
                      <td className="num">
                        <strong>{r.priced ? fmtMoney(r.total_cost, currency) : '—'}</strong>
                        {r.client_quote != null && (
                          <small className={`ledger-sub ${r.profit >= 0 ? 'profit-ok' : 'profit-neg'}`}>
                            报 {fmtMoney(r.client_quote, currency)} · 利 {fmtMoney(r.profit, currency)}
                          </small>
                        )}
                      </td>
                      <td>
                        <div className="ledger-row-ops">
                          <button type="button" className="icon-button" title="编辑用量/标签/报价" onClick={() => openEditModal(r)}>
                            <Edit3 size={15} />
                          </button>
                          {r.source === 'manual' && (
                            <button
                              type="button"
                              className="icon-button"
                              title="删除手动记录"
                              disabled={busy === `del-${r.id}`}
                              onClick={() => handleDeleteManual(r)}
                            >
                              <Trash2 size={15} />
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}

      {/* Rates Settings Modal */}
      {ratesOpen && ratesDraft && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setRatesOpen(false)}>
          <section className="modal" role="dialog" aria-modal="true" aria-label="单价与电费设置">
            <div className="modal-heading">
              <h2>单价与电费设置</h2>
              <button className="icon-button" onClick={() => setRatesOpen(false)} aria-label="关闭">
                <X size={20} />
              </button>
            </div>
            <form className="ledger-form" onSubmit={saveRates}>
              <div className="ledger-form-row">
                <label className="field">
                  电费单价（元/度）
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={ratesDraft.electricity_per_kwh}
                    onChange={(e) => setRatesDraft({ ...ratesDraft, electricity_per_kwh: e.target.value })}
                  />
                </label>
                <label className="field">
                  打印机平均功耗（W）
                  <input
                    type="number"
                    step="5"
                    min="0"
                    value={ratesDraft.printer_watts}
                    onChange={(e) => setRatesDraft({ ...ratesDraft, printer_watts: e.target.value })}
                  />
                </label>
                <label className="field">
                  设备折旧（元/小时）
                  <input
                    type="number"
                    step="0.1"
                    min="0"
                    value={ratesDraft.depreciation_per_hour}
                    onChange={(e) => setRatesDraft({ ...ratesDraft, depreciation_per_hour: e.target.value })}
                  />
                </label>
              </div>
              <div className="ledger-mat-prices-title">各类耗材参考单价（元 / kg）</div>
              <div className="ledger-price-grid">
                {Object.entries(ratesDraft.material_prices_per_kg || {}).map(([k, val]) => (
                  <label key={k} className="field">
                    {k}
                    <input
                      type="number"
                      step="1"
                      min="0"
                      value={val}
                      onChange={(e) =>
                        setRatesDraft({
                          ...ratesDraft,
                          material_prices_per_kg: { ...ratesDraft.material_prices_per_kg, [k]: e.target.value },
                        })
                      }
                    />
                  </label>
                ))}
              </div>
              <div className="ledger-modal-footer">
                <button type="button" className="button secondary" onClick={() => setRatesOpen(false)}>
                  取消
                </button>
                <button type="submit" className="button primary" disabled={busy === 'rates'}>
                  {busy === 'rates' ? '保存中…' : '保存并重算成本'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {/* Manual Entry Modal */}
      {manualOpen && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setManualOpen(false)}>
          <section className="modal" role="dialog" aria-modal="true" aria-label="手动记一笔打印成本">
            <div className="modal-heading">
              <h2>手动记一笔</h2>
              <button className="icon-button" onClick={() => setManualOpen(false)} aria-label="关闭">
                <X size={20} />
              </button>
            </div>
            <form className="ledger-form" onSubmit={saveManualEntry}>
              <label className="field">
                打印件名称 *
                <input
                  required
                  value={manualDraft.name}
                  onChange={(e) => setManualDraft({ ...manualDraft, name: e.target.value })}
                  placeholder="例如：桌边耳机挂钩 · 客户定制"
                />
              </label>
              <div className="ledger-form-row">
                <label className="field">
                  材料
                  <select
                    value={manualDraft.material}
                    onChange={(e) => setManualDraft({ ...manualDraft, material: e.target.value })}
                  >
                    {materialKeys.map((m) => (
                      <option key={m} value={m}>{m}</option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  耗材用量（g）
                  <input
                    type="number"
                    step="0.1"
                    min="0"
                    value={manualDraft.weight_g}
                    onChange={(e) => setManualDraft({ ...manualDraft, weight_g: e.target.value })}
                  />
                </label>
                <label className="field">
                  打印时长（分钟）
                  <input
                    type="number"
                    step="1"
                    min="0"
                    value={manualDraft.duration_minutes}
                    onChange={(e) => setManualDraft({ ...manualDraft, duration_minutes: e.target.value })}
                  />
                </label>
              </div>
              <div className="ledger-form-row">
                <label className="field">
                  用途标签
                  <select
                    value={manualDraft.tag}
                    onChange={(e) => setManualDraft({ ...manualDraft, tag: e.target.value })}
                  >
                    {TAG_OPTIONS.map(([k, l]) => (
                      <option key={k} value={k}>{l}</option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  代打报价（元，选填）
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={manualDraft.client_quote}
                    onChange={(e) => setManualDraft({ ...manualDraft, client_quote: e.target.value })}
                    placeholder="仅代打填写"
                  />
                </label>
              </div>
              <label className="field">
                备注
                <input
                  value={manualDraft.note}
                  onChange={(e) => setManualDraft({ ...manualDraft, note: e.target.value })}
                  placeholder="耗材品牌、颜色或客户信息"
                />
              </label>
              <div className="ledger-modal-footer">
                <button type="button" className="button secondary" onClick={() => setManualOpen(false)}>
                  取消
                </button>
                <button type="submit" className="button primary" disabled={busy === 'manual'}>
                  {busy === 'manual' ? '保存中…' : '确认记账'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {/* Edit Record Override Modal */}
      {editRec && editDraft && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setEditRec(null)}>
          <section className="modal" role="dialog" aria-modal="true" aria-label={`编辑 ${editRec.name}`}>
            <div className="modal-heading">
              <h2>编辑成本记录</h2>
              <button className="icon-button" onClick={() => setEditRec(null)} aria-label="关闭">
                <X size={20} />
              </button>
            </div>
            <p className="ledger-edit-sub">{editRec.name}</p>
            <form className="ledger-form" onSubmit={saveEditRecord}>
              <div className="ledger-form-row">
                <label className="field">
                  材料
                  <select
                    value={editDraft.material}
                    onChange={(e) => setEditDraft({ ...editDraft, material: e.target.value })}
                  >
                    {[...new Set([editDraft.material, ...materialKeys])].map((m) => (
                      <option key={m} value={m}>{m}</option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  耗材用量（g）
                  <input
                    type="number"
                    step="0.1"
                    min="0"
                    value={editDraft.weight_g}
                    onChange={(e) => setEditDraft({ ...editDraft, weight_g: e.target.value })}
                  />
                </label>
                <label className="field">
                  打印时长（分钟）
                  <input
                    type="number"
                    step="1"
                    min="0"
                    value={editDraft.duration_minutes}
                    onChange={(e) => setEditDraft({ ...editDraft, duration_minutes: e.target.value })}
                  />
                </label>
              </div>
              <div className="ledger-form-row">
                <label className="field">
                  单价（元/kg）
                  <input
                    type="number"
                    step="0.1"
                    min="0"
                    value={editDraft.unit_price_per_kg}
                    onChange={(e) => setEditDraft({ ...editDraft, unit_price_per_kg: e.target.value })}
                  />
                </label>
                <label className="field">
                  用途标签
                  <select
                    value={editDraft.tag}
                    onChange={(e) => setEditDraft({ ...editDraft, tag: e.target.value })}
                  >
                    {TAG_OPTIONS.map(([k, l]) => (
                      <option key={k} value={k}>{l}</option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  代打报价（元）
                  <input
                    type="number"
                    step="0.01"
                    min="0"
                    value={editDraft.client_quote}
                    onChange={(e) => setEditDraft({ ...editDraft, client_quote: e.target.value })}
                  />
                </label>
              </div>
              <label className="field">
                备注
                <input
                  value={editDraft.note}
                  onChange={(e) => setEditDraft({ ...editDraft, note: e.target.value })}
                />
              </label>
              <div className="ledger-modal-footer">
                <button type="button" className="button secondary" onClick={() => setEditRec(null)}>
                  取消
                </button>
                <button type="submit" className="button primary" disabled={busy === 'edit'}>
                  {busy === 'edit' ? '保存中…' : '保存修改'}
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
    </div>
  );
}
