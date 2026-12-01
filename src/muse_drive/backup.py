"""Backup engine: gateway reads straight into rclone's native uploader.

No WebDAV hop and no local staging. Each file is read from the Muse gateway
in ~2 MiB windows and piped into ``rclone rcat``, so Google Drive's own
chunking, retries and parallelism do the upload work.

Default semantics are additive (a "copy"): files already present at the
destination with the same size are skipped, nothing is ever deleted. With
``sync=True``, destination-only files are deleted afterwards, matching
rclone sync.

Latency reality check: the gateway serializes every request over a single
WebSocket, so reads are the slow half of any backup (~9 MB/s measured). The
worker threads below overlap Drive upload with the *next* gateway read —
they cannot make the gateway itself faster. That's also why the initial
walk (one round trip per folder) is the slowest part of a cold run.
"""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .client import MuseWorkspaceClient

# The gateway clamps fs.read responses at ~2 MiB (2,097,153 B) no matter what
# len you ask for, so 2 MiB windows are the fewest round trips possible.
READ_WINDOW = 2 * 1024 * 1024


def _proc_tools():
    # Imported lazily: cli.py imports backup, so a top-level import would cycle.
    from .cli import _popen, _run

    return _popen, _run


def probe_remote(rclone: str, dest: str, run=None) -> tuple[bool, list[str]]:
    """Check that the destination remote answers; returns (ok, last stderr lines)."""
    if run is None:
        _, run = _proc_tools()
    remote_root = dest.split(":", 1)[0] + ":"
    # Probe the remote root, not the target folder: this exercises auth without
    # creating anything, and a typo'd folder can't mask a broken remote.
    p = run([rclone, "lsd", remote_root], capture_output=True, text=True)
    if p.returncode == 0:
        return True, []
    lines = (p.stderr or p.stdout or "").strip().splitlines()
    return False, lines[-6:]


def walk_workspace(client: MuseWorkspaceClient, src: str = "",
                   progress=None) -> tuple[list[tuple[str, int]], list[str]]:
    """Return (files, dirs) below src, paths relative to src.

    One list_dir round trip per folder, all serialized on the gateway socket;
    on a cold cache this is minutes for ~1k folders. Do not parallelize — the
    client funnels every request through one connection anyway.

    ``progress(dirs_seen, files_seen, bytes_seen)`` fires after every folder so
    the caller can journal the walk while it happens; a killed backup must
    not take its own evidence down with it.
    """
    src = src.strip("/")
    files: list[tuple[str, int]] = []
    dirs: list[str] = []
    seen = {"dirs": 0, "files": 0, "bytes": 0}

    def rec(rel: str, prefix: str):
        # rel is the path the gateway knows (carries src); prefix is the path
        # relative to src that goes into the summary and the destination.
        entries = client.list_dir(rel)
        seen["dirs"] += 1
        for e in entries:
            name = e.get("name") or ""
            if not name:
                continue
            child_rel = f"{prefix}/{name}" if prefix else name
            kind = e.get("kind") or e.get("type") or ""
            if kind in ("dir", "directory"):
                dirs.append(child_rel)
            else:
                size = int(e.get("size") or 0)
                files.append((child_rel, size))
                seen["files"] += 1
                seen["bytes"] += size
        if progress:
            progress(seen["dirs"], seen["files"], seen["bytes"])
        for e in entries:
            name = e.get("name") or ""
            kind = e.get("kind") or e.get("type") or ""
            if name and kind in ("dir", "directory"):
                child_rel = f"{prefix}/{name}" if prefix else name
                rec(f"{rel}/{name}" if rel else name, child_rel)

    rec(src, "")
    return files, dirs


