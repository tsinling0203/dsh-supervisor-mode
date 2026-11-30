# dsh-supervisor-mode

**English** · [中文](README.md) · [Install](docs/INSTALLATION.en.md) · [Commands](docs/COMMANDS.en.md) · [Architecture](docs/architecture.en.md) · [FAQ](docs/FAQ.en.md)

> **You verify. Workers grind.**
> A supervisor preset for DeepSeek Harness: the main session only talks, dispatches,
> supervises and verifies — real work runs in **separate worker processes**
> (dsh headless / codex / opencode / agy / claude).

One preset + one CLI + one panel. It turns *"I asked it to do X"* into
*"dispatched → progress visible → gate evidence → resumed on failure → closed only when it passes."*

Every worker has its own process, session and working directory. Every job must pass a
**re-runnable gate** (`verdict.json`); critical changes add a **read-only code review**
(`VERDICT: PASS/FAIL`). Failure is fixed by resuming the worker's own session/thread — not by
starting over.

## What it gives you

| Problem | Answer |
|---|---|
| Long tasks blow up the main session's context | Each worker has its own session; the supervisor context stays flat |
| "It says it's done" without evidence | Every job must pass a **re-runnable gate** → `verdict.json` |
| Failure means starting over | `sw continue` resumes the worker's own session/thread |
| Parallel work needs many windows | Dispatch N workers from one session; wall clock ≈ slowest branch |
| Closing the chat loses everything | `sw run` rides a DSH job; `sw dispatch` keeps running detached |
| No idea what the worker is doing | `[think]/[tool]/[result]/[say]` mirror log + Workers panel + full session |

## Install

```bash
git clone https://github.com/tsinling0203/dsh-supervisor-mode.git
```

Then, inside DSH:

```
plugin_manager(action: install_bundle, target: /absolute/path/dsh-supervisor-mode)
plugin_manager(action: list_plugins)     # expect include:preset-supervisor = active
```

Restart DSH once (or reload the page). The mode picker gains **监督模式 / Supervisor**.

CLI + skill only (no preset):

```bash
./scripts/install.sh
sw doctor
```

## Quick start

```bash
sw run "make src/utils/date.ts use IANA zones, pass tests, reply DONE" \
       --cwd ~/code/proj --verify "pnpm test -- date" --timeout 1800

sw brief <job>          # one-line progress, non-blocking
sw verify <job>         # re-run the gate
sw continue <job> "scenario 2 still uses local time"   # same session, not a restart
```

In the supervisor session, always launch `sw run` with `run_in_background: true`,
answer with one line ("dispatched w-…, ~N min"), then end the turn. DSH notifies you
when the job settles.

## Engines

| Engine | Command | Notes |
|---|---|---|
| **dsh** (default) | `sw run "…"` | **default model `deepseek-v4.1-flash`** (opencode-go route); auto tier: edits → `worker-lean`, web needs → `worker-fast`. `--model` overrides the model, `--provider qwen\|opencode\|deepseek\|pro` switches route |
| codex | `sw run "…" --agent codex` | `gpt-6.1-sol` + high effort, honours `~/.codex/.env` proxy |
| opencode | `sw run "…" --agent opencode` | runs `opencode run --standalone`: it **needs a private server**, otherwise tools execute inside the background server's directory (we hit this); a "write one file + reply DONE" task takes ~**6s** |
| agy | `sw run "…" --agent agy` | Antigravity CLI: `agy --new-project --print` (also needs `--new-project`, or it writes into the previous project); `--effort low\|medium\|high\|xhigh\|max`; small tasks ~**14–17s** |
| claude | `sw run "…" --agent claude` | `claude -p --output-format stream-json --resume` |

Nothing escalates to codex/claude/opencode automatically — only explicit flags do.
Planning/review default to codex: `sw plan "…" --bg`, `sw review <job> --bg`.

## Data

Everything lives under `~/.dsh/workers/` as plain files: `registry.jsonl`,
`jobs/<job>/{meta.json,task.md,r*/{events.jsonl,mirror.log,result.md},verdict.json,review.md}`,
`notices/`, `plans/`. No database.

## Requirements

DSH `>=0.2.1-rc.1 <0.3.0` (desktop or web profile) · Python `>=3.9` · Node `>=18`.
Optional engines just need `codex` / `opencode` / `agy` / `claude` on `PATH`.
Platform: **macOS / Linux verified**; Windows untested (`sw` is cross-platform, `scripts/install.sh` is bash).

## Uninstall

```
plugin_manager(action: remove_bundle, target: dsh-supervisor-mode)
./scripts/uninstall.sh
```

## Docs

- [docs/INSTALLATION.en.md](docs/INSTALLATION.en.md) — install paths, verification, troubleshooting
- [docs/COMMANDS.en.md](docs/COMMANDS.en.md) — every `sw` command
- [docs/architecture.en.md](docs/architecture.en.md) — components, data flow, self-healing
- [docs/FAQ.en.md](docs/FAQ.en.md) — common questions and pitfalls

## Privacy

- **No credentials in this repository.** API keys are read at runtime from environment
  variables or `~/.dsh/.credentials.yaml`; they never reach the repo, logs, docs or screenshots.
- **Docs and screenshots use synthetic data**: example ids look like `w-20261101-120000-wxyz`,
  cwds are `acme-*`, sessions are `session-demo-*`.
- **Runtime data stays local** under `~/.dsh/workers/`; `sw serve` binds `127.0.0.1` only.
- Run `./scripts/check-secrets.sh` before publishing — it blocks `sk-…`, absolute home paths,
  real session/job ids, private keys and GitHub tokens.

## License

MIT — see [LICENSE](LICENSE) and [NOTICE.md](NOTICE.md).
