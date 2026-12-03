# Host assets and service lifecycle

[中文](host-lifecycle.md) · [Installation](INSTALLATION.en.md) · [Integration ledger](integration-plan.md)

## Installation and upgrades

The Host installs the CLI, four overlays and worker protocol. It compares bytes rather than size or timestamps. Each file is written to a temporary file, synced, then atomically replaced. Configuration and task/event/notification records remain. Redirected or nonregular managed files cause visible errors.

`SW_HOME` selects the state and public CLI directory. Its default is `$DSH_HOME/workers`; `DSH_HOME` defaults to `~/.dsh`. Skills remain under `$DSH_HOME/skills/supervisor-worker`. The Host, CLI and manual installer follow this selection consistently.

Automatic installation creates `SW_HOME/runtimes/<content digest>/` containing the CLI, overlays and protocol. The service runs from this immutable snapshot, so public CLI updates cannot rewrite its running code. Concurrent installs use separate staging directories and verify snapshots before reuse. Damaged snapshots fail closed. Old snapshots are not automatically pruned.

With explicit `autoInstallAssets: false`, the Host runs the preinstalled `SW_HOME/sw` and creates no snapshot. Assets must already be installed. The manual installer also replaces files atomically and preserves existing configuration.

## Service ownership

The client factory registers under the package name `dsh-supervisor-mode`; both halves declare Connection. The workbench calls authenticated `/api/dsh-supervisor/read` RPC. The Host proxies only its own overview/job/events after checking state root, version, port and keepalive configuration. Browsers no longer connect to their own 8766, and custom Host ports need no client edit. Connection's owner-only exact Fetch route carries bounded reads, never accepts writes on the read route or arbitrary destination URLs. See the [workbench guide](workbench.en.md).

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

## Independent agent / patrol ownership and upgrades

Both daemons verify instance ID, process start identity, CLI digest and readiness. `agent.daemon.json` / `patrol.daemon.json` are ownership records; PID files are compatibility copies. A lifetime `.owner.lock` prevents duplicate loops; `.start.lock` serializes start/stop operations, including concurrent panel keepalive and CLI requests.

Each process exposes read-only identity on a random loopback port recorded in its file. It has no dispatch/cancel API. Stop requires matching records, process identity, owner lease and live response, then signals only that PID with TERM. Unconfirmed exit returns `stopping` / exit 1 without launching a replacement. Failed probes never establish death or justify business redispatch.

```bash
sw agent status
sw patrol status
sw agent restart --instance <instance-from-status>
sw patrol restart --instance <instance-from-status>
sw agent stop --instance <instance>
sw patrol stop --instance <instance>
```

Automatic keepalive only borrows the same CLI version. `start` refuses silent replacement of a verified old version; explicit `restart` stops it before starting current code and preserves the event cursor. Agent restart retains its interval unless specified. An explicit start interval change safely replaces a verified same-version daemon. Patrol uses persisted configuration and saves explicit interval/stall settings.

Initial agent startup sets EOF before publishing readiness; subsequent starts retain the cursor and consume downtime events. Patrol measures a continuous idle hour using elapsed monotonic time before exiting and cleaning its records. Status reads at most the last 64 KiB of logs.

Unknown legacy PIDs, reused PIDs, damaged records, unknown start identities and mismatched responses refuse signaling. A proven reused PID with a free owner lease allows stale-record replacement on the next start without signaling that process. Legacy PID-only migration still requires inspecting and stopping the original instance.

Panel keepalive outcomes, including version/identity failures, are persisted in `serve.keepalive.json`. If patrol maintenance fails after dispatch has already launched a worker, `patrol_error` is returned alongside the original job; monitoring failure does not invite duplicate execution. Configuration writes are locked and atomic; malformed configuration is not overwritten.

## Evidence and limits

`scripts/test-host.mjs` exercises real temporary Node/Python children for concurrent installs, byte/mode repair, damaged snapshots, startup failures, borrowing, shared replacement, crash recovery and disposal. `scripts/test-service.py` covers CLI readiness, ownership, uncertain PIDs and root selection. Neither restarts the user's DSH nor hot-applies presets.

`scripts/test-daemons.py` covers concurrent starts, explicit old-version replacement, cursor retention, crash recovery, reused PIDs, wrong instances/health, concurrent configuration, patrol time and post-dispatch maintenance failure. A further native ali DSF task restarted its agent while running, then disposed the Host. It completed in one verified round with a passing gate and one completion notice. Independent agent/patrol processes survived disposal and were then stopped through verified ownership.

The same native records were subsequently used to start an older agent from the earlier runtime snapshot. Current CLI refused automatic reuse, then explicitly upgraded the matching instance while retaining its custom 0.2-second interval and cursor. The original verification receipt remained current, with one worker round and one completion notice.

On 2026-12-02 a native ali DSF check used a temporary Host context with real Node/Python/DSH processes. After readiness, it started a worker and disposed the Host while that worker was running. HTTP stopped, while the worker delivered `host-worker.txt=ok` with exit 0 and first-round verified/gate pass.

On 2026-12-03, **actual DSH 0.2.1-rc.2 Web** booted the package and supervisor preset from an independent DSH_HOME profile. It first reproduced an incorrect client factory ID preventing the entire Web UI from booting. After fixing registration, actual module loading, session slot props and Connection reads passed. The overview used a non-default port; the browser made no reads to its own 8766, and unauthenticated bridge access returned 401.

The main session's missing-credential error only materialized the real conversation UI and made no paid model call. The actual worker explicitly used `qwen / deepseek-v4.1-flash / high`, waiting for a release file in its private workspace. Shutting down the actual DSH Host closed its overview while the same native worker engine remained alive. After release, it delivered `a.txt=ok`, observed exit 0 and first-round verified/gate pass with valid raw-stream and verification receipts.

The private profile then removed the bundle and cold-restarted: the boot graph contained no client module, overview was absent, and assets/worker records remained. Re-enabling and cold-restarting restored the actual panel's same owner/job/observed exit/gate/events. There was still one round and one unread completion notice; reads neither rewrote job metadata nor created/moved an agent cursor. Presets were never hot-applied and the user's running DSH was untouched. Temporary Host/browser processes were stopped. Evidence is in `/tmp/sw-dsh-host-report.json`.

This validates actual Web hosting on macOS. Desktop IPC, other machines and other operating systems still require their environments. The read bridge does not claim ACP, permission dialogs or live steering.

Panel actions use a separate owner-only Exact Fetch route `/api/dsh-supervisor/action`, dispatching fixed operations through the immutable CLI with durable requests/results. No writes are added to the unauthenticated loopback service. See [workbench actions](workbench.en.md).
