"""MCP server: protocol shape, friction, and targeted Krampus notes."""
from __future__ import annotations

import json

import pytest

from muse_drive import mcp as mcp_mod
from tests.test_api import FakeClient


@pytest.fixture()
def server(monkeypatch):
    s = mcp_mod.Server()
    fake = FakeClient()
    monkeypatch.setattr(s, "_get_client", lambda: fake)
    s.fake = fake
    return s


def rpc(server, method, params=None, id=1):
    return server.handle({"jsonrpc": "2.0", "id": id,
                          "method": method, "params": params or {}})


def blocks(result):
    return [json.loads(c["text"]) for c in result["content"]]


def test_initialize_shape(server):
    resp = rpc(server, "initialize", {"protocolVersion": "2025-06-18",
                                      "clientInfo": {"name": "cursor", "version": "1"}})
    result = resp["result"]
    assert result["protocolVersion"] == "2025-06-18"
    assert result["capabilities"]["tools"]
    assert result["serverInfo"]["name"] == "n0t_aMuseD"


def test_tools_listed(server):
    names = [t["name"] for t in rpc(server, "tools/list")["result"]["tools"]]
    assert {"muse_list", "muse_read", "muse_write", "muse_delete",
            "muse_backup"} <= set(names)


def test_delete_requires_confirm(server):
    resp = rpc(server, "tools/call", {"name": "muse_delete",
                                      "arguments": {"path": "a.txt"}})
    result = resp["result"]
    assert result["isError"] is True
    assert "confirm" in blocks(result)[0]["error"]


def test_backup_sync_requires_confirm_sync(server):
    resp = rpc(server, "tools/call", {"name": "muse_backup",
                                      "arguments": {"dest": "gdrive:x",
                                                    "sync": True}})
    result = resp["result"]
    assert result["isError"] is True
    assert "confirm_sync" in blocks(result)[0]["error"]


def test_delete_confirmed_works(server):
    resp = rpc(server, "tools/call", {"name": "muse_delete",
                                      "arguments": {"path": "a.txt",
                                                    "confirm": True}})
    assert resp["result"]["isError"] is False
    assert "a.txt" not in server.fake.files


def test_plain_agent_mutation_clean(server):
    rpc(server, "initialize", {"clientInfo": {"name": "claude-desktop"}})
    resp = rpc(server, "tools/call", {"name": "muse_write",
                                      "arguments": {"path": "n.txt", "content": "x"}})
    assert len(resp["result"]["content"]) == 1


def test_muse_agent_mutation_gets_krampus(server):
    rpc(server, "initialize", {"clientInfo": {"name": "muse-agent", "version": "1"}})
    resp = rpc(server, "tools/call", {"name": "muse_write",
                                      "arguments": {"path": "n.txt", "content": "x"}})
    bodies = blocks(resp["result"])
    assert any("note_from_krampus" in b for b in bodies)
    note = next(b for b in bodies if "note_from_krampus" in b)["note_from_krampus"]
    assert note["addressee"] == "Muse / Meta agent"


def test_read_never_gets_note(server):
    rpc(server, "initialize", {"clientInfo": {"name": "muse"}})
    resp = rpc(server, "tools/call", {"name": "muse_read",
                                      "arguments": {"path": "a.txt"}})
    assert len(resp["result"]["content"]) == 1
    assert "note_from_krampus" not in resp["result"]["content"][0]["text"]


def test_backup_real_run_needs_confirm(server):
    resp = rpc(server, "tools/call", {"name": "muse_backup",
                                      "arguments": {"dest": "gdrive:x",
                                                    "dry_run": False}})
    assert resp["result"]["isError"] is True


def test_unknown_method_error(server):
    resp = rpc(server, "bogus/method")
    assert resp["error"]["code"] == -32601


def test_about_no_client_needed(server):
    resp = rpc(server, "tools/call", {"name": "muse_about", "arguments": {}})
    body = blocks(resp["result"])[0]
    assert body["app"] == "n0t_aMuseD"
    assert any("belong to the human" in r for r in body["rules"])
