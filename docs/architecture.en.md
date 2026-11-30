# Architecture

**English** · [中文](architecture.md)

`dsh-supervisor-mode` = one agent preset + one CLI + one client panel.

## 1. Overview

<img src="shots/architecture.svg" alt="Architecture" width="100%">

```mermaid
flowchart TD
  UI["DSH Web UI<br/>sessions · mode picker · Workers panel"]
  S["Main session = Supervisor<br/>talk / dispatch / supervise / verify"]
  V["sw serve :8766<br/>/overview.json · /dashboard.html<br/>keeps patrol/agent alive"]
  C["sw CLI (bin/sw)<br/>run · dispatch · verify · continue<br/>review · plan · brief · ps · models"]
  W["Worker process<br/>dsh headless / codex / opencode / agy / claude"]
  A["sw agent (event consumer)<br/>settle→review→continue<br/>quota→qwen fallback"]
  P["sw patrol (reconciliation)<br/>reap / stall alerts / idle exit"]
  R[("~/.dsh/workers<br/>registry.jsonl · jobs/&lt;job&gt;/<br/>verdict.json · review.md · notices/")]

  UI -->|"bash(run_in_background)"| S
  UI -.->|"GET /overview.json"| V
  S -->|"sw run / verify / continue"| C
  V -.->|"reads registry"| C
  C -->|"spawn"| W
  C -->|"events"| A
  C -->|"every 120s"| P
  W -->|"events / mirror / result"| R
  A --> R
  P --> R
  R -.->|"settle → wake the supervisor"| S
```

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
  C->>W: spawn (auto tier: lean / fast / codex)
  S-->>U: "dispatched w-…, ~N min" and end the turn
  W-->>C: events.jsonl / mirror.log
  W->>C: settled + result.md
  C->>G: sw verify (re-run gate) → verdict.json
  G-->>C: pass / fail
  alt fail
    C->>W: sw continue (same session/thread) → back to gate
  else pass
    C-->>S: settle event → wake
    S->>U: job / outcome / verdict / artifact paths
  end
```

## 2. Responsibilities

| Component | Location | Duty | Trigger |
|---|---|---|---|
| Supervisor | agent preset | talk, dispatch, supervise, verify, report; never writes product code | user message |
| `sw run` | CLI | run a worker in the foreground; inside a DSH background job it becomes a DSH job (panel + completion notice) | bash tool |
| `sw dispatch` | CLI | detached run (survives closing the session); pair with `sw wait` | long/out-of-session work |
| Worker | child process | actual work: `dsh headless` / `codex exec` / `opencode run` / `claude -p` | spawned by sw |
| `sw verify` | CLI | re-run the gate (command + artifact glob) → `verdict.json` | after settle / manual |
| `sw review --bg` | CLI | read-only codex review → `review.md` + `VERDICT: PASS/FAIL` | critical changes |
| `sw plan --bg` | CLI | read-only codex plan → `plans/<ts>-plan.md` | before implementation |
| `sw continue` | CLI | resume the worker's own session/thread | gate/review failure |
| `sw agent` | daemon | event consumer: settle → review → continue, quota fallback | registry deltas |
| `sw patrol` | daemon | reconciliation: reap dead jobs, stall alerts, idle self-exit | every 120s |
| `sw serve` | daemon | panel data + HTML dashboard + keepalive for the two daemons | panel polling |

## 3. Data layout

```
~/.dsh/workers/
├── config.json           worker defaults · patrol · pipeline rules
├── registry.jsonl        dispatch start settle verify review continue stalled reaped fallback
├── jobs/<job>/
│   ├── meta.json         state machine + session_id + rounds[] + verdict + review
│   ├── task.md           task text            verify.txt  gate
│   ├── overlay.yml       generated per provider/model
│   ├── r1/ r2/ …         events.jsonl · mirror.log · stdout/stderr · result.md
│   ├── verdict.json      gate evidence
│   └── review.md         codex review verdict
├── notices/<owner>.jsonl completion / stall notices per session
├── plans/<ts>-plan.md    codex plans
└── patrol.jsonl / agent.log / serve.log / fallback.log
```

## 4. Self-healing chain

```
panel polling ─► keepalive (60s) ─┬─► ensure_patrol
                                  └─► ensure_agent
patrol ─► dead process → reap → notice
agent  ─► gate fail   → continue once
       ─► review fail → continue once
       ─► codex quota exhausted → re-dispatch on qwen
```

Guards learned the hard way: the event consumer starts at the end of `registry.jsonl`
(never replays history), only handles events younger than 15 minutes with a settled state,
and `sw plan` / `sw review` default to `--bg` so they never block the conversation.

## 5. Engines

| provider | engine | model | effort | use |
|---|---|---|---|---|
| deepseek | dsh | deepseek-v4.1-flash (opencode-go route) | high | default |
| qwen | dsh | deepseek-v4.1-flash | high | qwen quota |
| opencode | dsh | deepseek-v4.1-flash | high | opencode quota |
| deepseek / pro | dsh | deepseek-flash / deepseek-v4-pro | – | official route |
| codex | codex | gpt-6.1-sol | high | planning / review / hard tasks |
| agy | agy | Antigravity default | optional | general CLI, `--new-project` pins cwd |
