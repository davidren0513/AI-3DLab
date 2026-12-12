import React, { useEffect, useRef, useState } from 'react';
import { Camera, Pause, Play, RefreshCw, Download, Maximize2, VideoOff, LoaderCircle } from 'lucide-react';

export default function DeviceCamera({ device }) {
  const isLan = device?.connection_mode === 'direct_lan';
  const isOnline = device?.state === 'online';

  const [streaming, setStreaming] = useState(true);
  const [streamKey, setStreamKey] = useState(1);
  const [snapTick, setSnapTick] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const [errMsg, setErrMsg] = useState('');
  const [fullscreen, setFullscreen] = useState(false);

  const imgRef = useRef(null);
  const frameRef = useRef(null);

  const activeSrc = !isLan || !isOnline
    ? ''
    : streaming
      ? `/api/device/lan/camera/stream?k=${streamKey}`
      : snapTick > 0
        ? `/api/device/lan/camera/snapshot?t=${snapTick}`
        : '';

  // Abort MJPEG HTTP connection immediately on unmount or pause so P1S camera slot is released
  useEffect(() => {
    return () => {
      if (imgRef.current) {
        imgRef.current.src = '';
      }
    };
  }, []);

  useEffect(() => {
    if (!activeSrc) {
      setLoaded(false);
    } else {
      setErrMsg('');
    }
  }, [activeSrc]);

  const handleToggleStream = () => {
    if (streaming) {
      if (imgRef.current) imgRef.current.src = '';
      setStreaming(false);
      setSnapTick(Date.now());
    } else {
      setErrMsg('');
      setLoaded(false);
      setStreaming(true);
      setStreamKey((k) => k + 1);
    }
  };

  const handleSnapshotRefresh = () => {
    setErrMsg('');
    setLoaded(false);
    if (streaming) {
      if (imgRef.current) imgRef.current.src = '';
      setStreaming(false);
    }
    setSnapTick(Date.now());
  };

  const handleRetry = () => {
    setErrMsg('');
    setLoaded(false);
    setStreaming(true);
    setStreamKey((k) => k + 1);
  };

  const toggleFullscreen = () => {
    const el = frameRef.current;
    if (!el) return;
    if (document.fullscreenElement) {
      document.exitFullscreen?.().catch(() => {});
      setFullscreen(false);
    } else if (el.requestFullscreen) {
      el.requestFullscreen().then(() => setFullscreen(true)).catch(() => {});
    }
  };

  useEffect(() => {
    const onFs = () => setFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener('fullscreenchange', onFs);
    return () => document.removeEventListener('fullscreenchange', onFs);
  }, []);

  if (!isLan) return null;

  return (
    <section className="dcam-card" aria-label="打印机实时摄像头画面">
      <div className="dcam-head">
        <div className="dcam-title">
          <Camera size={18} />
          <div>
            <h2>实时摄像头画面</h2>
            <p>
              直连 {device?.lan_ip || 'P1S'}:6000 · 共享单连接转发，暂停或离开页面自动释放摄像头名额
            </p>
          </div>
          <span className={`dcam-pill ${isOnline && streaming && !errMsg ? 'live' : ''}`}>
            <span className="dcam-dot" />
            {!isOnline ? '设备离线' : errMsg ? '连接中断' : streaming ? '实时监控中' : '已暂停（静态抓拍）'}
          </span>
        </div>

        <div className="dcam-actions">
          <button
            type="button"
            className="button secondary"
            disabled={!isOnline}
            onClick={handleToggleStream}
          >
            {streaming ? <Pause size={15} /> : <Play size={15} />}
            {streaming ? '暂停流' : '开启实时'}
          </button>
          <button
            type="button"
            className="button secondary"
            disabled={!isOnline}
            onClick={handleSnapshotRefresh}
          >
            <RefreshCw size={15} />
            刷新单帧
          </button>
          {isOnline && (
            <a
              className="button secondary"
              href={`/api/device/lan/camera/snapshot?t=${Date.now()}`}
              download="p1s-camera-snapshot.jpg"
            >
              <Download size={15} />
              保存截图
            </a>
          )}
          <button
            type="button"
            className="button secondary"
            disabled={!isOnline || !loaded}
            onClick={toggleFullscreen}
            title="全屏查看"
          >
            <Maximize2 size={15} />
            {fullscreen ? '退出全屏' : '全屏'}
          </button>
        </div>
      </div>

      <div className="dcam-stage" ref={frameRef}>
        {!isOnline ? (
          <div className="dcam-empty">
            <VideoOff size={34} strokeWidth={1.5} />
            <strong>打印机离线，暂无摄像头画面</strong>
            <span>请确认 P1S 已开机并接入局域网（{device?.lan_ip || '未配置 IP'}）。</span>
          </div>
        ) : errMsg ? (
          <div className="dcam-empty">
            <VideoOff size={34} strokeWidth={1.5} />
            <strong>{errMsg}</strong>
            <span>P1S 摄像头仅支持 1~2 路并发，如 Bambu Studio / Handy 正在占用，可稍后重试。</span>
            <button type="button" className="button primary" onClick={handleRetry}>
              <RefreshCw size={15} /> 重新连接画面
            </button>
          </div>
        ) : (
          <>
            {!loaded && (
              <div className="dcam-loading">
                <LoaderCircle size={24} className="spin" />
                <span>正在连接 P1S 摄像头（首次出图约 1~3 秒）…</span>
              </div>
            )}
            {activeSrc && (
              <img
                ref={imgRef}
                className={`dcam-img ${loaded ? 'visible' : ''}`}
                src={activeSrc}
                alt="Bambu Lab P1S 实时摄像头画面"
                onLoad={() => {
                  setLoaded(true);
                  setErrMsg('');
                }}
                onError={() => {
                  setLoaded(false);
                  setErrMsg('无法读取打印机摄像头画面');
                }}
              />
            )}
          </>
        )}
      </div>
    </section>
  );
}
