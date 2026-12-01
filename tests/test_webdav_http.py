"""End-to-end WebDAV tests: real WsgiDAV/cheroot stack over an in-memory workspace."""
import http.client
import socket
import threading
import time
import unittest

from cheroot import wsgi

from muse_drive.server import create_app


class FakeWorkspaceClient:
    """In-memory stand-in for MuseWorkspaceClient (same method surface)."""

    def __init__(self):
        self.dirs = {""}
        self.files: dict[str, bytes] = {}
        self._cache_dir: dict = {}
        self._cache_stat: dict = {}

    # -- helpers -----------------------------------------------------------
    def normalize_path(self, rel_path: str) -> str:
        p = (rel_path or "").strip().replace("\\", "/").strip("/")
        if p in ("", ".", "workspace"):
            return ""
        if p.startswith("workspace/"):
            return p[len("workspace/"):]
        return p

    def invalidate_cache(self, rel_path: str | None = None):
        self._cache_dir.clear()
        self._cache_stat.clear()

    def _entries(self, rel: str) -> list[dict]:
        prefix = rel + "/" if rel else ""
        names = set()
        for d in self.dirs:
            if d and d.startswith(prefix) and "/" not in d[len(prefix):]:
                names.add(d[len(prefix):])
        for f in self.files:
            if f.startswith(prefix) and "/" not in f[len(prefix):]:
                names.add(f[len(prefix):])
        out = []
        for name in sorted(names):
            child = prefix + name
            if child in self.dirs:
                out.append({"name": name, "type": "directory", "kind": "dir", "size": 0})
            else:
                out.append({"name": name, "type": "file", "kind": "file", "size": len(self.files[child])})
        return out

    # -- client surface ----------------------------------------------------
    def stat(self, rel_path: str):
        rel = self.normalize_path(rel_path)
        if rel == "" or rel in self.dirs:
            return {"kind": "dir", "type": "directory", "size": 0}
        if rel in self.files:
            return {"kind": "file", "type": "file", "size": len(self.files[rel])}
        return None

    def list_dir(self, rel_path: str) -> list[dict]:
        return self._entries(self.normalize_path(rel_path))

    def read_file(self, rel_path: str, offset: int = 0, length: int | None = None) -> bytes:
        rel = self.normalize_path(rel_path)
        if rel not in self.files:
            raise FileNotFoundError(rel)
        data = self.files[rel]
        end = len(data) if length is None else offset + length
        return data[offset:end]

    def write_file(self, rel_path: str, data: bytes, overwrite: bool = True):
        rel = self.normalize_path(rel_path)
        parent = rel.rsplit("/", 1)[0] if "/" in rel else ""
        if parent:
            self.dirs.add(parent)
        if not overwrite and rel in self.files:
            raise FileExistsError(rel)
        self.files[rel] = data
        self.invalidate_cache(rel)

    def delete(self, rel_path: str, missing_ok: bool = False, recursive: bool = False):
        rel = self.normalize_path(rel_path)
        if recursive:
            prefix = rel + "/"
            for f in [f for f in self.files if f.startswith(prefix)]:
                del self.files[f]
            for d in sorted([d for d in self.dirs if d == rel or d.startswith(prefix)], reverse=True):
                self.dirs.discard(d)
            self.invalidate_cache(rel)
            return
        if rel in self.files:
            del self.files[rel]
        elif rel in self.dirs and rel != "":
            self.dirs.discard(rel)
        elif not missing_ok:
            raise FileNotFoundError(rel)
        self.invalidate_cache(rel)

    def mkdir(self, rel_path: str):
        rel = self.normalize_path(rel_path)
        self.dirs.add(rel)
        self.invalidate_cache(rel)

    def rename(self, src_path: str, dst_path: str):
        src = self.normalize_path(src_path)
        dst = self.normalize_path(dst_path)
        if src in self.files:
            self.files[dst] = self.files.pop(src)
        elif src in self.dirs:
            self.dirs.discard(src)
            self.dirs.add(dst)
            for d in list(self.dirs):
                if d.startswith(src + "/"):
                    self.dirs.add(dst + d[len(src):])
                    self.dirs.discard(d)
            for f in list(self.files):
                if f.startswith(src + "/"):
                    self.files[dst + f[len(src):]] = self.files.pop(f)
        else:
            raise FileNotFoundError(src)
        self.invalidate_cache(src)
        self.invalidate_cache(dst)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class WebDavHttpTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = FakeWorkspaceClient()
        cls.client.files["hello.txt"] = b"hi"
        cls.port = _free_port()
        app = create_app(cls.client, host="127.0.0.1", port=cls.port)
        cls.server = wsgi.Server(bind_addr=("127.0.0.1", cls.port), wsgi_app=app, numthreads=4)
        cls.thread = threading.Thread(target=cls.server.start, daemon=True)
        cls.thread.start()
        deadline = time.time() + 10
        while time.time() < deadline:
            try:
                if cls.request("OPTIONS", "/")[0] == 200:
                    return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("server did not start")

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        cls.thread.join(timeout=5)

    @classmethod
    def request(cls, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", cls.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, dict(resp.getheaders()), data
        finally:
            conn.close()

    def test_1_options_and_propfind(self):
        status, headers, _ = self.request("OPTIONS", "/")
        self.assertEqual(status, 200)
        self.assertIn("DAV", headers)

        status, _, body = self.request("PROPFIND", "/", headers={"Depth": "1"})
        self.assertEqual(status, 207)
        self.assertIn(b"hello.txt", body)

    def test_2_put_get_roundtrip(self):
        status, _, _ = self.request("PUT", "/note.txt", body=b"hello world")
        self.assertIn(status, (201, 204))
        status, _, body = self.request("GET", "/note.txt")
        self.assertEqual(status, 200)
        self.assertEqual(body, b"hello world")
        self.assertEqual(self.client.files["note.txt"], b"hello world")

    def test_3_mkcol_and_delete(self):
        status, _, _ = self.request("MKCOL", "/docs")
        self.assertEqual(status, 201)
        self.assertIn("docs", self.client.dirs)

        status, _, _ = self.request("PUT", "/docs/a.txt", body=b"a")
        self.assertIn(status, (201, 204))

        status, _, _ = self.request("DELETE", "/docs")
        self.assertEqual(status, 204)
        self.assertNotIn("docs", self.client.dirs)
        self.assertNotIn("docs/a.txt", self.client.files)

    def test_4_move_file(self):
        self.client.files["mv-src.txt"] = b"move me"
        dest = f"http://127.0.0.1:{self.port}/mv-dst.txt"
        status, _, _ = self.request("MOVE", "/mv-src.txt", headers={"Destination": dest})
        self.assertIn(status, (201, 204))
        self.assertNotIn("mv-src.txt", self.client.files)
        self.assertEqual(self.client.files["mv-dst.txt"], b"move me")

    def test_5_move_directory(self):
        self.client.dirs.add("tree")
        self.client.files["tree/inner.txt"] = b"inner"
        dest = f"http://127.0.0.1:{self.port}/tree-moved"
        status, _, _ = self.request("MOVE", "/tree", headers={"Destination": dest})
        self.assertIn(status, (201, 204))
        self.assertIn("tree-moved", self.client.dirs)
        self.assertEqual(self.client.files["tree-moved/inner.txt"], b"inner")
        self.assertNotIn("tree/inner.txt", self.client.files)

    def test_6_copy_file(self):
        self.client.files["copy-src.txt"] = b"copy me"
        dest = f"http://127.0.0.1:{self.port}/copy-dst.txt"
        status, _, _ = self.request("COPY", "/copy-src.txt", headers={"Destination": dest})
        self.assertIn(status, (201, 204))
        self.assertEqual(self.client.files["copy-src.txt"], b"copy me")
        self.assertEqual(self.client.files["copy-dst.txt"], b"copy me")

    def test_7_missing_file_is_404(self):
        status, _, _ = self.request("GET", "/definitely-not-here.bin")
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
