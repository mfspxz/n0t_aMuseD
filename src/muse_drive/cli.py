"""Command Line Interface for muse-drive."""
import argparse
import http.client
import json
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from .client import MuseWorkspaceClient, find_cookies_path, get_default_cookies_path
from .logger import log, setup_logging
from .server import (
    clear_daemon_state,
    get_state_dir,
    load_daemon_state,
    require_loopback,
    save_daemon_state,
    start_server,
)

SYSTEM = platform.system().lower()
IS_WINDOWS = SYSTEM == "windows"
IS_DARWIN = SYSTEM == "darwin"
IS_LINUX = SYSTEM == "linux"

SAFE_PORT_RANGE = range(18844, 18854)
FALLBACK_PORT = 8844
DEFAULT_LABEL = "Muse Drive"

# Console-tool children (rclone, net, sc, powershell...) allocate a console
# window when spawned from our windowed exe; CREATE_NO_WINDOW keeps them silent.
_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0


def _run(cmd, **kwargs):
    kwargs.setdefault("creationflags", _NO_WINDOW)
    return subprocess.run(cmd, **kwargs)


def _popen(cmd, **kwargs):
    kwargs.setdefault("creationflags", _NO_WINDOW)
    return subprocess.Popen(cmd, **kwargs)


def _serve_log_path() -> Path:
    return get_state_dir() / "serve.log"


def _http_probe(host: str, port: int, timeout: float = 1.0) -> int | None:
    """Return the HTTP status for OPTIONS /, or None if nothing answers."""
    try:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        try:
            conn.request("OPTIONS", "/")
            resp = conn.getresponse()
            resp.read()
            return resp.status
        finally:
            conn.close()
    except OSError:
        return None


def _is_port_in_use(host: str, port: int) -> bool:
    """Check if a port is actively listened on or restricted from binding."""
    try:
        with socket.create_connection((host, port), timeout=0.2):
            return True
    except (OSError, ConnectionRefusedError):
        pass

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind((host, port))
            return False
    except OSError:
        return True


def _find_available_port(host: str, start_port: int = 18844, max_attempts: int = 20) -> int:
    """Scan sequentially starting from start_port to find an available port."""
    for p in range(start_port, start_port + max_attempts):
        if not _is_port_in_use(host, p):
            return p
    return start_port


def _select_mount_port(host: str, explicit_port: int | None = None, target: str = "") -> int:
    """Select an available port for the WebDAV server.
    
    If explicit_port is provided, validates that specific port.
    Otherwise, scans 10 safe ports in the 10000+ range (18844..18853).
    If all are occupied, falls back to port 8844.
    If 8844 is also in use, prints an error with --port guidance and exits.
    """
    target_disp = target or ("M:" if IS_WINDOWS else "~/muse-workspace")

    if explicit_port is not None:
        if _is_port_in_use(host, explicit_port):
            suggested = _find_available_port(host, 18844, 20)
            err_lines = [
                f"Error: Port {explicit_port} is already in use or restricted.",
                "Please specify a different port using --port (or -p).\n",
                "Examples:",
                f'  muse-drive mount --port {suggested}',
            ]
            if IS_WINDOWS:
                err_lines.append(f'  muse-drive mount {target_disp} --port {suggested} --label "{DEFAULT_LABEL}"')
            else:
                err_lines.append(f'  muse-drive mount {target_disp} --port {suggested}')

            print("\n".join(err_lines), file=sys.stderr)
            log(f"Explicit port {explicit_port} is in use. Aborted mount.", level="ERROR")
            sys.exit(1)
        return explicit_port

    # Auto-scan: check 10 safe ports in 10000+ range (18844..18853)
    for p in SAFE_PORT_RANGE:
        if not _is_port_in_use(host, p):
            log(f"Auto-selected safe port {p} from range {SAFE_PORT_RANGE.start}..{SAFE_PORT_RANGE.stop - 1}")
            return p

    # Fallback to port 8844
    if not _is_port_in_use(host, FALLBACK_PORT):
        log(f"Safe ports in range {SAFE_PORT_RANGE.start}..{SAFE_PORT_RANGE.stop - 1} busy. Falling back to port {FALLBACK_PORT}")
        return FALLBACK_PORT

    # Both safe range and fallback port are occupied
    suggested = _find_available_port(host, 18860, 20)
    err_lines = [
        f"Error: Default ports ({SAFE_PORT_RANGE.start}..{SAFE_PORT_RANGE.stop - 1}) and fallback port {FALLBACK_PORT} are all in use.",
        "Please specify an available port using --port (or -p).\n",
        "Examples:",
        f'  muse-drive mount --port {suggested}',
    ]
    if IS_WINDOWS:
        err_lines.append(f'  muse-drive mount {target_disp} --port {suggested} --label "{DEFAULT_LABEL}"')
    else:
        err_lines.append(f'  muse-drive mount {target_disp} --port {suggested}')

    print("\n".join(err_lines), file=sys.stderr)
    log("All default safe ports and fallback port busy. Aborted mount.", level="ERROR")
    sys.exit(1)


def _default_target() -> str:
    """Return default mount target: M: on Windows, ~/muse-workspace on Linux/macOS."""
    if IS_WINDOWS:
        return "M:"
    return str(Path.home() / "muse-workspace")


def _resolve_target(args) -> str:
    """Resolve target path or drive letter from positional or optional flags."""
    raw = getattr(args, "target", None) or getattr(args, "target_opt", None) or getattr(args, "drive", None)
    if not raw:
        return _default_target()
    raw = raw.strip()
    if IS_WINDOWS:
        # Normalize drive letter like 'M' or 'm:' to 'M:'
        if len(raw) <= 3 and raw[0].isalpha() and (len(raw) == 1 or raw[1] == ":"):
            d = raw.rstrip(":\\/").upper()
            return f"{d}:"
        return raw
    # Linux / macOS: expand ~ and make absolute path
    return str(Path(raw).expanduser().resolve())


