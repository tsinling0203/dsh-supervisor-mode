# Quality logs and interrupted completion recovery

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

Patrol includes settled tasks with verification/review activity. It can finish committing complete current receipts; unknown outcomes require inspection. Proven finished actions are not counted as live processes, while their uncertain records remain protected from pruning. Worker execution recovery, general log rotation and remote process takeover are not claimed by this completion-action recovery.

Patrol writes a stable-ID `quality_interrupted` local notice for actions needing inspection; repeated ticks do not duplicate it. Committing complete receipts delivers completion notices through the existing outbox path. Delivery failure does not change worker execution facts.

## Evidence

Offline tests terminate real supervisors and cover live gates, surviving descendants, interrupted reviews, post-receipt crashes, stale/damaged/false-success receipts, concurrent recovery, delayed launch fencing and queue capacity/dependencies.

On 2026-12-02 a native ali DSF worker produced `a.txt=ok` in one round. Its gate supervisor was terminated; recovery first refused the live gate, then recorded its missing conclusion as unknown. Only the gate and background review were rerun. Final verification and review passed, receipts remained current, old logs survived and there was one completion notice.

A previous native task with legacy `verify-logs` storage was also upgraded: current CLI reran only its gate into an independent directory, preserving old raw bytes, a valid receipt and the original single worker round.
