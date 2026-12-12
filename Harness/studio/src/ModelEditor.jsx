import React, { Suspense, lazy, useEffect, useRef, useState } from 'react';
import {
  Upload,
  Wand2,
  Sparkles,
  Sliders,
  Download,
  ExternalLink,
  RotateCw,
  Scissors,
  Layers,
  Wrench,
  Trash2,
  CheckCircle2,
  AlertCircle,
  AlertTriangle,
  History,
  FolderInput,
  Type,
  CircleDot,
  FlipHorizontal,
  Box,
  Palette,
  Plus,
  X,
  RotateCcw,
  Lock,
  Unlock,
  PackageCheck,
} from 'lucide-react';
import { requestJson } from './request-json';
import './model-editor.css';

const ModelViewer = lazy(() => import('./ModelViewer'));

const QUICK_AI_PROMPTS = [
  '把模型整体高度等比缩放到 100mm',
  '把底部切掉 2mm 让底面彻底放平',
  '在底部增加一个 3mm 厚的圆形底座',
  '在顶部正中打一个 4mm 钥匙扣挂孔',
  '整体切换为 AMS 2 号耗材颜色',
  '底部 5mm 用 AMS 2 号色，主体用 AMS 1 号色',
];

let _edCsrfToken = '';

async function ensureCsrfToken(forceRefresh = false) {
  if (!_edCsrfToken || forceRefresh) {
    const s = await requestJson('/api/prepared/session');
    _edCsrfToken = s.csrf_token || '';
  }
  return _edCsrfToken;
}

