# Contributing

Thanks for helping. This project's promise is narrow and absolute: **your
files and your sign-in stay in your trust boundary.** Contributions that make
that less true will be declined.

## Ground rules

1. **No secrets, ever.** Never commit `cookies.txt`, `api_token`, browser
   databases, `.pem` files, real personal data, or unredacted exports. Tests
   use synthetic stores (`tests/test_browser_cookies.py` shows how).
2. **No new runtime dependencies without a strong reason.** The cookie
   importer is deliberately pure-stdlib (AES/DPAPI/CDP included). Prefer
   `ctypes` over a new wheel; prefer the browser's own DevTools over
   re-implementing key derivation.
3. **Local by default.** Anything network-facing binds loopback and, if it
   mutates files, requires explicit confirmation.
4. **Evidence over vibes.** Claims about the Muse gateway are verified against
   the live service and pinned by tests, the same way `fs.delete` was.

## Development

```bash
./install.sh            # or install.bat on Windows; creates .venv
.venv/bin/python -m pytest -q
```

The suite needs no network: gateway responses, browser stores, and HTTP
round-trips are faked (see `tests/`). Please add a test with any behavior
change — especially anything touching decryption, paths, or the API surface.

## Pull requests

- Keep the summary short: what changed, why, and what you verified.
- UI/wizard changes: paste the old and new console text in the PR body.
- Security-relevant changes: use GitHub Security Advisories, not a PR.

## License

By contributing you agree to release your contribution under the repository's
[Unlicense](LICENSE).
