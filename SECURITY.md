# Security policy

## Reporting a vulnerability

Use GitHub's private reporting: the **Security** tab → **Report a
vulnerability** (Security Advisories). If that is unavailable, open an issue
that says only "security report — please enable a private channel" and wait
for a maintainer to respond there. Do not include the exploit details in a
public issue.

## What a report must never contain

- Cookie values, session tokens, API tokens, or passwords — ours or anyone
  else's. Redact them; reproduce with a disposable account.
- Another person's files, messages, or personal data. This project exists
  because taking copies of your own data matters; it does not extend to
  anyone else's.
- Screenshots that show a token file, `api_token`, or `cookies.txt` contents.

## Scope

In scope: the daemon (WebDAV + `/api/v1`), the MCP server, the browser-cookie
importer (discovery, decryption, temporary profiles), the wizard, and the
backup path. Out of scope: Muse's own service, rclone internals, and anything
requiring a rooted/kernel-level attacker on the same machine.

## Ground rules the code already tries to keep

- Local services bind loopback only; the API needs a `0600` token.
- No telemetry, analytics, or update pings.
- Cookie values and file content never appear in logs or errors.
- Destructive operations require explicit confirmation.
