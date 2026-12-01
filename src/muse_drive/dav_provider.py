"""WsgiDAV Provider implementation mapping WebDAV methods to Muse workspace."""
import io
import time
from datetime import datetime
from typing import Any

from wsgidav.dav_provider import DAVCollection, DAVNonCollection, DAVProvider

from .client import MuseWorkspaceClient


def _iso_to_timestamp(iso_str: str | None) -> float:
    if not iso_str:
        return time.time()
    try:
        cleaned = iso_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        return dt.timestamp()
    except Exception:
        return time.time()


def _clean_dav_path(path: str) -> str:
    """Normalize WebDAV path by stripping DavWWWRoot prefix used by Windows."""
    p = path.strip("/")
    if p.lower() == "davwwwroot":
        return ""
    if p.lower().startswith("davwwwroot/"):
        return p[len("davwwwroot/"):].strip("/")
    return p


def _is_dir_entry(entry: dict) -> bool:
    return entry.get("kind") in ("dir", "directory") or entry.get("type") in ("dir", "directory")


def _delete_tree(client: MuseWorkspaceClient, rel_path: str):
    """Delete a workspace path (the daemon handles recursion natively)."""
    if not rel_path:
        return
    client.delete(rel_path, missing_ok=True, recursive=True)


class _RangeReader(io.RawIOBase):
    """File-like view of a gateway file that fetches only what is read.

    rclone (and any ranged GET) asks for slices of large archives; reading the
    whole file up front per request meant minutes of silence, ~1 MB/s bursts,
    and hundreds of MB of RAM per concurrent transfer.
    """

    def __init__(self, client: MuseWorkspaceClient, rel_path: str, size: int):
        super().__init__()
        self._client = client
        self._rel_path = rel_path
        self._size = max(size, 0)
        self._pos = 0

    def readable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return True

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        if whence == io.SEEK_SET:
            pos = offset
        elif whence == io.SEEK_CUR:
            pos = self._pos + offset
        elif whence == io.SEEK_END:
            pos = self._size + offset
        else:
            raise ValueError(f"invalid whence {whence}")
        self._pos = max(0, pos)
        return self._pos

    def tell(self) -> int:
        return self._pos

    def read(self, n: int = -1) -> bytes:
        if self._pos >= self._size:
            return b""
        want = self._size - self._pos if n is None or n < 0 else min(n, self._size - self._pos)
        if want <= 0:
            return b""
        data = self._client.read_file(self._rel_path, offset=self._pos, length=want)
        self._pos += len(data)
        return data


class MuseFileResource(DAVNonCollection):
    """Represents a regular file stored in Muse workspace."""

    def __init__(self, path: str, environ: dict, provider: "MuseDAVProvider", stat_data: dict | None = None):
        super().__init__(path, environ)
        self.provider = provider
        self.client: MuseWorkspaceClient = provider.client
        self.rel_path = _clean_dav_path(path)
        self._stat = stat_data or self.client.stat(self.rel_path)

    def get_content_length(self) -> int:
        if self._stat:
            return self._stat.get("size", 0)
        return 0

    def get_content_type(self) -> str:
        name = self.name.lower()
        if name.endswith(".png"):
            return "image/png"
        if name.endswith(".jpg") or name.endswith(".jpeg"):
            return "image/jpeg"
        if name.endswith(".json"):
            return "application/json"
        if name.endswith(".md"):
            return "text/markdown"
        if name.endswith(".txt"):
            return "text/plain"
        return "application/octet-stream"

    def get_creation_date(self) -> float:
        return self.get_last_modified()

    def get_last_modified(self) -> float:
        if self._stat:
            m = self._stat.get("modifiedAt") or self._stat.get("modified_ms")
            if isinstance(m, (int, float)):
                return m / 1000.0
            if isinstance(m, str):
                return _iso_to_timestamp(m)
        return self.provider.start_time

    def support_etag(self) -> bool:
        return True

    def get_etag(self) -> str:
        last_m = self.get_last_modified()
        size = self.get_content_length()
        return f"{int(last_m)}-{size}"

    def support_ranges(self) -> bool:
        return True

    def get_content(self) -> io.IOBase:
        size = self.get_content_length()
        if size > 0:
            return _RangeReader(self.client, self.rel_path, size)
        return io.BytesIO(self.client.read_file(self.rel_path))

    def begin_write(self, content_type: str | None = None) -> io.BytesIO:
        class _UploadBuffer(io.BytesIO):
            def __init__(self, res: "MuseFileResource"):
                super().__init__()
                self.res = res

            def close(self):
                val = self.getvalue()
                super().close()
                self.res.client.write_file(self.res.rel_path, val, overwrite=True)

        return _UploadBuffer(self)

    def delete(self):
        self.client.delete(self.rel_path, missing_ok=True)

    def handle_move(self, dest_path):
        try:
            self.client.rename(self.rel_path, _clean_dav_path(dest_path))
            return True
        except Exception:
            return False

    def copy_move_single(self, dest_path, *, is_move):
        # WsgiDAV calls this for COPY (and for the copy half of a non-native
        # MOVE); native renames are handled in handle_move().
        dest_rel = _clean_dav_path(dest_path)
        data = self.client.read_file(self.rel_path)
        self.client.write_file(dest_rel, data, overwrite=True)


