import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  RefreshCw,
  Plus,
  Package,
  Droplets,
  Thermometer,
  Trash2,
  RotateCcw,
  SlidersHorizontal,
  MinusCircle,
  CheckCircle2,
  AlertCircle,
  Box,
  Layers3,
  Search,
  X,
  Archive,
  PackageOpen,
  GripVertical,
  ChevronDown,
  Check,
} from 'lucide-react';
import { requestJson } from './request-json';
import CustomFilamentModal from './CustomFilamentModal';
import './filament-library.css';

const COLOR_CATEGORIES = [
  {
    id: 'neutral',
    label: '黑白灰',
    colors: [
      { name: '玉石白', hex: '#FFFFFF' },
      { name: '象牙白', hex: '#EAE3D2' },
      { name: '暖米白', hex: '#F5EBD6' },
      { name: '浅银灰', hex: '#D1D5DB' },
      { name: '金属银', hex: '#9CA3AF', bg: 'linear-gradient(135deg, #E5E7EB 0%, #9CA3AF 55%, #6B7280 100%)' },
      { name: '深空灰', hex: '#64748B' },
      { name: '炭黑', hex: '#1F2329' },
      { name: '哑光黑', hex: '#111317' },
    ],
  },
  {
    id: 'warm',
    label: '红橙粉',
    colors: [
      { name: '烈焰红', hex: '#F72323' },
      { name: '中国红', hex: '#D92626' },
      { name: '绯红', hex: '#B91C1C' },
      { name: '酒红', hex: '#7F1D1D' },
      { name: '砖红', hex: '#B85042' },
      { name: '活力橙', hex: '#F97316' },
      { name: '南瓜橙', hex: '#EA580C' },
      { name: '蜜桃粉', hex: '#FDA4AF' },
      { name: '珊瑚粉', hex: '#FB7185' },
      { name: '樱花粉', hex: '#F472B6' },
      { name: '玫红', hex: '#DB2777' },
    ],
  },
  {
    id: 'earth',
    label: '黄棕金',
    colors: [
      { name: '奶油黄', hex: '#FDE68A' },
      { name: '柠檬黄', hex: '#FACC15' },
      { name: '向日葵黄', hex: '#EAB308' },
      { name: '丝绸金', hex: '#D4A838', bg: 'linear-gradient(135deg, #FDE68A 0%, #D4A838 55%, #926B1B 100%)' },
      { name: '香槟金', hex: '#D8C18D', bg: 'linear-gradient(135deg, #F5ECD7 0%, #D8C18D 60%, #A98E55 100%)' },
      { name: '古铜金', hex: '#B47B38', bg: 'linear-gradient(135deg, #E2B072 0%, #B47B38 58%, #74491A 100%)' },
      { name: '玫瑰金', hex: '#D49A9A', bg: 'linear-gradient(135deg, #F3D1D1 0%, #D49A9A 58%, #9C6262 100%)' },
      { name: '浅杏肤色', hex: '#EBC8A4' },
      { name: '奶茶棕', hex: '#B58963' },
      { name: '木纹棕', hex: '#9C6B3F' },
      { name: '巧克力棕', hex: '#5C3A21' },
    ],
  },
  {
    id: 'green',
    label: '绿青',
    colors: [
      { name: '嫩芽绿', hex: '#84CC16' },
      { name: '草绿', hex: '#22C55E' },
      { name: '拓竹绿', hex: '#00AE42' },
      { name: '抹茶绿', hex: '#6B9E78' },
      { name: '军绿', hex: '#4D6344' },
      { name: '森林绿', hex: '#166534' },
      { name: '薄荷青', hex: '#2DD4BF' },
      { name: '蒂芙尼青', hex: '#14B8A6' },
      { name: '湖水青', hex: '#0891B2' },
    ],
  },
  {
    id: 'cool',
    label: '蓝紫',
    colors: [
      { name: '冰川蓝', hex: '#7DD3FC' },
      { name: '天空蓝', hex: '#38BDF8' },
      { name: '海洋蓝', hex: '#0284C7' },
      { name: '钴蓝', hex: '#2850E0' },
      { name: '宝石蓝', hex: '#1D4ED8' },
      { name: '午夜蓝', hex: '#1E2952' },
      { name: '丁香紫', hex: '#C4B5FD' },
      { name: '薰衣草紫', hex: '#8B5CF6' },
      { name: '葡萄紫', hex: '#7C3AED' },
      { name: '丝绸紫罗兰', hex: '#9333EA', bg: 'linear-gradient(135deg, #D8B4FE 0%, #9333EA 55%, #581C87 100%)' },
    ],
  },
  {
    id: 'special',
    label: '特效',
    colors: [
      { name: '透明本色', hex: '#E8EEF2', bg: 'repeating-conic-gradient(#e2e8f0 0% 25%, #ffffff 0% 50%) 50% / 10px 10px' },
      { name: '透明冰蓝', hex: '#60A5FA', bg: 'radial-gradient(circle at 35% 35%, #EFF6FF, #60A5FA 65%, #2563EB)' },
      { name: '透明翠绿', hex: '#34D399', bg: 'radial-gradient(circle at 35% 35%, #ECFDF5, #34D399 65%, #059669)' },
      { name: '夜光绿', hex: '#A3E635', bg: 'radial-gradient(circle at 35% 35%, #ECFCCB, #A3E635 60%, #65A30D)' },
      { name: '大理石白', hex: '#D6D3CD', bg: 'radial-gradient(circle at 28% 30%, #F5F5F4, #D6D3CD 60%, #A8A29E)' },
      { name: '星空闪黑', hex: '#2A303C', bg: 'radial-gradient(circle at 30% 30%, #64748B, #2A303C 55%, #0F172A)' },
      { name: '丝绸红金双色', hex: '#D94626', bg: 'linear-gradient(135deg, #EF4444 0%, #EF4444 48%, #F59E0B 52%, #FDE047 100%)' },
      { name: '丝绸蓝紫双色', hex: '#5B4CE6', bg: 'linear-gradient(135deg, #38BDF8 0%, #3B82F6 48%, #9333EA 52%, #C084FC 100%)' },
      { name: '丝绸青绿双色', hex: '#10B981', bg: 'linear-gradient(135deg, #22C55E 0%, #10B981 48%, #0EA5E9 52%, #38BDF8 100%)' },
      { name: '丝绸彩虹', hex: '#EC4899', bg: 'conic-gradient(#EF4444, #F59E0B, #22C55E, #3B82F6, #A855F7, #EC4899, #EF4444)' },
    ],
  },
];

const PRESET_COLORS = COLOR_CATEGORIES.flatMap((cat) => cat.colors);

