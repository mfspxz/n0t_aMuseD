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
- A Muse.ai account that is signed in inside a browser on this computer.
- (Optional) storage you already own — Google Drive, OneDrive, Dropbox, iCloud
  and friends — only if you want the streamed snapshot.

---

## 2. Windows walkthrough

### 2.1 Get the app

Grab `n0t_aMuseD.exe` (the single-file build) and put it somewhere permanent,
for example `C:\Tools\n0t_aMuseD.exe`. It bundles everything; there is no
installer and no Python requirement.

### 2.2 Sign in to muse.ai (one time)

1. Open any browser (Edge, Chrome, Firefox, Brave, Vivaldi, Opera, Safari)
   and sign in at <https://muse.ai>.
2. That's it. The wizard finds that sign-in by itself — only the muse.ai
   cookies are read, they are decrypted on this computer, and they are saved
   in a private file only your own account can read.

If your browser is open and holds the sign-in locked, the wizard asks before
closing it for a moment; your tabs come back when you reopen it.

Prefer to check first? `n0t_aMuseD cookies --list` shows which browsers it can
see. Doing it by hand is still possible — export the cookies for muse.ai in
Netscape format to `%USERPROFILE%\.config\muse-cli\cookies.txt`
(`~/.config/muse-cli/cookies.txt` elsewhere) — but you shouldn't need to.

If you already use `muse-cli`, its cookie file is reused automatically.

### 2.3 Double-click the exe

A console opens and the wizard starts. It will:

1. **Find your Muse sign-in.** It reads only the muse.ai cookies from a
   browser on this computer and saves them privately. Missing or expired?
   It prints exact instructions and lets you retry.
2. **Ask for one administrator prompt.** This is the only UAC prompt.
   *Why:* Explorer's WebDAV drive mapping is provided by a Windows service
   (`WebClient`) that is disabled by default, and plain-HTTP mounts need two
   registry values raised. The wizard sets those once. Nothing stays elevated.
3. **Mount the workspace** as `M:` (or any letter you pass on the command
   line, e.g. `n0t_aMuseD.exe wizard Z:`).
4. **Offer a snapshot to storage you own.** The wizard shows a numbered menu
   (Google Drive, OneDrive, Dropbox, iCloud, WebDAV, SFTP...). Default answer
   is **not now**. Say yes only if you want a streamed copy; your provider
   shows its own consent screen in the browser.

Your screen will look roughly like this:

```
n0t_aMuseD setup wizard
=======================
Steps: 1) check your Muse session  2) mount the workspace
       3) optionally stream a snapshot to Google Drive  4) wrap up

[1/4] Muse session (cookies, no password)
Found your Muse sign-in in Microsoft Edge (12 cookies).
Saved privately for your own account on this computer.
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

### 3.2 Sign-in

Same as Windows: sign in at <https://muse.ai> in any browser on this machine
and let the wizard read that sign-in, or run `n0t_aMuseD cookies` any time.
The private jar lives at `~/.config/muse-cli/cookies.txt` (mode 0600).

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
| Re-import my browser sign-in | `n0t_aMuseD cookies --list` then `--browser <name>` |
| See where I can back up to | `n0t_aMuseD destinations` |
| Back up everything to Drive | `n0t_aMuseD backup --dest gdrive:n0t-aMused/workspace` |
| Back up one folder | `n0t_aMuseD backup --dest gdrive:n0t-aMused/docs --src docs` |
| Preview a backup | add `--dry-run` |
| Check the local API | `n0t_aMuseD api` |

Mounts are not persistent across reboots by design (the daemon must be
running). Re-running `mount` is idempotent — it tells you if it's already up.

---

## 5. Cloud storage and mail

Any rclone destination works; the friendly ones are:

| You have | Use |
| --- | --- |
| Gmail | Google Drive (`gdrive:`) |
| Outlook.com / Microsoft 365 | OneDrive (`onedrive:`) |
| Dropbox, Box | `dropbox:`, `box:` |
| iCloud (Apple ID) | `iclouddrive:` (best on macOS) |
| Proton Mail | Proton Drive (`protondrive:`) |
| MEGA, pCloud | `mega:`, `pcloud:` |
| Nextcloud / ownCloud / Fastmail Files / mailbox.org Files | WebDAV (`webdav:`) |
| A NAS or server you can SSH into | SFTP (`sftp:`) or FTP (`ftp:`) |
| AWS / Backblaze B2 / Cloudflare R2 / MinIO / Wasabi | S3 (`s3:`) — one dialog |

First time for a provider: `rclone config` (choose the provider, sign in).
If it already exists but expired: `rclone config reconnect <remote>:`.
`n0t_aMuseD destinations` prints the same menu with example commands.

**Mail clients.** The mount is a normal filesystem, so Outlook (classic and
new, via OneDrive for mail *storage*), Thunderbird, Apple Mail, and webmail
upload dialogs can attach files straight from the mount and save attachments
to it. Two cautions:

- Keep Outlook `.pst`/`.ost` databases on local disk — Microsoft does not
  support them on network drives. Attachments and EML/MBOX archives are fine.
- Exported mailboxes living in the workspace stream out with `backup` like any
  other files, whole folders preserved.

---

## 6. Backups, done safely

- Backups are **additive** by default: files are copied up, nothing is
  deleted from Drive.
- `--sync` mirrors the destination and **deletes files that exist only on the
  destination**. Use it only when you mean it.
- Re-running a backup is safe and resumable. If a run is interrupted, run the
  same command again — rclone skips what's already there.
- The stream bypasses your disk entirely. A 1 GB file is read once from Muse
  and re-streamed; your free disk space doesn't change.

---

## 7. Troubleshooting

**"Authentication failed" or HTTP 401**
Your sign-in expired. Sign in to muse.ai again and run `n0t_aMuseD cookies`
(or the wizard).

**Wizard says the browser is open and the sign-in is locked**
Recent Chromium-based browsers hold the cookie store exclusively while
running. Say yes to close it for a moment (tabs reopen later), or close it
yourself and re-run.

**"No signed-in Muse cookies found"**
That browser profile isn't signed in to muse.ai. Try another browser —
`n0t_aMuseD cookies --list` shows what's available.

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

## 8. FAQ

**Does this upload my files anywhere?**
The mount doesn't. The optional backup uploads to the rclone destination you
name (default suggestion: Google Drive).

**Does it need my Muse password?**
No. It reuses the sign-in your browser already holds, read locally on your
machine. The password is never asked for, seen, or stored.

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
