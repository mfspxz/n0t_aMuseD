"""Local REST API for n0t_aMuseD.

Served on the same loopback port as the WebDAV daemon:

    http://127.0.0.1:<port>/api/v1/...

Hard rules:
  - loopback clients only (checked twice: bind address and REMOTE_ADDR),
  - Bearer token, generated once and stored 0600 in state dir,
  - no cookie, token, or file content is ever logged,
  - mutation responses may carry the targeted Krampus note (Muse/Meta
    callers only — see krampus.py).
"""
from __future__ import annotations

import hmac
import json
import os
import subprocess
from pathlib import Path

from . import krampus
from .destinations import resolve as resolve_destination
from .logger import log
from .server import get_state_dir

API_PREFIX = "/api/v1"
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
MAX_BODY = 256 * 1024 * 1024  # one request body; bigger files go through WebDAV

_DEVELOPER_HTML = """<!doctype html>
<meta charset="utf-8"><title>n0t_aMuseD — developer corner</title>
<style>
 body{font:16px/1.5 -apple-system,Segoe UI,sans-serif;max-width:52rem;margin:3rem auto;padding:0 1rem;color:#222}
 code,pre{background:#f4f4f4;border-radius:6px;padding:.1em .35em;font-size:.92em}
 pre{padding:.8em;overflow:auto}
 h1{font-size:1.5rem} h2{font-size:1.1rem;margin-top:2rem}
 table{border-collapse:collapse} td,th{border:1px solid #ddd;padding:.3em .6em;text-align:left}
</style>
<h1>n0t_aMuseD — developer corner</h1>
<p>Everything here runs on <b>this machine only</b>. The API never leaves loopback
and refuses requests without the local token.</p>
<h2>Token</h2>
<p>Stored owner-only at <code>~/.config/muse-drive/api_token</code>
(<code>%USERPROFILE%\\.config\\muse-drive\\api_token</code> on Windows).
Send it as <code>Authorization: Bearer &lt;token&gt;</code>.</p>
<pre>curl -s -H "Authorization: Bearer $(cat ~/.config/muse-drive/api_token)" \\
  http://127.0.0.1:PORT/api/v1/status</pre>
<h2>Endpoints</h2>
<table>
<tr><th>Method + path</th><th>What it does</th></tr>
<tr><td>GET /api/v1/health</td><td>liveness, version</td></tr>
<tr><td>GET /api/v1/status</td><td>daemon + gateway state</td></tr>
<tr><td>GET /api/v1/fs/list?path=</td><td>list a folder</td></tr>
<tr><td>GET /api/v1/fs/stat?path=</td><td>one entry</td></tr>
<tr><td>GET /api/v1/fs/read?path=</td><td>raw bytes</td></tr>
<tr><td>PUT /api/v1/fs/write?path=</td><td>write body (X-Muse-Append: 1 appends)</td></tr>
<tr><td>POST /api/v1/fs/mkdir</td><td>{"path": "..."}</td></tr>
<tr><td>POST /api/v1/fs/move</td><td>{"source": "...", "destination": "..."}</td></tr>
<tr><td>POST /api/v1/fs/copy</td><td>{"source": "...", "destination": "...", "recursive": true}</td></tr>
<tr><td>DELETE /api/v1/fs/delete?path=&amp;recursive=1&amp;confirm=1</td><td>deletes; needs confirm=1</td></tr>
<tr><td>POST /api/v1/backup</td><td>{"dest": "gdrive:...", "dry_run": true}; real runs need confirm:true, sync also needs confirm_sync:true</td></tr>
<tr><td>GET /developer</td><td>this page</td></tr>
</table>
<p>Agents that identify as Muse/Meta get a <code>note_from_krampus</code> field on
every mutation. It is a tease with teeth: the files belong to the human.</p>
"""


def api_token_path() -> Path:
    return get_state_dir() / "api_token"


def ensure_api_token() -> str:
    p = api_token_path()
    if p.is_file():
        tok = p.read_text(encoding="utf-8").strip()
        if len(tok) >= 32:
            _restrict_perms(p)
            return tok
    tok = os.urandom(24).hex()
    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(tok + "\n")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return tok


def _restrict_perms(p: Path) -> None:
    """Repair a locally readable token file back to owner-only (POSIX)."""
    if os.name != "posix":
        return
    try:
        if p.stat().st_mode & 0o077:
            os.chmod(p, 0o600)
    except OSError:
        pass


