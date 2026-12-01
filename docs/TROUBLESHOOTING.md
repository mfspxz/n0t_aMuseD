# Troubleshooting

| Symptom | Check |
| --- | --- |
| `Authentication failed` / HTTP 401 | Sign in at muse.ai again, then run `n0t_aMuseD cookies` (or the wizard). |
| Wizard: "browser is open / sign-in locked" | Say yes to close it for a moment (tabs come back), or close it yourself and re-run. Recent Chromium holds the cookie store exclusively while running. |
| Wizard: "no signed-in Muse cookies found" | The browser is signed in to a different profile/account. Pick another browser with `n0t_aMuseD cookies --list`, or sign in at muse.ai first. |
| `M:` is missing or already occupied | Check This PC for an existing `M:` assignment; mount elsewhere with `n0t_aMuseD mount Z:` (or `--target`). |
| Mount fails on Windows | Allow the UAC prompt, or run with `--no-elevate` and follow the printed registry steps. Check the `WebClient` service in `services.msc`. |
| Linux mount looks empty | Confirm the mount path the app printed and that `n0t_aMuseD status` exits 0. Compare with Muse's own file browser (Library → System files). |
| Explorer shows the letter but nothing appears | `n0t_aMuseD status`; if the daemon is down, `n0t_aMuseD mount` again. |
| `rclone not found` | Install rclone (`winget install Rclone.Rclone`, `sudo apt install rclone`, `brew install rclone`), or place the binary in `tools/` next to the exe. |
| Backup: "Destination is not usable" | Authorize once: `rclone config reconnect <remote>:`. For a missing remote, `rclone config` (pick the provider, sign in). |
| Backup finished but a file is missing remotely | Re-run the same command (additive, resumable). Check the provider's Trash and the exact `--src` subfolder. |
| Names match but contents differ | Save each version under a distinct name outside the mount, compare SHA-256, and keep both until you know which is right. |
| Drive copy opens; local copy does not | Copy again into a separate local directory, check byte sizes and hashes. |
| API returns 401 | Token from `~/.config/muse-drive/api_token`; send `Authorization: Bearer <token>`. |
| API returns 403 | The API only accepts loopback clients; do not expose the port. |
| API returns 428 | That's the delete/backup friction: pass `confirm=1` (REST) or `confirm: true` (MCP). |

If your setup also uses **Google Drive for desktop**, Google documents that
Trash actions propagate across streamed or mirrored locations. Verify deletion
and conflict behavior with disposable data before relying on it with project
files. [Google Drive Help](https://support.google.com/drive/answer/2375102)

**Mailbox files.** Keep Outlook `.pst`/`.ost` databases on local disk —
Microsoft does not support them on network drives. Attachments and exported
archives (EML/MBOX) work normally through the mount.

For a bug report, include the app version, OS, the step that failed and
redacted logs (`~/.config/muse-drive/serve.log` — cookie values and file
content never appear in it). Reproduce with a harmless test file.
