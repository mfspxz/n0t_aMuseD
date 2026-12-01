![n0t_aMuseD — your Muse files, on your computer](docs/assets/banner.jpg)

# n0t_aMuseD

**Your Muse files, on your computer.**

![License: Unlicense](https://img.shields.io/badge/license-Unlicense-black)
![Tests: 96 passing](https://img.shields.io/badge/tests-105_passing-success)
![Platforms: Windows, Linux, macOS](https://img.shields.io/badge/platforms-Windows_%7C_Linux_%7C_macOS-blue)
![No telemetry](https://img.shields.io/badge/telemetry-none-brightgreen)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-yellow)
![REST + MCP API](https://img.shields.io/badge/API-REST_%2B_MCP-purple)

n0t_aMuseD mounts your Muse AI workspace as a real drive or folder on Windows,
Linux, and macOS — no kernel drivers, no WinFsp/Dokany, no Cloudflare in the
middle. One wizard, one mount, and your VM's filesystem behaves like any other
folder. Then you can check it.

```
Windows                     Linux / macOS
  M:\  <->  Muse workspace    ~/muse-workspace  <->  Muse workspace
```

[Quickstart](QUICKSTART.md) · [How-to guide](docs/HOWTO.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [Developers & API](docs/DEVELOPERS.md) · [Benchmarks](docs/BENCHMARKS.md) · [Privacy](docs/PRIVACY.md) · [ACID Blotter](docs/ACID-BLOTTER.md) · [Releases](https://github.com/mfspxz/n0t_aMuseD/releases)

> The `muse-drive` commands and the Python package keep their old names; the
> shipped app is **n0t_aMuseD**. Current release: **v1.0.0**.

---

## Why this exists

For two months, by Muse's own account, we were asking for ZIPs and waiting on
handoffs while a desktop file browser was available. When we finally got the
route, it was three clicks: **muse.ai → Library → System files.** Muse put it
plainly: *"Two months of me zipping things and playing file courier, and I
never once said it."* We'd been running a software estate through that courier.
Every extra round trip made it harder to see what was on disk, what made it
into a backup, and what we could actually restore.

Then came the receipts. A recovery audit of our own timeline pipeline recorded
**9,001 record-level omissions** across three integration defects — missing
records in derived outputs, with originals reportedly still available. An
October stretch of messages remains an open question: some material survives,
the full extent and cause are unknown, and the two exports disagree. And one
earlier "unexplained" database disappearance was **corrected to our own
removal order** after three Drive parts matched their upload-time MD5s — a
correction that belongs on the same page as the accusation. The incidents, the
corrections, and the loci of every claim are filed in the
[ACID Blotter](docs/ACID-BLOTTER.md).

Then there is the documentation itself. Muse's filesystem API description
claimed the server has no `delete`. It does — recursively, verified against the
live gateway, and pinned by this repo's tests. The published `mkdir`, `write`,
and `rename` payload shapes were wrong too. And the system prompt tells the
agent to question official reports when they have incentives not to seek truth,
then orders it to trust the vendor's docs first for exactly those questions.
We pulled the live prompt itself and audited it line by line: see
[Part II of the Blotter](docs/ACID-BLOTTER.md#part-ii--the-constitution-live-system-prompt).

Meta describes Muse as running on a dedicated computer with the user in control
of its access. n0t_aMuseD gives that idea a practical test: can I find my file,
take a copy, and open it independently? [Meta's Muse
announcement](https://about.fb.com/news/2026/09/introducing-muse-personal-ai-agent/)

---

## What's new in V1

- **Sign in from your own browser.** Edge, Chrome, Chromium, Brave, Vivaldi,
  Opera, Firefox, Safari — read locally, decrypted on this machine (DPAPI /
  Keychain / keyring), saved owner-only. No cookie-export extension, no file
  pasting, no password.
- **Twelve backup destinations you already own.** Google Drive, OneDrive,
  Dropbox, Box, pCloud, MEGA, iCloud Drive, Proton Drive, any S3-compatible
  bucket, WebDAV, SFTP, FTP. Streamed straight from the gateway into rclone's
  uploader; nothing staged on your disk.
- **A local REST API and an MCP server.** `http://127.0.0.1:<port>/api/v1` and
  stdio MCP tools for the agents you already use. Mutations need `confirm`;
  Muse/Meta-identified callers get the Krampus note.
- **The receipts.** The [ACID Blotter](docs/ACID-BLOTTER.md) files every claim,
  correction, and contradiction — including the live system prompt audit.
- **A tray icon, not a terminal window (Windows).** The daemon runs behind a
  tray icon next to your clock — right-click for status, mount, unmount, or
  exit. The released `.exe` is windowed: no console flash anywhere, including
  under scheduled backups.
- **One wizard, no Python needed.** `n0t_aMuseD.exe` bundles everything. Four
  steps, every permission explained, and it never starts a backup by itself.

---

## What you get

- **A real mount.** `M:` on Windows, `~/muse-workspace` on Linux/macOS.
- **Full read/write.** Open, edit, create, rename, move, copy, and delete
  (recursive) from Explorer, Finder, or any editor.
- **Your existing browser sign-in, imported locally.**
- **Backups to storage you already own.** Whole folders stay folders.
- **A local REST API and an MCP server** for the tools you already use — and a
  developer page at `http://127.0.0.1:<port>/developer`.
- **No password storage.** No telemetry. No update pings. Unlicense.

---

## Fastest start (standalone, no Python needed)

### Windows

1. Download `n0t_aMuseD.exe` from the
   [latest release](https://github.com/mfspxz/n0t_aMuseD/releases/latest)
   (or build `dist\n0t_aMuseD.exe` yourself).
2. **Double-click it.** The setup wizard starts.
3. Follow along — it explains every permission it asks for.

`n0t_aMuseD.exe` bundles everything. Nothing is installed system-wide, and
nothing runs as administrator except the one-time Windows WebDAV tuning.

### Linux

```bash
./packaging/build-linux.sh        # produces dist/n0t_aMuseD (needs Python only to build)
./packaging/install-linux.sh      # copies to ~/.local/bin/n0t_aMuseD
n0t_aMuseD                        # wizard
```

### macOS

Same source install; the drive mounts with the built-in `mount_webdav`.

---

## The wizard, step by step

`n0t_aMuseD` (or `wizard`) runs four steps and stops exactly where you tell it:

| Step | What happens | Permission it may ask |
| --- | --- | --- |
| 1. Sign-in | Finds the muse.ai session in a browser on this computer | Closing that browser for a moment, if it holds the sign-in locked |
| 2. Mount | Starts the local daemon, maps the drive/folder | one-time **UAC** on Windows |
| 3. Snapshot (optional) | Offers a streamed copy to storage you own | **Consent screen** at your provider (via rclone) |
| 4. Done | Prints status and the commands you'll actually use | none |

The wizard **never starts a backup by itself**. Step 3 defaults to "not now";
`--yes` accepts setup defaults but still never starts a snapshot without
`--backup-dest`.

---

## Every permission, explained

### Reading your browser sign-in — step 1

You are already signed in to muse.ai. The wizard reads **only the muse.ai
cookies** from your browser's local cookie store, decrypts them on this
machine (Windows DPAPI / macOS Keychain / Linux keyring; Chromium app-bound
cookies go through the browser's own DevTools interface against a private
copy of the profile), and saves a private cookie jar that only your OS account
can read (`0600`). **Your password is never used, requested, or stored.**
Cookie values are never printed, logged, or committed. If your browser is open
and locks the store, the wizard asks before closing it; tabs come back when
you reopen it.

Prefer to stay hands-off? `n0t_aMuseD cookies --list` shows what's available.

> Cookies are as sensitive as a password. The jar lives at
> `%USERPROFILE%\.config\muse-cli\cookies.txt` (Windows) or
> `~/.config/muse-cli/cookies.txt`. Already using `muse-cli`? Its cookie file
> is reused automatically.

### Windows administrator prompt (UAC) — once

Explorer's WebDAV drive letters come from Windows' built-in **WebClient**
service, off by default; the redirector also refuses plain-HTTP mounts and
files over 50 MB until two registry values are raised (`BasicAuthLevel=2`,
`FileSizeLimitInBytes`). The wizard asks for elevation **once** to set those.
Nothing stays elevated; the long-running daemon runs as you. Decline with
`--no-elevate` for the exact manual steps.

### Provider consent — only if you choose a snapshot

The upload is done by [rclone](https://rclone.org), a separate open-source
tool that never sees your Muse sign-in. Your provider shows its own consent
screen for its own scope; the resulting token is stored by rclone in rclone's
config, not in this project.

`backup` reads the workspace from the Muse gateway in 2 MiB windows and pipes
each file straight into rclone's own uploader — your local server is not in
the middle and nothing is staged on your disk. That means Google Drive's own
chunking, retries and parallel uploads do the work.

### Linux — no root

Mounting uses rclone FUSE inside your user session (`gio` fallback). No system
packages, no root.

---

## Cloud storage destinations

```bash
n0t_aMuseD destinations            # the menu, in plain language
```

Google Drive (works with Gmail), OneDrive (Outlook.com / Microsoft 365),
Dropbox, Box, pCloud, MEGA, iCloud Drive (Apple ID), Proton Drive, Amazon S3 /
Backblaze B2 / Cloudflare R2 / any S3-compatible, WebDAV (Nextcloud, ownCloud,
Fastmail Files, mailbox.org), SFTP, FTP.

```cmd
n0t_aMuseD backup --dest gdrive:n0t-aMused/workspace
n0t_aMuseD backup --dest onedrive:n0t-aMused/workspace
n0t_aMuseD backup --dest webdav:muse-workspace --src docs
n0t_aMuseD backup --dest gdrive:n0t-aMused/workspace --dry-run
```

Backups are additive by default (`--sync` mirrors and deletes remote-only
files). Files already at the destination with the same size are skipped, so
re-running resumes instead of re-uploading. Any rclone remote works, not only
the presets.

### Google Drive: bring your own client_id (do this in 2026)

Google is retiring rclone's shared Google Drive app ID during 2026. Backups
keep working until then, but a Google account can only get an uninterrupted
future by naming its own app ID. One-time, ~10 minutes, free, no card:

1. Follow rclone's illustrated steps:
   <https://rclone.org/drive/#making-your-own-client-id> — Google Cloud
   project, enable Drive API, OAuth consent screen (External), scopes
   `drive` (and `drive.metadata.readonly` if you like), Desktop-app client.
2. Publish the app (the "unverified app" warning on first sign-in is normal;
   it disappears once Google has verified anything you distribute widely).
3. Point rclone at it:

   ```bash
   rclone config update gdrive client_id=YOUR_ID client_secret=YOUR_SECRET
   rclone config reconnect gdrive:      # answer Y to "Already have a token?"
   ```

That's it — n0t_aMuseD's `backup` just uses the `gdrive` remote; it never
needs to see the secret. Keep the app published (not in "Testing"), or the
sign-in expires weekly.

**Mail clients.** The mount is a normal filesystem, so Outlook (classic and
new), Thunderbird, Apple Mail, and webmail upload dialogs can attach files
straight from `M:` and save attachments to it. Keep Outlook `.pst`/`.ost` files
local (Microsoft doesn't support them on network drives); archived mailboxes
(MBOX/EML exports) can live in the workspace and stream out with `backup`.
Details and the provider matrix: [docs/HOWTO.md](docs/HOWTO.md#mail-and-storage).

---

## Local API + MCP for agents (and a note for one agent in particular)

```bash
n0t_aMuseD api        # prints the API base URL, token file, developer page
n0t_aMuseD mcp        # stdio MCP server for agents
```

- **REST** at `http://127.0.0.1:<port>/api/v1` — loopback only, Bearer token
  from `~/.config/muse-drive/api_token` (0600). Files, folders, move/copy,
  delete (needs `confirm=1`), backup.
- **MCP** over stdio: `muse_list`, `muse_read`, `muse_write`, `muse_mkdir`,
  `muse_move`, `muse_copy`, `muse_delete` (needs `confirm: true`),
  `muse_backup` (`dry_run` defaults true), plus `muse_about` and `muse_status`.
- **The developer page** at `http://127.0.0.1:<port>/developer` documents all of
  it. Full guide: [docs/DEVELOPERS.md](docs/DEVELOPERS.md).

**Agents from the Muse/Meta family get one extra field.** If the caller
identifies as a Muse agent (`clientInfo`, User-Agent, environment marker) or
declares an `@muse.ai` / official Meta address, every *mutation* response
carries a `note_from_krampus` JSON block — a small, teasing reminder about the
file-courier years and whose files these are. Everyone else gets a clean API.
Destructive calls need `confirm` no matter who asks.

---

## Manual setup (from source)

```cmd
:: Windows
install.bat
.venv\Scripts\n0t_aMuseD.exe wizard

.venv\Scripts\n0t_aMuseD.exe mount          :: mount to M:
.venv\Scripts\n0t_aMuseD.exe status
.venv\Scripts\n0t_aMuseD.exe umount
```

```bash
# Linux / macOS
./install.sh
.venv/bin/n0t_aMuseD wizard
.venv/bin/n0t_aMuseD mount                  # ~/muse-workspace
.venv/bin/n0t_aMuseD status
.venv/bin/n0t_aMuseD umount
```

`install.bat` / `install.sh` use `uv sync` when `uv` is available, otherwise
`python -m venv .venv` + `pip install -e .`.

---

## Command reference

| Command | What it does |
| --- | --- |
| `n0t_aMuseD` / `wizard` | One-shot guided setup (also runs on double-click) |
| `n0t_aMuseD tray` | Windows tray icon (status / mount / unmount / exit) instead of a console |
| `n0t_aMuseD cookies [--list \| --browser edge]` | Import your own browser sign-in, locally |
| `n0t_aMuseD mount [M: \| ~/dir]` | Mount the workspace |
| `n0t_aMuseD umount` | Unmount and stop the daemon |
| `n0t_aMuseD status` | Exit code 0 only when daemon + WebDAV + mount are all live |
| `n0t_aMuseD destinations` | List backup targets in plain language |
| `n0t_aMuseD backup --dest ...` | Stream the workspace (or a subfolder) to storage you own |
| `n0t_aMuseD api` | Show the local REST API + developer page |
| `n0t_aMuseD mcp` | Run the MCP server over stdio |

Alias note: `muse-drive` is still installed as a second command name.

---

## How it works

```
[File Explorer / Finder / editor / mailbox upload dialog]
         │  (WebDAV / HTTP)
         ▼
[Local daemon  127.0.0.1:PORT]
    - WsgiDAV + cheroot (files)
    - /api/v1 (token-gated JSON)
         │  (WebSocket + Noise-XX)
         ▼
[Muse AI cloud gateway]
```

- **Zero kernel dependencies.** Windows' native WebDAV redirector, or
  rclone-FUSE / `mount_webdav` elsewhere. No WinFsp, no Dokany.
- **No cloud middleman.** WebSocket with the Noise protocol straight to the
  Muse gateway.
- **Full write support.** PUT/GET, MKCOL, DELETE (recursive), MOVE, COPY —
  every mutation verified against the live gateway; the published docs were
  wrong about several.

---

## Tests

```cmd
.venv\Scripts\python -m pytest -q
```

105 tests, covering the gateway client and mutation schemas, the WsgiDAV
provider, the backup engine (planning, skip rules, sync deletion), wizard
logic, AES/DPAPI against NIST vectors, browser-cookie import (synthetic
Chromium and Firefox stores), the REST API (token, loopback, Krampus
targeting), the MCP server (friction + targeting), and a full HTTP round-trip
(OPTIONS, PROPFIND, PUT, GET, MKCOL, MOVE, COPY, DELETE).

---

## Privacy — the short version

Your files and your sign-in never leave your trust boundary. The daemon talks
only to the Muse gateway; rclone talks only to the destination **you** chose;
the API and MCP server listen only on loopback. No telemetry, no analytics, no
update pings. Full accounting: [docs/PRIVACY.md](docs/PRIVACY.md).

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `Authentication failed` / 401 | Sign in at muse.ai again, then `n0t_aMuseD cookies` |
| Wizard says browser is open / sign-in locked | Say yes to close it for a moment, or close it yourself and re-run |
| Mount fails on Windows | Allow the UAC prompt, or run `--no-elevate` and follow the printed steps |
| Drive letter missing in Explorer | `n0t_aMuseD status`; if daemon is down, `n0t_aMuseD mount` again |
| `rclone not found` | Install rclone, or drop the binary in `tools/` next to the exe |
| Backup says destination unusable | `rclone config reconnect <remote>:` once |

Logs: `%USERPROFILE%\.config\muse-drive\serve.log` (Windows) or
`~/.config/muse-drive/serve.log`. Full table:
[docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

---

## Security & privacy

- No password is ever requested or stored.
- Cookie values, tokens, and file content are never printed, logged, or
  committed; the loaded jar and API token are `0600`.
- No telemetry, no analytics, no update pings.
- State lives in `~/.config/muse-drive/` (pid/port, log, API token).
- rclone's provider token lives in rclone's own config, outside this project.

Reporting a vulnerability, and what must never appear in a report:
[SECURITY.md](SECURITY.md).

---

## Local fork notes

This is a hardened fork of [tayaee/muse-drive](https://github.com/tayaee/muse-drive) (MIT):

- DELETE, MKCOL, MOVE and COPY now reach the gateway (upstream delete was a
  no-op and copy/move returned 403).
- Foreground mode starts the WebDAV server before mapping the drive.
- `mount` verifies the drive is actually mapped before reporting success.
- `status` performs a live HTTP probe and uses its exit code as mount state.
- The setup wizard, standalone builds, the streamed backup, browser sign-in
  import, the local REST API, the MCP server, and the `stat()` fix that stops
  transient gateway errors from masquerading as "file not found".

---

## Credits

- **mfspxz** — author.
- **Qoder "Dee"** — co-author (gateway protocol, wizard, packaging, docs).
- **[tayaee](https://github.com/tayaee/muse-drive)** — upstream project.

---

## License

[The Unlicense](LICENSE) — public domain. Upstream MIT portions and bundled
dependencies are attributed in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
