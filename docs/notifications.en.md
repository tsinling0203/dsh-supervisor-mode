# Notification indexes, paging and retention

[中文](notifications.md) · [Maintenance](history.en.md) · [Commands](COMMANDS.en.md)

Notifications use Python's standard-library SQLite at `$SW_HOME/notices/index.sqlite3`, indexed by owner, unread state, sequence and job. Acknowledgement no longer rewrites entire JSONL files. Owner/ID pairs are unique; acknowledgements are monotonic. Bodies and deduplication IDs have separate retention.

```bash
sw inbox --owner SESSION --limit 100 --peek
sw inbox --owner SESSION --limit 100 --ack
sw inbox --owner SESSION --cursor 'returned cursor' --limit 100 --ack
sw inbox --owner SESSION --ack-id NOTICE_ID
sw inbox --owner SESSION --all --mode followup
```

Default: unread only, 100 items per page; limits 1–500 and roughly 2 MiB of body reads. count is page size, unread is the owner's remaining unread count, and has_more refers to the current snapshot. **--ack acknowledges only the returned page**, never unseen notices. --peek prevents acknowledgements while still validating IDs. Explicit IDs may be outside the page but must belong to the exact owner; unknown IDs roll back the whole acknowledgement.

Cursors bind database identity, owner, mode, inclusion of read records and a maximum sequence. New notices arriving during paging belong to the next fresh query. Changing filters requires a new query. Body compression/deletion preserves positions; database replacement or unavailable backup snapshots reject old cursors. Returned rows describe pre-ack state; unread reflects the acknowledgement. --all includes read rows. Select followup/inject to retrieve message text; reading never sends it externally.

## Legacy import

Existing notices/*.jsonl files import automatically. File fingerprints/hashes avoid rereading unchanged sources. Changed sources validate and import transactionally. IDs, exact owners and read flags remain; missing IDs receive stable legacy IDs, and missing owners use filenames. Records retain explicit owners despite sanitized filename collisions.

Import never deletes or rewrites sources. Corrupt/partial/duplicate-field/non-regular/invalid records and ID conflicts roll back import rather than becoming acknowledgements. FIFOs never wait for writers. Reimporting unread copies cannot undo acknowledgement or resurrect removed bodies. Interrupted initial schema creation can retry. Once a database identity is registered, missing/damaged/mismatched databases fail instead of creating an empty inbox.

Legacy JSONL is not the live store for new notices. Do not mix old CLI versions that read/acknowledge only JSONL; they cannot see database-only notices. Inspect old processes before migration maintenance.

## Checks and backups

```bash
sw notices status
sw notices check
sw notices check --deep --bg
sw notices backup --file /absolute/notices-backup.sqlite3
```

Status reports totals, unread/compressed/tombstone counts and stored body bytes. Check validates database integrity; deep also validates all payload hashes/compressed content. Backup uses a consistent SQLite snapshot and verifies it, refusing existing destinations. --bg is available.

The store uses WAL/FULL synchronization, local file locks and private database permissions; keep it on a supporting local filesystem. This is not cross-machine synchronization. A backup contains committed inbox state at its snapshot, not later notices/acknowledgements, jobs/outbox or legacy sources. Restore only offline from a verified same-store backup, retaining original files for inspection; there is no automatic database-overwrite recovery command.

## Deferred delivery

Completion first persists jobs/JOB/outbox/ID.json, inserts the stable ID, then removes the intent. Store errors preserve worker exit/verification facts; status exposes notice_pending. Queue tasks show awaiting_notice, retain capacity and block successors rather than rerunning completed business work.

```bash
# After inspecting and repairing the store/legacy source:
sw notices flush
sw inbox --owner SESSION --peek
```

Agent ticks and queue admission also retry bounded pending batches. The agent still skips historical events on initial startup. Flush retries only notifications, never worker execution; failures remain pending and return nonzero. Crashing after commit but before intent removal reuses the same ID without undoing acknowledgement. Prune protects pending jobs.

Older completion-storage errors with a successful execution receipt become uncertain, requiring inspection instead of automatic budget retries. Failure to write the intent itself still requires examining execution evidence and the complete state root.

## Body maintenance

```bash
sw notices backup --file /absolute/notices-backup.sqlite3
sw notices compact --days 7 --keep 1000
sw notices compact --days 7 --keep 1000 --apply --bg
sw notices compact --archive-legacy --apply --bg
sw notices compact --prune-read --days 30 --keep 1000
sw notices compact --prune-read --days 30 --keep 1000 --apply --bg
```

Preview is default. --apply modifies bodies. Keep protects the latest N read notices per owner; unread records are never selected. Both notice and acknowledgement age must exceed days; unparseable dates are retained. Normal compaction gzip-compresses bodies, preserving readable content, IDs, cursors and acknowledgement state.

--prune-read deletes only read bodies without existing job records. IDs, owners, sequences, conclusion identity and read state remain as compacted records. Replays cannot create new unread notices. These deduplication records do not automatically expire: smaller than bodies, but not fixed-size storage for infinite history.

--archive-legacy compresses imported sources into notices/legacy only after database commit and a source-content check, then removes the original JSONL. It neither acknowledges notices nor changes database bodies. Interruptions may leave extra archive copies; retries remain idempotent. Backups/archives are not automatically deleted by body cleanup.

Background work returns a final JSON path and sibling log. Failures record state=error; logical changes may precede a later space-reclamation failure, so inspect before retrying. Maintenance holds the notice lock and may delay other notice access without redispatching workers. It does not delete task records or native sessions.

General log maintenance, orphan execution recovery and panel integration remain on the [acceptance ledger](integration-plan.md).
