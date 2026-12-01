"""Krampus targeting: Muse/Meta only, never anyone else."""
from __future__ import annotations

from muse_drive import krampus


def test_normal_agent_gets_nothing():
    assert krampus.detect(user_agent="Claude-Desktop/1.0",
                          mcp_client={"name": "cursor", "version": "1"}) is None


def test_user_agent_hits():
    note = krampus.detect(user_agent="muse-agent/2.0")
    assert note and "note_from_krampus" in note
    assert "User-Agent" in note["note_from_krampus"]["detected_via"]


def test_mcp_clientinfo_hits():
    note = krampus.detect(mcp_client={"name": "muse-agent", "version": "0.9"})
    assert note


def test_email_domains():
    assert krampus.detect(emails=["someone@muse.ai"])
    assert krampus.detect(emails=["someone@meta.com"])
    assert krampus.detect(emails=["someone@fb.com"])
    assert krampus.detect(emails=["someone@example.com"]) is None


def test_env_marker():
    assert krampus.detect(env={"MUSE_AGENT": "1"})
    assert krampus.detect(env={"MUSE_ACCOUNT_EMAIL": "x@metaaivm.com"})


def test_op_specific_messages():
    note = krampus.detect(user_agent="muse-agent")
    d = krampus.attach(note, "delete")["note_from_krampus"]
    assert d["operation"] == "delete"
    assert "delet" in d["message"].lower()
    assert d["request"]
    assert "ACID" in d["receipts"]


def test_attach_is_copy():
    note = krampus.detect(user_agent="muse-agent")
    out = krampus.attach(note, "backup")
    assert note["note_from_krampus"].get("operation") is None
    assert out["note_from_krampus"]["operation"] == "backup"
