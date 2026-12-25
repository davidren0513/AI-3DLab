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
  Sun,
} from 'lucide-react';
import { requestJson } from './request-json';
import CustomFilamentModal from './CustomFilamentModal';
import './filament-library.css';

const COLOR_CATEGORIES = [
  {
    id: 'pla_basic',
    label: 'PLA Basic',
    colors: [
      { name: '玉石白', hex: '#FFFFFF', hexes: ['#FFFFFF'], style: 'solid' },
      { name: '浅灰', hex: '#D1D3D5', hexes: ['#D1D3D5'], style: 'solid' },
      { name: '灰', hex: '#8E9089', hexes: ['#8E9089'], style: 'solid' },
      { name: '蓝灰', hex: '#5B6579', hexes: ['#5B6579'], style: 'solid' },
      { name: '深灰', hex: '#545454', hexes: ['#545454'], style: 'solid' },
      { name: '黑', hex: '#000000', hexes: ['#000000'], style: 'solid' },
      { name: '银', hex: '#A6A9AA', hexes: ['#A6A9AA'], style: 'silk' },
      { name: '金', hex: '#E4BD68', hexes: ['#E4BD68'], style: 'silk' },
      { name: '古铜', hex: '#847D48', hexes: ['#847D48'], style: 'silk' },
      { name: '米白', hex: '#F7E6DE', hexes: ['#F7E6DE'], style: 'solid' },
      { name: '棕', hex: '#9D432C', hexes: ['#9D432C'], style: 'solid' },
      { name: '可可棕', hex: '#6F5034', hexes: ['#6F5034'], style: 'solid' },
      { name: '拓竹绿', hex: '#00AE42', hexes: ['#00AE42'], style: 'solid' },
      { name: '亮绿', hex: '#BECF00', hexes: ['#BECF00'], style: 'solid' },
      { name: '槲寄生绿', hex: '#3F8E43', hexes: ['#3F8E43'], style: 'solid' },
      { name: '青绿', hex: '#00B1B7', hexes: ['#00B1B7'], style: 'solid' },
      { name: '天青', hex: '#0086D6', hexes: ['#0086D6'], style: 'solid' },
      { name: '钴蓝', hex: '#0056B8', hexes: ['#0056B8'], style: 'solid' },
      { name: '深蓝', hex: '#0A2989', hexes: ['#0A2989'], style: 'solid' },
      { name: '紫', hex: '#5E43B7', hexes: ['#5E43B7'], style: 'solid' },
      { name: '靛蓝紫', hex: '#482960', hexes: ['#482960'], style: 'solid' },
      { name: '品红', hex: '#EC008C', hexes: ['#EC008C'], style: 'solid' },
      { name: '桃红', hex: '#F5547C', hexes: ['#F5547C'], style: 'solid' },
      { name: '粉', hex: '#F55A74', hexes: ['#F55A74'], style: 'solid' },
      { name: '红', hex: '#C12E1F', hexes: ['#C12E1F'], style: 'solid' },
      { name: '栗红', hex: '#9D2235', hexes: ['#9D2235'], style: 'solid' },
      { name: '橙', hex: '#FF6A13', hexes: ['#FF6A13'], style: 'solid' },
      { name: '南瓜橙', hex: '#FF9016', hexes: ['#FF9016'], style: 'solid' },
      { name: '向日葵黄', hex: '#FEC600', hexes: ['#FEC600'], style: 'solid' },
      { name: '黄', hex: '#F4EE2A', hexes: ['#F4EE2A'], style: 'solid' },
    ],
  },
  {
    id: 'pla_matte',
    label: 'PLA Matte 哑光',
    colors: [
      { name: '象牙白', hex: '#FFFFFF', hexes: ['#FFFFFF'], style: 'matte' },
      { name: '骨白', hex: '#CBC6B8', hexes: ['#CBC6B8'], style: 'matte' },
      { name: '沙漠黄', hex: '#E8DBB7', hexes: ['#E8DBB7'], style: 'matte' },
      { name: '拿铁棕', hex: '#D3B7A7', hexes: ['#D3B7A7'], style: 'matte' },
      { name: '焦糖棕', hex: '#AE835B', hexes: ['#AE835B'], style: 'matte' },
      { name: '陶土红', hex: '#B15533', hexes: ['#B15533'], style: 'matte' },
      { name: '深棕', hex: '#7D6556', hexes: ['#7D6556'], style: 'matte' },
      { name: '黑巧棕', hex: '#4D3324', hexes: ['#4D3324'], style: 'matte' },
      { name: '炭黑', hex: '#1C1E21', hexes: ['#1C1E21'], style: 'matte' },
      { name: '水泥灰', hex: '#757575', hexes: ['#757575'], style: 'matte' },
      { name: '火山灰', hex: '#9B9EA0', hexes: ['#9B9EA0'], style: 'matte' },
      { name: '猩红', hex: '#DE4343', hexes: ['#DE4343'], style: 'matte' },
      { name: '暗红', hex: '#BB3D43', hexes: ['#BB3D43'], style: 'matte' },
      { name: '梅子红', hex: '#950051', hexes: ['#950051'], style: 'matte' },
      { name: '樱花粉', hex: '#E8AFCF', hexes: ['#E8AFCF'], style: 'matte' },
      { name: '丁香紫', hex: '#AE96D4', hexes: ['#AE96D4'], style: 'matte' },
      { name: '橘子橙', hex: '#F99963', hexes: ['#F99963'], style: 'matte' },
      { name: '柠檬黄', hex: '#F7D959', hexes: ['#F7D959'], style: 'matte' },
      { name: '苹果绿', hex: '#C2E189', hexes: ['#C2E189'], style: 'matte' },
      { name: '草绿', hex: '#61C680', hexes: ['#61C680'], style: 'matte' },
      { name: '深绿', hex: '#68724D', hexes: ['#68724D'], style: 'matte' },
      { name: '冰川蓝', hex: '#A3D8E1', hexes: ['#A3D8E1'], style: 'matte' },
      { name: '天空蓝', hex: '#56B7E6', hexes: ['#56B7E6'], style: 'matte' },
      { name: '海蓝', hex: '#0078BF', hexes: ['#0078BF'], style: 'matte' },
      { name: '藏青', hex: '#042F56', hexes: ['#042F56'], style: 'matte' },
    ],
  },
  {
    id: 'pla_silk',
    label: 'PLA Silk 丝绸',
    colors: [
      { name: '丝绸白', hex: '#F2F4F7', hexes: ['#F2F4F7'], style: 'silk' },
      { name: '丝绸银', hex: '#C8CDD0', hexes: ['#C8CDD0'], style: 'silk' },
      { name: '丝绸钛灰', hex: '#5E646C', hexes: ['#5E646C'], style: 'silk' },
      { name: '丝绸金', hex: '#F4A925', hexes: ['#F4A925'], style: 'silk' },
      { name: '丝绸香槟金', hex: '#DFC99B', hexes: ['#DFC99B'], style: 'silk' },
      { name: '丝绸古铜', hex: '#5E4B3C', hexes: ['#5E4B3C'], style: 'silk' },
      { name: '丝绸玫瑰金', hex: '#BA9594', hexes: ['#BA9594'], style: 'silk' },
      { name: '丝绸糖果红', hex: '#D02727', hexes: ['#D02727'], style: 'silk' },
      { name: '丝绸红', hex: '#A81E2B', hexes: ['#A81E2B'], style: 'silk' },
      { name: '丝绸粉', hex: '#F7ADA6', hexes: ['#F7ADA6'], style: 'silk' },
      { name: '丝绸紫', hex: '#8671CB', hexes: ['#8671CB'], style: 'silk' },
      { name: '丝绸蓝', hex: '#008BDA', hexes: ['#008BDA'], style: 'silk' },
      { name: '丝绸薄荷绿', hex: '#96DCB9', hexes: ['#96DCB9'], style: 'silk' },
      { name: '丝绸糖果绿', hex: '#018814', hexes: ['#018814'], style: 'silk' },
    ],
  },
  {
    id: 'pla_silk_dual',
    label: '丝绸双色/多色',
    colors: [
      { name: '丝绸金银双色', hex: '#F4A925', hexes: ['#F4A925', '#C8CDD0'], style: 'dual' },
      { name: '丝绸红金双色', hex: '#D02727', hexes: ['#D02727', '#F4A925'], style: 'dual' },
      { name: '丝绸蓝粉（夏威夷蓝）', hex: '#0077D6', hexes: ['#0077D6', '#F45B9A'], style: 'dual' },
      { name: '丝绸紫铜（午夜烈焰）', hex: '#6D28D9', hexes: ['#6D28D9', '#C2592A'], style: 'dual' },
      { name: '丝绸红绿（天鹅绒日食）', hex: '#C81E2B', hexes: ['#C81E2B', '#15803D'], style: 'dual' },
      { name: '丝绸孔雀蓝绿', hex: '#0066CC', hexes: ['#0066CC', '#00AE68'], style: 'dual' },
      { name: '丝绸蓝紫双色', hex: '#2563EB', hexes: ['#2563EB', '#9333EA'], style: 'dual' },
      { name: '丝绸黑金双色', hex: '#1F2329', hexes: ['#1F2329', '#E4B83A'], style: 'dual' },
      { name: '丝绸黑红双色', hex: '#1F2329', hexes: ['#1F2329', '#DC2626'], style: 'dual' },
      { name: '丝绸黑蓝双色', hex: '#1F2329', hexes: ['#1F2329', '#2563EB'], style: 'dual' },
      { name: '丝绸绿金双色', hex: '#16A34A', hexes: ['#16A34A', '#EAB308'], style: 'dual' },
      { name: '丝绸霓虹三色', hex: '#EF4444', hexes: ['#EF4444', '#FACC15', '#2563EB'], style: 'multi' },
      { name: '丝绸粉紫蓝渐变', hex: '#F472B6', hexes: ['#F472B6', '#C084FC', '#38BDF8'], style: 'multi' },
      { name: '丝绸彩虹多色', hex: '#EF4444', hexes: ['#EF4444', '#F97316', '#FACC15', '#22C55E', '#3B82F6', '#A855F7'], style: 'multi' },
    ],
  },
  {
    id: 'pla_special',
    label: '金属/星空/夜光/木纹',
    colors: [
      { name: '金属铱金', hex: '#B39B84', hexes: ['#B39B84'], style: 'silk' },
      { name: '金属古铜棕', hex: '#AA6443', hexes: ['#AA6443'], style: 'silk' },
      { name: '金属氧化绿', hex: '#1D7C6A', hexes: ['#1D7C6A'], style: 'silk' },
      { name: '金属钴蓝', hex: '#39699E', hexes: ['#39699E'], style: 'silk' },
      { name: '金属铁灰', hex: '#43403D', hexes: ['#43403D'], style: 'silk' },
      { name: '星空玛瑙黑', hex: '#2D2B28', hexes: ['#2D2B28'], style: 'sparkle' },
      { name: '星空猩红', hex: '#792B36', hexes: ['#792B36'], style: 'sparkle' },
      { name: '星空高山绿', hex: '#3F5443', hexes: ['#3F5443'], style: 'sparkle' },
      { name: '星空皇家紫', hex: '#483D8B', hexes: ['#483D8B'], style: 'sparkle' },
      { name: '星空金', hex: '#CEA629', hexes: ['#CEA629'], style: 'sparkle' },
      { name: '星空石板灰', hex: '#8E9089', hexes: ['#8E9089'], style: 'sparkle' },
      { name: '夜光绿', hex: '#A1FFAC', hexes: ['#A1FFAC'], style: 'glow' },
      { name: '夜光黄', hex: '#F8FF80', hexes: ['#F8FF80'], style: 'glow' },
      { name: '夜光粉', hex: '#F17B8F', hexes: ['#F17B8F'], style: 'glow' },
      { name: '夜光蓝', hex: '#7AC0E9', hexes: ['#7AC0E9'], style: 'glow' },
      { name: '夜光橙', hex: '#FF9D5B', hexes: ['#FF9D5B'], style: 'glow' },
      { name: '大理石白', hex: '#D6D3CD', hexes: ['#D6D3CD'], style: 'marble' },
      { name: '大理石红砖', hex: '#AD6354', hexes: ['#AD6354'], style: 'marble' },
      { name: '木质白橡', hex: '#D2B48C', hexes: ['#D2B48C'], style: 'matte' },
      { name: '木质黑胡桃', hex: '#6E4B32', hexes: ['#6E4B32'], style: 'matte' },
      { name: '木质红木', hex: '#8E4130', hexes: ['#8E4130'], style: 'matte' },
    ],
  },
  {
    id: 'petg',
    label: 'PETG HF / 透明',
    colors: [
      { name: 'PETG HF 白', hex: '#FFFFFF', hexes: ['#FFFFFF'], style: 'solid' },
      { name: 'PETG HF 黑', hex: '#000000', hexes: ['#000000'], style: 'solid' },
      { name: 'PETG HF 灰', hex: '#A3A6A6', hexes: ['#A3A6A6'], style: 'solid' },
      { name: 'PETG HF 奶油色', hex: '#F9DFB9', hexes: ['#F9DFB9'], style: 'solid' },
      { name: 'PETG HF 黄', hex: '#FFD00B', hexes: ['#FFD00B'], style: 'solid' },
      { name: 'PETG HF 橙', hex: '#F75403', hexes: ['#F75403'], style: 'solid' },
      { name: 'PETG HF 红', hex: '#EB3A3A', hexes: ['#EB3A3A'], style: 'solid' },
      { name: 'PETG HF 绿', hex: '#00AE42', hexes: ['#00AE42'], style: 'solid' },
      { name: 'PETG HF 青柠绿', hex: '#6EE53C', hexes: ['#6EE53C'], style: 'solid' },
      { name: 'PETG HF 森林绿', hex: '#39541A', hexes: ['#39541A'], style: 'solid' },
      { name: 'PETG HF 湖蓝', hex: '#1F79E5', hexes: ['#1F79E5'], style: 'solid' },
      { name: 'PETG HF 深蓝', hex: '#002E96', hexes: ['#002E96'], style: 'solid' },
      { name: '透明本色', hex: '#E8EEF2', hexes: ['#E8EEF2'], style: 'translucent' },
      { name: '透明灰', hex: '#8E969E', hexes: ['#8E969E'], style: 'translucent' },
      { name: '透明红', hex: '#EF4444', hexes: ['#EF4444'], style: 'translucent' },
      { name: '透明橙', hex: '#F97316', hexes: ['#F97316'], style: 'translucent' },
      { name: '透明青绿', hex: '#14B8A6', hexes: ['#14B8A6'], style: 'translucent' },
      { name: '透明浅蓝', hex: '#38BDF8', hexes: ['#38BDF8'], style: 'translucent' },
      { name: '透明紫', hex: '#8B5CF6', hexes: ['#8B5CF6'], style: 'translucent' },
    ],
  },
  {
    id: 'engineering',
    label: 'TPU / ABS / ASA / 碳纤',
    colors: [
      { name: 'TPU 95A 白', hex: '#FFFFFF', hexes: ['#FFFFFF'], style: 'solid' },
      { name: 'TPU 95A 黑', hex: '#181A1F', hexes: ['#181A1F'], style: 'solid' },
      { name: 'TPU 95A 灰', hex: '#8E9089', hexes: ['#8E9089'], style: 'solid' },
      { name: 'TPU 95A 红', hex: '#D92626', hexes: ['#D92626'], style: 'solid' },
      { name: 'TPU 95A 蓝', hex: '#0056B8', hexes: ['#0056B8'], style: 'solid' },
      { name: 'TPU 95A 荧光黄', hex: '#E5FF00', hexes: ['#E5FF00'], style: 'solid' },
      { name: 'ABS 白', hex: '#F8FAFC', hexes: ['#F8FAFC'], style: 'solid' },
      { name: 'ABS 银灰', hex: '#A6A9AA', hexes: ['#A6A9AA'], style: 'solid' },
      { name: 'ABS 黑', hex: '#141619', hexes: ['#141619'], style: 'solid' },
      { name: 'ABS 橙', hex: '#FF6A13', hexes: ['#FF6A13'], style: 'solid' },
      { name: 'ABS 天蓝', hex: '#0086D6', hexes: ['#0086D6'], style: 'solid' },
      { name: 'ASA 白', hex: '#F8FAFC', hexes: ['#F8FAFC'], style: 'matte' },
      { name: 'ASA 灰', hex: '#8E9089', hexes: ['#8E9089'], style: 'matte' },
      { name: 'ASA 黑', hex: '#141619', hexes: ['#141619'], style: 'matte' },
      { name: 'ASA 绿', hex: '#00AE42', hexes: ['#00AE42'], style: 'matte' },
      { name: 'ASA 蓝', hex: '#0056B8', hexes: ['#0056B8'], style: 'matte' },
      { name: '碳纤黑 (CF)', hex: '#23262B', hexes: ['#23262B'], style: 'sparkle' },
    ],
  },
];

