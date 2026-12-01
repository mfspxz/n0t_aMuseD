# Privacy — your data stays in your trust boundary

The rule of this project: **your files and your sign-in are only ever
exposed to *you*.** Not to us, not to Muse beyond the API calls that are the
whole point, and not to any third party you did not pick.

## The trust boundary, item by item

| Data | Where it lives | Who can read it | Ever sent somewhere you didn't choose? |
| --- | --- | --- | --- |
| Muse session cookies | your browser's own store | you; the browser | no |
| Imported cookie jar | `~/.config/muse-cli/cookies.txt` (mode 0600) | your OS account only | no |
| Your files (workspace) | the Muse VM, behind the Mount's gateway sessions | you | only via Muse API calls you trigger |
| Backup copies | your chosen destination (Drive/OneDrive/WebDAV/…) | your provider account | only where **you** pointed rclone |
| API token | `~/.config/muse-drive/api_token` (mode 0600) | your OS account only | no |
| Rclone provider token | rclone's own config file | your OS account only | no |
| Daemon log | `~/.config/muse-drive/serve.log` | your OS account only | no |

## What the browser import actually reads

- Only cookie rows whose **host matches the Muse domains**. Every other cookie
  in every browser is ignored before decryption.
- Decryption happens in memory on your machine: Windows DPAPI, macOS Keychain,
  Linux keyring. Chromium's app-bound ("v20") cookies are decrypted by the
  browser itself through its DevTools interface, against a **private temporary
  copy** of the profile; the copy is deleted immediately after.
- If your browser holds the cookie store locked, the wizard asks before
  closing it. It never touches a running browser silently.
- Cookie values are written only to the private jar. They are never printed,
  logged, included in errors, or committed. The tests assert this behavior.

## What the local services expose

- The REST API listens on **127.0.0.1 only**, requires a per-machine Bearer
  token stored `0600`, sends no CORS headers, and returns generic errors.
- The MCP server is **stdio** — it talks to the parent process that launched
  it, nothing else.
- The developer page contains documentation only; it never renders the token
  or any file content.

## Network traffic, complete list

1. `curl_cffi` → Muse gateway (`muse.ai` token exchange, WebSocket to
   `hatch.metaaivm.com`) — the mount itself.
2. `rclone` → your chosen backup destination — only when you run `backup` or
   say yes in the wizard.
3. Nothing else. No telemetry, no analytics, no crash reporting, no update
   checks, no fonts or CDNs (the developer page is fully local).

## The Krampus note

It is generated **inside your daemon**; nothing about it is sent anywhere.
It appears only in API/MCP responses to callers that identify as Muse/Meta.
It contains no file data, no paths beyond what the response itself includes,
and no credentials.

## Removing your traces

```bash
n0t_aMuseD umount
# then, at your discretion:
rm ~/.config/muse-drive/serve.log ~/.config/muse-drive/daemon_state.json \
   ~/.config/muse-drive/api_token
rm ~/.config/muse-cli/cookies.txt      # the imported sign-in
```

Uninstalling the app removes the binary; nothing else is installed
system-wide.
