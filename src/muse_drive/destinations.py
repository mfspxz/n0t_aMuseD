"""Pretty names for the storage ecosystems people actually use.

Every entry is an rclone backend.  n0t_aMuseD never talks to these services
itself; rclone does, with the user's own account and consent.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Destination:
    key: str
    label: str
    remote: str            # rclone remote name the wizard suggests
    backend: str           # rclone backend type
    hint: str              # one plain-language line for the wizard
    mail: str = ""         # related mail ecosystem, if any


DESTINATIONS: list[Destination] = [
    Destination("gdrive", "Google Drive", "gdrive", "drive",
                "Works with Gmail accounts. Google asks for consent in your browser.",
                mail="Gmail"),
    Destination("onedrive", "Microsoft OneDrive", "onedrive", "onedrive",
                "Works with Outlook.com and Microsoft 365 accounts.",
                mail="Outlook / Microsoft 365"),
    Destination("dropbox", "Dropbox", "dropbox", "dropbox",
                "Sign in through rclone's browser page."),
    Destination("box", "Box", "box", "box",
                "Sign in through rclone's browser page."),
    Destination("pcloud", "pCloud", "pcloud", "pcloud",
                "Username/password or token; rclone stores it locally."),
    Destination("mega", "MEGA", "mega", "mega",
                "E-mail + password; rclone keeps the session locally."),
    Destination("icloud", "iCloud Drive", "iclouddrive", "iclouddrive",
                "Apple ID sign-in through rclone; works best on macOS.",
                mail="iCloud Mail"),
    Destination("protondrive", "Proton Drive", "protondrive", "protondrive",
                "Proton e-mail account; rclone keeps the session locally.",
                mail="Proton Mail"),
    Destination("s3", "Amazon S3 / any S3-compatible", "s3", "s3",
                "AWS, Backblaze B2, Cloudflare R2, MinIO, Wasabi... one dialog."),
    Destination("webdav", "WebDAV / Nextcloud / ownCloud", "webdav", "webdav",
                "Nextcloud, ownCloud, Fastmail Files, mailbox.org Files.",
                mail="Fastmail / mailbox.org"),
    Destination("sftp", "SFTP/SSH server", "sftp", "sftp",
                "Any server you can SSH into; your own keys or password."),
    Destination("ftp", "FTP / FTPS server", "ftp", "ftp",
                "Older NAS boxes and hosting plans."),
]

BY_KEY = {d.key: d for d in DESTINATIONS}

ALIASES = {
    "google": "gdrive", "google-drive": "gdrive", "microsoft": "onedrive",
    "outlook": "onedrive", "m365": "onedrive", "office365": "onedrive",
    "apple": "icloud", "icloud-drive": "icloud", "proton": "protondrive",
    "nextcloud": "webdav", "owncloud": "webdav", "fastmail": "webdav",
    "s3-compatible": "s3", "b2": "s3", "r2": "s3", "wasabi": "s3",
}


def resolve(name: str) -> Destination | None:
    key = name.strip().lower()
    key = ALIASES.get(key, key)
    return BY_KEY.get(key)


def default_path(dest: Destination) -> str:
    """Sensible default folder inside the remote."""
    if dest.key in ("webdav", "sftp", "ftp"):
        return f"{dest.remote}:muse-workspace"
    return f"{dest.remote}:n0t-aMused/workspace"


def menu_lines() -> list[str]:
    lines = []
    for i, d in enumerate(DESTINATIONS, 1):
        mail = f"  ({d.mail})" if d.mail else ""
        lines.append(f"  {i:2}. {d.label}{mail} - {d.hint}")
    return lines


def by_number(n: int) -> Destination | None:
    if 1 <= n <= len(DESTINATIONS):
        return DESTINATIONS[n - 1]
    return None
