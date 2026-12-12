import React, { useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import {
  ArrowRight,
  Bot,
  Sparkles,
  Send,
  Trash2,
  BookmarkPlus,
  CheckCircle2,
  AlertCircle,
  RefreshCw,
  Wrench,
  ShieldAlert,
  ExternalLink,
  Download,
  XCircle,
  MessageCircle,
  Printer,
  Package,
  Zap,
  HardDrive,
  Wallet,
  FileText,
} from 'lucide-react';
import { requestJson } from './request-json';
import './onboarding.css';

const ADVISOR_ROLE = 'sarah';
const ADVISOR_NAME = 'AI 助理顾问';

function bambuStudioHref(relUrl) {
  if (!relUrl) return '';
  const abs = typeof window !== 'undefined' ? `${window.location.origin}${relUrl}` : relUrl;
  const isWin = typeof navigator !== 'undefined' && /Windows/i.test(navigator.userAgent || '');
  return isWin ? `bambustudio://open?file=${encodeURIComponent(abs)}` : `bambustudioopen://${encodeURIComponent(abs)}`;
}

const QUICK_PROMPTS = [
  '帮我查一下 P1S 当前状态、温度和 AMS 耗材余量',
  '看一眼摄像头实时画面，热床现在干净吗？',
  '分析一下 P1S SD 卡空间占用和本月打印成本账本',
  '检查 AI 炒面监工、自动化规则与微信推送状态',
  '导出当前项目 3MF 文件，给我发送到 Bambu Studio 的按钮',
  '帮我把 P1S 机箱照明灯打开，再列出最近 5 条打印历史',
];

const CAPABILITY_BADGES = [
  'P1S 直连控制与跳过零件',
  '摄像头巡检与 AI 炒面监工',
  '耗材库与 AMS 唯一料卷绑定',
  'AI 建模与 3D 拆件编辑',
  '自动化与微信双向控制',
  'SD 卡空间与打印成本账本',
];

async function sendRoleJson(url, body = {}, method = 'POST') {
  const session = await requestJson('/api/prepared/session');
  return requestJson(url, {
    method,
    headers: {
      'Content-Type': 'application/json',
      'X-PrintLab-CSRF': session.csrf_token,
    },
    body: JSON.stringify(body),
  });
}

function fmtTime(t) {
  if (!t) return '';
  const d = new Date(t);
  return Number.isNaN(+d)
    ? ''
    : d.toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export default function Onboarding({ onNavigate, onDocument }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');

  // Unified AI 助理顾问 chat state (backed by unified sarah role channel)
  const [rolesMeta, setRolesMeta] = useState(null);
  const [projects, setProjects] = useState([]);
  const [chatData, setChatData] = useState(null);
  const [chatLoading, setChatLoading] = useState(false);
  const [chatBusy, setChatBusy] = useState('');
  const [chatError, setChatError] = useState('');
  const [chatNotice, setChatNotice] = useState('');
  const [inputText, setInputText] = useState('');
  const [attachedProject, setAttachedProject] = useState('');
  const [savingNoteId, setSavingNoteId] = useState('');
  const [actionBusyId, setActionBusyId] = useState('');
  const [bedChecks, setBedChecks] = useState({});
  const [wechatCfg, setWechatCfg] = useState(null);
  const [wechatBusy, setWechatBusy] = useState(false);
  const messagesEndRef = useRef(null);

  async function loadAll(signal) {
    try {
      const [obRes, rolesRes, projRes, wxRes] = await Promise.all([
        fetch('/api/onboarding', { cache: 'no-store', signal }).then((r) => {
          if (!r.ok) throw new Error(`工作室状态读取失败（${r.status}）`);
          return r.json();
        }),
        fetch('/api/ai/roles', { cache: 'no-store', signal })
          .then((r) => (r.ok ? r.json() : null))
          .catch(() => null),
        fetch('/api/projects', { cache: 'no-store', signal })
          .then((r) => (r.ok ? r.json() : { projects: [] }))
          .catch(() => ({ projects: [] })),
        fetch('/api/wechat/config', { cache: 'no-store', signal })
          .then((r) => (r.ok ? r.json() : null))
          .catch(() => null),
      ]);
      setData(obRes);
      if (rolesRes) setRolesMeta(rolesRes);
      if (wxRes) setWechatCfg(wxRes);
      setProjects(Array.isArray(projRes?.projects) ? projRes.projects.filter((p) => p.status !== 'archived') : []);
      setError('');
    } catch (failure) {
      if (failure.name !== 'AbortError') setError(failure.message);
    }
  }

  async function loadChat() {
    setChatLoading(true);
    setChatError('');
    try {
      const res = await requestJson(`/api/ai/roles/${ADVISOR_ROLE}/chat`);
      setChatData(res);
    } catch (err) {
      setChatError(err.message);
    } finally {
      setChatLoading(false);
    }
  }

  useEffect(() => {
    const controller = new AbortController();
    loadAll(controller.signal);
    loadChat();
    const onRefresh = () => loadAll();
    window.addEventListener('printlab:refresh', onRefresh);
    return () => {
      controller.abort();
      window.removeEventListener('printlab:refresh', onRefresh);
    };
  }, []);

  useEffect(() => {
    if (chatData?.messages?.length || chatBusy) {
      messagesEndRef.current?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }
  }, [chatData?.messages?.length, chatBusy]);

  async function handleToggleWechatBridge() {
    if (!wechatCfg || wechatBusy) return;
    setWechatBusy(true);
    setChatError('');
    try {
      const res = await sendRoleJson('/api/wechat/config', { enabled: !wechatCfg.enabled }, 'PUT');
      if (res?.config) setWechatCfg(res.config);
      else await loadAll();
    } catch (err) {
      setChatError(`切换微信通道失败：${err.message}`);
    } finally {
      setWechatBusy(false);
    }
  }

  async function handleRefreshIntro(force = true) {
    if (chatBusy) return;
    setChatBusy('init');
    setChatError('');
    setChatNotice('');
    try {
      const res = await sendRoleJson(`/api/ai/roles/${ADVISOR_ROLE}/init`, { force });
      setChatData(res.chat);
      if (res.onboarding) setData(res.onboarding);
      await loadAll();
      setChatNotice(
        res.reused
          ? `${ADVISOR_NAME} 已就绪，可直接开始对话。`
          : `${ADVISOR_NAME} 已重新读取全部设备、耗材、监工、SD 卡与账本数据并更新自我介绍。`
      );
    } catch (err) {
      setChatError(err.message);
    } finally {
      setChatBusy('');
    }
  }

  async function handleSendMessage(overrideText) {
    const fromComposer = typeof overrideText !== 'string';
    const text = (fromComposer ? inputText : overrideText).trim();
    if (!text || chatBusy) return;
    const projectCtx = attachedProject || null;
    const optimisticId = `optimistic-${Date.now()}`;
    const optimisticMsg = {
      id: optimisticId,
      sender: 'user',
      content: text,
      at: new Date().toISOString(),
      project_id: projectCtx,
      optimistic: true,
    };

    if (fromComposer) setInputText('');
    setChatBusy('send');
    setChatError('');
    setChatNotice('');
    setChatData((prev) => ({
      ...(prev || { role: ADVISOR_ROLE, messages: [] }),
      messages: [...(prev?.messages || []), optimisticMsg],
    }));

    try {
      const res = await sendRoleJson(`/api/ai/roles/${ADVISOR_ROLE}/message`, {
        message: text,
        project_id: projectCtx,
      });
      setChatData(res.chat);
      if (res.onboarding) setData(res.onboarding);
      if (res.mutated) window.dispatchEvent(new Event('printlab:refresh'));
      await loadAll();
    } catch (err) {
      setChatData((prev) =>
        prev ? { ...prev, messages: (prev.messages || []).filter((m) => m.id !== optimisticId) } : prev
      );
      if (fromComposer) setInputText((cur) => (cur ? cur : text));
      setChatError(err.message);
    } finally {
      setChatBusy('');
    }
  }

  async function handleClearChat() {
    if (chatBusy) return;
    setChatBusy('clear');
    setChatError('');
    setChatNotice('');
    try {
      const res = await sendRoleJson(`/api/ai/roles/${ADVISOR_ROLE}/clear`, {});
      setChatData(res.chat);
      await loadAll();
      setChatNotice('已清空当前对话消息（共享偏好、经验档案与设备配置不受影响）。');
    } catch (err) {
      setChatError(err.message);
    } finally {
      setChatBusy('');
    }
  }

  async function handleSaveNote(msg, target) {
    if (savingNoteId) return;
    setSavingNoteId(`${msg.id}:${target}`);
    setChatError('');
    setChatNotice('');
    try {
      await sendRoleJson(`/api/ai/roles/${ADVISOR_ROLE}/save-note`, {
        target,
        note: msg.content.slice(0, 3500),
      });
      await loadAll();
      setChatNotice(`已通过版本校验写入 Context/${target}.md。`);
    } catch (err) {
      setChatError(`写入共享档案失败：${err.message}`);
    } finally {
      setSavingNoteId('');
    }
  }

  async function handleConfirmAction(act) {
    if (actionBusyId) return;
    setActionBusyId(act.id);
    setChatError('');
    setChatNotice('');
    try {
      const res = await sendRoleJson(
        `/api/ai/roles/${ADVISOR_ROLE}/actions/${encodeURIComponent(act.id)}/confirm`,
        { confirm_bed_clear: Boolean(bedChecks[act.id]) }
      );
      setChatData(res.chat);
      setChatNotice(`已执行：${act.title}`);
      window.dispatchEvent(new Event('printlab:refresh'));
      await loadAll();
    } catch (err) {
      setChatError(`执行失败：${err.message}`);
      await loadChat();
    } finally {
      setActionBusyId('');
    }
  }

  async function handleCancelAction(act) {
    if (actionBusyId) return;
    setActionBusyId(act.id);
    setChatError('');
    setChatNotice('');
    try {
      const res = await sendRoleJson(
        `/api/ai/roles/${ADVISOR_ROLE}/actions/${encodeURIComponent(act.id)}/cancel`,
        {}
      );
      setChatData(res.chat);
      setChatNotice(`已取消：${act.title}`);
    } catch (err) {
      setChatError(`取消失败：${err.message}`);
    } finally {
      setActionBusyId('');
    }
  }

  function openDocument(row) {
    onDocument({ title: row.name, path: row.path, url: '/api/documents/' + row.path });
  }

  const apiConfigured = rolesMeta?.configured ?? chatData?.configured ?? false;
  const advisorRole = (data?.roles || []).find((r) => r.role === ADVISOR_ROLE) || null;
  const isIntroduced = advisorRole?.status === 'introduced';
  const deviceOnline = data?.device?.state === 'online';
  const spoolCount = data?.inventory?.state === 'online' ? (data?.inventory?.items || []).length : null;
  const sharedDocs = (data?.shared_documents || []).filter((row) => row.sha256);

  return (
    <div className="onboarding-page">
      <header className="page-heading">
        <div>
          <span className="eyebrow">AI ASSISTANT · BAMBULAB STUDIO</span>
          <h1>{ADVISOR_NAME}</h1>
          <p>
            融合 3D 打印顾问与工作室总控的全部能力：实时控机、视觉巡检、耗材与 AMS 管理、AI 建模拆件、自动化、微信联动及成本空间分析，在一个窗口全部搞定。
          </p>
        </div>
        <div className="advisor-head-status">
          <span className={`status ${apiConfigured ? 'positive' : 'attention'}`}>
            <span />
            {apiConfigured ? 'OpenAI 已就绪' : 'API 待配置'}
          </span>
          <span className={`status ${deviceOnline ? 'positive' : ''}`}>
            <span />
            {deviceOnline ? `P1S 在线 (${data?.device?.lan_ip || 'LAN'})` : '打印机离线'}
          </span>
        </div>
      </header>

      {error && (
        <div role="alert" className="inline-error">
          {error}。{data ? '保留上次读取的资料。' : '请刷新重试。'}
        </div>
      )}
      {!data && !error && <p className="muted">正在连接 AI 助理顾问与工作空间…</p>}

      {data && (
        <>
          {/* Unified AI 助理顾问 Chat Workspace */}
          <section className="onboarding-panel role-chat-panel" aria-label="AI 助理顾问对话窗口">
            <div className="advisor-hero-bar">
              <div className="advisor-identity">
                <div className="advisor-avatar" aria-hidden="true">
                  <Bot size={22} />
                </div>
                <div>
                  <div className="advisor-title-row">
                    <h2>{ADVISOR_NAME}</h2>
                    <span className={`status ${isIntroduced && apiConfigured ? 'positive' : ''}`}>
                      <span />
                      {isIntroduced ? '全站工具已就绪' : '等待首次自我介绍'}
                    </span>
                  </div>
                  <p className="muted advisor-sub">
                    L1 查询与 L2 日常控制自动执行；L3 高风险操作（停打、跳过零件、删除、实体开打）必经本页确认卡。
                  </p>
                </div>
              </div>

              <div className="role-chat-tools">
                <label className="role-project-select">
                  <span>项目上下文</span>
                  <select value={attachedProject} onChange={(e) => setAttachedProject(e.target.value)}>
                    <option value="">全局工作空间</option>
                    {projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.id} · {p.name}
                        {p.current_revision ? ` (${p.current_revision})` : ''}
                      </option>
                    ))}
                  </select>
                </label>
                <button
                  type="button"
                  className="button secondary role-tool-btn"
                  disabled={!!chatBusy || !apiConfigured}
                  onClick={() => handleRefreshIntro(true)}
                  title="重新读取当前全部设备、耗材、监工、SD 卡与账本状态并更新自我介绍"
                >
                  <RefreshCw size={15} className={chatBusy === 'init' ? 'spin' : ''} />
                  {chatBusy === 'init' ? '正在更新介绍…' : isIntroduced ? '刷新自我介绍' : '生成首次介绍'}
                </button>
                <button
                  type="button"
                  className="button secondary role-tool-btn"
                  disabled={!!chatBusy || !(chatData?.messages?.length)}
                  onClick={handleClearChat}
                  title="清空当前对话记录"
                >
                  <Trash2 size={15} />
                  清空
                </button>
              </div>
            </div>

            <div className="advisor-cap-strip" aria-label="已整合能力">
              {CAPABILITY_BADGES.map((cap) => (
                <span key={cap} className="advisor-cap-pill">
                  <Sparkles size={12} />
                  {cap}
                </span>
              ))}
            </div>

            {!apiConfigured && (
              <div className="role-chat-banner warn">
                <AlertCircle size={17} />
                <span>尚未配置 OpenAI API Key，请先到「AI 设计台」完成配置后再直接对话。</span>
                <button className="button primary" onClick={() => onNavigate('ai')}>
                  前往 AI 设计台配置
                </button>
              </div>
            )}

            {chatNotice && (
              <div className="role-chat-banner ok" role="status">
                <CheckCircle2 size={17} />
                <span>{chatNotice}</span>
              </div>
            )}

            {chatError && (
              <div className="role-chat-banner err" role="alert">
                <AlertCircle size={17} />
                <span>{chatError}</span>
              </div>
            )}

            <div className="role-chat-messages">
              {chatLoading && !chatData ? (
                <p className="muted">正在加载对话记录…</p>
              ) : chatData?.messages?.length ? (
                chatData.messages.map((msg) => (
                  <article
                    key={msg.id}
                    className={`role-bubble ${msg.sender === 'user' ? 'user' : 'assistant'}`}
                  >
                    <div className="role-bubble-meta">
                      <strong>{msg.sender === 'user' ? '你' : ADVISOR_NAME}</strong>
                      <span>
                        {msg.kind === 'introduction' ? '能力介绍 · ' : ''}
                        {msg.project_id ? `关联 ${msg.project_id} · ` : ''}
                        {msg.model && msg.model !== 'onboarding-record' ? `${msg.model} · ` : ''}
                        {fmtTime(msg.at)}
                      </span>
                    </div>
                    <div className="markdown role-bubble-body">
                      <ReactMarkdown>{msg.content}</ReactMarkdown>
                    </div>

                    {/* Tool Execution Receipts (L1/L2/L3) */}
                    {msg.sender === 'assistant' && Array.isArray(msg.tool_executions) && msg.tool_executions.length > 0 && (
                      <div className="role-tools-box">
                        <details open={msg.tool_executions.some((t) => t.level !== 'L1' || !t.ok || t.links)}>
                          <summary>
                            <Wrench size={14} />
                            <span>已调用 {msg.tool_executions.length} 项系统工具</span>
                          </summary>
                          <ul className="role-tool-list">
                            {msg.tool_executions.map((t, idx) => (
                              <li key={`${msg.id}-t-${idx}`} className={t.ok ? 'ok' : 'err'}>
                                <span className={`role-level-tag lvl-${(t.level || 'L1').toLowerCase()}`}>
                                  {t.level || 'L1'}
                                </span>
                                {t.ok ? <CheckCircle2 size={14} /> : <XCircle size={14} />}
                                <div className="role-tool-text">
                                  <strong>{t.label || t.tool}</strong>
                                  <span>{t.summary}</span>
                                  {t.links && (
                                    <div className="role-tool-links">
                                      {t.links.bambu_studio_url && (
                                        <a className="button primary role-mini-btn" href={bambuStudioHref(t.links.bambu_studio_url)}>
                                          <ExternalLink size={14} />
                                          一键发送到 Bambu Studio
                                        </a>
                                      )}
                                      {t.links.download_url && (
                                        <a className="button secondary role-mini-btn" href={t.links.download_url} download={t.links.filename || ''}>
                                          <Download size={14} />
                                          下载 3MF
                                        </a>
                                      )}
                                      {t.links.navigate_route && (
                                        <button
                                          type="button"
                                          className="button secondary role-mini-btn"
                                          onClick={() => onNavigate(t.links.navigate_route)}
                                        >
                                          打开对应页面
                                          <ArrowRight size={14} />
                                        </button>
                                      )}
                                    </div>
                                  )}
                                </div>
                              </li>
                            ))}
                          </ul>
                        </details>
                      </div>
                    )}

                    {/* L3 High-Risk Interactive Confirmation Cards */}
                    {msg.sender === 'assistant' && Array.isArray(msg.pending_actions) && msg.pending_actions.length > 0 && (
                      <div className="role-l3-stack">
                        {msg.pending_actions.map((act) => {
                          const isPending = act.status === 'pending';
                          const isBusy = actionBusyId === act.id;
                          const bedOk = !act.requires_bed_clear || Boolean(bedChecks[act.id]);
                          return (
                            <div key={act.id} className={`role-l3-card status-${act.status}`}>
                              <div className="role-l3-head">
                                <div className="role-l3-title">
                                  <ShieldAlert size={17} />
                                  <strong>{act.title}</strong>
                                </div>
                                <span className={`role-l3-badge status-${act.status}`}>
                                  {act.status === 'pending'
                                    ? 'L3 待确认'
                                    : act.status === 'executed'
                                      ? '已执行'
                                      : act.status === 'cancelled'
                                        ? '已取消'
                                        : act.status === 'expired'
                                          ? '已过期'
                                          : '执行失败'}
                                </span>
                              </div>
                              <p className="role-l3-summary">{act.summary}</p>
                              {Array.isArray(act.details) && act.details.length > 0 && (
                                <ul className="role-l3-details">
                                  {act.details.map((line, i) => (
                                    <li key={i}>{line}</li>
                                  ))}
                                </ul>
                              )}
                              {isPending ? (
                                <>
                                  {act.requires_bed_clear && (
                                    <label className="role-l3-check">
                                      <input
                                        type="checkbox"
                                        checked={Boolean(bedChecks[act.id])}
                                        onChange={(e) =>
                                          setBedChecks((prev) => ({ ...prev, [act.id]: e.target.checked }))
                                        }
                                      />
                                      <span>我已核对打印板已清理干净、机型与 AMS 装料无误</span>
                                    </label>
                                  )}
                                  <div className="role-l3-actions">
                                    <button
                                      type="button"
                                      className="button danger role-mini-btn"
                                      disabled={!!actionBusyId || !bedOk}
                                      onClick={() => handleConfirmAction(act)}
                                    >
                                      {isBusy ? '执行中…' : '确认执行'}
                                    </button>
                                    <button
                                      type="button"
                                      className="button secondary role-mini-btn"
                                      disabled={!!actionBusyId}
                                      onClick={() => handleCancelAction(act)}
                                    >
                                      取消
                                    </button>
                                  </div>
                                </>
                              ) : (
                                (act.result_summary || act.error) && (
                                  <p className="role-l3-outcome">{act.result_summary || act.error}</p>
                                )
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}

                    {msg.sender === 'assistant' && msg.kind !== 'action_receipt' && (
                      <div className="role-bubble-actions">
                        <button
                          type="button"
                          className="role-save-chip"
                          disabled={!!savingNoteId}
                          onClick={() => handleSaveNote(msg, 'profile')}
                        >
                          <BookmarkPlus size={13} />
                          {savingNoteId === `${msg.id}:profile` ? '保存中…' : '记入共同偏好'}
                        </button>
                        <button
                          type="button"
                          className="role-save-chip"
                          disabled={!!savingNoteId}
                          onClick={() => handleSaveNote(msg, 'lessons')}
                        >
                          <BookmarkPlus size={13} />
                          {savingNoteId === `${msg.id}:lessons` ? '保存中…' : '记入打印经验'}
                        </button>
                      </div>
                    )}
                  </article>
                ))
              ) : (
                <div className="role-chat-empty">
                  <Bot size={30} strokeWidth={1.5} />
                  <h3>你好，我是 {ADVISOR_NAME}</h3>
                  <p>
                    点击上方「刷新自我介绍」查看当前工作室全景汇报，或直接点选下方快捷指令开始操控设备、排查打印、管理耗材与账本。
                  </p>
                </div>
              )}
              {chatBusy === 'send' && (
                <article className="role-bubble assistant pending">
                  <div className="role-bubble-meta">
                    <strong>{ADVISOR_NAME}</strong>
                    <span>正在读取工作空间并调用系统工具…</span>
                  </div>
                </article>
              )}
              <div ref={messagesEndRef} />
            </div>

            <div className="role-quick-prompts">
              {QUICK_PROMPTS.map((q, idx) => (
                <button
                  key={idx}
                  type="button"
                  className="role-quick-chip"
                  disabled={!!chatBusy || !apiConfigured}
                  onClick={() => handleSendMessage(q)}
                >
                  {q}
                </button>
              ))}
            </div>

            <form
              className="role-chat-composer"
              onSubmit={(e) => {
                e.preventDefault();
                handleSendMessage();
              }}
            >
              <textarea
                rows={2}
                value={inputText}
                disabled={!!chatBusy || !apiConfigured}
                onChange={(e) => setInputText(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent?.isComposing) {
                    e.preventDefault();
                    handleSendMessage();
                  }
                }}
                placeholder="直接向 AI 助理顾问下达指令或咨询（如查设备/看摄像头/调风扇灯光/管理耗材/建自动化/查账本/导出 3MF；Enter 发送）…"
              />
              <button
                type="submit"
                className="button primary"
                disabled={!!chatBusy || !apiConfigured || !inputText.trim()}
              >
                <Send size={16} />
                {chatBusy === 'send' ? '执行中…' : '发送'}
              </button>
            </form>
          </section>

          {/* Bottom 2-Column Studio Console: WeChat Bridge + Studio Overview & Shared Docs */}
          <div className="advisor-bottom-grid">
            <section className="onboarding-panel advisor-side-card">
              <div className="advisor-card-head">
                <div className="advisor-card-title">
                  <MessageCircle size={18} />
                  <h2>微信双向 AI 控制</h2>
                </div>
                {wechatCfg && (
                  <div className="advisor-card-ops">
                    <span className={`status ${wechatCfg.enabled ? 'positive' : ''}`}>
                      <span />
                      {wechatCfg.enabled ? '已启用' : '已暂停'}
                    </span>
                    <button
                      type="button"
                      className="button secondary role-tool-btn"
                      disabled={wechatBusy}
                      onClick={handleToggleWechatBridge}
                    >
                      {wechatCfg.enabled ? '暂停接收' : '恢复启用'}
                    </button>
                  </div>
                )}
              </div>
              <p className="muted advisor-card-desc">
                通过 AstrBot 接入微信，发送 <code>/bambu + 自然语言</code> 或图片即可与 AI 助理顾问联动控机、抓拍照片、建模与按日期清理 SD 卡（高危操作需 6 位确认码）。
              </p>
              {wechatCfg && (
                <div className="advisor-wx-meta">
                  <div>
                    <strong>快速路由模型：</strong>
                    <code>{wechatCfg.fast_model || 'gpt-4.1-mini'}</code>
                  </div>
                  <div className="advisor-wx-umo">
                    <strong>白名单 UMO：</strong>
                    <code>{wechatCfg.allowed_umos?.join(', ') || '未配置'}</code>
                  </div>
                  <div className="advisor-wx-examples">
                    <code>/bambu 看一下打印机现在的照片</code>
                    <code>/bambu 把打印机的灯关了</code>
                    <code>/bambu 清理 2026-11-01 之前的延时视频</code>
                  </div>
                  {wechatCfg.recent_logs?.length > 0 && (
                    <details className="advisor-collapse">
                      <summary>最近微信指令记录（{wechatCfg.recent_logs.length} 条）</summary>
                      <ul>
                        {wechatCfg.recent_logs.slice(0, 5).map((item, idx) => (
                          <li key={idx}>
                            <code>{(item.at || '').slice(5, 16).replace('T', ' ')}</code> · {item.text || item.kind}
                          </li>
                        ))}
                      </ul>
                    </details>
                  )}
                </div>
              )}
            </section>

            <section className="onboarding-panel advisor-side-card">
              <div className="advisor-card-head">
                <div className="advisor-card-title">
                  <Printer size={18} />
                  <h2>工作室连接与档案</h2>
                </div>
              </div>
              <p className="advisor-studio-line">
                <strong>{data.device_card?.model || 'Bambu Lab P1S'}</strong> ·{' '}
                {data.device?.message || '等待设备连接'}
              </p>
              <p className="muted advisor-card-desc">
                {spoolCount !== null
                  ? `耗材库已同步，当前共登记 ${spoolCount} 卷耗材记录。`
                  : '耗材库暂未读取，可在耗材库页面同步 AMS。'}
              </p>

              <div className="advisor-quick-nav">
                <button type="button" className="advisor-nav-chip" onClick={() => onNavigate('device')}>
                  <Printer size={14} />设备与跳过零件
                </button>
                <button type="button" className="advisor-nav-chip" onClick={() => onNavigate('materials')}>
                  <Package size={14} />耗材库
                </button>
                <button type="button" className="advisor-nav-chip" onClick={() => onNavigate('automations')}>
                  <Zap size={14} />自动化中心
                </button>
                <button type="button" className="advisor-nav-chip" onClick={() => onNavigate('history')}>
                  <Wallet size={14} />历史与成本账本
                </button>
                <button type="button" className="advisor-nav-chip" onClick={() => onNavigate('storage')}>
                  <HardDrive size={14} />设备资源与 SD 卡
                </button>
              </div>

              {sharedDocs.length > 0 && (
                <details className="advisor-collapse">
                  <summary>
                    <FileText size={14} />
                    共享工作空间档案（{sharedDocs.length} 份）
                  </summary>
                  <div className="onboarding-documents">
                    {sharedDocs.map((row) => (
                      <button className="text-link" key={row.name} onClick={() => openDocument(row)}>
                        {row.path}
                        <ArrowRight size={15} />
                      </button>
                    ))}
                  </div>
                </details>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
}
