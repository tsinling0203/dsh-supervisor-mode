# Install & troubleshoot

**English** · [中文](INSTALLATION.md)

## 0. Requirements

| Item | Requirement | Check |
|---|---|---|
| DeepSeek Harness | `>=0.2.1-rc.1 <0.3.0`, desktop or web profile | DSH opens |
| Python | `>=3.9` (CLI is stdlib-only) | `python3 -V` |
| Node (plugin only) | `>=18` | `node -v` |
| Optional engines | `codex` / `opencode` / `agy` / `claude` on PATH | `which codex opencode agy claude` |
| Platform | macOS / Linux verified | Windows untested |

## 1. Install

### A. Local directory (recommended)

```bash
git clone https://github.com/tsinling0203/dsh-supervisor-mode.git ~/dsh-supervisor-mode
```

```
plugin_manager(action: install_bundle, target: "/absolute/path/dsh-supervisor-mode")
```

Expect `application: applied`. Restart DSH once (or reload the page) — the mode picker gains **监督模式 / Supervisor**.

### B. GitHub Release (tgz)

```
plugin_manager(action: install_bundle,
  target: https://github.com/tsinling0203/dsh-supervisor-mode/releases/download/v1.0.2/dsh-supervisor-mode-1.0.2.tgz)
```

### C. CLI + skill only

```bash
./scripts/install.sh            # copy sw / overlays / skills into $DSH_HOME
./scripts/install.sh --check    # verify only
./scripts/install.sh --uninstall
```

The Host half also installs these assets on DSH startup, so A/B need no script.

`SW_HOME` independently selects state and CLI storage; its default is `$DSH_HOME/workers`. See [Host lifecycle](host-lifecycle.en.md) for upgrades, ownership and disposal retention.

## 2. Verify

```
plugin_manager(action: list_plugins)   # include:supervisor-mode and include:preset-supervisor must be active
```

```bash
sw doctor
sw models
sw serve --port 8766
curl -s http://127.0.0.1:8766/overview.json | head -c 200
```

End-to-end:

```bash
rm -rf /tmp/swtest && mkdir -p /tmp/swtest
sw run "create a.txt with ok, reply DONE" --cwd /tmp/swtest --verify "test -s a.txt" --timeout 200
```

## 3. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Mode not in picker | `include:preset-supervisor` inactive, or `selectedDefault` points to a removed preset id; restart DSH |
| Workers button missing | check console for `conversation.session.header.utilities` errors; ensure port 8766 is reachable |
| `sw serve` port busy | Inspect with `lsof -nP -iTCP:8766 -sTCP:LISTEN`; verified `sw serve --stop` before changing ports in the same root. Unknown/legacy owners require [migration checks](host-lifecycle.en.md) |
| `failed to read overlay …ENOENT` | assets missing → `./scripts/install.sh` or restart DSH |
| `MISSING_CREDENTIAL` | no key in env or `~/.dsh/.credentials.yaml` refs |
| `UNSUPPORTED_REASONING_EFFORT` | opencode-go/qwen flash only accepts `high`; sw forces it |
| `You've hit your usage limit` | codex quota exhausted → `--provider qwen`; `sw agent` also falls back automatically |
| Job stuck "running" but process gone | `sw reap` (patrol does it every 120s) |
| Conversation seems locked | `sw plan` / `sw review` without `--bg`; always pass `--bg` |
| Host crashes after applying preset | preset patch too large (inspector source-frame limit); keep it < 15 KB and avoid repeated hot-apply |

## 4. Uninstall

```
plugin_manager(action: remove_bundle, target: dsh-supervisor-mode)
./scripts/uninstall.sh
```

Jobs under `~/.dsh/workers/jobs` are kept for auditing.
