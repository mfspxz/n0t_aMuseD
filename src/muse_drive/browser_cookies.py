"""Import the user's *own* Muse sign-in from their browser. Locally. Read-only.

Guarantees enforced here:
  - We only ever look at cookies for the Muse domains.
  - Values are never printed, logged, or stored anywhere except the private
    jar file the user already expects (mode 0600) on this machine.
  - Nothing is uploaded; the only network traffic is the browser talking to
    the Muse gateway later.

Chromium notes: since v127 an app-bound key (v20 prefix) encrypts cookies in a
way that cannot be decrypted offline, and recent builds hold an exclusive lock
on the cookie database while running.  Both are handled by asking the browser
itself through the DevTools protocol, against a private copy of the profile.
"""
from __future__ import annotations

import glob
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field

from . import _aes

IS_WINDOWS = sys.platform == "win32"
_NO_WINDOW = 0x08000000 if IS_WINDOWS else 0  # keep console children silent
IS_MAC = sys.platform == "darwin"

MUSE_HOSTS = ("muse.ai", "metaai", "metaaivm")

CHROMIUM_VENDORS = [
    # (key, display name, relative user-data path per OS, process names)
    ("edge", "Microsoft Edge",
     {"win": r"Microsoft\Edge\User Data", "mac": "Microsoft Edge",
      "linux": "microsoft-edge"},
     ["msedge.exe", "msedge"]),
    ("chrome", "Google Chrome",
     {"win": r"Google\Chrome\User Data", "mac": "Google/Chrome",
      "linux": "google-chrome"},
     ["chrome.exe", "chrome"]),
    ("chromium", "Chromium",
     {"win": r"Chromium\User Data", "mac": "Chromium",
      "linux": "chromium"},
     ["chromium.exe", "chromium"]),
    ("brave", "Brave",
     {"win": r"BraveSoftware\Brave-Browser\User Data", "mac": "BraveSoftware/Brave-Browser",
      "linux": "BraveSoftware/Brave-Browser"},
     ["brave.exe", "brave"]),
    ("vivaldi", "Vivaldi",
     {"win": r"Vivaldi\User Data", "mac": "Vivaldi",
      "linux": "vivaldi"},
     ["vivaldi.exe", "vivaldi"]),
    ("opera", "Opera",
     {"win": r"Opera Software\Opera Stable", "mac": "com.operasoftware.Opera",
      "linux": "opera"},
     ["opera.exe", "opera"]),
]

FIREFOX_PROFILES = {"win": [r"Mozilla\Firefox\Profiles"],
                    "mac": ["Firefox/Profiles"],
                    "linux": ["mozilla/firefox"]}

SAFARI_COOKIES = ["Library/Cookies/Cookies.binarycookies",
                  "Library/Containers/com.apple.Safari/Data/Library/Cookies/Cookies.binarycookies"]


class BrowserLocked(Exception):
    """The cookie database is exclusively locked by a running browser."""

    def __init__(self, profile: "Profile | None" = None) -> None:
        super().__init__("cookie database is locked by a running browser")
        self.profile = profile


class NoCookiesFound(Exception):
    pass


@dataclass
class Profile:
    key: str
    label: str
    kind: str                 # chromium | firefox | safari
    path: str                 # the working dir (profile) we read from
    user_data_root: str = ""  # where Local State lives (chromium)
    exe_names: list[str] = field(default_factory=list)
    mtime: float = 0.0

    def cookie_db(self) -> str:
        if self.kind == "firefox":
            return os.path.join(self.path, "cookies.sqlite")
        return os.path.join(self.path, "Network", "Cookies")

    def describe(self) -> str:
        return f"{self.label} ({os.path.basename(self.path) or self.path})"


# --- discovery --------------------------------------------------------------

def _os_key() -> str:
    return "win" if IS_WINDOWS else ("mac" if IS_MAC else "linux")


def _chromium_roots() -> dict[str, str]:
    home = os.path.expanduser("~")
    if IS_WINDOWS:
        base_local = os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
        base_roam = os.environ.get("APPDATA", os.path.join(home, "AppData", "Roaming"))
        return {"local": base_local, "roam": base_roam}
    if IS_MAC:
        return {"local": os.path.join(home, "Library", "Application Support"),
                "roam": os.path.join(home, "Library", "Application Support")}
    return {"local": os.path.join(home, ".config"), "roam": os.path.join(home, ".config")}


