# Command reference

**English** · [中文](COMMANDS.md)

`sw` is a single-file Python CLI (3.9+, stdlib only). Every command accepts `--home <dir>` (or `$SW_HOME`).

## Dispatch & execute

### `sw run "<task>" [options]`

Runs a worker in the foreground. Inside a DSH background job it **becomes a DSH job**:
visible in the Jobs panel, completion notification, `job_output` returns the final JSON.

```bash
sw run "use IANA zones in src/utils/date.ts, pass tests, reply DONE" \
  --cwd ~/code/proj --verify "pnpm test -- date" --timeout 1800
```

| Option | Meaning |
|---|---|
| `--cwd <dir>` | worker working directory |
| `--verify "<cmd>"` | re-runnable gate (runs automatically after settle) |
| `--expect <glob>` | artifact glob, repeatable |
| `--protect-tests` | save a test structure baseline before work; audit removed tests, fewer assertions and new skip/only/todo markers |
| `--baseline` / `--allow-preexisting` | run the gate before work; explicitly allow recognized existing failures only when requested |
| `--snapshot` / `--scope <glob>` | snapshot actual starting files; repeated scope globs reject changes outside the allowed paths |
| `--snapshot-max-mb` / `--snapshot-max-files` | limits: 100 MB / 10000 files by default; exceeding them prevents worker launch |
| `--strict-tests` | reject shell composition and common test selection/ignore flags |
| `--exclusive` | serialize participating jobs with the same SW_HOME and cwd, including baseline and automatic gates; queued jobs can be canceled |
| `--request-id <id>` | durable deduplication; replay the original job, reject conflicts, exit 3 when uncertain |
| `--timeout <sec>` | worker timeout (0 = none) |
| `--agent dsh\|codex\|claude\|opencode` | engine, default dsh |
| `--provider deepseek\|qwen\|opencode\|codex\|pro` | quota route (auto-generates an overlay) |
| `--model <id>` / `--effort <level>` / `--sandbox <mode>` | overrides |
| `--patch <yml>` | use an existing overlay (highest priority) |
| `--owner <session-id>` / `--quiet` | owner / suppress mirror output |

Output: `job_started` → `worker_session` → mirrored activity → final JSON.

### `sw dispatch "<task>"`

Detached (survives closing the session). **Not in the Jobs panel, no completion notice** —
attach a wake-up job: `sw wait <job> --timeout 3600` with `run_in_background: true`.

## Durable task pool

| Command | Purpose |
|---|---|
| `sw queue add "<task>" --job ID --verify "<gate>" [run options]` | Persist only; supports `--priority P0..P3` and repeatable `--depends-on ID` |
| `sw queue import --file tasks.json` | Validate the entire contract, execution settings and DAG before committing |
| `sw queue recover-import BATCH` | Explicitly recover a preparing batch after inspection |
| `sw queue start [--max-active N]` / `sw queue stop` | Background scheduling / pause admission; capacity defaults to 1, existing workers continue |
| `sw queue tick [--max-active N]` | One pass, respecting pause, capacity and dependency gates |
| `sw queue status [--owner ID]` | States, blocking reasons, capacity and scheduler status |
| `sw queue retry ID [--message "correction"] [--ack-uncertain]` | Explicit requeue; known live execution still blocks retry |
| `sw queue export [--out backlog.md]` | Generate a read-only Markdown view |

Every task needs a gate. Automatic attempts default to one; `--max-attempts 1..10` raises the explicit budget. P0 gets the next admission first; peers use FIFO, without interrupting active work. Isolated tasks require `apply --apply --verify-origin` before successors by default; `--delivery-only` opts out. `--require-review` and `--require-confirmation` add completion gates. Managed `continue` requeues; manual verification/review also obeys capacity.

Batch replay does not redispatch. See the [task pool guide](queue.en.md) for JSON examples and uncertainty/recovery semantics.

## Observe

### Notification indexes and maintenance

| Command | Purpose |
|---|---|
| `sw inbox [--owner ID] [--cursor TOKEN] [--limit 100] [--all] [--ack]` | Snapshot pages; ack only returned rows, with explicit ID acknowledgement retained |
| `sw notices status` / `sw notices check [--deep] [--bg]` | Counts and integrity checks; deep validates bodies |
| `sw notices backup [--file BACKUP.sqlite3] [--bg]` | Consistent backup, never overwrite an existing file |
| `sw notices compact [--days 7] [--keep 1000] [--apply] [--bg]` | Preview/compress old read bodies, keeping N latest read notices per owner |
| `sw notices compact --prune-read ...` | Explicitly remove read bodies without existing jobs, retaining deduplication IDs/acknowledgements |
| `sw notices compact --archive-legacy [--apply] [--bg]` | Archive legacy JSONL only after committed import |
| `sw notices flush [--bg]` | Retry pending delivery without executing workers; failures remain pending and return nonzero |

