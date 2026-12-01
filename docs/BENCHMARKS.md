# Backup benchmarks

Every number here came from a real run on a real Muse workspace. Failures and
half-finished runs are listed too — a backup tool that only publishes its wins
is lying to you.

## What gets measured

`run_backup` records wall-clock seconds per phase and appends one JSON line per
run to `~/.config/muse-drive/backup-bench.jsonl` (never in the repo):

| Phase | What it covers |
|---|---|
| `probe_s` | `rclone lsd remote:` — auth + reachability check |
| `walk_s` | gateway folder enumeration, one round trip per folder |
| `dest_list_s` | `rclone lsjson --fast-list` of the destination, for skip-by-size |
| `upload_s` | gateway reads (2 MiB windows) piped into `rclone rcat` |
| `finish_s` | explicit `mkdir` for empty folders, sync deletes if requested |
| `total_s` | everything above |

The CLI prints a one-line benchmark after each run and the JSONLine holds the
full detail (files, dirs, bytes, uploaded bytes, failures, rclone/python
versions, platform).

Environment for all runs below: Windows 10 (10.0.26300), Python 3.12,
rclone bundled in `tools/`, destination `gdrive:00-INBOX/MuseWorkspace`.

## Reference measurements (gateway, 2026-12-01)

* `fs.read` responses clamp at **2,097,153 B** regardless of the requested
  length — asking for more just wastes a round trip.
* Sustained sequential reads: **~9.4 MB/s** (~0.18 s per 2 MiB window).
* `fs.write` must fit one Noise frame: 45,056 B succeeds, 49,152 B fails
  (base64 inflates by 4/3), hence the 44 KiB write chunk.
* `fs.list` latency is the walk's whole cost: one serialized round trip per
  folder over a single WebSocket.

## Runs

| Date (local) | Commit | Engine | Workspace | Result | Phases | Notes |
|---|---|---|---|---|---|---|
| 2026-12-01 ~13:00 | 08478bf | WebDAV hop (old) | ~1.8 GiB | **failed** | — | Stalled at 90 MiB of 455 MiB, 0 B/s: the gateway served an HTML error page as file content during a WAN hiccup. 23 files 404'd (negative stat cache, since fixed). Resumed additively after daemon restart. |
| 2026-12-01 14:34 | ee660f5 | streaming dry run | ~1.8 GiB | **failed (killed)** | walk never finished in ~40 min | Ran concurrently with a second run; stdout buffered, so no intermediate output. Killed. Lesson: don't run two backups at once, and the walk needs its own progress output. |
| 2026-12-01 14:52 | 348ca59 | streaming, additive | ~1.8 GiB (dest pre-state: 94 files / 62 MiB) | *running at time of writing* | — | Cold walk >15 min before any upload. Destination enumeration of 94 files via the shared rclone client_id took ~6 min — suspected Drive API throttling today. |

## Honest caveats

* The shared rclone Google Drive client_id is being retired during 2026 and is
  rate-limited when busy. Slow destination listings may be throttling, not
  code. See the README's BYO client_id note.
* Walk time scales with folder count, not bytes. A workspace with thousands of
  folders will always spend minutes before the first byte moves.
* Upload throughput mixes two ceilings: the gateway (~9.4 MB/s measured) and
  Google Drive's API. Whichever is lower wins; per-file rclone startup adds
  ~0.3–1 s per small file.
* Runs made before 2026-12-01 14:52 have no phase timings (the engine didn't
  record them yet); their notes come from observed behaviour and logs.
