# Workers workbench

[中文](workbench.md) · [Commands](COMMANDS.en.md)

The Workers button in DSH's conversation header opens a local read-only workbench. It filters by the exact session ID supplied by the host; global scope requires an explicit switch. Missing host IDs are visibly marked as global. Filtering is not authentication; local HTTP has no access control.

Each page contains 20 jobs with previous/next/latest controls. Counts and unread totals cover the entire selected scope. Ordering uses creation time and job ID, so log updates do not move records between pages. Return to latest to see newly created jobs while browsing older pages. Archived jobs are excluded. This is not a filesystem snapshot: deletion, archival and direct metadata edits can affect results. The implementation still scans metadata and reads logs only for the requested page; it does not claim indexed job lookup.

Cards distinguish worker state, verification, review, unknown completion, unread notices and saved queue admission. Admission is a recorded fact; expanding details computes current dependency/verification/integration state and its blocking reason. Missing exits, elapsed time, tokens and cost remain unknown. Verified counters describe saved records and do not replace `sw verify --check` against current files.

Expand a job to inspect:

- **Results and verification:** per-round observed exit, independent report, gate and review; older rounds do not borrow current pending actions. A reported PASS cannot replace a native nonzero exit. Unstarted tasks have no execution evidence.
- **Lifecycle events:** pages begin at the earliest retained position and show scan ranges. An empty filtered page can still have later ranges. Reads neither advance the agent cursor nor acknowledge notices.
- **Terminal commands:** recovery, verification, background review and result commands are displayed for explicit operator use. Browsing never dispatches, continues, runs gates, recovers, cancels or deletes jobs.

The list polls every 3 seconds when open and the entry updates every 8 seconds when closed. Details load on demand and support manual refresh. Only one poll is outstanding; switching scope or unmounting aborts old requests. Timeouts/HTTP failures preserve existing data with a visible stale-data warning, and later success restores the view. Escape or an outside click closes the panel. Width stays within narrow viewports.

## HTTP reads

The default service is `http://127.0.0.1:8766`. Restart DSH after upgrading client/service assets; do not hot-apply presets. `sw serve --no-keepalive` starts a diagnostic read service; normal service requests still maintain agent/patrol as previously configured.

| Endpoint | Parameters and behavior |
|---|---|
| `/overview.json` | Optional owner, limit 1–80 and unchanged page.next_cursor from the previous response; cursors bind owner scope |
| `/job.json` | Required job, optional owner and round; per-round evidence plus current queue state; invalid/missing ranges return JSON errors |
| `/events.json` | Optional job/owner, integer byte cursor or `first` for earliest retained history, limit 1–500; returns next cursor and has_more |

Individual detail files are limited to 2 MiB; oversized files produce an error, not apparently complete truncated evidence. List logs read only their last 64 KiB. Numeric round ordering prevents round 10 from selecting round 2. Evidence integrity checks may read the entire original stream; slow reads retain explicit errors rather than guessed outcomes.

Offline coverage includes pagination/new insertions, owner-bound cursors, whole-scope counters, unknown/historical evidence, read-only queue dependency state, malformed requests, oversized files and non-consuming event reads. Component checks cover scope remounts, phase elements, unknown/fail colors, observed exits, stale errors, cancellation and late-response rejection. A real React browser fixture passed four pages of 62 tasks, round/event paging, HTTP failure recovery, text escaping, Escape and a 390px viewport.

These checks do not replace actual DSH plugin lifecycle/slot integration, which remains on the [acceptance ledger](integration-plan.md).
