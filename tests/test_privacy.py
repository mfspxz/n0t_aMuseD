"""Privacy at the edges: output surfaces never contain the secrets."""
from __future__ import annotations

import sys
from argparse import Namespace

import pytest

from muse_drive import browser_cookies as bc, cli

pytestmark = pytest.mark.skipif(sys.platform != "win32",
                                reason="synthetic Chromium profile uses DPAPI")


def test_cookies_cli_never_prints_values(tmp_path, monkeypatch, capsys):
    from tests.test_browser_cookies import _make_chromium

    prof = _make_chromium(tmp_path, "SUPER-SECRET-SESSION-VALUE")
    monkeypatch.setattr(bc, "discover_profiles", lambda: [prof])
    monkeypatch.setattr(bc, "is_running", lambda p: False)
    dest = tmp_path / "jar.txt"
    rc = cli.cmd_cookies(Namespace(list=False, browser=None, dest=str(dest),
                                   yes=True, no_verify=True, verbose=False))
    captured = capsys.readouterr()
    assert rc == 0
    blob = captured.out + captured.err
    assert "SUPER-SECRET-SESSION-VALUE" not in blob
    assert "Found your Muse sign-in" in blob
    assert dest.exists()


def test_cookies_list_hides_paths_by_default(tmp_path, monkeypatch, capsys):
    from tests.test_browser_cookies import _make_chromium

    prof = _make_chromium(tmp_path, "X")
    monkeypatch.setattr(bc, "discover_profiles", lambda: [prof])
    monkeypatch.setattr(bc, "is_running", lambda p: False)
    rc = cli.cmd_cookies(Namespace(list=True, browser=None, dest=None,
                                   yes=False, no_verify=True, verbose=False))
    out = capsys.readouterr().out
    assert rc == 0
    assert "Microsoft Edge" in out
    assert "User Data" not in out