def _running_processes(names: list[str]) -> bool:
    wanted = {n.lower() for n in names}
    try:
        if IS_WINDOWS:
            out = subprocess.run(["tasklist"], capture_output=True, text=True,
                                 timeout=10, creationflags=_NO_WINDOW).stdout
            for line in out.splitlines():
                parts = line.split()
                if parts and parts[0].strip('"').lower() in wanted:
                    return True
            return False
        out = subprocess.run(["ps", "-A", "-o", "comm="], capture_output=True,
                             text=True, timeout=10).stdout.lower()
        return bool(wanted & set(out.split()))
    except Exception:
        return False


def discover_profiles() -> list[Profile]:
    """All browser profiles on this machine that hold a cookie store."""
    roots = _chromium_roots()
    ok = _os_key()
    found: list[Profile] = []

    for key, label, paths, procs in CHROMIUM_VENDORS:
        rel = paths[ok]
        base = roots["roam"] if (ok == "win" and key == "opera") else roots["local"]
        root = os.path.join(base, rel)
        if not os.path.isdir(root):
            continue
        is_flat = key == "opera"  # Opera keeps cookies directly under the root
        profiles = [root] if is_flat else \
            [p for p in glob.glob(os.path.join(root, "*"))
             if os.path.isdir(p) and (os.path.basename(p) == "Default"
                                      or os.path.basename(p).startswith("Profile "))]
        for prof_dir in profiles:
            db = os.path.join(prof_dir, "Network", "Cookies")
            if not os.path.isfile(db):
                continue
            found.append(Profile(key, label, "chromium", prof_dir,
                                 user_data_root=root, exe_names=procs,
                                 mtime=os.path.getmtime(db)))

    home = os.path.expanduser("~")
    for rel_root in FIREFOX_PROFILES[ok]:
        base = os.path.join(home, rel_root) if ok != "linux" \
            else os.path.join(home, ".mozilla", "firefox")
        if not os.path.isdir(base):
            continue
        for prof_dir in glob.glob(os.path.join(base, "*")):
            db = os.path.join(prof_dir, "cookies.sqlite")
            if os.path.isfile(db):
                found.append(Profile("firefox", "Mozilla Firefox", "firefox",
                                     prof_dir, exe_names=["firefox.exe", "firefox"],
                                     mtime=os.path.getmtime(db)))

    if IS_MAC:
        for rel in SAFARI_COOKIES:
            p = os.path.join(home, rel)
            if os.path.isfile(p):
                found.append(Profile("safari", "Safari", "safari",
                                     os.path.dirname(p), exe_names=["Safari"],
                                     mtime=os.path.getmtime(p)))

    return sorted(found, key=lambda p: p.mtime, reverse=True)


def is_running(profile: Profile) -> bool:
    return _running_processes(profile.exe_names)


# --- safe reading ------------------------------------------------------------

def read_shared_bytes(path: str) -> bytes:
    """Read a file even when another process holds it, using share-all.

    Fails with BrowserLocked if the holder denies every share mode
    (Chromium's app-bound cookie lock).
    """
    if not IS_WINDOWS:
        with open(path, "rb") as fh:
            return fh.read()
    import ctypes
    import ctypes.wintypes as wt

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = wt.HANDLE
    k.CreateFileW.argtypes = [wt.LPCWSTR, wt.DWORD, wt.DWORD, wt.LPVOID,
                              wt.DWORD, wt.DWORD, wt.HANDLE]
    k.ReadFile.argtypes = [wt.HANDLE, wt.LPVOID, wt.DWORD,
                           ctypes.POINTER(wt.DWORD), wt.LPVOID]
    h = k.CreateFileW(path, 0x80000000, 0x7, None, 3, 0x02000000, None)
    if h == wt.HANDLE(-1).value or h is None:
        err = ctypes.get_last_error()
        if err in (32, 5):  # sharing violation / access denied
            raise BrowserLocked(path)
        raise OSError(err, f"CreateFileW failed for {path}")
    try:
        out = bytearray()
        buf = ctypes.create_string_buffer(1 << 20)
        n = wt.DWORD()
        while k.ReadFile(h, buf, len(buf), ctypes.byref(n), None):
            if n.value == 0:
                break
            out += buf.raw[:n.value]
        return bytes(out)
    finally:
        k.CloseHandle(h)


