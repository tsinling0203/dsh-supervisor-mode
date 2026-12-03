# Reference capability comparison and integration

[中文](reference-integration.md) · [Commands](COMMANDS.en.md)

Reviewed on 2026-12-01, using pinned local clones:
[dsh-task-suite](https://github.com/qiqll/dsh-task-suite/tree/15f3e1af1f49db94a3fa22ed971b1bbd74d81ed5) and
[harness-supervisor](https://github.com/Chenpi-Sakura/harness-supervisor/tree/b67ab392e5e8a08f46d4d727a2aaa2708772d5e7).
The Python 3.9 CLI uses independent implementations with the standard library. See [NOTICE](../NOTICE.md) for attribution and MIT terms.

| Capability | Integration and limits |
|---|---|
| Test weakening audit | `--protect-tests` covers removed cases, fewer assertions, skip/only/todo, commented assertions and test filtering configuration; heuristic warnings can be explicitly approved once |
| Machine acceptance and artifacts | Existing gates and globs, with SHA-256 receipts and `verify --check` |
| Before/after test comparison | `--baseline` runs the same gate before the worker; recognizes some pytest, unittest, Go and TAP failure identities |
| Existing failures | Fail by default; `--allow-preexisting` explicitly permits identified existing failures while keeping the actual exit code; unknown formats, timeout and changed commands stay failed |
| Test command constraints | Optional `--strict-tests` rejects shell composition and common selection/ignore flags; no guessed runner coverage |
| Git and plain directory snapshots | `--snapshot` captures actual starting files, including dirty content; respects Git ignore and dependency/cache exclusions, bounded to 100 MB / 10000 files by default |
| Isolated workspaces and controlled integration | `--isolate copy/git` preserves dirty files; detached worktree setup leaves the origin index intact; apply stages verified delivery and backs up originals, unapply supports undo and explicit interrupted-operation recovery |
| Change and scope audit | `diff` lists additions/modifications/deletions; `--scope` prevents passing after out-of-scope changes; ignored files are excluded |
| Restore | Preview by default, explicit `--apply`, backup first, only recorded changes; refuse later edits, no automatic Git reset |
| Serial workspace access | Optional `--exclusive` across participating jobs with the same SW_HOME and cwd, including baseline and automatic gates; no coordination with editors or other state roots |
| Final confirmation | `confirm --note` checks verification, review and fingerprint before recording a conclusion; optional, not human identity authentication |
| Event recovery | Durable cursor, complete lines, consumer lock, retries and round guards; initial start skips history |
| Bounded lifecycle history and compression | events/API pages preserve logical byte cursors across segmented gzip compression; separate consumer position, write-ahead recovery, integrity checks and guarded pruning; removed ranges explicitly expire. See the [guide](history.en.md) |
| Progress and diagnostic log retention | Cooperative logs archive their 1 MiB tail into verified gzip parts; journal recovery clears raw bytes only after verification. `logs read/compact --bg` preserves byte cursors; progress/status use bounded tails and retain older samples. Closed worker/quality streams support manual compression with original receipts preserved. See the [guide](history.en.md) |
| Request idempotency | `--request-id` on run/dispatch/continue persists admission before execution; reject conflicts, return exit 3 for uncertain outcomes without repeating work |
| Durable notifications and retention | SQLite transactions, snapshot paging, ID/page acknowledgement, legacy import, read-body compression, durable dedup IDs, consistent backups and outbox retries without rerunning completed work; no external messaging. See the [guide](notifications.en.md) |
| Record lifecycle | Reversible pin/archive/retire; prune protects active, verifying, watched, pinned and unread records; native session files remain |
| Ownership | Exact owner filtering for overview jobs and notices; local HTTP still has no authentication |
| Paginated workbench and execution evidence | Core display integrated: session/global scope, whole-scope counts, numeric round logs, observed exit/report separation, gate/review/current queue blockers, event pages, unknown cost and stale errors. Historical rounds remain read-only. Components/HTTP/React fixtures plus actual DSH Web slots, authenticated reads and a native DSF worker passed. See the [guide](workbench.en.md) |
| Explicit panel actions | Current-round cancellation, continuation, background verification/review and displayed-ID notice acknowledgement use authenticated Host RPC, mutation-lock state guards and durable replay protection; this does not implement ACP or live steer |
| Metrics | Verification coverage/pass rate, first-round passes and duration samples; unknown tokens/cost remain null |
| Native session continuation | Existing CLI session/thread support retained; no claimed live process takeover or ACP support |
| Process handling | Independent worker/gate process groups, TERM then KILL, PID identity checks and legacy PID compatibility; Windows not tested |
| Host assets and service ownership | Core integrated: byte verification, atomic installation, immutable snapshots, actual child ownership, lifecycle pipes, borrowing/shared replacement and independent daemon identity/upgrades. Actual DSH Web cold disable/re-enable retained records/notices; a native worker survived Host shutdown and completed in the same round. See the [guide](host-lifecycle.en.md) |
| Priority pools and dependency DAGs | Core integrated: P0–P3 with FIFO peers, admission capacity, failed-dependency blocking, review/confirmation/integration gates, batch journaling and uncertainty recovery; authoritative JSON and read-only Markdown. See the [guide](queue.en.md) |
| Per-round reports and external jobs | Core integrated via result get/submit and jobs attach/status: report/exit separation, round-local gates/reviews, bounded local evidence, PID identity, unknown/stale/missing artifacts, required completion gates without automatic redispatch; see the [guide](results.en.md) |
| Completion logs and orphan recovery | Core integrated: independent raw gate/review attempts, identity before exec, live-descendant protection and current receipt recovery; unknown outcomes reserve capacity, explicit completion-only retries preserve worker rounds and patrol notices deduplicate. See the [guide](quality-recovery.en.md); general log rotation and long-term load auditing remain in progress |
| Worker exit facts and interrupted supervision | Core integrated: independent native-exit witness, stream receipts and retained timeout; restores result/session/current gate without a replacement. Observer loss stays unknown, cancellation verifies the original group, and native ali DSF recovery plus same-session continuation passed; see the [guide](quality-recovery.en.md) |

Still in the broader integration goal: active P0 preemption and editable Markdown conflict handling, automatic merge/commit attribution policies, MCP/IPC and general ACP adapters, live steering and permission dialogs, cross-host wake routing, remote external-job adapters, token provenance, intra-segment sparse indexes and maintenance of other log types. Authenticated read RPC is integrated and actual Web hosting has passed; desktop IPC and cross-machine deployments still need their environments.
These require further implementation or host verification. The [acceptance ledger](integration-plan.md) keeps the full objective open; this milestone does **not** claim all upstream advantages are complete.

Offline tests use the real CLI with temporary directories and a local fake dsh. The first native DSH file task on 2026-12-01 hit the OpenCode Go monthly quota (HTTP 429), correctly recording execution error and failed verification.

At the user's direction, the native check was repeated on **ali token plan DSF** with `--provider qwen --model deepseek-v4.1-flash --effort high` (underlying provider `qwen-token-plan-cn`). On macOS, the following passed:

- Create `a.txt=ok` with starting baseline, snapshot and exclusive workspace access; automatic gate, fingerprint check and confirmation passed.
- Continue the same native session, preserve `a.txt` and create `b.txt=second`; the second gate and fingerprint check passed.
- Replaying the continuation request ID created no third round; lifecycle pagination and acknowledgement of both notices passed.
- Restore preview listed both added files. Applying restoration backed them up, removed them and invalidated prior verification evidence.

Most further checks use ali/qwen. On 2026-12-02, after the user reported restored OpenCode Go availability, a native `--provider opencode` file task passed with exit 0, correct artifact and passing gate. This does not validate other engines, Windows or deferred functionality.

A subsequent native check configured qwen as the default without a per-run provider override. DSF read actual dirty starting content in a detached worktree, produced delivery without touching the origin, and passed preview, backup/application, origin gate and undo. Background plan/review used the same default route successfully. Offline checks also cover silent timeout, noisy stderr, false PASS after nonzero exit, workspace changes during review, competing integrations and explicit recovery after an injected post-unlink disk failure.

On 2026-12-02, a native ali DSF two-task DAG passed. The first isolated task produced A, passed its gate and review, and blocked its successor until confirmation and verified origin application. The second then read the integrated A and produced A-B; both completed after application. Batch replay added no rounds, Markdown export passed, and the scheduler was stopped. Offline checks cover simultaneous ticks, cwd waiters within capacity, scheduler kill/restart, partial imports, uncertain admission without replay, cancellation during gates/review, and capacity limits on manual completion actions.

The same day's native report check created a.txt=ok and ingested a report from SW_REPORT_FILE, with supervisor-observed worker exit 0. A separate experiment was still running: shell gate exit 0 remained visible while overall verification failed. After the experiment exited and produced metrics, its link completed; explicit verification, confirmation and fingerprint checks passed. Offline tests cover self-reported success versus exit 7, concurrent conflicts, old rounds, malformed reports, missing/stale/reused-PID evidence, FIFO/out-of-root reads and post-exit supervisor failures preserving actual exit facts.

The native maintenance check compressed events during the first ali DSF worker while retaining old query cursors. Adding an origin file after verified isolated application expired integration evidence and blocked the successor. Only after origin reverification did the second task start and complete. Further compression kept logical EOF and the consumer cursor unchanged; another agent tick processed zero events. Offline coverage includes post-lease dependency checks, stale reviews, both interrupted-switch windows, concurrent append/compression, damaged segments/truncation without replay, matching cleanup previews and unread-notice protection.

Native notification checks passed an OpenCode Go file task, single-notice creation, acknowledgement/replay, body compression, backup, body removal after job cleanup and legacy unread replay/archival without resurrecting the ID. An ali DSF task with a corrupt legacy source remained verified/ok and awaiting_notice; repeated admission checks never executed it again. Repair/flush delivered the original ID, with zero unread after acknowledgement/replay. Offline tests cover process-killed transactions, import rollback, concurrent acknowledgements, owner-bound cursors, compressed retrieval and interruption between inbox commit and outbox cleanup.

Five fixed authenticated panel action RPCs are integrated; general runtime control protocols, ACP and live steering remain separate work.
