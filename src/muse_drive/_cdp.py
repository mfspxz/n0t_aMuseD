"""Minimal DevTools-protocol client (stdlib only).

Chromium 127+ encrypts cookies with an app-bound key that cannot be decrypted
offline, and recent Chromium keeps an exclusive lock on the cookie database
while it runs.  Both problems disappear through the browser's own DevTools
endpoint: ``Storage.getCookies`` returns plaintext values.

We never attach to the user's running browser.  Instead the importer launches
Chromium against an aliased copy of the profile path (directory junction or
symlink), with ``--remote-debugging-port``, reads the cookies, and quits.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import socket
import struct
import subprocess
import time


class CDPError(RuntimeError):
    pass


class WebSocket:
    """Just enough RFC 6455 for CDP: text frames, fragmentation, ping."""

    def __init__(self, host: str, port: int, path: str, timeout: float = 10.0) -> None:
        self._sock = socket.create_connection((host, port), timeout=timeout)
        self._sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self._sock.sendall(req.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self._sock.recv(4096)
            if not chunk:
                raise CDPError("websocket handshake closed early")
            head += chunk
        status = head.split(b"\r\n", 1)[0]
        if b" 101 " not in status:
            raise CDPError(f"websocket handshake failed: {status!r}")
        expect = base64.b64encode(hashlib.sha1(
            (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode()).digest()).decode()
        if expect.lower().encode() not in head.lower():
            raise CDPError("websocket accept-key mismatch")
        self._buf = head.split(b"\r\n\r\n", 1)[1]

    def _read_exact(self, n: int) -> bytes:
        while len(self._buf) < n:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise CDPError("websocket closed")
            self._buf += chunk
        out, self._buf = self._buf[:n], self._buf[n:]
        return out

    def send_text(self, text: str) -> None:
        payload = text.encode()
        mask = os.urandom(4)
        n = len(payload)
        header = bytearray([0x81])
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", n)
        header += mask
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        self._sock.sendall(bytes(header) + body)

    def recv_text(self, timeout: float | None = None) -> str:
        if timeout is not None:
            self._sock.settimeout(timeout)
        parts: list[bytes] = []
        while True:
            b1, b2 = self._read_exact(2)
            fin, opcode = b1 & 0x80, b1 & 0x0F
            masked, length = b2 & 0x80, b2 & 0x7F
            if length == 126:
                (length,) = struct.unpack(">H", self._read_exact(2))
            elif length == 127:
                (length,) = struct.unpack(">Q", self._read_exact(8))
            mask_key = self._read_exact(4) if masked else b""
            data = self._read_exact(length)
            if masked:
                data = bytes(b ^ mask_key[i % 4] for i, b in enumerate(data))
            if opcode == 0x8:
                raise CDPError("websocket close frame")
            if opcode == 0x9:  # ping -> pong
                self._sock.sendall(bytes([0x8A, 0x80 | len(data)]) + b"\0\0\0\0" + data)
                continue
            if opcode in (0x0, 0x1):
                parts.append(data)
                if fin:
                    return b"".join(parts).decode("utf-8", "replace")

    def close(self) -> None:
        try:
            self._sock.close()
        except OSError:
            pass


def _http_json(host: str, port: int, path: str, timeout: float = 5.0):
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", path, headers={"Host": f"{host}:{port}"})
        resp = conn.getresponse()
        if resp.status != 200:
            raise CDPError(f"HTTP {resp.status} for {path}")
        return json.loads(resp.read().decode("utf-8", "replace"))
    finally:
        conn.close()


def find_debug_port(user_data_dir: str, timeout: float = 20.0) -> int:
    """Wait for Chromium's DevToolsActivePort file inside user_data_dir."""
    path = os.path.join(user_data_dir, "DevToolsActivePort")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with open(path, "r", encoding="ascii", errors="replace") as fh:
                first = fh.readline().strip()
            if first.isdigit():
                return int(first)
        except OSError:
            pass
        time.sleep(0.25)
    raise CDPError("browser did not expose a DevTools port")


def browser_ws_url(port: int) -> str:
    info = _http_json("127.0.0.1", port, "/json/version")
    url = info.get("webSocketDebuggerUrl")
    if not url:
        raise CDPError("no webSocketDebuggerUrl in /json/version")
    return url


def _ws_parts(url: str) -> tuple[str, int, str]:
    rest = url.split("://", 1)[1]
    hostport, _, path = rest.partition("/")
    host, _, port_s = hostport.partition(":")
    path = "/" + path
    if path.endswith("/"):  # keep the exact path, CDP is picky about trailing /
        path = path[:-1]
    return host or "127.0.0.1", int(port_s or 80), path


class CDPSession:
    def __init__(self, ws_url: str, timeout: float = 10.0) -> None:
        host, port, path = _ws_parts(ws_url)
        self.ws = WebSocket(host, port, path, timeout=timeout)
        self._id = 0

    def call(self, method: str, params: dict | None = None, timeout: float = 20.0):
        self._id += 1
        msg_id = self._id
        self.ws.send_text(json.dumps({"id": msg_id, "method": method,
                                      "params": params or {}}))
        deadline = time.monotonic() + timeout
        while True:
            remaining = max(0.1, deadline - time.monotonic())
            raw = self.ws.recv_text(timeout=remaining)
            msg = json.loads(raw)
            if msg.get("id") == msg_id:
                if "error" in msg:
                    raise CDPError(f"{method}: {msg['error'].get('message')}")
                return msg.get("result", {})

    def close(self) -> None:
        self.ws.close()


def get_all_cookies(port: int) -> list[dict]:
    url = browser_ws_url(port)
    session = CDPSession(url)
    try:
        try:
            result = session.call("Storage.getCookies")
        except CDPError:
            result = session.call("Network.getAllCookies")
        return result.get("cookies", [])
    finally:
        session.close()


def _kill(proc: subprocess.Popen) -> None:
    try:
        proc.terminate()
        proc.wait(timeout=8)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def cookies_via_launch(exe: str, profile_alias: str, headless: bool = True,
                       extra_args: list[str] | None = None) -> list[dict]:
    """Launch a throwaway Chromium against an aliased profile and read cookies.

    caller is responsible for having created ``profile_alias``.
    """
    args = [exe, "--remote-debugging-port=0", f"--user-data-dir={profile_alias}",
            "--no-first-run", "--no-default-browser-check",
            "--disable-sync", "--disable-background-networking"]
    if headless:
        args.append("--headless=new")
    else:
        args += ["--window-position=-32000,-32000", "--window-size=1,1"]
    args += extra_args or []
    args.append("about:blank")
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    try:
        port = find_debug_port(profile_alias)
        return get_all_cookies(port)
    finally:
        _kill(proc)
