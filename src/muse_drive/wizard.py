"""One-shot interactive setup wizard for n0t_aMuseD.

Guides a first-time user from zero to a mounted workspace (and optionally a
streamed snapshot to their own cloud storage) while explaining every
permission request it makes.  Written for people who have never exported a
cookie or heard the word "OAuth".
"""
from __future__ import annotations

import argparse
import subprocess
import sys

from .cli import (
    DEFAULT_LABEL,
    IS_WINDOWS,
    _default_target,
    _find_rclone,
    _import_with_consent,
    cmd_backup,
    cmd_mount,
    cmd_status,
)
from .client import MuseWorkspaceClient, find_cookies_path, get_default_cookies_path
from .destinations import DESTINATIONS, Destination, default_path, menu_lines
from .logger import setup_logging

_UAC_EXPLANATION = """\
Why Windows will ask for administrator rights (once):
  - A mapped drive letter is created by Windows' built-in "WebDAV redirector"
    (the WebClient service). It is disabled by default on Windows installs.
  - The redirector also refuses plain-HTTP mounts and files over 50 MB until
    two registry values are raised (BasicAuthLevel=2, FileSizeLimitInBytes).
  - So we start WebClient and set those two values once, elevated.
  No administrator process keeps running afterwards; the only long-running
  process is your own n0t_aMuseD daemon (no admin rights)."""

_MANUAL_COOKIE_HELP = """\
Doing it by hand instead (optional):
  1. Sign in to https://muse.ai in your browser.
  2. Export the cookies for muse.ai in Netscape format
     (any "Get cookies.txt" browser extension does this).
  3. Save the file as:
       Windows : %USERPROFILE%\\.config\\muse-cli\\cookies.txt
       Linux   : ~/.config/muse-cli/cookies.txt
       macOS   : ~/.config/muse-cli/cookies.txt
  Already using muse-cli? n0t_aMuseD reuses its cookie file automatically."""

_OAUTH_EXPLANATION = """\
Why a browser consent screen may appear (only if you choose a cloud copy):
  - The upload is done by rclone, a separate open-source tool. It is not part
    of n0t_aMuseD and never sees your Muse sign-in.
  - The cloud provider asks for permission to create folders and upload files
    in YOUR account. The resulting token is stored by rclone in its own
    config file, not in this project.
  - Check the provider name and account carefully before clicking Allow. The
    snapshot streams Muse -> your storage directly; nothing is staged here."""


def ask_yes_no(question: str, default: bool = False, auto: bool | None = None) -> bool:
    """Ask a yes/no question. auto=True/False answers without asking (e.g. --yes)."""
    if auto is not None:
        print(f"{question} -> {'yes' if auto else 'no'} (automatic)")
        return auto
    if not sys.stdin.isatty():
        print(f"{question} -> {'yes' if default else 'no'} (non-interactive default)")
        return default
    suffix = "[Y/n]" if default else "[y/N]"
    try:
        answer = input(f"{question} {suffix} ").strip().lower()
    except EOFError:
        print()
        return default
    if not answer:
        return default
    return answer.startswith("y")


def _step(index: int, total: int, title: str) -> None:
    print(f"\n[{index}/{total}] {title}")
    print("-" * 64)


def verify_muse_auth() -> bool:
    """Return True when cookies exist and the gateway answers."""
    try:
        cookies_path = find_cookies_path()
    except FileNotFoundError:
        print(f"No cookies file at {get_default_cookies_path()}.")
        return False
    print("Checking the Muse workspace (this does not upload anything)...")
    client = MuseWorkspaceClient(cookies_path)
    try:
        client.ping()
    except Exception as exc:
        print(f"Could not reach the Muse workspace: {exc}")
        return False
    print("Muse authentication OK; workspace is reachable.")
    return True


def _pick_profile(profiles, auto: bool | None):
    from . import browser_cookies as bc

    if len(profiles) == 1 or auto is not None or not sys.stdin.isatty():
        pick = profiles[0]
        state = "open right now" if bc.is_running(pick) else "closed"
        print(f"Using {pick.label} ({state}).")
        return pick
    print("Which browser do you use for muse.ai?")
    for i, p in enumerate(profiles, 1):
        state = "open now" if bc.is_running(p) else "closed"
        print(f"  {i}. {p.label} ({state})")
    try:
        n = int(input(f"Number [1]: ").strip() or "1")
    except (EOFError, ValueError):
        n = 1
    return profiles[min(max(n, 1), len(profiles)) - 1]


