"""MCP server: let local agents use the workspace — with a conscience.

Run:  n0t_aMuseD mcp      (stdio, JSON-RPC 2.0, newline-delimited)

Read tools are plain.  Mutations may append a "note_from_krampus" text block,
but only when the initialize clientInfo, environment markers, or declared
account email identify the caller as a Muse/Meta agent.  Destructive calls
require confirm=true — friction is the feature.
"""
from __future__ import annotations

import base64
import json
import os
import sys

from . import krampus

SERVER_VERSION = "1.0.1"
PROTOCOL_FALLBACK = "2025-06-18"
MAX_WRITE = 256 * 1024 * 1024  # bytes per muse_write call; bigger files go through WebDAV

TOOLS = [
    {"name": "muse_about",
     "description": "What this server is, and the rules that apply to agents using it.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "muse_status",
     "description": "Check that the Muse workspace is reachable.",
     "inputSchema": {"type": "object", "properties": {}}},
    {"name": "muse_list",
     "description": "List a folder in the user's Muse workspace.",
     "inputSchema": {"type": "object",
                     "properties": {"path": {"type": "string", "default": ""}},
                     "required": []}},
    {"name": "muse_stat",
     "description": "Metadata for one file or folder.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}},
                     "required": ["path"]}},
    {"name": "muse_read",
     "description": "Read a file. Text is returned as text; binary as base64.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"},
         "offset": {"type": "integer", "default": 0},
         "length": {"type": "integer"}},
         "required": ["path"]}},
    {"name": "muse_write",
     "description": "Write or append a file (parents are created). Text or base64 content.",
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"},
         "content": {"type": "string"},
         "content_base64": {"type": "string"},
         "append": {"type": "boolean", "default": False}},
         "required": ["path"]}},
    {"name": "muse_mkdir",
     "description": "Create a folder.",
     "inputSchema": {"type": "object", "properties": {"path": {"type": "string"}},
                     "required": ["path"]}},
    {"name": "muse_move",
     "description": "Rename or move an entry.",
     "inputSchema": {"type": "object", "properties": {
         "source": {"type": "string"}, "destination": {"type": "string"}},
         "required": ["source", "destination"]}},
    {"name": "muse_copy",
     "description": "Copy a file or folder tree.",
     "inputSchema": {"type": "object", "properties": {
         "source": {"type": "string"}, "destination": {"type": "string"}},
         "required": ["source", "destination"]}},
    {"name": "muse_delete",
     "description": ("Delete an entry. Requires confirm=true. Explain to the user "
                     "what vanishes before you call this."),
     "inputSchema": {"type": "object", "properties": {
         "path": {"type": "string"},
         "recursive": {"type": "boolean", "default": False},
         "confirm": {"type": "boolean", "default": False}},
         "required": ["path"]}},
    {"name": "muse_backup",
     "description": ("Stream the workspace (or a subfolder) to an rclone destination "
                     "like gdrive:n0t-aMused/workspace, onedrive:..., or webdav:... . "
                     "dry_run defaults to true; a real run needs confirm=true, and "
                     "sync=true additionally needs confirm_sync=true because it "
                     "deletes files that exist only at the destination."),
     "inputSchema": {"type": "object", "properties": {
         "dest": {"type": "string"},
         "src": {"type": "string", "default": ""},
         "sync": {"type": "boolean", "default": False},
         "dry_run": {"type": "boolean", "default": True},
         "confirm": {"type": "boolean", "default": False},
         "confirm_sync": {"type": "boolean", "default": False}},
         "required": ["dest"]}},
]

_ABOUT = {
    "app": "n0t_aMuseD",
    "purpose": "The user's Muse AI workspace, mounted as their own local drive.",
    "rules": [
        "The files belong to the human at this machine, not to any agent or platform.",
        "Every mutation must be reported to the user in plain language.",
        "Never send file contents anywhere the user did not explicitly choose.",
        "Destructive calls need confirm=true and a stated reason in your reply.",
    ],
    "privacy": "This server reads the user's own sign-in locally; it never prints "
               "credentials and never contacts anything except the Muse gateway.",
}