SQLite is authoritative; legacy JSONL imports transactionally. Invalid input or missing/damaged databases never become empty inboxes. See the [notification guide](notifications.en.md) for cursors and recovery limits.

### Event history maintenance

| Command | Purpose |
|---|---|
| `sw history status` | Available cursor range, active bytes, compressed segments and consumer position |
| `sw logs status/read --file jobs/JOB/progress.jsonl [--cursor 0 --limit 65536]` | Diagnostic/progress log pages using original byte cursors, including archived segments |
| `sw logs compact --file patrol.jsonl [--apply] [--bg]` | Preview by default; archive diagnostic or confirmed closed execution logs, retaining all history |
| `sw logs compact --file jobs/JOB/r1/events.jsonl [--apply] [--bg]` | Archive confirmed closed execution logs; unknown identities or open write handles block maintenance. See [logs](history.en.md). |
| `sw history compact [--apply] [--bg]` | Preview by default; segment/gzip compression preserving logical byte cursors |
| `sw history compact --prune --keep-segments 8 --days 7 [--apply] [--bg]` | Remove only consumed oldest prefix segments without retained-job/unread-notice protection |
| `sw prune --days 7 --keep 20 [--dry-run]` | Guarded job cleanup retaining the newest N terminal jobs; corrupt notices prevent deletion |

Stale dependency evidence appears as awaiting_verification / awaiting_review / awaiting_integration. Activation rechecks can hold a not_started round without executing it. Added origin files also expire integration evidence. See the [maintenance guide](history.en.md) for workflow, background results and recovery limits.

### Structured reports and external work

| Command | Purpose |
|---|---|
| `sw result get JOB [--round N]` | Current/historical report, process evidence, gate/review and linked jobs |
| `sw result submit JOB --round N --file report.json` | One bounded report per round, idempotent identical replay; cannot override execution facts |
| `sw jobs attach JOB --round N --file link.json` | Link an external experiment/export, required by default; no process takeover |
| `sw jobs status JOB [--round N]` | Bounded local evidence observation with explicit missing/stale/unknown states |

Workers may write `SW_REPORT_FILE` for automatic ingestion. Required unresolved jobs reserve queue capacity and block successors; explicitly verify after completion. Canceling a worker does not stop external work. See [results and linked jobs](results.en.md) for schemas, read limits and retry rules.

### General observation

| Command | Meaning |
|---|---|
| `sw brief <job> [--json]` | one-line progress (<1s) |
| `sw ps [--state running] [--json]` | global one-line view |
| `sw progress <job>` | patrol sampling history |
| `sw log <job> [-n 40] [--follow]` | event stream |
| `sw status <job>` / `sw list` | full meta / list |
| `sw dashboard [--serve] [--open]` | HTML dashboard |
| `sw inbox [--mode followup\|inject] [--ack]` | completion notices |

## Verify & repair

| Command | Meaning |
|---|---|
| `sw verify <job> [--cmd] [--expect]` | re-run gate → `verdict.json`, exit 0 on pass |
| `sw verify <job> --check` | compare the last passing workspace/artifact fingerprint without running the gate; exit 1 if stale |
| `sw recover <job> [--apply] [--ack-uncertain]` | reconcile worker/completion interruption, observed exit/session and current receipts, or acknowledge unknown; an orphaned continue round past its lease settles as settled/unknown with `exit=null`; no execution; [guide](quality-recovery.en.md) |
| `sw verify <job> --allow-test-changes` | re-run the gate and explicitly accept this run's test audit warnings, recorded in `verdict.json` |
| `sw continue <job> "<diff>"` | resume worker session/thread, re-run gate after |
| `sw review <job> [--bg]` | read-only review (default dsh) → `review.md` + `VERDICT` |
| `sw plan "<goal>" [--bg]` | read-only plan (default dsh) → `plans/<ts>-plan.md` |

`--bg` returns in ~0.05s and writes the result in the background; without it the command blocks the conversation.

```bash
sw run "fix date conversion, preserve tests, reply DONE" --cwd ~/code/proj \
  --verify "pnpm test -- date" --protect-tests
sw verify <job> --check
```

The optional test audit saves `test-baseline.json` before work and keeps that baseline across rounds.
It recognizes some test cases, assertions and skip markers in common Python / JS / TS / Go test files.
These heuristics cannot prove that test semantics remain as strong. Legitimate refactors may trigger warnings.
After inspecting the diff, use `--allow-test-changes` to approve warnings for one verification; the gate and artifact checks must still pass.
Approval neither updates the baseline nor carries over to the next verification.

