"""Windows notification-area (system tray) integration - stdlib only.

Puts n0t_aMuseD next to the clock: live status tooltip, mount/unmount,
open the drive, balloon notices. Talks to the shell through
Shell_NotifyIconW via ctypes - no pywin32, no pystray, nothing to install.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import threading
from pathlib import Path

IS_WINDOWS = os.name == "nt"

WM_APP_TRAY = 0x8001
WM_TIMER = 0x0113
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_NULL = 0x0000
WM_RBUTTONUP = 0x0205
WM_LBUTTONDBLCLK = 0x0203

NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
NIIF_INFO, NIIF_WARNING, NIIF_ERROR = 1, 2, 3

MF_STRING, MF_GRAYED, MF_SEPARATOR = 0x0000, 0x0001, 0x0800
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x0002, 0x0100, 0x0080
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10
SM_CXSMICON, SM_CYSMICON = 49, 50
CREATE_NO_WINDOW, CREATE_NEW_CONSOLE = 0x08000000, 0x00000010
ERROR_ALREADY_EXISTS = 183

CMD_OPEN, CMD_STATUS, CMD_MOUNT, CMD_UNMOUNT = 1001, 1002, 1003, 1004
CMD_SETUP, CMD_EXIT, CMD_UNMOUNT_EXIT = 1005, 1006, 1007


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wt.DWORD),
        ("Data2", wt.WORD),
        ("Data3", wt.WORD),
        ("Data4", ctypes.c_byte * 8),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", wt.HICON),
        ("szTip", wt.WCHAR * 128),
        ("dwState", wt.DWORD),
        ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256),
        ("uTimeoutOrVersion", wt.UINT),
        ("szInfoTitle", wt.WCHAR * 64),
        ("dwInfoFlags", wt.DWORD),
        ("guidItem", GUID),
        ("hBalloonIcon", wt.HICON),
    ]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
    ]


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


def icon_path() -> str:
    """The .ico bundled with the package / exe."""
    here = Path(__file__).resolve().parent
    bundle_root = getattr(sys, "_MEIPASS", None)
    if bundle_root:
        bundled = Path(bundle_root) / "muse_drive" / "assets" / "n0t_aMuseD.ico"
        if bundled.is_file():
            return str(bundled)
    return str(here / "assets" / "n0t_aMuseD.ico")


def _self_cmd(args: list[str]) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable] + args
    return [sys.executable, "-m", "muse_drive.cli"] + args


def _daemon_state() -> dict | None:
    from .cli import _is_process_running
    from .server import load_daemon_state

    state = load_daemon_state()
    if not state or not _is_process_running(state.get("pid", 0)):
        return None
    return state


def _responsive(state: dict, timeout: float = 0.4) -> bool:
    from .cli import _http_probe

    return _http_probe(
        state.get("host", "127.0.0.1"), state.get("port", 8844), timeout=timeout
    ) is not None


_mutex_handle = None
_user32 = None
_kernel32 = None
_shell32 = None


def _bind() -> None:
    """Load Win32 with correct 64-bit signatures (default ctypes int truncates HANDLEs)."""
    global _user32, _kernel32, _shell32
    if not IS_WINDOWS or _user32 is not None:
        return
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)

    user32.LoadImageW.restype = wt.HANDLE
    user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
    user32.LoadIconW.restype = wt.HANDLE
    user32.LoadIconW.argtypes = [wt.HINSTANCE, wt.LPCWSTR]
    user32.CreateWindowExW.restype = wt.HWND
    user32.CreateWindowExW.argtypes = [
        wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
    ]
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.CreatePopupMenu.restype = wt.HMENU
    user32.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ctypes.c_size_t, wt.LPCWSTR]
    user32.TrackPopupMenu.restype = ctypes.c_int
    user32.TrackPopupMenu.argtypes = [
        wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.LPVOID,
    ]
    shell32.Shell_NotifyIconW.restype = wt.BOOL
    shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
    user32.SetForegroundWindow.argtypes = [wt.HWND]
    user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.DestroyWindow.argtypes = [wt.HWND]
    user32.DestroyMenu.argtypes = [wt.HMENU]
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.RegisterWindowMessageW.restype = wt.UINT
    user32.RegisterWindowMessageW.argtypes = [wt.LPCWSTR]
    user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, wt.LPVOID]
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    kernel32.GetModuleHandleW.restype = wt.HMODULE
    kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    kernel32.CreateMutexW.restype = wt.HANDLE
    kernel32.CreateMutexW.argtypes = [wt.LPVOID, wt.BOOL, wt.LPCWSTR]

    _user32, _kernel32, _shell32 = user32, kernel32, shell32


class TrayApp:
    def __init__(self, target: str | None = None, label: str = "Muse Drive",
                 no_elevate: bool = False, auto_mount: bool = True):
        self.target = target
        self.label = label
        self.no_elevate = no_elevate
        self.auto_mount = auto_mount
        self.hwnd = None
        self.hicon = None
        self._wndproc = None
        self._busy = False
        self._taskbar_created_id = 0

    # -- plumbing -------------------------------------------------------
    def _load_icon(self):
        cx = _user32.GetSystemMetrics(SM_CXSMICON)
        cy = _user32.GetSystemMetrics(SM_CYSMICON)
        hicon = _user32.LoadImageW(None, icon_path(), IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
        if not hicon:
            hicon = _user32.LoadImageW(None, icon_path(), IMAGE_ICON, 0, 0, LR_LOADFROMFILE)
        if not hicon:
            # IDI_APPLICATION fallback; MAKEINTRESOURCE is an integer pointer.
            hicon = _user32.LoadIconW(None, ctypes.cast(ctypes.c_void_p(32512), wt.LPCWSTR))
        return hicon

    def _tip(self) -> str:
        state = _daemon_state()
        if state is None:
            return "n0t_aMuseD - not mounted (right-click to mount)"
        target = state.get("target") or state.get("drive") or self.target or "M:"
        if _responsive(state):
            return f"n0t_aMuseD - {target} OK"
        return f"n0t_aMuseD - {target} NOT RESPONDING (Unmount, then Mount now)"

    def _nid(self, tip: str, info: tuple[str, str, int] | None = None) -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_APP_TRAY
        nid.hIcon = self.hicon
        nid.szTip = tip[:127]
        if info is not None:
            title, text, flags = info
            nid.uFlags |= NIF_INFO
            nid.szInfoTitle = title[:63]
            nid.szInfo = text[:255]
            nid.dwInfoFlags = flags
            nid.uTimeoutOrVersion = 8000
        return nid

    def _balloon(self, title: str, text: str, flags: int = NIIF_INFO) -> None:
        if not self.hwnd:
            return
        nid = self._nid(self._tip(), (title, text, flags))
        _shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def _refresh_tip(self) -> None:
        if not self.hwnd:
            return
        nid = self._nid(self._tip())
        _shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def _add_icon(self) -> bool:
        nid = self._nid(self._tip())
        return bool(_shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))

    def _delete_icon(self) -> None:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self.hwnd
        nid.uID = 1
        _shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))

    # -- actions --------------------------------------------------------
    def _spawn_cli(self, args: list[str], balloon_ok: str, balloon_fail: str) -> None:
        if self._busy:
            self._balloon("n0t_aMuseD", "Still working on the previous request...", NIIF_WARNING)
            return
        self._busy = True

        def work():
            ok = False
            detail = ""
            try:
                res = subprocess.run(
                    _self_cmd(args),
                    capture_output=True,
                    text=True,
                    timeout=900,
                    creationflags=CREATE_NO_WINDOW,
                )
                ok = res.returncode == 0
                lines = (res.stderr or res.stdout).strip().splitlines()
                detail = lines[-1] if lines else ""
            except Exception as exc:  # noqa: BLE001 - surface anything to the balloon
                detail = str(exc)
            finally:
                self._busy = False
            if ok:
                self._balloon("n0t_aMuseD", f"{balloon_ok}\n{detail}".strip(), NIIF_INFO)
            else:
                self._balloon("n0t_aMuseD", f"{balloon_fail}\n{detail}".strip(), NIIF_ERROR)
            self._refresh_tip()

        threading.Thread(target=work, daemon=True).start()

    def _mount_args(self) -> list[str]:
        args = ["mount"]
        if self.target:
            args.append(self.target)
        args += ["--label", self.label]
        if self.no_elevate:
            args.append("--no-elevate")
        return args

    def _open_drive(self) -> None:
        state = _daemon_state()
        target = (state or {}).get("target") or (state or {}).get("drive") or self.target or "M:"
        try:
            if len(target) == 2 and target[1] == ":":
                os.startfile(target + "\\")  # noqa: S606 - Explorer on user's own drive
            else:
                subprocess.Popen(["explorer", target], creationflags=CREATE_NO_WINDOW)
        except OSError as exc:
            self._balloon("n0t_aMuseD", f"Could not open {target}: {exc}", NIIF_ERROR)

    def _run_setup(self) -> None:
        try:
            subprocess.Popen(_self_cmd(["wizard"]), creationflags=CREATE_NEW_CONSOLE)
        except OSError as exc:
            self._balloon("n0t_aMuseD", f"Could not start setup: {exc}", NIIF_ERROR)

    def _unmount_and_exit(self) -> None:
        if self._busy:
            return
        self._busy = True

        def work():
            try:
                subprocess.run(_self_cmd(["umount"]), capture_output=True, timeout=120,
                               creationflags=CREATE_NO_WINDOW)
            except Exception:  # noqa: BLE001 - exiting anyway
                pass
            finally:
                self._busy = False
            if self.hwnd:
                _user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)

        threading.Thread(target=work, daemon=True).start()

    def _status_balloon(self) -> None:
        state = _daemon_state()
        if state is None:
            self._balloon("n0t_aMuseD", "Not mounted. Right-click > Mount now.", NIIF_INFO)
            return
        target = state.get("target") or state.get("drive") or "M:"
        ok = _responsive(state)
        text = f"{target} on {state.get('host', '127.0.0.1')}:{state.get('port', 8844)}\n"
        text += "WebDAV: OK" if ok else "WebDAV: NOT RESPONDING - Unmount, then Mount now"
        self._balloon("n0t_aMuseD", text, NIIF_INFO if ok else NIIF_WARNING)

    def _show_menu(self) -> None:
        state = _daemon_state()
        mounted = state is not None
        target = (state or {}).get("target") or (state or {}).get("drive") or self.target or "M:"
        idle = not self._busy

        menu = _user32.CreatePopupMenu()
        if not menu:
            return
        try:
            _user32.AppendMenuW(menu, MF_STRING | (0 if mounted else MF_GRAYED), CMD_OPEN,
                                f"Open {target}")
            _user32.AppendMenuW(menu, MF_STRING, CMD_STATUS, "Status")
            _user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            _user32.AppendMenuW(menu, MF_STRING | (MF_GRAYED if mounted or not idle else 0),
                                CMD_MOUNT, "Mount now")
            _user32.AppendMenuW(menu, MF_STRING | (0 if mounted and idle else MF_GRAYED),
                                CMD_UNMOUNT, "Unmount")
            _user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            _user32.AppendMenuW(menu, MF_STRING, CMD_SETUP, "Set up / fix sign-in...")
            _user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            _user32.AppendMenuW(menu, MF_STRING, CMD_EXIT, "Exit tray (drive stays mounted)")
            _user32.AppendMenuW(menu, MF_STRING | (MF_GRAYED if not idle else 0),
                                CMD_UNMOUNT_EXIT, "Unmount & exit")

            pt = wt.POINT()
            _user32.GetCursorPos(ctypes.byref(pt))
            _user32.SetForegroundWindow(self.hwnd)
            cmd = _user32.TrackPopupMenu(
                menu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
                pt.x, pt.y, 0, self.hwnd, None,
            )
            _user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        finally:
            _user32.DestroyMenu(menu)

        if cmd == CMD_OPEN:
            self._open_drive()
        elif cmd == CMD_STATUS:
            self._status_balloon()
        elif cmd == CMD_MOUNT:
            self._spawn_cli(self._mount_args(), "Mounted.", "Mount failed.")
        elif cmd == CMD_UNMOUNT:
            self._spawn_cli(["umount"], "Unmounted.", "Unmount failed.")
        elif cmd == CMD_SETUP:
            self._run_setup()
        elif cmd == CMD_EXIT:
            _user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
        elif cmd == CMD_UNMOUNT_EXIT:
            self._unmount_and_exit()

    # -- window proc / loop ---------------------------------------------
    def _on_message(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_APP_TRAY:
                if lparam == WM_RBUTTONUP:
                    self._show_menu()
                elif lparam == WM_LBUTTONDBLCLK:
                    self._open_drive()
                return 0
            if msg == WM_TIMER:
                self._refresh_tip()
                return 0
            if msg == WM_CLOSE:
                _user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                self._delete_icon()
                _user32.PostQuitMessage(0)
                return 0
            if self._taskbar_created_id and msg == self._taskbar_created_id:
                self._add_icon()
                return 0
        except Exception:  # noqa: BLE001 - never break the message pump
            pass
        return _user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def run(self) -> int:
        if not IS_WINDOWS:
            print(
                "The tray icon is a Windows feature. On Linux/macOS the drive mounts\n"
                "like any other volume; keep the terminal open while it runs.",
                file=sys.stderr,
            )
            return 1
        _bind()

        global _mutex_handle
        _mutex_handle = _kernel32.CreateMutexW(None, False, "Local\\n0t_aMuseD.Tray")
        if ctypes.get_last_error() == ERROR_ALREADY_EXISTS:
            print("n0t_aMuseD is already running in the tray.", file=sys.stderr)
            return 0

        self.hicon = self._load_icon()
        self._wndproc = WNDPROC(self._on_message)
        wc = WNDCLASSW()
        wc.lpfnWndProc = ctypes.cast(self._wndproc, ctypes.c_void_p)
        wc.hInstance = _kernel32.GetModuleHandleW(None)
        wc.hIcon = self.hicon
        wc.lpszClassName = f"n0t_aMuseD.TrayClass.{os.getpid()}"
        if not _user32.RegisterClassW(ctypes.byref(wc)):
            print(f"Could not register tray window class (error {ctypes.get_last_error()}).",
                  file=sys.stderr)
            return 1

        self.hwnd = _user32.CreateWindowExW(
            0, wc.lpszClassName, "n0t_aMuseD", 0,
            0, 0, 0, 0, None, None, wc.hInstance, None,
        )
        if not self.hwnd:
            print(f"Could not create tray window (error {ctypes.get_last_error()}).", file=sys.stderr)
            return 1

        self._taskbar_created_id = _user32.RegisterWindowMessageW("TaskbarCreated")
        if not self._add_icon():
            print("Windows did not accept the tray icon (Shell_NotifyIcon failed).", file=sys.stderr)
            return 1

        _user32.SetTimer(self.hwnd, 1, 5000, None)
        self._balloon("n0t_aMuseD", "Running in the tray. Double-click to open your Muse drive.")

        if self.auto_mount and _daemon_state() is None:
            self._spawn_cli(self._mount_args(), "Mounted. Double-click the tray icon.",
                            "Mount failed (right-click for status).")

        msg = wt.MSG()
        try:
            while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                _user32.TranslateMessage(ctypes.byref(msg))
                _user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            self._delete_icon()
        return 0


def run(target: str | None = None, label: str = "Muse Drive",
        no_elevate: bool = False, auto_mount: bool = True) -> int:
    return TrayApp(target=target, label=label, no_elevate=no_elevate,
                   auto_mount=auto_mount).run()
