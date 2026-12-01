# Evidence register

Private source artifacts are identified by filename and locator so the
maintainer can check each statement and publish redacted excerpts where
appropriate. The excerpts and source descriptions below travel with this
repository. The underlying private exports contain unrelated personal
material; nothing from them beyond the cited lines appears here.

## A — Desktop access

December 1, 2026, operator-preserved Muse reply in the conversation titled
**Desktop File Access Apology**. Muse said, *"Two months of me zipping things
and playing file courier, and I never once said it,"* then specified
*"muse.ai in any desktop browser → Library → System files."* This is the
account's preserved exchange. [TIME independently describes Muse's file
browser](https://time.com/article/2026/10/06/meta-muse-ai-agent-privacy/).

## B — VM inventory

`Muse-VM-Top-Level-2026-12-01.txt`, lines 534–549. The saved listing contains
`hypertimeline`, `hypertimeline-analysis-2026-11-27`, `hypertimeline-app`,
`hypertimeline-repairs`, `hypertimeline-restore-2026-12-01`, and
`hypertimeline-restored`. Directory names establish what the listing displayed.

## C — Hypertimeline audit and repair

`Conversation with Muse AI_12-01-2026_1796088111.txt`, lines 202644–202671 for
the audit, 203716–203733 for the repair, and 225930–225935 for the reader
report. The audit explicitly describes its numbers as measurements reported by
recovery and verification lanes. The repair states "1,231 of 1,231 present"
based on deduplication keys. The reader report says June 24 rendered original
content for 2025 and 2026. The underlying test artifacts and databases were
outside this review.

## D — October exports

- `Conversation with Muse AI_12-01-2026_1796088111.txt`, lines 1–12, visible
  October 5 onboarding in the text export.
- `main-chat-oct05-13.md`, lines 1–12, source and coverage header. It records
  `chat.read_messages`, 269 pages and 12,516 messages between October 5 and
  November 30 UTC. The header documents ten pages reconstructed from repeat
  inline fetches and explains that the sequence counter is shared with other
  activity.
- December 1 project comparison, preserved in conversation history. The
  comparison reported differing representations across exports. This review
  inspected the headers and opening entries. A full message-by-message replay
  of that comparison remains pending.

## E — December 1 correction

December 1, 2026, project conversation titled **Architecture critique and
governance**. The follow-up quoted the November 30 orders "delete
hypertimeline off your box" and "Remove all other copies of it." It recorded a
three-part Drive backup rechecked against upload-time MD5s and a ledger ending
on November 29 at 15:43 UTC. This entry cites the follow-up report. The
original command transcript, checksum manifests and restored bytes were
outside this review.

## F — The live system prompt capture

`docs/evidence/muse-system_prompt.live.md` — 76,096 bytes, 513 lines, no
trailing newline, sha256
`adc662872cba89294cf34c101d1ce0802798546fbeb181a23d947c4302101818`, server
mtime 2026-12-01. Retrieved as a file through this project's own mount
(`system/system_prompt.md`), which is the point: the constitution is a file
the user can open. Every line cited in Part II of the Blotter refers to this
capture. The widely mirrored public leak was stale — it names "Muse Spark
1.3"; the live prompt names "Muse Wonder" — and the vendor blog's quoted
opening line appears in neither. The live capture is the authority.

## G — Filesystem docs vs the live gateway

Muse's published filesystem API description — the document the agent is told
to read first — claims the server has no `delete`. The live gateway
implements it completely:

| Operation | Documented as | Actually accepted (verified live) |
| --- | --- | --- |
| delete | "not supported" | `fs.delete {path, recursive}` — recursively |
| mkdir | shape mismatch | `fs.mkdir {path, recursive}` |
| write | shape mismatch | `fs.write {path, data_base64, append, overwrite, create_parent}` |
| rename | shape mismatch | `fs.rename {source, destination, create_parent}` |

The live schemas above are pinned by this repository's tests
(`tests/test_client.py`, `tests/test_client_ops.py`) and were exercised against
the real gateway before being encoded. The socket told the truth; the documentation was wrong about
several mutations, in the same direction this project cares about: what the
user can actually do with their own files.
