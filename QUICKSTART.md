# Quickstart

**You'll need:** your own Muse account, the Google account you intend to
connect (only if you want the Drive snapshot), and the n0t_aMuseD build for
your OS.

Five minutes. Three checks. One harmless test file.

---

## 1. Open your build

Use the Windows or Linux build distributed by the maintainer for your platform.
Open the resulting location in your file manager.

| Platform | Where to look |
| --- | --- |
| Windows | File Explorer → This PC → `M:` |
| Linux | `~/muse-workspace` (or the mount path your build prints) |

If Windows already uses `M:` or Linux shows an empty mount, see
[Troubleshooting](docs/TROUBLESHOOTING.md).

## 2. Connect your accounts

`n0t_aMuseD` (or double-click the exe) starts the wizard. It finds the
muse.ai sign-in you already have in a browser on this computer (only the
muse.ai cookies are read, locally), mounts the workspace, and then *offers* —
never starts — a streamed snapshot to storage you own. Confirm the account and
destination folder before pointing it at project files. Start with a test
folder you own and use a separate local directory for the verification copy.

Every permission the wizard may ask for is explained in the
[README](README.md#every-permission-explained). The privacy accounting is in
[docs/PRIVACY.md](docs/PRIVACY.md).

## 3. Follow one file all the way through

1. Put a harmless text file named `n0t-aMuseD-check.txt` in an accessible test
   folder on your Muse VM. Give it a unique line of text.
2. Open the file through the desktop mount. Check its contents.
3. Stream it to storage you own, e.g. Drive (or OneDrive, Dropbox, WebDAV...):

   ```cmd
   :: whole workspace (additive, re-runnable)
   n0t_aMuseD backup --dest gdrive:n0t-aMused/workspace

   :: or just the test folder
   n0t_aMuseD backup --dest gdrive:n0t-aMused/check --src <test-folder>

   :: preview first if you prefer
   n0t_aMuseD backup --dest gdrive:n0t-aMused/workspace --dry-run
   ```

   `n0t_aMuseD destinations` lists the whole menu. Open the file in
   [Google Drive](https://drive.google.com/) (or your provider) and check the
   account, folder, and contents.
4. Copy the file from the mount to a local folder outside the mount and outside
   any synced folder. Close the app or disconnect the mount, then open that
   copy. Match the unique line.
5. For a byte-level check, compare SHA-256 hashes of both copies while the
   mount is available.

**Windows PowerShell**

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath '<mounted-file>'
Get-FileHash -Algorithm SHA256 -LiteralPath '<local-copy>'
```

**Linux**

```bash
sha256sum -- '<mounted-file>' '<local-copy>'
```

Replace the bracketed paths with the actual paths. Matching hashes verify those
two files. A backup is ready to rely on after you retrieve it independently,
verify its checksum, and open or restore it.

## 4. Open the Muse file browser directly

In a desktop browser, sign in at [muse.ai](https://muse.ai/), then look under
**Library → System files**. That's the route Cute City used to inspect the VM
inventory — after two months of being told there wasn't one. It's also a way to
check whether a file you expected to see on the mount is visible in your Muse
account.

## 5. Audit the machine, not the brochure

The agent's system prompt is a file on your new drive:

```
M:\system\system_prompt.md            (Windows)
~/muse-workspace/system/system_prompt.md   (Linux/macOS)
```

When Muse updates it, the file open will show it — deployment rewrites the
constitution with no diff and no changelog. We keep a hash-stamped capture and
a line-by-line reading in [the ACID Blotter](docs/ACID-BLOTTER.md) and its
[evidence register](docs/EVIDENCE.md). Compare yours whenever you feel like it.

---

That's the whole test: find your file, take a copy, open it independently, and
read the machine's own paperwork. If all five steps work, the drive is doing
its job. If one doesn't, [Troubleshooting](docs/TROUBLESHOOTING.md) is next,
and the [bug report template](.github/ISSUE_TEMPLATE/bug_report.md) says
exactly what to include.
