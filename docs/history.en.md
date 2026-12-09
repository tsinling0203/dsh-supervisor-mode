# Receipt freshness and history maintenance

[中文](history.md) · [Commands](COMMANDS.en.md)

## Receipts expire

Queue completion checks the saved gate against current workspace bytes, HEAD, command, artifact patterns and round. Dependencies are checked before admission and again after obtaining the workspace lease. Stale passes never authorize a replacement execution.

| State | Action |
|---|---|
| awaiting_verification | Inspect edits, then `sw verify PARENT` |
| awaiting_review | Review the current round/files with `sw review PARENT --bg` |
| awaiting_confirmation | Confirm the current evidence with `sw confirm PARENT` |
| awaiting_integration | Inspect delivery, then `sw apply PARENT --apply --verify-origin` |

Origin gates retain full workspace fingerprints too. Even unrelated added files invalidate an old origin receipt. With no delivery conflicts, repeating verified application only reruns the origin gate; it does not recopy files. Changed delivery files remain conflicts. Legacy integration records without an origin fingerprint require reverification.

If a dependency changes after admission but before execution, the round is not_started and admission held, without consuming the automatic attempt budget. Once dependencies pass, a new round is admitted and any unfinished isolation/baseline setup still runs. Already-started workers are not automatically undone or redispatched.

Reverification does not make old reviews valid for new bytes. Reviews and confirmation bind to the current round/fingerprint. Restoring identical bytes can restore a fingerprint match. Receipts do not prove external services/environment remain unchanged. Leases coordinate participating processes sharing SW_HOME, not external editors; checks are not filesystem transactions.

## Segmented compression

```bash
sw history status
sw history compact
sw history compact --apply --bg
sw events --cursor 0 --limit 100
```

