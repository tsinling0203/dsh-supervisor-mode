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
| `sw verify <job> --check` | compare the last passing workspace/artifact fingerprint without running the gate; exit 1 if stale |
| `sw verify <job> --allow-test-changes` | re-run the gate and explicitly accept this run's test audit warnings, recorded in `verdict.json` |
| `sw continue <job> "<diff>"` | resume worker session/thread, re-run gate after |
| `sw review <job> [--bg]` | read-only codex review → `review.md` + `VERDICT` |
| `sw plan "<goal>" [--bg]` | read-only codex plan → `plans/<ts>-plan.md` |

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

The first consumer start skips history at the end of the registry. Restarts retain `agent.offset` and consume events written during downtime.
Only complete, successfully handled events advance the cursor. Partial JSONL waits for completion; handler failures retry.
Malformed complete lines are logged to `pipeline.jsonl` and skipped. Consumers share a file lock.
Events from earlier rounds or canceled jobs cannot trigger another round. Settle events are published after automatic verification finishes.

## Ops

`sw doctor` · `sw cancel <job>` · `sw reap` · `sw prune [--days 7] [--dry-run]`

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
