# Backup benchmarks

Every number here came from a real run on a real Muse workspace. Failures and
half-finished runs are listed too — a backup tool that only publishes its wins
is lying to you.

## Method

**Question.** Where does a workspace backup spend its wall-clock time, and what
is the actual ceiling on throughput?

**Hypotheses.**

- H1: the gateway is the slow half. Every request (list, read, write) is
  serialized on one Noise WebSocket, so upload throughput cannot exceed gateway
  read throughput, no matter how many rclone workers overlap it.
- H2: the cold walk dominates start-up cost. One round trip per folder means
  time scales with folder count, not bytes.
- H3: destination listing is fast in steady state. If it is not, the shared
  rclone Google Drive `client_id` is being throttled, not our code.

**Variables.**

- *Independent:* engine revision (WebDAV hop vs. direct gateway→rclone stream),
  run mode (dry run / additive copy / sync), workspace size.
- *Dependent:* per-phase seconds (`probe_s`, `walk_s`, `dest_list_s`,
  `upload_s`, `finish_s`, `total_s`), bytes moved, files skipped/failed.
- *Controlled:* same machine, same Python/rclone versions, same destination
  remote, same workspace snapshot, **one run at a time** (two concurrent runs
  share the single gateway socket and invalidate each other's numbers).

**Protocol.** The program records the data, not the author:

1. `run_backup` takes `perf_counter()` stamps at every phase boundary and
   returns them in the summary.
2. While the walk runs, `walk_workspace` fires a progress callback after
   **every folder**; the CLI journals it live as a JSON line
   (`{"kind":"walk","dirs":…,"files":…,"bytes":…}`) at most every 15 s.
3. Upload progress journals the same way every 30 s.
4. The final run record (`files`, `dirs`, `skipped`, `uploaded_bytes`,
   `timings`, failures, versions, platform) is appended last.
5. Everything lands in `~/.config/muse-drive/backup-bench.jsonl`, one JSON
   object per line, outside the repo (workspace paths are the user's data).
   A killed backup keeps every line it already wrote — the closing record is
   just the last chapter, never the only evidence.

**Falsification.** H1 dies if `upload_s` is consistently longer than
`bytes / 9.4 MB/s` (some other ceiling is binding). H2 dies if `walk_s` is
small relative to `total_s` on a large folder tree. H3 dies if
`dest_list_s` stays minutes-long across runs (then it is throttling).

**Threats to validity.** Cold vs. warm gateway cache changes `walk_s` by an
order of magnitude; WAN conditions change `upload_s` per run; Drive quotas
throttle the shared `client_id` variably. Single runs are anecdotes — the
journal accumulates so trends, not one-off numbers, are the evidence.

**Hand notes policy.** Notes come from logged data. The single exception is a
post-mortem for a failure the program could not diagnose itself; such notes
are marked *(post-mortem)* in the table.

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
| 2026-12-01 ~13:00 | 08478bf | WebDAV hop (old) | ~1.8 GiB | **failed** | — | *(post-mortem)* Stalled at 90 MiB of 455 MiB, 0 B/s: during a WAN hiccup the gateway served an HTML error page as file content, and 23 files 404'd off a negative stat cache (since fixed). Resumed additively after daemon restart. |
| 2026-12-01 14:34 | ee660f5 | streaming dry run | ~1.8 GiB | **killed** | no data | Ran concurrently with a second backup; two runs share one gateway socket, so its numbers would have been worthless anyway. No phases recorded — this run predates benchmarking. |
| 2026-12-01 14:52 | 348ca59 | streaming, additive | ~1.8 GiB (destination pre-state: 94 files / 62 MiB) | **killed** | no data | Predates the live journal; killed on purpose rather than let an unrecorded run finish. Cold walk past 15 min before any upload; 94-file destination listing took ~6 min (throttling suspect). Superseded by the instrumented run launched immediately after. |

Rows for instrumented runs are transcribed from `backup-bench.jsonl` only. If a
row has numbers, the program wrote them.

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
