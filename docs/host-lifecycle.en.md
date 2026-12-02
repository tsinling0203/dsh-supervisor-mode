# Host assets and service lifecycle

[中文](host-lifecycle.md) · [Installation](INSTALLATION.en.md) · [Integration ledger](integration-plan.md)

## Installation and upgrades

The Host installs the CLI, four overlays and worker protocol. It compares bytes rather than size or timestamps. Each file is written to a temporary file, synced, then atomically replaced. Configuration and task/event/notification records remain. Redirected or nonregular managed files cause visible errors.

`SW_HOME` selects the state and public CLI directory. Its default is `$DSH_HOME/workers`; `DSH_HOME` defaults to `~/.dsh`. Skills remain under `$DSH_HOME/skills/supervisor-worker`. The Host, CLI and manual installer follow this selection consistently.

Automatic installation creates `SW_HOME/runtimes/<content digest>/` containing the CLI, overlays and protocol. The service runs from this immutable snapshot, so public CLI updates cannot rewrite its running code. Concurrent installs use separate staging directories and verify snapshots before reuse. Damaged snapshots fail closed. Old snapshots are not automatically pruned.

With explicit `autoInstallAssets: false`, the Host runs the preinstalled `SW_HOME/sw` and creates no snapshot. Assets must already be installed. The manual installer also replaces files atomically and preserves existing configuration.

## Service ownership

The Host owns the actual `_serve` child instead of a launcher that immediately exits. Readiness requires `/health.json` with matching state root, port, CLI SHA-256 and keepalive configuration.

- Owned service: disposal closes its lifecycle pipe and signals only this child, escalating to KILL if necessary.
- Borrowed service: disposal leaves it running. This includes compatible services started with `sw serve`.
- Multiple Hosts: later Hosts borrow a compatible service. If its owner leaves, remaining Hosts detect the loss and start a replacement. There may be a short interruption; this is not process takeover.
- Abrupt Host death: its pipe closes and the owned service exits. Other Hosts can replace it.
- Timeout, malformed response or version mismatch: report uncertainty/incompatibility. Network errors do not prove process death, and the occupant is never killed.

The default probe interval is two seconds. Advanced `checkInterval` accepts 100–60000 milliseconds. `keepalive: false` prevents read requests from starting patrol/agent. Health probes always remain read-only and do not add access-log entries.

**Disabling the plugin does not cancel workers or remove records/assets.** Workers, agent, patrol and queues have independent lifecycles. Host disposal only stops its owned HTTP child. Use their respective commands to stop scheduling or cancel work. Uninstallation retains task history and runtime snapshots.

## Manual services and diagnosis

```bash
sw serve --port 8766
curl http://127.0.0.1:8766/health.json
sw serve --stop --instance <instance-returned-at-startup>

# Diagnostic reads without starting patrol/agent
sw serve --port 8766 --no-keepalive
```

`serve.json` records instance ID, actual PID, process start identity, root, port and code digest. `serve.pid` remains for compatibility only. A lifetime owner lock allows only one service per state root. Stop the existing service before changing its port.

Before signaling, `serve --stop` checks the record, process start identity and health response. `--instance` additionally guards against owner replacement. Dead records can be cleaned; reused PIDs, unknown identities or mismatched health refuse signaling.

A legacy PID file without verifiable ownership is not automatically stopped or overwritten. Inspect `lsof -nP -iTCP:<port> -sTCP:LISTEN`, process commands and old logs, then stop it through its original launcher before restarting the plugin. Do not delete live ownership records to bypass checks.

Logs live at `SW_HOME/serve.log`. HTTP binds only to loopback and existing data endpoints have no authentication. Health identity coordinates versions and instances; it is not access control.

## Evidence and limits

`scripts/test-host.mjs` exercises real temporary Node/Python children for concurrent installs, byte/mode repair, damaged snapshots, startup failures, borrowing, shared replacement, crash recovery and disposal. `scripts/test-service.py` covers CLI readiness, ownership, uncertain PIDs and root selection. Neither restarts the user's DSH nor hot-applies presets.

On 2026-12-02 a native ali DSF check used a temporary Host context with real Node/Python/DSH processes. After readiness, it started a worker and disposed the Host while that worker was running. HTTP stopped, while the worker delivered `host-worker.txt=ok` with exit 0 and first-round verified/gate pass. Actual DSH plugin activation/disposal and panel behavior still require final host integration; temporary-context tests do not replace that evidence.