def _is_process_running(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        if IS_WINDOWS:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(0x1000, False, pid)
            if handle:
                kernel32.CloseHandle(handle)
                return True
            return False
        else:
            os.kill(pid, 0)
            return True
    except OSError:
        return False


def _kill_process(pid: int):
    if pid <= 0:
        return
    try:
        if IS_WINDOWS:
            _run(["taskkill", "/PID", str(pid), "/F"], capture_output=True)
        else:
            os.kill(pid, signal.SIGTERM)
            time.sleep(0.5)
            if _is_process_running(pid):
                os.kill(pid, signal.SIGKILL)
    except Exception:
        pass


def _wait_for_server(host: str, port: int, timeout: float = 10.0, proc: subprocess.Popen | None = None) -> bool:
    """Wait until the WebDAV HTTP server answers OPTIONS on host:port."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc and proc.poll() is not None:
            # Process terminated prematurely
            return False
        if _http_probe(host, port, timeout=0.5) is not None:
            return True
        time.sleep(0.2)
    return False


def _print_log_tail(path: Path, lines: int = 15):
    try:
        text = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return
    if text:
        print(f"\nLast lines of {path}:", file=sys.stderr)
        for line in text[-lines:]:
            print(f"  {line}", file=sys.stderr)
        print(file=sys.stderr)


def _webclient_running() -> bool:
    if not IS_WINDOWS:
        return True
    try:
        res = _run(["sc", "query", "webclient"], capture_output=True, text=True)
        return "RUNNING" in res.stdout.upper()
    except OSError:
        return False


WEBCLIENT_TUNE_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$params = 'HKLM:\SYSTEM\CurrentControlSet\Services\WebClient\Parameters'
New-ItemProperty -Path $params -Name BasicAuthLevel -Value 2 -PropertyType DWord -Force | Out-Null
New-ItemProperty -Path $params -Name FileSizeLimitInBytes -Value 4294967295 -PropertyType DWord -Force | Out-Null
Set-Service -Name WebClient -StartupType Automatic
if ((Get-Service -Name WebClient).Status -eq 'Running') {
    Restart-Service -Name WebClient -Force
} else {
    Start-Service -Name WebClient
}
"""


def _run_elevated_powershell(script: str) -> int:
    """Run a PowerShell script in an elevated process (shows one UAC prompt)."""
    fd, script_path = tempfile.mkstemp(suffix=".ps1")
    os.close(fd)
    try:
        Path(script_path).write_text(script, encoding="utf-8")
        launcher = (
            "$p = Start-Process -FilePath 'powershell' -ArgumentList "
            f"'-NoProfile','-ExecutionPolicy','Bypass','-File','{script_path}' "
            "-Verb RunAs -Wait -PassThru; exit $p.ExitCode"
        )
        res = _run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", launcher],
            capture_output=True,
            text=True,
            timeout=180,
        )
        return res.returncode
    except (OSError, subprocess.TimeoutExpired) as e:
        log(f"Elevated PowerShell failed: {e}", level="ERROR")
        return 1
    finally:
        try:
            os.unlink(script_path)
        except OSError:
            pass


def _print_webclient_guidance():
    print("\n[Windows WebClient required]", file=sys.stderr)
    print("The Windows WebDAV client (WebClient) service is not running, so the drive cannot be mapped.", file=sys.stderr)
    print("Run the following in an Administrator PowerShell, then retry:", file=sys.stderr)
    print("  Set-Service WebClient -StartupType Automatic; Start-Service WebClient", file=sys.stderr)
    print("  Set-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Services\\WebClient\\Parameters' -Name BasicAuthLevel -Value 2", file=sys.stderr)
    print("  Set-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Services\\WebClient\\Parameters' -Name FileSizeLimitInBytes -Value 4294967295", file=sys.stderr)


def _ensure_windows_webclient(allow_elevate: bool = True) -> bool:
    """Make sure WebClient is running and accepts plain-HTTP WebDAV."""
    if not IS_WINDOWS:
        return True
    if _webclient_running():
        return True

    log("Windows WebClient service is stopped; trying 'net start webclient'...")
    _run(["net", "start", "webclient"], capture_output=True, text=True)
    if _webclient_running():
        return True

    if not allow_elevate:
        _print_webclient_guidance()
        return False

    print("Windows WebClient is stopped. Requesting administrator permission to start and tune it ...")
    rc = _run_elevated_powershell(WEBCLIENT_TUNE_SCRIPT)
    if _webclient_running():
        log("WebClient service started and tuned (BasicAuthLevel=2).")
        return True
    log(f"Could not start WebClient (elevated exit code {rc}).", level="ERROR")
    _print_webclient_guidance()
    return False


def _drive_mapped(target: str) -> bool:
    if not IS_WINDOWS:
        return True
    letter = target.rstrip(":\\/").upper()
    try:
        res = _run(["net", "use"], capture_output=True, text=True)
    except OSError:
        return False
    return re.search(rf"^\s*{re.escape(letter)}:\s", res.stdout, re.IGNORECASE | re.MULTILINE) is not None


def _set_windows_drive_label(target: str, label: str = DEFAULT_LABEL, host: str = "127.0.0.1", port: int = FALLBACK_PORT):
    """Set the display name of the mapped network drive in Windows File Explorer."""
    if not IS_WINDOWS:
        return
    drive_letter = target.rstrip(":\\/").upper()
    drive_path = f"{drive_letter}:\\"

    # 1. Update Windows Registry directly (instantaneous)
    try:
        import winreg  # type: ignore[import-not-found]
        unc_subkeys = [
            f"##{host}@{port}#DavWWWRoot",
            f"##{host}@{port}",
            f"##{host}#DavWWWRoot",
        ]
        for subkey in unc_subkeys:
            key_path = rf"Software\Microsoft\Windows\CurrentVersion\Explorer\MountPoints2\{subkey}"
            try:
                with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path) as key:
                    winreg.SetValueEx(key, "_LabelFromReg", 0, winreg.REG_SZ, label)
            except Exception:
                pass
    except Exception as e:
        log(f"Registry label setting notice: {e}", level="DEBUG")

    # 2. Notify Shell via PowerShell in background thread so it doesn't block mount
    def _run_ps_label():
        ps_script = (
            f"$sh = New-Object -ComObject Shell.Application; "
            f"$item = $sh.NameSpace('{drive_path}'); "
            f"if ($item) {{ $item.Self.Name = '{label}' }}"
        )
        try:
            res = _run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                capture_output=True,
                text=True,
                timeout=10,
            )
            log(f"Set drive label '{label}' for {drive_path}: returncode={res.returncode}")
        except Exception as e:
            log(f"Notice setting drive label via PowerShell: {e}", level="DEBUG")

    threading.Thread(target=_run_ps_label, daemon=True).start()




