import React, { useEffect, useRef, useState } from 'react';
import { X, Plus, Trash2, CheckCircle2, AlertCircle, RefreshCw, Sliders, Copy } from 'lucide-react';
import { requestJson } from './request-json';

const MATERIAL_DEFAULTS = {
  PLA: { inherits: 'Generic PLA', nozzle: 215, nozzleInit: 220, bed: 55, bedInit: 55, flow: 0.98, vol: 21 },
  PETG: { inherits: 'Generic PETG', nozzle: 245, nozzleInit: 250, bed: 70, bedInit: 70, flow: 0.96, vol: 14 },
  ABS: { inherits: 'Generic ABS', nozzle: 265, nozzleInit: 270, bed: 95, bedInit: 95, flow: 0.95, vol: 16 },
  ASA: { inherits: 'Generic ASA', nozzle: 265, nozzleInit: 270, bed: 95, bedInit: 95, flow: 0.95, vol: 16 },
  TPU: { inherits: 'Generic TPU', nozzle: 225, nozzleInit: 230, bed: 35, bedInit: 35, flow: 1.0, vol: 4 },
};

async function callFilamentApi(url, method, body) {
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

export default function CustomFilamentModal({ onClose, onSaved }) {
  const [presets, setPresets] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  // Form fields
  const [editingId, setEditingId] = useState(null);
  const [copiedFrom, setCopiedFrom] = useState('');
  const nameInputRef = useRef(null);
  const [name, setName] = useState('');
  const [vendor, setVendor] = useState('');
  const [material, setMaterial] = useState('PLA');
  const [inherits, setInherits] = useState('Generic PLA');
  const [nozzleTemp, setNozzleTemp] = useState(215);
  const [nozzleInit, setNozzleInit] = useState(220);
  const [bedTemp, setBedTemp] = useState(55);
  const [bedInit, setBedInit] = useState(55);
  const [flowRatio, setFlowRatio] = useState(0.98);
  const [maxVol, setMaxVol] = useState(21);
  const [filamentId, setFilamentId] = useState('');

  const loadList = () => {
    setLoading(true);
    requestJson('/api/workflow/slicer/filaments')
      .then((res) => {
        setPresets(res.custom_presets || []);
        setLoading(false);
      })
      .catch((err) => {
        setError(err.message);
        setLoading(false);
      });
  };

  useEffect(() => {
    loadList();
  }, []);

  const resetForm = (mat = 'PLA') => {
    const d = MATERIAL_DEFAULTS[mat] || MATERIAL_DEFAULTS.PLA;
    setEditingId(null);
    setCopiedFrom('');
    setName('');
    setVendor('');
    setMaterial(mat);
    setInherits(d.inherits);
    setNozzleTemp(d.nozzle);
    setNozzleInit(d.nozzleInit);
    setBedTemp(d.bed);
    setBedInit(d.bedInit);
    setFlowRatio(d.flow);
    setMaxVol(d.vol);
    setFilamentId('');
    setError('');
  };

  const selectForEdit = (p) => {
    const mat = (p.material || 'PLA').toUpperCase();
    const d = MATERIAL_DEFAULTS[mat] || MATERIAL_DEFAULTS.PLA;
    setEditingId(p.id);
    setCopiedFrom('');
    setName(p.id);
    setVendor(p.vendor || '');
    setMaterial(MATERIAL_DEFAULTS[mat] ? mat : 'PLA');
    setInherits(p.inherits || '');
    setNozzleTemp(Number(p.nozzle_temp) || d.nozzle);
    setNozzleInit(Number(p.nozzle_temp_initial) || Number(p.nozzle_temp) || d.nozzleInit);
    setBedTemp(Number(p.bed_temp) || d.bed);
    setBedInit(Number(p.bed_temp_initial) || Number(p.bed_temp) || d.bedInit);
    setFlowRatio(Number(p.flow_ratio) || d.flow);
    setMaxVol(Number(p.max_volumetric_speed) || d.vol);
    setFilamentId(p.filament_id || '');
    setError('');
    setNotice('');
  };

  const duplicateForCreate = (p) => {
    const mat = (p.material || 'PLA').toUpperCase();
    const d = MATERIAL_DEFAULTS[mat] || MATERIAL_DEFAULTS.PLA;
    const baseName = String(p.id || p.short_name || '').trim();
    const existingIds = new Set(presets.map((x) => x.id));
    let nextName = `${baseName} 副本`;
    let idx = 2;
    while (existingIds.has(nextName)) {
      nextName = `${baseName} 副本${idx}`;
      idx += 1;
    }
    setEditingId(null);
    setCopiedFrom(p.short_name || p.id);
    setName(nextName);
    setVendor(p.vendor || '');
    setMaterial(MATERIAL_DEFAULTS[mat] ? mat : 'PLA');
    setInherits(p.inherits || '');
    setNozzleTemp(Number(p.nozzle_temp) || d.nozzle);
    setNozzleInit(Number(p.nozzle_temp_initial) || Number(p.nozzle_temp) || d.nozzleInit);
    setBedTemp(Number(p.bed_temp) || d.bed);
    setBedInit(Number(p.bed_temp_initial) || Number(p.bed_temp) || d.bedInit);
    setFlowRatio(Number(p.flow_ratio) || d.flow);
    setMaxVol(Number(p.max_volumetric_speed) || d.vol);
    // Clear filamentId so Bambu Studio / backend assigns a fresh unique custom filament ID
    setFilamentId('');
    setError('');
    setNotice(`已复制「${p.short_name || p.id}」的全部参数，请修改名称或温度后点击保存以创建新配置。`);
    setTimeout(() => {
      nameInputRef.current?.focus();
      nameInputRef.current?.select();
    }, 30);
  };

  const handleMaterialChange = (nextMat) => {
    setMaterial(nextMat);
    if (!editingId) {
      const d = MATERIAL_DEFAULTS[nextMat] || MATERIAL_DEFAULTS.PLA;
      setInherits(d.inherits);
      setNozzleTemp(d.nozzle);
      setNozzleInit(d.nozzleInit);
      setBedTemp(d.bed);
      setBedInit(d.bedInit);
      setFlowRatio(d.flow);
      setMaxVol(d.vol);
    }
  };

  async function handleSave(e) {
    e.preventDefault();
    if (!name.trim() || saving) return;
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const res = await callFilamentApi('/api/workflow/slicer/filaments', 'POST', {
        name: name.trim(),
        vendor: vendor.trim(),
        material,
        inherits: inherits.trim(),
        nozzle_temp: Number(nozzleTemp),
        nozzle_temp_initial: Number(nozzleInit),
        bed_temp: Number(bedTemp),
        bed_temp_initial: Number(bedInit),
        flow_ratio: Number(flowRatio),
        max_volumetric_speed: Number(maxVol),
        filament_id: filamentId.trim() || null,
        original_id: editingId || null,
      });
      setPresets(res.custom_presets || []);
      setNotice(`已保存「${res.preset?.short_name || name.trim()}」；Mac 后台将在 1 分钟内自动同步到桌面 Bambu Studio。`);
      if (res.preset) {
        selectForEdit(res.preset);
        onSaved?.(res.preset);
      }
      window.dispatchEvent(new Event('printlab:refresh'));
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(p) {
    if (saving) return;
    setSaving(true);
    setError('');
    setNotice('');
    try {
      const res = await callFilamentApi(
        `/api/workflow/slicer/filaments/${encodeURIComponent(p.id)}`,
        'DELETE',
      );
      setPresets(res.custom_presets || []);
      if (editingId === p.id) resetForm();
      setNotice(`已删除「${p.short_name || p.id}」，两边将在下次自动同步时保持一致。`);
      window.dispatchEvent(new Event('printlab:refresh'));
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && !saving && onClose()}>
      <section className="modal modal-wide cf-modal" role="dialog" aria-modal="true" aria-label="自定义耗材配置管理">
        <div className="modal-heading">
          <h2>
            <Sliders size={19} style={{ verticalAlign: '-3px', marginRight: 6 }} />
            自定义耗材配置（与 Bambu Studio 双向自动同步）
          </h2>
          <button type="button" className="icon-button" aria-label="关闭" onClick={onClose}>
            <X size={20} />
          </button>
        </div>

        <p className="cf-intro">
          在这里新建或修改的耗材配置会直接用于网页切片，并由 Mac 后台服务自动同步到你本机的 Bambu Studio；反过来，你在桌面 Bambu Studio 改的配置也会自动同步回这里。
        </p>

        {notice && (
          <div className="pw-banner ok" role="status">
            <CheckCircle2 size={16} />
            <span>{notice}</span>
          </div>
        )}
        {error && (
          <div className="pw-banner err" role="alert">
            <AlertCircle size={16} />
            <span>{error}</span>
          </div>
        )}

        <div className="cf-layout">
          <div className="cf-list-col">
            <div className="cf-list-head">
              <strong>已有自定义配置（{presets.length}）</strong>
              <button type="button" className="button secondary cf-mini-btn" onClick={() => resetForm('PLA')}>
                <Plus size={14} /> 新建配置
              </button>
            </div>
            {loading ? (
              <p className="muted">读取中…</p>
            ) : presets.length === 0 ? (
              <p className="muted">暂无自定义耗材配置，点击右侧表单新建。</p>
            ) : (
              <div className="cf-list">
                {presets.map((p) => (
                  <div
                    key={p.id}
                    className={`cf-item ${editingId === p.id ? 'active' : ''}`}
                    onClick={() => selectForEdit(p)}
                  >
                    <div className="cf-item-info">
                      <strong>{p.short_name || p.id}</strong>
                      <span>
                        {p.material}
                        {p.nozzle_temp ? ` · ${p.nozzle_temp}°C` : ''}
                        {p.bed_temp ? ` / 热床 ${p.bed_temp}°C` : ''}
                        {p.filament_id ? ` · ${p.filament_id}` : ''}
                      </span>
                    </div>
                    <div className="cf-item-actions">
                      <button
                        type="button"
                        className="icon-button cf-copy-btn"
                        title="复制此配置新建"
                        onClick={(e) => {
                          e.stopPropagation();
                          duplicateForCreate(p);
                        }}
                      >
                        <Copy size={15} />
                      </button>
                      <button
                        type="button"
                        className="icon-button cf-del-btn"
                        title="删除此配置"
                        onClick={(e) => {
                          e.stopPropagation();
                          handleDelete(p);
                        }}
                      >
                        <Trash2 size={15} />
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          <form className="cf-form-col" onSubmit={handleSave}>
            <div className="cf-form-head">
              <h3>
                {editingId
                  ? '编辑自定义耗材配置'
                  : copiedFrom
                    ? `复制新建（基于：${copiedFrom}）`
                    : '新建自定义耗材配置'}
              </h3>
              {editingId && (
                <button
                  type="button"
                  className="button secondary cf-mini-btn"
                  onClick={() => {
                    const cur = presets.find((x) => x.id === editingId);
                    if (cur) duplicateForCreate(cur);
                  }}
                >
                  <Copy size={14} /> 复制为新配置
                </button>
              )}
            </div>
            <div className="cf-grid">
              <label className="pw-field cf-span-2">
                <span>配置名称（必填，同步到 Bambu Studio 后显示此名称）</span>
                <input
                  ref={nameInputRef}
                  required
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="例如：eSUN PLA+ 哑光黑 @Bambu Lab P1S 0.4 nozzle"
                />
              </label>

              <label className="pw-field">
                <span>品牌 / 厂商</span>
                <input
                  value={vendor}
                  onChange={(e) => setVendor(e.target.value)}
                  placeholder="例如：JAYO / CAILAB / eSUN"
                />
              </label>

              <label className="pw-field">
                <span>材质类型</span>
                <select value={material} onChange={(e) => handleMaterialChange(e.target.value)}>
                  <option value="PLA">PLA</option>
                  <option value="PETG">PETG</option>
                  <option value="ABS">ABS</option>
                  <option value="ASA">ASA</option>
                  <option value="TPU">TPU</option>
                </select>
              </label>

              <label className="pw-field">
                <span>喷嘴温度（°C）</span>
                <input type="number" min={150} max={320} value={nozzleTemp} onChange={(e) => setNozzleTemp(e.target.value)} />
              </label>

              <label className="pw-field">
                <span>首层喷嘴温度（°C）</span>
                <input type="number" min={150} max={320} value={nozzleInit} onChange={(e) => setNozzleInit(e.target.value)} />
              </label>

              <label className="pw-field">
                <span>纹理 PEI 热床温度（°C）</span>
                <input type="number" min={0} max={130} value={bedTemp} onChange={(e) => setBedTemp(e.target.value)} />
              </label>

              <label className="pw-field">
                <span>首层热床温度（°C）</span>
                <input type="number" min={0} max={130} value={bedInit} onChange={(e) => setBedInit(e.target.value)} />
              </label>

              <label className="pw-field">
                <span>流量比例（Flow Ratio）</span>
                <input type="number" min={0.5} max={1.5} step={0.01} value={flowRatio} onChange={(e) => setFlowRatio(e.target.value)} />
              </label>

              <label className="pw-field">
                <span>最大体积速度（mm³/s）</span>
                <input type="number" min={1} max={60} step={0.5} value={maxVol} onChange={(e) => setMaxVol(e.target.value)} />
              </label>

              <label className="pw-field">
                <span>继承官方基线</span>
                <input
                  value={inherits}
                  onChange={(e) => setInherits(e.target.value)}
                  placeholder="留空则按材质自动继承"
                />
              </label>

              <label className="pw-field">
                <span>AMS 绑定 ID（可选，留空自动生成）</span>
                <input
                  value={filamentId}
                  onChange={(e) => setFilamentId(e.target.value)}
                  placeholder="如 P751d07e"
                />
              </label>
            </div>

            <div className="pw-btn-row" style={{ marginTop: 14 }}>
              <button type="submit" className="button primary" disabled={saving || !name.trim()}>
                <RefreshCw size={15} />
                {saving ? '保存中…' : editingId ? '保存修改并同步' : '创建配置并同步'}
              </button>
              <button type="button" className="button secondary" onClick={onClose}>
                完成关闭
              </button>
            </div>
          </form>
        </div>
      </section>
    </div>
  );
}
