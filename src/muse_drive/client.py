"""High-level client for Muse workspace file operations."""
import base64
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .gateway import GatewayClient, load_cookies, AuthError, GatewayError

# The daemon serves fs.read responses in ~2 MiB windows; asking for more
# just gets clamped, so this is one round-trip per 2 MiB with no downside.
READ_CHUNK_SIZE = 2 * 1024 * 1024
# fs.write request bodies travel inside a single Noise frame (64 KiB limit),
# and base64 inflates by 4/3: 44 KiB of raw data lands just under the cap.
WRITE_CHUNK_SIZE = 44 * 1024


def get_default_cookies_path() -> Path:
    """Return the expected cookies.txt path for the current OS."""
    env_path = os.environ.get("MUSE_COOKIES_PATH")
    if env_path:
        return Path(env_path)
    if sys.platform.startswith("win"):
        win_profile = os.environ.get("USERPROFILE")
        if win_profile:
            return Path(win_profile) / ".config" / "muse-cli" / "cookies.txt"
    return Path.home() / ".config" / "muse-cli" / "cookies.txt"


def find_cookies_path() -> Path:
    """Locate the cookies.txt file across platforms (Windows %USERPROFILE% / Linux ~/.config)."""
    env_path = os.environ.get("MUSE_COOKIES_PATH")
    if env_path:
        p = Path(env_path)
        if p.is_file():
            return p
        raise FileNotFoundError(f"MUSE_COOKIES_PATH is set to '{p}', but this file does not exist.")

    candidates = [
        # Standard muse-cli locations
        Path.home() / ".config" / "muse-cli" / "cookies.txt",
        Path.home() / ".config" / "muse-drive" / "cookies.txt",
        Path.home() / "cookies.txt",
    ]

    win_profile = os.environ.get("USERPROFILE")
    if win_profile:
        wp = Path(win_profile)
        candidates.insert(1, wp / ".config" / "muse-cli" / "cookies.txt")
        candidates.insert(2, wp / ".config" / "muse-drive" / "cookies.txt")
        candidates.append(wp / "cookies.txt")

    for c in candidates:
        if c.is_file():
            return c

    expected_p = get_default_cookies_path()
    raise FileNotFoundError(
        f"cookies.txt not found at: {expected_p}\n"
        "Checked candidate paths:\n" + "\n".join(f"  - {p}" for p in dict.fromkeys(candidates)) + "\n"
        "Please copy your valid cookies.txt to one of the above locations "
        "(or set custom path via MUSE_COOKIES_PATH)."
    )


def _harden_private_file(path: Path) -> None:
    """Repair an existing cookie jar back to owner-only (POSIX; no-op on Windows)."""
    if os.name != "posix":
        return
    try:
        if path.stat().st_mode & 0o077:
            os.chmod(path, 0o600)
    except OSError:
        pass