def _mount_target(target: str, host: str, port: int) -> tuple[bool, str, int, str]:
    """Mount the WebDAV proxy to the target drive/directory.
    
    Returns (success, method, pid, error_message).
    """
    webdav_url = f"http://{host}:{port}/"
    log(f"Initiating OS-level mount: target={target}, url={webdav_url}")

    if IS_WINDOWS:
        # Disconnect any stale or existing connection on the target drive
        _run(["net", "use", target, "/delete", "/yes"], capture_output=True)

        print(f"Connecting Windows drive {target} -> {webdav_url} ...")
        res = _run(
            ["net", "use", target, webdav_url, "/persistent:no"],
            capture_output=True,
            text=True,
        )
        log(f"'net use {target} {webdav_url}' returncode: {res.returncode}\nstdout: {res.stdout.strip()}\nstderr: {res.stderr.strip()}")

        if res.returncode == 0 and _drive_mapped(target):
            return True, "net_use", 0, ""

        err1 = (res.stderr or res.stdout).strip()

        # Fallback: Try with UNC path \\host@port\DavWWWRoot
        unc_path = f"\\\\{host}@{port}\\DavWWWRoot"
        log(f"Retrying mount with UNC path: {target} -> {unc_path} ...")
        print(f"Retrying with UNC path {target} -> {unc_path} ...")
        res_unc = _run(
            ["net", "use", target, unc_path, "/persistent:no"],
            capture_output=True,
            text=True,
        )
        log(f"'net use {target} {unc_path}' returncode: {res_unc.returncode}\nstdout: {res_unc.stdout.strip()}\nstderr: {res_unc.stderr.strip()}")

        if res_unc.returncode == 0 and _drive_mapped(target):
            return True, "net_use", 0, ""

        err2 = (res_unc.stderr or res_unc.stdout).strip()
        final_err = f"{err1}\n{err2}".strip() if err2 and err2 != err1 else err1
        return False, "net_use", 0, final_err

    target_path = Path(target)
    target_path.mkdir(parents=True, exist_ok=True)

    if IS_DARWIN:
        print(f"Mounting WebDAV volume on {target_path} ...")
        res = _run(
            ["mount_webdav", webdav_url, str(target_path)],
            capture_output=True,
            text=True,
        )
        log(f"mount_webdav returncode: {res.returncode}\nstdout: {res.stdout}\nstderr: {res.stderr}")
        if res.returncode == 0:
            return True, "mount_webdav", 0, ""
        err = (res.stderr or res.stdout).strip()
        return False, "mount_webdav", 0, err

    # Linux FUSE mounting via rclone
    rclone_bin = shutil.which("rclone") or (
        str(Path.home() / ".local" / "bin" / "rclone")
        if (Path.home() / ".local" / "bin" / "rclone").is_file()
        else None
    )
    if rclone_bin:
        print(f"Mounting {target_path} via rclone (FUSE) ...")
        cmd = [
            rclone_bin,
            "mount",
            ":webdav:",
            str(target_path),
            "--webdav-url",
            webdav_url,
            "--webdav-vendor",
            "other",
            "--vfs-cache-mode",
            "writes",
        ]
        rproc = _popen(
            cmd,
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(1.0)
        if _is_process_running(rproc.pid):
            log(f"rclone mounted successfully (PID: {rproc.pid})")
            return True, "rclone", rproc.pid, ""
        log("rclone mount process did not stay running", level="WARNING")

    # Linux fallback via gio
    if shutil.which("gio"):
        print(f"Attempting gio (GVfs) mount -> dav://{host}:{port}/ ...")
        res = _run(
            ["gio", "mount", f"dav://{host}:{port}/"],
            capture_output=True,
            text=True,
        )
        log(f"gio mount output: {res.stdout} {res.stderr}")
        gvfs_mount = Path(f"/run/user/{os.getuid()}/gvfs/dav:host={host},port={port}")
        if gvfs_mount.exists():
            try:
                if target_path.exists() and not any(target_path.iterdir()) and not target_path.is_symlink():
                    target_path.rmdir()
                    target_path.symlink_to(gvfs_mount)
                return True, "gio", 0, ""
            except Exception as e:
                log(f"Failed symlinking GVfs mount: {e}", level="WARNING")

    err_msg = (
        f"WebDAV proxy is running on {webdav_url}\n"
        "To mount as a local folder in Linux, rclone is required (install via: ./install.sh)"
    )
    return False, "none", 0, err_msg


def _unmount_target(target: str, mount_method: str = "", host: str = "127.0.0.1", port: int = FALLBACK_PORT, rclone_pid: int = 0):
    """Unmount drive or directory and kill auxiliary mount daemons."""
    log(f"Unmounting target={target}, method={mount_method}")
    if IS_WINDOWS and target:
        print(f"Disconnecting Windows drive {target} ...")
        res = _run(["net", "use", target, "/delete", "/yes"], capture_output=True, text=True)
        log(f"'net use {target} /delete' returncode: {res.returncode}\n{res.stdout}\n{res.stderr}")
        if res.returncode == 0:
            print(f"Drive {target} disconnected.")
        else:
            print(f"Notice: {res.stderr.strip() or 'Drive was not actively mapped.'}")
        return

    target_path = Path(target)
    if IS_DARWIN:
        print(f"Unmounting {target_path} ...")
        _run(["diskutil", "unmount", str(target_path)], capture_output=True)
        return

    # Linux
    if target_path.is_symlink():
        try:
            target_path.unlink()
            target_path.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass

    if mount_method == "gio" or shutil.which("gio"):
        _run(["gio", "mount", "-u", f"dav://{host}:{port}/"], capture_output=True)

    if rclone_pid and _is_process_running(rclone_pid):
        _kill_process(rclone_pid)

    if shutil.which("fusermount3"):
        _run(["fusermount3", "-u", str(target_path)], capture_output=True)
    elif shutil.which("fusermount"):
        _run(["fusermount", "-u", str(target_path)], capture_output=True)
    else:
        _run(["umount", str(target_path)], capture_output=True)


def _print_connection_error_guide(error: Exception, cookies_path: Path | None = None):
    """Print friendly guidance when connection or cookies error occurs."""
    expected_p = cookies_path or get_default_cookies_path()
    print(f"Error connecting to Muse workspace: {error}", file=sys.stderr)
    print("\n" + "=" * 64, file=sys.stderr)
    print("  [Muse Drive Authentication / Connection Guide]", file=sys.stderr)
    print("  Cookies file location:", file=sys.stderr)
    print(f"      {expected_p}", file=sys.stderr)
    print("  The session cookies file is missing, expired, or invalid.", file=sys.stderr)
    print("  Please refer to the repository instructions to set it up:", file=sys.stderr)
    print("      https://github.com/tayaee/muse-drive", file=sys.stderr)
    print("=" * 64 + "\n", file=sys.stderr)


def cmd_serve(args):
    """Internal command: run the WebDAV server in the current process."""
    setup_logging()
    try:
        host = require_loopback(args.host)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)
    log(f"muse-drive daemon started in pid {os.getpid()} on {host}:{args.port}")
    try:
        cookies_p = find_cookies_path()
        client = MuseWorkspaceClient(cookies_p)
    except Exception as e:
        log(f"Failed to initialize client in daemon: {e}", level="ERROR")
        _print_connection_error_guide(e)
        sys.exit(1)

    try:
        start_server(host, args.port, client)
    except Exception as e:
        log(f"Daemon server crashed: {e}", level="ERROR")
        sys.exit(1)


