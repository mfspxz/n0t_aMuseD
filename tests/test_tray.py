"""Tray icon plumbing: asset presence, non-Windows guard, CLI wiring."""
from pathlib import Path

from muse_drive import tray


def test_icon_asset_ships_with_package():
    path = Path(tray.icon_path())
    assert path.is_file()
    assert path.read_bytes()[:4] == b"\x00\x00\x01\x00", "not an ICO file"


def test_tray_run_refuses_non_windows(monkeypatch, capsys):
    monkeypatch.setattr(tray, "IS_WINDOWS", False)
    assert tray.run(auto_mount=False) == 1
    assert "Windows feature" in capsys.readouterr().err


def test_tray_subcommand_wired():
    from muse_drive.cli import build_parser, cmd_tray

    args = build_parser().parse_args(["tray", "--no-mount", "--label", "X"])
    assert args.func is cmd_tray
    assert args.no_mount is True
    assert args.label == "X"