Verification records a SHA-256 fingerprint of file contents, permissions, symlink targets and Git HEAD when the gate finishes.
Git workspaces respect ignore rules; other directories skip dependency and cache folders.
Explicit `--expect` artifacts are included even if ignored. sw's own state directory is excluded.
External content behind symlinks is not recursively fingerprinted.
`--check` compares the receipt and saved gate/artifact rules without running tests or changing dashboard state.
Re-run verification after changes to code, unignored new files, artifacts or HEAD.
Legacy receipts without fingerprints require fresh verification.

The worker must have settled before verification. Continuing during verification is rejected; `sw wait` includes the automatic gate.
Each new round clears prior verification, review and result data.

### Baseline, scope and restore

```bash
sw run "fix date conversion" --cwd ~/code/proj \
  --verify "python3 -m unittest discover -s tests" --baseline --protect-tests \
  --scope "src/date.py" --scope "tests/test_date.py" --exclusive --request-id date-fix-1
sw diff <job>
sw restore <job>                 # preview
sw restore <job> --apply         # back up, then restore recorded changes
sw confirm <job> --note "reviewed results and diff"
```

Baseline tests run in the actual cwd before the worker, including the command's own side effects.
The snapshot is captured afterward, preserving dirty starting content. Subsequent rounds retain the original baseline.
Failure comparison recognizes some pytest, unittest, Go and TAP identities, not assertion semantics.
A nonzero gate still fails by default. Only `--allow-preexisting` permits identified existing failures for the same command.
Unknown formats, incomplete failure IDs, timeout and changed commands stay failed. Actual exit codes and details remain in the receipt.
Full output lives in `baseline-gate/` and `verify-logs/`; responses contain bounded tails.

Snapshots/diff/scope use tracked and unignored Git files, or a plain directory with dependency/cache exclusions. Git submodule contents are unsupported.
Scope uses Python fnmatch on relative paths; `*` may cross path separators. Ignored files and external symlink content are excluded.
Restore handles only additions/modifications/deletions recorded at delivery; later edits and changed snapshots are rejected.
`diff` preview does not refresh the restore checkpoint. Backups are retained under `restore-backup-*`; multi-file restoration is not transactional.
Restoration clears verification/review/confirmation and leaves Git history and HEAD unchanged.
Scope violations also block success when no gate is configured.

Exclusive mode coordinates only participating jobs with the same state root, not editors or other processes.
Confirmation is optional, checks fresh passing evidence and no failed/error review, and does not authenticate a human operator.

### Isolated workspaces and delivery integration

```bash
sw run "fix date conversion" --cwd ~/code/proj --isolate git \
  --verify "python3 -m unittest discover -s tests" --provider qwen
sw apply <job>                          # preview
sw apply <job> --apply --verify-origin   # back up, copy delivery, rerun gate
sw unapply <job>                        # preview undo
sw unapply <job> --apply
```

Copy mode works with Git and plain directories. Git mode requires a repository root with HEAD, creates a detached worktree and overlays actual starting files, including dirty content and deletions.
Setup leaves the origin working tree/index intact. The isolated index is not a copy of the origin index; native Git object/config sharing still applies. Neither mode is a sandbox.
Ignored files, dependencies and caches are excluded. Repeat `--share-dependency node_modules` to explicitly link dependencies; shared content is writable and not isolated.
Workers, baseline tests, gates and continuation use the isolated `cwd`; `origin_cwd` records the original. Isolation implies bounded snapshots.
Restore operates on the isolated workspace; apply/unapply operate on the origin.

Apply requires fresh passing evidence and no failed/error review. Origin file changes or a changed Git HEAD/branch prevent integration.
Delivery files are staged and hashed, originals backed up under `integration-backup-*`, and intent written to `integration.json` before mutation.
`--verify-origin` reruns the saved gate in the origin. Its side effects are explicit; undo covers only recorded delivery files, not all project changes or Git history.
Replaying an applied delivery performs no additional writes. Further delivery after application requires a new job.
Undo checks current file contents and backup integrity. Multi-file application/undo is not transactional.
Interrupted operations stay applying/reverting without automatic retry. After inspecting the backup, `unapply --apply --ack-uncertain` explicitly recovers the interrupted operation; unrelated changes still conflict.
Prune unregisters eligible Git worktrees before removing their records. Pin valuable deliveries until integration and Git archival are complete.

### Requests, notifications and retention

Run/dispatch/continue accept request IDs of 1–128 characters. Retry with the same arguments and cwd.
Admission is persisted before execution. An interrupted or unfinished request replays the original job with `request_status=uncertain` and exit **3**, without launching another worker.
Inspect status/wait/events before making another side-effect request. Dispatch returning queued means admission, not completion.