def cmd_mount(args):
    """Mount Muse workspace to a local drive letter or directory."""
    target = _resolve_target(args)
    try:
        host = require_loopback(args.host)
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(2)

    setup_logging()

    # Pre-check port availability: auto-scan 10 safe ports (18844..18853) with fallback to 8844
    port = _select_mount_port(host, getattr(args, "port", None), target)

    log(f"Executing 'mount' command for target '{target}' on {host}:{port}")

    state = load_daemon_state()
    if state and _is_process_running(state.get("pid", 0)):
        cur_target = state.get("target") or state.get("drive", "")
        cur_port = state.get("port", port)
        print(f"muse-drive is already mounted on {cur_target} (http://{host}:{cur_port}/, PID: {state.get('pid')})")
        return

    # Verify cookies.txt before starting
    cookies_p = None
    try:
        cookies_p = find_cookies_path()
        client = MuseWorkspaceClient(cookies_p)
        # Test connection & authentication
        client.ping()
        log("Successfully verified cookies and reached Muse gateway.")
    except Exception as e:
        log(f"Connection verification failed: {e}", level="ERROR")
        _print_connection_error_guide(e, cookies_p)
        sys.exit(1)

    if IS_WINDOWS and not _ensure_windows_webclient(allow_elevate=not getattr(args, "no_elevate", False)):
        sys.exit(1)

    if args.foreground:
        print(f"Starting muse-drive in foreground on http://{host}:{port}/ ...")
        server_thread = threading.Thread(
            target=start_server, args=(host, port, client), daemon=True
        )
        server_thread.start()
        if not _wait_for_server(host, port, timeout=15.0):
            print(f"Error: WebDAV server did not start on http://{host}:{port}/", file=sys.stderr)
            sys.exit(1)

        ok, method, rclone_pid, err_msg = _mount_target(target, host, port)
        label = getattr(args, "label", DEFAULT_LABEL)
        if ok and IS_WINDOWS:
            _set_windows_drive_label(target, label, host=host, port=port)
        elif not ok:
            print(f"Warning: Mount failed: {err_msg}", file=sys.stderr)
        save_daemon_state({
            "pid": os.getpid(),
            "target": target,
            "drive": target,
            "host": host,
            "port": port,
            "method": method,
            "rclone_pid": rclone_pid,
            "label": label,
        })
        print(f"Serving http://{host}:{port}/ (Ctrl+C to stop)")
        try:
            while server_thread.is_alive():
                server_thread.join(timeout=1.0)
        except KeyboardInterrupt:
            pass
        finally:
            clear_daemon_state()
            if ok:
                _unmount_target(target, method, host, port, rclone_pid)
        return

    # Spawn daemon process, capturing its log for diagnostics
    if getattr(sys, "frozen", False):
        # Standalone build: the exe itself is the entry point.
        daemon_cmd = [sys.executable, "_serve", "--host", host, "--port", str(port)]
    else:
        daemon_cmd = [
            sys.executable,
            "-m",
            "muse_drive.cli",
            "_serve",
            "--host",
            host,
            "--port",
            str(port),
        ]

    log(f"Spawning background daemon: {' '.join(daemon_cmd)}")
    log_path = _serve_log_path()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_file = open(log_path, "w", encoding="utf-8")

    try:
        if IS_WINDOWS:
            flags = 0x00000008 | 0x00000200 | 0x08000000
            proc = _popen(
                daemon_cmd,
                creationflags=flags,
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
        else:
            proc = _popen(
                daemon_cmd,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
            )
    finally:
        log_file.close()

    log(f"Background daemon spawned with PID {proc.pid}")

    # Wait for WebDAV server to actively bind and accept connections
    print(f"Waiting for WebDAV proxy to start on http://{host}:{port}/ ...")
    if not _wait_for_server(host, port, timeout=15.0, proc=proc):
        log("Server failed to become responsive within 15 seconds", level="ERROR")
        print(f"Error: muse-drive daemon failed to start or respond on http://{host}:{port}/", file=sys.stderr)
        _print_log_tail(log_path)
        _kill_process(proc.pid)
        clear_daemon_state()
        sys.exit(1)

    # Perform OS-level mount
    ok, method, rclone_pid, mount_err = _mount_target(target, host, port)

    if not ok:
        log(f"Mount failed for {target}: {mount_err}", level="ERROR")
        print(f"\nError: Failed to mount {target}.", file=sys.stderr)
        if mount_err:
            print(f"Details: {mount_err}", file=sys.stderr)
        if IS_WINDOWS:
            print("\nCheck that the drive letter is free and WebClient is running.", file=sys.stderr)

        print("Cleaning up daemon process ...", file=sys.stderr)
        _kill_process(proc.pid)
        clear_daemon_state()
        sys.exit(1)

    # Set Windows drive label in File Explorer
    label = getattr(args, "label", DEFAULT_LABEL)
    if IS_WINDOWS:
        _set_windows_drive_label(target, label, host=host, port=port)

    # SUCCESS: ONLY reached when ok is True
    save_daemon_state({
        "pid": proc.pid,
        "target": target,
        "drive": target,  # backwards compatibility
        "host": host,
        "port": port,
        "method": method,
        "rclone_pid": rclone_pid,
        "label": label,
    })

    log(f"Mount succeeded on {target} (PID: {proc.pid})")
    print(f"Mounted successfully:")
    target_label = "Drive" if IS_WINDOWS else "Mount Path"
    print(f"  {target_label}:  {target} [{label}]")
    print(f"  WebDAV URL:  http://{host}:{port}/")
    print(f"  PID:         {proc.pid}")


def cmd_umount(args):
    """Unmount Muse workspace drive and stop daemon."""
    state = load_daemon_state()
    target = _resolve_target(args) if (args.target or args.target_opt or args.drive) else (
        state.get("target") or state.get("drive") if state else _default_target()
    )
    mount_method = state.get("method", "") if state else ""
    rclone_pid = state.get("rclone_pid", 0) if state else 0
    host = state.get("host", "127.0.0.1") if state else "127.0.0.1"
    port = getattr(args, "port", None) or (state.get("port", FALLBACK_PORT) if state else FALLBACK_PORT)

    setup_logging()
    log(f"Executing 'umount' command for target '{target}'")

    _unmount_target(target, mount_method, host, port, rclone_pid)

    if state:
        pid = state.get("pid", 0)
        if _is_process_running(pid):
            print(f"Stopping muse-drive daemon (PID: {pid}) ...")
            _kill_process(pid)
        clear_daemon_state()
        log("Daemon stopped and state cleared.")
        print("Daemon stopped.")
    else:
        print("No active muse-drive daemon state found.")
    return 0


def cmd_status(args):
    """Show current mount and daemon status. Exit code 0 means mounted."""
    state = load_daemon_state()
    if not state or not _is_process_running(state.get("pid", 0)):
        print("Status: Not mounted (daemon is stopped)")
        if state:
            clear_daemon_state()
        return 1

    target = state.get("target") or state.get("drive", "")
    host = state.get("host", "127.0.0.1")
    port = state.get("port", FALLBACK_PORT)
    pid = state.get("pid")

    print(f"Status: Mounted and Running")
    target_label = "Drive" if IS_WINDOWS else "Mount Path"
    if target:
        print(f"  {target_label}:  {target}")
    print(f"  WebDAV URL: http://{host}:{port}/")
    print(f"  PID:        {pid}")

    status = _http_probe(host, port)
    if status is None:
        print("  WebDAV:    NOT RESPONDING")
        _print_log_tail(_serve_log_path())
        return 1
    print(f"  WebDAV:    OK (HTTP {status})")
    if IS_WINDOWS and target and not _drive_mapped(target):
        print("  Drive:     NOT MAPPED")
        return 1
    return 0


def _find_rclone() -> str | None:
    exe = shutil.which("rclone")
    if exe:
        return exe
    if getattr(sys, "frozen", False):
        search_dirs = [Path(sys.executable).resolve().parent / "tools",
                       Path(sys.executable).resolve().parent]
    else:
        search_dirs = [Path(__file__).resolve().parents[2] / "tools"]
    for directory in search_dirs:
        for name in ("rclone.exe", "rclone"):
            candidate = directory / name
            if candidate.is_file():
                return str(candidate)
    return None


def _bench_log_path() -> Path:
    return Path.home() / ".config" / "muse-drive" / "backup-bench.jsonl"


def _journal_bench(payload: dict) -> None:
    """Crash-safe progress journal: one JSON line per event, written as it
    happens. A killed backup keeps its evidence; the final run record is only
    the closing chapter."""
    try:
        path = _bench_log_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **payload}
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass  # journaling must never take the backup down