class MuseDirectoryResource(DAVCollection):
    """Represents a directory in Muse workspace."""

    def __init__(self, path: str, environ: dict, provider: "MuseDAVProvider", stat_data: dict | None = None):
        super().__init__(path, environ)
        self.provider = provider
        self.client: MuseWorkspaceClient = provider.client
        self.rel_path = _clean_dav_path(path)
        # Listings already carry per-entry metadata; hold it so PROPFIND does
        # not fire one gateway stat per child directory (O(N) round-trips).
        self._stat = stat_data
        self._stat_fetched = stat_data is not None

    def get_creation_date(self) -> float:
        return self.get_last_modified()

    def get_last_modified(self) -> float:
        if self._stat is None and not self._stat_fetched:
            self._stat_fetched = True
            try:
                self._stat = self.client.stat(self.rel_path) if self.rel_path else None
            except Exception:
                self._stat = None
        if self._stat:
            m = self._stat.get("modifiedAt") or self._stat.get("modified_ms")
            if isinstance(m, (int, float)):
                return m / 1000.0
            if isinstance(m, str):
                return _iso_to_timestamp(m)
        return self.provider.start_time

    def get_member_names(self) -> list[str]:
        entries = self.client.list_dir(self.rel_path)
        return [e.get("name", "") for e in entries if e.get("name")]

    def get_member_list(self) -> list[DAVCollection | DAVNonCollection]:
        entries = self.client.list_dir(self.rel_path)
        members = []
        for e in entries:
            name = e.get("name", "")
            if not name:
                continue
            child_path = f"{self.path.rstrip('/')}/{name}"
            if _is_dir_entry(e):
                members.append(MuseDirectoryResource(child_path, self.environ, self.provider, stat_data=e))
            else:
                members.append(MuseFileResource(child_path, self.environ, self.provider, stat_data=e))
        return members

    def get_member(self, name: str) -> DAVCollection | DAVNonCollection | None:
        child_path = f"{self.path.rstrip('/')}/{name}"
        return self.provider.get_resource_inst(child_path, self.environ)

    def create_empty_resource(self, name: str) -> MuseFileResource:
        child_path = f"{self.path.rstrip('/')}/{name}"
        res = MuseFileResource(child_path, self.environ, self.provider)
        self.client.write_file(res.rel_path, b"", overwrite=True)
        return res

    def create_collection(self, name: str):
        child_path = f"{self.path.rstrip('/')}/{name}"
        child_rel = _clean_dav_path(child_path)
        self.client.mkdir(child_rel)
        return MuseDirectoryResource(child_path, self.environ, self.provider)

    def delete(self):
        _delete_tree(self.client, self.rel_path)

    def handle_move(self, dest_path):
        try:
            self.client.rename(self.rel_path, _clean_dav_path(dest_path))
            return True
        except Exception:
            return False

    def copy_move_single(self, dest_path, *, is_move):
        # Create the destination collection only; WsgiDAV copies members
        # afterwards, and a native MOVE is handled in handle_move().
        dest_rel = _clean_dav_path(dest_path)
        if not self.client.stat(dest_rel):
            self.client.mkdir(dest_rel)


class MuseDAVProvider(DAVProvider):
    """Custom WsgiDAV Provider mapping WebDAV URIs to Muse workspace."""

    def __init__(self, client: MuseWorkspaceClient):
        super().__init__()
        self.client = client
        self.start_time = time.time()

    def get_resource_inst(self, path: str, environ: dict) -> DAVCollection | DAVNonCollection | None:
        clean_path = _clean_dav_path(path)

        if not clean_path:
            return MuseDirectoryResource(path, environ, self)

        try:
            stat_data = self.client.stat(clean_path)
        except ValueError:
            return None  # path traversal attempt: pretend it doesn't exist
        if stat_data:
            if stat_data.get("kind") in ("dir", "directory") or stat_data.get("type") in ("dir", "directory"):
                return MuseDirectoryResource(path, environ, self)
            return MuseFileResource(path, environ, self, stat_data=stat_data)

        # Fallback check through parent directory listing
        parent_rel = "/".join(clean_path.split("/")[:-1])
        base_name = clean_path.split("/")[-1]
        try:
            parent_entries = self.client.list_dir(parent_rel)
            for e in parent_entries:
                if e.get("name") == base_name:
                    if e.get("type") in ("dir", "directory") or e.get("kind") in ("dir", "directory"):
                        return MuseDirectoryResource(path, environ, self)
                    return MuseFileResource(path, environ, self, stat_data=e)
        except Exception:
            pass

        return None