The active tail remains registry.jsonl; complete lines can be sealed as history/*.jsonl.gz, each at most 8 MiB uncompressed. Partial lines stay active. Compression removes no events. Existing integer cursors remain global logical byte positions across segments. Pages return first_cursor/end_cursor, at most 500 matches, scanning at most 1000 lines and roughly 2 MiB; one final complete line can exceed that byte budget by up to 1 MiB. Segment range metadata avoids loading the entire uncompressed history into memory.

Current-version append, query and maintenance share registry locks. Compression temporarily blocks those operations without stopping model processes. Use --bg for large histories. Its returned file receives a final result, including state=error on failure; a sibling .log retains details. Some maintenance may have completed before failure: inspect first, without redispatching workers.

Compression persists segments, a staged tail and rotation.json before switching the active file/layout. Read/write entry points recover interrupted switches; conflicting unknown content stops operations without automatic truncation. Segments have size, SHA-256 and gzip checks. An active-tail checkpoint detects common truncation/rewrites, not arbitrary external tampering. Malformed layouts are rejected before replacing active data.

Do not mix old CLI versions that access the raw layout directly. After compression, use events or HTTP /events.json for full history; the raw registry is only the tail. A new agent still starts at logical EOF without replaying history. An initial partial historical line is skipped once completed. Restart keeps the cursor; truncation/checkpoint errors stop consumption instead of resetting to zero. Invalid complete events are durably quarantined with raw bytes/positions in history/invalid.jsonl before advancing; they never trigger business actions. Ordinary event queries still reject corrupt lines.

## Explicit cleanup

```bash
sw inbox --peek
sw prune --days 7 --keep 20 --dry-run
sw prune --days 7 --keep 20
sw history compact --prune --keep-segments 8 --days 7
sw history compact --prune --keep-segments 8 --days 7 --apply --bg
```

Job prune protects active/verifying/reviewing/uncertain/pinned work, unread notices, dependencies and unresolved external links. --keep N retains the newest N terminal jobs regardless of age. Corrupt notices block cleanup rather than becoming implicitly acknowledged. Native harness session files remain untouched.

Event cleanup removes only an oldest contiguous segment prefix, after all conditions hold: the agent consumed each whole segment; sealing age exceeds days; at least keep-segments recent segments remain (minimum one); and no retained job, referenced dependency or unread notice needs that history. Missing/invalid consumer checkpoints prevent pruning. Prune guarded job records first before their history becomes eligible.

Deletion is opt-in. Without --apply the command previews its selections; unchanged state yields the same segments on application. Cleanup changes neither agent cursors nor notice content. Queries into deleted ranges explicitly expire; use history status first_cursor to choose a new starting point.

## Diagnostic and progress logs

```bash
sw logs status --file jobs/JOB/progress.jsonl
sw logs read --file jobs/JOB/progress.jsonl --cursor 0 --limit 65536
sw logs compact --file jobs/JOB/progress.jsonl                 # preview
sw logs compact --file jobs/JOB/progress.jsonl --apply --bg    # background
sw progress JOB -n 20
```

Supported paths are `pipeline.jsonl`, `patrol.jsonl`, `queues/scheduler-errors.jsonl` and `jobs/JOB/progress.jsonl`. Current writers and maintenance share a per-log lock. Once the raw tail reaches 1 MiB, the next append archives it into gzip segments of at most 8 MiB uncompressed each. Progress no longer discards all but the last 400 rows. All history is retained by default; notices, event consumer positions and job results are unchanged.

The original path holds only the active tail. Preserve its `.parts/` directory and `.index.json` together. `logs read` returns at most 65536 original bytes with a stable logical byte cursor across rotation. UTF-8 fragments may display replacement characters; cursor arithmetic still counts original bytes. Progress and daemon status read at most the last 64 KiB and show at most 1000 rows; use cursor reads for older samples or unusually long lines.

Compression verifies durable segments before committing its journal and clearing the archived tail. Recovery handles interruption between commits; corrupt segments or an unexpectedly changed raw tail prevent truncation. Uncommitted staging files are ignored by readers and removed by the next compaction. Use `--bg` for large files: the returned file holds the maintenance result, including state=error for processing failures. An `--out` inside SW_HOME must be `history/logs-NAME.json` to avoid overwriting task state.

Stop old agent/patrol/queue processes and other old CLI writers sharing SW_HOME before upgrading, then restart after updating. Old writers do not honor this lock or logical layout and must not be mixed. Diagnostic segments are not automatically pruned; job-local progress is deleted only by guarded job pruning. Daemon logs held open as stdout and standalone plan/capture logs remain outside this command's compression scope. Continuous output still consumes disk; monitor available space.

See [notifications](notifications.en.md) for delivery/body maintenance and [recovery](quality-recovery.en.md) for retained execution logs and orphan handling. The [workbench](workbench.en.md) now provides task/event pages. Combined long-running load and other transport environments remain on the [acceptance ledger](integration-plan.md).

## Closed execution logs

```bash
sw logs compact --file jobs/JOB/r1/events.jsonl
sw logs compact --file jobs/JOB/r1/events.jsonl --apply --bg
sw logs read --file jobs/JOB/r1/events.jsonl --cursor 0
```

Supported streams are per-round `events.jsonl`, `stderr.log`, `mirror.log` and `stdout.log`, `stderr.log`, `events.jsonl` under `quality/{baseline,verify,review,integration}-ATTEMPT`. Execution logs are never rotated automatically. Compression requires matching launch records, confirmed termination of supervisors, native processes and descendant groups, and no visible write handles for the current user. Linux uses `/proc`; other systems require `lsof`. Active, unknown, untracked legacy processes or unavailable handle inspection block compression.

Logical bytes, SHA-256 receipts, modification times, native exits and round metadata remain intact. `sw log`, result evidence and the workbench read the segmented view. The original path contains only the tail; use `logs read` for complete bytes. Continuation creates a new round without overwriting archived output. Corrupt segments invalidate the result summary while preserving independently observed native exit facts.

## Orphaned continue rounds in history

Before starting a new supervisor, `continue` clears the previous round's `pid` / `watcher_pid` / `launcher_pid` identities. If the OS kills the whole supervisor group right after that, the round may never receive a settlement, leaving an old job permanently `running` and protected from `prune` as in-flight work. Once the configurable `patrol.stall` lease has elapsed, `patrol` / `recover` now settle only a current `kind=continue` round that is not waiting in queue `pending` / `held`, still has no `exit`, and whose every PID identity, `meta.pgid` and process/engine process group is absent or exited: `exit` stays `null`, while an explicit `error`, `orphan-round.json`, one registry settle event and one notice are written. No model round is added and business work is never rerun.

The decision is rechecked under the job lock, so repeated patrol/recover calls and concurrent recoveries publish the fact once. Real exits, `orphan_active`, live processes with matching start identity, live group descendants, queue `pending` / `held` waits, active gates/reviews, and reused PIDs or groups whose start identity cannot be confirmed are never reclassified. The terminal record follows the normal guarded cleanup path: after notices are acknowledged `prune` may remove the job, while old round events, failing gate results and the original `error` evidence remain retained rather than being deleted by the unknown settlement.