function FilamentColorPalette({ colorHex, colorName, usedColors = [], onPick, compact = false }) {
  const [tab, setTab] = useState('all');
  const normHex = (colorHex || '#94A3B8').toUpperCase();

  const items = useMemo(() => {
    if (tab === 'used') return usedColors;
    if (tab === 'all') return PRESET_COLORS;
    return COLOR_CATEGORIES.find((c) => c.id === tab)?.colors || PRESET_COLORS;
  }, [tab, usedColors]);

  const showLabels = tab !== 'all';

  return (
    <div className={`fl-palette-panel ${compact ? 'is-compact' : ''}`}>
      <div className="fl-palette-head">
        <div className="fl-palette-tabs" role="tablist" aria-label="色系分类">
          <button type="button" className={tab === 'all' ? 'active' : ''} onClick={() => setTab('all')}>
            全部 ({PRESET_COLORS.length})
          </button>
          {usedColors.length > 0 && (
            <button type="button" className={tab === 'used' ? 'active' : ''} onClick={() => setTab('used')}>
              已用 ({usedColors.length})
            </button>
          )}
          {COLOR_CATEGORIES.map((cat) => (
            <button
              key={cat.id}
              type="button"
              className={tab === cat.id ? 'active' : ''}
              onClick={() => setTab(cat.id)}
            >
              {cat.label}
            </button>
          ))}
        </div>

        <label className="fl-color-picker" title="点击自由取色">
          <input
            type="color"
            value={/^#[0-9A-F]{6}$/.test(normHex) ? normHex : '#94A3B8'}
            onChange={(e) => onPick(e.target.value.toUpperCase(), null)}
          />
          <span>取色器</span>
          <code className="fl-color-hex-code">{normHex}</code>
        </label>
      </div>

      <div className={`fl-palette-swatches ${showLabels ? 'with-labels' : ''}`}>
        {items.map((c, idx) => {
          const hex = (c.hex || '#94A3B8').toUpperCase();
          const selected = normHex === hex && (!colorName || colorName === c.name || tab === 'all');
          return showLabels ? (
            <button
              key={`${c.name}-${hex}-${idx}`}
              type="button"
              className={`fl-swatch-chip ${selected ? 'selected' : ''}`}
              title={`${c.name} (${hex})`}
              onClick={() => onPick(hex, c.name)}
            >
              <span className="fl-swatch-chip-dot" style={{ background: c.bg || hex }} />
              <span>{c.name}</span>
            </button>
          ) : (
            <button
              key={`${c.name}-${hex}-${idx}`}
              type="button"
              className={`fl-palette-dot ${selected ? 'selected' : ''}`}
              style={{ background: c.bg || hex }}
              title={`${c.name} (${hex})`}
              aria-label={c.name}
              onClick={() => onPick(hex, c.name)}
            />
          );
        })}
      </div>
    </div>
  );
}

const MATERIAL_OPTIONS = ['PLA', 'PETG', 'TPU', 'ABS', 'ASA', 'PA', 'PC', 'PVA', 'PET', 'HIPS', 'Support'];

const PRESET_BRANDS = ['Bambu Lab', 'JAYO', 'CAILAB', 'SUNLU 三绿', 'eSUN 易生', 'TINMORRY 天瑞', 'Polymaker', 'Kexcelled'];

const PRESET_SUBTYPES_BY_MATERIAL = {
  PLA: ['Basic', 'Matte', 'PLA+', 'Silk', 'Silk+', 'Lite', 'High Speed', 'Sparkle', 'Marble', 'Wood', 'CF', 'Glow', 'Translucent'],
  PETG: ['Basic', 'HF', 'Translucent', 'Matte', 'CF'],
  TPU: ['95A', '95A HF', '90A', '85A', 'AMS', 'Air'],
  ABS: ['Basic', 'GF', 'CF'],
  ASA: ['Basic', 'Aero', 'CF'],
  PA: ['PAHT-CF', 'PA6-CF', 'PA6-GF', 'PA-CF'],
  PC: ['Basic', 'FR'],
  PVA: ['Basic'],
  PET: ['Basic', 'CF', 'GF'],
  HIPS: ['Basic'],
  Support: ['For PLA', 'For PLA/PETG', 'For PA/PET', 'W'],
  _default: ['Basic', 'Matte', 'Silk', 'CF', 'GF', 'HF'],
};

const MATERIAL_STORAGE_KEY = 'ai3dlab.filament.custom_materials';
const BRAND_STORAGE_KEY = 'ai3dlab.filament.custom_brands';
const SUBTYPE_STORAGE_KEY = 'ai3dlab.filament.custom_subtypes';

function readStoredList(key) {
  try {
    const raw = window.localStorage.getItem(key);
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed.map((v) => String(v || '').trim()).filter(Boolean) : [];
  } catch {
    return [];
  }
}

function writeStoredList(key, items) {
  try {
    window.localStorage.setItem(key, JSON.stringify(items.slice(0, 80)));
  } catch {
    // ignore storage errors in restricted contexts
  }
}

const BOX_KIND_OPTIONS = [
  { value: 'drybox', label: '密封防潮箱' },
  { value: 'unopened_stock', label: '未拆封库存货架/箱' },
  { value: 'cabinet', label: '耗材展示柜' },
  { value: 'shelf', label: '桌面料架' },
];

function CreatableDropdown({
  value,
  onChange,
  options = [],
  onAddOption,
  placeholder = '请选择或添加',
  addPlaceholder = '搜索或输入新项后回车添加…',
  allowEmpty = false,
  emptyLabel = '不填 / 留空',
  creatable = true,
  searchable = true,
  openUp = false,
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState('');
  const wrapRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const onDocDown = (e) => {
      if (wrapRef.current && !wrapRef.current.contains(e.target)) {
        setOpen(false);
        setDraft('');
      }
    };
    const onKey = (e) => {
      if (e.key === 'Escape') {
        setOpen(false);
        setDraft('');
      }
    };
    document.addEventListener('mousedown', onDocDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDocDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  useEffect(() => {
    if (open && searchable) {
      requestAnimationFrame(() => inputRef.current?.focus());
    }
  }, [open, searchable]);

  const optLabel = (opt) => String(opt.label ?? opt.value ?? '');
  const trimmed = draft.trim();
  const filtered = useMemo(() => {
    if (!searchable || !trimmed) return options;
    const q = trimmed.toLowerCase();
    return options.filter(
      (o) => optLabel(o).toLowerCase().includes(q) || String(o.value ?? '').toLowerCase().includes(q),
    );
  }, [options, searchable, trimmed]);

  const exactMatch = useMemo(() => {
    if (!creatable || !trimmed) return true;
    const q = trimmed.toLowerCase();
    return options.some((o) => String(o.value ?? '').toLowerCase() === q || optLabel(o).toLowerCase() === q);
  }, [options, creatable, trimmed]);

  const selectedOption = useMemo(() => {
    const valStr = String(value ?? '');
    return options.find((o) => String(o.value ?? '') === valStr) ||
      options.find((o) => String(o.value ?? '').toLowerCase() === valStr.toLowerCase());
  }, [options, value]);

  const displayText = selectedOption ? optLabel(selectedOption) : String(value || '');

  function selectValue(next) {
    onChange(next);
    setOpen(false);
    setDraft('');
  }

  function commitCreate() {
    if (!creatable || !trimmed) return;
    const existing = options.find((o) => String(o.value ?? '').toLowerCase() === trimmed.toLowerCase());
    if (existing) {
      selectValue(existing.value);
      return;
    }
    onAddOption?.(trimmed);
    selectValue(trimmed);
  }

  return (
    <div className={`fl-combo ${open ? 'is-open' : ''} ${openUp ? 'is-up' : ''}`} ref={wrapRef}>
      <button
        type="button"
        className={`fl-combo-trigger ${displayText ? '' : 'is-placeholder'}`}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <span className="fl-combo-value">{displayText || placeholder}</span>
        <ChevronDown size={16} className="fl-combo-chevron" />
      </button>

      {open && (
        <div className="fl-combo-menu" role="listbox">
          {searchable && (
            <div className="fl-combo-search-row">
              <input
                ref={inputRef}
                type="text"
                className="fl-combo-input"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault();
                    if (creatable && trimmed) {
                      commitCreate();
                    } else if (filtered.length > 0) {
                      selectValue(filtered[0].value);
                    }
                  }
                }}
                placeholder={addPlaceholder}
              />
              {creatable && trimmed && !exactMatch && (
                <button type="button" className="fl-combo-add-btn" onClick={commitCreate}>
                  <Plus size={14} /> 添加
                </button>
              )}
            </div>
          )}

          <div className="fl-combo-list">
            {creatable && trimmed && !exactMatch && (
              <button type="button" className="fl-combo-option is-create" onClick={commitCreate}>
                <Plus size={14} />
                <span>添加并使用「{trimmed}」</span>
              </button>
            )}
            {allowEmpty && !trimmed && (
              <button
                type="button"
                className={`fl-combo-option ${!value ? 'is-selected' : ''}`}
                onClick={() => selectValue('')}
              >
                <span className="muted">{emptyLabel}</span>
                {!value && <Check size={14} />}
              </button>
            )}
            {filtered.map((opt) => {
              const selected =
                String(value ?? '') === String(opt.value ?? '') ||
                (value && String(value).toLowerCase() === String(opt.value ?? '').toLowerCase());
              return (
                <button
                  key={`${opt.value}`}
                  type="button"
                  className={`fl-combo-option ${selected ? 'is-selected' : ''}`}
                  onClick={() => selectValue(opt.value)}
                >
                  <span className="fl-combo-opt-text">{optLabel(opt)}</span>
                  <span className="fl-combo-opt-right">
                    {opt.badge && <em className={`fl-combo-badge ${opt.badgeTone || ''}`}>{opt.badge}</em>}
                    {selected && <Check size={14} />}
                  </span>
                </button>
              );
            })}
            {filtered.length === 0 && (!creatable || !trimmed) && (
              <div className="fl-combo-empty">{creatable ? '暂无可选项，请在上方输入添加' : '无匹配选项'}</div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

const SOURCE_LABELS = {
  ams_rfid: 'AMS RFID 自动读取',
  weighed: '实称 / 手动校准',
  usage_deducted: '按使用消耗自动扣减',
  manual_estimate: '手动估算',
  unknown: '第三方料卷 · 未测余量',
};

function clamp(v, lo, hi) {
  return Math.max(lo, Math.min(hi, v));
}

function shadeHex(hex, factor) {
  const clean = (hex || '#94A3B8').replace('#', '');
  if (clean.length < 6) return '#64748B';
  const r = clamp(Math.round(parseInt(clean.slice(0, 2), 16) * factor), 0, 255);
  const g = clamp(Math.round(parseInt(clean.slice(2, 4), 16) * factor), 0, 255);
  const b = clamp(Math.round(parseInt(clean.slice(4, 6), 16) * factor), 0, 255);
  return `#${r.toString(16).padStart(2, '0')}${g.toString(16).padStart(2, '0')}${b.toString(16).padStart(2, '0')}`;
}

function liftHex(hex, amount) {
  const clean = (hex || '#94A3B8').replace('#', '');
  if (clean.length < 6) return '#CBD5E1';
  const r = clamp(Math.round(parseInt(clean.slice(0, 2), 16) + (255 - parseInt(clean.slice(0, 2), 16)) * amount), 0, 255);
  const g = clamp(Math.round(parseInt(clean.slice(2, 4), 16) + (255 - parseInt(clean.slice(2, 4), 16)) * amount), 0, 255);
  const b = clamp(Math.round(parseInt(clean.slice(4, 6), 16) + (255 - parseInt(clean.slice(4, 6), 16)) * amount), 0, 255);
  return `#${r.toString(16).padStart(2, '0')}${g.toString(16).padStart(2, '0')}${b.toString(16).padStart(2, '0')}`;
}

let _cachedCsrfToken = '';

async function writeLib(url, method, body) {
  const sendWithToken = async (token) =>
    requestJson(url, {
      method,
      headers: {
        'Content-Type': 'application/json',
        'X-PrintLab-CSRF': token,
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });

  if (!_cachedCsrfToken) {
    const session = await requestJson('/api/prepared/session');
    _cachedCsrfToken = session.csrf_token || '';
  }
  try {
    return await sendWithToken(_cachedCsrfToken);
  } catch (err) {
    if (String(err?.message || '').includes('403') || String(err?.message || '').includes('CSRF')) {
      const session = await requestJson('/api/prepared/session');
      _cachedCsrfToken = session.csrf_token || '';
      return sendWithToken(_cachedCsrfToken);
    }
    throw err;
  }
}

function fmtTime(t) {
  if (!t) return '尚未同步';
  const d = new Date(t);
  return Number.isNaN(+d) ? '未知' : d.toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

/**
 * Skeuomorphic 3D-like filament spool SVG.
 * Winding thickness dynamically reflects remaining percentage; empty spools show bare core + stamp.
 */
export function SpoolSVG({ colorHex = '#94A3B8', percent = null, isEmpty = false, isUnopened = false, size = 104, uid = 'sp' }) {
  const safeId = uid.replace(/[^a-zA-Z0-9_-]/g, '');
  const baseColor = colorHex || '#94A3B8';
  const lightColor = liftHex(baseColor, 0.32);
  const darkColor = shadeHex(baseColor, 0.62);
  const grooveColor = shadeHex(baseColor, 0.78);

  const effectivePct = isEmpty ? 0 : isUnopened ? 100 : percent == null ? 68 : clamp(percent, 4, 100);
  const innerCoreR = 22;
  const maxFilR = 46;
  const filR = isEmpty ? 0 : innerCoreR + ((maxFilR - innerCoreR) * effectivePct) / 100;

  const strandRings = [];
  if (!isEmpty && filR > innerCoreR + 2) {
    for (let r = innerCoreR + 3; r < filR - 1; r += 3.2) {
      strandRings.push(r);
    }
  }

  return (
    <svg
      className={`spool-svg ${isEmpty ? 'is-empty' : ''}`}
      width={size}
      height={size}
      viewBox="0 0 120 120"
      role="img"
      aria-label={isEmpty ? '空料盘' : `耗材料盘 ${percent != null ? `${percent}%` : '余量未测'}`}
    >
      <defs>
        <radialGradient id={`fil-${safeId}`} cx="36%" cy="32%" r="68%">
          <stop offset="0%" stopColor={lightColor} />
          <stop offset="52%" stopColor={baseColor} />
          <stop offset="100%" stopColor={darkColor} />
        </radialGradient>
        <radialGradient id={`flange-${safeId}`} cx="32%" cy="28%" r="72%">
          <stop offset="0%" stopColor="#e2e8f0" stopOpacity="0.48" />
          <stop offset="55%" stopColor="#94a3b8" stopOpacity="0.22" />
          <stop offset="100%" stopColor="#334155" stopOpacity="0.42" />
        </radialGradient>
        <radialGradient id={`core-${safeId}`} cx="40%" cy="35%" r="65%">
          <stop offset="0%" stopColor="#64748b" />
          <stop offset="100%" stopColor="#1e293b" />
        </radialGradient>
        <filter id={`sh-${safeId}`} x="-20%" y="-20%" width="140%" height="140%">
          <feDropShadow dx="0" dy="5" stdDeviation="4" floodColor="#0f172a" floodOpacity="0.24" />
        </filter>
      </defs>

      {/* Soft physical drop shadow */}
      <ellipse cx="60" cy="110" rx="38" ry="6" fill="rgba(15,23,42,0.16)" />

      <g filter={`url(#sh-${safeId})`}>
        {/* Back flange disk */}
        <circle cx="60" cy="58" r="50" fill="#1e293b" stroke="#475569" strokeWidth="1.6" />
        <circle cx="60" cy="58" r="47.5" fill="none" stroke="rgba(255,255,255,0.16)" strokeWidth="1" />

        {/* Empty spool inner rib texture */}
        <circle cx="60" cy="58" r="46" fill="#0f172a" opacity="0.55" />

        {/* Wound filament mass (radius scales with remaining %) */}
        {!isEmpty && filR > innerCoreR && (
          <g>
            <circle cx="60" cy="58" r={filR} fill={`url(#fil-${safeId})`} />
            {strandRings.map((r, idx) => (
              <circle
                key={idx}
                cx="60"
                cy="58"
                r={r}
                fill="none"
                stroke={grooveColor}
                strokeWidth="0.9"
                strokeOpacity="0.45"
              />
            ))}
            {/* Specular sheen arc */}
            <path
              d={`M ${60 - filR * 0.65} ${58 - filR * 0.52} A ${filR * 0.85} ${filR * 0.85} 0 0 1 ${60 + filR * 0.55} ${58 - filR * 0.62}`}
              fill="none"
              stroke="rgba(255,255,255,0.45)"
              strokeWidth="2.6"
              strokeLinecap="round"
            />
            {percent == null && (
              <circle
                cx="60"
                cy="58"
                r={filR}
                fill="none"
                stroke="rgba(255,255,255,0.75)"
                strokeWidth="1.4"
                strokeDasharray="4 4"
              />
            )}
          </g>
        )}

        {/* Translucent front Bambu-style flange with 6 radial cutouts */}
        <circle cx="60" cy="58" r="49" fill={`url(#flange-${safeId})`} stroke="rgba(255,255,255,0.45)" strokeWidth="1.2" />
        {[0, 60, 120, 180, 240, 300].map((deg) => (
          <g key={deg} transform={`rotate(${deg} 60 58)`}>
            <rect
              x="55"
              y="14"
              width="10"
              height="16"
              rx="5"
              fill={isEmpty ? '#334155' : 'none'}
              fillOpacity={isEmpty ? '0.6' : '0'}
              stroke="rgba(255,255,255,0.42)"
              strokeWidth="1.1"
            />
          </g>
        ))}

        {/* Center spool hub & spindle bore */}
        <circle cx="60" cy="58" r={innerCoreR} fill={`url(#core-${safeId})`} stroke="#94a3b8" strokeWidth="1.5" />
        <circle cx="60" cy="58" r="14.5" fill="#0f172a" stroke="#475569" strokeWidth="1.2" />
        <circle cx="60" cy="58" r="11" fill="var(--panel-solid, #ffffff)" />
      </g>

      {/* Vacuum-sealed translucent wrap for unopened stock */}
      {isUnopened && !isEmpty && (
        <g>
          <rect
            x="7"
            y="6"
            width="106"
            height="104"
            rx="14"
            fill="rgba(186, 230, 253, 0.22)"
            stroke="rgba(14, 165, 233, 0.65)"
            strokeWidth="1.6"
            strokeDasharray="4 2"
          />
          <path d="M18 16 L46 16 L18 44 Z" fill="rgba(255,255,255,0.45)" />
          <path d="M98 96 L72 96 L98 70 Z" fill="rgba(255,255,255,0.28)" />
          <rect x="64" y="10" width="46" height="19" rx="9" fill="#0284c7" stroke="#fff" strokeWidth="1.2" />
          <text x="87" y="23" textAnchor="middle" fill="#fff" fontSize="10.5" fontWeight="700">
            未拆封
          </text>
        </g>
      )}

      {/* Empty spool badge stamp */}
      {isEmpty && (
        <g transform="rotate(-14 60 58)">
          <rect x="28" y="45" width="64" height="26" rx="6" fill="rgba(245,158,11,0.92)" stroke="#fff" strokeWidth="1.5" />
          <text x="60" y="63" textAnchor="middle" fill="#fff" fontSize="13" fontWeight="700">
            空盘
          </text>
        </g>
      )}
    </svg>
  );
}

export default function FilamentLibrary({ compact = false, onSynced }) {
  const [lib, setLib] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [noticeTone, setNoticeTone] = useState('ok'); // 'ok' | 'warn'
  const [busy, setBusy] = useState('');

  const [viewMode, setViewMode] = useState('boxes'); // 'boxes' | 'materials'
  const [matFilter, setMatFilter] = useState('all'); // 'all' | 'empty' | 'PLA' | ...
  const [query, setQuery] = useState('');

  // Modals
  const [addOpen, setAddOpen] = useState(false);
  const [boxOpen, setBoxOpen] = useState(false);
  const [editBox, setEditBox] = useState(null);
  const [editBoxForm, setEditBoxForm] = useState({ name: '', kind: 'drybox', capacity: 6, description: '' });
  const [customConfigOpen, setCustomConfigOpen] = useState(false);
  const [editSpool, setEditSpool] = useState(null);
  const [useSpool, setUseSpool] = useState(null);
  const [unsealSpool, setUnsealSpool] = useState(null);
  const [unsealBoxId, setUnsealBoxId] = useState('box-dry-a');
  const [confirmDeleteId, setConfirmDeleteId] = useState('');
  const [draggingSpoolId, setDraggingSpoolId] = useState('');
  const [dragOverBoxId, setDragOverBoxId] = useState('');
  const [dragOverAmsKey, setDragOverAmsKey] = useState('');
  const [customProfiles, setCustomProfiles] = useState([]);
  const [customMaterials, setCustomMaterials] = useState(() => readStoredList(MATERIAL_STORAGE_KEY));
  const [customBrands, setCustomBrands] = useState(() => readStoredList(BRAND_STORAGE_KEY));
  const [customSubtypes, setCustomSubtypes] = useState(() => readStoredList(SUBTYPE_STORAGE_KEY));

  function rememberMaterial(name) {
    const clean = String(name || '').trim();
    if (!clean) return;
    setCustomMaterials((prev) => {
      if (prev.some((x) => x.toLowerCase() === clean.toLowerCase())) return prev;
      const next = [clean, ...prev];
      writeStoredList(MATERIAL_STORAGE_KEY, next);
      return next;
    });
  }

  function rememberBrand(name) {
    const clean = String(name || '').trim();
    if (!clean) return;
    setCustomBrands((prev) => {
      if (prev.some((x) => x.toLowerCase() === clean.toLowerCase())) return prev;
      const next = [clean, ...prev];
      writeStoredList(BRAND_STORAGE_KEY, next);
      return next;
    });
  }

  function rememberSubtype(name) {
    const clean = String(name || '').trim();
    if (!clean) return;
    setCustomSubtypes((prev) => {
      if (prev.some((x) => x.toLowerCase() === clean.toLowerCase())) return prev;
      const next = [clean, ...prev];
      writeStoredList(SUBTYPE_STORAGE_KEY, next);
      return next;
    });
  }

  // Add spool form
  const [newForm, setNewForm] = useState({
    material: 'PLA',
    subtype: 'Basic',
    brand: 'Bambu Lab',
    color_hex: '#F72323',
    color_name: '烈焰红',
    box_id: 'box-dry-a',
    nominal_weight_g: 1000,
    remaining_grams: 1000,
    slicer_profile: '',
    notes: '',
  });

  // Add box form
  const [boxForm, setBoxForm] = useState({ name: '', kind: 'drybox', capacity: 6, description: '' });

  // Usage deduction form
  const [useGrams, setUseGrams] = useState('');
  const [useNote, setUseNote] = useState('');

  // Edit spool form
  const [editForm, setEditForm] = useState(null);

  async function load() {
    try {
      const [data, slicerRes] = await Promise.all([
        requestJson('/api/materials/library'),
        requestJson('/api/workflow/slicer/filaments').catch(() => null),
      ]);
      setLib(data);
      if (slicerRes) {
        const list = Array.isArray(slicerRes.custom_presets)
          ? slicerRes.custom_presets
          : Array.isArray(slicerRes.filaments)
            ? slicerRes.filaments
            : [];
        setCustomProfiles(list);
      }
      setError('');
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    window.addEventListener('printlab:refresh', load);
    return () => window.removeEventListener('printlab:refresh', load);
  }, []);

  async function handleSyncAms() {
    if (busy) return;
    setBusy('sync');
    setError('');
    setNotice('');
    try {
      const res = await writeLib('/api/materials/library/sync-ams', 'POST', {});
      setLib(res.library);
      const s = res.sync || {};
      const parts = [];
      if (s.added?.length) parts.push(`新入库 ${s.added.length} 卷`);
      if (s.updated?.length) parts.push(`更新 ${s.updated.length} 卷`);
      if (s.emptied?.length) parts.push(`转空盘 ${s.emptied.length} 卷`);
      if (s.unloaded?.length) parts.push(`卸下归盒 ${s.unloaded.length} 卷`);
      setNotice(parts.length ? `AMS 同步完成：${parts.join('，')}。` : 'AMS 同步完成，当前装料与耗材库已一致。');
      await onSynced?.();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleAddSpool(e) {
    e.preventDefault();
    if (busy) return;
    setBusy('add');
    setError('');
    try {
      const boxObj = boxes.find((b) => b.id === newForm.box_id);
      const isUnopened = boxObj?.kind === 'unopened_stock';
      const res = await writeLib('/api/materials/library/spools', 'POST', {
        ...newForm,
        unopened: isUnopened,
        nominal_weight_g: Number(newForm.nominal_weight_g) || 1000,
        remaining_grams: isUnopened ? Number(newForm.nominal_weight_g) || 1000 : Number(newForm.remaining_grams),
      });
      rememberMaterial(newForm.material);
      rememberBrand(newForm.brand);
      rememberSubtype(newForm.subtype);
      setLib(res.library);
      setAddOpen(false);
      setNotice(isUnopened ? `已登记未拆封库存「${res.spool.name}」（${res.spool.id}）。` : `已入库新耗材「${res.spool.name}」（${res.spool.id}）。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleAddBox(e) {
    e.preventDefault();
    if (busy || !boxForm.name.trim()) return;
    setBusy('box');
    setError('');
    try {
      const res = await writeLib('/api/materials/library/boxes', 'POST', {
        ...boxForm,
        name: boxForm.name.trim(),
        capacity: Number(boxForm.capacity) || 6,
      });
      setLib(res.library);
      setBoxForm({ name: '', kind: 'drybox', capacity: 6, description: '' });
      setBoxOpen(false);
      setNotice(`已新建收纳盒「${res.box.name}」。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  function openEditBoxModal(box) {
    setEditBox(box);
    setEditBoxForm({
      name: box.name || '',
      kind: ['drybox', 'unopened_stock', 'shelf', 'cabinet'].includes(box.kind) ? box.kind : 'drybox',
      capacity: box.capacity || 6,
      description: box.description || '',
    });
  }

  async function handleUpdateBox(e) {
    e.preventDefault();
    if (!editBox || busy || !editBoxForm.name.trim()) return;
    setBusy(`editbox:${editBox.id}`);
    setError('');
    try {
      const payload = {
        name: editBoxForm.name.trim(),
        description: editBoxForm.description || '',
      };
      if (editBox.kind !== 'ams') {
        payload.capacity = Number(editBoxForm.capacity) || 6;
      }
      if (!['ams', 'empty_bin'].includes(editBox.kind)) {
        payload.kind = editBoxForm.kind;
      }
      const res = await writeLib(`/api/materials/library/boxes/${encodeURIComponent(editBox.id)}`, 'PATCH', payload);
      setLib(res.library);
      setEditBox(null);
      setNoticeTone('ok');
      setNotice(`已更新收纳盒「${res.box.name}」。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleDeleteBox(boxId) {
    if (busy) return;
    setBusy(`delbox:${boxId}`);
    setError('');
    try {
      const res = await writeLib(`/api/materials/library/boxes/${encodeURIComponent(boxId)}`, 'DELETE');
      setLib(res.library);
      setNoticeTone('ok');
      setNotice('已删除空收纳盒。');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleLogUse(e) {
    e.preventDefault();
    if (!useSpool || busy) return;
    setBusy('use');
    setError('');
    try {
      const res = await writeLib(`/api/materials/library/spools/${encodeURIComponent(useSpool.id)}/use`, 'POST', {
        used_grams: Number(useGrams),
        note: useNote.trim(),
      });
      setLib(res.library);
      setUseSpool(null);
      setUseGrams('');
      setUseNote('');
      setNotice(
        res.spool.status === 'empty_spool'
          ? `「${res.spool.name}」已用完，已保留空盘在「空盘待处理区」等你决定是否删除。`
          : `已记录消耗，「${res.spool.name}」当前剩余 ${res.spool.remaining_grams} g（${res.spool.remaining_percent}%）。`,
      );
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  function openEditModal(sp) {
    setEditSpool(sp);
    setEditForm({
      name: sp.name || '',
      brand: sp.brand || '',
      material: sp.material || 'PLA',
      subtype: sp.subtype || '',
      color_hex: sp.color_hex || '#94A3B8',
      color_name: sp.color_name || '',
      box_id: sp.box_id || 'box-dry-a',
      nominal_weight_g: sp.nominal_weight_g ?? 1000,
      remaining_grams: sp.remaining_grams ?? '',
      slicer_profile: sp.slicer_profile || '',
      notes: sp.notes || '',
    });
  }

  async function handleSaveEdit(e) {
    e.preventDefault();
    if (!editSpool || !editForm || busy) return;
    setBusy('edit');
    setError('');
    try {
      const payload = {
        name: editForm.name,
        brand: editForm.brand,
        material: editForm.material,
        subtype: editForm.subtype,
        color_hex: editForm.color_hex,
        color_name: editForm.color_name,
        box_id: editForm.box_id,
        nominal_weight_g: Number(editForm.nominal_weight_g) || 1000,
        slicer_profile: editForm.slicer_profile || '',
        notes: editForm.notes,
      };
      if (editForm.remaining_grams !== '' && editForm.remaining_grams != null) {
        payload.remaining_grams = Number(editForm.remaining_grams);
      }
      const res = await writeLib(`/api/materials/library/spools/${encodeURIComponent(editSpool.id)}`, 'PATCH', payload);
      rememberMaterial(payload.material);
      rememberBrand(payload.brand);
      rememberSubtype(payload.subtype);
      setLib(res.library);
      setEditSpool(null);
      setNotice(`已更新「${res.spool.name}」的信息与余量。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleMarkEmpty(sp) {
    if (busy) return;
    setBusy(`empty:${sp.id}`);
    setError('');
    try {
      const res = await writeLib(`/api/materials/library/spools/${encodeURIComponent(sp.id)}/mark-empty`, 'POST', {});
      setLib(res.library);
      setNotice(`「${sp.name}」已标记为用完，空盘已保留在「空盘待处理区」。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleUnseal(e) {
    e.preventDefault();
    if (!unsealSpool || busy) return;
    setBusy(`unseal:${unsealSpool.id}`);
    setError('');
    try {
      const res = await writeLib(`/api/materials/library/spools/${encodeURIComponent(unsealSpool.id)}/unseal`, 'POST', {
        box_id: unsealBoxId || 'box-dry-a',
      });
      setLib(res.library);
      setUnsealSpool(null);
      setNotice(`「${res.spool.name}」已拆封启封并移入目标收纳盒。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleRefill(sp) {
    if (busy) return;
    setBusy(`refill:${sp.id}`);
    setError('');
    try {
      const res = await writeLib(`/api/materials/library/spools/${encodeURIComponent(sp.id)}/refill`, 'POST', {});
      setLib(res.library);
      setNotice(`已为「${sp.name}」补充满卷（${res.spool.nominal_weight_g}g）并移回收纳盒。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleDeleteSpool(sp) {
    if (busy) return;
    setBusy(`del:${sp.id}`);
    setError('');
    try {
      const res = await writeLib(`/api/materials/library/spools/${encodeURIComponent(sp.id)}`, 'DELETE');
      setLib(res.library);
      setConfirmDeleteId('');
      setNotice(`已删除空盘「${sp.name}」（${sp.id}）。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  const spools = lib?.spools || [];
  const boxes = lib?.boxes || [];

  const usedColorOptions = useMemo(() => {
    const seen = new Set();
    const out = [];
    for (const sp of spools) {
      const hex = String(sp.color_hex || '').trim().toUpperCase();
      if (!/^#[0-9A-F]{6}$/.test(hex)) continue;
      const name = String(sp.color_name || hex).trim();
      const key = `${hex}|${name}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({ name, hex });
    }
    return out;
  }, [spools]);

  const materialOptions = useMemo(() => {
    const seen = new Set();
    const out = [];
    const push = (val, badge, badgeTone) => {
      const clean = String(val || '').trim();
      if (!clean || clean.toLowerCase() === 'other') return;
      const key = clean.toLowerCase();
      if (seen.has(key)) return;
      seen.add(key);
      out.push({ value: clean, badge, badgeTone });
    };
    for (const sp of spools) push(sp.material, '已用', 'used');
    for (const m of customMaterials) push(m, '自定义', 'custom');
    for (const p of customProfiles) push(p.material, '配置', 'profile');
    for (const m of MATERIAL_OPTIONS) push(m, '', '');
    return out;
  }, [spools, customMaterials, customProfiles]);

  const brandOptions = useMemo(() => {
    const seen = new Set();
    const out = [];
    const push = (val, badge, badgeTone) => {
      const clean = String(val || '').trim();
      if (!clean) return;
      const key = clean.toLowerCase();
      if (seen.has(key)) return;
      seen.add(key);
      out.push({ value: clean, badge, badgeTone });
    };
    for (const sp of spools) push(sp.brand, '已用', 'used');
    for (const b of customBrands) push(b, '自定义', 'custom');
    for (const p of customProfiles) push(p.vendor, '配置', 'profile');
    for (const b of PRESET_BRANDS) push(b, '', '');
    return out;
  }, [spools, customBrands, customProfiles]);

  const buildSubtypeOptions = (materialName) => {
    const mat = String(materialName || 'PLA').trim();
    const seen = new Set();
    const out = [];
    const push = (val, badge, badgeTone) => {
      const clean = String(val || '').trim();
      if (!clean) return;
      const key = clean.toLowerCase();
      if (seen.has(key)) return;
      seen.add(key);
      out.push({ value: clean, badge, badgeTone });
    };
    for (const sp of spools) {
      if ((sp.material || '').toLowerCase() === mat.toLowerCase()) push(sp.subtype, '已用', 'used');
    }
    for (const st of customSubtypes) push(st, '自定义', 'custom');
    for (const p of customProfiles) {
      if ((p.material || '').toLowerCase() === mat.toLowerCase()) push(p.subtype, '配置', 'profile');
    }
    for (const st of PRESET_SUBTYPES_BY_MATERIAL[mat] || PRESET_SUBTYPES_BY_MATERIAL._default) {
      push(st, '', '');
    }
    for (const sp of spools) {
      if ((sp.material || '').toLowerCase() !== mat.toLowerCase()) push(sp.subtype, '已用', 'used');
    }
    return out;
  };

  const addSubtypeOptions = useMemo(
    () => buildSubtypeOptions(newForm.material),
    [spools, customSubtypes, customProfiles, newForm.material],
  );
  const editSubtypeOptions = useMemo(
    () => buildSubtypeOptions(editForm?.material || 'PLA'),
    [spools, customSubtypes, customProfiles, editForm?.material],
  );
  const nonAmsBoxOptions = useMemo(
    () => boxes.filter((b) => b.kind !== 'ams').map((b) => ({ value: b.id, label: b.name })),
    [boxes],
  );
  const allBoxOptions = useMemo(() => boxes.map((b) => ({ value: b.id, label: b.name })), [boxes]);
  const unsealBoxOptions = useMemo(
    () => boxes.filter((b) => !['unopened_stock', 'empty_bin'].includes(b.kind)).map((b) => ({ value: b.id, label: b.name })),
    [boxes],
  );
  const profileSelectOptions = useMemo(
    () => [
      { value: '', label: '自动 / 通用配置（Generic）' },
      ...customProfiles.map((p) => ({
        value: p.id,
        label: `${p.short_name || p.id}${p.filament_id ? ` (${p.filament_id})` : ''}`,
        badge: p.nozzle_temp ? `${p.nozzle_temp}°C` : '',
        badgeTone: 'profile',
      })),
    ],
    [customProfiles],
  );
  const summary = lib?.summary || { total: 0, active: 0, unopened: 0, in_ams: 0, low: 0, empty_spools: 0, material_types: 0 };
  const defaultStorageBoxId =
    boxes.find((b) => ['drybox', 'shelf', 'cabinet'].includes(b.kind))?.id ||
    boxes.find((b) => !['ams', 'empty_bin'].includes(b.kind))?.id ||
    '';

  const filteredSpools = useMemo(() => {
    const q = query.trim().toLowerCase();
    return spools.filter((sp) => {
      if (matFilter === 'empty') {
        if (sp.status !== 'empty_spool') return false;
      } else if (matFilter === 'unopened') {
        if (sp.status !== 'unopened') return false;
      } else if (matFilter !== 'all') {
        if (sp.material !== matFilter) return false;
      }
      if (q) {
        const hay = `${sp.id} ${sp.name} ${sp.brand} ${sp.material} ${sp.subtype} ${sp.color_name} ${sp.notes}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [spools, matFilter, query]);

  const materialGroups = useMemo(() => {
    const groups = new Map();
    for (const sp of filteredSpools) {
      const k = sp.material || 'Other';
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k).push(sp);
    }
    return [...groups.entries()].sort((a, b) => b[1].length - a[1].length);
  }, [filteredSpools]);

  async function handleDropToBox(targetBox, amsSlotNumber = null) {
    const spoolId = draggingSpoolId;
    setDraggingSpoolId('');
    setDragOverBoxId('');
    setDragOverAmsKey('');
    if (!spoolId || !targetBox) return;
    const sp = spools.find((s) => s.id === spoolId);
    if (!sp) return;
    if (sp.rfid_uuid && (targetBox.kind === 'ams' || sp.ams_slot)) {
      setError('拓竹官方 RFID 料卷由芯片自动识别位置，无需手动拖放进出 AMS。');
      return;
    }
    if (targetBox.kind === 'ams') {
      if (!amsSlotNumber) return;
      if (sp.box_id === targetBox.id && sp.ams_slot?.slot_number === amsSlotNumber) return;
    } else if (sp.box_id === targetBox.id && !sp.ams_slot) {
      return;
    }

    const prevLib = lib;
    setError('');
    setNotice('');
    setNoticeTone('ok');

    // Instant optimistic UI update (0ms visual response)
    if (lib && Array.isArray(lib.spools)) {
      const amsId = Number(targetBox.ams_id || 0);
      const trayId = targetBox.kind === 'ams' ? amsSlotNumber - 1 : null;
      const targetSlotKey = targetBox.kind === 'ams' ? `${amsId}:${trayId}` : null;
      const nextSpools = lib.spools.map((item) => {
        if (item.id === spoolId) {
          if (targetBox.kind === 'ams') {
            return {
              ...item,
              box_id: targetBox.id,
              status: item.status === 'unopened' ? 'active' : item.status,
              ams_slot: {
                ams_id: amsId,
                ams_label: targetBox.name,
                tray_id: trayId,
                slot_number: amsSlotNumber,
                slot_key: targetSlotKey,
              },
            };
          }
          return {
            ...item,
            box_id: targetBox.id,
            ams_slot: null,
            status:
              targetBox.kind === 'empty_bin'
                ? 'empty_spool'
                : targetBox.kind === 'unopened_stock'
                  ? 'unopened'
                  : item.status === 'unopened'
                    ? 'active'
                    : item.status,
          };
        }
        // Optimistically return displaced third-party occupant in target AMS slot back to its drybox
        if (targetSlotKey && item.ams_slot?.slot_key === targetSlotKey && !item.rfid_uuid) {
          const hasPrev = item.previous_box_id && boxes.some((b) => b.id === item.previous_box_id && !['ams', 'empty_bin'].includes(b.kind));
          const retBox = hasPrev ? item.previous_box_id : defaultStorageBoxId || 'box-dry-a';
          return { ...item, box_id: retBox, ams_slot: null };
        }
        return item;
      });
      setLib({ ...lib, spools: nextSpools });
    }

    setBusy(`move:${spoolId}`);
    try {
      const body = { box_id: targetBox.id, push_to_printer: true };
      if (targetBox.kind === 'ams') body.ams_slot_number = amsSlotNumber;
      const res = await writeLib(`/api/materials/library/spools/${encodeURIComponent(spoolId)}/move`, 'POST', body);
      setLib(res.library);
      if (targetBox.kind === 'ams') {
        const parts = [`已将「${sp.name}」绑定至 ${targetBox.name} 槽位 ${amsSlotNumber}`];
        if (res.evicted_spool_name) parts.push(`原卷「${res.evicted_spool_name}」已退回防潮盒`);
        if (res.printer_synced) {
          setNoticeTone('ok');
          parts.push('颜色/材质/温度配置已自动写入 P1S AMS');
        } else if (res.auth_control_blocked) {
          setNoticeTone('warn');
          parts.push(
            '但 P1S 固件安全控制（84033543）拦截了远程写入 AMS 颜色：本地唯一绑定与完工自动扣料已生效，如需同步改写打印机端显示，请在 P1S 屏幕开启「局域网仅限模式 + 开发者模式」',
          );
        } else if (res.printer_sync_error) {
          setNoticeTone('warn');
          parts.push(`打印机端未写入（${res.printer_sync_error}），耗材库内绑定已保留`);
        }
        setNotice(`${parts.join('，')}。`);
      } else {
        setNoticeTone('ok');
        setNotice(`已将「${sp.name}」移入 ${targetBox.name}（保留唯一身份与剩余余量）。`);
      }
    } catch (err) {
      setLib(prevLib);
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  function renderSpoolCard(sp) {
    const isEmpty = sp.status === 'empty_spool';
    const isUnopened = sp.status === 'unopened';
    const isLow = sp.status === 'low';
    const pct = sp.remaining_percent;
    const grams = sp.remaining_grams;
    const boxObj = boxes.find((b) => b.id === sp.box_id);
    const canDrag = !sp.rfid_uuid && !isEmpty && viewMode === 'boxes' && !busy;

    return (
      <article
        className={`fl-spool-card ${isEmpty ? 'empty' : ''} ${isUnopened ? 'unopened' : ''} ${isLow ? 'low' : ''} ${sp.ams_slot ? 'in-ams' : ''} ${canDrag ? 'is-draggable' : ''} ${draggingSpoolId === sp.id ? 'is-dragging' : ''}`}
        key={sp.id}
        draggable={canDrag}
        onDragStart={(e) => {
          if (!canDrag) return;
          e.dataTransfer.effectAllowed = 'move';
          e.dataTransfer.setData('text/plain', sp.id);
          setDraggingSpoolId(sp.id);
          setError('');
        }}
        onDragEnd={() => {
          setDraggingSpoolId('');
          setDragOverBoxId('');
          setDragOverAmsKey('');
        }}
      >
        <div className="fl-spool-top">
          <span className="fl-spool-id">
            {canDrag && <GripVertical size={13} className="fl-drag-grip" aria-hidden="true" />}
            {sp.id}
          </span>
          {sp.ams_slot ? (
            <span className="fl-badge ams">
              {sp.ams_slot.ams_label} · 槽位 {sp.ams_slot.slot_number}
            </span>
          ) : isUnopened ? (
            <span className="fl-badge unopened">真空未拆封</span>
          ) : isEmpty ? (
            <span className="fl-badge empty">空盘待处理</span>
          ) : isLow ? (
            <span className="fl-badge low">余量偏低</span>
          ) : (
            <span className="fl-badge normal">{boxObj?.name || '在库'}</span>
          )}
        </div>

        <div className="fl-spool-stage">
          <SpoolSVG colorHex={sp.color_hex} percent={pct} isEmpty={isEmpty} isUnopened={isUnopened} size={108} uid={sp.id} />
        </div>

        <div className="fl-spool-info">
          <div className="fl-spool-title-row">
            <span className="fl-color-chip" style={{ background: sp.color_hex }} />
            <h4 title={sp.name}>{sp.name}</h4>
          </div>
          <p className="fl-spool-sub">
            {sp.brand} · {sp.material}
            {sp.subtype ? ` ${sp.subtype}` : ''}
            {sp.nozzle_temp_min && sp.nozzle_temp_max ? ` · ${sp.nozzle_temp_min}–${sp.nozzle_temp_max}°C` : ''}
          </p>

          <div className="fl-meter-block">
            <div className="fl-meter-labels">
              <strong>
                {isUnopened
                  ? `全新未拆封 · ${sp.nominal_weight_g || 1000} g`
                  : isEmpty
                    ? '0 g（已用完）'
                    : grams != null
                      ? `剩余约 ${grams} g / ${sp.nominal_weight_g || 1000} g`
                      : '余量待校准（第三方料卷）'}
              </strong>
              <span>{isUnopened ? '100%' : pct != null ? `${pct}%` : '—'}</span>
            </div>
            <div className="fl-meter-track">
              <div
                className={`fl-meter-fill ${isEmpty ? 'empty' : isLow ? 'low' : ''}`}
                style={{
                  width: `${isEmpty ? 0 : isUnopened ? 100 : pct != null ? pct : 0}%`,
                  background: isEmpty ? 'transparent' : sp.color_hex,
                }}
              />
            </div>
            <span className="fl-source-note">{isUnopened ? '真空原封库存 · 拆封后计入使用' : SOURCE_LABELS[sp.remaining_source] || '手动记录'}</span>
          </div>
        </div>

        <div className="fl-spool-actions">
          {isUnopened ? (
            <>
              <button
                type="button"
                className="fl-btn primary"
                disabled={!!busy}
                onClick={() => {
                  setUnsealSpool(sp);
                  setUnsealBoxId(defaultStorageBoxId);
                }}
              >
                <PackageOpen size={14} />
                拆封启封
              </button>
              <button type="button" className="fl-btn" disabled={!!busy} onClick={() => openEditModal(sp)}>
                <SlidersHorizontal size={14} />
                编辑
              </button>
              {confirmDeleteId === sp.id ? (
                <button type="button" className="fl-btn danger" disabled={!!busy} onClick={() => handleDeleteSpool(sp)}>
                  <Trash2 size={14} />
                  确认删
                </button>
              ) : (
                <button type="button" className="fl-btn ghost-danger" disabled={!!busy} onClick={() => setConfirmDeleteId(sp.id)}>
                  <Trash2 size={14} />
                </button>
              )}
            </>
          ) : isEmpty ? (
            <>
              <button
                type="button"
                className="fl-btn primary"
                disabled={!!busy}
                onClick={() => handleRefill(sp)}
              >
                <RotateCcw size={14} />
                补充新卷
              </button>
              {confirmDeleteId === sp.id ? (
                <button
                  type="button"
                  className="fl-btn danger"
                  disabled={!!busy}
                  onClick={() => handleDeleteSpool(sp)}
                >
                  <Trash2 size={14} />
                  确认删除
                </button>
              ) : (
                <button
                  type="button"
                  className="fl-btn ghost-danger"
                  disabled={!!busy}
                  onClick={() => setConfirmDeleteId(sp.id)}
                >
                  <Trash2 size={14} />
                  删除空盘
                </button>
              )}
            </>
          ) : (
            <>
              <button
                type="button"
                className="fl-btn"
                disabled={!!busy}
                onClick={() => {
                  setUseSpool(sp);
                  setUseGrams('');
                  setUseNote('');
                }}
              >
                <MinusCircle size={14} />
                记消耗
              </button>
              <button type="button" className="fl-btn" disabled={!!busy} onClick={() => openEditModal(sp)}>
                <SlidersHorizontal size={14} />
                校准/换盒
              </button>
              <button
                type="button"
                className="fl-btn warn"
                disabled={!!busy}
                onClick={() => handleMarkEmpty(sp)}
                title="标记为已用完并保留空盘"
              >
                <Archive size={14} />
                用完
              </button>
            </>
          )}
        </div>
      </article>
    );
  }

  return (
    <div className={`fl-root ${compact ? 'compact' : ''}`}>
      {!compact && (
        <header className="page-heading">
          <div>
            <span className="eyebrow">FILAMENT VAULT · SKEUOMORPHIC INVENTORY</span>
            <h1>耗材库</h1>
            <p>直连 AMS 自动入库并同步余量；按收纳盒与材质颜色拟物陈列，用完保留空盘由你决定是否删除。</p>
          </div>
          <div className="fl-head-actions">
            <button className="button secondary" disabled={!!busy} onClick={handleSyncAms}>
              <RefreshCw size={16} className={busy === 'sync' ? 'spin' : ''} />
              {busy === 'sync' ? '正在同步 AMS…' : '同步 AMS 耗材'}
            </button>
            <button className="button secondary" onClick={() => setCustomConfigOpen(true)}>
              <SlidersHorizontal size={16} />
              自定义耗材配置
            </button>
            <button className="button secondary" onClick={() => setBoxOpen(true)}>
              <Box size={16} />
              新建收纳盒
            </button>
            <button
              className="button primary"
              onClick={() => {
                setNewForm((f) => ({
                  ...f,
                  box_id: boxes.some((b) => b.id === f.box_id && b.kind !== 'ams') ? f.box_id : defaultStorageBoxId,
                }));
                setAddOpen(true);
              }}
            >
              <Plus size={16} />
              手动入库
            </button>
          </div>
        </header>
      )}

      {compact && (
        <div className="fl-compact-head">
          <div>
            <span className="eyebrow">FILAMENT VAULT</span>
            <h2>耗材库与收纳盒</h2>
          </div>
          <div className="fl-head-actions">
            <button className="button secondary" disabled={!!busy} onClick={handleSyncAms}>
              <RefreshCw size={15} className={busy === 'sync' ? 'spin' : ''} />
              {busy === 'sync' ? '同步中…' : '同步 AMS'}
            </button>
            <button className="button secondary" onClick={() => setCustomConfigOpen(true)}>
              <SlidersHorizontal size={16} />
              自定义耗材配置
            </button>
            <button className="button secondary" onClick={() => setBoxOpen(true)}>
              <Box size={15} />
              新建盒子
            </button>
            <button className="button primary" onClick={() => setAddOpen(true)}>
              <Plus size={15} />
              手动入库
            </button>
          </div>
        </div>
      )}

      {/* KPI summary strip */}
      <section className="fl-stats-strip">
        <button className={`fl-stat ${matFilter === 'all' ? 'active' : ''}`} onClick={() => setMatFilter('all')}>
          <strong>{summary.total}</strong>
          <span>库内总卷数</span>
        </button>
        <div className="fl-stat">
          <strong>{summary.in_ams}</strong>
          <span>AMS 在机装料</span>
        </div>
        <button
          className={`fl-stat unopened-stat ${matFilter === 'unopened' ? 'active' : ''}`}
          onClick={() => setMatFilter(matFilter === 'unopened' ? 'all' : 'unopened')}
        >
          <strong>{summary.unopened || 0}</strong>
          <span>未拆封库存</span>
        </button>
        <div className="fl-stat">
          <strong>{summary.material_types}</strong>
          <span>耗材材质种数</span>
        </div>
        <div className="fl-stat warn">
          <strong>{summary.low}</strong>
          <span>低余量提醒</span>
        </div>
        <button
          className={`fl-stat empty-stat ${matFilter === 'empty' ? 'active' : ''}`}
          onClick={() => setMatFilter(matFilter === 'empty' ? 'all' : 'empty')}
        >
          <strong>{summary.empty_spools}</strong>
          <span>空盘待处理</span>
        </button>
      </section>

      {notice && (
        <div className={`fl-banner ${noticeTone === 'warn' ? 'warn' : 'ok'}`} role="status">
          {noticeTone === 'warn' ? <AlertCircle size={17} /> : <CheckCircle2 size={17} />}
          <span>{notice}</span>
        </div>
      )}
      {error && (
        <div className="fl-banner err" role="alert">
          <AlertCircle size={17} />
          <span>{error}</span>
        </div>
      )}

      {/* Toolbar: View Switch + Material Filters + Search */}
      <div className="fl-toolbar">
        <div className="fl-view-switch" role="tablist" aria-label="耗材库视图">
          <button
            type="button"
            role="tab"
            aria-selected={viewMode === 'boxes'}
            className={viewMode === 'boxes' ? 'selected' : ''}
            onClick={() => setViewMode('boxes')}
          >
            <Box size={15} />
            按收纳盒看
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={viewMode === 'materials'}
            className={viewMode === 'materials' ? 'selected' : ''}
            onClick={() => setViewMode('materials')}
          >
            <Layers3 size={15} />
            按材质颜色看
          </button>
        </div>

        <div className="fl-filter-chips">
          <button className={matFilter === 'all' ? 'selected' : ''} onClick={() => setMatFilter('all')}>
            全部 ({summary.total})
          </button>
          {(lib?.categories || []).map(([mat, cnt]) => (
            <button key={mat} className={matFilter === mat ? 'selected' : ''} onClick={() => setMatFilter(mat)}>
              {mat} ({cnt})
            </button>
          ))}
          <button
            className={`unopened-chip ${matFilter === 'unopened' ? 'selected' : ''}`}
            onClick={() => setMatFilter('unopened')}
          >
            未拆封 ({summary.unopened || 0})
          </button>
          <button
            className={`empty-chip ${matFilter === 'empty' ? 'selected' : ''}`}
            onClick={() => setMatFilter('empty')}
          >
            空盘 ({summary.empty_spools})
          </button>
        </div>

        <label className="search-box fl-search">
          <Search size={16} />
          <input
            aria-label="搜索耗材"
            placeholder="搜颜色、材质、品牌或料号"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </label>
      </div>

      <p className="fl-sync-meta">
        最近 AMS 同步：{fmtTime(lib?.last_ams_sync_at)} · 提示：第三方料卷可在防潮盒、未拆封库存与 <strong>AMS 槽位 1–4</strong> 之间直接拖放（保持唯一身份与剩余克数，拖入 AMS 自动把颜色/材质/打印配置写入 P1S，打印完工自动扣料）。
      </p>

      {loading ? (
        <p className="muted">正在读取耗材库…</p>
      ) : viewMode === 'boxes' ? (
        /* STORAGE BOX VIEW */
        <div className="fl-boxes-stack">
          {boxes.map((box) => {
            const boxSpools = filteredSpools.filter((sp) => sp.box_id === box.id);
            const isAms = box.kind === 'ams';
            const isEmptyBin = box.kind === 'empty_bin';
            const isUnopenedBox = box.kind === 'unopened_stock';
            const draggingSpool = draggingSpoolId ? spools.find((s) => s.id === draggingSpoolId) : null;
            const isDropValid = Boolean(draggingSpool) && !isAms && (draggingSpool.box_id !== box.id || Boolean(draggingSpool.ams_slot));
            const isDropOver = isDropValid && dragOverBoxId === box.id;
            if (matFilter === 'empty' && !isEmptyBin) return null;
            if (matFilter === 'unopened' && !isUnopenedBox && !draggingSpoolId) return null;
            if (isEmptyBin && boxSpools.length === 0 && matFilter !== 'empty' && !draggingSpoolId) return null;

            return (
              <section
                className={`fl-box-crate kind-${box.kind} ${isDropValid ? 'drop-ready' : ''} ${isDropOver ? 'drop-over' : ''}`}
                key={box.id}
                onDragOver={(e) => {
                  if (!isDropValid) return;
                  e.preventDefault();
                  e.dataTransfer.dropEffect = 'move';
                  if (dragOverBoxId !== box.id) setDragOverBoxId(box.id);
                }}
                onDragEnter={(e) => {
                  if (!isDropValid) return;
                  e.preventDefault();
                  setDragOverBoxId(box.id);
                }}
                onDragLeave={(e) => {
                  if (e.currentTarget.contains(e.relatedTarget)) return;
                  if (dragOverBoxId === box.id) setDragOverBoxId('');
                }}
                onDrop={(e) => {
                  if (!isDropValid) return;
                  e.preventDefault();
                  handleDropToBox(box);
                }}
              >
                <div className="fl-box-lid">
                  <div className="fl-box-handle" aria-hidden="true" />
                  <div className="fl-box-header">
                    <div>
                      <div className="fl-box-title-line">
                        <h3>{box.name}</h3>
                        <span className="fl-box-cap">
                          {boxSpools.length} / {box.capacity} 卷
                        </span>
                        {isDropOver && <span className="fl-drop-badge active">松手移入此盒</span>}
                        {isDropValid && !isDropOver && <span className="fl-drop-badge">可拖入</span>}
                        {draggingSpool && isAms && !draggingSpool.rfid_uuid && (
                          <span className="fl-drop-badge">可拖入下方任意槽位 1–4 并自动写配置到 P1S</span>
                        )}
                      </div>
                      {box.description && <p>{box.description}</p>}
                    </div>
                    <div className="fl-box-right">
                      {isAms && (box.temp_c != null || box.humidity_raw != null || box.humidity != null) && (
                        <div className="fl-hygrometer">
                          {box.temp_c != null && (
                            <span>
                              <Thermometer size={14} /> {box.temp_c} °C
                            </span>
                          )}
                          {box.humidity_raw != null ? (
                            <span>
                              <Droplets size={14} /> {box.humidity_raw}% RH
                            </span>
                          ) : (
                            box.humidity != null && (
                              <span>
                                <Droplets size={14} /> 干燥度 {box.humidity}/5
                              </span>
                            )
                          )}
                        </div>
                      )}
                      <button
                        type="button"
                        className="fl-btn"
                        disabled={!!busy}
                        onClick={() => openEditBoxModal(box)}
                      >
                        <SlidersHorizontal size={14} />
                        编辑
                      </button>
                      {!isAms && !isEmptyBin && boxSpools.length === 0 && (
                        <button
                          type="button"
                          className="fl-btn ghost-danger"
                          disabled={!!busy}
                          onClick={() => handleDeleteBox(box.id)}
                        >
                          <Trash2 size={14} />
                          删除空盒
                        </button>
                      )}
                    </div>
                  </div>
                </div>

                <div className="fl-box-interior">
                  {isAms && matFilter === 'all' && !query.trim() ? (
                    <div className="fl-ams-bays">
                      {[1, 2, 3, 4].map((slotNo) => {
                        const occupant = boxSpools.find((s) => s.ams_slot?.slot_number === slotNo);
                        const bayKey = `${box.id}:${slotNo}`;
                        const canDropBay =
                          Boolean(draggingSpool) &&
                          !draggingSpool.rfid_uuid &&
                          !(occupant && occupant.id === draggingSpool.id) &&
                          !(occupant && occupant.rfid_uuid);
                        const isBayOver = canDropBay && dragOverAmsKey === bayKey;
                        return (
                          <div
                            key={slotNo}
                            className={`fl-ams-bay-drop ${canDropBay ? 'bay-drop-ready' : ''} ${isBayOver ? 'bay-drop-over' : ''}`}
                            onDragOver={(e) => {
                              if (!canDropBay) return;
                              e.preventDefault();
                              e.stopPropagation();
                              e.dataTransfer.dropEffect = 'move';
                              if (dragOverAmsKey !== bayKey) setDragOverAmsKey(bayKey);
                            }}
                            onDragEnter={(e) => {
                              if (!canDropBay) return;
                              e.preventDefault();
                              e.stopPropagation();
                              setDragOverAmsKey(bayKey);
                            }}
                            onDragLeave={(e) => {
                              if (e.currentTarget.contains(e.relatedTarget)) return;
                              if (dragOverAmsKey === bayKey) setDragOverAmsKey('');
                            }}
                            onDrop={(e) => {
                              if (!canDropBay) return;
                              e.preventDefault();
                              e.stopPropagation();
                              handleDropToBox(box, slotNo);
                            }}
                          >
                            {isBayOver && (
                              <div className="fl-bay-drop-hint">
                                {occupant
                                  ? `松手替换槽位 ${slotNo}（原卷自动退回防潮盒）`
                                  : `松手装入槽位 ${slotNo} 并同步配置到 P1S`}
                              </div>
                            )}
                            {occupant ? (
                              renderSpoolCard(occupant)
                            ) : (
                              <div className="fl-ams-empty-bay">
                                <span className="fl-bay-num">槽位 {slotNo}</span>
                                <div className="fl-bay-roller" />
                                <p>{canDropBay ? '拖放到此处装料并写入 P1S' : '空槽位'}</p>
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  ) : boxSpools.length > 0 ? (
                    <div className="fl-spool-grid">{boxSpools.map((sp) => renderSpoolCard(sp))}</div>
                  ) : (
                    <div className="fl-box-empty">
                      <Package size={22} />
                      <span>{isEmptyBin ? '目前没有待处理的空盘。' : '这个盒子里暂时还没有放入耗材。'}</span>
                    </div>
                  )}
                </div>
              </section>
            );
          })}
        </div>
      ) : (
        /* MATERIAL & COLOR CATEGORY VIEW */
        <div className="fl-materials-stack">
          {materialGroups.length > 0 ? (
            materialGroups.map(([mat, items]) => (
              <section className="fl-mat-section" key={mat}>
                <div className="fl-mat-head">
                  <div className="fl-mat-title">
                    <span className="fl-mat-pill">{mat}</span>
                    <h3>
                      {mat} 耗材 · {items.length} 卷
                    </h3>
                  </div>
                  <div className="fl-color-strip" aria-label="包含颜色">
                    {items.map((sp) => (
                      <span
                        key={sp.id}
                        className={`fl-swatch-mini ${sp.status === 'empty_spool' ? 'is-empty' : ''}`}
                        style={{ background: sp.color_hex }}
                        title={`${sp.color_name} (${sp.remaining_percent != null ? `${sp.remaining_percent}%` : '未测'})`}
                      />
                    ))}
                  </div>
                </div>
                <div className="fl-spool-grid">{items.map((sp) => renderSpoolCard(sp))}</div>
              </section>
            ))
          ) : (
            <div className="empty-state">
              <Package size={32} strokeWidth={1.3} />
              <h3>暂无匹配的耗材</h3>
              <p>点击「同步 AMS 耗材」自动导入在机耗材，或点「手动入库」登记你手头的其他料卷。</p>
            </div>
          )}
        </div>
      )}

      {/* Modal: Manual Add Spool */}
      {addOpen && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setAddOpen(false)}>
          <section className="modal modal-wide" role="dialog" aria-modal="true" aria-label="手动入库新耗材">
            <div className="modal-heading">
              <h2>手动入库新耗材</h2>
              <button className="icon-button" aria-label="关闭" onClick={() => setAddOpen(false)}>
                <X size={20} />
              </button>
            </div>
            <form className="fl-modal-form" onSubmit={handleAddSpool}>
              <div className="fl-modal-preview">
                <SpoolSVG
                  colorHex={newForm.color_hex}
                  percent={Math.round((Number(newForm.remaining_grams || 0) / (Number(newForm.nominal_weight_g) || 1000)) * 100)}
                  isEmpty={Number(newForm.remaining_grams) <= 0}
                  isUnopened={boxes.find((b) => b.id === newForm.box_id)?.kind === 'unopened_stock'}
                  size={124}
                  uid="preview-add"
                />
                <div>
                  <strong>
                    {newForm.material} {newForm.subtype} · {newForm.color_name || '自定义色'}
                  </strong>
                  <span>实时拟物料盘预览</span>
                </div>
              </div>

              <FilamentColorPalette
                colorHex={newForm.color_hex}
                colorName={newForm.color_name}
                usedColors={usedColorOptions}
                onPick={(hex, name) =>
                  setNewForm((f) => ({
                    ...f,
                    color_hex: hex,
                    ...(name ? { color_name: name } : {}),
                  }))
                }
              />

              <div className="fl-form-grid">
                <div className="field">
                  <span className="fl-field-label">材质分类</span>
                  <CreatableDropdown
                    value={newForm.material}
                    onChange={(val) => setNewForm((f) => ({ ...f, material: val }))}
                    options={materialOptions}
                    onAddOption={rememberMaterial}
                    placeholder="选择或添加材质分类"
                    addPlaceholder="搜索或输入新材质（如 PPA / PEEK）回车添加…"
                  />
                </div>
                <div className="field">
                  <span className="fl-field-label">子系列（如 Basic / Matte / Silk / 95A）</span>
                  <CreatableDropdown
                    value={newForm.subtype}
                    onChange={(val) => setNewForm((f) => ({ ...f, subtype: val }))}
                    options={addSubtypeOptions}
                    onAddOption={rememberSubtype}
                    placeholder="选择或添加子系列"
                    addPlaceholder="搜索或输入新子系列后回车添加…"
                    allowEmpty
                  />
                </div>
                <div className="field">
                  <span className="fl-field-label">品牌</span>
                  <CreatableDropdown
                    value={newForm.brand}
                    onChange={(val) => setNewForm((f) => ({ ...f, brand: val }))}
                    options={brandOptions}
                    onAddOption={rememberBrand}
                    placeholder="选择或添加品牌"
                    addPlaceholder="搜索或输入新品牌后回车添加…"
                  />
                </div>
                <label className="field">
                  颜色名称
                  <input
                    value={newForm.color_name}
                    onChange={(e) => setNewForm((f) => ({ ...f, color_name: e.target.value }))}
                    placeholder="例如：哑光白 / 烈焰红"
                  />
                </label>
                <div className="field">
                  <span className="fl-field-label">放入收纳盒</span>
                  <CreatableDropdown
                    value={newForm.box_id}
                    onChange={(val) => setNewForm((f) => ({ ...f, box_id: val }))}
                    options={nonAmsBoxOptions}
                    placeholder="选择收纳盒"
                    creatable={false}
                    searchable={false}
                  />
                </div>
                <label className="field">
                  标称净重 (g)
                  <input
                    type="number"
                    min="50"
                    max="10000"
                    value={newForm.nominal_weight_g}
                    onChange={(e) => setNewForm((f) => ({ ...f, nominal_weight_g: e.target.value }))}
                  />
                </label>
                <label className="field">
                  当前剩余净重 (g)
                  <input
                    type="number"
                    min="0"
                    max="10000"
                    value={newForm.remaining_grams}
                    onChange={(e) => setNewForm((f) => ({ ...f, remaining_grams: e.target.value }))}
                  />
                </label>
                <div className="field">
                  <span className="fl-field-label">关联自定义切片配置（拖入 AMS 时自动下发到 P1S）</span>
                  <CreatableDropdown
                    value={newForm.slicer_profile || ''}
                    onChange={(val) => {
                      const prof = customProfiles.find((p) => p.id === val || p.name === val);
                      setNewForm((f) => ({
                        ...f,
                        slicer_profile: val,
                        brand: prof?.vendor || f.brand,
                        material: prof?.material || f.material,
                        subtype: prof?.subtype || f.subtype,
                      }));
                    }}
                    options={profileSelectOptions}
                    placeholder="自动 / 通用配置（Generic）"
                    addPlaceholder="搜索自定义切片配置…"
                    creatable={false}
                    searchable={customProfiles.length > 5}
                    openUp
                  />
                </div>
                <label className="field">
                  备注（可选）
                  <input
                    value={newForm.notes}
                    onChange={(e) => setNewForm((f) => ({ ...f, notes: e.target.value }))}
                    placeholder="例如：已烘干 6h / 做摆件表面细腻"
                  />
                </label>
              </div>
              <div className="fl-modal-actions">
                <button type="submit" className="button primary" disabled={busy === 'add'}>
                  {busy === 'add' ? '入库中…' : '确认入库'}
                </button>
                <button type="button" className="button secondary" onClick={() => setAddOpen(false)}>
                  取消
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {/* Modal: Log Usage (-g) */}
      {useSpool && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setUseSpool(null)}>
          <section className="modal" role="dialog" aria-modal="true" aria-label="记录耗材消耗">
            <div className="modal-heading">
              <h2>记录使用消耗 · {useSpool.name}</h2>
              <button className="icon-button" aria-label="关闭" onClick={() => setUseSpool(null)}>
                <X size={20} />
              </button>
            </div>
            <form className="fl-modal-form" onSubmit={handleLogUse}>
              <p className="muted">
                当前剩余：{useSpool.remaining_grams != null ? `${useSpool.remaining_grams} g` : `未测（默认按 ${useSpool.nominal_weight_g || 1000} g 起扣）`}。若扣减到 0 g，将自动保留空盘等你决定是否删除。
              </p>
              <label className="field">
                本次使用克数 (g)
                <input
                  type="number"
                  step="0.1"
                  min="0.1"
                  max="10000"
                  required
                  autoFocus
                  value={useGrams}
                  onChange={(e) => setUseGrams(e.target.value)}
                  placeholder="例如：48.5（可对照 Bambu Studio 切片预估用量）"
                />
              </label>
              <label className="field">
                用途备注（可选）
                <input
                  value={useNote}
                  onChange={(e) => setUseNote(e.target.value)}
                  placeholder="例如：打印 P001 摆件 v002"
                />
              </label>
              <div className="fl-modal-actions">
                <button type="submit" className="button primary" disabled={busy === 'use' || !useGrams}>
                  {busy === 'use' ? '更新中…' : '确认扣减并刷新余量'}
                </button>
                <button type="button" className="button secondary" onClick={() => setUseSpool(null)}>
                  取消
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {/* Modal: Edit / Calibrate / Move Box */}
      {editSpool && editForm && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setEditSpool(null)}>
          <section className="modal modal-wide" role="dialog" aria-modal="true" aria-label="校准余量与换盒">
            <div className="modal-heading">
              <h2>校准余量 / 编辑 · {editSpool.id}</h2>
              <button className="icon-button" aria-label="关闭" onClick={() => setEditSpool(null)}>
                <X size={20} />
              </button>
            </div>
            <form className="fl-modal-form" onSubmit={handleSaveEdit}>
              <FilamentColorPalette
                colorHex={editForm.color_hex}
                colorName={editForm.color_name}
                usedColors={usedColorOptions}
                compact
                onPick={(hex, name) =>
                  setEditForm((f) => ({
                    ...f,
                    color_hex: hex,
                    ...(name ? { color_name: name } : {}),
                  }))
                }
              />
              <div className="fl-form-grid">
                <label className="field">
                  名称
                  <input value={editForm.name} onChange={(e) => setEditForm((f) => ({ ...f, name: e.target.value }))} />
                </label>
                <div className="field">
                  <span className="fl-field-label">品牌</span>
                  <CreatableDropdown
                    value={editForm.brand}
                    onChange={(val) => setEditForm((f) => ({ ...f, brand: val }))}
                    options={brandOptions}
                    onAddOption={rememberBrand}
                    placeholder="选择或添加品牌"
                    addPlaceholder="搜索或输入新品牌后回车添加…"
                  />
                </div>
                <div className="field">
                  <span className="fl-field-label">材质</span>
                  <CreatableDropdown
                    value={editForm.material}
                    onChange={(val) => setEditForm((f) => ({ ...f, material: val }))}
                    options={materialOptions}
                    onAddOption={rememberMaterial}
                    placeholder="选择或添加材质"
                    addPlaceholder="搜索或输入新材质回车添加…"
                  />
                </div>
                <div className="field">
                  <span className="fl-field-label">子系列</span>
                  <CreatableDropdown
                    value={editForm.subtype}
                    onChange={(val) => setEditForm((f) => ({ ...f, subtype: val }))}
                    options={editSubtypeOptions}
                    onAddOption={rememberSubtype}
                    placeholder="选择或添加子系列"
                    addPlaceholder="搜索或输入新子系列后回车添加…"
                    allowEmpty
                  />
                </div>
                <label className="field">
                  颜色名称
                  <input
                    value={editForm.color_name}
                    onChange={(e) => setEditForm((f) => ({ ...f, color_name: e.target.value }))}
                  />
                </label>
                <label className="field">
                  颜色值
                  <input
                    type="color"
                    value={editForm.color_hex}
                    onChange={(e) => setEditForm((f) => ({ ...f, color_hex: e.target.value.toUpperCase() }))}
                  />
                </label>
                <div className="field">
                  <span className="fl-field-label">所在收纳盒</span>
                  <CreatableDropdown
                    value={editForm.box_id}
                    onChange={(val) => setEditForm((f) => ({ ...f, box_id: val }))}
                    options={allBoxOptions}
                    placeholder="选择收纳盒"
                    creatable={false}
                    searchable={false}
                  />
                </div>
                <label className="field">
                  标称净重 (g)
                  <input
                    type="number"
                    min="50"
                    max="10000"
                    value={editForm.nominal_weight_g}
                    onChange={(e) => setEditForm((f) => ({ ...f, nominal_weight_g: e.target.value }))}
                  />
                </label>
                <label className="field">
                  实称/校准剩余净重 (g)（填 0 将保留空盘）
                  <input
                    type="number"
                    step="0.1"
                    min="0"
                    max="10000"
                    value={editForm.remaining_grams}
                    onChange={(e) => setEditForm((f) => ({ ...f, remaining_grams: e.target.value }))}
                    placeholder="留空则不改当前余量"
                  />
                </label>
              </div>
              <div className="field">
                <span className="fl-field-label">关联自定义切片配置（拖入 AMS 时自动写入 P1S）</span>
                <CreatableDropdown
                  value={editForm.slicer_profile || ''}
                  onChange={(val) => setEditForm((f) => ({ ...f, slicer_profile: val }))}
                  options={profileSelectOptions}
                  placeholder="自动 / 通用配置（Generic）"
                  addPlaceholder="搜索自定义切片配置…"
                  creatable={false}
                  searchable={customProfiles.length > 5}
                  openUp
                />
              </div>
              <label className="field">
                备注
                <input value={editForm.notes} onChange={(e) => setEditForm((f) => ({ ...f, notes: e.target.value }))} />
              </label>
              <div className="fl-modal-actions">
                <button type="submit" className="button primary" disabled={busy === 'edit'}>
                  {busy === 'edit' ? '保存中…' : '保存修改'}
                </button>
                <button type="button" className="button secondary" onClick={() => setEditSpool(null)}>
                  取消
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {/* Modal: Unseal Unopened Stock Spool */}
      {unsealSpool && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setUnsealSpool(null)}>
          <section className="modal" role="dialog" aria-modal="true" aria-label="拆封启封耗材">
            <div className="modal-heading">
              <h2>拆封启封 · {unsealSpool.name}</h2>
              <button className="icon-button" aria-label="关闭" onClick={() => setUnsealSpool(null)}>
                <X size={20} />
              </button>
            </div>
            <form className="fl-modal-form" onSubmit={handleUnseal}>
              <p className="muted">
                拆封后该卷将变为「在用/开封」状态（初始 {unsealSpool.nominal_weight_g || 1000} g / 100%），请选择拆封后放入哪个防潮盒：
              </p>
              <div className="field">
                <span className="fl-field-label">移入收纳盒</span>
                <CreatableDropdown
                  value={unsealBoxId}
                  onChange={setUnsealBoxId}
                  options={unsealBoxOptions}
                  placeholder="选择收纳盒"
                  creatable={false}
                  searchable={false}
                />
              </div>
              <div className="fl-modal-actions">
                <button type="submit" className="button primary" disabled={!!busy}>
                  <PackageOpen size={15} />
                  确认拆封移入
                </button>
                <button type="button" className="button secondary" onClick={() => setUnsealSpool(null)}>
                  取消
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {/* Modal: New Storage Box */}
      {boxOpen && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setBoxOpen(false)}>
          <section className="modal" role="dialog" aria-modal="true" aria-label="新建收纳盒">
            <div className="modal-heading">
              <h2>新建耗材收纳盒</h2>
              <button className="icon-button" aria-label="关闭" onClick={() => setBoxOpen(false)}>
                <X size={20} />
              </button>
            </div>
            <form className="fl-modal-form" onSubmit={handleAddBox}>
              <label className="field">
                收纳盒名称
                <input
                  required
                  autoFocus
                  value={boxForm.name}
                  onChange={(e) => setBoxForm((f) => ({ ...f, name: e.target.value }))}
                  placeholder="例如：米桶防潮箱 1 号 / 桌面四卷干燥盒"
                />
              </label>
              <div className="fl-form-grid">
                <div className="field">
                  <span className="fl-field-label">盒子类型</span>
                  <CreatableDropdown
                    value={boxForm.kind}
                    onChange={(val) => setBoxForm((f) => ({ ...f, kind: val }))}
                    options={BOX_KIND_OPTIONS}
                    placeholder="选择盒子类型"
                    creatable={false}
                    searchable={false}
                  />
                </div>
                <label className="field">
                  容纳卷数
                  <input
                    type="number"
                    min="1"
                    max="64"
                    value={boxForm.capacity}
                    onChange={(e) => setBoxForm((f) => ({ ...f, capacity: e.target.value }))}
                  />
                </label>
              </div>
              <label className="field">
                说明（可选）
                <input
                  value={boxForm.description}
                  onChange={(e) => setBoxForm((f) => ({ ...f, description: e.target.value }))}
                  placeholder="例如：存放 PETG 和 TPU，内置变色硅胶干燥剂"
                />
              </label>
              <div className="fl-modal-actions">
                <button type="submit" className="button primary" disabled={busy === 'box' || !boxForm.name.trim()}>
                  {busy === 'box' ? '创建中…' : '创建收纳盒'}
                </button>
                <button type="button" className="button secondary" onClick={() => setBoxOpen(false)}>
                  取消
                </button>
              </div>
            </form>
          </section>
        </div>
      )}
      {/* Modal: Edit Storage Box */}
      {editBox && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setEditBox(null)}>
          <section className="modal" role="dialog" aria-modal="true" aria-label="编辑收纳盒">
            <div className="modal-heading">
              <h2>编辑收纳盒 · {editBox.name}</h2>
              <button className="icon-button" aria-label="关闭" onClick={() => setEditBox(null)}>
                <X size={20} />
              </button>
            </div>
            <form className="fl-modal-form" onSubmit={handleUpdateBox}>
              <label className="field">
                收纳盒名称
                <input
                  required
                  autoFocus
                  value={editBoxForm.name}
                  onChange={(e) => setEditBoxForm((f) => ({ ...f, name: e.target.value }))}
                />
              </label>
              <div className="fl-form-grid">
                {!['ams', 'empty_bin'].includes(editBox.kind) && (
                  <div className="field">
                    <span className="fl-field-label">盒子类型</span>
                    <CreatableDropdown
                      value={editBoxForm.kind}
                      onChange={(val) => setEditBoxForm((f) => ({ ...f, kind: val }))}
                      options={BOX_KIND_OPTIONS}
                      placeholder="选择盒子类型"
                      creatable={false}
                      searchable={false}
                    />
                  </div>
                )}
                {editBox.kind !== 'ams' && (
                  <label className="field">
                    容纳卷数
                    <input
                      type="number"
                      min="1"
                      max="64"
                      value={editBoxForm.capacity}
                      onChange={(e) => setEditBoxForm((f) => ({ ...f, capacity: e.target.value }))}
                    />
                  </label>
                )}
              </div>
              <label className="field">
                说明（可选）
                <input
                  value={editBoxForm.description}
                  onChange={(e) => setEditBoxForm((f) => ({ ...f, description: e.target.value }))}
                />
              </label>
              <div className="fl-modal-actions">
                <button type="submit" className="button primary" disabled={!!busy || !editBoxForm.name.trim()}>
                  保存修改
                </button>
                <button type="button" className="button secondary" onClick={() => setEditBox(null)}>
                  取消
                </button>
              </div>
            </form>
          </section>
        </div>
      )}

      {customConfigOpen && <CustomFilamentModal onClose={() => setCustomConfigOpen(false)} />}
    </div>
  );
}