def _record_bench(summary: dict, rclone: str) -> Path:
    """Append one JSON line per backup run. Benchmarks are only honest if every
    run is kept — including the ones that failed half way."""
    rec = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "dest": summary.get("dest"),
        "src": summary.get("src"),
        "dry_run": summary.get("dry_run"),
        "sync": summary.get("sync"),
        "files": summary.get("files"),
        "dirs": summary.get("dirs"),
        "skipped": summary.get("skipped"),
        "uploaded": summary.get("uploaded"),
        "bytes": summary.get("bytes"),
        "uploaded_bytes": summary.get("uploaded_bytes"),
        "failed_count": summary.get("failed_count"),
        "failed": summary.get("failed") or [],
        "timings": summary.get("timings") or {},
        "rclone": rclone,
        "python": platform.python_version(),
        "platform": platform.platform(),
    }
    path = _bench_log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return path


def _print_benchmark(summary: dict, log_path: Path) -> None:
    t = summary.get("timings") or {}
    if t:
        mib = (summary.get("uploaded_bytes") or 0) / 1048576
        rate = mib / t["upload_s"] if t.get("upload_s") else 0.0
        print(f"Benchmark: walk {t.get('walk_s', 0):.0f}s, "
              f"dest {t.get('dest_list_s', 0):.0f}s, "
              f"upload {t.get('upload_s', 0):.0f}s ({rate:.1f} MiB/s), "
              f"total {t.get('total_s', 0):.0f}s")
    print(f"Run log: {log_path}")