async function writeEditor(url, method, body) {
  const sendWith = (token) =>
    requestJson(url, {
      method,
      headers: {
        'Content-Type': 'application/json',
        'X-PrintLab-CSRF': token,
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  const token = await ensureCsrfToken(false);
  try {
    return await sendWith(token);
  } catch (err) {
    if (String(err?.message || '').includes('403') || String(err?.message || '').includes('CSRF')) {
      const fresh = await ensureCsrfToken(true);
      return sendWith(fresh);
    }
    throw err;
  }
}

function makeJobId() {
  return `job-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
}

function fmtBytes(n) {
  if (!n || n <= 0) return '0 B';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(2)} MB`;
}

async function uploadBinaryWithProgress(file, jobId, onUploadProgress) {
  const runOnce = (token) =>
    new Promise((resolve, reject) => {
      const params = new URLSearchParams({
        filename: file.name,
        name: file.name.replace(/\.[^.]+$/, ''),
        job_id: jobId,
      });
      const xhr = new XMLHttpRequest();
      xhr.open('POST', `/api/editor/import/upload-binary?${params.toString()}`, true);
      xhr.withCredentials = true;
      xhr.setRequestHeader('Content-Type', 'application/octet-stream');
      xhr.setRequestHeader('X-PrintLab-CSRF', token);

      xhr.upload.onprogress = (ev) => {
        if (ev.lengthComputable && typeof onUploadProgress === 'function') {
          onUploadProgress(ev.loaded, ev.total);
        }
      };
      xhr.upload.onload = () => {
        if (typeof onUploadProgress === 'function') {
          onUploadProgress(file.size, file.size, true);
        }
      };
      xhr.onerror = () => reject(new Error('网络中断，上传模型文件失败'));
      xhr.ontimeout = () => reject(new Error('上传超时，请检查局域网连接'));
      xhr.onload = () => {
        let parsed = null;
        try {
          parsed = JSON.parse(xhr.responseText || '{}');
        } catch {
          parsed = null;
        }
        if (xhr.status >= 200 && xhr.status < 300 && parsed) {
          resolve(parsed);
        } else {
          const msg = parsed?.detail || `上传失败（HTTP ${xhr.status}）`;
          const err = new Error(typeof msg === 'string' ? msg : JSON.stringify(msg));
          err.status = xhr.status;
          reject(err);
        }
      };
      xhr.send(file);
    });

  const token = await ensureCsrfToken(false);
  try {
    return await runOnce(token);
  } catch (err) {
    if (err?.status === 403) {
      const fresh = await ensureCsrfToken(true);
      return runOnce(fresh);
    }
    throw err;
  }
}

function fmtDims(dims) {
  if (!Array.isArray(dims) || dims.length < 3) return '—';
  return dims.map((n) => Number(n).toFixed(1)).join(' × ') + ' mm';
}

function fmtTime(t) {
  if (!t) return '';
  const d = new Date(t);
  return Number.isNaN(+d)
    ? ''
    : d.toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

function isLightHex(hex) {
  const c = String(hex || '').replace('#', '');
  if (c.length < 6) return false;
  const r = parseInt(c.slice(0, 2), 16);
  const g = parseInt(c.slice(2, 4), 16);
  const b = parseInt(c.slice(4, 6), 16);
  return (r * 299 + g * 587 + b * 114) / 1000 > 205;
}

function makeDefaultPlane(id, axis = 'z') {
  return {
    id,
    axis,
    ratio: 0.5,
    pos_x: 0.5,
    pos_y: 0.5,
    pos_z: 0.5,
    rot_x: 0,
    rot_y: 0,
    rot_z: 0,
    size_u: 1.15,
    size_v: 1.15,
    cut_scope: 'full',
    flip_normal: false,
  };
}

export default function ModelEditor({ projects = [] }) {
  const [sessions, setSessions] = useState([]);
  const [amsPalette, setAmsPalette] = useState({ ams_slots: [], library_spools: [] });
  const [activeId, setActiveId] = useState('');
  const [session, setSession] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState('');
  const [progress, setProgress] = useState(null); // { percent, stage, detail }
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [dragOver, setDragOver] = useState(false);

  const [panelTab, setPanelTab] = useState('ai'); // 'ai' | 'ams' | 'split' | 'analyze' | 'manual'
  const [aiPrompt, setAiPrompt] = useState('');
  const [analyzeNotes, setAnalyzeNotes] = useState('');
  const [importProjId, setImportProjId] = useState('');

  // Instant solid AMS preview (0ms client-side tinting, only bakes on "确认 AI 上色" or download confirm!)
  const [pendingSolidColor, setPendingSolidColor] = useState(null);
  const [downloadConfirmAction, setDownloadConfirmAction] = useState(null); // null | 'bambu' | '3mf' | 'stl'

  // Auto-split state (AI split + live 3D custom cutting planes with oblique rotate & local resize)
  const [splitMode, setSplitMode] = useState('ai'); // 'ai' | 'custom'
  const [splitPrompt, setSplitPrompt] = useState('');
  const [splitTargetParts, setSplitTargetParts] = useState(''); // '' = AI auto, or '2'|'3'|'4'|'6'
  const [splitConnector, setSplitConnector] = useState('snap_peg'); // 'snap_peg' | 'dowel_pin' | 'none'
  const [splitClearance, setSplitClearance] = useState('0.25');
  const [customCutPlanes, setCustomCutPlanes] = useState(() => [makeDefaultPlane('p1', 'z')]);
  const [selectedPlaneId, setSelectedPlaneId] = useState('p1');
  const [gizmoMode, setGizmoMode] = useState('translate'); // 'translate' | 'rotate' | 'scale'

  function updateCutPlane(planeId, patch) {
    setCustomCutPlanes((prev) =>
      prev.map((p) => {
        if (p.id !== planeId) return p;
        const merged = { ...p, ...patch };
        // If sliders changed rot/axis directly, drop cached gizmo normal/u_axis/v_axis so backend recomputes from Euler
        if (
          ('axis' in patch || 'rot_x' in patch || 'rot_y' in patch || 'rot_z' in patch) &&
          !('normal' in patch)
        ) {
          delete merged.normal;
          delete merged.u_axis;
          delete merged.v_axis;
        }
        return merged;
      })
    );
  }

  // AMS color controls
  const [amsMode, setAmsMode] = useState('solid'); // 'solid' | 'height_bands' | 'parts'
  const [bandUnit, setBandUnit] = useState('pct'); // 'pct' | 'mm'
  const [heightBands, setHeightBands] = useState([
    { region: '底部', z_max_pct: 20, z_max_mm: 5, ams_slot: 2 },
    { region: '主体', z_max_pct: 100, z_max_mm: 100, ams_slot: 1 },
  ]);
  const [partSlots, setPartSlots] = useState([]);

  // Manual quick controls
  const [scaleTargetZ, setScaleTargetZ] = useState('');
  const [scalePercent, setScalePercent] = useState('120');
  const [cutBottomMm, setCutBottomMm] = useState('2');
  const [baseShape, setBaseShape] = useState('cylinder');
  const [baseThick, setBaseThick] = useState('3');
  const [baseMargin, setBaseMargin] = useState('4');
  const [holeAxis, setHoleAxis] = useState('z');
  const [holeDiam, setHoleDiam] = useState('4');
  const [textStr, setTextStr] = useState('BAMBU');
  const [textMode, setTextMode] = useState('emboss');
  const [textFace, setTextFace] = useState('top');
  const [textSize, setTextSize] = useState('10');

  const fileInputRef = useRef(null);
  const pollTimerRef = useRef(null);

  const builtProjects = projects.filter((p) => p.status !== 'archived' && p.current_revision);

  function stopProgressPolling() {
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
  }

  function startServerProgressPolling(jobId, { basePct = 0, spanPct = 100 } = {}) {
    stopProgressPolling();
    pollTimerRef.current = setInterval(async () => {
      try {
        const p = await requestJson(`/api/editor/progress/${encodeURIComponent(jobId)}`);
        if (!p) return;
        const mapped = Math.min(99, Math.round(basePct + (Number(p.percent || 0) / 100) * spanPct));
        setProgress((prev) => ({
          percent: Math.max(prev?.percent || 0, p.done ? 100 : mapped),
          stage: p.stage || prev?.stage || '服务端处理中…',
          detail: p.detail || prev?.detail || '',
        }));
      } catch {
        // Ignore transient polling hiccups
      }
    }, 350);
  }

  useEffect(() => () => stopProgressPolling(), []);

  async function loadSessions(selectId = '') {
    try {
      const res = await requestJson('/api/editor/sessions');
      const list = Array.isArray(res?.sessions) ? res.sessions : [];
      setSessions(list);
      if (res?.ams_palette) setAmsPalette(res.ams_palette);
      const target = selectId || activeId || list[0]?.id || '';
      if (target) {
        setActiveId(target);
        const detail = await requestJson(`/api/editor/sessions/${encodeURIComponent(target)}`);
        setSession(detail.session);
      } else {
        setActiveId('');
        setSession(null);
      }
      setError('');
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadSessions();
  }, []);

  // Sync part slot selectors & clear temporary preview when session/version changes
  useEffect(() => {
    setPendingSolidColor(null);
    setDownloadConfirmAction(null);
    const parts = session?.current?.metrics?.parts_summary || [];
    if (parts.length > 1) {
      const existing = session?.current?.ams_colors?.mode === 'parts'
        ? session.current.ams_colors.assignments || []
        : [];
      setPartSlots(
        parts.map((p, i) => ({
          region: p.name || `部件 ${i + 1}`,
          ams_slot: existing[i]?.ams_slot || ((i % 4) + 1),
          z_range_mm: p.z_range_mm,
          face_pct: p.face_pct,
        }))
      );
    } else {
      setPartSlots([]);
    }
    if (session?.current?.split_state?.is_split) {
      setPanelTab('split');
    }
  }, [session?.id, session?.current_revision]);

  async function selectSession(sid) {
    setActiveId(sid);
    setError('');
    setNotice('');
    try {
      const detail = await requestJson(`/api/editor/sessions/${encodeURIComponent(sid)}`);
      setSession(detail.session);
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleUploadFile(file) {
    if (!file || busy) return;
    if (file.size > 150 * 1024 * 1024) {
      setError(`文件体积为 ${fmtBytes(file.size)}，超过了 150 MB 上传上限。`);
      return;
    }
    const jobId = makeJobId();
    setBusy('upload');
    setError('');
    setNotice('');
    setProgress({
      percent: 2,
      stage: '正在上传模型文件到服务端…',
      detail: `${file.name}（0 / ${fmtBytes(file.size)}）`,
    });
    let serverPollStarted = false;
    try {
      const res = await uploadBinaryWithProgress(file, jobId, (loaded, total, doneUpload) => {
        const ratio = total > 0 ? Math.min(1, loaded / total) : 0;
        const pct = Math.max(2, Math.round(ratio * 45));
        if (doneUpload || ratio >= 1) {
          setProgress({
            percent: 46,
            stage: '文件上传完成，正在服务端解析 3D 网格…',
            detail: `${file.name}（${fmtBytes(total)}）`,
          });
          if (!serverPollStarted) {
            serverPollStarted = true;
            startServerProgressPolling(jobId, { basePct: 45, spanPct: 55 });
          }
        } else {
          setProgress({
            percent: pct,
            stage: '正在上传模型文件到服务端…',
            detail: `${file.name}（${fmtBytes(loaded)} / ${fmtBytes(total)} · ${Math.round(ratio * 100)}%）`,
          });
        }
      });
      stopProgressPolling();
      setProgress({ percent: 100, stage: '导入完成！', detail: res.session?.name || file.name });
      setSessions(res.sessions || []);
      setSession(res.session);
      setActiveId(res.session.id);
      setNotice(`已导入「${res.session.name}」，可直接 3D 预览、分配 AMS 颜色、AI 分析或一句话修改。`);
    } catch (err) {
      stopProgressPolling();
      setError(err.message);
    } finally {
      setBusy('');
      setTimeout(() => setProgress(null), 900);
    }
  }

  async function handleImportProject(pid) {
    const targetPid = pid || importProjId;
    if (!targetPid || busy) return;
    const jobId = makeJobId();
    setBusy('import-proj');
    setError('');
    setNotice('');
    setProgress({ percent: 6, stage: `正在从项目 ${targetPid} 导入模型…`, detail: '读取已构建模型并生成可编辑网格' });
    startServerProgressPolling(jobId, { basePct: 5, spanPct: 95 });
    try {
      const res = await writeEditor('/api/editor/import/project', 'POST', { project_id: targetPid, job_id: jobId });
      stopProgressPolling();
      setProgress({ percent: 100, stage: '项目导入完成！', detail: res.session?.name || targetPid });
      setSessions(res.sessions || []);
      setSession(res.session);
      setActiveId(res.session.id);
      setNotice(`已从项目 ${targetPid} 导入模型，实时 3D 预览已就绪。`);
    } catch (err) {
      stopProgressPolling();
      setError(err.message);
    } finally {
      setBusy('');
      setTimeout(() => setProgress(null), 900);
    }
  }

  async function handleAiEdit(customPrompt = null) {
    const text = (customPrompt ?? aiPrompt).trim();
    if (!session || !text || busy) return;
    const jobId = makeJobId();
    setBusy('ai-edit');
    setError('');
    setNotice('');
    setProgress({ percent: 8, stage: 'AI 正在规划 3D 几何与 AMS 配色方案…', detail: text.slice(0, 48) });
    startServerProgressPolling(jobId, { basePct: 5, spanPct: 95 });
    try {
      const res = await writeEditor(`/api/editor/sessions/${encodeURIComponent(session.id)}/ai-edit`, 'POST', {
        prompt: text,
        job_id: jobId,
      });
      stopProgressPolling();
      setProgress({ percent: 100, stage: 'AI 修改完成！', detail: res.session?.current?.revision || '' });
      setSession(res.session);
      if (res.sessions) setSessions(res.sessions);
      const latest = res.session.current;
      setNotice(`AI 修改完成（已生成 ${latest?.revision}）：${latest?.summary || '3D 预览已实时更新。'}`);
      if (customPrompt === null) setAiPrompt('');
      setPanelTab('ai');
    } catch (err) {
      stopProgressPolling();
      setError(err.message);
    } finally {
      setBusy('');
      setTimeout(() => setProgress(null), 800);
    }
  }

  async function handleAnalyze() {
    if (!session || busy) return;
    setBusy('analyze');
    setError('');
    setNotice('');
    try {
      const res = await writeEditor(`/api/editor/sessions/${encodeURIComponent(session.id)}/analyze`, 'POST', {
        notes: analyzeNotes.trim(),
      });
      setSession(res.session);
      setNotice('AI 多视角可打印性分析已完成，可点击下方优化建议一键修改。');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleManualOp(op, explanation = '') {
    if (!session || busy) return;
    const jobId = makeJobId();
    setBusy('op');
    setError('');
    setNotice('');
    setProgress({
      percent: 12,
      stage: op?.type === 'paint_ams' ? '正在应用 AMS 配色并刷新 3D 与 3MF…' : '正在执行 3D 几何操作…',
      detail: explanation || op?.type || '',
    });
    startServerProgressPolling(jobId, { basePct: 8, spanPct: 92 });
    try {
      const res = await writeEditor(`/api/editor/sessions/${encodeURIComponent(session.id)}/ops`, 'POST', {
        operations: [op],
        explanation,
        job_id: jobId,
      });
      stopProgressPolling();
      setProgress({ percent: 100, stage: '处理完成！', detail: res.session?.current?.revision || '' });
      setSession(res.session);
      if (res.sessions) setSessions(res.sessions);
      const latest = res.session.current;
      setNotice(`已完成修改（${latest?.revision}）：${latest?.label || '3D 预览已更新'}`);
      return res.session;
    } catch (err) {
      stopProgressPolling();
      setError(err.message);
      return null;
    } finally {
      setBusy('');
      setTimeout(() => setProgress(null), 700);
    }
  }

  async function handleConfirmPendingSolidColor() {
    if (!pendingSolidColor || !session || busy) return null;
    const pc = pendingSolidColor;
    const updated = await handleManualOp(
      {
        type: 'paint_ams',
        mode: 'solid',
        ams_slot: pc.ams_slot,
        color_hex: pc.color_hex,
        filament_name: pc.filament_name,
        material: pc.material,
        subtype: pc.subtype,
      },
      `确认 AI 上色：${pc.slot_label}（${pc.filament_name}）`
    );
    if (updated) setPendingSolidColor(null);
    return updated;
  }

  function triggerDownloadOrBambu(action, targetCur) {
    if (!targetCur) return;
    if (action === 'bambu') {
      if (!targetCur.threemf_url) return;
      const absUrl = `${window.location.origin}${targetCur.threemf_url}`;
      window.location.href = `bambustudioopen://${encodeURIComponent(absUrl)}`;
      setNotice('已唤起 Bambu Studio 导入当前版本 3MF（如浏览器未自动弹出，可直接点击「下载 .3MF」）。');
      return;
    }
    const href = action === 'stl' ? targetCur.stl_url : targetCur.threemf_url;
    if (!href) return;
    const a = document.createElement('a');
    a.href = href;
    a.download = '';
    document.body.appendChild(a);
    a.click();
    a.remove();
  }

  function handleGuardedExport(action) {
    if (pendingSolidColor && !isSplitLocked) {
      setDownloadConfirmAction(action);
      return;
    }
    triggerDownloadOrBambu(action, cur);
  }

  async function handleSplitModel(useCustomPlanes = false) {
    if (!session || busy) return;
    const jobId = makeJobId();
    setBusy('split');
    setError('');
    setNotice('');
    setProgress({
      percent: 8,
      stage: useCustomPlanes ? 'AI 正在分析自定义切割面并生成连接结构…' : 'AI 正在规划自动拆件方案与连接销…',
      detail: splitPrompt.slice(0, 40) || (splitTargetParts ? `目标 ${splitTargetParts} 个零件` : ''),
    });
    startServerProgressPolling(jobId, { basePct: 5, spanPct: 95 });
    try {
      const payload = {
        prompt: splitPrompt.trim(),
        target_parts: !useCustomPlanes && splitTargetParts ? Number(splitTargetParts) : null,
        planes: useCustomPlanes
          ? customCutPlanes.map((p) => ({
              axis: p.axis,
              ratio: Number(p.ratio ?? 0.5),
              pos_x: Number(p.pos_x ?? 0.5),
              pos_y: Number(p.pos_y ?? 0.5),
              pos_z: Number(p.pos_z ?? 0.5),
              rot_x: Number(p.rot_x ?? 0),
              rot_y: Number(p.rot_y ?? 0),
              rot_z: Number(p.rot_z ?? 0),
              size_u: Number(p.size_u ?? 1.15),
              size_v: Number(p.size_v ?? 1.15),
              cut_scope: p.cut_scope || (Number(p.size_u ?? 1.15) < 0.98 || Number(p.size_v ?? 1.15) < 0.98 ? 'local' : 'full'),
              flip_normal: Boolean(p.flip_normal),
              ...(Array.isArray(p.normal) ? { normal: p.normal, u_axis: p.u_axis, v_axis: p.v_axis } : {}),
            }))
          : null,
        connector_type: splitConnector,
        clearance_mm: Number(splitClearance) || 0.25,
        job_id: jobId,
      };
      const res = await writeEditor(`/api/editor/sessions/${encodeURIComponent(session.id)}/split`, 'POST', payload);
      stopProgressPolling();
      setProgress({ percent: 100, stage: '拆件完成！', detail: `${res.session?.current?.split_state?.part_count || ''} 个带连接结构零件` });
      setSession(res.session);
      if (res.sessions) setSessions(res.sessions);
      setNotice(`自动拆件完成（已生成 ${res.session?.current?.revision}），模型已进入拆件锁定状态，可直接下载单件或全部零件压缩包。`);
    } catch (err) {
      stopProgressPolling();
      setError(err.message);
    } finally {
      setBusy('');
      setTimeout(() => setProgress(null), 900);
    }
  }

  async function handleUnsplit() {
    if (!session || busy) return;
    setBusy('unsplit');
    setError('');
    try {
      const res = await writeEditor(`/api/editor/sessions/${encodeURIComponent(session.id)}/unsplit`, 'POST');
      setSession(res.session);
      if (res.sessions) setSessions(res.sessions);
      setNotice(`已取消拆件锁定，恢复至拆件前版本 ${res.session?.current_revision}，可继续修改整体模型。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleCheckout(rev) {
    if (!session || busy || rev === session.current_revision) return;
    setBusy(`checkout:${rev}`);
    setError('');
    try {
      const res = await writeEditor(`/api/editor/sessions/${encodeURIComponent(session.id)}/checkout`, 'POST', {
        revision: rev,
      });
      setSession(res.session);
      setNotice(`已切换至版本 ${rev}，后续编辑将基于该版本继续。`);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function handleDeleteSession() {
    if (!session || busy) return;
    setBusy('delete');
    setError('');
    try {
      const res = await writeEditor(`/api/editor/sessions/${encodeURIComponent(session.id)}`, 'DELETE');
      const list = res.sessions || [];
      setSessions(list);
      if (list.length) {
        await selectSession(list[0].id);
      } else {
        setActiveId('');
        setSession(null);
      }
      setNotice('已删除该 3D 编辑会话。');
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  function handleSendToBambuStudio() {
    const cur = session?.current;
    if (!cur?.threemf_url) return;
    const absUrl = `${window.location.origin}${cur.threemf_url}`;
    const schemeUrl = `bambustudioopen://${encodeURIComponent(absUrl)}`;
    window.location.href = schemeUrl;
    setNotice('已唤起 Bambu Studio 导入当前版本 3MF（如浏览器未自动弹出，可直接点击「下载 .3MF」）。');
  }

  const cur = session?.current || null;
  const metrics = cur?.metrics || null;
  const analysis = session?.analysis || null;
  const versions = session?.versions || [];
  const splitState = cur?.split_state?.is_split ? cur.split_state : null;
  const isSplitLocked = Boolean(splitState);
  const activeCutPlanes = !isSplitLocked && panelTab === 'split' && splitMode === 'custom' ? customCutPlanes : [];

  return (
    <div
      className={`me-page ${dragOver ? 'is-drag-over' : ''}`}
      onDragOver={(e) => {
        e.preventDefault();
        setDragOver(true);
      }}
      onDragLeave={(e) => {
        if (e.currentTarget === e.target) setDragOver(false);
      }}
      onDrop={(e) => {
        e.preventDefault();
        setDragOver(false);
        const f = e.dataTransfer.files?.[0];
        if (f) handleUploadFile(f);
      }}
    >
      <input
        ref={fileInputRef}
        type="file"
        accept=".3mf,.stl,.obj,.glb,.ply"
        style={{ display: 'none' }}
        onChange={(e) => {
          const f = e.target.files?.[0];
          e.target.value = '';
          if (f) handleUploadFile(f);
        }}
      />

      <header className="page-heading">
        <div>
          <span className="eyebrow">IMPORT 3MF / STL · LIVE AI 3D EDITOR</span>
          <h1>AI 3D 编辑</h1>
          <p>导入现有 .3mf / .stl 模型，让 AI 深度分析可打印性或用自然语言直接修改尺寸、切平、加底座、打孔与刻字，实时 3D 预览并一键导出到 Bambu Studio。</p>
        </div>
        <div className="me-head-actions">
          {builtProjects.length > 0 && (
            <div className="me-import-proj-group">
              <select
                aria-label="选择已有项目"
                value={importProjId}
                onChange={(e) => setImportProjId(e.target.value)}
              >
                <option value="">从已有项目导入…</option>
                {builtProjects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.id} · {p.name} ({p.current_revision})
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="button secondary"
                disabled={!importProjId || !!busy}
                onClick={() => handleImportProject(importProjId)}
              >
                <FolderInput size={15} />
                导入项目
              </button>
            </div>
          )}
          <button
            type="button"
            className="button primary"
            disabled={!!busy}
            onClick={() => fileInputRef.current?.click()}
          >
            <Upload size={16} />
            {busy === 'upload' ? '解析导入中…' : '导入 3MF / STL'}
          </button>
        </div>
      </header>

      {progress && (
        <div className="me-progress-card" role="progressbar" aria-valuenow={progress.percent} aria-valuemin={0} aria-valuemax={100}>
          <div className="me-progress-head">
            <div className="me-progress-title">
              <Wand2 size={16} className={progress.percent < 100 ? 'spin' : ''} />
              <strong>{progress.stage}</strong>
              {progress.detail && <span className="me-progress-detail">{progress.detail}</span>}
            </div>
            <span className="me-progress-pct">{progress.percent}%</span>
          </div>
          <div className="me-progress-track">
            <div className="me-progress-fill" style={{ width: `${Math.max(3, progress.percent)}%` }} />
          </div>
        </div>
      )}

      {notice && (
        <div className="me-banner ok" role="status">
          <CheckCircle2 size={17} />
          <span>{notice}</span>
        </div>
      )}
      {error && (
        <div className="me-banner err" role="alert">
          <AlertCircle size={17} />
          <span>{error}</span>
        </div>
      )}

      {loading ? (
        <p className="muted">正在读取 3D 编辑会话…</p>
      ) : !session ? (
        <section className="me-dropzone" onClick={() => fileInputRef.current?.click()}>
          <Box size={44} strokeWidth={1.3} />
          <h2>拖入一个 .3mf / .stl 模型文件，或点击选择</h2>
          <p>支持 Bambu Studio 导出的 .3mf（含多部件）及 .stl / .obj / .glb；导入后立刻生成实时 3D 交互预览与精确几何诊断。</p>
          <div className="me-drop-actions" onClick={(e) => e.stopPropagation()}>
            <button type="button" className="button primary" onClick={() => fileInputRef.current?.click()}>
              <Upload size={16} />
              选择本地 3MF / STL 文件
            </button>
            {builtProjects.slice(0, 2).map((p) => (
              <button
                key={p.id}
                type="button"
                className="button secondary"
                disabled={!!busy}
                onClick={() => handleImportProject(p.id)}
              >
                <FolderInput size={15} />
                导入 {p.id} · {p.name}
              </button>
            ))}
          </div>
        </section>
      ) : (
        <div className="me-workspace">
          {/* LEFT: Live Interactive 3D Viewport + Version Timeline + Metrics + Export */}
          <section className="me-stage-col">
            <div className="me-stage-card">
              <div className="me-stage-bar">
                <div className="me-session-select-row">
                  <select
                    aria-label="切换编辑会话"
                    value={activeId}
                    onChange={(e) => selectSession(e.target.value)}
                  >
                    {sessions.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.id} · {s.name}（{s.current_revision}）
                      </option>
                    ))}
                  </select>
                  <span className="me-source-pill" title={session.source_filename}>
                    {session.source_filename}
                  </span>
                </div>
                <button
                  type="button"
                  className="icon-button me-del-session"
                  title="删除当前编辑会话"
                  disabled={!!busy}
                  onClick={handleDeleteSession}
                >
                  <Trash2 size={16} />
                </button>
              </div>

              {/* Three.js Live 3D Viewer */}
              <div className="me-viewer-box">
                <Suspense fallback={<div className="model-viewer model-loading">载入三维查看器…</div>}>
                  <ModelViewer
                    url={cur?.glb_url || ''}
                    cover={cur?.preview_url || ''}
                    name={`${session.name} ${cur?.revision || ''}`}
                    showGrid={true}
                    previewSolidColor={
                      pendingSolidColor
                        ? {
                            hex: pendingSolidColor.color_hex,
                            material: pendingSolidColor.material,
                            subtype: pendingSolidColor.subtype,
                          }
                        : null
                    }
                    cutPlanes={activeCutPlanes}
                    selectedPlaneId={selectedPlaneId}
                    gizmoMode={gizmoMode}
                    onGizmoModeChange={setGizmoMode}
                    onCutPlaneChange={updateCutPlane}
                  />
                </Suspense>
                {busy && ['ai-edit', 'op', 'upload', 'import-proj', 'split'].includes(busy) && (
                  <div className="me-viewer-busy">
                    <div className="me-viewer-busy-box">
                      <div className="me-viewer-busy-row">
                        <Wand2 size={18} className="spin" />
                        <span>{progress?.stage || (busy === 'ai-edit' ? 'AI 正在修改 3D 网格并刷新预览…' : '正在处理 3D 网格…')}</span>
                        {progress && <strong>{progress.percent}%</strong>}
                      </div>
                      {progress && (
                        <div className="me-progress-track dark">
                          <div className="me-progress-fill" style={{ width: `${Math.max(4, progress.percent)}%` }} />
                        </div>
                      )}
                      {progress?.detail && <span className="me-viewer-busy-sub">{progress.detail}</span>}
                    </div>
                  </div>
                )}
              </div>

              {/* Instant Solid Color Preview Confirmation Banner */}
              {pendingSolidColor && !isSplitLocked && (
                <div className="me-pending-color-bar">
                  <div className="me-pending-color-info">
                    <i
                      className={`me-swatch-dot ${isLightHex(pendingSolidColor.color_hex) ? 'light' : ''}`}
                      style={{ background: pendingSolidColor.color_hex }}
                    />
                    <span>
                      视图实时预览：<strong>{pendingSolidColor.slot_label} · {pendingSolidColor.filament_name}</strong>（尚未写入正式模型）
                    </span>
                  </div>
                  <div className="me-pending-color-actions">
                    <button
                      type="button"
                      className="button primary"
                      disabled={!!busy}
                      onClick={handleConfirmPendingSolidColor}
                    >
                      <CheckCircle2 size={14} /> 确认 AI 上色
                    </button>
                    <button
                      type="button"
                      className="button secondary"
                      disabled={!!busy}
                      onClick={() => setPendingSolidColor(null)}
                    >
                      取消预览
                    </button>
                  </div>
                </div>
              )}

              {/* Split-Locked Banner */}
              {isSplitLocked && (
                <div className="me-split-lock-bar">
                  <div className="me-pending-color-info">
                    <Lock size={15} />
                    <span>
                      <strong>已拆件锁定（最终步骤）</strong>：共 {splitState.part_count} 个带连接结构零件，不可再修改整体模型。
                    </span>
                  </div>
                  <button
                    type="button"
                    className="button secondary"
                    disabled={!!busy}
                    onClick={handleUnsplit}
                  >
                    <Unlock size={14} /> 取消拆件（回到 {splitState.locked_from_parent || '上一版'}）
                  </button>
                </div>
              )}

              {/* Active AMS Color Legend */}
              {cur?.ams_colors?.assignments?.length > 0 && (
                <div className="me-ams-legend">
                  <span className="me-ver-label">
                    <Palette size={14} /> AMS 配色：
                  </span>
                  <div className="me-ams-legend-pills">
                    {cur.ams_colors.assignments.map((a, idx) => (
                      <span key={idx} className="me-ams-legend-pill" title={`${a.filament_name || ''} (${a.color_hex})`}>
                        <i
                          className={`me-swatch-dot ${isLightHex(a.color_hex) ? 'light' : ''}`}
                          style={{ background: a.color_hex }}
                        />
                        <strong>{a.slot_label || `A${a.ams_slot}`}</strong>
                        <span>{a.region || a.color_name || a.filament_name}</span>
                      </span>
                    ))}
                    <span className="me-ams-3mf-badge">3MF 已含 AMS 挤出机映射</span>
                  </div>
                </div>
              )}

              {/* Version Timeline (Instant Rollback & Compare) */}
              <div className="me-versions-bar">
                <span className="me-ver-label">
                  <History size={14} /> 版本历史：
                </span>
                <div className="me-ver-chips">
                  {versions.map((v) => (
                    <button
                      key={v.revision}
                      type="button"
                      className={`me-ver-chip ${v.revision === session.current_revision ? 'active' : ''}`}
                      disabled={!!busy}
                      title={v.summary || v.label}
                      onClick={() => handleCheckout(v.revision)}
                    >
                      <strong>{v.revision}</strong>
                      <span>{v.revision === 'v000' ? '原版' : v.label.slice(0, 14)}</span>
                    </button>
                  ))}
                </div>
              </div>

              {/* Live Metrics Grid */}
              {metrics && (
                <div className="me-metrics-grid">
                  <div className="me-metric">
                    <span>实时尺寸 (宽×深×高)</span>
                    <strong>{fmtDims(metrics.dimensions_mm)}</strong>
                  </div>
                  <div className="me-metric">
                    <span>预估 PLA 用料 / 体积</span>
                    <strong>
                      约 {metrics.estimated_print_pla_g} g · {metrics.volume_cm3} cm³
                    </strong>
                  </div>
                  <div className={`me-metric ${metrics.watertight ? 'ok' : 'warn'}`}>
                    <span>网格水密性 / 面数</span>
                    <strong>
                      {metrics.watertight ? '水密正常' : '存在孔洞'} · {(metrics.triangles / 1000).toFixed(1)}k 面
                    </strong>
                  </div>
                  <div className={`me-metric ${metrics.fits_p1s_bed ? 'ok' : 'warn'}`}>
                    <span>P1S 空间 / 悬垂占比</span>
                    <strong>
                      {metrics.fits_p1s_bed ? '适配 256³' : '超出 256mm!'} · 悬垂 {metrics.overhang_ratio_pct}%
                    </strong>
                  </div>
                </div>
              )}

              {/* Export Bar */}
              <div className="me-export-bar">
                <button
                  type="button"
                  className="button primary"
                  disabled={!cur?.threemf_url || !!busy}
                  onClick={() => handleGuardedExport('bambu')}
                >
                  <ExternalLink size={16} />
                  {isSplitLocked ? '发送分件合集到 Bambu Studio' : '发送到 Bambu Studio'}
                </button>
                <button
                  type="button"
                  className="button secondary"
                  disabled={!cur?.threemf_url || !!busy}
                  onClick={() => handleGuardedExport('3mf')}
                >
                  <Download size={16} />
                  {isSplitLocked ? '下载分件合集 .3MF' : '下载 .3MF'}
                </button>
                <button
                  type="button"
                  className="button secondary"
                  disabled={!cur?.stl_url || !!busy}
                  onClick={() => handleGuardedExport('stl')}
                >
                  <Download size={16} />
                  下载 .STL
                </button>
                {splitState?.zip_url && (
                  <a className="button secondary" href={splitState.zip_url} download>
                    <PackageCheck size={16} />
                    打包下载全部零件 (.ZIP)
                  </a>
                )}
              </div>
            </div>
          </section>

          {/* RIGHT: AI Edit + AI Printability Analysis + Manual Precision Controls */}
          <aside className="me-inspector-col">
            <div className="me-inspector-card">
              <div className="me-tabs five" role="tablist">
                <button
                  type="button"
                  role="tab"
                  aria-selected={panelTab === 'ai'}
                  className={panelTab === 'ai' ? 'selected' : ''}
                  onClick={() => setPanelTab('ai')}
                >
                  <Wand2 size={14} /> AI 修改
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={panelTab === 'ams'}
                  className={panelTab === 'ams' ? 'selected' : ''}
                  onClick={() => setPanelTab('ams')}
                >
                  <Palette size={14} /> AMS 配色
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={panelTab === 'split'}
                  className={panelTab === 'split' ? 'selected' : ''}
                  onClick={() => setPanelTab('split')}
                >
                  <Scissors size={14} /> 自动拆件
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={panelTab === 'analyze'}
                  className={panelTab === 'analyze' ? 'selected' : ''}
                  onClick={() => setPanelTab('analyze')}
                >
                  <Sparkles size={14} /> AI 分析
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={panelTab === 'manual'}
                  className={panelTab === 'manual' ? 'selected' : ''}
                  onClick={() => setPanelTab('manual')}
                >
                  <Sliders size={14} /> 手动微调
                </button>
              </div>

              {isSplitLocked && panelTab !== 'split' && panelTab !== 'analyze' && (
                <div className="me-lock-notice">
                  <Lock size={15} />
                  <div>
                    <strong>拆件为最终步骤，已锁定整体编辑</strong>
                    <p>如需继续调整整体模型尺寸、结构或 AMS 配色，请先点击「取消拆件」或点击「修改日志」回到拆件前版本。</p>
                  </div>
                  <button type="button" className="button secondary" disabled={!!busy} onClick={handleUnsplit}>
                    取消拆件
                  </button>
                </div>
              )}

              {/* TAB 1: AI Natural-Language 3D Editing */}
              {panelTab === 'ai' && (
                <div className="me-tab-body">
                  <form
                    className="me-ai-form"
                    onSubmit={(e) => {
                      e.preventDefault();
                      handleAiEdit();
                    }}
                  >
                    <label className="field">
                      告诉 AI 你想怎么调整这个 3D 模型（实时生成新版本并刷新左侧 3D 预览）
                      <textarea
                        rows={3}
                        value={aiPrompt}
                        disabled={!!busy || isSplitLocked}
                        onChange={(e) => setAiPrompt(e.target.value)}
                        placeholder={isSplitLocked ? '当前已拆件锁定，请先取消拆件或回退版本后再修改整体模型' : '例如：把高度等比缩放到 110mm，底部切平 2mm，再在顶部中心打一个 4mm 钥匙扣孔……'}
                      />
                    </label>
                    <button
                      type="submit"
                      className="button primary full"
                      disabled={!!busy || isSplitLocked || !aiPrompt.trim()}
                    >
                      <Wand2 size={16} />
                      {busy === 'ai-edit' ? 'AI 解析并修改网格中…' : '执行 AI 3D 修改'}
                    </button>
                  </form>

                  <div className="me-quick-section">
                    <span className="me-sub-label">常用一句修改指令：</span>
                    <div className="me-prompt-chips">
                      {QUICK_AI_PROMPTS.map((q) => (
                        <button
                          key={q}
                          type="button"
                          className="me-prompt-chip"
                          disabled={!!busy || isSplitLocked}
                          onClick={() => handleAiEdit(q)}
                        >
                          {q}
                        </button>
                      ))}
                    </div>
                  </div>

                  <div className="me-history-section">
                    <span className="me-sub-label">修改日志（点击版本可随时回退）：</span>
                    <div className="me-history-list">
                      {[...versions].reverse().map((v) => (
                        <div
                          key={v.revision}
                          className={`me-history-item ${v.revision === session.current_revision ? 'active' : ''}`}
                          onClick={() => handleCheckout(v.revision)}
                        >
                          <div className="me-history-head">
                            <strong>{v.revision}</strong>
                            <span>{fmtTime(v.created_at)}</span>
                          </div>
                          {v.prompt && <p className="me-history-prompt">“{v.prompt}”</p>}
                          <p className="me-history-summary">{v.summary || v.label}</p>
                          {v.before_dimensions_mm && v.metrics?.dimensions_mm && (
                            <span className="me-dim-diff">
                              {fmtDims(v.before_dimensions_mm)} → {fmtDims(v.metrics.dimensions_mm)}
                            </span>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                </div>
              )}

              {/* TAB 1B: AMS Color Painting & Multi-Extruder 3MF Mapping */}
              {panelTab === 'ams' && (
                <div className="me-tab-body">
                  <div className="me-ams-mode-bar">
                    <button
                      type="button"
                      className={`me-ams-mode-btn ${amsMode === 'solid' ? 'active' : ''}`}
                      onClick={() => setAmsMode('solid')}
                    >
                      整体单色
                    </button>
                    <button
                      type="button"
                      className={`me-ams-mode-btn ${amsMode === 'height_bands' ? 'active' : ''}`}
                      onClick={() => setAmsMode('height_bands')}
                    >
                      按高度分层多色
                    </button>
                    <button
                      type="button"
                      className={`me-ams-mode-btn ${amsMode === 'parts' ? 'active' : ''}`}
                      onClick={() => setAmsMode('parts')}
                    >
                      按部件配色{partSlots.length > 1 ? ` (${partSlots.length})` : ''}
                    </button>
                  </div>

                  {/* Live AMS A Slots 1..4 */}
                  <div className="me-tool-box">
                    <h4>
                      <Palette size={14} /> 当前 AMS A 在机槽位（点击即时预览颜色，确认后再生成模型）
                    </h4>
                    <div className="me-ams-slot-grid">
                      {(amsPalette.ams_slots || []).map((s) => {
                        const isPrev = pendingSolidColor?.ams_slot === s.slot && pendingSolidColor?.color_hex === s.color_hex;
                        return (
                          <button
                            key={s.slot}
                            type="button"
                            className={`me-ams-slot-card ${!s.loaded ? 'empty' : ''} ${isPrev ? 'previewing' : ''}`}
                            disabled={!!busy || isSplitLocked}
                            onClick={() =>
                              setPendingSolidColor({
                                ams_slot: s.slot,
                                slot_label: s.label,
                                color_hex: s.color_hex,
                                filament_name: s.name,
                                material: s.material,
                                subtype: s.subtype,
                              })
                            }
                          >
                            <span
                              className={`me-ams-spool-dot ${isLightHex(s.color_hex) ? 'light' : ''}`}
                              style={{ background: s.color_hex }}
                            >
                              {s.label}
                            </span>
                            <div className="me-ams-slot-info">
                              <strong>{s.loaded ? s.name : `${s.label} 空槽`}</strong>
                              <span>
                                {isPrev ? '正在实时预览' : s.loaded ? `${s.material}${s.subtype ? ' ' + s.subtype : ''}` : '点击实时预览'}
                              </span>
                            </div>
                          </button>
                        );
                      })}
                    </div>
                    {pendingSolidColor && (
                      <div className="me-btn-row" style={{ marginTop: 4 }}>
                        <button
                          type="button"
                          className="button primary"
                          style={{ flex: 1 }}
                          disabled={!!busy || isSplitLocked}
                          onClick={handleConfirmPendingSolidColor}
                        >
                          <CheckCircle2 size={14} /> 确认 AI 上色（写入模型与 3MF）
                        </button>
                        <button
                          type="button"
                          className="button secondary"
                          disabled={!!busy}
                          onClick={() => setPendingSolidColor(null)}
                        >
                          还原
                        </button>
                      </div>
                    )}
                  </div>

                  {/* Solid mode: also pick from Filament Library dryboxes */}
                  {amsMode === 'solid' && (amsPalette.library_spools || []).length > 0 && (
                    <div className="me-tool-box">
                      <h4>耗材库其它色卡（点击即时切换 3D 视图颜色）</h4>
                      <div className="me-lib-swatches">
                        {amsPalette.library_spools.slice(0, 12).map((sp) => (
                          <button
                            key={sp.spool_id}
                            type="button"
                            className={`me-lib-swatch ${pendingSolidColor?.color_hex === sp.color_hex && pendingSolidColor?.filament_name === sp.name ? 'previewing' : ''}`}
                            disabled={!!busy || isSplitLocked}
                            title={`${sp.name}（${sp.box_name || '耗材库'}）`}
                            onClick={() =>
                              setPendingSolidColor({
                                ams_slot: 1,
                                slot_label: 'A1',
                                color_hex: sp.color_hex,
                                filament_name: sp.name,
                                material: sp.material,
                                subtype: sp.subtype,
                              })
                            }
                          >
                            <i
                              className={`me-swatch-dot ${isLightHex(sp.color_hex) ? 'light' : ''}`}
                              style={{ background: sp.color_hex }}
                            />
                            <span>{sp.name}</span>
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {/* Height Bands Mode */}
                  {amsMode === 'height_bands' && (
                    <div className="me-tool-box">
                      <div className="me-tool-head-row">
                        <h4>
                          <Layers size={14} /> 按高度分层换色（导出 3MF 自动拆分挤出机）
                        </h4>
                        <div className="me-unit-toggle">
                          <button
                            type="button"
                            className={bandUnit === 'pct' ? 'active' : ''}
                            onClick={() => setBandUnit('pct')}
                          >
                            百分比 %
                          </button>
                          <button
                            type="button"
                            className={bandUnit === 'mm' ? 'active' : ''}
                            onClick={() => setBandUnit('mm')}
                          >
                            高度 mm
                          </button>
                        </div>
                      </div>

                      <div className="me-prompt-chips" style={{ marginBottom: 6 }}>
                        <button
                          type="button"
                          className="me-prompt-chip"
                          onClick={() => {
                            setBandUnit('mm');
                            setHeightBands([
                              { region: '底座', z_max_mm: 5, z_max_pct: 10, ams_slot: 2 },
                              { region: '主体', z_max_mm: Math.round(metrics?.dimensions_mm?.[2] || 100), z_max_pct: 100, ams_slot: 1 },
                            ]);
                          }}
                        >
                          模板：底座 5mm + 主体双色
                        </button>
                        <button
                          type="button"
                          className="me-prompt-chip"
                          onClick={() => {
                            setBandUnit('pct');
                            setHeightBands([
                              { region: '底部', z_max_pct: 20, z_max_mm: 15, ams_slot: 2 },
                              { region: '中段', z_max_pct: 75, z_max_mm: 65, ams_slot: 1 },
                              { region: '顶部', z_max_pct: 100, z_max_mm: 100, ams_slot: 3 },
                            ]);
                          }}
                        >
                          模板：底 / 中 / 顶三段换色
                        </button>
                      </div>

                      <div className="me-bands-list">
                        {heightBands.map((b, idx) => {
                          const isLast = idx === heightBands.length - 1;
                          return (
                            <div key={idx} className="me-band-row">
                              <input
                                className="me-band-name"
                                value={b.region}
                                onChange={(e) => {
                                  const next = [...heightBands];
                                  next[idx] = { ...next[idx], region: e.target.value };
                                  setHeightBands(next);
                                }}
                                placeholder={`分层 ${idx + 1}`}
                              />
                              <div className="me-band-limit">
                                <span>≤</span>
                                {isLast ? (
                                  <span className="me-band-top">顶部</span>
                                ) : (
                                  <input
                                    type="number"
                                    min="1"
                                    max={bandUnit === 'pct' ? 99 : Math.max(1, Math.round(metrics?.dimensions_mm?.[2] || 250))}
                                    value={bandUnit === 'pct' ? b.z_max_pct : b.z_max_mm}
                                    onChange={(e) => {
                                      const val = Number(e.target.value);
                                      const next = [...heightBands];
                                      next[idx] = bandUnit === 'pct'
                                        ? { ...next[idx], z_max_pct: val }
                                        : { ...next[idx], z_max_mm: val };
                                      setHeightBands(next);
                                    }}
                                  />
                                )}
                                {!isLast && <span>{bandUnit === 'pct' ? '%' : 'mm'}</span>}
                              </div>
                              <select
                                value={b.ams_slot}
                                onChange={(e) => {
                                  const next = [...heightBands];
                                  next[idx] = { ...next[idx], ams_slot: Number(e.target.value) };
                                  setHeightBands(next);
                                }}
                              >
                                {(amsPalette.ams_slots || []).map((s) => (
                                  <option key={s.slot} value={s.slot}>
                                    {s.label} · {s.loaded ? s.color_name || s.name : '空槽'}
                                  </option>
                                ))}
                              </select>
                              {heightBands.length > 2 && !isLast && (
                                <button
                                  type="button"
                                  className="icon-button"
                                  title="删除该分层"
                                  onClick={() => setHeightBands(heightBands.filter((_, i) => i !== idx))}
                                >
                                  <X size={14} />
                                </button>
                              )}
                            </div>
                          );
                        })}
                      </div>

                      <div className="me-btn-row" style={{ marginTop: 8 }}>
                        {heightBands.length < 5 && (
                          <button
                            type="button"
                            className="button secondary"
                            onClick={() => {
                              const next = [...heightBands];
                              next.splice(next.length - 1, 0, {
                                region: `分层 ${next.length}`,
                                z_max_pct: 60,
                                z_max_mm: Math.round((metrics?.dimensions_mm?.[2] || 80) * 0.6),
                                ams_slot: ((next.length) % 4) + 1,
                              });
                              setHeightBands(next);
                            }}
                          >
                            <Plus size={14} /> 新增分层
                          </button>
                        )}
                        <button
                          type="button"
                          className="button primary"
                          disabled={!!busy}
                          onClick={() => {
                            const payloadBands = heightBands.map((b, idx) => {
                              const isLast = idx === heightBands.length - 1;
                              if (bandUnit === 'mm' && !isLast) {
                                return { region: b.region, z_max_mm: Number(b.z_max_mm), ams_slot: Number(b.ams_slot) };
                              }
                              return {
                                region: b.region,
                                z_max_pct: isLast ? 100 : Number(b.z_max_pct),
                                ams_slot: Number(b.ams_slot),
                              };
                            });
                            handleManualOp(
                              { type: 'paint_ams', mode: 'height_bands', bands: payloadBands },
                              '应用按高度分层 AMS 配色'
                            );
                          }}
                        >
                          <Palette size={15} /> 应用分层 AMS 配色
                        </button>
                      </div>
                    </div>
                  )}

                  {/* Per-Part Coloring Mode */}
                  {amsMode === 'parts' && (
                    <div className="me-tool-box">
                      <h4>按独立部件分配 AMS 槽位</h4>
                      {partSlots.length <= 1 ? (
                        <p className="muted" style={{ margin: 0, fontSize: 13 }}>
                          当前模型为单一连通实体（1 个部件）。你可以先使用「按高度分层多色」，或在「手动微调」添加底座后再按部件分别上色。
                        </p>
                      ) : (
                        <>
                          <div className="me-bands-list">
                            {partSlots.map((ps, idx) => (
                              <div key={idx} className="me-band-row">
                                <span className="me-part-label">
                                  <strong>{ps.region}</strong>
                                  <small>Z {ps.z_range_mm?.[0]}~{ps.z_range_mm?.[1]}mm ({ps.face_pct}%)</small>
                                </span>
                                <select
                                  value={ps.ams_slot}
                                  onChange={(e) => {
                                    const next = [...partSlots];
                                    next[idx] = { ...next[idx], ams_slot: Number(e.target.value) };
                                    setPartSlots(next);
                                  }}
                                >
                                  {(amsPalette.ams_slots || []).map((s) => (
                                    <option key={s.slot} value={s.slot}>
                                      {s.label} · {s.loaded ? s.name : '空槽'}
                                    </option>
                                  ))}
                                </select>
                              </div>
                            ))}
                          </div>
                          <button
                            type="button"
                            className="button primary full"
                            style={{ marginTop: 8 }}
                            disabled={!!busy}
                            onClick={() =>
                              handleManualOp(
                                {
                                  type: 'paint_ams',
                                  mode: 'parts',
                                  parts: partSlots.map((p) => ({ region: p.region, ams_slot: Number(p.ams_slot) })),
                                },
                                '应用按部件独立 AMS 配色'
                              )
                            }
                          >
                            <Palette size={15} /> 应用部件 AMS 配色
                          </button>
                        </>
                      )}
                    </div>
                  )}

                  {cur?.ams_colors && (
                    <button
                      type="button"
                      className="button secondary full"
                      disabled={!!busy}
                      onClick={() => handleManualOp({ type: 'paint_ams', mode: 'clear' }, '恢复默认预览色')}
                    >
                      <RotateCcw size={14} /> 清除 AMS 配色（恢复默认蓝）
                    </button>
                  )}
                </div>
              )}

              {/* TAB 1C: Auto-Split (AI Split + Live 3D Custom Cut Planes + Connectors + Final-Step Lock) */}
              {panelTab === 'split' && (
                <div className="me-tab-body">
                  {isSplitLocked ? (
                    <>
                      <div className="me-lock-notice">
                        <Lock size={16} />
                        <div>
                          <strong>已完成拆件（共 {splitState.part_count} 个零件 · 最终步骤）</strong>
                          <p>已锁定整体模型编辑；下方可直接下载单个零件或打包下载全部零件。如需重改模型请点击取消拆件。</p>
                        </div>
                        <button type="button" className="button secondary" disabled={!!busy} onClick={handleUnsplit}>
                          <Unlock size={14} /> 取消拆件
                        </button>
                      </div>

                      {splitState.ai_analysis && (
                        <div className="me-analysis-block">
                          <h4>AI 拆件与拼装说明</h4>
                          <p style={{ margin: 0, fontSize: 13, lineHeight: 1.55 }}>{splitState.ai_analysis}</p>
                        </div>
                      )}

                      {splitState.connector_notes?.length > 0 && (
                        <div className="me-analysis-block">
                          <h4>自动生成的拼装连接结构（公差 {splitState.clearance_mm}mm）</h4>
                          <ul>
                            {splitState.connector_notes.map((n, i) => (
                              <li key={i}>{n}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      <div className="me-tool-box">
                        <h4>拆件零件清单（单件已居中贴地，可直接切片打印）</h4>
                        <div className="me-split-parts-list">
                          {(splitState.parts || []).map((pt) => (
                            <div key={pt.index} className="me-split-part-row">
                              <span className="me-swatch-dot" style={{ background: pt.color_hex }} />
                              <div className="me-split-part-info">
                                <strong>
                                  #{pt.index} {pt.name}
                                </strong>
                                <span>
                                  {fmtDims(pt.dimensions_mm)} · {(pt.triangles / 1000).toFixed(1)}k 面
                                  {pt.fits_p1s_bed ? ' · 适配 P1S' : ' · 超出 256mm'}
                                </span>
                              </div>
                              <div className="me-split-part-dl">
                                <a className="button secondary" href={pt.threemf_url} download>
                                  .3MF
                                </a>
                                <a className="button secondary" href={pt.stl_url} download>
                                  .STL
                                </a>
                              </div>
                            </div>
                          ))}
                        </div>
                        {splitState.zip_url && (
                          <a className="button primary full" href={splitState.zip_url} download style={{ marginTop: 6 }}>
                            <PackageCheck size={16} /> 打包下载全部零件 + 拼装说明 (.ZIP)
                          </a>
                        )}
                      </div>
                    </>
                  ) : (
                    <>
                      <div className="me-ams-mode-bar two">
                        <button
                          type="button"
                          className={`me-ams-mode-btn ${splitMode === 'ai' ? 'active' : ''}`}
                          onClick={() => setSplitMode('ai')}
                        >
                          AI 对话自动拆件
                        </button>
                        <button
                          type="button"
                          className={`me-ams-mode-btn ${splitMode === 'custom' ? 'active' : ''}`}
                          onClick={() => setSplitMode('custom')}
                        >
                          3D 图自定义切割 + AI 拆件
                        </button>
                      </div>

                      <div className="me-tool-box">
                        <h4>拼装连接结构（拆件切面自动生成）</h4>
                        <div className="me-inline-row">
                          <select value={splitConnector} onChange={(e) => setSplitConnector(e.target.value)}>
                            <option value="snap_peg">防旋转双定位销 + 匹配插孔（推荐）</option>
                            <option value="dowel_pin">中心圆柱定位销 + 匹配插孔</option>
                            <option value="none">仅平面切分（胶水粘接）</option>
                          </select>
                          <input
                            type="number"
                            step="0.05"
                            min="0.1"
                            max="0.6"
                            style={{ maxWidth: 88 }}
                            value={splitClearance}
                            onChange={(e) => setSplitClearance(e.target.value)}
                            title="单边配合间隙公差 mm（P1S 推荐 0.25mm）"
                          />
                        </div>
                      </div>

                      {splitMode === 'ai' ? (
                        <div className="me-tool-box">
                          <h4>AI 拆件需求与件数</h4>
                          <div className="me-prompt-chips">
                            {[
                              ['', 'AI 自动判断件数'],
                              ['2', '拆成 2 件'],
                              ['3', '拆成 3 件'],
                              ['4', '拆成 4 件'],
                              ['6', '拆成 6 件'],
                            ].map(([val, lbl]) => (
                              <button
                                key={val || 'auto'}
                                type="button"
                                className={`me-prompt-chip ${splitTargetParts === val ? 'highlight' : ''}`}
                                onClick={() => setSplitTargetParts(val)}
                              >
                                {lbl}
                              </button>
                            ))}
                          </div>
                          <label className="field">
                            拆件要求（可选）
                            <textarea
                              rows={3}
                              value={splitPrompt}
                              disabled={!!busy}
                              onChange={(e) => setSplitPrompt(e.target.value)}
                              placeholder="例如：帮我拆成 3 个免支撑打印的零件，或者按高度分段方便放进 P1S 打印空间并带防旋转定位销……"
                            />
                          </label>
                          <button
                            type="button"
                            className="button primary full"
                            disabled={!!busy}
                            onClick={() => handleSplitModel(false)}
                          >
                            <Scissors size={15} />
                            {busy === 'split' ? 'AI 正在拆件并生成连接结构…' : 'AI 分析并自动拆件（最终步骤）'}
                          </button>
                        </div>
                      ) : (
                        <div className="me-tool-box">
                          <div className="me-tool-head-row">
                            <h4>3D 自由切割面（支持拖动 / 旋转斜切 / 调大小局部切）</h4>
                            {customCutPlanes.length < 4 && (
                              <button
                                type="button"
                                className="button secondary"
                                style={{ height: 28, minHeight: 28, padding: '0 9px', fontSize: 12 }}
                                onClick={() => {
                                  const nid = `p-${Date.now()}`;
                                  const np = makeDefaultPlane(nid, customCutPlanes.length % 2 === 0 ? 'z' : 'x');
                                  setCustomCutPlanes([...customCutPlanes, np]);
                                  setSelectedPlaneId(nid);
                                }}
                              >
                                <Plus size={13} /> 添加切面
                              </button>
                            )}
                          </div>

                          {/* Plane Selector Pills */}
                          <div className="me-plane-pills">
                            {customCutPlanes.map((pl, idx) => {
                              const isSel = pl.id === selectedPlaneId || (!customCutPlanes.some((x) => x.id === selectedPlaneId) && idx === 0);
                              const isLoc = pl.cut_scope === 'local' || Number(pl.size_u ?? 1.15) < 0.98 || Number(pl.size_v ?? 1.15) < 0.98;
                              return (
                                <div key={pl.id} className={`me-plane-pill ${isSel ? 'active' : ''}`}>
                                  <button type="button" onClick={() => setSelectedPlaneId(pl.id)}>
                                    切面 {idx + 1} · {pl.axis.toUpperCase()}
                                    {isLoc ? ' 局部' : ''}
                                  </button>
                                  {customCutPlanes.length > 1 && (
                                    <button
                                      type="button"
                                      className="me-plane-del"
                                      title="删除该切面"
                                      onClick={() => {
                                        const rest = customCutPlanes.filter((x) => x.id !== pl.id);
                                        setCustomCutPlanes(rest);
                                        if (selectedPlaneId === pl.id && rest[0]) setSelectedPlaneId(rest[0].id);
                                      }}
                                    >
                                      <X size={12} />
                                    </button>
                                  )}
                                </div>
                              );
                            })}
                          </div>

                          {/* Selected Plane Full 6-DOF + Size Precision Inspector */}
                          {(() => {
                            const sel = customCutPlanes.find((x) => x.id === selectedPlaneId) || customCutPlanes[0];
                            if (!sel) return null;
                            const dims = metrics?.dimensions_mm || [100, 100, 100];
                            const maxSpan = Math.max(dims[0] || 100, dims[1] || 100, dims[2] || 100);
                            const su = Number(sel.size_u ?? 1.15);
                            const sv = Number(sel.size_v ?? 1.15);
                            const isLocal = sel.cut_scope === 'local' || su < 0.98 || sv < 0.98;
                            return (
                              <div className="me-plane-inspector">
                                <div className="me-plane-quick-row">
                                  <select
                                    value={sel.axis}
                                    onChange={(e) =>
                                      updateCutPlane(sel.id, {
                                        axis: e.target.value,
                                        rot_x: 0,
                                        rot_y: 0,
                                        rot_z: 0,
                                      })
                                    }
                                  >
                                    <option value="z">基准：水平切 (Z)</option>
                                    <option value="x">基准：左右切 (X)</option>
                                    <option value="y">基准：前后切 (Y)</option>
                                  </select>
                                  <select
                                    value={isLocal ? 'local' : 'full'}
                                    onChange={(e) => {
                                      const sc = e.target.value;
                                      updateCutPlane(sel.id, {
                                        cut_scope: sc,
                                        size_u: sc === 'local' ? Math.min(su, 0.55) : 1.15,
                                        size_v: sc === 'local' ? Math.min(sv, 0.55) : 1.15,
                                      });
                                    }}
                                  >
                                    <option value="full">范围：全截面斜切</option>
                                    <option value="local">范围：局部框内斜切</option>
                                  </select>
                                  <button
                                    type="button"
                                    className="button secondary"
                                    style={{ height: 30, minHeight: 30, padding: '0 8px', fontSize: 11.5 }}
                                    title="反转局部切取方向"
                                    onClick={() => updateCutPlane(sel.id, { flip_normal: !sel.flip_normal })}
                                  >
                                    反转方向
                                  </button>
                                  <button
                                    type="button"
                                    className="button secondary"
                                    style={{ height: 30, minHeight: 30, padding: '0 8px', fontSize: 11.5 }}
                                    title="重置位置、角度与大小"
                                    onClick={() => updateCutPlane(sel.id, makeDefaultPlane(sel.id, sel.axis))}
                                  >
                                    复位
                                  </button>
                                </div>

                                <div className="me-plane-sliders">
                                  <div className="me-plane-slider-group">
                                    <span className="me-slider-title">3D 位置（可直接在左侧 3D 视图拖动箭头）</span>
                                    <label className="me-slider-row">
                                      <span>左右 X</span>
                                      <input
                                        type="range"
                                        min="0.05"
                                        max="0.95"
                                        step="0.01"
                                        value={sel.pos_x ?? 0.5}
                                        onChange={(e) => {
                                          const v = Number(e.target.value);
                                          updateCutPlane(sel.id, { pos_x: v, ...(sel.axis === 'x' ? { ratio: v } : {}) });
                                        }}
                                      />
                                      <b>{((Number(sel.pos_x ?? 0.5) - 0.5) * dims[0]).toFixed(1)}mm</b>
                                    </label>
                                    <label className="me-slider-row">
                                      <span>前后 Y</span>
                                      <input
                                        type="range"
                                        min="0.05"
                                        max="0.95"
                                        step="0.01"
                                        value={sel.pos_y ?? 0.5}
                                        onChange={(e) => {
                                          const v = Number(e.target.value);
                                          updateCutPlane(sel.id, { pos_y: v, ...(sel.axis === 'y' ? { ratio: v } : {}) });
                                        }}
                                      />
                                      <b>{((Number(sel.pos_y ?? 0.5) - 0.5) * dims[1]).toFixed(1)}mm</b>
                                    </label>
                                    <label className="me-slider-row">
                                      <span>高度 Z</span>
                                      <input
                                        type="range"
                                        min="0.05"
                                        max="0.95"
                                        step="0.01"
                                        value={sel.pos_z ?? 0.5}
                                        onChange={(e) => {
                                          const v = Number(e.target.value);
                                          updateCutPlane(sel.id, { pos_z: v, ...(sel.axis === 'z' ? { ratio: v } : {}) });
                                        }}
                                      />
                                      <b>{(Number(sel.pos_z ?? 0.5) * dims[2]).toFixed(1)}mm</b>
                                    </label>
                                  </div>

                                  <div className="me-plane-slider-group">
                                    <span className="me-slider-title">旋转斜切角度（可切到 3D 视图「旋转斜切」直接拧转）</span>
                                    <label className="me-slider-row">
                                      <span>俯仰 X</span>
                                      <input
                                        type="range"
                                        min="-85"
                                        max="85"
                                        step="1"
                                        value={sel.rot_x ?? 0}
                                        onChange={(e) => updateCutPlane(sel.id, { rot_x: Number(e.target.value) })}
                                      />
                                      <b>{sel.rot_x ?? 0}°</b>
                                    </label>
                                    <label className="me-slider-row">
                                      <span>侧倾 Y</span>
                                      <input
                                        type="range"
                                        min="-85"
                                        max="85"
                                        step="1"
                                        value={sel.rot_y ?? 0}
                                        onChange={(e) => updateCutPlane(sel.id, { rot_y: Number(e.target.value) })}
                                      />
                                      <b>{sel.rot_y ?? 0}°</b>
                                    </label>
                                    <label className="me-slider-row">
                                      <span>偏航 Z</span>
                                      <input
                                        type="range"
                                        min="-85"
                                        max="85"
                                        step="1"
                                        value={sel.rot_z ?? 0}
                                        onChange={(e) => updateCutPlane(sel.id, { rot_z: Number(e.target.value) })}
                                      />
                                      <b>{sel.rot_z ?? 0}°</b>
                                    </label>
                                  </div>

                                  <div className="me-plane-slider-group">
                                    <span className="me-slider-title">
                                      切面大小（{isLocal ? '局部裁切：仅切橙框内，不误切周围' : '全截面切割'}）
                                    </span>
                                    <label className="me-slider-row">
                                      <span>宽度 U</span>
                                      <input
                                        type="range"
                                        min="0.15"
                                        max="1.30"
                                        step="0.02"
                                        value={su}
                                        onChange={(e) => {
                                          const v = Number(e.target.value);
                                          updateCutPlane(sel.id, {
                                            size_u: v,
                                            cut_scope: v < 0.98 || sv < 0.98 ? 'local' : 'full',
                                          });
                                        }}
                                      />
                                      <b>{(maxSpan * su).toFixed(0)}mm</b>
                                    </label>
                                    <label className="me-slider-row">
                                      <span>高度 V</span>
                                      <input
                                        type="range"
                                        min="0.15"
                                        max="1.30"
                                        step="0.02"
                                        value={sv}
                                        onChange={(e) => {
                                          const v = Number(e.target.value);
                                          updateCutPlane(sel.id, {
                                            size_v: v,
                                            cut_scope: su < 0.98 || v < 0.98 ? 'local' : 'full',
                                          });
                                        }}
                                      />
                                      <b>{(maxSpan * sv).toFixed(0)}mm</b>
                                    </label>
                                  </div>
                                </div>
                              </div>
                            );
                          })()}

                          <label className="field">
                            给 AI 的补充拼装要求（可选）
                            <input
                              value={splitPrompt}
                              onChange={(e) => setSplitPrompt(e.target.value)}
                              placeholder="例如：只把翅膀/帽球单独斜切下来，切面定位销做粗一点"
                            />
                          </label>
                          <button
                            type="button"
                            className="button primary full"
                            disabled={!!busy || customCutPlanes.length === 0}
                            onClick={() => handleSplitModel(true)}
                          >
                            <Scissors size={15} />
                            {busy === 'split' ? '正在按切面斜切并生成垂直连接结构…' : '按当前 3D 切面执行 AI 拆件'}
                          </button>
                        </div>
                      )}
                      <p className="muted" style={{ margin: 0, fontSize: 12 }}>
                        提示：拆件是最终步骤。拆件完成后将锁定整体模型修改，如需再改整体结构可随时点击「取消拆件」或通过「版本历史 / 修改日志」回到拆件前版本。
                      </p>
                    </>
                  )}
                </div>
              )}

              {/* TAB 2: AI Printability Analysis */}
              {panelTab === 'analyze' && (
                <div className="me-tab-body">
                  <div className="me-analyze-form">
                    <label className="field">
                      额外关注点（可选）
                      <input
                        value={analyzeNotes}
                        onChange={(e) => setAnalyzeNotes(e.target.value)}
                        placeholder="例如：打算用 PLA 免支撑打印 / 需要承重 / 要放进 10cm 盒子里"
                      />
                    </label>
                    <button
                      type="button"
                      className="button primary full"
                      disabled={!!busy}
                      onClick={handleAnalyze}
                    >
                      <Sparkles size={16} />
                      {busy === 'analyze' ? '正在多视角分析模型…' : '运行 AI 可打印性深度分析'}
                    </button>
                  </div>

                  {analysis ? (
                    <div className="me-analysis-result">
                      <div className="me-score-row">
                        <div>
                          <span className="me-sub-label">可打印性评分（{analysis.revision}）</span>
                          <h3>{analysis.summary}</h3>
                        </div>
                        <div
                          className={`me-score-badge ${
                            analysis.printability_score >= 80
                              ? 'ok'
                              : analysis.printability_score >= 60
                                ? 'warn'
                                : 'err'
                          }`}
                        >
                          {analysis.printability_score}
                        </div>
                      </div>

                      {analysis.issues?.length > 0 && (
                        <div className="me-analysis-block warn">
                          <h4>
                            <AlertTriangle size={14} /> 发现的风险与注意事项
                          </h4>
                          <ul>
                            {analysis.issues.map((x, i) => (
                              <li key={i}>{x}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {analysis.slicer_tips?.length > 0 && (
                        <div className="me-analysis-block">
                          <h4>P1S 切片参数建议</h4>
                          <ul>
                            {analysis.slicer_tips.map((x, i) => (
                              <li key={i}>{x}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {analysis.suggested_edits?.length > 0 && (
                        <div className="me-analysis-block">
                          <h4>AI 推荐一键优化</h4>
                          <div className="me-prompt-chips">
                            {analysis.suggested_edits.map((s, i) => (
                              <button
                                key={i}
                                type="button"
                                className="me-prompt-chip highlight"
                                disabled={!!busy}
                                title={s.prompt}
                                onClick={() => handleAiEdit(s.prompt)}
                              >
                                <Wand2 size={13} /> {s.title}
                              </button>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  ) : (
                    <p className="muted" style={{ marginTop: 12 }}>
                      点击上方按钮，AI 将结合模型四视角渲染图和精确悬垂/水密/尺寸指标，给出针对 P1S 的切片建议和一键优化操作。
                    </p>
                  )}
                </div>
              )}

              {/* TAB 3: Manual Precision Geometry Controls */}
              {panelTab === 'manual' && (
                <div className={`me-tab-body me-manual-stack ${isSplitLocked ? 'is-locked' : ''}`}>
                  <div className="me-tool-box">
                    <h4>
                      <Layers size={14} /> 尺寸缩放
                    </h4>
                    <div className="me-inline-row">
                      <input
                        type="number"
                        min="5"
                        max="256"
                        placeholder={metrics ? `目标高度 Z (当前 ${metrics.dimensions_mm[2]}mm)` : '目标高度 (mm)'}
                        value={scaleTargetZ}
                        onChange={(e) => setScaleTargetZ(e.target.value)}
                      />
                      <button
                        type="button"
                        className="button secondary"
                        disabled={!!busy || !scaleTargetZ}
                        onClick={() =>
                          handleManualOp({ type: 'scale', target_z_mm: Number(scaleTargetZ), keep_aspect: true })
                        }
                      >
                        等比定高
                      </button>
                    </div>
                    <div className="me-inline-row">
                      <input
                        type="number"
                        min="10"
                        max="500"
                        value={scalePercent}
                        onChange={(e) => setScalePercent(e.target.value)}
                      />
                      <button
                        type="button"
                        className="button secondary"
                        disabled={!!busy}
                        onClick={() => handleManualOp({ type: 'scale', factor: Number(scalePercent) / 100 })}
                      >
                        按 {scalePercent}% 缩放
                      </button>
                    </div>
                  </div>

                  <div className="me-tool-box">
                    <h4>
                      <RotateCw size={14} /> 旋转与镜像
                    </h4>
                    <div className="me-btn-row">
                      <button type="button" className="button secondary" disabled={!!busy} onClick={() => handleManualOp({ type: 'rotate', axis: 'x', degrees: 90 })}>
                        X +90°
                      </button>
                      <button type="button" className="button secondary" disabled={!!busy} onClick={() => handleManualOp({ type: 'rotate', axis: 'y', degrees: 90 })}>
                        Y +90°
                      </button>
                      <button type="button" className="button secondary" disabled={!!busy} onClick={() => handleManualOp({ type: 'rotate', axis: 'z', degrees: 90 })}>
                        Z +90°
                      </button>
                      <button type="button" className="button secondary" disabled={!!busy} onClick={() => handleManualOp({ type: 'mirror', axis: 'x' })}>
                        <FlipHorizontal size={14} /> 镜像
                      </button>
                    </div>
                  </div>

                  <div className="me-tool-box">
                    <h4>
                      <Scissors size={14} /> 切平底面（去除悬空底部）
                    </h4>
                    <div className="me-inline-row">
                      <input
                        type="number"
                        step="0.5"
                        min="0.2"
                        max="100"
                        value={cutBottomMm}
                        onChange={(e) => setCutBottomMm(e.target.value)}
                      />
                      <button
                        type="button"
                        className="button secondary"
                        disabled={!!busy}
                        onClick={() =>
                          handleManualOp({ type: 'cut_plane', axis: 'z', offset_mm: Number(cutBottomMm), keep: 'above' })
                        }
                      >
                        切掉底部 {cutBottomMm}mm
                      </button>
                    </div>
                  </div>

                  <div className="me-tool-box">
                    <h4>
                      <Box size={14} /> 底部加底座
                    </h4>
                    <div className="me-inline-row">
                      <select value={baseShape} onChange={(e) => setBaseShape(e.target.value)}>
                        <option value="cylinder">圆形底座</option>
                        <option value="rect">矩形底座</option>
                      </select>
                      <input type="number" min="1" max="20" value={baseThick} onChange={(e) => setBaseThick(e.target.value)} title="厚度 mm" />
                      <input type="number" min="0" max="30" value={baseMargin} onChange={(e) => setBaseMargin(e.target.value)} title="外扩 mm" />
                      <button
                        type="button"
                        className="button secondary"
                        disabled={!!busy}
                        onClick={() =>
                          handleManualOp({
                            type: 'add_base',
                            shape: baseShape,
                            thickness_mm: Number(baseThick),
                            margin_mm: Number(baseMargin),
                          })
                        }
                      >
                        添加
                      </button>
                    </div>
                  </div>

                  <div className="me-tool-box">
                    <h4>
                      <CircleDot size={14} /> 布尔打孔（Blender 精确布尔）
                    </h4>
                    <div className="me-inline-row">
                      <select value={holeAxis} onChange={(e) => setHoleAxis(e.target.value)}>
                        <option value="z">垂直打穿 (Z)</option>
                        <option value="y">前后打穿 (Y)</option>
                        <option value="x">左右打穿 (X)</option>
                      </select>
                      <input type="number" min="1" max="80" value={holeDiam} onChange={(e) => setHoleDiam(e.target.value)} title="孔径 mm" />
                      <button
                        type="button"
                        className="button secondary"
                        disabled={!!busy}
                        onClick={() => handleManualOp({ type: 'drill_hole', axis: holeAxis, diameter_mm: Number(holeDiam) })}
                      >
                        打 {holeDiam}mm 孔
                      </button>
                    </div>
                  </div>

                  <div className="me-tool-box">
                    <h4>
                      <Type size={14} /> 表面浮雕 / 刻字
                    </h4>
                    <div className="me-inline-row">
                      <input value={textStr} maxLength={24} onChange={(e) => setTextStr(e.target.value)} placeholder="英文/数字" />
                      <select value={textMode} onChange={(e) => setTextMode(e.target.value)}>
                        <option value="emboss">凸起浮雕</option>
                        <option value="engrave">凹陷刻字</option>
                      </select>
                      <select value={textFace} onChange={(e) => setTextFace(e.target.value)}>
                        <option value="top">顶面</option>
                        <option value="front">正面</option>
                        <option value="back">背面</option>
                        <option value="bottom">底面</option>
                      </select>
                      <button
                        type="button"
                        className="button secondary"
                        disabled={!!busy || !textStr.trim()}
                        onClick={() =>
                          handleManualOp({
                            type: 'add_text',
                            text: textStr.trim(),
                            mode: textMode,
                            face: textFace,
                            size_mm: Number(textSize) || 10,
                            depth_mm: 1.5,
                          })
                        }
                      >
                        应用
                      </button>
                    </div>
                  </div>

                  <div className="me-tool-box">
                    <h4>
                      <Wrench size={14} /> 网格修复与平滑
                    </h4>
                    <div className="me-btn-row">
                      <button type="button" className="button secondary" disabled={!!busy} onClick={() => handleManualOp({ type: 'repair_mesh' })}>
                        一键修复水密/补洞
                      </button>
                      <button type="button" className="button secondary" disabled={!!busy} onClick={() => handleManualOp({ type: 'smooth', iterations: 4, factor: 0.4 })}>
                        表面平滑
                      </button>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </aside>
        </div>
      )}
      {/* Download Confirmation Modal when Solid AMS Preview is Unsaved */}
      {downloadConfirmAction && pendingSolidColor && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setDownloadConfirmAction(null)}>
          <section className="modal" role="dialog" aria-modal="true" aria-label="确认保存当前上色结果">
            <div className="modal-heading">
              <h2>确认保存当前上色结果</h2>
              <button type="button" className="icon-button" onClick={() => setDownloadConfirmAction(null)}>
                <X size={20} />
              </button>
            </div>
            <p className="modal-intro">
              你刚才在 3D 视图中实时预览了整体上色：
              <strong>
                「{pendingSolidColor.slot_label} · {pendingSolidColor.filament_name}」
              </strong>
              ，该颜色目前仅在预览视图生效，尚未正式生成模型文件。是否先确认生成带 AMS 配色的正式模型并继续？
            </p>
            <div className="me-confirm-modal-actions">
              <button
                type="button"
                className="button primary full"
                disabled={!!busy}
                onClick={async () => {
                  const act = downloadConfirmAction;
                  setDownloadConfirmAction(null);
                  const updatedSess = await handleConfirmPendingSolidColor();
                  if (updatedSess?.current) {
                    triggerDownloadOrBambu(act, updatedSess.current);
                  }
                }}
              >
                <CheckCircle2 size={16} /> 确认生成并继续
              </button>
              <button
                type="button"
                className="button secondary full"
                disabled={!!busy}
                onClick={() => {
                  const act = downloadConfirmAction;
                  setDownloadConfirmAction(null);
                  triggerDownloadOrBambu(act, cur);
                }}
              >
                直接下载当前已保存版本
              </button>
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