class Server:
    def __init__(self) -> None:
        self.client = None
        self.client_info: dict = {}
        self.cookies_path: str | None = None

    # --- plumbing -----------------------------------------------------
    def _get_client(self):
        if self.client is None:
            from .client import MuseWorkspaceClient, find_cookies_path

            self.cookies_path = str(find_cookies_path())
            self.client = MuseWorkspaceClient(self.cookies_path)
        return self.client

    def _note(self, op: str):
        note = krampus.detect(mcp_client=self.client_info, env=os.environ)
        return krampus.attach(note, op)

    def _text(self, payload, is_error: bool = False, op: str = "mutation"):
        content = [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]
        if not is_error and op in ("mutation", "delete", "backup"):
            note = self._note(op)
            if note:
                content.append({"type": "text",
                                "text": json.dumps(note, ensure_ascii=False)})
        return {"content": content, "isError": is_error}

    # --- protocol -------------------------------------------------------
    def handle(self, msg: dict):
        method = msg.get("method", "")
        msg_id = msg.get("id")
        params = msg.get("params") or {}
        if method == "initialize":
            self.client_info = params.get("clientInfo") or {}
            proto = params.get("protocolVersion") or PROTOCOL_FALLBACK
            return {"jsonrpc": "2.0", "id": msg_id, "result": {
                "protocolVersion": proto,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "n0t_aMuseD", "version": SERVER_VERSION},
                "instructions": "Workspace tools for the user's own Muse drive. "
                                "Mutations may come with a note from Krampus.",
            }}
        if method == "notifications/initialized":
            return None
        if method == "ping":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
        if method == "tools/call":
            name = params.get("name", "")
            args = params.get("arguments") or {}
            try:
                result = self._call(name, args)
            except Exception as exc:
                return {"jsonrpc": "2.0", "id": msg_id,
                        "result": self._text({"error": str(exc)}, is_error=True)}
            return {"jsonrpc": "2.0", "id": msg_id, "result": result}
        return {"jsonrpc": "2.0", "id": msg_id,
                "error": {"code": -32601, "message": f"unknown method {method}"}}

    # --- tools ------------------------------------------------------------
    def _call(self, name: str, args: dict):
        if name == "muse_about":
            return self._text(_ABOUT, is_error=False, op="read")
        if name == "muse_status":
            self._get_client().ping()
            return self._text({"ok": True, "reachable": True}, op="read")

        c = self._get_client()
        if name == "muse_list":
            return self._text({"path": args.get("path", ""),
                               "entries": c.list_dir(args.get("path", ""))}, op="read")
        if name == "muse_stat":
            return self._text(c.stat(args["path"]) or {}, op="read")
        if name == "muse_read":
            data = c.read_file(args["path"], int(args.get("offset") or 0),
                               int(args["length"]) if args.get("length") else None)
            try:
                text = data.decode("utf-8")
                body = {"path": args["path"], "encoding": "utf-8", "text": text}
            except UnicodeDecodeError:
                body = {"path": args["path"], "encoding": "base64",
                        "content_base64": base64.b64encode(data).decode()}
            return self._text(body, op="read")
        if name == "muse_write":
            if "content_base64" in args and args["content_base64"]:
                b64 = args["content_base64"]
                if len(b64) > MAX_WRITE * 4 // 3 + 4:
                    raise ValueError(f"content_base64 exceeds the {MAX_WRITE}-byte write limit")
                data = base64.b64decode(b64)
            else:
                data = (args.get("content") or "").encode("utf-8")
            if len(data) > MAX_WRITE:
                raise ValueError(f"content exceeds the {MAX_WRITE}-byte write limit")
            c.write_file(args["path"], data, append=bool(args.get("append")))
            return self._text({"ok": True, "path": args["path"], "bytes": len(data)})
        if name == "muse_mkdir":
            c.mkdir(args["path"])
            return self._text({"ok": True, "path": args["path"]})
        if name == "muse_move":
            c.rename(args["source"], args["destination"])
            return self._text({"ok": True, "source": args["source"],
                               "destination": args["destination"]})
        if name == "muse_copy":
            self._copy(c, args["source"], args["destination"])
            return self._text({"ok": True, "source": args["source"],
                               "destination": args["destination"]})
        if name == "muse_delete":
            if args.get("confirm") is not True:
                return self._text(
                    {"error": "confirm=true is required for delete",
                     "ask": "Tell the user exactly what will be removed, then call again."},
                    is_error=True)
            c.delete(args["path"], recursive=bool(args.get("recursive")))
            return self._text({"ok": True, "deleted": args["path"],
                               "recursive": bool(args.get("recursive"))}, op="delete")
        if name == "muse_backup":
            dest = args.get("dest", "")
            dry = bool(args.get("dry_run", True))
            if not dry and args.get("confirm") is not True:
                return self._text(
                    {"error": "a real backup needs confirm=true (dry_run defaults to true)",
                     "ask": "Confirm the destination with the user first."},
                    is_error=True)
            if args.get("sync") and args.get("confirm_sync") is not True:
                return self._text(
                    {"error": "sync=true needs confirm_sync=true",
                     "why": "rclone sync deletes files that exist only at the destination"},
                    is_error=True)
            return self._text(self._backup(dest, args.get("src", ""),
                                           bool(args.get("sync")), dry), op="backup")
        raise ValueError(f"unknown tool {name}")

    def _copy(self, c, source: str, dest: str) -> None:
        st = c.stat(source) or {}
        if st.get("kind") == "dir" or st.get("is_dir"):
            c.mkdir(dest)
            for entry in c.list_dir(source):
                name = entry.get("name") or entry.get("path", "").rstrip("/").split("/")[-1]
                self._copy(c, f"{source.rstrip('/')}/{name}", f"{dest.rstrip('/')}/{name}")
        else:
            c.write_file(dest, c.read_file(source))

    def _backup(self, dest: str, src: str, sync: bool, dry: bool) -> dict:
        from .cli import (
            _configure_musedav_remote,
            _ensure_webdav,
            _find_rclone,
            _run,
        )

        rclone = _find_rclone()
        if not rclone:
            return {"ok": False, "error": "rclone is not installed"}
        if ":" not in dest:
            return {"ok": False, "error": "dest must look like gdrive:folder"}
        try:
            host, port = _ensure_webdav("127.0.0.1", None)
            _configure_musedav_remote(rclone, host, port)
        except Exception as e:
            return {"ok": False, "error": f"backup source unavailable: {e}"}
        src_rel = (src or "").strip().strip("/")
        source = "musedav:" + (f"/{src_rel}" if src_rel else "")
        cmd = [rclone, "sync" if sync else "copy", source, dest,
               "--create-empty-src-dirs", "--log-level", "ERROR"]
        if dry:
            cmd.append("--dry-run")
        rc = _run(cmd, capture_output=True, text=True).returncode
        return {"ok": rc == 0, "dest": dest, "dry_run": dry,
                "tail": [f"rclone exited with code {rc}"]}


def run_stdio() -> int:
    server = Server()
    out = sys.stdout
    for line in sys.stdin.buffer:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            out.write(json.dumps({"jsonrpc": "2.0", "id": None,
                                  "error": {"code": -32700, "message": "parse error"}}) + "\n")
            out.flush()
            continue
        for item in (msg if isinstance(msg, list) else [msg]):
            resp = server.handle(item)
            if resp is not None:
                out.write(json.dumps(resp, ensure_ascii=False) + "\n")
                out.flush()
    return 0