def cmd_backup(args):
    """Copy workspace content into Google Drive (or any rclone destination).

    Files are read from the Muse gateway and piped into rclone's own uploader;
    nothing is staged locally and no local server is involved.
    """
    setup_logging()
    rclone = _find_rclone()
    if not rclone:
        print(
            "rclone not found. Install it with 'winget install Rclone.Rclone' or place\n"
            "rclone.exe in <project>/tools/ (see README: Google Drive backup).",
            file=sys.stderr,
        )
        return 2
    dest = (args.dest or "").strip()
    if not dest or ":" not in dest:
        print("--dest must be an rclone remote path, e.g. gdrive:MuseDrive/workspace", file=sys.stderr)
        return 2
    from .destinations import resolve as _resolve_dest

    prefix, rest = dest.split(":", 1)
    preset = _resolve_dest(prefix)
    if preset and preset.remote != prefix:
        dest = f"{preset.remote}:{rest}"

    client = MuseWorkspaceClient(find_cookies_path())
    try:
        client.ping()
    except Exception as e:
        log(f"Backup source unavailable: {e}", level="ERROR")
        _print_connection_error_guide(e)
        return 1

    from .backup import probe_remote, run_backup

    ok, detail = probe_remote(rclone, dest)
    if not ok:
        print("Destination is not usable yet:", file=sys.stderr)
        for line in detail:
            print("  " + line, file=sys.stderr)
        print(
            "\nFor Google Drive, authorize once with:\n"
            f"  {rclone} config reconnect gdrive:\n"
            "(or create it: rclone config create gdrive drive scope=drive).",
            file=sys.stderr,
        )
        return 2

    src_rel = (args.src or "").strip().strip("/")
    verb = "sync" if args.sync else "copy"
    print(f"Streaming {src_rel or 'entire workspace'} -> {dest} "
          f"({verb}{', dry run' if args.dry_run else ''})", flush=True)
    last = [0]
    walk_mark = [0.0]
    upload_mark = [0.0]

    def walk_progress(dirs_seen, files_seen, bytes_seen):
        now = time.monotonic()
        if dirs_seen != 1 and now - walk_mark[0] < 15:
            return
        walk_mark[0] = now
        print(f"  walking: {dirs_seen} folders, {files_seen} files, "
              f"{bytes_seen / 1048576:.0f} MiB seen", flush=True)
        _journal_bench({"kind": "walk", "dirs": dirs_seen,
                        "files": files_seen, "bytes": bytes_seen})

    def progress(rel, done, total):
        if done == total or done - last[0] >= 25:
            last[0] = done
            print(f"  {done}/{total} {rel}", flush=True)
        now = time.monotonic()
        if done == total or now - upload_mark[0] >= 30:
            upload_mark[0] = now
            _journal_bench({"kind": "upload", "done": done, "total": total,
                            "file": rel})

    try:
        summary = run_backup(
            client, rclone, dest, src=src_rel, sync=args.sync,
            dry_run=args.dry_run, transfers=args.transfers, progress=progress,
            walk_progress=walk_progress,
        )
    except Exception as e:
        # A crashed run is still a datapoint: record it before giving up.
        _record_bench({"dest": dest, "src": src_rel, "dry_run": args.dry_run,
                       "ok": False, "error": str(e)}, rclone)
        print(f"Backup failed: {e}", file=sys.stderr)
        _print_connection_error_guide(e)
        return 1
    if "error" in summary and not summary.get("files"):
        _record_bench(summary, rclone)
        print("Backup failed: " + str(summary["error"]), file=sys.stderr)
        for line in summary.get("detail") or []:
            print("  " + line, file=sys.stderr)
        return 2

    if summary["failed_count"]:
        print(f"{summary['failed_count']} file(s) failed:", file=sys.stderr)
        for f in summary["failed"]:
            print(f"  {f['path']}: {f['error']}", file=sys.stderr)
    mib = summary["bytes"] / 1024 / 1024
    planned = summary["files"] - summary["skipped"]
    count = summary["uploaded"] if not summary["dry_run"] else planned
    action = "Would upload" if summary["dry_run"] else "Uploaded"
    line = (f"{action} {count} file(s) ({mib:.1f} MiB), "
            f"skipped {summary['skipped']} unchanged, "
            f"{summary['empty_dirs']} empty dir(s)")
    if summary["sync"]:
        line += f", deleted {summary['deleted']} extra file(s)"
    print(line)
    _print_benchmark(summary, _record_bench(summary, rclone))
    if summary["dry_run"]:
        print("Dry run: nothing was changed.")
    elif not summary["failed_count"]:
        print("Backup finished.")
    return 0 if summary["failed_count"] == 0 else 1


def _import_with_consent(profile, dest: str, auto: bool | None):
    """Import cookies from one browser, asking before closing it if needed."""
    from . import browser_cookies as bc
    from .wizard import ask_yes_no

    try:
        return bc.import_from_profile(profile, dest)
    except bc.BrowserLocked:
        if not ask_yes_no(
            f"{profile.label} is open right now and keeps your sign-in locked.\n"
            "Close it for a moment? (Your tabs come back when you reopen it.)",
            default=True, auto=auto,
        ):
            raise RuntimeError("left the browser open; nothing was imported")
        if not bc.close_browser(profile):
            raise RuntimeError(f"could not close {profile.label}; close it yourself and run again")
        return bc.import_from_profile(profile, dest)


def cmd_cookies(args):
    """Find the user's own Muse sign-in in a browser on this machine."""
    setup_logging()
    from . import browser_cookies as bc

    profiles = bc.discover_profiles()
    if not profiles:
        print("No browsers with stored sign-ins were found on this computer.")
        print("Open https://muse.ai in any browser, sign in, then run this again.")
        return 2
    if args.list:
        for i, p in enumerate(profiles, 1):
            where = f"  [{p.path}]" if args.verbose else ""
            print(f"{i}. {p.label} - {'open now' if bc.is_running(p) else 'closed'}{where}")
        return 0

    pick = None
    if args.browser:
        key = args.browser.lower()
        matches = [p for p in profiles if p.key == key or key in p.label.lower()]
        if not matches:
            print(f"No browser matches --browser {args.browser!r}. Try --list.")
            return 2
        pick = matches[0]
    elif args.yes:
        pick = profiles[0]
    elif len(profiles) == 1:
        pick = profiles[0]
    else:
        print("Which browser do you use for muse.ai?")
        for i, p in enumerate(profiles, 1):
            print(f"  {i}. {p.label} ({'open now' if bc.is_running(p) else 'closed'})")
        try:
            n = int(input("Number [1]: ").strip() or "1")
        except (EOFError, ValueError):
            n = 1
        pick = profiles[min(max(n, 1), len(profiles)) - 1]

    dest = args.dest or bc.default_jar_path()
    try:
        result = _import_with_consent(pick, dest, auto=True if args.yes else None)
    except RuntimeError as exc:
        print(str(exc))
        return 1
    except bc.NoCookiesFound as exc:
        print(str(exc))
        print("Sign in at https://muse.ai in that browser, then run this again.")
        return 1

    print(f"Found your Muse sign-in in {pick.label}: {result.cookie_count} cookie(s).")
    print("Saved privately for your own Windows/Linux/macOS account only.")
    print("No password was read. Nothing was uploaded anywhere.")

    if not args.no_verify:
        try:
            MuseWorkspaceClient(Path(dest)).ping()
            print("Muse accepted the sign-in - you're ready to mount.")
        except Exception:
            print("Saved, but Muse did not accept the sign-in just now.")
            print("Open https://muse.ai, sign in again, then re-run: n0t_aMuseD cookies")
            return 1
    return 0


def cmd_destinations(args):
    """Show every supported backup target in plain language."""
    from .destinations import DESTINATIONS, default_path

    print("Where n0t_aMuseD can stream your workspace (rclone does the transfer):")
    for d in DESTINATIONS:
        mail = f"  ({d.mail})" if d.mail else ""
        print(f"  {d.label}{mail}")
        print(f"      {d.hint}")
        print(f"      example: n0t_aMuseD backup --dest {default_path(d)}")
    print("\nAny rclone remote works, not only these. Add one with: rclone config")
    return 0


