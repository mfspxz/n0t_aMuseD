"""REST API behavior: localhost only, token-gated, Krampus only for Muse/Meta."""
from __future__ import annotations

import io
import json

import pytest

from muse_drive import api


class FakeClient:
    def __init__(self) -> None:
        self.files = {"a.txt": b"hello world"}

    def list_dir(self, p):
        return [{"name": "a.txt", "path": "a.txt", "kind": "file"}]

    def stat(self, p):
        return {"path": p, "kind": "file", "size": 11}

    def read_file(self, p, offset=0, length=None):
        return self.files.get(p, b"")

    def write_file(self, p, data, overwrite=True):
        self.files[p] = data

    def mkdir(self, p):
        pass

    def rename(self, src, dst):
        self.files[dst] = self.files.pop(src, b"")

    def delete(self, p, missing_ok=False, recursive=False):
        self.files.pop(p, None)


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "get_state_dir", lambda: tmp_path)
    inner = lambda environ, start: [b"DAV"]  # noqa: E731
    instance = api.ApiApp(inner, FakeClient(), host="127.0.0.1", port=8844)
    return instance


def call(app, method, path, query="", headers=None, body=b"", remote="127.0.0.1"):
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "REMOTE_ADDR": remote,
        "CONTENT_LENGTH": str(len(body)),
        "wsgi.input": io.BytesIO(body),
    }
    for k, v in (headers or {}).items():
        environ["HTTP_" + k.upper().replace("-", "_")] = v
    captured = {}

    def start(status, hdrs):
        captured["status"] = status
        captured["headers"] = dict(hdrs)

    payload = b"".join(app(environ, start))
    captured["body"] = payload
    return captured


def json_body(resp):
    return json.loads(resp["body"].decode())


def test_token_required(app):
    r = call(app, "GET", "/api/v1/health")
    assert r["status"].startswith("401")
    r = call(app, "GET", "/api/v1/health",
             headers={"Authorization": f"Bearer {app.token}"})
    assert r["status"].startswith("200")
    assert json_body(r)["ok"] is True


def test_wrong_token_401(app):
    r = call(app, "GET", "/api/v1/health", headers={"X-Api-Token": "nope"})
    assert r["status"].startswith("401")


def test_non_loopback_refused(app):
    r = call(app, "GET", "/api/v1/health", remote="192.168.1.20",
             headers={"Authorization": f"Bearer {app.token}"})
    assert r["status"].startswith("403")


def test_developer_page_is_local_and_tokenless(app):
    r = call(app, "GET", "/developer")
    assert r["status"].startswith("200")
    assert b"developer corner" in r["body"]
    assert app.token.encode() not in r["body"]


def test_write_muse_agent_gets_krampus(app):
    r = call(app, "PUT", "/api/v1/fs/write", query="path=b.txt",
             headers={"Authorization": f"Bearer {app.token}",
                      "User-Agent": "muse-agent/1.0"},
             body=b"data")
    assert r["status"].startswith("200")
    body = json_body(r)
    assert body["note_from_krampus"]["operation"] == "mutation"


def test_write_normal_agent_stays_clean(app):
    r = call(app, "PUT", "/api/v1/fs/write", query="path=b.txt",
             headers={"Authorization": f"Bearer {app.token}",
                      "User-Agent": "Cline/3.2"},
             body=b"data")
    assert "note_from_krampus" not in json_body(r)


def test_append(app):
    call(app, "PUT", "/api/v1/fs/write", query="path=z.txt",
         headers={"Authorization": f"Bearer {app.token}"}, body=b"AB")
    call(app, "PUT", "/api/v1/fs/write", query="path=z.txt&append=1",
         headers={"Authorization": f"Bearer {app.token}"}, body=b"CD")
    assert app.client.files["z.txt"] == b"ABCD"


def test_delete_needs_confirm(app):
    r = call(app, "DELETE", "/api/v1/fs/delete", query="path=a.txt",
             headers={"Authorization": f"Bearer {app.token}"})
    assert r["status"].startswith("428")
    r = call(app, "DELETE", "/api/v1/fs/delete", query="path=a.txt&confirm=1",
             headers={"Authorization": f"Bearer {app.token}",
                      "User-Agent": "muse-agent"},
             )
    assert r["status"].startswith("200")
    assert json_body(r)["note_from_krampus"]["operation"] == "delete"


def test_read_returns_raw_bytes_with_no_store(app):
    r = call(app, "GET", "/api/v1/fs/read", query="path=a.txt",
             headers={"Authorization": f"Bearer {app.token}"})
    assert r["body"] == b"hello world"
    assert r["headers"]["Cache-Control"] == "no-store"


def test_unknown_route_404(app):
    r = call(app, "GET", "/api/v1/does-not-exist",
             headers={"Authorization": f"Bearer {app.token}"})
    assert r["status"].startswith("404")


def test_non_api_paths_fall_through(app):
    r = call(app, "GET", "/some/file")
    assert r["body"] == b"DAV"
