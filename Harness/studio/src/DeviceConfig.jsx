import React, { useEffect, useState } from 'react';
import { Wifi, Save, PlugZap, CheckCircle2, AlertCircle, Trash2, X, Settings2 } from 'lucide-react';
import { requestJson } from './request-json';
import './device-config.css';

async function writeLanJson(url, method, body = {}) {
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

export default function DeviceConfig({ onRefresh }) {
  const [open, setOpen] = useState(false);
  const [cfg, setCfg] = useState(null);
  const [enabled, setEnabled] = useState(true);
  const [ip, setIp] = useState('');
  const [port, setPort] = useState('8883');
  const [serial, setSerial] = useState('');
  const [accessCode, setAccessCode] = useState('');
  const [model, setModel] = useState('Bambu Lab P1S');
  const [name, setName] = useState('Bambu Lab P1S');
  const [bambuddyUrl, setBambuddyUrl] = useState('');
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState(null);

  async function load() {
    try {
      const data = await requestJson('/api/device/lan');
      setCfg(data);
      setEnabled(data.enabled !== false);
      setIp(data.ip || '');
      setPort(String(data.port || 8883));
      setSerial(data.serial || '');
      setModel(data.model || 'Bambu Lab P1S');
      setName(data.name || data.model || 'Bambu Lab P1S');
      setBambuddyUrl(data.bambuddy_url || '');
    } catch (err) {
      setNotice({ type: 'error', text: `读取局域网直连配置失败：${err.message}` });
    }
  }

  useEffect(() => {
    if (open) {
      setNotice(null);
      load();
    }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('keydown', onKey);
    document.body.style.overflow = 'hidden';
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = '';
    };
  }, [open]);

  async function handleSave(clearCode = false) {
    setBusy(clearCode ? 'clear' : 'save');
    setNotice(null);
    try {
      const payload = {
        enabled,
        ip: ip.trim(),
        port: Number(port) || 8883,
        serial: serial.trim(),
        model: model.trim(),
        name: name.trim(),
        bambuddy_url: bambuddyUrl.trim(),
        clear_access_code: clearCode,
      };
      if (!clearCode && accessCode.trim()) payload.access_code = accessCode.trim();
      const updated = await writeLanJson('/api/device/lan', 'PUT', payload);
      setCfg(updated);
      setAccessCode('');
      setNotice({
        type: 'success',
        text: clearCode
          ? '已清除局域网访问码。'
          : '已保存局域网直连配置到 Runtime/private/printer-lan.json（权限 0600），正在刷新设备状态…',
      });
      await onRefresh?.();
    } catch (err) {
      setNotice({ type: 'error', text: err.message });
    } finally {
      setBusy('');
    }
  }

  async function handleTest() {
    setBusy('test');
    setNotice(null);
    try {
      if (ip.trim()) {
        const payload = {
          enabled: true,
          ip: ip.trim(),
          port: Number(port) || 8883,
          serial: serial.trim(),
          model: model.trim(),
          name: name.trim(),
          bambuddy_url: bambuddyUrl.trim(),
        };
        if (accessCode.trim()) payload.access_code = accessCode.trim();
        const saved = await writeLanJson('/api/device/lan', 'PUT', payload);
        setCfg(saved);
        setEnabled(true);
        setAccessCode('');
      }
      const res = await writeLanJson('/api/device/lan/test', 'POST', {});
      if (res.serial && !serial.trim()) setSerial(res.serial);
      setNotice({
        type: res.ok ? 'success' : 'error',
        text: res.message || (res.ok ? '局域网直连成功！' : '连接未就绪'),
      });
      await onRefresh?.();
    } catch (err) {
      setNotice({ type: 'error', text: err.message });
    } finally {
      setBusy('');
    }
  }

  return (
    <>
      <button className="button secondary" onClick={() => setOpen(true)}>
        <Settings2 size={17} />
        局域网直连配置
      </button>

      {open && (
        <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && setOpen(false)}>
          <section className="modal modal-wide lan-config-modal" role="dialog" aria-modal="true" aria-label="局域网直连配置">
            <div className="modal-heading">
              <div>
                <span className="section-eyebrow">DIRECT LAN · BAMBU MQTT TLS</span>
                <h2>局域网直连配置</h2>
              </div>
              <button className="icon-button" aria-label="关闭" onClick={() => setOpen(false)}>
                <X size={20} />
              </button>
            </div>

            <div className="lan-config-head">
              <p className="muted">
                直接通过局域网 TLS MQTT（8883 端口）读取拓竹打印机实时温度、打印进度与 AMS 装料，无需部署 Bambuddy。
              </p>
              <label className="lan-switch">
                <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
                <span>{enabled ? '已启用局域网直连' : '未启用'}</span>
              </label>
            </div>

            <div className="lan-form-grid">
              <label className="field">
                打印机局域网 IP 地址
                <input value={ip} onChange={(e) => setIp(e.target.value)} placeholder="例如：192.168.10.152" />
              </label>
              <label className="field">
                MQTT TLS 端口（拓竹默认 8883）
                <input
                  type="number"
                  min="1"
                  max="65535"
                  value={port}
                  onChange={(e) => setPort(e.target.value)}
                />
              </label>
              <label className="field">
                8 位局域网访问码（打印机屏幕：设置 → 网络 / 局域网模式）
                <input
                  type="password"
                  autoComplete="off"
                  value={accessCode}
                  onChange={(e) => setAccessCode(e.target.value)}
                  placeholder={
                    cfg?.access_code_configured
                      ? `已保存 ${cfg.access_code_masked || '********'}（留空则保持不变）`
                      : '输入 8 位 Access Code'
                  }
                />
              </label>
              <label className="field">
                打印机序列号 SN（推荐填写，可秒拉全量温度与 AMS；留空也会自动发现）
                <input value={serial} onChange={(e) => setSerial(e.target.value)} placeholder="例如：01P00A..." />
              </label>
              <label className="field">
                机型名称
                <input value={model} onChange={(e) => setModel(e.target.value)} placeholder="Bambu Lab P1S" />
              </label>
              <label className="field">
                外部 Bambuddy 地址（可选，未部署请留空）
                <input
                  value={bambuddyUrl}
                  onChange={(e) => setBambuddyUrl(e.target.value)}
                  placeholder="留空则使用 BambuLab 内置页面"
                />
              </label>
            </div>

            <div className="lan-actions">
              <button className="button primary" disabled={!!busy} onClick={handleTest}>
                <PlugZap size={16} />
                {busy === 'test' ? '正在保存并测试直连…' : '保存并测试直连'}
              </button>
              <button className="button secondary" disabled={!!busy} onClick={() => handleSave(false)}>
                <Save size={16} />
                {busy === 'save' ? '保存中…' : '仅保存配置'}
              </button>
              {cfg?.access_code_configured && (
                <button className="button secondary" disabled={!!busy} onClick={() => handleSave(true)}>
                  <Trash2 size={15} />
                  清除访问码
                </button>
              )}
              <span className="lan-safety-note">
                <Wifi size={14} /> 仅只读获取实时遥测与 AMS 状态，绝不自动下发实体打印。
              </span>
            </div>

            {notice && (
              <div className={`lan-banner ${notice.type}`} role="status">
                {notice.type === 'success' ? <CheckCircle2 size={17} /> : <AlertCircle size={17} />}
                <span>{notice.text}</span>
              </div>
            )}
          </section>
        </div>
      )}
    </>
  );
}
