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

Notice indexes, read-body compaction and deferred delivery are described in the [notification guide](notifications.en.md). General log rolling, orphan command recovery and panel pagination remain on the [acceptance ledger](integration-plan.md). Per-round execution/gate/review results are retained; complete historical raw gate-log retention still needs unified maintenance.