def setup_cookies(auto: bool | None) -> bool:
    """Import the user's own browser sign-in, with a manual fallback."""
    from . import browser_cookies as bc

    print(
        "Good news: you don't need to export anything.\n"
        "If you are signed in to muse.ai in a browser on this computer, we can\n"
        "read that sign-in directly. It stays on this machine, and your password\n"
        "is never read or stored."
    )
    profiles = bc.discover_profiles()
    if not profiles:
        print("\nNo browser with stored sign-ins was found on this computer.")
        print("Open https://muse.ai in any browser and sign in first.\n")
        print(_MANUAL_COOKIE_HELP)
        return False

    dest = str(get_default_cookies_path())
    pick = _pick_profile(profiles, auto)
    for _attempt in range(3):
        try:
            result = _import_with_consent(pick, dest, auto=auto)
        except RuntimeError as exc:
            print(f"\n{exc}")
            continue
        except bc.NoCookiesFound as exc:
            print(f"\n{exc}")
            if not ask_yes_no("Try a different browser?", default=True,
                              auto=auto):
                break
            others = [p for p in profiles if p is not pick]
            if not others:
                break
            pick = _pick_profile(others, auto)
            continue
        except Exception as exc:
            print(f"\nCould not read the sign-in: {exc}")
            break
        else:
            print(f"\nFound your Muse sign-in in {result.profile.label} "
                  f"({result.cookie_count} cookies).")
            print("Saved privately for your own account on this computer.")
            if verify_muse_auth():
                return True
            if not ask_yes_no(
                "The sign-in was saved but Muse did not accept it yet.\n"
                "Sign in again at https://muse.ai, then retry?",
                default=True, auto=auto,
            ):
                break

    print("\n" + _MANUAL_COOKIE_HELP)
    while not verify_muse_auth():
        if not ask_yes_no("Retry the check?", default=False, auto=auto):
            print("Aborted: mounting requires a working Muse session.")
            return False
    return True


def _ensure_remote(rclone: str, dest: Destination, auto: bool | None) -> bool:
    """Make sure an authorized rclone remote for this destination exists."""
    remote = dest.remote + ":"
    remotes = subprocess.run(
        [rclone, "listremotes"], capture_output=True, text=True
    ).stdout.split()
    if not any(r.rstrip(":") == dest.remote for r in remotes):
        print(f"You haven't connected {dest.label} to this computer yet.")
        print(_OAUTH_EXPLANATION)
        if not sys.stdin.isatty() or auto is not None:
            print(f"Run 'rclone config' yourself (choose {dest.backend}), "
                  "then re-run the wizard.")
            return False
        if not ask_yes_no(
            f"Start 'rclone config' now to connect {dest.label}?", default=True
        ):
            return False
        subprocess.call([rclone, "config"])
    probe = subprocess.run([rclone, "lsd", remote], capture_output=True, text=True)
    if probe.returncode != 0:
        print(f"{dest.label} is connected in rclone but not authorized (or offline).")
        if not sys.stdin.isatty() or auto is not None:
            print(f"Run 'rclone config reconnect {remote}' yourself, then re-run.")
            return False
        if not ask_yes_no(f"Re-authorize {dest.label} in your browser now?", default=True):
            return False
        subprocess.call([rclone, "config", "reconnect", remote])
        probe = subprocess.run([rclone, "lsd", remote], capture_output=True, text=True)
        if probe.returncode != 0:
            print(probe.stderr.strip()[-500:])
            return False
    return True


def _choose_destination(args, auto: bool | None) -> str | None:
    """Return an rclone destination, or None to skip."""
    fixed = getattr(args, "backup_dest", None)
    if fixed:
        return fixed
    if auto is not None or not sys.stdin.isatty():
        return None
    print("Where should the copy go? (All of these keep whole folders as folders.)")
    for line in menu_lines():
        print(line)
    print(f"  {len(DESTINATIONS) + 1:2}. Not now")
    while True:
        try:
            raw = input(f"Number [{len(DESTINATIONS) + 1}]: ").strip() \
                or str(len(DESTINATIONS) + 1)
            n = int(raw)
        except (EOFError, ValueError):
            return None
        if 1 <= n <= len(DESTINATIONS):
            dest = DESTINATIONS[n - 1]
            print(f"\n{dest.label}: {dest.hint}")
            return default_path(dest)
        return None


