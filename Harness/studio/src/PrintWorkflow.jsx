import React, { useEffect, useMemo, useState } from 'react';
import {
  Download,
  Printer,
  CheckCircle2,
  AlertCircle,
  Sparkles,
  ClipboardCheck,
  Sliders,
  ExternalLink,
} from 'lucide-react';
import { requestJson } from './request-json';
import CustomFilamentModal from './CustomFilamentModal';
import './print-workflow.css';

async function postWorkflow(url, body) {
  const session = await requestJson('/api/prepared/session');
  return requestJson(url, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-PrintLab-CSRF': session.csrf_token,
    },
    body: JSON.stringify(body),
  });
}

export default function PrintWorkflow({ project, revision, onNavigate }) {
  const [device, setDevice] = useState(null);
  const [slicerOpts, setSlicerOpts] = useState(null);
  const [spools, setSpools] = useState([]);
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  // Custom filament manager modal (two-way synced with Bambu Studio)
  const [customModalOpen, setCustomModalOpen] = useState(false);

  // Physical review form
  const [reviewOpen, setReviewOpen] = useState(false);
  const [outcome, setOutcome] = useState('accepted');
  const [reviewNotes, setReviewNotes] = useState('');
  const [spoolId, setSpoolId] = useState('');
  const [usedGrams, setUsedGrams] = useState('');

  const activeRev = revision || project?.current_revision;
  const files = Array.isArray(project?.files) ? project.files : [];

  const downloads = useMemo(() => {
    if (!activeRev) return {};
    const prefix = `Exports/${activeRev}/`;
    const find = (name) => files.find((f) => f.path === prefix + name);
    return {
      stl: find('model.stl'),
      step: find('model.step'),
      glb: find('model.glb'),
    };
  }, [files, activeRev]);

  const loadedAmsSummary = useMemo(() => {
    const out = [];
    const mods = device?.material_slots?.modules || [];
    const presets = slicerOpts?.filament_presets || [];
    mods.forEach((mod) => {
      (mod.slots || []).forEach((s) => {
        if (s.state === 'loaded') {
          const idxCode = (s.tray_info_idx || '').trim();
          const matched = idxCode
            ? presets.find((p) => (p.filament_id || '').toLowerCase() === idxCode.toLowerCase())
            : null;
          out.push(`槽${s.slot_number} ${matched?.short_name || s.material || '耗材'}`);
        }
      });
    });
    return out;
  }, [device, slicerOpts]);

  useEffect(() => {
    let live = true;
    const loadAll = () => {
      requestJson('/api/device')
        .then((d) => live && setDevice(d))
        .catch(() => {});
      requestJson('/api/workflow/slicer/options')
        .then((opts) => live && setSlicerOpts(opts))
        .catch(() => {});
      requestJson('/api/materials/library')
        .then((lib) => {
          if (!live) return;
          const activeSpools = (lib?.spools || []).filter((s) => s.status !== 'empty_spool');
          setSpools(activeSpools);
        })
        .catch(() => {});
    };
    loadAll();
    window.addEventListener('printlab:refresh', loadAll);
    return () => {
      live = false;
      window.removeEventListener('printlab:refresh', loadAll);
    };
  }, []);

  async function handlePhysicalReview(e) {
    e.preventDefault();
    if (busy || !reviewNotes.trim()) return;
    setBusy('review');
    setError('');
    setNotice('');
    try {
      const payload = {
        revision: activeRev || null,
        outcome,
        notes: reviewNotes.trim(),
      };
      if (spoolId && Number(usedGrams) > 0) {
        payload.spool_id = spoolId;
        payload.used_grams = Number(usedGrams);
      }
      const res = await postWorkflow(`/api/workflow/projects/${encodeURIComponent(project.id)}/physical-review`, payload);
      setReviewNotes('');
      setReviewOpen(false);
      setNotice(
        (res.status === 'completed' ? '实物验收已通过，项目状态已更新为「已完成」' : '已记录实物修改反馈') +
          (res.deducted_spool
            ? `；已同步从「${res.deducted_spool.name}」扣减用料（当前剩余 ${res.deducted_spool.remaining_grams} g）。`
            : '。'),
      );
      window.dispatchEvent(new Event('printlab:refresh'));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  if (!activeRev) return null;

  const printerOnline = device?.state === 'online';
  const step1Done = Boolean(downloads.stl || downloads.step);
  const step2Done = project?.status === 'completed';
  const safe3mfFilename = `${project.id}_${activeRev}.3mf`;
  const export3mfPath = `/api/workflow/projects/${encodeURIComponent(project.id)}/revisions/${encodeURIComponent(activeRev)}/${encodeURIComponent(safe3mfFilename)}`;
  const abs3mfUrl = typeof window !== 'undefined' ? `${window.location.origin}${export3mfPath}` : export3mfPath;
  const isWindows = typeof navigator !== 'undefined' && /Windows/i.test(navigator.userAgent || '');
  const sendToBambuStudioHref = isWindows
    ? `bambustudio://open?file=${encodeURIComponent(abs3mfUrl)}`
    : `bambustudioopen://${encodeURIComponent(abs3mfUrl)}`;

  function handleSendToBambuStudio() {
    setError('');
    setNotice('正在唤起桌面 Bambu Studio 并导入 .3mf 模型（如浏览器弹窗询问打开应用，请点“允许”）。');
    window.location.href = sendToBambuStudioHref;
  }

  return (
    <section className="pw-panel" aria-label="导出到 Bambu Studio 打印流程">
      <div className="pw-head">
        <div>
          <span className="section-eyebrow">EXPORT &amp; PRINT · {activeRev}</span>
          <h2>模型已就绪 · 导出打印流程</h2>
        </div>
        <div className={`pw-device-pill ${printerOnline ? 'online' : ''}`}>
          <Printer size={15} />
          <span>
            {printerOnline
              ? `${device.printer?.model || 'P1S'} 在线${loadedAmsSummary.length ? ` · AMS ${loadedAmsSummary.join(' / ')}` : ''}`
              : '打印机未连接（可随时导出 3MF 到 Bambu Studio）'}
          </span>
        </div>
      </div>

      {notice && (
        <div className="pw-banner ok" role="status">
          <CheckCircle2 size={17} />
          <span>{notice}</span>
        </div>
      )}
      {error && (
        <div className="pw-banner err" role="alert">
          <AlertCircle size={17} />
          <span>{error}</span>
        </div>
      )}

      <div className="pw-steps">
        {/* Step 1: Export .3mf for Bambu Studio */}
        <article className={`pw-step ${step1Done ? 'done' : ''}`}>
          <div className="pw-step-num">1</div>
          <div className="pw-step-body">
            <h3>一键发送到 Bambu Studio 摆盘切片并打印</h3>
            <p>
              点击「一键发送到 Bambu Studio」自动唤起桌面客户端并导入 1:1 毫米尺寸 .3mf 模型，也可以手动下载 .3mf / STL / STEP。
            </p>
            <div className="pw-btn-row">
              {downloads.stl && (
                <button type="button" className="button primary" onClick={handleSendToBambuStudio}>
                  <ExternalLink size={15} />
                  一键发送到 Bambu Studio
                </button>
              )}
              {downloads.stl && (
                <a className="button secondary" href={export3mfPath} download={safe3mfFilename}>
                  <Download size={15} />
                  下载 .3mf
                </a>
              )}
              {downloads.stl && (
                <a className="button secondary" href={downloads.stl.url} download>
                  <Download size={15} />
                  下载 STL
                </a>
              )}
              {downloads.step && (
                <a className="button secondary" href={downloads.step.url} download>
                  <Download size={15} />
                  下载 STEP
                </a>
              )}
              <button type="button" className="button secondary" onClick={() => setCustomModalOpen(true)}>
                <Sliders size={15} />
                自定义耗材配置{slicerOpts?.custom_filament_count ? `（${slicerOpts.custom_filament_count}）` : ''}
              </button>
              <button type="button" className="button secondary" onClick={() => onNavigate?.(`ai/${project.id}`)}>
                <Sparkles size={15} />
                回 AI 设计台微调
              </button>
            </div>
          </div>
        </article>

        {/* Step 2: Physical Review & Filament Deduction */}
        <article className={`pw-step ${step2Done ? 'done' : ''}`}>
          <div className="pw-step-num">2</div>
          <div className="pw-step-body">
            <h3>实物验收 &amp; 耗材库自动扣减</h3>
            <p>打印完成后登记尺寸与表面检查反馈，顺手按实际耗材克重从耗材库扣减余量（用完自动保留空盘）。</p>

            {!reviewOpen ? (
              <div className="pw-btn-row">
                <button type="button" className="button secondary" onClick={() => setReviewOpen(true)}>
                  <ClipboardCheck size={15} />
                  {step2Done ? '补充新的实物验收记录' : '登记实物验收与用料'}
                </button>
                <button type="button" className="button secondary" onClick={() => onNavigate?.('materials')}>
                  查看耗材库余量
                </button>
                {printerOnline && (
                  <button type="button" className="button secondary" onClick={() => onNavigate?.('device')}>
                    查看 P1S 实时状态
                  </button>
                )}
              </div>
            ) : (
              <form className="pw-review-form" onSubmit={handlePhysicalReview}>
                <div className="pw-form-grid">
                  <label className="pw-field">
                    <span>验收结论</span>
                    <select value={outcome} onChange={(e) => setOutcome(e.target.value)}>
                      <option value="accepted">验收通过（项目标记为已完成）</option>
                      <option value="needs_changes">需要继续修改（回到设计中）</option>
                    </select>
                  </label>
                  <label className="pw-field">
                    <span>本次使用耗材（自动扣减余量）</span>
                    <select value={spoolId} onChange={(e) => setSpoolId(e.target.value)}>
                      <option value="">暂不扣减耗材库</option>
                      {spools.map((sp) => (
                        <option key={sp.id} value={sp.id}>
                          {sp.id} · {sp.name}（剩 {sp.remaining_grams} g）
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="pw-field">
                    <span>消耗克重（g）</span>
                    <input
                      type="number"
                      min={0.1}
                      step={0.1}
                      placeholder="例如 24.5"
                      value={usedGrams}
                      onChange={(e) => setUsedGrams(e.target.value)}
                    />
                  </label>
                </div>
                <label className="pw-field">
                  <span>实物检查记录（尺寸装配、表面质感、支撑拆除情况）</span>
                  <textarea
                    rows={3}
                    required
                    value={reviewNotes}
                    onChange={(e) => setReviewNotes(e.target.value)}
                    placeholder="例如：纹理 PEI 底面平整，卡扣公差刚好，树状支撑一掰就掉，无拉丝。"
                  />
                </label>
                <div className="pw-btn-row">
                  <button type="submit" className="button primary" disabled={busy === 'review' || !reviewNotes.trim()}>
                    {busy === 'review' ? '保存中…' : '保存实物验收记录'}
                  </button>
                  <button type="button" className="button secondary" onClick={() => setReviewOpen(false)}>
                    取消
                  </button>
                </div>
              </form>
            )}
          </div>
        </article>
      </div>

      {customModalOpen && <CustomFilamentModal onClose={() => setCustomModalOpen(false)} />}
    </section>
  );
}
