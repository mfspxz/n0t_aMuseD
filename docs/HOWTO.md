# n0t_aMuseD — step-by-step guide

For anyone who wants their Muse AI workspace to be a normal folder on their
computer. No programming knowledge needed; you will copy one file, click a
couple of things, and paste a cookie file.

Total time: about 5 minutes (plus however long a Google Drive snapshot takes
to stream, if you choose one).

**What this tool does NOT do:** it does not ask for or store your Muse
password, it does not upload anything unless you explicitly say yes, and it
does not install kernel drivers.

---

## 1. What you need

- Windows 10/11, or a Linux desktop (rclone available), or macOS.
- A Muse.ai account that is signed in inside a browser.
- (Optional) A Google account, only if you want the Drive snapshot.

---

## 2. Windows walkthrough

### 2.1 Get the app

Grab `n0t_aMuseD.exe` (the single-file build) and put it somewhere permanent,
for example `C:\Tools\n0t_aMuseD.exe`. It bundles everything; there is no
installer and no Python requirement.

### 2.2 Create `cookies.txt` (one time)

1. Open Edge/Chrome/Firefox and sign in at <https://muse.ai>.
2. Install any "Get cookies.txt" / "Export cookies" browser extension.
3. While on muse.ai, export the cookies **in Netscape format**.
4. Save the file as:

   ```
   %USERPROFILE%\.config\muse-cli\cookies.txt
   ```

   (Paste that path into the Save dialog's filename box, or create the
   `.config\muse-cli` folders first.)

If you already use `muse-cli`, skip this — your existing cookie file is found
automatically.

### 2.3 Double-click the exe

A console opens and the wizard starts. It will:

1. **Check your Muse session.** If the cookies are missing or expired it
   prints exact instructions and lets you retry.
2. **Ask for one administrator prompt.** This is the only UAC prompt.
   *Why:* Explorer's WebDAV drive mapping is provided by a Windows service
   (`WebClient`) that is disabled by default, and plain-HTTP mounts need two
   registry values raised. The wizard sets those once. Nothing stays elevated.
3. **Mount the workspace** as `M:` (or any letter you pass on the command
   line, e.g. `n0t_aMuseD.exe wizard Z:`).
4. **Offer a Google Drive snapshot.** Default answer is **No**. Say yes only
   if you want to stream a copy to Drive; Google will show a consent screen in
   your browser.

Your screen will look roughly like this:

```
n0t_aMuseD setup wizard
=======================
Steps: 1) check your Muse session  2) mount the workspace
       3) optionally stream a snapshot to Google Drive  4) wrap up

[1/4] Muse session (cookies, no password)
Muse authentication OK; workspace is reachable.

[2/4] Mount the workspace to M:
Why Windows will ask for administrator rights (once): ...
Allow the one-time administrator prompt? [Y/n]
Mount now to M:? [Y/n]
Status: Mounted and Running
  Drive:  M:
  WebDAV:    OK (HTTP 200)

[3/4] Optional: stream a snapshot to Google Drive
Start the snapshot to gdrive:MuseDrive/workspace now? [y/N]
```

### 2.4 What success looks like

Open File Explorer: **This PC → Muse Drive (M:)**. Create a folder, drop a
file in, open it in Notepad, rename it, delete it. All of it happens inside
your Muse VM, visible in the browser workspace too.

---

## 3. Linux walkthrough

### 3.1 Build or install

If you have the repo with a built `dist/n0t_aMuseD`:

```bash
./packaging/install-linux.sh          # -> ~/.local/bin/n0t_aMuseD
```

Building it yourself needs Python only at build time:

```bash
./install.sh                          # creates .venv
./packaging/build-linux.sh            # -> dist/n0t_aMuseD
./packaging/install-linux.sh
```

The binary itself needs no Python at runtime.

### 3.2 Cookies

Same as Windows, but the path is:

```
~/.config/muse-cli/cookies.txt
```

### 3.3 Run it

```bash
n0t_aMuseD        # wizard
```

No root is needed. The workspace is mounted at `~/muse-workspace` using
rclone's FUSE mount (install rclone: `sudo apt install rclone`, or
<https://rclone.org/install/>). `gio` is used as a fallback.

### 3.4 Verify

```bash
n0t_aMuseD status
ls ~/muse-workspace
```

---

## 4. Everyday use

| I want to... | Do this |
| --- | --- |
| See if it's mounted | `n0t_aMuseD status` |
| Mount again after reboot | `n0t_aMuseD mount` |
| Disconnect | `n0t_aMuseD umount` |
| Back up everything to Drive | `n0t_aMuseD backup --dest gdrive:MuseDrive/workspace` |
| Back up one folder | `n0t_aMuseD backup --dest gdrive:MuseDrive/docs --src docs` |
| Preview a backup | add `--dry-run` |

Mounts are not persistent across reboots by design (the daemon must be
running). Re-running `mount` is idempotent — it tells you if it's already up.

---

## 5. Backups, done safely

- Backups are **additive** by default: files are copied up, nothing is
  deleted from Drive.
- `--sync` mirrors the destination and **deletes files that exist only on the
  destination**. Use it only when you mean it.
- Re-running a backup is safe and resumable. If a run is interrupted, run the
  same command again — rclone skips what's already there.
- The stream bypasses your disk entirely. A 1 GB file is read once from Muse
  and re-streamed; your free disk space doesn't change.

---

## 6. Troubleshooting

**"Authentication failed" or HTTP 401**
Your cookies expired. Sign in to muse.ai again and re-export `cookies.txt`.

**Windows: mount fails / drive letter free but nothing appears**
Allow the UAC prompt on the next run. If you declined it, run with
`--no-elevate` to get manual registry instructions, or check that the
`WebClient` service is running (`services.msc`).

**Drive says "Permission denied" when saving**
Update to the current build and re-run `n0t_aMuseD mount`. Old builds had a
write-acknowledgement bug that has been fixed.

**rclone not found**
Install rclone (`winget install Rclone.Rclone`, `sudo apt install rclone`, or
<https://rclone.org/install/>), or place the binary in a `tools\` folder next
to the exe.

**Backup says "Destination is not usable"**
Google authorization is missing or expired. Run `rclone config reconnect
gdrive:` once in a terminal and complete the browser consent.

**Everything else**
The daemon log is at `~/.config/muse-drive/serve.log`. The wizard prints where
it failed; include that log if you file an issue.

---

## 7. FAQ

**Does this upload my files anywhere?**
The mount doesn't. The optional backup uploads to the rclone destination you
name (default suggestion: Google Drive).

**Does it need my Muse password?**
No. It uses the browser session cookies you already have.

**Why WebDAV?**
Because every OS can speak it natively — no driver to install, no kernel
extension to trust.

**Can I use two accounts?**
Point `MUSE_COOKIES_PATH` at a different cookie file per run.

**How do I remove it?**
Unmount (`n0t_aMuseD umount`), delete the exe, and optionally delete
`~/.config/muse-drive/` (state + logs) and `~/.config/muse-cli/cookies.txt`.

**Is it signed?**
The standalone build is not code-signed; Windows SmartScreen may warn on
first run. Choose "More info → Run anyway", or build it yourself from source.
