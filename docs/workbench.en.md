# Workers workbench

[中文](workbench.md) · [Commands](COMMANDS.en.md)

The Workers button in DSH's conversation header opens the current Host's workbench. It filters by the exact session ID supplied by the host; global scope requires an explicit switch. Missing host IDs are visibly marked as global. Panel reads use authenticated DSH Connection. Filtering is not authentication; the standalone raw CLI loopback HTTP service remains unauthenticated.

Each page contains 20 jobs with previous/next/latest controls. Counts and unread totals cover the entire selected scope. Ordering uses creation time and job ID, so log updates do not move records between pages. Return to latest to see newly created jobs while browsing older pages. Archived jobs are excluded. This is not a filesystem snapshot: deletion, archival and direct metadata edits can affect results. The implementation still scans metadata and reads logs only for the requested page; it does not claim indexed job lookup.

Cards distinguish worker state, verification, review, unknown completion, unread notices and saved queue admission. Admission is a recorded fact; expanding details computes current dependency/verification/integration state and its blocking reason. Missing exits, elapsed time, tokens and cost remain unknown. Verified counters describe saved records and do not replace `sw verify --check` against current files.

Expand a job to inspect:

- **Results and verification:** per-round observed exit, independent report, gate and review; older rounds do not borrow current pending actions. A reported PASS cannot replace a native nonzero exit. Unstarted tasks have no execution evidence.
- **Lifecycle events:** pages begin at the earliest retained position and show scan ranges. An empty filtered page can still have later ranges. Reads neither advance the agent cursor nor acknowledge notices.
- **Terminal commands:** recovery, verification, background review and result commands are displayed for explicit operator use. Browsing alone never starts operations; select and confirm an action on the current round.

The list polls every 3 seconds when open and the entry updates every 8 seconds when closed. Expanded details poll every 3 seconds and support manual refresh. Only one poll is outstanding; switching scope or unmounting aborts old requests. Timeouts/HTTP failures preserve existing data with a visible stale-data warning, and later success restores the view. Escape or an outside click closes the panel. Width stays within narrow viewports.

## HTTP reads

The Host service defaults to `127.0.0.1:8766`, with configurable ports. **The browser never reads its own loopback service.** It calls `ctx.connection.rpc.call('/api', 'dsh-supervisor/read', ...)`; the current Host verifies the local service identity and reads its configured port. A remote Host therefore cannot silently read a different SW_HOME on the browser's machine. Actual checks cover a non-default port; desktop IPC and deployments across machines still need environment-specific verification.

The bridge permits only overview/job/events with a parameter allowlist, an 8192-byte request cap and an 8 MiB response cap. It accepts neither arbitrary URLs nor commands. DSH Connection admits only authenticated owner Peers to exact Fetch routes; actual unauthenticated reads returned 401. The client factory ID must equal the package name `dsh-supervisor-mode`: a mismatch prevents Web boot, and component tests now enforce this contract.

Restart DSH after upgrading; do not hot-apply presets. The following raw endpoints are read by the Host. `sw serve --no-keepalive` also supports standalone diagnosis; normal requests maintain agent/patrol as configured.

| Endpoint | Parameters and behavior |
|---|---|
| `/overview.json` | Optional owner, limit 1–80 and unchanged page.next_cursor from the previous response; cursors bind owner scope |
| `/job.json` | Required job, optional owner and round; per-round evidence plus current queue state; invalid/missing ranges return JSON errors |
| `/events.json` | Optional job/owner, integer byte cursor or `first` for earliest retained history, limit 1–500; returns next cursor and has_more |

Individual detail files are limited to 2 MiB; oversized files produce an error, not apparently complete truncated evidence. List logs read only their last 64 KiB. Numeric round ordering prevents round 10 from selecting round 2. Evidence integrity checks may read the entire original stream; slow reads retain explicit errors rather than guessed outcomes.

Offline coverage includes pagination/new insertions, owner-bound cursors, whole-scope counters, unknown/historical evidence, read-only queue dependency state, malformed requests, oversized files and non-consuming event reads. Component checks cover scope remounts, phase elements, unknown/fail colors, observed exits, stale errors, cancellation and late-response rejection. A real React browser fixture passed four pages of 62 tasks, round/event paging, HTTP failure recovery, text escaping, Escape and a 390px viewport.

Actual DSH 0.2.1-rc.2 Web checks additionally covered module activation, real session owner props, authenticated bridging on a non-default service port, actual ali DSF worker results/events, worker survival after Host shutdown and retained records across cold disable/re-enable. See [Host lifecycle](host-lifecycle.en.md) and the [acceptance ledger](integration-plan.md). Browser fixtures are not treated as substitutes for actual-host evidence, and read RPC does not claim ACP or live steering.

## Explicit job actions

Current-round details offer cancel, continuation text, re-verification, read-only DSH review and acknowledgement of displayed job notices. Historical rounds stay read-only. Select an action, then confirm. Verification uses only the saved command; review uses existing DSH configuration and quota. Continuation creates a new round; queue-managed jobs return to scheduler admission. Cancellation here targets queued/running workers, not standalone review cancellation. Notice acknowledgement marks only the displayed IDs (up to 100), preserves later notices and never implies acceptance.

Actions use authenticated `/api/dsh-supervisor/action`. The Host checks service identity and invokes the immutable CLI `_panel` dispatcher; the unauthenticated loopback HTTP service has no new write endpoint. Scope filtering is not a multiuser boundary: the authenticated local operator may select jobs in global view. No arbitrary commands or model/provider overrides are accepted.

State/round tokens are checked again under existing mutation locks. Requests are durably recorded before background execution. Repeating an ID returns the original operation; conflicting parameters fail. On a timeout, inspect refreshed state before retrying; the confirm button reuses its request ID. Closing the panel does not cancel accepted work.

Details show the latest accepted/running/complete/error/uncertain operation. A nonzero gate exit is completed but failed acceptance. Missing completion after process death remains uncertain, without automatic replay. Full records/output are under `SW_HOME/panel/`, with a latest-operation copy in the job directory. Unknown business outcomes still require explicit CLI recovery; the panel never adds `--ack-uncertain`.

Action checks use the real Host module and immutable CLI in private state roots. Browser checks use a simulated worker and do not replace validation of new actions in an actual DSH slot.