| Command | Meaning |
|---|---|
| `sw events [job] [--owner ID] [--cursor 0] [--limit 100]` | lifecycle pages, max 500 results / 1000 scanned lines; next byte cursor; partial lines wait, corruption/truncation errors explicitly |
| `sw inbox --owner ID --ack-id ID` | idempotently acknowledge a stable ID; `--ack` retains bulk acknowledgement |
| `sw admin <job> pin\|unpin` | protect a record from prune |
| `sw admin <job> archive\|unarchive` | hide/restore terminal records in default list/dashboard; `list --all` includes archives |
| `sw admin <job> retire\|unretire` | prevent/allow continuation without deleting native sessions |
| `sw metrics [--owner ID]` | verification coverage/pass rate, first-round passes, duration median including verification and sample count; unknown tokens/cost are null |

Notice IDs depend on job, owner, round and conclusion. Duplicate cleanup/notify calls deduplicate; a new conclusion can produce a new notice.
Writers and acknowledgements use the transactional index. Legacy read flags/IDs are preserved; missing IDs receive stable legacy IDs. --ack affects only the returned page. See the [notification guide](notifications.en.md).
`/events.json?job=...&owner=...&cursor=0&limit=100` provides the same read-only query without advancing the agent cursor.
The workbench uses `/overview.json?owner=ID&limit=20&cursor=...` for stable-order pages and whole-scope counts, and `/job.json?job=JOB&owner=ID&round=1` for historical execution/verification details. Event `cursor=first` explicitly selects earliest retained history. See the [workbench guide](workbench.en.md).
Logical byte cursors survive history compact. Explicitly deleted ranges expire; truncation/checkpoint failures never reset consumption automatically. Exact owner filtering is not HTTP authentication.
Prune protects active, verifying, watched, pinned and unread records. See the [capability comparison](reference-integration.en.md) for adopted and deferred functionality.

## Engines & quota

```bash
sw models
sw config show
sw config set worker.provider qwen
sw config set worker.model deepseek-v4.1-flash
sw config set worker.effort high
sw config set patrol.interval 120
sw config unset worker.provider
```

Precedence: **per-call flags > `worker.<engine>.*` > `worker.*` > preset defaults**.

| provider | engine | model | effort |
|---|---|---|---|
| (default) | dsh | deepseek-v4.1-flash (opencode-go) | high |
| `qwen` / `opencode` | dsh | deepseek-v4.1-flash | high |
| `deepseek` / `pro` | dsh | deepseek-flash / deepseek-v4-pro | – |
| `codex` | codex | gpt-6.1-sol | high |
| `agy` | agy | Antigravity default | optional | `agy --new-project --print`; 14–17s small tasks |

## Daemons

| Command | Meaning |
|---|---|
| `sw serve [--port 8766] [--no-keepalive]` | returns after verified readiness; health is read-only, other reads keep patrol/agent alive by default |
| `sw serve --stop [--instance ID]` | verifies ownership, PID start and health before signaling; [lifecycle](host-lifecycle.en.md) |
| `sw patrol start\|restart\|stop\|status\|tick [--instance ID]` | reconciliation, stall alerts, orphaned continue rounds settled as unknown after the `patrol.stall` lease, and elapsed idle-hour exit; explicit restart for old code |
| `sw agent start\|restart\|stop\|status\|tick [--instance ID]` | event consumer; verified instance/start/health before stop; restart preserves cursor |

Status includes actual `record.options`, `version_current` and uncertainty `reason`. Keepalive does not replace old code; outcomes live in `serve.keepalive.json`. See [ownership and upgrades](host-lifecycle.en.md).

Pipeline keys (`sw config set pipeline.*`): `autoReview` (false), `reviewAgent` (dsh),
`autoContinueOnVerifyFail` (1), `autoContinueOnReviewFail` (1), `autoContinueOnStall` (0), `maxRounds` (3).

The first consumer start skips history at the end of the registry. Restarts retain `agent.offset` and consume events written during downtime.
Only complete, successfully handled events advance the cursor. Partial JSONL waits for completion; handler failures retry.
Malformed complete lines are logged to `pipeline.jsonl` and skipped. Consumers share a file lock.
Events from earlier rounds or canceled jobs cannot trigger another round. Settle events are published after automatic verification finishes.

## Ops

`sw doctor` · `sw cancel <job>` · `sw reap` · `sw prune [--days 7] [--keep 0] [--dry-run]`

On POSIX, new workers have independent process groups. Cancellation and timeout send TERM, wait up to two seconds, then send KILL.
A mismatched recorded PID start identity prevents signaling. Legacy jobs without process group records signal only their PID.
Canceling a terminal job sends no signal; watcher cleanup cannot overwrite `canceled`.

## Exit codes

| Command | 0 | non-zero |
|---|---|---|
| `sw run` | outcome ok and gate not failed | otherwise |
| `sw verify` | verdict pass | fail |
| `sw review` | verdict pass | fail / error |
| `sw wait` | all settled and not failing | any failure |
| `sw doctor` | environment ready | missing dsh or credentials |
