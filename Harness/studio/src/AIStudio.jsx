import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  Sparkles,
  KeyRound,
  PlugZap,
  Image as ImageIcon,
  Code2,
  Eye,
  Plus,
  Check,
  CheckCircle2,
  AlertCircle,
  ArrowUpRight,
  Wrench,
  Save,
  Play,
  Settings2,
  Layers3,
  Trash2,
  Upload,
  X,
  RefreshCw,
} from 'lucide-react';
import { requestJson } from './request-json';
import './ai-studio.css';

const DEFAULT_BASE_URL = 'https://api.openai.com/v1';
const arr = (v) => (Array.isArray(v) ? v : []);

async function writeJson(url, method, body) {
  const session = await requestJson('/api/prepared/session');
  return requestJson(url, {
    method,
    headers: {
      'Content-Type': 'application/json',
      'X-PrintLab-CSRF': session.csrf_token,
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
}

const VERDICT_LABELS = {
  ready_for_slice_check: { label: '可进入切片核对', tone: 'positive' },
  needs_geometry_revision: { label: '建议先调整几何', tone: 'attention' },
  concept_feedback_only: { label: '概念阶段视觉建议', tone: 'accent' },
};

function fmtTime(t) {
  if (!t) return '';
  const d = new Date(t);
  return Number.isNaN(+d) ? '' : d.toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export default function AIStudio({ projectId, projects, onRefresh, onNavigate }) {
  const [config, setConfig] = useState(null);
  const [configOpen, setConfigOpen] = useState(false);
  const [apiKeyInput, setApiKeyInput] = useState('');
  const [baseUrlInput, setBaseUrlInput] = useState('https://api.openai.com/v1');
  const [textModelInput, setTextModelInput] = useState('gpt-4.1');
  const [visionModelInput, setVisionModelInput] = useState('gpt-4.1');
  const [imageModelInput, setImageModelInput] = useState('gpt-image-1');
  const [availableModels, setAvailableModels] = useState([]);
  const [manualModelInput, setManualModelInput] = useState(false);
  const [configBusy, setConfigBusy] = useState('');
  const [configMsg, setConfigMsg] = useState(null);

  const activeProjects = useMemo(() => arr(projects).filter((p) => p.status !== 'archived'), [projects]);
  const [selectedPid, setSelectedPid] = useState(projectId || activeProjects[0]?.id || '');
  const [newProjOpen, setNewProjOpen] = useState(false);
  const [newProjName, setNewProjName] = useState('');
  const [newProjKind, setNewProjKind] = useState('functional');
  const [newProjBrief, setNewProjBrief] = useState('');
  const [newProjBusy, setNewProjBusy] = useState(false);

  const [state, setState] = useState(null);
  const [stateLoading, setStateLoading] = useState(false);
  const [stateError, setStateError] = useState('');
  const [subTab, setSubTab] = useState('concepts');
  const [lightbox, setLightbox] = useState(null);

  // Concept generation states
  const [conceptMode, setConceptMode] = useState('shape');
  const [conceptPrompt, setConceptPrompt] = useState('');
  const [conceptStyle, setConceptStyle] = useState('');
  const [conceptCount, setConceptCount] = useState(2);
  const [conceptSize, setConceptSize] = useState('1024x1024');
  const [conceptRef, setConceptRef] = useState('');
  const [conceptBusy, setConceptBusy] = useState(false);
  const [conceptError, setConceptError] = useState('');
  const [selectionDrafts, setSelectionDrafts] = useState({});
  const [selectBusy, setSelectBusy] = useState('');
  const [uploadBusy, setUploadBusy] = useState(false);
  const [uploadTarget, setUploadTarget] = useState('concept');
  const fileInputRef = useRef(null);

  // CAD states
  const [cadEngine, setCadEngine] = useState('cadquery');
  const [cadPrompt, setCadPrompt] = useState('');
  const [cadBaseRev, setCadBaseRev] = useState('');
  const [cadRefImage, setCadRefImage] = useState('');
  const [cadErrorContext, setCadErrorContext] = useState('');
  const [cadBusy, setCadBusy] = useState('');
  const [cadMsg, setCadMsg] = useState(null);
  const [activeRev, setActiveRev] = useState('');
  const [editorCode, setEditorCode] = useState('');
  const [editorParams, setEditorParams] = useState('{}');
  const [editorEngine, setEditorEngine] = useState('cadquery');
  const [lastBuildError, setLastBuildError] = useState('');

  // Visual review states
  const [reviewRev, setReviewRev] = useState('');
  const [reviewConcept, setReviewConcept] = useState('');
  const [reviewManualImages, setReviewManualImages] = useState([]);
  const [reviewNotes, setReviewNotes] = useState('');
  const [reviewBusy, setReviewBusy] = useState(false);
  const [reviewError, setReviewError] = useState('');
  const [allReviews, setAllReviews] = useState([]);
  const [reviewScope, setReviewScope] = useState('project'); // 'project' | 'all'
  const [selectedReviewId, setSelectedReviewId] = useState('all'); // 'all' | specific review id

  async function loadConfig() {
    try {
      const cfg = await requestJson('/api/ai/config');
      setConfig(cfg);
      setBaseUrlInput(cfg.base_url || 'https://api.openai.com/v1');
      setTextModelInput(cfg.text_model || 'gpt-4.1');
      setVisionModelInput(cfg.vision_model || 'gpt-4.1');
      setImageModelInput(cfg.image_model || 'gpt-image-1');
    } catch (e) {
      setConfigMsg({ type: 'error', text: `读取 AI 配置失败：${e.message}` });
    }
  }

  async function loadAllReviews() {
    try {
      const res = await requestJson('/api/ai/reviews');
      setAllReviews(arr(res?.reviews));
    } catch {
      // ignore optional cross-project reviews fetch error
    }
  }

  async function loadProjectState(pid, { resetRev = false } = {}) {
    if (!pid) {
      setState(null);
      return;
    }
    setStateLoading(true);
    setStateError('');
    try {
      const data = await requestJson(`/api/ai/projects/${encodeURIComponent(pid)}/state`);
      setState(data);
      const revs = arr(data.revisions);
      if (revs.length) {
        const chosen = (!resetRev && revs.find((r) => r.revision === activeRev)) || revs[0];
        setActiveRev(chosen.revision);
        setEditorCode(chosen.model_py || '');
        setEditorParams(JSON.stringify(chosen.params_json || {}, null, 2));
        setEditorEngine(chosen.engine || 'cadquery');
        const builtRev = revs.find((r) => r.previews?.length);
        if (builtRev && (resetRev || !reviewRev)) {
          setReviewRev(builtRev.revision);
        } else if (!builtRev) {
          setReviewRev('');
        }
      } else {
        setActiveRev('');
        setReviewRev('');
        setEditorCode('');
        setEditorParams('{}');
      }
      loadAllReviews();
    } catch (e) {
      setStateError(e.message);
    } finally {
      setStateLoading(false);
    }
  }

  useEffect(() => {
    loadConfig();
  }, []);

  useEffect(() => {
    if (!configOpen) return;
    const onKey = (e) => {
      if (e.key === 'Escape') setConfigOpen(false);
    };
    document.addEventListener('keydown', onKey);
    document.body.style.overflow = 'hidden';
    if (config?.configured && availableModels.length === 0) {
      handleRefreshModels(true);
    }
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = '';
    };
  }, [configOpen]);

  useEffect(() => {
    if (projectId && projectId !== selectedPid) {
      setSelectedPid(projectId);
    } else if (!selectedPid && activeProjects.length) {
      setSelectedPid(activeProjects[0].id);
    }
  }, [projectId, activeProjects]);

  useEffect(() => {
    setActiveRev('');
    setReviewRev('');
    setReviewManualImages([]);
    setSelectedReviewId('all');
    setConceptRef('');
    setCadRefImage('');
    setLastBuildError('');
    setCadErrorContext('');
    if (selectedPid) loadProjectState(selectedPid, { resetRev: true });
    else setState(null);
  }, [selectedPid]);

  async function handleSaveConfig(clearKey = false) {
    setConfigBusy(clearKey ? 'clear' : 'save');
    setConfigMsg(null);
    try {
      const payload = {
        base_url: baseUrlInput.trim(),
        text_model: textModelInput.trim(),
        vision_model: visionModelInput.trim(),
        image_model: imageModelInput.trim(),
        clear_api_key: clearKey,
      };
      if (!clearKey && apiKeyInput.trim()) payload.api_key = apiKeyInput.trim();
      const updated = await writeJson('/api/ai/config', 'PUT', payload);
      setConfig(updated);
      setApiKeyInput('');
      setConfigMsg({
        type: 'success',
        text: clearKey ? '已清除保存的 API Key。' : '已安全保存至本机 Runtime/private/openai.json（权限 0600，不进 Git）。',
      });
    } catch (e) {
      setConfigMsg({ type: 'error', text: e.message });
    } finally {
      setConfigBusy('');
    }
  }

  async function handleRefreshModels(silent = false) {
    if (!silent) {
      setConfigBusy('models');
      setConfigMsg(null);
    }
    try {
      const res = await requestJson('/api/ai/models');
      const list = arr(res?.models);
      setAvailableModels(list);
      if (!silent) {
        setConfigMsg({
          type: 'success',
          text: `已刷新 ${list.length} 个可用模型，现在可以直接从下拉框选择后保存。`,
        });
      }
    } catch (e) {
      if (!silent) setConfigMsg({ type: 'error', text: e.message });
    } finally {
      if (!silent) setConfigBusy('');
    }
  }

  async function handleTestConfig() {
    setConfigBusy('test');
    setConfigMsg(null);
    try {
      const result = await writeJson('/api/ai/config/test', 'POST', {});
      const sample = arr(result.sample_models).slice(0, 6).join(', ');
      setConfigMsg({
        type: 'success',
        text: `${result.message}${sample ? ` 示例模型：${sample}` : ''}`,
      });
    } catch (e) {
      setConfigMsg({ type: 'error', text: e.message });
    } finally {
      setConfigBusy('');
    }
  }

  async function handleCreateProject(e) {
    e.preventDefault();
    if (!newProjName.trim() || newProjBusy) return;
    setNewProjBusy(true);
    setStateError('');
    try {
      const created = await writeJson('/api/ai/projects', 'POST', {
        name: newProjName.trim(),
        kind: newProjKind,
        brief: newProjBrief.trim(),
        summary: newProjBrief.trim().slice(0, 120),
      });
      setNewProjName('');
      setNewProjBrief('');
      setNewProjOpen(false);
      await onRefresh?.();
      setSelectedPid(created.id);
      onNavigate?.(`ai/${created.id}`);
    } catch (e2) {
      setStateError(`创建项目失败：${e2.message}`);
    } finally {
      setNewProjBusy(false);
    }
  }

  // All selectable reference images (uploaded local references + generated concept images)
  const allConceptImages = useMemo(() => {
    const list = [];
    for (const ref of arr(state?.references)) {
      list.push({
        roundId: ref.id,
        mode: 'upload',
        label: `上传参考图 · ${ref.label || ref.original_filename}`,
        path: ref.path,
        url: ref.url,
        selected: false,
        uploaded: true,
      });
    }
    for (const r of arr(state?.concepts)) {
      for (const opt of arr(r.options)) {
        list.push({
          roundId: r.id,
          mode: r.mode,
          label: `${r.id} · ${opt.label}`,
          path: opt.path,
          url: opt.url,
          selected: arr(r.selection?.selected_option_ids).includes(opt.id),
          uploaded: false,
        });
      }
    }
    return list;
  }, [state]);

  function triggerUpload(target) {
    setUploadTarget(target);
    fileInputRef.current?.click();
  }

  async function handleFileSelected(e) {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file || !selectedPid || uploadBusy) return;
    if (file.size > 15 * 1024 * 1024) {
      const msg = '图片不能超过 15 MB，请压缩后再上传。';
      if (uploadTarget === 'cad') setCadMsg({ type: 'error', text: msg });
      else setConceptError(msg);
      return;
    }
    setUploadBusy(true);
    setConceptError('');
    try {
      const dataUrl = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result || ''));
        reader.onerror = () => reject(new Error('读取本地图片失败'));
        reader.readAsDataURL(file);
      });
      const uploaded = await writeJson(`/api/ai/projects/${encodeURIComponent(selectedPid)}/references`, 'POST', {
        filename: file.name,
        data_base64: dataUrl,
        label: file.name.replace(/\.[^.]+$/, ''),
      });
      await loadProjectState(selectedPid);
      if (uploadTarget === 'cad') {
        setCadRefImage(uploaded.path);
        setCadMsg({ type: 'success', text: `已上传参考图「${uploaded.label}」并自动选为建模参考。` });
      } else {
        setConceptRef(uploaded.path);
      }
    } catch (err) {
      if (uploadTarget === 'cad') setCadMsg({ type: 'error', text: err.message });
      else setConceptError(err.message);
    } finally {
      setUploadBusy(false);
    }
  }

  // All selectable images in project for visual review fallback
  const allProjectImages = useMemo(() => {
    const list = [];
    for (const rev of arr(state?.revisions)) {
      for (const prev of arr(rev.previews)) {
        list.push({ label: `${rev.revision} · ${prev.name}`, path: prev.path, url: prev.url, kind: 'preview' });
      }
    }
    for (const img of allConceptImages) {
      list.push({ label: `概念图 · ${img.label}`, path: img.path, url: img.url, kind: 'concept' });
    }
    return list;
  }, [state, allConceptImages]);

  async function handleGenerateConcepts(e) {
    e.preventDefault();
    if (!selectedPid || !conceptPrompt.trim() || conceptBusy) return;
    setConceptBusy(true);
    setConceptError('');
    try {
      await writeJson(`/api/ai/projects/${encodeURIComponent(selectedPid)}/concepts`, 'POST', {
        prompt: conceptPrompt.trim(),
        mode: conceptMode,
        count: Number(conceptCount),
        size: conceptSize,
        reference_path: conceptRef || null,
        style_notes: conceptStyle.trim(),
      });
      await loadProjectState(selectedPid);
    } catch (err) {
      setConceptError(err.message);
    } finally {
      setConceptBusy(false);
    }
  }

  function toggleRoundOption(roundId, optId) {
    setSelectionDrafts((prev) => {
      const cur = prev[roundId] || { ids: [], quote: '' };
      const exists = cur.ids.includes(optId);
      const ids = exists ? cur.ids.filter((x) => x !== optId) : [...cur.ids, optId];
      return { ...prev, [roundId]: { ...cur, ids } };
    });
  }

  function setRoundQuote(roundId, quote) {
    setSelectionDrafts((prev) => ({
      ...prev,
      [roundId]: { ids: prev[roundId]?.ids || [], quote },
    }));
  }

  async function handleConfirmSelection(roundId, outcome = 'selected') {
    const draft = selectionDrafts[roundId] || { ids: [], quote: '' };
    if (outcome === 'selected' && !draft.ids.length) {
      setConceptError('请先点击勾选至少一个满意的候选方案。');
      return;
    }
    if (!draft.quote.trim()) {
      setConceptError('请填写你的选图理由（将作为真实用户原话归档到 Taste 记录）。');
      return;
    }
    setSelectBusy(roundId);
    setConceptError('');
    try {
      await writeJson(
        `/api/ai/projects/${encodeURIComponent(selectedPid)}/concepts/${encodeURIComponent(roundId)}/select`,
        'POST',
        {
          selected_option_ids: outcome === 'selected' ? draft.ids : [],
          quote: draft.quote.trim(),
          outcome,
        },
      );
      await loadProjectState(selectedPid);
    } catch (err) {
      setConceptError(err.message);
    } finally {
      setSelectBusy('');
    }
  }

  function selectRevisionForEdit(revObj) {
    setActiveRev(revObj.revision);
    setEditorCode(revObj.model_py || '');
    setEditorParams(JSON.stringify(revObj.params_json || {}, null, 2));
    setEditorEngine(revObj.engine || 'cadquery');
    setCadMsg(null);
    setLastBuildError('');
  }

  async function handleGenerateCad(e) {
    e.preventDefault();
    if (!selectedPid || !cadPrompt.trim() || cadBusy) return;
    setCadBusy('generate');
    setCadMsg(null);
    setLastBuildError('');
    try {
      const res = await writeJson(`/api/ai/projects/${encodeURIComponent(selectedPid)}/cad/generate`, 'POST', {
        prompt: cadPrompt.trim(),
        engine: cadEngine,
        base_revision: cadBaseRev || null,
        reference_image_path: cadRefImage || null,
        error_context: cadErrorContext.trim(),
      });
      setActiveRev(res.revision);
      setEditorCode(res.model_py || '');
      setEditorParams(JSON.stringify(res.params_json || {}, null, 2));
      setEditorEngine(res.engine || cadEngine);
      setCadErrorContext('');
      setCadMsg({ type: 'success', text: `已生成 ${res.revision}（${res.engine}）：${res.summary || '脚本已写入项目 Design 目录'}` });
      await loadProjectState(selectedPid);
    } catch (err) {
      setCadMsg({ type: 'error', text: err.message });
    } finally {
      setCadBusy('');
    }
  }

  async function handleSaveCad() {
    if (!selectedPid || !activeRev || cadBusy) return;
    let parsedParams;
    try {
      parsedParams = JSON.parse(editorParams || '{}');
    } catch (err) {
      setCadMsg({ type: 'error', text: `params.json 格式有误：${err.message}` });
      return;
    }
    setCadBusy('save');
    setCadMsg(null);
    try {
      const res = await writeJson(`/api/ai/projects/${encodeURIComponent(selectedPid)}/cad/save`, 'POST', {
        revision: activeRev,
        engine: editorEngine,
        model_py: editorCode,
        params_json: parsedParams,
      });
      setActiveRev(res.revision);
      setCadMsg({
        type: 'success',
        text: res.created_new_revision
          ? `原版本已构建不可覆盖，已自动另存为新版本 ${res.revision}。`
          : `已保存 ${res.revision} 的脚本与参数。`,
      });
      await loadProjectState(selectedPid);
    } catch (err) {
      setCadMsg({ type: 'error', text: err.message });
    } finally {
      setCadBusy('');
    }
  }

  async function handleBuildCad() {
    if (!selectedPid || !activeRev || cadBusy) return;
    setCadBusy('build');
    setCadMsg(null);
    setLastBuildError('');
    try {
      const res = await writeJson(`/api/ai/projects/${encodeURIComponent(selectedPid)}/cad/build`, 'POST', {
        revision: activeRev,
        engine: editorEngine,
      });
      const rawDims = arr(res.build?.dimensions_mm).map((n) => Number(n));
      const dims = rawDims.map((n) => n.toFixed(1)).join(' × ');
      const maxDim = rawDims.length ? Math.max(...rawDims) : 0;
      const repairNote = res.build?.mesh_repair?.applied
        ? `（已自动完成${res.build.mesh_repair.label || '水密网格修复'}）`
        : '';
      const tinyHint = maxDim > 0 && maxDim < 20
        ? ` · 提示：模型最大边仅 ${maxDim.toFixed(1)} mm，打印前请确认单位是否为 mm 而非 cm。`
        : '';
      setCadMsg({
        type: 'success',
        text: `构建完成（${res.revision}）！实测尺寸 ${dims} mm${repairNote}，已生成 STL/GLB 与多视角预览。${tinyHint}`,
      });
      setReviewRev(res.revision);
      await loadProjectState(selectedPid);
      await onRefresh?.();
    } catch (err) {
      setLastBuildError(err.message);
      setCadMsg({ type: 'error', text: err.message });
    } finally {
      setCadBusy('');
    }
  }

  function toggleManualReviewImage(path) {
    setReviewManualImages((prev) =>
      prev.includes(path) ? prev.filter((p) => p !== path) : [...prev, path].slice(0, 8),
    );
  }

  async function handleRunReview(e) {
    e.preventDefault();
    if (!selectedPid || reviewBusy) return;
    setReviewBusy(true);
    setReviewError('');
    try {
      await writeJson(`/api/ai/projects/${encodeURIComponent(selectedPid)}/review`, 'POST', {
        revision: reviewRev || null,
        concept_path: reviewConcept || null,
        image_paths: reviewManualImages.length ? reviewManualImages : null,
        notes: reviewNotes.trim(),
      });
      await loadProjectState(selectedPid);
    } catch (err) {
      setReviewError(err.message);
    } finally {
      setReviewBusy(false);
    }
  }

  const currentRevObj = useMemo(
    () => arr(state?.revisions).find((r) => r.revision === activeRev) || null,
    [state, activeRev],
  );
  const builtRevs = useMemo(() => arr(state?.revisions).filter((r) => r.previews?.length), [state]);
  const toolchain = config?.toolchain || state?.toolchain || {};

  return (
    <div className="ai-studio">
      <input
        ref={fileInputRef}
        type="file"
        accept="image/png,image/jpeg,image/webp"
        style={{ display: 'none' }}
        onChange={handleFileSelected}
      />
      <header className="page-heading">
        <div>
          <span className="eyebrow">OPENAI API · AI DESIGN WORKBENCH</span>
          <h1>AI 设计台</h1>
          <p>直连 OpenAI 或兼容接口，在工作台内完成概念出图、参数化 CAD 编写与多视角制造审查。</p>
        </div>
        <div className="ai-heading-actions">
          <span className={`ai-header-pill ${config?.configured ? 'ok' : ''}`}>
            <span className={`ai-dot ${config?.configured ? 'ok' : ''}`} />
            {config?.configured ? `已连接 · ${config.text_model || 'OpenAI'}` : '未配置 API'}
          </span>
          <button className="button secondary" onClick={() => setConfigOpen(true)}>
            <Settings2 size={16} />
            API 设置
          </button>
        </div>
      </header>

      {config && !config.configured && (
        <div className="ai-banner error ai-unconfigured-bar" role="status">
          <AlertCircle size={17} />
          <span>尚未配置 OpenAI API Key，配置完成后即可生成概念图、CAD 模型与视觉审查。</span>
          <button className="button primary" type="button" onClick={() => setConfigOpen(true)}>
            <KeyRound size={15} />
            配置 API Key
          </button>
        </div>
      )}

      {/* OpenAI API Settings Modal Popup */}
      {configOpen && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setConfigOpen(false)}>
          <section className="modal modal-wide ai-config-modal" role="dialog" aria-modal="true" aria-label="OpenAI API 设置">
            <div className="modal-heading">
              <div className="ai-modal-title-row">
                <h2>OpenAI API 设置</h2>
                <span className={`ai-header-pill ${config?.configured ? 'ok' : ''}`}>
                  <span className={`ai-dot ${config?.configured ? 'ok' : ''}`} />
                  {config?.configured ? `已就绪 (${config.api_key_masked || '环境变量'})` : '未配置'}
                </span>
              </div>
              <button className="icon-button" type="button" aria-label="关闭" onClick={() => setConfigOpen(false)}>
                <X size={20} />
              </button>
            </div>

            <div className="ai-config-body">
              <div className="ai-form-grid">
                <label className="field">
                  OpenAI API Key（本地加密存储于 Runtime/private/openai.json，不会提交到 Git）
                  <input
                    type="password"
                    autoComplete="off"
                    value={apiKeyInput}
                    onChange={(e) => setApiKeyInput(e.target.value)}
                    placeholder={
                      config?.configured
                        ? `已保存 ${config.api_key_masked || '密钥'}（留空则保持不变）`
                        : 'sk-...'
                    }
                  />
                </label>
                <label className="field">
                  Base URL（兼容官方接口、中转代理或本地 OpenAI 兼容服务）
                  <input
                    value={baseUrlInput}
                    onChange={(e) => setBaseUrlInput(e.target.value)}
                    placeholder="https://api.openai.com/v1"
                  />
                </label>
                <label className="field">
                  文本 / CAD 代码模型
                  {!manualModelInput && availableModels.length > 0 ? (
                    <select value={textModelInput} onChange={(e) => setTextModelInput(e.target.value)}>
                      {!availableModels.includes(textModelInput) && textModelInput && (
                        <option value={textModelInput}>{textModelInput}（当前）</option>
                      )}
                      {availableModels.map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      value={textModelInput}
                      onChange={(e) => setTextModelInput(e.target.value)}
                      placeholder="gpt-4.1 / gpt-4o / gpt-5"
                    />
                  )}
                </label>
                <label className="field">
                  多视角视觉审查模型
                  {!manualModelInput && availableModels.length > 0 ? (
                    <select value={visionModelInput} onChange={(e) => setVisionModelInput(e.target.value)}>
                      {!availableModels.includes(visionModelInput) && visionModelInput && (
                        <option value={visionModelInput}>{visionModelInput}（当前）</option>
                      )}
                      {availableModels.map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      value={visionModelInput}
                      onChange={(e) => setVisionModelInput(e.target.value)}
                      placeholder="gpt-4.1 / gpt-4o"
                    />
                  )}
                </label>
                <label className="field">
                  图像生成模型（概念图与三视图）
                  {!manualModelInput && availableModels.length > 0 ? (
                    <select value={imageModelInput} onChange={(e) => setImageModelInput(e.target.value)}>
                      {!availableModels.includes(imageModelInput) && imageModelInput && (
                        <option value={imageModelInput}>{imageModelInput}（当前）</option>
                      )}
                      {availableModels.map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      value={imageModelInput}
                      onChange={(e) => setImageModelInput(e.target.value)}
                      placeholder="gpt-image-1 / dall-e-3"
                    />
                  )}
                </label>
              </div>

              <div className="ai-config-actions">
                <button className="button primary" disabled={!!configBusy} onClick={() => handleSaveConfig(false)}>
                  <Save size={16} />
                  {configBusy === 'save' ? '保存中…' : '保存配置'}
                </button>
                <button
                  className="button secondary"
                  disabled={!!configBusy || (!config?.configured && !apiKeyInput.trim())}
                  onClick={handleTestConfig}
                >
                  <PlugZap size={16} />
                  {configBusy === 'test' ? '测试连接中…' : '测试连接'}
                </button>
                <button
                  className="button secondary"
                  disabled={!!configBusy || !config?.configured}
                  onClick={() => handleRefreshModels(false)}
                >
                  <RefreshCw size={15} className={configBusy === 'models' ? 'spin' : ''} />
                  {configBusy === 'models'
                    ? '刷新模型中…'
                    : `刷新模型列表${availableModels.length ? `（${availableModels.length}）` : ''}`}
                </button>
                {availableModels.length > 0 && (
                  <button
                    className="button secondary"
                    type="button"
                    onClick={() => setManualModelInput((v) => !v)}
                  >
                    {manualModelInput ? '切回下拉选择' : '手动输入模型'}
                  </button>
                )}
                {config?.api_key_source === 'saved' && (
                  <button className="button secondary" disabled={!!configBusy} onClick={() => handleSaveConfig(true)}>
                    <Trash2 size={15} />
                    清除密钥
                  </button>
                )}
              </div>
              <p className="ai-safety-note" style={{ marginTop: 10 }}>
                安全边界：AI 设计台只生成草稿、脚本与审查建议，绝不触发实体打印。
              </p>

              {configMsg && (
                <div className={`ai-banner ${configMsg.type}`} role="status">
                  {configMsg.type === 'success' ? <CheckCircle2 size={17} /> : <AlertCircle size={17} />}
                  <span>{configMsg.text}</span>
                </div>
              )}
            </div>
          </section>
        </div>
      )}

      {/* Project Selector Bar */}
      <section className="ai-project-bar">
        <div className="ai-project-picker">
          <label className="ai-inline-label">
            <span>当前作品</span>
            <select
              value={selectedPid}
              onChange={(e) => {
                setSelectedPid(e.target.value);
                if (e.target.value) onNavigate?.(`ai/${e.target.value}`);
              }}
            >
              {!activeProjects.length && <option value="">暂无项目，请先新建</option>}
              {activeProjects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.id} · {p.name}
                  {p.current_revision ? ` (${p.current_revision})` : ''}
                </option>
              ))}
            </select>
          </label>
          <button className="button secondary" onClick={() => setNewProjOpen((v) => !v)}>
            <Plus size={16} />
            新建项目
          </button>
          {selectedPid && (
            <button className="text-link" onClick={() => onNavigate?.(`projects/${selectedPid}`)}>
              打开项目详情
              <ArrowUpRight size={16} />
            </button>
          )}
        </div>
        {state && (
          <div className="ai-project-stats">
            <span>参考图 {arr(state.references).length}</span>
            <span>概念轮次 {arr(state.concepts).length}</span>
            <span>CAD 版本 {arr(state.revisions).length}</span>
            <span>视觉审查 {arr(state.reviews).length}</span>
          </div>
        )}
      </section>

      {newProjOpen && (
        <form className="ai-new-project" onSubmit={handleCreateProject}>
          <div className="ai-new-project-grid">
            <label className="field">
              作品名称
              <input
                required
                value={newProjName}
                onChange={(e) => setNewProjName(e.target.value)}
                placeholder="例如：桌面线缆理线夹 / 几何小夜灯摆件"
              />
            </label>
            <label className="field">
              作品类型
              <select value={newProjKind} onChange={(e) => setNewProjKind(e.target.value)}>
                <option value="functional">实用品（轨道 A/B）</option>
                <option value="sculpture">造型摆件（轨道 B）</option>
              </select>
            </label>
          </div>
          <label className="field">
            初始需求与尺寸（可选）
            <textarea
              rows={2}
              value={newProjBrief}
              onChange={(e) => setNewProjBrief(e.target.value)}
              placeholder="用途、摆放位置、已知尺寸、配色想法……"
            />
          </label>
          <div className="ai-row-actions">
            <button className="button primary" type="submit" disabled={newProjBusy || !newProjName.trim()}>
              <Plus size={16} />
              {newProjBusy ? '创建中…' : '创建并进入 AI 设计'}
            </button>
            <button className="button secondary" type="button" onClick={() => setNewProjOpen(false)}>
              取消
            </button>
          </div>
        </form>
      )}

      {stateError && (
        <div className="ai-banner error" role="alert">
          <AlertCircle size={17} />
          <span>{stateError}</span>
        </div>
      )}

      {!selectedPid ? (
        <div className="empty-state">
          <Sparkles size={34} strokeWidth={1.4} />
          <h3>先新建或选择一个项目</h3>
          <p>所有 AI 生成的概念图、CAD 代码和审查报告都会按 AI-3DLab 规范归档在对应项目目录中。</p>
          <button className="button primary" onClick={() => setNewProjOpen(true)}>
            <Plus size={16} />
            立即新建第一个项目
          </button>
        </div>
      ) : (
        <>
          {/* Feature Subtabs */}
          <div className="detail-tabs ai-subtabs" role="tablist" aria-label="AI 设计功能">
            <button
              role="tab"
              aria-selected={subTab === 'concepts'}
              className={subTab === 'concepts' ? 'selected' : ''}
              onClick={() => setSubTab('concepts')}
            >
              <ImageIcon size={16} /> 概念图与三视图
              <span>{arr(state?.concepts).length}</span>
            </button>
            <button
              role="tab"
              aria-selected={subTab === 'cad'}
              className={subTab === 'cad' ? 'selected' : ''}
              onClick={() => setSubTab('cad')}
            >
              <Code2 size={16} /> 参数化 CAD 生成
              <span>{arr(state?.revisions).length}</span>
            </button>
            <button
              role="tab"
              aria-selected={subTab === 'review'}
              className={subTab === 'review' ? 'selected' : ''}
              onClick={() => setSubTab('review')}
            >
              <Eye size={16} /> 多视角视觉审查
              <span>{arr(state?.reviews).length}</span>
            </button>
          </div>

          {stateLoading && !state ? (
            <p className="muted">正在读取项目设计状态…</p>
          ) : (
            <>
              {/* TAB 1: CONCEPTS & THREE-VIEW */}
              {subTab === 'concepts' && (
                <div className="ai-panel-stack">
                  <form className="ai-card" onSubmit={handleGenerateConcepts}>
                    <div className="ai-card-head">
                      <div>
                        <span className="section-eyebrow">TRACK B · IMAGE TO PRINT</span>
                        <h2>生成概念图 / 三视图候选</h2>
                      </div>
                      <div className="ai-segmented">
                        <button
                          type="button"
                          className={conceptMode === 'shape' ? 'selected' : ''}
                          onClick={() => setConceptMode('shape')}
                        >
                          单图外形概念
                        </button>
                        <button
                          type="button"
                          className={conceptMode === 'three_view' ? 'selected' : ''}
                          onClick={() => setConceptMode('three_view')}
                        >
                          三视图候选（正/右/顶）
                        </button>
                      </div>
                    </div>

                    <label className="field">
                      设计描述（建议写清用途、主体造型、比例与风格）
                      <textarea
                        rows={3}
                        required
                        value={conceptPrompt}
                        onChange={(e) => setConceptPrompt(e.target.value)}
                        placeholder={
                          conceptMode === 'shape'
                            ? '例如：一款极简桌面耳机收纳底座，底座可放置 U 盘，哑光磨砂双色质感，无悬空易打印'
                            : '例如：基于所选耳机底座概念，输出严格正视图、右视图、顶视图三视图'
                        }
                      />
                    </label>

                    <div className="ai-form-grid compact">
                      <label className="field">
                        风格与 AMS 配色备注（可选）
                        <input
                          value={conceptStyle}
                          onChange={(e) => setConceptStyle(e.target.value)}
                          placeholder="例如：奶白主色 + 冰蓝色点缀，哑光 PLA 质感"
                        />
                      </label>
                      <label className="field">
                        生成张数（支持选图对比归档）
                        <select value={conceptCount} onChange={(e) => setConceptCount(Number(e.target.value))}>
                          <option value={2}>2 张候选（较快、省额度）</option>
                          <option value={3}>3 张候选</option>
                          <option value={4}>4 张候选（标准轨道 B）</option>
                        </select>
                      </label>
                      <label className="field">
                        图片尺寸
                        <select value={conceptSize} onChange={(e) => setConceptSize(e.target.value)}>
                          <option value="1024x1024">1024 × 1024（方形）</option>
                          <option value="1536x1024">1536 × 1024（横向 · 适合三视图）</option>
                          <option value="1024x1536">1024 × 1536（竖向）</option>
                        </select>
                      </label>
                      <label className="field">
                        参考已有概念图 / 本地参考图（三视图强烈建议选择）
                        <div className="ai-ref-picker-row">
                          <select value={conceptRef} onChange={(e) => setConceptRef(e.target.value)}>
                            <option value="">不使用参考图</option>
                            {allConceptImages.map((img) => (
                              <option key={img.path} value={img.path}>
                                {img.selected ? '★ ' : ''}
                                {img.label}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            className="button secondary ai-upload-btn"
                            disabled={uploadBusy}
                            onClick={() => triggerUpload('concept')}
                          >
                            <Upload size={15} />
                            {uploadBusy && uploadTarget === 'concept' ? '上传中…' : '上传本地图'}
                          </button>
                        </div>
                      </label>
                    </div>

                    {conceptRef && (
                      <div className="ai-selected-ref-preview">
                        {(() => {
                          const found = allConceptImages.find((x) => x.path === conceptRef);
                          return found ? (
                            <>
                              <img src={found.url} alt={found.label} onClick={() => setLightbox({ url: found.url, title: found.label })} />
                              <div>
                                <strong>当前参考图：{found.label}</strong>
                                <span>生成时将自动参考这张图的外形与比例。</span>
                              </div>
                              <button type="button" className="text-link" onClick={() => setConceptRef('')}>
                                取消参考
                              </button>
                            </>
                          ) : null;
                        })()}
                      </div>
                    )}

                    {conceptError && (
                      <div className="ai-banner error" role="alert">
                        <AlertCircle size={17} />
                        <span>{conceptError}</span>
                      </div>
                    )}

                    <div className="ai-row-actions">
                      <button
                        className="button primary"
                        type="submit"
                        disabled={conceptBusy || !config?.configured || !conceptPrompt.trim()}
                      >
                        <Sparkles size={16} />
                        {conceptBusy ? `正在调用 ${config?.image_model} 生成 ${conceptCount} 张…` : '生成候选图'}
                      </button>
                      {!config?.configured && <span className="muted">请先在顶部配置 OpenAI API Key</span>}
                    </div>
                  </form>

                  {/* Uploaded Local Reference Images Strip */}
                  {arr(state?.references).length > 0 && (
                    <section className="ai-card">
                      <div className="ai-card-head">
                        <div>
                          <span className="section-eyebrow">UPLOADED REFERENCES · {arr(state.references).length} 张</span>
                          <h3>已上传的本地参考图</h3>
                        </div>
                        <button
                          type="button"
                          className="button secondary"
                          disabled={uploadBusy}
                          onClick={() => triggerUpload('concept')}
                        >
                          <Upload size={15} />
                          继续上传参考图
                        </button>
                      </div>
                      <div className="ai-concept-grid">
                        {arr(state.references).map((ref) => (
                          <article className={`ai-concept-option ${conceptRef === ref.path ? 'picked' : ''}`} key={ref.id}>
                            <button
                              type="button"
                              className="ai-concept-img-btn"
                              onClick={() => setLightbox({ url: ref.url, title: ref.label })}
                            >
                              <img src={ref.url} alt={ref.label} loading="lazy" />
                            </button>
                            <div className="ai-concept-foot">
                              <strong className="ai-ref-name" title={ref.label}>{ref.label}</strong>
                              <div className="ai-mini-actions">
                                <button
                                  type="button"
                                  className="ai-chip-btn"
                                  onClick={() => {
                                    setConceptMode('three_view');
                                    setConceptRef(ref.path);
                                    setConceptSize('1536x1024');
                                  }}
                                >
                                  出三视图
                                </button>
                                <button
                                  type="button"
                                  className="ai-chip-btn"
                                  onClick={() => {
                                    setCadRefImage(ref.path);
                                    setSubTab('cad');
                                  }}
                                >
                                  去建模
                                </button>
                              </div>
                            </div>
                          </article>
                        ))}
                      </div>
                    </section>
                  )}

                  {/* Concept Rounds List */}
                  {arr(state?.concepts).length > 0 ? (
                    arr(state.concepts).map((round) => {
                      const draft = selectionDrafts[round.id] || {
                        ids: arr(round.selection?.selected_option_ids),
                        quote: round.selection?.quote || '',
                      };
                      return (
                        <section className="ai-card" key={round.id}>
                          <div className="ai-card-head">
                            <div>
                              <span className="section-eyebrow">
                                {round.mode === 'three_view' ? '三视图候选' : '单图外形概念'} · {round.model} ·{' '}
                                {fmtTime(round.created_at)}
                              </span>
                              <h3>{round.prompt}</h3>
                            </div>
                            {round.selection && (
                              <span className="status positive">
                                <span />
                                已归档 Taste ({round.selection.taste_record_id})
                              </span>
                            )}
                          </div>

                          <div className="ai-concept-grid">
                            {arr(round.options).map((opt) => {
                              const picked = draft.ids.includes(opt.id);
                              return (
                                <article className={`ai-concept-option ${picked ? 'picked' : ''}`} key={opt.id}>
                                  <button
                                    type="button"
                                    className="ai-concept-img-btn"
                                    onClick={() => setLightbox({ url: opt.url, title: `${round.id} · ${opt.label}` })}
                                  >
                                    <img src={opt.url} alt={opt.label} loading="lazy" />
                                  </button>
                                  <div className="ai-concept-foot">
                                    <label className="ai-check-label">
                                      <input
                                        type="checkbox"
                                        checked={picked}
                                        onChange={() => toggleRoundOption(round.id, opt.id)}
                                      />
                                      <strong>{opt.label}</strong>
                                    </label>
                                    <div className="ai-mini-actions">
                                      {round.mode === 'shape' && (
                                        <button
                                          type="button"
                                          className="ai-chip-btn"
                                          onClick={() => {
                                            setConceptMode('three_view');
                                            setConceptRef(opt.path);
                                            setConceptSize('1536x1024');
                                            if (!conceptPrompt.trim()) setConceptPrompt(round.prompt);
                                          }}
                                        >
                                          出三视图
                                        </button>
                                      )}
                                      <button
                                        type="button"
                                        className="ai-chip-btn"
                                        onClick={() => {
                                          setCadRefImage(opt.path);
                                          setSubTab('cad');
                                        }}
                                      >
                                        去建模
                                      </button>
                                    </div>
                                  </div>
                                </article>
                              );
                            })}
                          </div>

                          <div className="ai-taste-bar">
                            <input
                              value={draft.quote}
                              onChange={(e) => setRoundQuote(round.id, e.target.value)}
                              placeholder="写下你的选图理由（原话），例如：方案 2 倒角干净，底部贴合且易拆支撑"
                            />
                            <button
                              type="button"
                              className="button primary"
                              disabled={selectBusy === round.id}
                              onClick={() => handleConfirmSelection(round.id, 'selected')}
                            >
                              <Check size={16} />
                              {selectBusy === round.id ? '归档中…' : '确认选择并归档 Taste'}
                            </button>
                            <button
                              type="button"
                              className="button secondary"
                              disabled={selectBusy === round.id}
                              onClick={() => handleConfirmSelection(round.id, 'none')}
                            >
                              本轮都不选
                            </button>
                          </div>
                        </section>
                      );
                    })
                  ) : (
                    <div className="empty-state">
                      <ImageIcon size={30} strokeWidth={1.3} />
                      <h3>还没有概念图轮次</h3>
                      <p>在上方输入想法即可调用 OpenAI 图像接口生成可对比的候选方案，并归档到 Taste。</p>
                    </div>
                  )}
                </div>
              )}

              {/* TAB 2: PARAMETRIC CAD */}
              {subTab === 'cad' && (
                <div className="ai-panel-stack">
                  <form className="ai-card" onSubmit={handleGenerateCad}>
                    <div className="ai-card-head">
                      <div>
                        <span className="section-eyebrow">TRACK A / B · PARAMETRIC MODELING</span>
                        <h2>自然语言生成 / 修改参数化脚本</h2>
                      </div>
                      <div className="ai-toolchain-badges">
                        <span className={`ai-badge ${toolchain.cadquery ? 'ok' : 'warn'}`}>
                          CadQuery {toolchain.cadquery ? '已安装' : '未安装'}
                        </span>
                        <span className={`ai-badge ${toolchain.blender ? 'ok' : 'warn'}`}>
                          Blender {toolchain.blender ? '已安装' : '未安装'}
                        </span>
                      </div>
                    </div>

                    <div className="ai-form-grid compact">
                      <label className="field">
                        建模引擎
                        <select value={cadEngine} onChange={(e) => setCadEngine(e.target.value)}>
                          <option value="cadquery">CadQuery（推荐 · 精确尺寸实用品 / STEP）</option>
                          <option value="blender">Blender Python（有机造型 / 摆件）</option>
                        </select>
                      </label>
                      <label className="field">
                        基于已有版本迭代（留空则新建 {state?.next_revision || 'v001'}）
                        <select value={cadBaseRev} onChange={(e) => setCadBaseRev(e.target.value)}>
                          <option value="">全新生成新版本</option>
                          {arr(state?.revisions).map((r) => (
                            <option key={r.revision} value={r.revision}>
                              基于 {r.revision} ({r.engine}) 修改
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="field">
                        参考概念图 / 本地参考图（可选 · 多模态识图建模）
                        <div className="ai-ref-picker-row">
                          <select value={cadRefImage} onChange={(e) => setCadRefImage(e.target.value)}>
                            <option value="">无参考图</option>
                            {allConceptImages.map((img) => (
                              <option key={img.path} value={img.path}>
                                {img.selected ? '★ ' : ''}
                                {img.label}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            className="button secondary ai-upload-btn"
                            disabled={uploadBusy}
                            onClick={() => triggerUpload('cad')}
                          >
                            <Upload size={15} />
                            {uploadBusy && uploadTarget === 'cad' ? '上传中…' : '上传本地图'}
                          </button>
                        </div>
                      </label>
                    </div>

                    <label className="field">
                      几何尺寸、结构接口与修改说明（单位 mm）
                      <textarea
                        rows={4}
                        required
                        value={cadPrompt}
                        onChange={(e) => setCadPrompt(e.target.value)}
                        placeholder="例如：做一个夹在 25mm 厚桌面上的理线夹，支持 3 根直径 5mm 数据线卡槽，开口 4mm，壁厚 3.2mm，底部平放无需支撑，外缘 1.5mm 倒角。"
                      />
                    </label>

                    {cadErrorContext && (
                      <div className="ai-error-attach">
                        <span>已附加构建错误日志，AI 将针对性修复。</span>
                        <button type="button" className="text-link" onClick={() => setCadErrorContext('')}>
                          清除附加日志
                        </button>
                      </div>
                    )}

                    <div className="ai-row-actions">
                      <button
                        className="button primary"
                        type="submit"
                        disabled={!!cadBusy || !config?.configured || !cadPrompt.trim()}
                      >
                        <Sparkles size={16} />
                        {cadBusy === 'generate'
                          ? '正在编写参数化脚本…'
                          : cadBaseRev
                            ? `基于 ${cadBaseRev} 生成新版本`
                            : `生成 ${state?.next_revision || 'v001'} 脚本`}
                      </button>
                      {!config?.configured && <span className="muted">请先在顶部配置 OpenAI API Key</span>}
                    </div>
                  </form>

                  {cadMsg && (
                    <div className={`ai-banner ${cadMsg.type}`} role="status">
                      {cadMsg.type === 'success' ? <CheckCircle2 size={17} /> : <AlertCircle size={17} />}
                      <div className="ai-banner-text">
                        <span>{cadMsg.text}</span>
                        {lastBuildError && (
                          <button
                            type="button"
                            className="ai-chip-btn"
                            onClick={() => {
                              setCadBaseRev(activeRev);
                              setCadErrorContext(lastBuildError);
                              setCadPrompt('请根据构建报错修复脚本并确保生成合法、水密、正体积的实体。');
                            }}
                          >
                            <Wrench size={14} /> 把报错发给 AI 自动修复
                          </button>
                        )}
                      </div>
                    </div>
                  )}

                  {/* Revision Editor & Build Preview */}
                  {arr(state?.revisions).length > 0 && (
                    <section className="ai-card">
                      <div className="ai-card-head">
                        <div className="ai-rev-tabs">
                          <Layers3 size={17} />
                          {arr(state.revisions).map((rev) => (
                            <button
                              key={rev.revision}
                              type="button"
                              className={`ai-rev-pill ${activeRev === rev.revision ? 'selected' : ''}`}
                              onClick={() => selectRevisionForEdit(rev)}
                            >
                              {rev.revision}
                              {rev.built ? ' · 已构建' : ' · 草稿'}
                            </button>
                          ))}
                        </div>
                        <div className="ai-row-actions">
                          <button className="button secondary" disabled={!!cadBusy} onClick={handleSaveCad}>
                            <Save size={15} />
                            {cadBusy === 'save' ? '保存中…' : currentRevObj?.built ? '另存新版本' : '保存脚本'}
                          </button>
                          <button
                            className="button primary"
                            disabled={!!cadBusy || currentRevObj?.built}
                            onClick={handleBuildCad}
                            title={currentRevObj?.built ? '已构建版本不可重复构建，请先另存或生成新版本' : '运行 AI-3DLab Build 生成 STL/GLB 与多视角预览'}
                          >
                            <Play size={15} />
                            {cadBusy === 'build'
                              ? '构建与渲染中…'
                              : currentRevObj?.built
                                ? '该版本已构建'
                                : '执行 AI-3DLab Build'}
                          </button>
                        </div>
                      </div>

                      {currentRevObj?.ai_meta?.summary && (
                        <div className="ai-notes-box">
                          <strong>AI 设计说明：</strong>
                          <p>{currentRevObj.ai_meta.summary}</p>
                          {arr(currentRevObj.ai_meta.assumptions).length > 0 && (
                            <ul>
                              {currentRevObj.ai_meta.assumptions.map((a, i) => (
                                <li key={i}>待核实假设：{a}</li>
                              ))}
                            </ul>
                          )}
                        </div>
                      )}

                      <div className="ai-code-split">
                        <label className="field">
                          <span>Design/{activeRev}/model.py（{editorEngine}）</span>
                          <textarea
                            className="ai-code-editor"
                            rows={16}
                            spellCheck={false}
                            value={editorCode}
                            onChange={(e) => setEditorCode(e.target.value)}
                          />
                        </label>
                        <label className="field">
                          <span>Design/{activeRev}/params.json（毫米 mm）</span>
                          <textarea
                            className="ai-code-editor"
                            rows={16}
                            spellCheck={false}
                            value={editorParams}
                            onChange={(e) => setEditorParams(e.target.value)}
                          />
                        </label>
                      </div>

                      {currentRevObj?.build && (
                        <div className="ai-build-result">
                          <div className="ai-card-head">
                            <div>
                              <span className="section-eyebrow">BUILD VERIFIED · {currentRevObj.revision}</span>
                              <h3>
                                尺寸 {arr(currentRevObj.build.dimensions_mm).map((n) => Number(n).toFixed(1)).join(' × ')} mm ·
                                体积 {Number(currentRevObj.build.volume_mm3 || 0).toFixed(1)} mm³
                              </h3>
                            </div>
                            <button
                              type="button"
                              className="button secondary"
                              onClick={() => {
                                setReviewRev(currentRevObj.revision);
                                setReviewManualImages([]);
                                setSubTab('review');
                              }}
                            >
                              <Eye size={16} />
                              前往多视角 AI 审查
                            </button>
                          </div>
                          {arr(currentRevObj.previews).length > 0 && (
                            <div className="ai-preview-strip">
                              {currentRevObj.previews.map((img) => (
                                <button
                                  type="button"
                                  key={img.path}
                                  className="ai-preview-thumb"
                                  onClick={() => setLightbox({ url: img.url, title: `${currentRevObj.revision} · ${img.name}` })}
                                >
                                  <img src={img.url} alt={img.name} />
                                  <span>{img.name}</span>
                                </button>
                              ))}
                            </div>
                          )}
                        </div>
                      )}
                    </section>
                  )}
                </div>
              )}

              {/* TAB 3: VISUAL REVIEW */}
              {subTab === 'review' && (
                <div className="ai-panel-stack">
                  <form className="ai-card" onSubmit={handleRunReview}>
                    <div className="ai-card-head">
                      <div>
                        <span className="section-eyebrow">MULTIMODAL MANUFACTURING REVIEW</span>
                        <h2>多视角视觉审查与制造性建议</h2>
                      </div>
                      <span className="ai-meta-chip">模型：{config?.vision_model || 'gpt-4.1'}</span>
                    </div>

                    <div className="ai-form-grid compact">
                      <label className="field">
                        审查已构建版本（自动读取 cover / front / right / top 渲染图）
                        <select value={reviewRev} onChange={(e) => setReviewRev(e.target.value)}>
                          <option value="">不绑定版本（按下方手动选择的图片审查）</option>
                          {builtRevs.map((r) => (
                            <option key={r.revision} value={r.revision}>
                              {r.revision} ({r.previews.length} 张实模视角图)
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="field">
                        目标概念图对照（可选 · 检查实模与目标偏差）
                        <select value={reviewConcept} onChange={(e) => setReviewConcept(e.target.value)}>
                          <option value="">不附加对照概念图</option>
                          {allConceptImages.map((img) => (
                            <option key={img.path} value={img.path}>
                              {img.selected ? '★ ' : ''}
                              {img.label}
                            </option>
                          ))}
                        </select>
                      </label>
                    </div>

                    {!reviewRev && allProjectImages.length > 0 && (
                      <div className="ai-manual-picker">
                        <span className="section-eyebrow">选择要审查的项目图片（最多 8 张）</span>
                        <div className="ai-thumb-selector">
                          {allProjectImages.map((img) => {
                            const active = reviewManualImages.includes(img.path);
                            return (
                              <button
                                key={img.path}
                                type="button"
                                className={`ai-thumb-pick ${active ? 'picked' : ''}`}
                                onClick={() => toggleManualReviewImage(img.path)}
                              >
                                <img src={img.url} alt={img.label} />
                                <span>{img.label}</span>
                              </button>
                            );
                          })}
                        </div>
                      </div>
                    )}

                    <label className="field">
                      本次审查重点关注（可选）
                      <textarea
                        rows={2}
                        value={reviewNotes}
                        onChange={(e) => setReviewNotes(e.target.value)}
                        placeholder="例如：检查悬垂是否免支撑、AMS 双色分件怎么更省换料、桌面卡口是否易断裂……"
                      />
                    </label>

                    {reviewError && (
                      <div className="ai-banner error" role="alert">
                        <AlertCircle size={17} />
                        <span>{reviewError}</span>
                      </div>
                    )}

                    <div className="ai-row-actions">
                      <button
                        className="button primary"
                        type="submit"
                        disabled={reviewBusy || !config?.configured || (!reviewRev && !reviewManualImages.length)}
                      >
                        <Eye size={16} />
                        {reviewBusy ? '正在多模态审查…' : '开始 AI 多视角审查'}
                      </button>
                      <span className="muted">结果自动保存为 Review/ai-reviews/*.md 与 .json，不替代实物验收。</span>
                    </div>
                  </form>

                  {/* Review History Scope & Filter Bar */}
                  {(() => {
                    const projectReviews = arr(state?.reviews);
                    const scopedReviews = reviewScope === 'all' ? allReviews : projectReviews;
                    const visibleReviews =
                      selectedReviewId === 'all'
                        ? scopedReviews
                        : scopedReviews.filter((r) => r.id === selectedReviewId);
                    return (
                      <>
                        <div className="ai-card" style={{ gap: 12 }}>
                          <div className="ai-card-head">
                            <div>
                              <span className="section-eyebrow">REVIEW ARCHIVE</span>
                              <h3 style={{ margin: '2px 0 0' }}>
                                历史视觉审查记录（当前项目 {projectReviews.length} 条 · 全部项目 {allReviews.length} 条）
                              </h3>
                            </div>
                            <div className="ai-segmented">
                              <button
                                type="button"
                                className={reviewScope === 'project' ? 'selected' : ''}
                                onClick={() => {
                                  setReviewScope('project');
                                  setSelectedReviewId('all');
                                }}
                              >
                                当前项目 ({projectReviews.length})
                              </button>
                              <button
                                type="button"
                                className={reviewScope === 'all' ? 'selected' : ''}
                                onClick={() => {
                                  setReviewScope('all');
                                  setSelectedReviewId('all');
                                }}
                              >
                                全部项目 ({allReviews.length})
                              </button>
                            </div>
                          </div>

                          {scopedReviews.length > 0 && (
                            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
                              <button
                                type="button"
                                className={`button ${selectedReviewId === 'all' ? 'primary' : 'secondary'}`}
                                style={{ height: 32, minHeight: 32, padding: '0 12px', fontSize: 12.5 }}
                                onClick={() => setSelectedReviewId('all')}
                              >
                                展开全部 ({scopedReviews.length})
                              </button>
                              {scopedReviews.map((rep) => (
                                <button
                                  key={rep.id}
                                  type="button"
                                  className={`button ${selectedReviewId === rep.id ? 'primary' : 'secondary'}`}
                                  style={{ height: 32, minHeight: 32, padding: '0 12px', fontSize: 12.5 }}
                                  onClick={() => setSelectedReviewId(rep.id)}
                                >
                                  {reviewScope === 'all' && rep.project_id ? `${rep.project_id} · ` : ''}
                                  {rep.revision || '草稿'} · {fmtTime(rep.created_at)}
                                </button>
                              ))}
                            </div>
                          )}
                        </div>

                        {visibleReviews.length > 0 ? (
                          visibleReviews.map((rep) => {
                            const badge = VERDICT_LABELS[rep.verdict] || { label: rep.verdict, tone: '' };
                            return (
                              <article className="ai-card ai-review-card" key={`${rep.project_id || selectedPid}-${rep.id}`}>
                                <div className="ai-card-head">
                                  <div>
                                    <span className="section-eyebrow">
                                      {rep.project_id ? `${rep.project_id}${rep.project_name ? ` ${rep.project_name}` : ''} · ` : ''}
                                      {rep.id} · {rep.model} · {fmtTime(rep.created_at)}
                                    </span>
                                    <h3>{rep.summary || 'AI 多视角审查报告'}</h3>
                                  </div>
                                  <span className={`status ${badge.tone}`}>
                                    <span />
                                    {badge.label}
                                  </span>
                                </div>

                                {arr(rep.images).length > 0 && (
                                  <div className="ai-preview-strip">
                                    {rep.images.map((img, i) => (
                                      <button
                                        type="button"
                                        key={`${rep.id}-${i}`}
                                        className="ai-preview-thumb"
                                        onClick={() => setLightbox({ url: img.url, title: `${img.role} (${img.path})` })}
                                      >
                                        <img src={img.url} alt={img.role} />
                                        <span>{img.role}</span>
                                      </button>
                                    ))}
                                  </div>
                                )}

                                <div className="ai-review-columns">
                                  <div>
                                    <h4>外观与几何核对</h4>
                                    <ul>
                                      {arr(rep.geometry_findings).map((item, i) => (
                                        <li key={i}>{item}</li>
                                      ))}
                                    </ul>
                                  </div>
                                  <div>
                                    <h4>可打印性与拆支撑</h4>
                                    <ul>
                                      {arr(rep.printability_findings).map((item, i) => (
                                        <li key={i}>{item}</li>
                                      ))}
                                    </ul>
                                  </div>
                                  <div>
                                    <h4>表面质感 / 省料 / AMS 建议</h4>
                                    <ul>
                                      {arr(rep.ams_material_suggestions).map((item, i) => (
                                        <li key={i}>{item}</li>
                                      ))}
                                    </ul>
                                  </div>
                                  <div>
                                    <h4>建议下一步</h4>
                                    <ul>
                                      {arr(rep.next_actions).map((item, i) => (
                                        <li key={i}>{item}</li>
                                      ))}
                                    </ul>
                                  </div>
                                </div>
                                <p className="fine-print">{rep.limits}</p>
                              </article>
                            );
                          })
                        ) : (
                          <div className="empty-state">
                            <Eye size={30} strokeWidth={1.3} />
                            <h3>{reviewScope === 'project' ? '当前项目还没有视觉审查记录' : '还没有视觉审查记录'}</h3>
                            <p>
                              {reviewScope === 'project' && allReviews.length > 0
                                ? `其他项目共有 ${allReviews.length} 条历史审查记录，可点击上方「全部项目」查看，或为当前项目运行一次审查。`
                                : '构建模型后（或选择已有概念图）即可运行多视角 AI 审查，报告将永久保存在项目 Review 目录中。'}
                            </p>
                          </div>
                        )}
                      </>
                    );
                  })()}
                </div>
              )}
            </>
          )}
        </>
      )}

      {lightbox && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setLightbox(null)}>
          <div className="modal modal-wide ai-lightbox">
            <div className="modal-heading">
              <h2>{lightbox.title}</h2>
              <button className="icon-button" aria-label="关闭" onClick={() => setLightbox(null)}>
                <X size={20} />
              </button>
            </div>
            <img src={lightbox.url} alt={lightbox.title} />
          </div>
        </div>
      )}
    </div>
  );
}