def _list_destination(rclone: str, dest: str, run) -> dict[str, int]:
    """Every file already at the destination, keyed by path relative to it."""
    # Size-only skip: gateway mtimes drift between sessions, so comparing them
    # would re-upload half the workspace every run. Same size = assumed same.
    # --no-mimetype/--no-modtime keep Drive's JSON listing small and fast.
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
        # stderr stays piped so rclone's shared-client_id NOTICE and progress
        # spam never reach the user's console; we only surface it on failure.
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
        # The gateway can come up short mid-file; rcat would happily finalize a
        # truncated object, so this check is the only thing standing between a
        # flaky WAN minute and a silently corrupted backup.
        raise RuntimeError(f"short read: sent {sent} of {size} bytes")


def run_backup(client: MuseWorkspaceClient, rclone: str, dest: str, *,
               src: str = "", sync: bool = False, dry_run: bool = False,
               transfers: int = 4, progress=None, walk_progress=None,
               popen=None, run=None) -> dict:
    """Copy (or sync) the workspace into an rclone destination."""
    if not dest or ":" not in dest:
        return {"ok": False, "error": "dest must look like gdrive:folder"}
    if popen is None or run is None:
        default_popen, default_run = _proc_tools()
        popen = popen or default_popen
        run = run or default_run

    t_start = time.perf_counter()
    ok, detail = probe_remote(rclone, dest, run=run)
    if not ok:
        return {"ok": False, "error": "destination is not usable", "detail": detail}
    t_probe = time.perf_counter()

    src_rel = (src or "").strip().strip("/")
    files, dirs = walk_workspace(client, src_rel, progress=walk_progress)
    t_walk = time.perf_counter()
    present = _list_destination(rclone, dest, run)
    t_dest = time.perf_counter()

    todo = [(rel, size) for rel, size in files if present.get(rel) != size]
    have = {rel for rel, _ in files}
    extras = [p for p in present if p not in have]
    # rclone creates parents implicitly for uploaded files; only folders that
    # contain nothing at all need an explicit mkdir or they vanish from the copy.
    file_dirs = set()
    for rel, _ in files:
        parts = rel.split("/")
        for i in range(1, len(parts)):
            file_dirs.add("/".join(parts[:i]))
    empty_dirs = [d for d in dirs if d not in file_dirs]

    base = dest.rstrip("/")
    failures: list[dict] = []
    done = 0
    uploaded_bytes = 0
    lock = threading.Lock()

    def work(item):
        nonlocal done, uploaded_bytes
        rel, size = item
        read_rel = f"{src_rel}/{rel}" if src_rel else rel
        try:
            _upload_file(client, popen, rclone, read_rel, size, f"{base}/{rel}")
            with lock:
                uploaded_bytes += size
        except Exception as exc:
            # One bad file must not abort the run; failures are reported in the
            # summary and the next additive run retries them for free.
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
    t_upload = time.perf_counter()

    if not dry_run:
        for d in empty_dirs:
            run([rclone, "mkdir", f"{base}/{d}"], capture_output=True)
        if sync and extras:
            # Drive's server-side delete matches fastest via --files-from-raw;
            # hand rclone the exact list instead of making it re-list the tree.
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
    t_end = time.perf_counter()

    return {
        "ok": not failures,
        "dest": dest,
        "src": src_rel or "workspace",
        "dry_run": dry_run,
        "sync": sync,
        "files": len(files),
        "dirs": len(dirs),
        "uploaded": 0 if dry_run else len(todo) - len(failures),
        "uploaded_bytes": 0 if dry_run else uploaded_bytes,
        "skipped": len(files) - len(todo),
        "bytes": sum(size for _, size in todo),
        "empty_dirs": len(empty_dirs),
        "deleted": len(extras) if sync else 0,
        "failed_count": len(failures),
        "failed": failures[:50],
        # Phase timings for the benchmark log; wall-clock is what matters,
        # upload_s includes both gateway reads and rclone's upload time.
        "timings": {
            "probe_s": round(t_probe - t_start, 3),
            "walk_s": round(t_walk - t_probe, 3),
            "dest_list_s": round(t_dest - t_walk, 3),
            "upload_s": round(t_upload - t_dest, 3),
            "finish_s": round(t_end - t_upload, 3),
            "total_s": round(t_end - t_start, 3),
        },
    }
