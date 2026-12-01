"""WebDAV server runner using WsgiDAV and cheroot."""
import json
import os
import signal
import sys
import time
from pathlib import Path
from typing import Any

from cheroot import wsgi
from wsgidav.wsgidav_app import WsgiDAVApp

from .client import MuseWorkspaceClient
from .dav_provider import MuseDAVProvider
from .logger import log, setup_logging


def get_state_dir() -> Path:
    base = Path.home() / ".config" / "muse-drive"
    base.mkdir(parents=True, exist_ok=True)
    return base


def get_state_file() -> Path:
    return get_state_dir() / "daemon_state.json"


def save_daemon_state(data: dict[str, Any]):
    get_state_file().write_text(json.dumps(data, indent=2))


def load_daemon_state() -> dict[str, Any] | None:
    sf = get_state_file()
    if sf.is_file():
        try:
            return json.loads(sf.read_text())
        except Exception:
            return None
    return None


def clear_daemon_state():
    sf = get_state_file()
    if sf.is_file():
        sf.unlink()


DEFAULT_PORT = 8844
LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost"}


def require_loopback(host: str) -> str:
    """The WebDAV provider is anonymous, so the listener must stay on loopback."""
    h = (host or "").strip().lower()
    if h not in LOOPBACK_HOSTS:
        raise ValueError(
            f"refusing to bind '{host}': n0t_aMuseD has no WebDAV authentication, "
            "so it only listens on loopback (127.0.0.1, ::1 or localhost)"
        )
    return h


def create_app(client: MuseWorkspaceClient, host: str = "127.0.0.1", port: int = DEFAULT_PORT) -> WsgiDAVApp:
    host = require_loopback(host)
    provider = MuseDAVProvider(client)
    config = {
        "host": host,
        "port": port,
        "mount_path": "",
        "provider_mapping": {"/": provider},
        "http_authenticator": {
            "domain": "Muse Drive",
            "accept_basic": True,
            "accept_digest": False,
            "default_to_digest": False,
        },
        "simple_dc": {
            "user_mapping": {"*": True},  # Allow anonymous access on localhost
        },
        "verbose": 1,
        "hotfixes": {
            "emulate_win32_lastmod": True,
            "re_encode_path_info": True,
        },
    }
    return WsgiDAVApp(config)


def start_server(host: str, port: int, client: MuseWorkspaceClient):
    setup_logging()
    host = require_loopback(host)
    app = create_app(client, host=host, port=port)
    from .api import ApiApp

    app = ApiApp(app, client, host=host, port=port)
    # Backups run 8 checkers + 4 transfers against this listener; the Windows
    # redirector needs threads too, so a small pool starves the whole daemon.
    server = wsgi.Server(bind_addr=(host, port), wsgi_app=app, numthreads=32)
    log(f"Muse WebDAV server running at http://{host}:{port}/ (API at /api/v1)")
    print(f"Muse WebDAV server running at http://{host}:{port}/")
    print(f"Local API + developer page: http://{host}:{port}/developer (loopback only)")
    try:
        server.start()
    except (KeyboardInterrupt, SystemExit):
        server.stop()
    except Exception as e:
        log(f"WebDAV server encountered error: {e}", level="ERROR")
        raise