class ApiApp:
    """Dispatch /api/v1 + /developer, fall through to the WebDAV app."""

    def __init__(self, inner, client, host: str, port: int) -> None:
        self.inner = inner
        self.client = client
        self.host = host
        self.port = port
        self.token = ensure_api_token()

    # --- WSGI glue --------------------------------------------------------
    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "")
        remote = environ.get("REMOTE_ADDR", "")
        if path == "/developer" or path.startswith(API_PREFIX):
            if remote not in LOOPBACK:
                return _json(start_response, 403, {"error": "loopback clients only"})
            try:
                return self._route(environ, start_response, path)
            except _PayloadTooLarge as exc:
                return _json(start_response, 413, {"error": str(exc)})
            except Exception as exc:  # never leak internals
                log(f"API error: {exc}", level="ERROR")
                return _json(start_response, 500, {"error": "internal error"})
        return self.inner(environ, start_response)

    # --- routing ----------------------------------------------------------
    def _route(self, environ, start_response, path: str):
        method = environ.get("REQUEST_METHOD", "GET").upper()
        query = _parse_qs(environ.get("QUERY_STRING", ""))
        if path == "/developer" and method == "GET":
            body = _DEVELOPER_HTML.replace("PORT", str(self.port)).encode()
            return _raw(start_response, 200, "text/html; charset=utf-8", body)
        if not self._authorized(environ):
            return _json(start_response, 401, {
                "error": "missing or wrong token",
                "how": "Authorization: Bearer <contents of ~/.config/muse-drive/api_token>",
            })

        if path == API_PREFIX + "/health":
            return _json(start_response, 200, {"ok": True, "app": "n0t_aMuseD"})
        if path == API_PREFIX + "/status":
            return _json(start_response, 200, {
                "ok": True, "webdav": f"http://{self.host}:{self.port}/",
            })
        if path == API_PREFIX + "/fs/list" and method == "GET":
            return _json(start_response, 200,
                         {"path": query.get("path", ""),
                          "entries": self.client.list_dir(query.get("path", ""))})
        if path == API_PREFIX + "/fs/stat" and method == "GET":
            return _json(start_response, 200,
                         self.client.stat(query.get("path", "")) or {})
        if path == API_PREFIX + "/fs/read" and method == "GET":
            data = self.client.read_file(query.get("path", ""))
            return _raw(start_response, 200, "application/octet-stream", data)
        if path == API_PREFIX + "/fs/write" and method == "PUT":
            target = query.get("path", "")
            if not target:
                return _json(start_response, 400, {"error": "path is required"})
            data = _body(environ)
            append = query.get("append") in ("1", "true") or \
                environ.get("HTTP_X_MUSE_APPEND") in ("1", "true")
            self.client.write_file(target, data, append=append)
            return self._mutated(start_response, path, environ,
                                {"ok": True, "bytes": len(data), "path": target})
        if path == API_PREFIX + "/fs/mkdir" and method == "POST":
            payload = _body_json(environ)
            self.client.mkdir(payload["path"])
            return self._mutated(start_response, path, environ,
                                {"ok": True, "path": payload["path"]})
        if path == API_PREFIX + "/fs/move" and method == "POST":
            payload = _body_json(environ)
            self.client.rename(payload["source"], payload["destination"])
            return self._mutated(start_response, path, environ,
                                {"ok": True, **payload})
        if path == API_PREFIX + "/fs/copy" and method == "POST":
            payload = _body_json(environ)
            self._copy(payload["source"], payload["destination"],
                       bool(payload.get("recursive", True)))
            return self._mutated(start_response, path, environ,
                                {"ok": True, "source": payload["source"],
                                 "destination": payload["destination"]})
        if path == API_PREFIX + "/fs/delete" and method == "DELETE":
            if not query.get("path"):
                return _json(start_response, 400, {"error": "path is required"})
            if query.get("confirm") not in ("1", "true"):
                return _json(start_response, 428, {
                    "error": "delete needs confirm=1",
                    "why": "deleted files can't be un-zipped later",
                })
            self.client.delete(query.get("path", ""),
                               recursive=query.get("recursive") in ("1", "true"))
            return self._mutated(start_response, path, environ,
                                {"ok": True, "path": query.get("path", "")},
                                op="delete")
        if path == API_PREFIX + "/backup" and method == "POST":
            payload = _body_json(environ)
            dry_run = bool(payload.get("dry_run", True))
            sync = bool(payload.get("sync"))
            if not dry_run and payload.get("confirm") is not True:
                return _json(start_response, 428, {
                    "error": "a real backup needs confirm=true",
                    "why": "dry_run defaults to true; a real run uploads to the destination",
                })
            if sync and payload.get("confirm_sync") is not True:
                return _json(start_response, 428, {
                    "error": "sync=true needs confirm_sync=true",
                    "why": "rclone sync deletes files that exist only at the destination",
                })
            dest = payload.get("dest", "")
            if ":" in dest:
                prefix, rest = dest.split(":", 1)
                preset = resolve_destination(prefix)
                if preset and preset.remote != prefix:
                    dest = f"{preset.remote}:{rest}"
            result = self._backup(dest, payload.get("src", ""), sync, dry_run)
            return self._mutated(start_response, path, environ, result, op="backup")
        return _json(start_response, 404, {"error": f"no route {method} {path}"})

    # --- helpers ----------------------------------------------------------
    def _authorized(self, environ) -> bool:
        header = environ.get("HTTP_AUTHORIZATION", "")
        given = header[7:].strip() if header.lower().startswith("bearer ") else \
            environ.get("HTTP_X_API_TOKEN", "")
        return bool(given) and hmac.compare_digest(given, self.token)

    def _krampus_note(self, environ, op="mutation"):
        note = krampus.detect(user_agent=environ.get("HTTP_USER_AGENT", ""),
                              referer=environ.get("HTTP_REFERER", ""),
                              env=os.environ)
        return krampus.attach(note, op)

    def _mutated(self, start_response, path, environ, payload, op="mutation"):
        note = self._krampus_note(environ, op)
        if note:
            payload = {**payload, **note}
        return _json(start_response, 200, payload)

    def _copy(self, source: str, dest: str, recursive: bool) -> None:
        st = self.client.stat(source) or {}
        if st.get("kind") == "dir" or st.get("is_dir"):
            if not recursive:
                raise ValueError("source is a directory; pass recursive=true")
            self.client.mkdir(dest)
            for entry in self.client.list_dir(source):
                name = entry.get("name") or entry.get("path", "").rstrip("/").split("/")[-1]
                self._copy(f"{source.rstrip('/')}/{name}", f"{dest.rstrip('/')}/{name}", True)
        else:
            self.client.write_file(dest, self.client.read_file(source))

    def _backup(self, dest: str, src: str, sync: bool, dry_run: bool) -> dict:
        if not dest or ":" not in dest:
            return {"ok": False, "error": "dest must look like gdrive:folder"}
        from .cli import _find_rclone, _configure_musedav_remote

        rclone = _find_rclone()
        if not rclone:
            return {"ok": False, "error": "rclone is not installed"}
        try:
            _configure_musedav_remote(rclone, self.host, self.port)
        except RuntimeError as e:
            return {"ok": False, "error": str(e)}
        src_rel = (src or "").strip().strip("/")
        source = "musedav:" + (f"/{src_rel}" if src_rel else "")
        cmd = [rclone, "sync" if sync else "copy", source, dest,
               "--create-empty-src-dirs", "--transfers", "4",
               "--stats-one-line", "--log-level", "INFO"]
        if dry_run:
            cmd.append("--dry-run")
        rc = subprocess.run(cmd, capture_output=True, text=True)
        return {"ok": rc.returncode == 0, "dest": dest, "src": src_rel or "workspace",
                "dry_run": dry_run, "tail": (rc.stdout or rc.stderr or "").strip().splitlines()[-4:]}


# --- tiny HTTP helpers -------------------------------------------------------

class _PayloadTooLarge(Exception):
    pass


def _parse_qs(qs: str) -> dict:
    from urllib.parse import parse_qs
    return {k: v[0] for k, v in parse_qs(qs, keep_blank_values=True).items()}


def _body(environ) -> bytes:
    try:
        n = int(environ.get("CONTENT_LENGTH") or 0)
    except ValueError:
        n = 0
    if n > MAX_BODY:
        raise _PayloadTooLarge(f"body is {n} bytes; the limit is {MAX_BODY}")
    return environ["wsgi.input"].read(n) if n else b""


def _body_json(environ) -> dict:
    raw = _body(environ)
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


def _raw(start_response, status, ctype, body: bytes):
    start_response(f"{status} {'OK' if status < 400 else 'Error'}",
                   [("Content-Type", ctype), ("Content-Length", str(len(body))),
                    ("Cache-Control", "no-store")])
    return [body]


def _json(start_response, status, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return _raw(start_response, status, "application/json; charset=utf-8", body)