def cmd_mcp(args):
    """Serve the Model Context Protocol over stdio for local agents."""
    from .mcp import run_stdio

    return run_stdio()


def cmd_api(args):
    """Print the local API address, token location, and a copy-paste example."""
    from .api import api_token_path, ensure_api_token
    from .server import load_daemon_state

    state = load_daemon_state() or {}
    host = state.get("host") or "127.0.0.1"
    port = state.get("port") or FALLBACK_PORT
    ensure_api_token()
    print(f"Local API:        http://{host}:{port}/api/v1")
    print(f"Developer page:   http://{host}:{port}/developer")
    print(f"Token (0600):     {api_token_path()}")
    print("Example:")
    print(f'  curl -s -H "Authorization: Bearer $(cat {api_token_path()})" '
          f'http://{host}:{port}/api/v1/status')
    print("Agents: n0t_aMuseD mcp   (stdio MCP server; Muse/Meta agents get the "
          "Krampus note on mutations)")
    return 0


def cmd_wizard(args):
    """Run the one-shot interactive setup wizard."""
    from .wizard import run_wizard

    return run_wizard(args)


def cmd_tray(args):
    """Run n0t_aMuseD in the Windows notification area (tray icon)."""
    from . import tray

    explicit = getattr(args, "target", None) or getattr(args, "target_opt", None)
    target = _resolve_target(args) if explicit else None
    return tray.run(
        target=target,
        label=getattr(args, "label", DEFAULT_LABEL),
        no_elevate=getattr(args, "no_elevate", False),
        auto_mount=not getattr(args, "no_mount", False),
    )


def _fix_windowed_stdio() -> None:
    """Windowed builds start with sys.stdout/stderr = None; reconnect them to the
    parent console or inherited pipe so the CLI still prints."""
    if not IS_WINDOWS:
        return
    if not any(getattr(sys, name) is None for name in ("stdin", "stdout", "stderr")):
        return
    import ctypes
    import io
    import msvcrt

    k32 = ctypes.windll.kernel32
    k32.GetStdHandle.restype = ctypes.c_void_p
    invalid = ctypes.c_void_p(-1).value
    k32.AttachConsole(ctypes.c_uint32(0xFFFFFFFF))  # ATTACH_PARENT_PROCESS
    for handle_id, name in {10: "stdin", 11: "stdout", 12: "stderr"}.items():
        if getattr(sys, name) is not None:
            continue
        raw = k32.GetStdHandle(ctypes.c_uint32(-handle_id).value)
        if not raw or raw == invalid:
            try:
                fp = open(
                    "CONIN$" if name == "stdin" else "CONOUT$",
                    "r" if name == "stdin" else "w",
                    encoding="utf-8", errors="replace", buffering=1,
                )
            except OSError:
                fp = open(os.devnull, "r" if name == "stdin" else "w")
            setattr(sys, name, fp)
        else:
            fd = msvcrt.open_osfhandle(raw, os.O_RDONLY if name == "stdin" else os.O_WRONLY)
            stream = io.TextIOWrapper(
                io.FileIO(fd, "r" if name == "stdin" else "w", closefd=False),
                encoding="utf-8", errors="replace", line_buffering=True,
            )
            setattr(sys, name, stream)


def _windows_created_console_for_us() -> bool:
    """True when Explorer launched us: our console has no other processes attached."""
    if not IS_WINDOWS:
        return False
    import ctypes

    arr = (ctypes.c_uint32 * 8)()
    count = ctypes.windll.kernel32.GetConsoleProcessList(arr, 8)
    return count <= 1