class MuseWorkspaceClient:
    """Thread-safe client for interacting with Muse cloud workspace."""

    def __init__(self, cookies_path: Path | None = None):
        self.cookies_path = cookies_path or find_cookies_path()
        _harden_private_file(self.cookies_path)
        self._lock = threading.RLock()
        self._client: GatewayClient | None = None
        self._cache_dir: dict[str, tuple[float, list[dict]]] = {}
        self._cache_stat: dict[str, tuple[float, dict | None]] = {}
        self.cache_ttl = 3.0  # 3-second cache to optimize frequent Windows Explorer requests

    def _get_client(self) -> GatewayClient:
        with self._lock:
            if self._client is None:
                cookies = load_cookies(str(self.cookies_path))
                self._client = GatewayClient(cookies=cookies)
            return self._client

    def _reset_client(self):
        with self._lock:
            if self._client:
                try:
                    self._client.close()
                except Exception:
                    pass
                self._client = None

    def call_with_retry(self, method: str, body: dict[str, Any], retries: int = 1) -> dict[str, Any]:
        """Call gateway API with automatic reconnection on transport failures."""
        with self._lock:
            for attempt in range(retries + 1):
                client = self._get_client()
                try:
                    res = client.call_json(method, body=body)
                    return res
                except (GatewayError, AuthError):
                    # API/auth errors are answers, not broken connections:
                    # reconnecting would only make them slower.
                    raise
                except Exception:
                    self._reset_client()
                    if attempt == retries:
                        raise

    def ping(self) -> bool:
        """Test authentication and connection to the Muse gateway. Raises on failure."""
        self.call_with_retry("fs.stat", {"path": "workspace"}, retries=0)
        return True

    def normalize_path(self, rel_path: str) -> str:
        """Resolve a relative path inside workspace; refuse escapes and NULs."""
        p = (rel_path or "").strip().replace("\\", "/")
        if "\x00" in p:
            raise ValueError("path contains a NUL byte")
        parts = []
        for seg in p.split("/"):
            if seg in ("", "."):
                continue
            if seg == "..":
                raise ValueError(f"path escapes the workspace: {rel_path!r}")
            parts.append(seg)
        if not parts:
            return "workspace"
        if parts[0] == "workspace":
            return "/".join(parts)
        return "workspace/" + "/".join(parts)

    def invalidate_cache(self, rel_path: str | None = None):
        if rel_path is None:
            self._cache_dir.clear()
            self._cache_stat.clear()
        else:
            p = self.normalize_path(rel_path)
            self._cache_dir.pop(p, None)
            self._cache_stat.pop(p, None)
            parent = "/".join(p.split("/")[:-1])
            self._cache_dir.pop(parent, None)

    def list_dir(self, rel_path: str) -> list[dict]:
        """List entries in a workspace folder. Returns list of entry dicts."""
        norm_path = self.normalize_path(rel_path)
        now = time.time()
        cached = self._cache_dir.get(norm_path)
        if cached and (now - cached[0] < self.cache_ttl):
            return cached[1]

        res = self.call_with_retry("fs.list", {"path": norm_path})
        entries = res.get("entries", [])
        # TTL cache, never evicted proactively (mutations pop the affected
        # parent). A full backup walk of a large workspace therefore pins every
        # listing in memory until the process exits — fine for the CLI, worth
        # revisiting for the long-lived daemon.
        self._cache_dir[norm_path] = (now, entries)

        # Pre-populate stat cache for child entries to eliminate subsequent round-trips
        for e in entries:
            name = e.get("name")
            if name:
                child_norm = f"{norm_path}/{name}"
                self._cache_stat[child_norm] = (now, e)

        return entries

    def stat(self, rel_path: str) -> dict | None:
        """Get stat info for a file or directory, or None if not found."""
        norm_path = self.normalize_path(rel_path)
        now = time.time()
        cached = self._cache_stat.get(norm_path)
        if cached and (now - cached[0] < self.cache_ttl):
            return cached[1]

        try:
            res = self.call_with_retry("fs.stat", {"path": norm_path})
        except GatewayError as exc:
            if exc.status == 404:
                self._cache_stat[norm_path] = (now, None)
                return None
            # Transient gateway failures must not masquerade as "not found":
            # clients like rclone then drop the file instead of retrying.
            raise
        r = res.get("result", res) if isinstance(res, dict) else res
        self._cache_stat[norm_path] = (now, r)
        return r

    def read_file(self, rel_path: str, offset: int = 0, length: int | None = None) -> bytes:
        """Read binary data from a workspace file."""
        norm_path = self.normalize_path(rel_path)
        stat_res = self.stat(rel_path)
        total_size = stat_res.get("size", 0) if stat_res else 0

        target_len = (total_size - offset) if length is None else length
        if target_len <= 0 and total_size > 0:
            return b""

        chunks = []
        cur_offset = offset
        remaining = target_len

        while remaining > 0 or (target_len <= 0 and cur_offset == 0):
            fetch_len = min(READ_CHUNK_SIZE, remaining) if remaining > 0 else READ_CHUNK_SIZE
            body = {"path": norm_path, "offset": cur_offset, "len": fetch_len}
            read_res = self.call_with_retry("fs.read", body)
            res_data = read_res.get("result", read_res) if isinstance(read_res, dict) else {}
            b64_part = res_data.get("data_base64")
            if not b64_part:
                break
            part_bytes = base64.b64decode(b64_part)
            chunks.append(part_bytes)
            cur_offset += len(part_bytes)
            if remaining > 0:
                remaining -= len(part_bytes)
            if res_data.get("eof") or len(part_bytes) < fetch_len:
                break

        return b"".join(chunks)

    def write_file(self, rel_path: str, data: bytes, overwrite: bool = True,
                   append: bool = False):
        """Write binary data to a workspace file using chunked upload.

        append=True appends every chunk via the gateway's native append flag,
        so concurrent appenders never read-modify-write the whole file.
        """
        norm_path = self.normalize_path(rel_path)
        offset = 0
        is_first = True
        total = len(data)

        while True:
            chunk = data[offset : offset + WRITE_CHUNK_SIZE]
            if not chunk and not is_first:
                break

            b64_data = base64.b64encode(chunk).decode("ascii")
            if append:
                overwrite_flag, append_flag = False, True
            else:
                overwrite_flag, append_flag = (overwrite if is_first else False), not is_first
            body = {
                "path": norm_path,
                "data_base64": b64_data,
                "overwrite": overwrite_flag,
                "append": append_flag,
                "create_parent": True,
            }
            res = self.call_with_retry("fs.write", body)
            if isinstance(res, dict):
                if res.get("ok") is False:
                    raise RuntimeError(f"failed to write {norm_path}: {res.get('error', 'write error')}")
                written = res.get("bytes_written")
                if isinstance(written, int) and written != len(chunk):
                    raise RuntimeError(
                        f"short write for {norm_path}: sent {len(chunk)} bytes, daemon acked {written}"
                    )

            offset += len(chunk)
            is_first = False
            if offset >= total:
                break

        self.invalidate_cache(rel_path)

    def delete(self, rel_path: str, missing_ok: bool = False, recursive: bool = False):
        """Delete a file or directory in the workspace (live schema: {path, recursive})."""
        norm_path = self.normalize_path(rel_path)
        try:
            self.call_with_retry("fs.delete", {"path": norm_path, "recursive": recursive})
        except GatewayError:
            if missing_ok:
                return
            raise
        finally:
            self.invalidate_cache(rel_path)

    def mkdir(self, rel_path: str):
        """Create a directory in the workspace (live schema: {path, recursive})."""
        norm_path = self.normalize_path(rel_path)
        self.call_with_retry("fs.mkdir", {"path": norm_path, "recursive": True})
        self.invalidate_cache(rel_path)

    def rename(self, src_path: str, dst_path: str):
        """Rename or move a file/directory (live schema: {source, destination, create_parent})."""
        src = self.normalize_path(src_path)
        dst = self.normalize_path(dst_path)
        self.call_with_retry(
            "fs.rename",
            {"source": src, "destination": dst, "create_parent": True},
        )
        self.invalidate_cache(src_path)
        self.invalidate_cache(dst_path)