def run_wizard(args) -> int:
    setup_logging()
    auto = True if getattr(args, "yes", False) else None
    target = getattr(args, "target", None) or _default_target()

    print(
        "n0t_aMuseD setup wizard\n"
        "=======================\n"
        "This wizard sets up your Muse AI workspace as a local drive/folder.\n"
        "It explains every permission request before making it, and it never\n"
        "uploads or backs up anything unless you explicitly say yes.\n"
        "\n"
        "Steps: 1) find your Muse sign-in  2) mount the workspace\n"
        "       3) optionally copy it to your own cloud storage  4) wrap up"
    )

    total = 4

    _step(1, total, "Find your Muse sign-in (no password, stays on this machine)")
    if not setup_cookies(auto):
        return 1

    _step(2, total, f"Mount the workspace to {target}")
    if IS_WINDOWS:
        print(_UAC_EXPLANATION)
        if not ask_yes_no("Allow the one-time administrator prompt?", default=True, auto=auto):
            print("Skipping elevation; if the mount fails, run this again and allow it.")
    else:
        print(
            "No administrator rights are needed:\n"
            "  - Linux mounts through rclone FUSE inside your user session.\n"
            "  - macOS uses the built-in mount_webdav command."
        )
    if not ask_yes_no(f"Mount now to {target}?", default=True, auto=auto):
        print("Skipped mounting.")
        return 0
    mount_args = argparse.Namespace(
        target=target,
        target_opt=None,
        drive=None,
        host="127.0.0.1",
        port=None,
        label=getattr(args, "label", DEFAULT_LABEL),
        foreground=False,
        no_elevate=getattr(args, "no_elevate", False),
    )
    try:
        cmd_mount(mount_args)
    except SystemExit as exc:
        if exc.code not in (0, None):
            print("Mount failed; see the guidance above.")
            return int(exc.code)
    cmd_status(None)

    _step(3, total, "Optional: copy your workspace to cloud storage")
    rclone = _find_rclone()
    if not rclone:
        print(
            "rclone is not installed, so this step is unavailable.\n"
            "Install it later with:\n"
            "  Windows: winget install Rclone.Rclone\n"
            "  Debian/Ubuntu: sudo apt install rclone\n"
            "  macOS: brew install rclone\n"
            "  https://rclone.org/install/"
        )
    else:
        print(
            "A snapshot copies your whole workspace into storage you already own\n"
            "(Google Drive, OneDrive, Dropbox, iCloud, your NAS...). Files stream\n"
            "directly, so this computer does not need free disk space for it."
        )
        chosen = _choose_destination(args, auto)
        if chosen:
            preset = next((d for d in DESTINATIONS
                           if chosen.startswith(d.remote + ":")), None)
            if preset and not _ensure_remote(rclone, preset, auto):
                print("Skipped the cloud copy (destination not ready).")
            elif ask_yes_no(f"Start the snapshot to {chosen} now?",
                            default=False, auto=auto):
                cmd_backup(argparse.Namespace(
                    dest=chosen, src="", transfers=4, sync=False, dry_run=False,
                    host="127.0.0.1", port=None,
                ))
            else:
                print("Skipped the snapshot.")
        else:
            print("Skipped the cloud copy. You can run it any time:")
            print("  n0t_aMuseD destinations     # see the options")

    _step(4, total, "Done")
    print(
        "Useful commands:\n"
        "  n0t_aMuseD status          # is it mounted?\n"
        "  n0t_aMuseD umount          # disconnect\n"
        f"  n0t_aMuseD backup --dest gdrive:n0t-aMused/workspace\n"
        "  n0t_aMuseD destinations    # Google Drive, OneDrive, Dropbox, iCloud...\n"
        "  n0t_aMuseD mcp             # local MCP server for agents\n"
        "  n0t_aMuseD api             # local REST API + developer page\n"
        "Docs: README.md, docs/HOWTO.md, docs/DEVELOPERS.md"
    )
    return 0