def build_parser():
    parser = argparse.ArgumentParser(
        prog="n0t_aMuseD",
        description=(
            "n0t_aMuseD: mount your Muse AI cloud workspace as a local drive or\n"
            "folder via a local WebDAV proxy. Run 'n0t_aMuseD wizard' for guided setup."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="subcommand")

    # mount
    p_mount = sub.add_parser(
        "mount",
        help="Mount workspace as a local drive or directory",
        description=(
            "Mount Muse AI cloud workspace as a local drive or directory via local WebDAV proxy.\n\n"
            "Examples:\n"
            '  muse-drive mount M: --port 8844 --label "Muse Drive"\n'
            '  muse-drive mount --drive M: --port 8844 --label "Muse Drive"\n'
            "  muse-drive mount ~/muse-workspace --port 8844"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_mount.add_argument(
        "target",
        nargs="?",
        default=None,
        help="Mount target: Drive letter on Windows (default: M:), directory path on Linux/macOS (default: ~/muse-workspace)",
    )
    p_mount.add_argument("--target", "-t", dest="target_opt", help="Mount target path or drive letter")
    p_mount.add_argument("--mountpoint", dest="target_opt", help=argparse.SUPPRESS)
    p_mount.add_argument("--drive", "-d", dest="drive", help="Drive letter (Windows legacy option)")
    p_mount.add_argument("--host", default="127.0.0.1", help="Local host binding (default: 127.0.0.1)")
    p_mount.add_argument(
        "--port", "-p",
        type=int,
        default=None,
        help=f"Local WebDAV port (default: auto-scanned from 18844..18853, fallback: {FALLBACK_PORT})",
    )
    p_mount.add_argument(
        "--label", "-l",
        default=DEFAULT_LABEL,
        help=f'Drive display label in Windows File Explorer (default: "{DEFAULT_LABEL}")',
    )
    p_mount.add_argument("--foreground", "-f", action="store_true", help="Run server in foreground")
    p_mount.add_argument(
        "--no-elevate",
        action="store_true",
        help="Never request administrator rights (print WebClient instructions instead)",
    )
    p_mount.set_defaults(func=cmd_mount)

    # umount / unmount
    p_umount = sub.add_parser("umount", aliases=["unmount"], help="Unmount workspace drive or directory")
    p_umount.add_argument("target", nargs="?", default=None, help="Mount target to disconnect (optional)")
    p_umount.add_argument("--target", "-t", dest="target_opt", help="Mount target path or drive letter")
    p_umount.add_argument("--drive", "-d", dest="drive", help="Drive letter (Windows legacy option)")
    p_umount.add_argument("--port", "-p", type=int, default=None, help="Local WebDAV port (optional)")
    p_umount.set_defaults(func=cmd_umount)

    # status
    p_status = sub.add_parser("status", help="Check mount status")
    p_status.set_defaults(func=cmd_status)

    # backup (streamed upload to Google Drive or any rclone remote)
    p_backup = sub.add_parser(
        "backup",
        help="Stream workspace (whole folders preserved) to Google Drive via rclone",
        description=(
            "Stream the Muse workspace to an rclone destination without staging files locally.\n\n"
            "Examples:\n"
            "  muse-drive backup --dest gdrive:MuseDrive/workspace\n"
            "  muse-drive backup --dest gdrive:MuseDrive/docs --src docs\n"
            "  muse-drive backup --dest gdrive:MuseDrive/workspace --sync --dry-run"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_backup.add_argument("--dest", "-o", required=True,
                          help="rclone destination path, e.g. gdrive:MuseDrive/workspace")
    p_backup.add_argument("--src", "-s", default="",
                          help="Workspace subpath to back up (default: entire workspace)")
    p_backup.add_argument("--transfers", "-j", type=int, default=4,
                          help="Parallel file transfers (default: 4)")
    p_backup.add_argument("--sync", action="store_true",
                          help="Mirror destination (deletes remote-only files); default is additive copy")
    p_backup.add_argument("--dry-run", action="store_true", help="Preview what would transfer")
    p_backup.set_defaults(func=cmd_backup)

    # cookies (read the user's own sign-in from a browser, locally)
    p_cookies = sub.add_parser(
        "cookies",
        help="Find your own Muse sign-in in a browser on this computer (no password)",
        description=(
            "Reads the Muse session cookies from a browser you are already signed\n"
            "in with, decrypts them locally, and saves a private cookie jar that\n"
            "only your OS account can read. Nothing is uploaded.\n\n"
            "Examples:\n"
            "  n0t_aMuseD cookies --list\n"
            "  n0t_aMuseD cookies --browser edge\n"
            "  n0t_aMuseD cookies --yes"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_cookies.add_argument("--list", action="store_true",
                           help="Show the browsers found on this machine")
    p_cookies.add_argument("--browser", default=None,
                           help="Pick a browser by name/key (edge, chrome, firefox, brave, ...)")
    p_cookies.add_argument("--dest", default=None,
                           help="Where to save the private jar (default: standard muse-cli path)")
    p_cookies.add_argument("--yes", "-y", action="store_true",
                           help="No questions: newest browser, allow closing it if needed")
    p_cookies.add_argument("--no-verify", action="store_true",
                           help="Skip the live check against the Muse gateway")
    p_cookies.add_argument("--verbose", "-v", action="store_true",
                           help="Show profile folders (for troubleshooting)")
    p_cookies.set_defaults(func=cmd_cookies)

    # destinations
    p_dest = sub.add_parser("destinations",
                            help="List supported backup destinations (Google Drive, OneDrive, ...)")
    p_dest.set_defaults(func=cmd_destinations)

    # mcp (agents)
    p_mcp = sub.add_parser(
        "mcp",
        help="Run the Model Context Protocol server over stdio (for local agents)",
        description=(
            "Exposes the workspace to MCP-capable agents. Read tools are plain;\n"
            "mutations from Muse/Meta agents carry a note from Krampus. Deletes\n"
            "require confirm=true."
        ),
    )
    p_mcp.set_defaults(func=cmd_mcp)

    # api (developer info)
    p_api = sub.add_parser("api", help="Show the local REST API address and token location")
    p_api.set_defaults(func=cmd_api)

    # wizard (one-shot guided setup)
    p_wizard = sub.add_parser(
        "wizard",
        aliases=["setup"],
        help="One-shot guided setup: sign-in check, mount, optional Drive snapshot",
        description=(
            "Interactive setup for first-time users. Explains every permission\n"
            "it asks for (cookies, Windows elevation, Google OAuth) and never\n"
            "uploads anything unless you explicitly say yes.\n\n"
            "Examples:\n"
            "  muse-drive wizard\n"
            "  muse-drive wizard --target Z: --yes\n"
            "  muse-drive wizard --backup-dest gdrive:00-INBOX/MuseWorkspace"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p_wizard.add_argument("target", nargs="?", default=None,
                          help="Mount target (default: M: on Windows, ~/muse-workspace elsewhere)")
    p_wizard.add_argument("--label", "-l", default=DEFAULT_LABEL,
                          help=f'Windows drive label (default: "{DEFAULT_LABEL}")')
    p_wizard.add_argument("--no-elevate", action="store_true",
                          help="Never request administrator rights (Windows)")
    p_wizard.add_argument("--yes", "-y", action="store_true",
                          help="Accept the guided steps automatically (never starts a backup)")
    p_wizard.add_argument("--backup-dest", default=None,
                          help="Also stream a snapshot to this rclone path (default prompt: gdrive:MuseDrive/workspace)")
    p_wizard.set_defaults(func=cmd_wizard)

    # tray (Windows notification area)
    p_tray = sub.add_parser(
        "tray",
        aliases=["tray-icon"],
        help="Run in the Windows notification area (icon near the clock)",
        description=(
            "Puts n0t_aMuseD next to the clock with a menu to open, mount, and\n"
            "unmount your Muse drive. Double-clicking the exe starts this\n"
            "automatically on Windows."
        ),
    )
    p_tray.add_argument("target", nargs="?", default=None,
                        help="Mount target (default: M: on Windows)")
    p_tray.add_argument("--target", "-t", dest="target_opt",
                        help="Mount target path or drive letter")
    p_tray.add_argument("--label", "-l", default=DEFAULT_LABEL,
                        help=f'Windows drive label (default: "{DEFAULT_LABEL}")')
    p_tray.add_argument("--no-mount", action="store_true",
                        help="Show the tray icon without mounting")
    p_tray.add_argument("--no-elevate", action="store_true",
                        help="Never request administrator rights")
    p_tray.set_defaults(func=cmd_tray)

    # internal serve
    p_serve = sub.add_parser("_serve", help="Run the WebDAV daemon (used internally by mount)")
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--port", type=int, default=FALLBACK_PORT)
    p_serve.set_defaults(func=cmd_serve)

    return parser


def main():
    _fix_windowed_stdio()
    parser = build_parser()
    argv = None
    if len(sys.argv) == 1:
        # Double-clicked quiet exe: live in the tray. Launched from a terminal:
        # guide through setup as before.
        if IS_WINDOWS and _windows_created_console_for_us():
            argv = ["tray"]
        elif sys.stdin.isatty():
            argv = ["wizard"]
    args = parser.parse_args(argv)
    if not hasattr(args, "func"):
        parser.print_help()
        sys.exit(1)

    sys.exit(args.func(args) or 0)


if __name__ == "__main__":
    main()
