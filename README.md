# n0t_aMuseD

**Your Muse files, on your computer.**

n0t_aMuseD mounts your Muse AI workspace as a real drive or folder on Windows,
Linux, and macOS — no kernel drivers, no WinFsp/Dokany, no Cloudflare in the
middle. One wizard, one mount, and your VM's filesystem behaves like any other
folder. Then you can check it.

```
Windows                     Linux / macOS
  M:\  <->  Muse workspace    ~/muse-workspace  <->  Muse workspace
```

[Quickstart](QUICKSTART.md) · [How-to guide](docs/HOWTO.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [ACID Blotter](docs/ACID-BLOTTER.md) · [Evidence register](docs/EVIDENCE.md)

> The `muse-drive` commands and the Python package keep their old names; the
> shipped app is **n0t_aMuseD**.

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
[ACID Blotter](docs/ACID-BLOTTER.md) and its
[evidence register](docs/EVIDENCE.md).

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

## What you get

- **A real mount.** `M:` on Windows, `~/muse-workspace` on Linux/macOS.
- **Full read/write.** Open, edit, create, rename, move, copy, and delete
  (recursive) directly from Explorer, Finder, or any editor.
- **Whole folders stay folders.** Directory structure is preserved end to end.
- **Optional streaming snapshot to Google Drive.** Muse → Drive directly,
  folder by folder. Nothing is staged on your disk — useful when the laptop
  you're on barely has free space.
- **No password storage.** It reuses your browser session cookies (and the
  `muse-cli` cookie file if you already have one).
- **Unlicense.** Public domain. Do what you want with it.

---

## What to verify on your first run

| Check | What success looks like |
| --- | --- |
| Desktop access | You can browse your own files from `M:` or the Linux mount. |
| Drive connection | You can identify the Google account and folder your build uses. |
| Independent copy | A file copied into a separate local directory opens after the app closes. |

The [Quickstart](QUICKSTART.md) walks through the checks with a disposable
file. This is a Cute City project, independent of Meta and Google.

---

## Fastest start (standalone, no Python needed)

### Windows

1. Download or build `dist\n0t_aMuseD.exe`.
2. **Double-click it.** It opens a console and starts the setup wizard.
3. Follow the wizard — it explains every permission request before it makes it.

`n0t_aMuseD.exe` is a single file that bundles everything it needs. Nothing is
installed system-wide, and nothing runs as administrator except the one-time
Windows WebDAV tuning described below.

### Linux

```bash
./packaging/build-linux.sh        # produces dist/n0t_aMuseD (needs Python only to build)
./packaging/install-linux.sh      # copies to ~/.local/bin/n0t_aMuseD
n0t_aMuseD                        # starts the wizard
```

The resulting binary needs no Python at runtime. Build it on the oldest distro
you intend to support — glibc only moves forward.

### macOS

The same source install below works; the drive is mounted with the built-in
`mount_webdav` command.

---

## The wizard, step by step

`n0t_aMuseD wizard` (or just `n0t_aMuseD` / double-click the exe) runs four
steps, in this order, and stops exactly where you tell it to:

| Step | What happens | Permission it may ask |
| --- | --- | --- |
| 1. Session check | Finds `cookies.txt`, verifies it against the Muse gateway | none |
| 2. Mount | Starts the local daemon, maps the drive/folder | one-time **UAC** on Windows |
| 3. Snapshot (optional) | Offers a streamed copy to Google Drive | **Google OAuth** in your browser |
| 4. Done | Prints status and the commands you'll actually use | none |

The wizard **never starts a backup by itself**. Step 3 defaults to "no"; you
must opt in, and you can always skip it and run `n0t_aMuseD backup` later.
Automatic mode (`--yes`) accepts the *setup* defaults but still never starts a
backup unless you pass `--backup-dest`.

---

## Every permission, explained

### Muse session cookies — required

muse.ai keeps you signed in with browser cookies. `n0t_aMuseD` sends those
cookies to the Muse gateway to get a short-lived token. **Your password is
never used, requested, or stored.** Cookie values are never printed or logged.

Create the file once:

1. Sign in to <https://muse.ai> in your browser.
2. Export cookies for muse.ai in **Netscape format** (a "Get cookies.txt"
   extension does this).
3. Save as:
   - Windows: `%USERPROFILE%\.config\muse-cli\cookies.txt`
   - Linux/macOS: `~/.config/muse-cli/cookies.txt`

Already using [`muse-cli`](https://github.com/nikships/muse-cli)? Its cookie
file is reused automatically.

> Cookies are as sensitive as a password. Keep `cookies.txt` private; anyone
> with it can act as you on muse.ai.

### Windows administrator prompt (UAC) — once

Explorer's drive letters on WebDAV are provided by Windows' built-in **WebClient**
service. On a stock system it is off, and the redirector also refuses
plain-HTTP mounts and files larger than 50 MB until two registry values are
raised (`BasicAuthLevel=2`, `FileSizeLimitInBytes`).

So the wizard asks for elevation **once** to start WebClient and set those two
values. Nothing stays elevated; the long-running daemon runs as you.

Decline it with `--no-elevate` and you'll get the exact manual instructions
instead.

### Google OAuth — only if you ask for a Drive snapshot

The upload is done by [rclone](https://rclone.org), a separate open-source
tool that never sees your Muse credentials. Google will show a consent screen
for the `drive` scope; the resulting token is stored by rclone in its own
config file, not in this project. The snapshot streams from the local WebDAV
daemon to Drive, so large workspaces don't touch your disk.

### Linux — no root

Mounting uses rclone's FUSE support inside your user session (or `gio` as a
fallback). No system packages, no root required.

---

## Manual setup (from source)

Useful if you'd rather drive the commands yourself, or you're on a distro where
you want to see every step.

```cmd
:: Windows
install.bat
.venv\Scripts\n0t_aMuseD.exe wizard

:: or, step by step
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
| `n0t_aMuseD mount [M: \| ~/dir]` | Mount the workspace |
| `n0t_aMuseD umount` | Unmount and stop the daemon |
| `n0t_aMuseD status` | Exit code 0 only when daemon + WebDAV + mount are all live |
| `n0t_aMuseD backup --dest gdrive:...` | Stream the workspace to Drive (or any rclone remote) |

Alias note: `muse-drive` is still installed as a second command name.

---

## Streaming backup to Google Drive

Streams the workspace straight from the Muse gateway to Google Drive through
the local WebDAV daemon — no local staging, whole folders become real Drive
folders. Uses [rclone](https://rclone.org) (expected at `tools/rclone.exe`,
next to the standalone exe, or on `PATH`; `winget install Rclone.Rclone` also
works).

```cmd
:: one-time: authorize the destination in your browser
rclone config            :: create a remote named "gdrive", type drive, scope drive
:: or, if it already exists:
rclone config reconnect gdrive:

:: dump everything (additive; re-runnable)
n0t_aMuseD backup --dest gdrive:MuseDrive/workspace

:: subfolder only, or a mirror that also deletes remote-only files
n0t_aMuseD backup --dest gdrive:MuseDrive/docs --src docs
n0t_aMuseD backup --dest gdrive:MuseDrive/workspace --sync

:: preview without transferring
n0t_aMuseD backup --dest gdrive:MuseDrive/workspace --dry-run
```

Uploads are chunked and resumable (32 MiB memory buffers, 4 parallel files by
default: `--transfers N`). Large files are read once and re-streamed — local
disk usage stays flat. Any rclone destination works (`s3:`, `b2:`, ...).

The wizard will offer exactly this step (opt-in) after mounting.

---

## How it works

```
[File Explorer / Finder / editor]
         │  (WebDAV / HTTP)
         ▼
[Local WebDAV server  127.0.0.1:PORT]
    - WsgiDAV + cheroot
    - Metadata & directory-list caching
         │  (WebSocket + Noise-XX)
         ▼
[Muse AI cloud gateway]
```

- **Zero kernel dependencies.** The mount is Windows' native WebDAV redirector,
  or rclone-FUSE / `mount_webdav` elsewhere. No WinFsp, no Dokany.
- **No cloud middleman.** The daemon talks to the Muse gateway directly over
  WebSocket with the Noise protocol; it does not call `muse-cli`.
- **Full write support.** PUT/GET, MKCOL, DELETE (recursive), MOVE (native
  rename), COPY. Every mutation was verified against the live gateway — the
  published docs were wrong about several of them.

---

## Tests

```cmd
.venv\Scripts\python -m pytest -q
```

Covers the gateway client, mutation schemas, the WsgiDAV provider, the wizard
logic, and a full HTTP round-trip (OPTIONS, PROPFIND, PUT, GET, MKCOL, MOVE
file/directory, COPY, DELETE) against an in-memory workspace.

---

## Troubleshooting

The full symptom/fix table, including Google Drive for desktop's Trash
propagation behavior, lives in [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

The five-second version:

| Symptom | Fix |
| --- | --- |
| `Authentication failed` / 401 | Cookies expired: sign in to muse.ai again and re-export `cookies.txt` |
| Mount fails on Windows | Allow the UAC prompt, or run `--no-elevate` and follow the printed instructions |
| Drive letter missing in Explorer | `n0t_aMuseD status`; if daemon is down, `n0t_aMuseD mount` again |
| `rclone not found` | Install rclone, or drop the binary in `tools/` next to the exe |
| Backup says destination unusable | Run `rclone config reconnect gdrive:` once |

Logs: `%USERPROFILE%\.config\muse-drive\serve.log` (Windows) or
`~/.config/muse-drive/serve.log`.

---

## Security & privacy

- No password is ever requested or stored.
- Cookie values and tokens are never printed, logged, or committed.
- No telemetry, no analytics, no update pings.
- State lives in `~/.config/muse-drive/` (daemon pid/port and a log).
- rclone's Google token lives in rclone's own config, outside this project.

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
- Added: the setup wizard, standalone builds, the streamed Drive backup, and
  the `stat()` fix that stops transient gateway errors from masquerading as
  "file not found".

---

## Credits

- **mfspxz** — author.
- **Qoder "Dee"** — co-author (pair-programmed the gateway protocol work,
  wizard, packaging, and documentation).
- **[tayaee](https://github.com/tayaee/muse-drive)** — upstream project this
  fork builds on.

---

## License

[The Unlicense](LICENSE) — public domain. Upstream MIT portions and bundled
dependencies are attributed in [THIRD_PARTY_LICENSES.md](THIRD_PARTY_LICENSES.md).
