# Architecture

**English** · [中文](architecture.md)

`dsh-supervisor-mode` = one agent preset + one CLI + one client panel.

## 1. Overview

<img src="shots/architecture.svg" alt="Architecture" width="100%">

### Feedback loops

- Events flow from worker → sw executor → registry → `sw agent`. Completion and review results are saved as notices. DSH notifies the main session when a background job running `sw run` finishes.
- Error feedback includes execution failures, timeouts, failed gates, and optional review failures. `sw agent` calls `sw continue` according to pipeline rules and round limits, sending corrections back to the worker for another execution and verification round.
- Periodic patrol checks progress, event age and liveness every 120 seconds by default. It reconciles observed exits and alerts on missing evidence without guessing stalled or redispatching work.
- The main session reads notices through `sw inbox` and checks status with `sw brief` / `sw status`. Detached tasks use a background `sw wait` to wait for a terminal state, with completion reported by that DSH background job.
- The panel reads through authenticated DSH Connection RPC → current Host → that Host's `sw serve`, refreshing every 3 seconds when open and every 8 seconds when closed. It never reads the browser's own loopback service. Default service requests still maintain `patrol` and `agent`.

Event consumption and error handling run in the same `sw agent` process. Automatic reviews and automatic retries for stalled tasks are disabled by default. Processing follows the `pipeline` configuration.

Pool tasks use a background `sw queue start` scheduler and the same job records: priority/dependencies → capacity admission → worker → gate/optional review → optional confirmation/integration → successor. Bounded failure retries return to admission. Uncertain work reserves a slot for inspection; pipeline cannot dispatch a replacement. Stopping scheduling leaves existing workers running. See the [task pool guide](queue.en.md).

### Path of one task

```mermaid
sequenceDiagram
  participant U as User
  participant S as Supervisor
  participant C as sw CLI
  participant W as Worker
  participant G as gate / review

  U->>S: request
  S->>S: decide whether to dispatch (≤3 tool calls, ≤2 min → do it yourself)
  S->>C: sw run "task" --cwd R --verify "pytest -q" (background job)
  C->>W: spawn (dsh auto tier: lean / fast)
  S-->>U: "dispatched w-…, ~N min" and end the turn
  W-->>C: events.jsonl / mirror.log
  W->>C: settled + result.md
  C->>G: sw verify (re-run gate) → verdict.json
  G-->>C: pass / fail
  alt fail
    C->>W: sw continue (same session/thread) → back to gate
  else pass
    C-->>S: DSH background job completion notification
    S->>U: job / outcome / verdict / artifact paths
  end
```

## 2. Responsibilities

| Component | Location | Duty | Trigger |
|---|---|---|---|
| Supervisor | agent preset | talk, dispatch, supervise, verify, report; never writes product code | user message |
| `sw run` | CLI | run a worker in the foreground; inside a DSH background job it becomes a DSH job (panel + completion notice) | bash tool |
| `sw dispatch` | CLI | detached run (survives closing the session); pair with `sw wait` | long/out-of-session work |
| `sw queue` | CLI / scheduler | durable contracts, priority, dependencies, capacity and successor completion gates | start / tick |
| `sw result` / `sw jobs` | CLI / executor | per-round structured reports separate from process facts; read-only external job observation and completion gates | submit / query / verify |
| Worker | child process | actual work: `dsh headless` / `codex exec` / `opencode run` / `claude -p` | spawned by sw |
| `sw verify` | CLI | re-run the gate (command + artifact glob) → `verdict.json` | after settle / manual |
| `sw review --bg` | CLI | read-only review, default dsh → `review.md` + `VERDICT: PASS/FAIL` | critical changes |
| `sw plan --bg` | CLI | read-only planning, default dsh → `plans/<ts>-plan.md` | before implementation |
| `sw continue` | CLI | resume the worker's own session/thread | gate/review failure |
| `sw agent` | daemon | event consumer: settle → review → continue, quota fallback | registry deltas |
| `sw patrol` | daemon | reconciliation: reap dead jobs, stall alerts, idle self-exit | every 120s |
| `sw serve` | daemon | panel data + HTML dashboard + keepalive for the two daemons | panel polling |

