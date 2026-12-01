"""Browser cookie import: synthetic end-to-end tests, no real browser needed."""
from __future__ import annotations

import base64
import ctypes
import os
import sqlite3
import sys

import pytest

from muse_drive import _aes, browser_cookies as bc
from muse_drive.gateway.gateway import load_cookies

pytestmark = pytest.mark.skipif(sys.platform != "win32",
                                reason="synthetic Chromium profile uses DPAPI")


def _dpapi_protect(data: bytes) -> bytes:
    from ctypes import wintypes

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    bin_ = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    bout = BLOB()
    assert crypt32.CryptProtectData(ctypes.byref(bin_), None, None, None, None,
                                    0, ctypes.byref(bout))
    try:
        return ctypes.string_at(bout.pbData, bout.cbData)
    finally:
        kernel32.LocalFree(bout.pbData)


def _make_chromium(tmp_path, secret: str):
    raw_key = os.urandom(32)
    root = tmp_path / "User Data"
    prof = root / "Default"
    (prof / "Network").mkdir(parents=True)
    (root / "Local State").write_text(
        '{"os_crypt":{"encrypted_key":"'
        + base64.b64encode(b"DPAPI" + _dpapi_protect(raw_key)).decode()
        + '"}}', encoding="utf-8")
    db = sqlite3.connect(prof / "Network" / "Cookies")
    db.execute("create table cookies (host_key text, name text, value text,"
               " encrypted_value blob, path text, expires_utc integer,"
               " is_secure integer, is_httponly integer)")
    nonce = os.urandom(12)
    blob = b"v10" + nonce + _aes.gcm_encrypt(raw_key, nonce, secret.encode())
    exp_us = (11644473600 + 4102444800) * 1_000_000
    db.execute("insert into cookies values (?,?,?,?,?,?,?,?)",
               ("muse.ai", "hatch_sess", "", blob, "/", exp_us, 1, 1))
    db.execute("insert into cookies values (?,?,?,?,?,?,?,?)",
               ("example.com", "tracker", "", b"v10junk", "/", exp_us, 0, 0))
    db.commit()
    db.close()
    return bc.Profile("edge", "Microsoft Edge", "chromium", str(prof),
                      user_data_root=str(root), exe_names=["msedge.exe"])


def test_chromium_synthetic_roundtrip(tmp_path):
    prof = _make_chromium(tmp_path, "TEST-SECRET-VALUE-123")
    cookies, v20 = bc.extract_chromium(prof)
    assert v20 == []
    assert [c["name"] for c in cookies] == ["hatch_sess"]
    assert cookies[0]["value"] == "TEST-SECRET-VALUE-123"
    assert cookies[0]["secure"] and cookies[0]["httponly"]

    jar = tmp_path / "cookies.txt"
    bc.write_netscape_jar(cookies, str(jar))
    header = load_cookies(str(jar))
    assert "hatch_sess=TEST-SECRET-VALUE-123" in header
    assert "tracker" not in header
    if os.name == "posix":
        assert (os.stat(jar).st_mode & 0o777) == 0o600


def test_firefox_synthetic(tmp_path):
    prof_dir = tmp_path / "ff"
    prof_dir.mkdir()
    db = sqlite3.connect(prof_dir / "cookies.sqlite")
    db.execute("create table moz_cookies (host text, name text, value text,"
               " path text, expiry integer, isSecure integer, isHttpOnly integer)")
    db.execute("insert into moz_cookies values ('muse.ai','hatch_sess','FF-SECRET',"
               "'/',1999999999,1,1)")
    db.execute("insert into moz_cookies values ('other.io','x','y','/',0,0,0)")
    db.commit()
    db.close()
    prof = bc.Profile("firefox", "Mozilla Firefox", "firefox", str(prof_dir))
    cookies = bc.extract_firefox(prof)
    assert cookies == [{"domain": "muse.ai", "name": "hatch_sess",
                        "value": "FF-SECRET", "path": "/",
                        "expires": 1999999999, "secure": True, "httponly": True}]


def test_jar_rejects_other_hosts(tmp_path):
    prof = _make_chromium(tmp_path, "ONLY-MUSE")
    cookies, _ = bc.extract_chromium(prof)
    assert all("example.com" not in c["domain"] for c in cookies)


def test_import_result_writes_default_0600(tmp_path, monkeypatch):
    prof = _make_chromium(tmp_path, "S")
    dest = tmp_path / "sub" / "cookies.txt"
    res = bc.import_from_profile(prof, str(dest))
    assert res.cookie_count == 1 and res.jar_path == str(dest)
    text = dest.read_text(encoding="utf-8")
    assert "S\t" in text or text.rstrip().endswith("\tS")


def test_running_process_match_is_exact(monkeypatch):
    # Edge's WebView2 helpers must not count as the Edge browser (they hold no
    # cookie lock, but a substring match made the importer try to close them).
    fake = ("Image Name                     PID Session Name        Session#    Mem Usage\n"
            "========================= ======== ================ =========== ============\n"
            "msedgewebview2.exe            7264 Console                    1     46,820 K\n"
            "msedge.exe                    9999 Console                    1     99,999 K\n")
    class R:
        stdout = fake
    monkeypatch.setattr(bc.subprocess, "run", lambda *a, **k: R())
    monkeypatch.setattr(bc, "IS_WINDOWS", True)
    assert bc._running_processes(["msedge.exe", "msedge"]) is True
    fake2 = fake.replace("msedge.exe                    9999", "notepad.exe                   9999")
    R.stdout = fake2
    assert bc._running_processes(["msedge.exe", "msedge"]) is False


def test_windows_v10_strips_host_hash_prefix():
    # Windows Chromium prefixes plaintext with SHA256(host_key); the importer
    # must strip it or every value becomes mojibake.
    import hashlib
    key, nonce, host = b"k" * 32, b"n" * 12, ".muse.ai"
    plain = hashlib.sha256(host.encode()).digest() + b"hello-world"
    blob = b"v10" + nonce + _aes.gcm_encrypt(key, nonce, plain)
    assert _aes.chromium_decrypt(blob, key, host) == "hello-world"
    with pytest.raises(UnicodeDecodeError):
        _aes.chromium_decrypt(blob, key, ".other.example")


def test_mojibake_value_raises_not_replaces():
    key, nonce = b"k" * 32, b"n" * 12
    plain = bytes(range(256))  # undecodable
    blob = b"v10" + nonce + _aes.gcm_encrypt(key, nonce, plain)
    with pytest.raises(UnicodeDecodeError):
        _aes.chromium_decrypt(blob, key, ".muse.ai")
