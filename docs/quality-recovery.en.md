# Execution facts, quality logs and interruption recovery

[中文](quality-recovery.md) · [Commands](COMMANDS.en.md) · [Structured results](results.en.md)

## Independent attempts

Every baseline, verification, origin recheck and review has its own directory under `jobs/<job>/r<N>/quality/`, named `baseline-<ID>`, `verify-<ID>`, `integration-<ID>` or `review-<ID>`. Repeating an action never overwrites its earlier raw output.

Gates retain stdout/stderr, launch intent, process identity and observed gate result. Verification additionally retains operation intent and its receipt. Reviews retain prompt, native events, stderr, actual execution, intent and conclusion. Root and round-level conclusion files still show the latest result; `logs` and `operation` identify the exact attempt. Raw history remains until guarded job cleanup. General automatic compression/rotation is still being implemented under the integration ledger.

## Identity before execution

The internal `_exec` child persists its launch ID, PID, group and start identity before executing a gate or model command. Recovery can therefore identify a surviving child after its supervisor disappears. A delayed launcher that has not executed business code can be fenced by committing `not_started` first; it then exits without executing the abandoned command.

Both supervisor and child are checked. Descendants in the original group remain protected even if its leader has exited. Reused PIDs do not establish original-process liveness; unknown identity or insufficient permission remains blocked.

## Inspect and apply

```bash
sw recover <job>
sw recover <job> --apply
sw recover <job> --apply --ack-uncertain
```

| State | Meaning |
|---|---|
| `none` | No pending action |
| `active` | Original supervisor still running; wait |
| `orphan_active` | Child/group still running without its supervisor; no takeover, termination or redispatch |
| `unknown` | Unverifiable identity, path, intent or process evidence; acknowledgement cannot bypass protection |
| `ready_commit` | Complete observed receipt still matches operation, round and current workspace; commit without rerunning |
| `interrupted` | Processes ended but no complete current conclusion; inspect before acknowledging interruption |

Acknowledgement records an unknown outcome and clears only a completion action proven finished. It does not establish a passing gate. `apply_requested` records intent; `applied` records whether recovery actually happened, with details in `actions[].recovered`. Original logs and `recovery.json` remain. Apply requests blocked by active/unknown work return exit 3; handled/no-pending work returns 0.

Receipt recovery checks observed exit, workspace fingerprint, round, command/artifact contract and review workspace stability. PASS text cannot override process failure; old/stale receipts cannot become current results. Recovery executes no gate, reviewer or worker.

## Complete the same delivery

After acknowledgement, the conclusion is `unknown`. Queues remain uncertain, reserve capacity and block successors. Automatic pipelines cannot repeat business work. Explicitly rerun only the missing completion step:

```bash
sw verify <job> --cmd '<gate>'
sw review <job> --provider qwen --model deepseek-v4.1-flash --effort high --bg
sw verify <job> --check
```

Fresh completion clears its respective uncertainty without adding a worker round. A business retry still requires explicit `continue --ack-uncertain` or `queue retry --ack-uncertain`, subject to capacity, live-process and linked-job guards.

Patrol includes settled tasks with verification/review activity. It can finish committing complete current receipts; unknown outcomes require inspection. Proven finished actions are not counted as live processes, while their uncertain records remain protected from pruning. General log rotation and remote process takeover still require further work/runtime adaptation.

Patrol writes a stable-ID `quality_interrupted` local notice for actions needing inspection; repeated ticks do not duplicate it. Committing complete receipts delivers completion notices through the existing outbox path. Delivery failure does not change worker execution facts.

## Interrupted worker supervision

Workers have an independent exit observer from startup. If the outer CLI disappears, it continues waiting for the native command and saves its actual exit plus SHA-256/byte receipts for events and stderr. It retains the original timeout. Recovery starts no replacement and does not attach to an older unobserved process.

