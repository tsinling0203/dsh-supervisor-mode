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

## Observe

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
| `sw continue <job> "<diff>"` | resume worker session/thread, re-run gate after |
| `sw review <job> [--bg]` | read-only codex review → `review.md` + `VERDICT` |
| `sw plan "<goal>" [--bg]` | read-only codex plan → `plans/<ts>-plan.md` |

`--bg` returns in ~0.05s and writes the result in the background; without it the command blocks the conversation.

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
| `sw serve [--port 8766] [--stop]` | panel data service; keeps patrol/agent alive |
| `sw patrol start\|stop\|status\|tick` | reconciliation: reap / stall / idle exit |
| `sw agent start\|stop\|status\|tick` | event consumer: settle→review→continue, quota fallback |

Pipeline keys (`sw config set pipeline.*`): `autoReview` (false), `reviewAgent` (codex),
`autoContinueOnVerifyFail` (1), `autoContinueOnReviewFail` (1), `autoContinueOnStall` (0), `maxRounds` (3).

## Ops

`sw doctor` · `sw cancel <job>` · `sw reap` · `sw prune [--days 7] [--dry-run]`

## Exit codes

| Command | 0 | non-zero |
|---|---|---|
| `sw run` | outcome ok and gate not failed | otherwise |
| `sw verify` | verdict pass | fail |
| `sw review` | verdict pass | fail / error |
| `sw wait` | all settled and not failing | any failure |
| `sw doctor` | environment ready | missing dsh or credentials |