def _snapshot_sqlite(db_path: str, suffix: str = "") -> str:
    """Copy a SQLite DB (plus wal/shm) into a temp file and return its path."""
    tmpdir = tempfile.mkdtemp(prefix="n0t-aMused-")
    target = os.path.join(tmpdir, "db" + suffix)
    with open(target, "wb") as fh:
        fh.write(read_shared_bytes(db_path))
    for ext in ("-wal", "-shm"):
        src = db_path + ext
        if os.path.exists(src):
            try:
                with open(target + ext, "wb") as fh:
                    fh.write(read_shared_bytes(src))
            except (BrowserLocked, OSError):
                pass
    return target


# --- chromium keys + decryption ----------------------------------------------

def _chromium_local_state(profile: Profile) -> dict:
    path = os.path.join(profile.user_data_root or profile.path, "Local State")
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _chromium_key(profile: Profile) -> bytes | None:
    if IS_WINDOWS:
        state = _chromium_local_state(profile)
        enc = (state.get("os_crypt") or {}).get("encrypted_key")
        if not enc:
            return None
        return _aes.chromium_key_windows(enc)
    if IS_MAC:
        security_names = {
            "edge": "Microsoft Edge Safe Storage",
            "chrome": "Chrome Safe Storage",
            "chromium": "Chromium Safe Storage",
            "brave": "Brave Safe Storage",
            "vivaldi": "Vivaldi Safe Storage",
            "opera": "Opera Safe Storage",
        }
        service = security_names.get(profile.key, "Chrome Safe Storage")
        try:
            pw = subprocess.run(["security", "find-generic-password", "-w",
                                 "-s", service],
                                capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception:
            pw = ""
        return _aes.chromium_key_posix(pw.encode() or b"", 1003)
    # Linux: try the freedesktop keyring, then every documented fallback
    app = {"edge": "microsoft-edge", "chrome": "chrome", "chromium": "chromium",
           "brave": "brave", "vivaldi": "vivaldi", "opera": "opera"}.get(profile.key, "chrome")
    pw = ""
    try:
        pw = subprocess.run(["secret-tool", "lookup", "application", app],
                            capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        pass
    return _aes.chromium_key_posix(pw.encode() if pw else b"peanuts", 1)


def _wants(host: str) -> bool:
    h = host.lower().lstrip(".")
    return any(m in h for m in MUSE_HOSTS)


def extract_chromium(profile: Profile) -> tuple[list[dict], list[str]]:
    """Return (cookies, undecryptable_v20_names). Raises BrowserLocked."""
    db = _snapshot_sqlite(profile.cookie_db())
    key = _chromium_key(profile)
    cookies: list[dict] = []
    v20: list[str] = []
    try:
        conn = sqlite3.connect(db)
        rows = conn.execute(
            "select host_key, name, value, encrypted_value, path, expires_utc,"
            " is_secure, is_httponly from cookies"
        ).fetchall()
        conn.close()
    finally:
        shutil.rmtree(os.path.dirname(db), ignore_errors=True)
    for host, name, value, enc, path, exp, secure, httponly in rows:
        if not _wants(host):
            continue
        if value:
            cookies.append(_cookie(host, name, value, path, exp, secure, httponly))
            continue
        if not enc or key is None:
            continue
        try:
            cookies.append(_cookie(host, name, _aes.chromium_decrypt(enc, key, host),
                                   path, exp, secure, httponly))
        except _aes.InvalidTag:
            v20.append(name)
        except (ValueError, UnicodeDecodeError):
            # Undecodable offline (wrong layout or app-bound); CDP can do it.
            v20.append(name)
    return cookies, v20


def _cookie(host, name, value, path, exp, secure, httponly) -> dict:
    # Chromium stores expiry as microseconds since 1601-01-01.
    expires = int(exp / 1_000_000 - 11644473600) if exp and exp > 0 else 0
    return {"domain": host, "name": name, "value": value, "path": path or "/",
            "expires": expires, "secure": bool(secure), "httponly": bool(httponly)}


def extract_firefox(profile: Profile) -> list[dict]:
    db = _snapshot_sqlite(profile.cookie_db())
    try:
        conn = sqlite3.connect(db)
        rows = conn.execute(
            "select host, name, value, path, expiry, isSecure, isHttpOnly"
            " from moz_cookies"
        ).fetchall()
        conn.close()
    finally:
        shutil.rmtree(os.path.dirname(db), ignore_errors=True)
    out = []
    for host, name, value, path, exp, secure, httponly in rows:
        if _wants(host):
            out.append({"domain": host, "name": name, "value": value,
                        "path": path or "/", "expires": int(exp or 0),
                        "secure": bool(secure), "httponly": bool(httponly)})
    return out


def extract_safari(profile: Profile) -> list[dict]:
    """Best-effort parser for Apple's binarycookies container."""
    import struct

    raw = read_shared_bytes(os.path.join(profile.path, "Cookies.binarycookies"))
    if raw[:4] != b"cook":
        raise NoCookiesFound("not a binarycookies file")
    pages_n = struct.unpack(">I", raw[4:8])[0]
    sizes = [struct.unpack(">I", raw[8 + 4 * i:12 + 4 * i])[0] for i in range(pages_n)]
    off = 8 + 4 * pages_n
    cookies = []
    for size in sizes:
        page = raw[off:off + size]
        off += size
        n = struct.unpack("<I", page[4:8])[0]
        for i in range(n):
            rec_off = struct.unpack("<I", page[8 + 4 * i:12 + 4 * i])[0]
            rec = page[rec_off:]
            rec_size = struct.unpack("<I", rec[0:4])[0]
            flags = struct.unpack("<I", rec[8:12])[0]
            if rec_size < 56 or rec_size > len(rec):
                continue
            exp8 = struct.unpack("<d", rec[16:24])[0]
            noff, nameoff, pathoff, valoff = struct.unpack("<IIII", rec[32:48])
            try:
                domain = rec[noff:rec.index(b"\0", noff)].decode("utf-8", "replace")
                name = rec[nameoff:rec.index(b"\0", nameoff)].decode("utf-8", "replace")
                path = rec[pathoff:rec.index(b"\0", pathoff)].decode("utf-8", "replace")
                value = rec[valoff:rec.index(b"\0", valoff)].decode("utf-8", "replace")
            except ValueError:
                continue
            if _wants(domain):
                cookies.append({"domain": domain, "name": name, "value": value,
                                "path": path or "/",
                                "expires": int(exp8 + 978307200) if exp8 else 0,
                                "secure": bool(flags & 1), "httponly": bool(flags & 4)})
    return cookies


# --- DevTools fallback (app-bound / locked database) --------------------------

def _copy_private_profile(profile: Profile, dest_root: str) -> str:
    """Copy just enough of a Chromium profile for the browser to decrypt v20."""
    user_root = profile.user_data_root or profile.path
    dest_root_real = os.path.join(dest_root, "User Data")
    os.makedirs(dest_root_real, exist_ok=True)
    state = os.path.join(user_root, "Local State")
    if os.path.exists(state):
        shutil.copy2(state, os.path.join(dest_root_real, "Local State"))
    rel = os.path.relpath(profile.path, user_root)
    dest_prof = os.path.join(dest_root_real, rel) if not rel.startswith("..") \
        else os.path.join(dest_root_real, "Default")
    os.makedirs(os.path.join(dest_prof, "Network"), exist_ok=True)
    for ext in ("", "-wal", "-shm"):
        src = profile.cookie_db() + ext
        if os.path.exists(src):
            try:
                data = read_shared_bytes(src)
                with open(os.path.join(dest_prof, "Network", "Cookies" + ext), "wb") as fh:
                    fh.write(data)
            except BrowserLocked:
                pass
    for extra in ("Preferences", "Secure Preferences"):
        src = os.path.join(profile.path, extra)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(dest_prof, extra))
    return dest_root_real


def _find_exe(profile: Profile) -> str | None:
    if IS_WINDOWS:
        candidates = {
            "edge": [r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                     r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"],
            "chrome": [r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                       r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"],
            "brave": [r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"],
            "vivaldi": [r"C:\Program Files\Vivaldi\Application\vivaldi.exe",
                        os.path.expandvars(r"%LOCALAPPDATA%\Vivaldi\Application\vivaldi.exe")],
            "opera": [os.path.expandvars(r"%LOCALAPPDATA%\Programs\Opera\opera.exe")],
        }
        for p in candidates.get(profile.key, []):
            if os.path.isfile(p):
                return p
        return None
    if IS_MAC:
        app = {"edge": "Microsoft Edge", "chrome": "Google Chrome",
               "chromium": "Chromium", "brave": "Brave Browser",
               "vivaldi": "Vivaldi", "opera": "Opera"}.get(profile.key)
        if app and os.path.isdir(f"/Applications/{app}.app"):
            return f"/Applications/{app}.app/Contents/MacOS/{app.split()[0]}"
        return None
    for name in {"edge": "microsoft-edge", "chrome": "google-chrome",
                 "chromium": "chromium", "brave": "brave-browser",
                 "vivaldi": "vivaldi", "opera": "opera"}.get(profile.key, "").split():
        p = shutil.which(name)
        if p:
            return p
    return None


def extract_chromium_via_cdp(profile: Profile) -> list[dict]:
    """Launch a private copy of the profile and let Chromium decrypt v20."""
    from . import _cdp

    exe = _find_exe(profile)
    if not exe:
        raise NoCookiesFound(f"cannot find the {profile.label} executable")
    tmp = tempfile.mkdtemp(prefix="n0t-aMused-cdp-")
    try:
        user_root = _copy_private_profile(profile, tmp)
        last_err: Exception | None = None
        for headless in (True, False):
            try:
                raw = _cdp.cookies_via_launch(exe, user_root, headless=headless)
            except _cdp.CDPError as exc:
                last_err = exc
                continue
            out = []
            for c in raw:
                if _wants(c.get("domain", "")):
                    out.append({"domain": c["domain"], "name": c["name"],
                                "value": c.get("value", ""),
                                "path": c.get("path", "/"),
                                "expires": int(c.get("expires") or 0),
                                "secure": bool(c.get("secure")),
                                "httponly": bool(c.get("httpOnly"))})
            return out
        raise NoCookiesFound(f"DevTools fallback failed: {last_err}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --- jar writing -------------------------------------------------------------

def write_netscape_jar(cookies: list[dict], dest: str) -> str:
    """Write a Netscape cookies.txt with owner-only permissions.

    Written to a sibling temp file and atomically renamed, so a failed or
    corrupt import can never clobber a working jar.
    """
    lines = ["# Netscape HTTP Cookie File",
             "# Imported by n0t_aMuseD from your own browser, on this machine."]
    for c in cookies:
        domain = c["domain"]
        include_sub = "TRUE" if domain.startswith(".") else "FALSE"
        expires = c.get("expires") or 0
        lines.append("\t".join([domain, include_sub, c.get("path", "/"),
                                "TRUE" if c.get("secure") else "FALSE",
                                str(expires), c["name"], c["value"]]))
    os.makedirs(os.path.dirname(os.path.abspath(dest)), exist_ok=True)
    dest = str(dest)
    tmp = dest + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")
    os.replace(tmp, dest)
    try:
        os.chmod(dest, 0o600)
    except OSError:
        pass
    return dest


# --- high level --------------------------------------------------------------

@dataclass
class ImportResult:
    profile: Profile
    cookie_count: int
    jar_path: str
    used_cdp: bool = False
    skipped_v20: list[str] = field(default_factory=list)


def import_from_profile(profile: Profile, dest: str | None = None) -> ImportResult:
    """Extract Muse cookies from one profile and write the private jar.

    Raises BrowserLocked when the browser must be closed first (caller asks
    the user, closes, and calls again).
    """
    dest = dest or default_jar_path()
    used_cdp = False
    if profile.kind == "firefox":
        cookies = extract_firefox(profile)
        skipped: list[str] = []
    elif profile.kind == "safari":
        cookies = extract_safari(profile)
        skipped = []
    else:
        try:
            cookies, skipped = extract_chromium(profile)
        except BrowserLocked as exc:
            exc.profile = profile
            raise
        if skipped:
            used_cdp = True
            cdp_cookies = extract_chromium_via_cdp(profile)
            seen = {(c["domain"], c["name"]) for c in cookies}
            cookies += [c for c in cdp_cookies if (c["domain"], c["name"]) not in seen]
            skipped = []
    if not cookies:
        raise NoCookiesFound(
            f"No signed-in Muse cookies were found in {profile.describe()}. "
            "Sign in at https://muse.ai in this browser first."
        )
    write_netscape_jar(cookies, dest)
    return ImportResult(profile, len(cookies), dest, used_cdp, skipped)


def default_jar_path() -> str:
    from .client import get_default_cookies_path

    return get_default_cookies_path()


def close_browser(profile: Profile) -> bool:
    """Ask a browser to exit gracefully (used only with explicit consent)."""
    if not is_running(profile):
        return True
    try:
        if IS_WINDOWS:
            for name in profile.exe_names:
                subprocess.run(["taskkill", "/IM", name], capture_output=True, timeout=20,
                               creationflags=_NO_WINDOW)
        else:
            subprocess.run(["pkill", "-x", profile.exe_names[-1]],
                           capture_output=True, timeout=20)
    except Exception:
        return False
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if not is_running(profile):
            return True
        time.sleep(0.5)
    return not is_running(profile)