Each round adds `worker-intent.json`, `supervision.json`, `process.json`, `engine.json` and `observed-exit.json`. `execution.pid` identifies the group owner, `engine_pid` the native command, and `exit` its actual result. `wrapper_exit` remains separate. Missing engines have `native_started=false`, `state=not_started`, `exit=null`; launcher exit 127 is not advertised as a native exit.

`sw recover JOB` includes a `kind=worker` action:

- A live supervisor/worker/observer/group stays protected. Unknown identities cannot be acknowledged away; verified reused PIDs receive no signals.
- With an observed exit and matching event receipts, apply restores result, session and facts without adding a round. A complete current gate can also be committed; otherwise capacity stays reserved until explicit gate-only verification.
- If the observer also disappeared without recording an exit, DONE/PASS text cannot establish success. After recorded processes are proven gone, acknowledgement records unknown; business retry still requires explicit confirmation.
- Cancellation remains terminal. Cancel can stop a verified orphan group even after metadata became unknown. Once processes stop, recovery can clear observation reservations without inventing exit facts.

`worker-recovery.json` retains previous state and reason; execution evidence is backed up before changes. Patrol emits stable-ID `worker_interrupted` local alerts. Reap only reconciles verified facts, never guesses stalled from disappearance alone.

### Orphaned continue rounds

`continue` clears the previous round's process identities before starting a new supervisor. If the whole supervisor group is killed by the OS between those steps, no role may write a settlement and the job can stay `queued` / `running` forever. `patrol` and `recover --apply` now share one deterministic rule: only a current `kind=continue` round that is not waiting in queue `pending` / `held`, has `exit=null`, has every recorded `pid` / `watcher_pid` / `launcher_pid`, `meta.pgid` and round-level `process.json` / `engine.json` process identity and process group absent or exited, and has outlived the configurable `patrol.stall` lease settles as `state=settled`, `outcome=unknown`.

No exit code is invented: the round keeps `exit=null` and receives `error="supervisor lost before the round finished"`, `orphan-round.json`, one registry `settle` event and one completion notice. The decision is rechecked under the job lock, so repeated patrol/recover calls and concurrent recoveries publish the fact only once, add no model round and never rerun business work. A real exit, `orphan_active`, a live matching PID or live group descendant, an active gate/review, or a reused PID/group with unconfirmed start identity is left untouched. Queue `pending` / `held` rounds keep waiting for admission instead of being settled as orphans. After settlement `ps` / `list` / `brief` / dashboard no longer show running, and `prune` can clean the job once notices are acknowledged; `verify` may still run the explicit gate path while the worker conclusion remains unknown.

Reconstruction streams events with a 1 MiB per-event limit and 8 MiB final-response limit. Oversize, damaged or mismatched data retains raw files and an uncertain result, separately preserving any observed exit. Legacy records with trusted exits/results can recover; missing old exit facts cannot be inferred.

## Evidence

Offline tests terminate real supervisors and cover live gates, surviving descendants, interrupted reviews, post-receipt crashes, stale/damaged/false-success receipts, concurrent recovery, delayed launch fencing and queue capacity/dependencies.

On 2026-12-02 a native ali DSF worker produced `a.txt=ok` in one round. Its gate supervisor was terminated; recovery first refused the live gate, then recorded its missing conclusion as unknown. Only the gate and background review were rerun. Final verification and review passed, receipts remained current, old logs survived and there was one completion notice.

A previous native task with legacy `verify-logs` storage was also upgraded: current CLI reran only its gate into an independent directory, preserving old raw bytes, a valid receipt and the original single worker round.

On 2026-12-03 a native ali DSF worker continued after its outer supervisor was killed and produced `a.txt=ok`. Recovery restored actual exit 0 and the original session, followed by gate-only verification in the first round. Explicit continuation on the same native session then created `b.txt=second`; both rounds passed with one completion notice each and retained historical exits. Offline cases additionally cover observer loss, independent timeout, post-exit storage failure, cancellation, reused PIDs, damaged logs, legacy evidence, concurrent recovery and delayed launch fencing.
