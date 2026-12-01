"""Backup engine: gateway reads straight into rclone's native uploader.

No WebDAV hop and no local staging. Each file is read from the Muse gateway
in ~2 MiB windows and piped into ``rclone rcat``, so Google Drive's own
chunking, retries and parallelism do the upload work.

Default semantics are additive (a "copy"): files already present at the
destination with the same size are skipped, nothing is ever deleted. With
``sync=True``, destination-only files are deleted afterwards, matching
rclone sync.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

from .client import MuseWorkspaceClient

READ_WINDOW = 2 * 1024 * 1024


def _proc_tools():
    from .cli import _popen, _run

    return _popen, _run


def probe_remote(rclone: str, dest: str, run=None) -> tuple[bool, list[str]]:
    """Check that the destination remote answers; returns (ok, last stderr lines)."""
    if run is None:
        _, run = _proc_tools()
    remote_root = dest.split(":", 1)[0] + ":"
    p = run([rclone, "lsd", remote_root], capture_output=True, text=True)
    if p.returncode == 0:
        return True, []
    lines = (p.stderr or p.stdout or "").strip().splitlines()
    return False, lines[-6:]


def walk_workspace(client: MuseWorkspaceClient, src: str = "") -> tuple[list[tuple[str, int]], list[str]]:
    """Return (files, dirs) below src, paths relative to src."""
    src = src.strip("/")
    files: list[tuple[str, int]] = []
    dirs: list[str] = []

    def rec(rel: str, prefix: str):
        for e in client.list_dir(rel):
            name = e.get("name") or ""
            if not name:
                continue
            child_rel = f"{prefix}/{name}" if prefix else name
            kind = e.get("kind") or e.get("type") or ""
            if kind in ("dir", "directory"):
                dirs.append(child_rel)
                rec(f"{rel}/{name}" if rel else name, child_rel)
            else:
                files.append((child_rel, int(e.get("size") or 0)))

    rec(src, "")
    return files, dirs


def _list_destination(rclone: str, dest: str, run) -> dict[str, int]:
    """Every file already at the destination, keyed by path relative to it."""
    p = run([rclone, "lsjson", "--fast-list", "-R", "--no-mimetype",
             "--no-modtime", dest], capture_output=True, text=True)
    if p.returncode != 0:
        return {}
    try:
        rows = json.loads(p.stdout or "[]")
    except ValueError:
        return {}
    out: dict[str, int] = {}
    for e in rows:
        if not isinstance(e, dict) or e.get("IsDir"):
            continue
        out[str(e.get("Path", "")).lstrip("/")] = int(e.get("Size") or 0)
    return out


def _upload_file(client: MuseWorkspaceClient, popen, rclone: str,
                 rel: str, size: int, destpath: str) -> None:
    proc = popen(
        [rclone, "rcat", destpath, "--drive-chunk-size", "32M", "--log-level", "ERROR"],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    sent = 0
    try:
        offset = 0
        while offset < size:
            chunk = client.read_file(rel, offset, min(READ_WINDOW, size - offset))
            if not chunk:
                break
            proc.stdin.write(chunk)
            offset += len(chunk)
            sent = offset
        proc.stdin.close()
        err = proc.stderr.read() if proc.stderr else b""
        rc = proc.wait()
    except BaseException:
        try:
            proc.kill()
        except Exception:
            pass
        raise
    if rc != 0:
        tail = err.decode("utf-8", "replace").strip().splitlines()[-3:]
        raise RuntimeError("; ".join(tail) or f"rclone exited with code {rc}")
    if sent != size:
        raise RuntimeError(f"short read: sent {sent} of {size} bytes")


def run_backup(client: MuseWorkspaceClient, rclone: str, dest: str, *,
               src: str = "", sync: bool = False, dry_run: bool = False,
               transfers: int = 4, progress=None, popen=None, run=None) -> dict:
    """Copy (or sync) the workspace into an rclone destination."""
    if not dest or ":" not in dest:
        return {"ok": False, "error": "dest must look like gdrive:folder"}
    if popen is None or run is None:
        default_popen, default_run = _proc_tools()
        popen = popen or default_popen
        run = run or default_run

    ok, detail = probe_remote(rclone, dest, run=run)
    if not ok:
        return {"ok": False, "error": "destination is not usable", "detail": detail}

    src_rel = (src or "").strip().strip("/")
    files, dirs = walk_workspace(client, src_rel)
    present = _list_destination(rclone, dest, run)

    todo = [(rel, size) for rel, size in files if present.get(rel) != size]
    have = {rel for rel, _ in files}
    extras = [p for p in present if p not in have]
    file_dirs = set()
    for rel, _ in files:
        parts = rel.split("/")
        for i in range(1, len(parts)):
            file_dirs.add("/".join(parts[:i]))
    empty_dirs = [d for d in dirs if d not in file_dirs]

    base = dest.rstrip("/")
    failures: list[dict] = []
    done = 0
    lock = threading.Lock()

    def work(item):
        nonlocal done
        rel, size = item
        read_rel = f"{src_rel}/{rel}" if src_rel else rel
        try:
            _upload_file(client, popen, rclone, read_rel, size, f"{base}/{rel}")
        except Exception as exc:
            with lock:
                failures.append({"path": rel, "error": str(exc)[:300]})
        with lock:
            done += 1
            current = done
        if progress:
            progress(rel, current, len(todo))

    if not dry_run and todo:
        workers = max(1, min(transfers, len(todo)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(work, todo))

    if not dry_run:
        for d in empty_dirs:
            run([rclone, "mkdir", f"{base}/{d}"], capture_output=True)
        if sync and extras:
            fd, listing = tempfile.mkstemp(prefix="n0t_aMuseD-sync-", suffix=".txt")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    fh.write("\n".join(extras) + "\n")
                run([rclone, "delete", base, "--files-from-raw", listing,
                     "--rmdirs", "--log-level", "ERROR"], capture_output=True)
            finally:
                try:
                    os.unlink(listing)
                except OSError:
                    pass

    return {
        "ok": not failures,
        "dest": dest,
        "src": src_rel or "workspace",
        "dry_run": dry_run,
        "sync": sync,
        "files": len(files),
        "uploaded": 0 if dry_run else len(todo) - len(failures),
        "skipped": len(files) - len(todo),
        "bytes": sum(size for _, size in todo),
        "empty_dirs": len(empty_dirs),
        "deleted": len(extras) if sync else 0,
        "failed_count": len(failures),
        "failed": failures[:50],
    }