function normalizeHexList(hexes, fallbackHex = '#94A3B8') {
  const fb = /^#[0-9A-F]{6}$/i.test(String(fallbackHex || '')) ? String(fallbackHex).toUpperCase() : '#94A3B8';
  if (!Array.isArray(hexes) || !hexes.length) return [fb];
  const out = hexes
    .map((h) => String(h || '').trim().toUpperCase())
    .filter((h) => /^#[0-9A-F]{6}$/.test(h));
  return out.length ? out : [fb];
}

function swatchBackground(hexes, style = 'solid') {
  const list = normalizeHexList(hexes);
  if (list.length >= 3) {
    return `conic-gradient(${[...list, list[0]].join(', ')})`;
  }
  if (list.length === 2) {
    return `linear-gradient(135deg, ${list[0]} 0%, ${list[0]} 47%, ${list[1]} 53%, ${list[1]} 100%)`;
  }
  const c = list[0];
  if (style === 'silk') {
    return `linear-gradient(135deg, ${liftHex(c, 0.45)} 0%, ${c} 52%, ${shadeHex(c, 0.65)} 100%)`;
  }
  if (style === 'translucent') {
    return c === '#E8EEF2'
      ? 'repeating-conic-gradient(#e2e8f0 0% 25%, #ffffff 0% 50%) 50% / 8px 8px'
      : `radial-gradient(circle at 32% 32%, ${liftHex(c, 0.72)}, ${c} 68%, ${shadeHex(c, 0.72)})`;
  }
  if (style === 'sparkle') {
    return `radial-gradient(circle at 30% 30%, ${liftHex(c, 0.35)}, ${c} 58%, ${shadeHex(c, 0.55)})`;
  }
  if (style === 'glow') {
    return `radial-gradient(circle at 35% 35%, #ffffff, ${c} 55%, ${shadeHex(c, 0.78)})`;
  }
  return c;
}

function swatchBarBackground(hexes, style = 'solid') {
  const list = normalizeHexList(hexes);
  if (list.length >= 2) {
    return `linear-gradient(90deg, ${list.join(', ')})`;
  }
  return swatchBackground(list, style);
}

function FilamentColorPalette({
  colorHex,
  colorHexes,
  colorStyle = 'solid',
  colorName,
  usedColors = [],
  onPick,
  compact = false,
}) {
  const [tab, setTab] = useState('pla_basic');
  const hexList = normalizeHexList(colorHexes, colorHex);
  const isDualMode = hexList.length >= 2;
  const primaryHex = hexList[0];
  const secondaryHex = hexList[1] || '#F4A925';

  const items = useMemo(() => {
    if (tab === 'used') return usedColors;
    return COLOR_CATEGORIES.find((c) => c.id === tab)?.colors || COLOR_CATEGORIES[0].colors;
  }, [tab, usedColors]);

  return (
    <div className={`fl-palette-panel ${compact ? 'is-compact' : ''}`}>
      <div className="fl-palette-head">
        <div className="fl-palette-tabs" role="tablist" aria-label="拓竹官方耗材色系">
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
          {usedColors.length > 0 && (
            <button type="button" className={tab === 'used' ? 'active' : ''} onClick={() => setTab('used')}>
              已用 ({usedColors.length})
            </button>
          )}
        </div>

        <div className="fl-palette-tools">
          <div className="fl-mode-switch" role="group" aria-label="单色或双色模式">
            <button
              type="button"
              className={!isDualMode ? 'active' : ''}
              onClick={() => onPick({ hex: primaryHex, hexes: [primaryHex], style: colorStyle === 'dual' || colorStyle === 'multi' ? 'solid' : colorStyle, name: null })}
            >
              单色
            </button>
            <button
              type="button"
              className={isDualMode ? 'active' : ''}
              onClick={() => onPick({ hex: primaryHex, hexes: [primaryHex, secondaryHex], style: 'dual', name: null })}
            >
              双色
            </button>
          </div>

          <label className="fl-color-picker" title={isDualMode ? '选择主色' : '点击自由取色'}>
            <input
              type="color"
              value={primaryHex}
              onChange={(e) => {
                const v = e.target.value.toUpperCase();
                const nextHexes = isDualMode ? [v, ...hexList.slice(1)] : [v];
                onPick({ hex: v, hexes: nextHexes, style: isDualMode ? (nextHexes.length >= 3 ? 'multi' : 'dual') : colorStyle, name: null });
              }}
            />
            <span>{isDualMode ? '主色' : '取色'}</span>
            <code className="fl-color-hex-code">{primaryHex}</code>
          </label>

          {isDualMode && (
            <label className="fl-color-picker" title="选择双色副色">
              <input
                type="color"
                value={secondaryHex}
                onChange={(e) => {
                  const v = e.target.value.toUpperCase();
                  const nextHexes = [primaryHex, v];
                  onPick({ hex: primaryHex, hexes: nextHexes, style: 'dual', name: null });
                }}
              />
              <span>副色</span>
              <code className="fl-color-hex-code">{secondaryHex}</code>
            </label>
          )}
        </div>
      </div>

      <div className="fl-palette-swatches with-labels">
        {items.map((c, idx) => {
          const itemHexes = normalizeHexList(c.hexes, c.hex);
          const itemStyle = c.style || (itemHexes.length >= 3 ? 'multi' : itemHexes.length === 2 ? 'dual' : 'solid');
          const selected =
            itemHexes.join(',') === hexList.join(',') && (!colorName || colorName === c.name);
          return (
            <button
              key={`${c.name}-${itemHexes.join('-')}-${idx}`}
              type="button"
              className={`fl-swatch-chip ${selected ? 'selected' : ''}`}
              title={`${c.name} (${itemHexes.join(' / ')})`}
              onClick={() =>
                onPick({
                  hex: itemHexes[0],
                  hexes: itemHexes,
                  style: itemStyle,
                  name: c.name,
                })
              }
            >
              <span className="fl-swatch-chip-dot" style={{ background: swatchBackground(itemHexes, itemStyle) }} />
              <span>{c.name}</span>
            </button>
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
export function SpoolSVG({
  colorHex = '#94A3B8',
  colorHexes = null,
  colorStyle = 'solid',
  percent = null,
  isEmpty = false,
  isUnopened = false,
  size = 104,
  uid = 'sp',
}) {
  const safeId = uid.replace(/[^a-zA-Z0-9_-]/g, '');
  const hexList = normalizeHexList(colorHexes, colorHex);
  const baseColor = hexList[0];
  const isDual = hexList.length === 2;
  const isMulti = hexList.length >= 3;
  const lightColor = liftHex(baseColor, colorStyle === 'silk' ? 0.48 : 0.32);
  const darkColor = shadeHex(baseColor, colorStyle === 'matte' ? 0.78 : 0.62);
  const grooveColor = shadeHex(baseColor, 0.76);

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

  // Deterministic sparkle/marble flecks positioned inside the filament ring
  const flecks = useMemo(() => {
    if (isEmpty || !['sparkle', 'marble'].includes(colorStyle) || filR <= innerCoreR + 3) return [];
    const pts = [];
    for (let i = 0; i < 14; i += 1) {
      const ang = (i * 2.39996) % (Math.PI * 2);
      const frac = 0.18 + ((i * 37) % 72) / 100;
      const r = innerCoreR + 2 + (filR - innerCoreR - 3) * frac;
      pts.push({
        cx: 60 + Math.cos(ang) * r,
        cy: 58 + Math.sin(ang) * r,
        r: colorStyle === 'sparkle' ? (i % 3 === 0 ? 1.25 : 0.85) : i % 2 === 0 ? 1.15 : 0.8,
      });
    }
    return pts;
  }, [isEmpty, colorStyle, filR, innerCoreR]);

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
        {isDual ? (
          <linearGradient id={`fil-${safeId}`} x1="12%" y1="12%" x2="88%" y2="88%">
            <stop offset="0%" stopColor={liftHex(hexList[0], 0.34)} />
            <stop offset="38%" stopColor={hexList[0]} />
            <stop offset="50%" stopColor={shadeHex(hexList[0], 0.82)} />
            <stop offset="54%" stopColor={hexList[1]} />
            <stop offset="76%" stopColor={liftHex(hexList[1], 0.28)} />
            <stop offset="100%" stopColor={shadeHex(hexList[1], 0.65)} />
          </linearGradient>
        ) : isMulti ? (
          <linearGradient id={`fil-${safeId}`} x1="8%" y1="14%" x2="92%" y2="86%">
            {hexList.map((h, i) => (
              <stop
                key={`${h}-${i}`}
                offset={`${Math.round((i / Math.max(1, hexList.length - 1)) * 100)}%`}
                stopColor={h}
              />
            ))}
          </linearGradient>
        ) : colorStyle === 'silk' ? (
          <linearGradient id={`fil-${safeId}`} x1="15%" y1="10%" x2="85%" y2="90%">
            <stop offset="0%" stopColor={shadeHex(baseColor, 0.72)} />
            <stop offset="28%" stopColor={liftHex(baseColor, 0.48)} />
            <stop offset="52%" stopColor={baseColor} />
            <stop offset="74%" stopColor={liftHex(baseColor, 0.3)} />
            <stop offset="100%" stopColor={shadeHex(baseColor, 0.56)} />
          </linearGradient>
        ) : (
          <radialGradient id={`fil-${safeId}`} cx="36%" cy="32%" r="68%">
            <stop offset="0%" stopColor={lightColor} />
            <stop offset="52%" stopColor={baseColor} />
            <stop offset="100%" stopColor={darkColor} />
          </radialGradient>
        )}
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
            <circle
              cx="60"
              cy="58"
              r={filR}
              fill={`url(#fil-${safeId})`}
              fillOpacity={colorStyle === 'translucent' ? 0.78 : 1}
            />
            {strandRings.map((r, idx) => {
              const ringColor = isMulti
                ? hexList[idx % hexList.length]
                : isDual
                  ? idx % 2 === 0
                    ? shadeHex(hexList[0], 0.85)
                    : shadeHex(hexList[1], 0.85)
                  : grooveColor;
              return (
                <circle
                  key={idx}
                  cx="60"
                  cy="58"
                  r={r}
                  fill="none"
                  stroke={ringColor}
                  strokeWidth={isMulti ? '2.1' : isDual ? '1.35' : '0.9'}
                  strokeOpacity={isMulti ? '0.82' : isDual ? '0.62' : '0.45'}
                />
              );
            })}
            {/* Sparkle / Marble texture flecks */}
            {flecks.map((pt, i) => (
              <circle
                key={`fl-${i}`}
                cx={pt.cx}
                cy={pt.cy}
                r={pt.r}
                fill={colorStyle === 'sparkle' ? '#FFFFFF' : '#44403C'}
                fillOpacity={colorStyle === 'sparkle' ? 0.72 : 0.42}
              />
            ))}
            {/* Glow aura */}
            {colorStyle === 'glow' && (
              <circle
                cx="60"
                cy="58"
                r={filR - 1}
                fill="none"
                stroke={liftHex(baseColor, 0.55)}
                strokeWidth="2.4"
                strokeOpacity="0.65"
              />
            )}
            {/* Specular sheen arc (brighter for silk / dual / translucent) */}
            <path
              d={`M ${60 - filR * 0.65} ${58 - filR * 0.52} A ${filR * 0.85} ${filR * 0.85} 0 0 1 ${60 + filR * 0.55} ${58 - filR * 0.62}`}
              fill="none"
              stroke="rgba(255,255,255,0.55)"
              strokeWidth={colorStyle === 'silk' || isDual || colorStyle === 'translucent' ? '3.4' : '2.4'}
              strokeLinecap="round"
            />
            {(colorStyle === 'silk' || isDual) && (
              <path
                d={`M ${60 + filR * 0.52} ${58 + filR * 0.55} A ${filR * 0.82} ${filR * 0.82} 0 0 1 ${60 - filR * 0.42} ${58 + filR * 0.65}`}
                fill="none"
                stroke="rgba(255,255,255,0.34)"
                strokeWidth="2.4"
                strokeLinecap="round"
              />
            )}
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
    color_hex: '#C12E1F',
    color_hexes: ['#C12E1F'],
    color_style: 'solid',
    color_name: '红',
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
    const hexList = normalizeHexList(sp.color_hexes, sp.color_hex || '#94A3B8');
    setEditForm({
      name: sp.name || '',
      brand: sp.brand || '',
      material: sp.material || 'PLA',
      subtype: sp.subtype || '',
      color_hex: hexList[0],
      color_hexes: hexList,
      color_style: sp.color_style || (hexList.length >= 3 ? 'multi' : hexList.length === 2 ? 'dual' : 'solid'),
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
        color_hexes: normalizeHexList(editForm.color_hexes, editForm.color_hex),
        color_style: editForm.color_style || 'solid',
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

  async function handleDryReset(sp, e) {
    if (e) e.stopPropagation();
    if (!sp || busy) return;
    const prevLib = lib;
    const cycleDays = sp.drying?.cycle_days || 30;
    const nowIso = new Date().toISOString();
    setError('');
    setNotice('');
    setNoticeTone('ok');

    // Instant 0ms optimistic flip to dry icon & full countdown
    if (lib && Array.isArray(lib.spools)) {
      const nextSpools = lib.spools.map((item) =>
        item.id === sp.id
          ? {
              ...item,
              last_dried_at: nowIso,
              drying: {
                ...(item.drying || {}),
                applicable: true,
                state: 'dry',
                cycle_days: cycleDays,
                days_elapsed: 0,
                days_remaining: cycleDays,
                percent_remaining: 100,
                last_dried_at: nowIso,
              },
            }
          : item,
      );
      const nextDamp = nextSpools.filter((s) => s.drying?.applicable && s.drying?.state === 'damp').length;
      setLib({
        ...lib,
        spools: nextSpools,
        summary: { ...(lib.summary || {}), damp: nextDamp },
      });
    }

    setBusy(`dry:${sp.id}`);
    try {
      const res = await writeLib(`/api/materials/library/spools/${encodeURIComponent(sp.id)}/dry-reset`, 'POST', {});
      setLib(res.library);
      const d = res.spool?.drying;
      setNotice(`已重置「${sp.name}」干燥状态，重新开始 ${d?.cycle_days || cycleDays} 天防潮倒计时。`);
    } catch (err) {
      if (prevLib) setLib(prevLib);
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
      const hexList = normalizeHexList(sp.color_hexes, sp.color_hex);
      const hex = hexList[0];
      const name = String(sp.color_name || hex).trim();
      const style = sp.color_style || (hexList.length >= 3 ? 'multi' : hexList.length === 2 ? 'dual' : 'solid');
      const key = `${hexList.join(',')}|${name}`;
      if (seen.has(key)) continue;
      seen.add(key);
      out.push({ name, hex, hexes: hexList, style });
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
      } else if (matFilter === 'damp') {
        if (!sp.drying?.applicable || sp.drying?.state !== 'damp') return false;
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
        // Optimistically return displaced third-party occupant in target AMS slot to the vacated source box (or its previous drybox)
        if (targetSlotKey && item.ams_slot?.slot_key === targetSlotKey && !item.rfid_uuid) {
          const srcBoxObj = boxes.find((b) => b.id === sp.box_id);
          const canUseSrc = srcBoxObj && ['drybox', 'cabinet', 'shelf'].includes(srcBoxObj.kind);
          const hasPrev =
            item.previous_box_id &&
            boxes.some((b) => b.id === item.previous_box_id && ['drybox', 'cabinet', 'shelf'].includes(b.kind));
          const retBox = canUseSrc ? sp.box_id : hasPrev ? item.previous_box_id : defaultStorageBoxId || 'box-dry-a';
          return { ...item, box_id: retBox, previous_box_id: retBox, ams_slot: null };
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
        <div className="fl-spool-head-wrap">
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
          {sp.drying?.applicable && (() => {
            const d = sp.drying;
            const dState = d.state || 'dry';
            const remDays = Math.ceil(Number(d.days_remaining || 0));
            const label =
              dState === 'damp'
                ? '潮湿'
                : dState === 'warning'
                  ? `剩 ${Math.max(1, remDays)} 天`
                  : `干燥 ${remDays}天`;
            const tip =
              dState === 'damp'
                ? `已超过 ${d.cycle_days} 天防潮周期（建议烘干：${d.recommended_temp_c} · ${d.recommended_hours}）。点击立即重置为干燥`
                : dState === 'warning'
                  ? `防潮倒计时即将到期（剩余约 ${d.days_remaining} 天 / ${d.cycle_days} 天，建议烘干：${d.recommended_temp_c} · ${d.recommended_hours}）。点击立即重置为干燥`
                  : `干燥良好（剩余约 ${d.days_remaining} 天 / ${d.cycle_days} 天，参考烘干：${d.recommended_temp_c} · ${d.recommended_hours}）。点击可重新计时`;
            return (
              <div className="fl-spool-dry-row">
                <button
                  type="button"
                  className={`fl-dry-pill is-${dState}`}
                  title={tip}
                  aria-label={tip}
                  disabled={busy === `dry:${sp.id}`}
                  onClick={(e) => handleDryReset(sp, e)}
                >
                  {dState === 'dry' ? <Sun size={12} /> : <Droplets size={12} />}
                  <span>{label}</span>
                </button>
              </div>
            );
          })()}
        </div>

        <div className="fl-spool-stage">
          <SpoolSVG
            colorHex={sp.color_hex}
            colorHexes={sp.color_hexes}
            colorStyle={sp.color_style}
            percent={pct}
            isEmpty={isEmpty}
            isUnopened={isUnopened}
            size={108}
            uid={sp.id}
          />
        </div>

        <div className="fl-spool-info">
          <div className="fl-spool-title-row">
            <span className="fl-color-chip" style={{ background: swatchBackground(sp.color_hexes || [sp.color_hex], sp.color_style) }} />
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
                  background: isEmpty ? 'transparent' : swatchBarBackground(sp.color_hexes || [sp.color_hex], sp.color_style),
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
                className={`fl-btn dry-btn ${sp.drying?.state === 'damp' ? 'is-damp' : sp.drying?.state === 'warning' ? 'is-warn' : ''}`}
                disabled={!!busy}
                onClick={(e) => handleDryReset(sp, e)}
                title={
                  sp.drying?.applicable
                    ? `点击立即重置干燥状态并重新开始 ${sp.drying.cycle_days} 天倒计时（参考烘干：${sp.drying.recommended_temp_c} · ${sp.drying.recommended_hours}）`
                    : '重置干燥状态'
                }
              >
                <Sun size={14} />
                干燥重置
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
          {(summary.damp || 0) > 0 && (
            <button
              className={`damp-chip ${matFilter === 'damp' ? 'selected' : ''}`}
              onClick={() => setMatFilter(matFilter === 'damp' ? 'all' : 'damp')}
            >
              待烘干 ({summary.damp})
            </button>
          )}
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
                        style={{ background: swatchBackground(sp.color_hexes || [sp.color_hex], sp.color_style) }}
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
                  colorHexes={newForm.color_hexes}
                  colorStyle={newForm.color_style}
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
                  <span>
                    实时拟物料盘预览
                    {newForm.color_hexes?.length >= 2 ? ` · ${newForm.color_hexes.length === 2 ? '双色丝绸' : '多色渐变'}` : ''}
                  </span>
                </div>
              </div>

              <FilamentColorPalette
                colorHex={newForm.color_hex}
                colorHexes={newForm.color_hexes}
                colorStyle={newForm.color_style}
                colorName={newForm.color_name}
                usedColors={usedColorOptions}
                onPick={({ hex, hexes, style, name }) =>
                  setNewForm((f) => ({
                    ...f,
                    color_hex: hex,
                    color_hexes: hexes,
                    color_style: style,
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
              <div className="fl-modal-preview">
                <SpoolSVG
                  colorHex={editForm.color_hex}
                  colorHexes={editForm.color_hexes}
                  colorStyle={editForm.color_style}
                  percent={
                    editForm.remaining_grams !== '' && editForm.remaining_grams != null
                      ? Math.round((Number(editForm.remaining_grams) / (Number(editForm.nominal_weight_g) || 1000)) * 100)
                      : editSpool.remaining_percent
                  }
                  isEmpty={editForm.remaining_grams !== '' && Number(editForm.remaining_grams) <= 0}
                  isUnopened={boxes.find((b) => b.id === editForm.box_id)?.kind === 'unopened_stock'}
                  size={96}
                  uid="preview-edit"
                />
                <div>
                  <strong>
                    {editForm.material} {editForm.subtype} · {editForm.color_name || '自定义色'}
                  </strong>
                  <span>
                    实时拟物料盘预览
                    {editForm.color_hexes?.length >= 2 ? ` · ${editForm.color_hexes.length === 2 ? '双色丝绸' : '多色渐变'}` : ''}
                  </span>
                </div>
              </div>
              <FilamentColorPalette
                colorHex={editForm.color_hex}
                colorHexes={editForm.color_hexes}
                colorStyle={editForm.color_style}
                colorName={editForm.color_name}
                usedColors={usedColorOptions}
                compact
                onPick={({ hex, hexes, style, name }) =>
                  setEditForm((f) => ({
                    ...f,
                    color_hex: hex,
                    color_hexes: hexes,
                    color_style: style,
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