## 3. Data layout

```
~/.dsh/workers/
├── config.json           worker defaults · patrol · pipeline rules
├── registry.jsonl        dispatch start settle verify review continue stalled reaped fallback
├── history/              gzip segments · layout.json (logical ranges) · rotation.json (recovery) · invalid.jsonl
├── queues/               control.json · imports/<batch>.json · scheduler.log · backlog.md (read-only)
├── jobs/<job>/
│   ├── meta.json         state machine + session_id + rounds[] + verdict + review
│   ├── outbox/           durable pending notices, separate from execution facts
│   ├── task.md           task text            verify.txt  gate
│   ├── overlay.yml       generated per provider/model
│   ├── r1/ r2/ …         events.jsonl · mirror.log · result.md · execution.json · report.json · links.json · verdict.json · review.json
│   │   ├── worker-intent.json / process.json / engine.json / observed-exit.json  independent observation and native exits
│   │   └── quality/      independent baseline / verification / origin / review intents, raw logs and observed conclusions
│   ├── verdict.json      gate evidence
│   └── review.md         review verdict
├── notices/              index.sqlite3 · store.json · legacy/ · backups/ (old JSONL imports automatically)
├── agent.daemon.json / patrol.daemon.json   instance / process start / code digest / identity port / options
├── serve.json / serve.keepalive.json       HTTP ownership / independent daemon maintenance results
├── plans/<ts>-plan.md    plans
└── patrol.jsonl / agent.log / serve.log / fallback.log
```

## 4. Self-healing chain

```
panel polling ─► keepalive (60s) ─┬─► ensure_patrol
                                  └─► ensure_agent
patrol ─► observed exit → restore facts; unknown loss → retain reservation and alert
agent  ─► gate fail   → continue once
       ─► review fail → continue once
       ─► codex quota exhausted → re-dispatch on qwen
```

Guards learned the hard way: the event consumer starts at the end of `registry.jsonl`
(never replays history), only handles events younger than 15 minutes with a settled state,
and `sw plan` / `sw review` default to `--bg` so they never block the conversation.

HTTP and independent daemons have separate lifetime leases and verified instance identities. Host disposal preserves agent/patrol and workers. Unknown identities block replacement; old code requires explicit restart. See [Host lifecycle](host-lifecycle.en.md).

After compression, registry is the active tail; the agent and event API use stable logical byte cursors across segments. Maintenance journals switches before replacing active data and protects consumer positions, retained jobs and unread notices. Dependency admission and activation recheck current file, review and origin receipts. See the [maintenance guide](history.en.md).

Diagnostic/progress logs combine an active tail, `.parts/` gzip segments and an `.index.json` logical layout. A per-log lock and verified write-ahead commit precede clearing archived raw bytes. `logs read` preserves cursors across compression; status/progress read bounded tails. Raw worker/gate execution streams remain independently retained and outside this rotation policy.

The Workers workbench uses read-only overview/job/events HTTP endpoints for session scope, task pages, per-round execution/verification evidence and lifecycle events. Whole-scope counts do not depend on page size. Reading details neither consumes agent events nor launches work. Only current-page logs are read; metadata is still scanned. See the [workbench guide](workbench.en.md).

## 5. Engines

| provider | engine | model | effort | use |
|---|---|---|---|---|
| deepseek | dsh | deepseek-v4.1-flash (opencode-go route) | high | default |
| qwen | dsh | deepseek-v4.1-flash | high | qwen quota |
| opencode | dsh | deepseek-v4.1-flash | high | opencode quota |
| deepseek / pro | dsh | deepseek-flash / deepseek-v4-pro | – | official route |
| codex | codex | gpt-6.1-sol | high | planning / review / hard tasks |
| agy | agy | Antigravity default | optional | general CLI, `--new-project` pins cwd |

Five explicit panel actions flow through authenticated Connection → Host → immutable `sw _panel`, recording requests before background CLI execution and checking scope/state tokens under mutation locks. Read HTTP endpoints remain unchanged; event, error and periodic feedback retain their paths. See [workbench](workbench.en.md).
