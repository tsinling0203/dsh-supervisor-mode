# Durable task pool

[中文](queue.md) · [Commands](COMMANDS.en.md) · [Acceptance ledger](integration-plan.md)

The pool reuses jobs, rounds, gates and notices, adding priority, dependencies and admission records. Importing never starts workers. `start` runs the scheduler in the background; `tick` makes one admission pass.

```bash
sw queue add "Create a.txt containing A" --job first --cwd /absolute/project \
  --verify 'test "$(cat a.txt)" = A' --priority P0
sw queue add "Read a.txt and create b.txt containing B" --job second --cwd /absolute/project \
  --verify 'test "$(cat b.txt)" = B' --depends-on first
sw queue start --max-active 1
sw queue status
sw queue export --out backlog.md
sw queue stop
```

Stopping pauses admission and terminates only the identified scheduler. Existing workers continue. Starting again observes their original jobs. `tick` respects pause; use `start` to resume.

## JSON contracts

Relative cwd and patch paths resolve against the JSON file's directory. For example, save this as `tasks.json`:

```json
{
  "id": "example-delivery",
  "defaults": {"cwd": ".", "provider": "qwen", "isolate": "copy", "baseline": true, "timeout": 600},
  "tasks": [
    {
      "id": "prepare",
      "task": "Create a.txt containing A. Change no other files.",
      "verify": "test \"$(cat a.txt)\" = A",
      "priority": "P0",
      "require_review": true,
      "require_confirmation": true
    },
    {
      "id": "consume",
      "task": "Read a.txt, check it contains A and create b.txt containing B.",
      "verify": "test \"$(cat b.txt)\" = B",
      "deps": ["prepare"]
    }
  ]
}
```

```bash
sw queue import --file tasks.json
sw queue start
# At awaiting_confirmation, inspect review, diff and acceptance evidence:
sw confirm prepare --note "Delivery inspected"
sw apply prepare
sw apply prepare --apply --verify-origin
# consume can now start; inspect its delivery before applying it too:
sw apply consume --apply --verify-origin
```

Each task requires a unique job ID, nonempty task and verify command. `id`/`job` and `deps`/`depends_on` are aliases; do not supply both. Other fields use run option names with underscores, such as `protect_tests`, `scope` and `share_dependency`.

| Field / add option | Default | Behavior |
|---|---|---|
| `priority` / `--priority` | P2 | P0 through P3, durable FIFO within each priority; no interruption of active jobs |
| `depends_on` / `--depends-on` | Empty | Repeatable CLI option; every dependency must pass its required gates |
| `require_review` / `--require-review` | false | Automatic read-only review after passing the gate, default dsh |
| `require_confirmation` / `--require-confirmation` | false | Requires this round's `confirm`; not authentication of a human caller |
| `integration_required` / `--require-integration` | true for isolation | This round must be applied and pass the origin gate; `--delivery-only` explicitly disables this requirement |
| `max_attempts` / `--max-attempts` | 1 | Total automatic attempts, 1–10 including the first; no automatic replay of canceled or uncertain work |

The default engine remains dsh. Select another engine/provider explicitly: `--provider opencode` means dsh's OpenCode Go route; `--agent opencode` means the OpenCode CLI. Quota errors do not automatically change engines. Retries reuse the job with bounded prior gate/review feedback and evidence paths. Each worker receives its actual cwd, gate, artifacts and scope, leaving scheduling and acceptance to the supervisor.

## Admission and completion

Capacity defaults to 1. `start --max-active N` or `tick --max-active N` persists a value from 1–32. A shared lock covers counting, admission intent and launch. Admitted waiters, workers, automatic verification/review and process cleanup count toward capacity. Uncertain executions reserve a slot. Manual verification/review of managed jobs also respects capacity. All pool jobs use exclusive cwd leases across participants sharing SW_HOME.

Failed/canceled dependencies block successors. Unknown states block instead of becoming failures after an observation timeout. Missing gates appear as `awaiting_review`, `awaiting_confirmation` or `awaiting_integration`. Isolated delivery passes do not imply origin integration, so explicit application is required by default. After repairing an origin gate's environment, repeat `apply JOB --apply --verify-origin` to reverify without copying files again.

Leases do not coordinate external editors or other SW_HOME roots. The task pool currently has a CLI interface; a dedicated Workers panel view remains on the integration ledger.

## Replay and recovery

Import validates all fields, execution configuration, unknown dependencies and cycles before writing a preparing journal and jobs. Admission requires the entire batch to be ready. Limits: 1–100 tasks, a 1 MiB contract file and 64000 characters per task.

Replaying the same batch ID, JSON content and base directory returns existing records without adding rounds; original ownership and defaults remain frozen. Changed contracts require new batch/job IDs. Partial imports return uncertain / exit 3. Inspect `$SW_HOME/queues/imports/` and corresponding jobs before recovery:

```bash
sw queue recover-import example-delivery
sw queue retry JOB --message "Correction requirements"
# Only after inspecting old processes and side effects:
sw queue retry JOB --ack-uncertain
```

If a gate/review supervisor disappeared, first inspect `sw recover JOB`. Commit a complete current receipt with `--apply`, or acknowledge a proven-ended action with a missing conclusion via `--apply --ack-uncertain`, then explicitly rerun only `verify` / `review --bg`. Queue retry repeats business work and should not substitute for completion recovery. See the [guide](quality-recovery.en.md).

Partial-import recovery requires the original configuration. Unrecognized job directories are retained. Known live worker/gate/review processes block retry even with acknowledgement. Orphaned external processes still require inspection and handling; acknowledgement is not process takeover. Missing starting snapshots or already applied isolated delivery require resolving the workspace and creating a new task.

Managed `continue` requeues instead of launching immediately. Pipeline continuation and quota fallback cannot bypass admission. Manual retry may exceed the automatic budget, while still respecting capacity. Prune preserves records referenced by queued dependencies; a subsequent sweep may remove parents after referring records are gone.

JSON contracts and job records are authoritative. Exported Markdown is a read-only view; edits do not change the pool. See the [maintenance guide](history.en.md) for receipt freshness and segmented event compression. Queue CLI status remains unpaginated; the [workbench](workbench.en.md) provides task/event pages and explains current queue blockers in job details. Raw execution-stream maintenance and native host integration remain on the acceptance ledger.
