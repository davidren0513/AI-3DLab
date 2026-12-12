"""Read-only Bambu Lab P-series/A-series direct LAN camera adapter (TLS port 6000).

Maintains at most ONE shared TLS connection to the printer's camera port while
one or more browsers are actively viewing, and closes it promptly when the last
viewer disconnects so Bambu Studio / Bambu Handy never lose camera access.
"""
from __future__ import annotations

import socket
import ssl
import struct
import threading
import time
from typing import Iterator

from . import core, lan_printer

CAMERA_PORT = 6000
MAX_FRAME_BYTES = 4 * 1024 * 1024
IDLE_RELEASE_SECONDS = 3.0


def _camera_credentials() -> tuple[str, str]:
    cfg = lan_printer._read_raw_config()
    if not cfg.get("enabled") or not cfg.get("ip"):
        raise core.WorkflowError("请先在「设备 → 局域网直连配置」中配置打印机 IP")
    access = (cfg.get("access_code") or "").strip()
    if not access:
        raise core.WorkflowError("请先填写打印机 8 位局域网访问码（Access Code）")
    return str(cfg["ip"]).strip(), access


def build_auth_packet(access_code: str, username: str = "bblp") -> bytes:
    """Build Bambu Lab 80-byte binary camera authentication header."""
    user_bytes = username.encode("ascii", errors="ignore")[:32].ljust(32, b"\x00")
    code_bytes = access_code.strip().encode("ascii", errors="ignore")[:32].ljust(32, b"\x00")
    return struct.pack("<IIII", 0x40, 0x3000, 0, 0) + user_bytes + code_bytes


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise EOFError("Camera connection closed by printer")
        buf.extend(chunk)
    return bytes(buf)


def _open_camera_socket(ip: str, access_code: str, timeout: float = 6.0) -> ssl.SSLSocket:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    raw = socket.create_connection((ip, CAMERA_PORT), timeout=timeout)
    sock = ctx.wrap_socket(raw, server_hostname=ip)
    sock.settimeout(timeout)
    sock.sendall(build_auth_packet(access_code))
    return sock


def _read_next_jpeg(sock: socket.socket) -> bytes:
    """Read one validated JPEG frame from an authenticated Bambu P1S/P1P/A1 camera socket."""
    for _ in range(8):
        hdr = _recv_exact(sock, 16)
        payload_size, _itype, _r1, _r2 = struct.unpack("<IIII", hdr)
        if payload_size == 0 or payload_size > MAX_FRAME_BYTES:
            raise ValueError(f"Unexpected camera frame size: {payload_size}")
        frame = _recv_exact(sock, payload_size)
        if len(frame) >= 4 and frame[:2] == b"\xff\xd8" and frame[-2:] == b"\xff\xd9":
            return frame
    raise ValueError("No valid JPEG frame received from printer camera")


class _SharedCameraHub:
    """Reference-counted single-socket JPEG broadcaster for P1S port 6000."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._viewers = 0
        self._worker: threading.Thread | None = None
        self._frame: bytes | None = None
        self._frame_seq = 0
        self._frame_at = 0.0
        self._last_error: str | None = None
        self._active_key: tuple[str, str] | None = None

    def latest_fresh_frame(self, max_age: float = 2.5) -> bytes | None:
        with self._lock:
            if self._frame and (time.monotonic() - self._frame_at) <= max_age:
                return self._frame
            return None

    def _ensure_worker(self, key: tuple[str, str]) -> None:
        if self._worker is None or not self._worker.is_alive() or self._active_key != key:
            self._active_key = key
            self._worker = threading.Thread(target=self._run_loop, args=(key,), daemon=True, name="printlab-p1s-cam")
            self._worker.start()

    def _run_loop(self, key: tuple[str, str]) -> None:
        ip, access_code = key
        idle_since: float | None = None
        sock: ssl.SSLSocket | None = None
        try:
            while True:
                with self._lock:
                    if self._active_key != key:
                        return
                    if self._viewers <= 0:
                        if idle_since is None:
                            idle_since = time.monotonic()
                        elif time.monotonic() - idle_since >= IDLE_RELEASE_SECONDS:
                            return
                    else:
                        idle_since = None

                if sock is None:
                    try:
                        sock = _open_camera_socket(ip, access_code, timeout=6.0)
                        sock.settimeout(5.0)
                        with self._lock:
                            self._last_error = None
                    except Exception as exc:
                        with self._lock:
                            self._last_error = f"连接打印机摄像头失败：{exc}"
                            self._cond.notify_all()
                        time.sleep(1.5)
                        continue

                try:
                    jpg = _read_next_jpeg(sock)
                except socket.timeout:
                    continue
                except Exception as exc:
                    try:
                        sock.close()
                    except OSError:
                        pass
                    sock = None
                    with self._lock:
                        self._last_error = f"摄像头画面中断：{exc}"
                        self._cond.notify_all()
                    time.sleep(0.8)
                    continue

                with self._lock:
                    self._frame = jpg
                    self._frame_seq += 1
                    self._frame_at = time.monotonic()
                    self._last_error = None
                    self._cond.notify_all()
        finally:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass

    def subscribe(self) -> Iterator[bytes]:
        key = _camera_credentials()
        with self._lock:
            self._viewers += 1
            self._ensure_worker(key)
            last_seq = 0
            # Emit an already-cached fresh frame immediately so UI shows instantaneously
            if self._frame and (time.monotonic() - self._frame_at) <= 5.0:
                initial = self._frame
                last_seq = self._frame_seq
            else:
                initial = None

        try:
            if initial is not None:
                yield initial
            while True:
                with self._lock:
                    if self._frame_seq == last_seq:
                        self._cond.wait(timeout=3.0)
                    if self._frame_seq != last_seq and self._frame is not None:
                        last_seq = self._frame_seq
                        frame = self._frame
                    else:
                        frame = None
                if frame is not None:
                    yield frame
        finally:
            with self._lock:
                self._viewers = max(0, self._viewers - 1)


_hub = _SharedCameraHub()


def capture_snapshot(timeout: float = 8.0) -> bytes:
    """Capture a single fresh JPEG frame from the LAN P1S camera."""
    cached = _hub.latest_fresh_frame(max_age=2.0)
    if cached is not None:
        return cached
    ip, access_code = _camera_credentials()
    sock = None
    try:
        sock = _open_camera_socket(ip, access_code, timeout=timeout)
        return _read_next_jpeg(sock)
    except core.WorkflowError:
        raise
    except Exception as exc:
        raise core.WorkflowError(f"抓取摄像头画面失败（{ip}:{CAMERA_PORT}）：{exc}") from exc
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass


def iter_mjpeg_chunks() -> Iterator[bytes]:
    """Yield multipart/x-mixed-replace MJPEG frames from the shared camera hub."""
    for jpg in _hub.subscribe():
        yield (
            b"--frame\r\n"
            b"Content-Type: image/jpeg\r\n"
            + f"Content-Length: {len(jpg)}\r\n\r\n".encode("ascii")
            + jpg
            + b"\r\n"
        )
