# Structured results and linked external jobs

[中文](results.md) · [Commands](COMMANDS.en.md)

Natural-language replies remain in `result.md`. Structured reports separately retain inputs, configuration, thresholds, checks, anomalies and artifact references. A reported passed item never overrides process exit, gate or review evidence.

```bash
sw result get JOB
sw result get JOB --round 1
sw result submit JOB --round 1 --file report.json
```

Example report; only v and summary are required, and extra fields are rejected:

```json
{
  "v": 1,
  "summary": "Export completed; score below requirement",
  "inputs": {"dataset": "sample", "frames": 120},
  "config": {"mode": "fast", "cache": true},
  "thresholds": [{"name": "score", "requested": "0.9", "adopted": "0.8", "met": false}],
  "items": [{"name": "export", "status": "passed", "artifact": "output.json"}],
  "anomalies": ["Score requirement remains unmet"],
  "artifacts": [{"name": "output", "path": "output.json"}]
}
```

Limits: 8192 bytes per report, 2000 summary characters, 64 scalar entries each for inputs/config, 20 thresholds, 50 items, 20 anomalies and 30 artifacts. Item status is passed / failed / skipped / unknown. Numbers must be finite; duplicate JSON keys are rejected. Artifact paths are references, not automatic file reads or acceptance proofs.

One immutable report per round: identical canonical content replays idempotently, different content conflicts. Old rounds cannot receive new or changed reports; existing old reports can be read/replayed. Submission never changes lifecycle state or acceptance.

Workers receive `SW_JOB_ID`, `SW_ROUND`, `SW_HOME` and `SW_REPORT_FILE`. Optionally write the report to `SW_REPORT_FILE` for validation/ingestion after process exit, or use explicit submit. Missing reports preserve existing behavior. Invalid input produces a round-local `report-error.json` without changing the worker outcome. The protocol is a collaboration convention, not a security boundary between a local worker and state files.

`result get` returns separate report, execution, verification, review and jobs fields. Execution records the supervisor-observed PID identity, actual exit, engine, cwd, timeout and outcome. Running/missing exit facts remain null; legacy evidence is labeled legacy_round or missing. Each round retains its latest verification/review copies. Status includes a compact current-report summary; fetch full detail by round.

The `quality` field identifies the round's independent attempt directory and, for the current round, pending intents and uncertain outcomes. Repeating verification preserves previous raw logs under `r<N>/quality/`. Inspect interruptions with `sw recover JOB`; see the [recovery guide](quality-recovery.en.md).

New workers retain an independent exit observer. After supervisor loss, result get can still read its validated native exit: `observed_by=worker_exit_witness`, with native `engine_pid` separate from the group owner. Wrapper exits are separate; missing-engine startup uses `native_started=false` and null native exit.

## External jobs

Training, export or batch work may outlive the worker. Attachment observes execution-side evidence without adopting, restarting or signaling the external process. Save as `link.json`:

```json
{
  "id": "training-42",
  "location": "local",
  "evidence_path": "training-status.json",
  "stage": "train",
  "expected_artifacts": ["metrics"],
  "required": true
}
```

```bash
sw jobs attach JOB --round 1 --file link.json
sw jobs status JOB
sw jobs status JOB --round 1
```

Optional pid must be positive; attachment captures its local start identity. A missing/reused PID is not proof of failure or success. Identical contracts replay; changed contracts conflict. Maximum 10 links per round; no new links to old rounds. Relative paths use the worker's actual cwd at attachment. Isolation setup must finish before attachment, preventing accidental binding to the origin.

The execution-side runner should atomically update evidence and heartbeat timestamps. Terminal example:

```json
{
  "v": 1,
  "id": "training-42",
  "state": "exited",
  "updated_at": "2026-12-02T08:00:00+08:00",
  "exit": 0,
  "artifacts": [{"name": "metrics", "path": "metrics.json"}]
}
```

States are running / exited / failed. Running evidence cannot include exit. Missing terminal exit is unknown; failed or nonzero exited evidence is failed. Running evidence older than 30 minutes is stale, not stopped. Missing/invalid evidence, wrong identity, invalid timezone/future timestamps, PID identity mismatch, or terminal evidence conflicting with a known live process is unknown. Exit 0 with unlisted/missing expected files is incomplete.

Only local, localhost and the local hostname permit local reads. Remote locations remain unknown without checking their PIDs locally. Evidence must be a regular file within cwd or explicit absolute `SW_EVIDENCE_ROOTS` (PATH separator). Out-of-root paths/symlinks, FIFOs, directories and files over 256 KiB are rejected. Each evidence read uses a separate helper with a one-second timeout; ten links can take roughly ten seconds overall. Artifact checks establish local allowed-file existence, not semantic validity.

Observed external exits have source linked_evidence_file. They cannot impersonate supervisor-observed worker_process exits; the local evidence producer must still be trusted. Business acceptance requires a gate.

## Completion and retry

Links default to required=true. Until required links are complete, the shell gate's actual exit is preserved but overall verification fails. The queue shows awaiting_jobs, reserves capacity and blocks successors, confirmation and delivery integration. Once complete, explicitly run `sw verify JOB` before confirmation/integration. Set required=false for observation-only links.

Required links disable automatic pipeline continuation, quota fallback and queue retry, preventing duplicate external work. Explicit retry still checks running/uncertain evidence: known running work cannot be bypassed with `--ack-uncertain`; unknown work requires inspection and explicit acknowledgement. Canceling a worker does not stop linked processes. Prune retains records with any unresolved external link, including observation-only links. Observation timeouts never redispatch work.

Long-term history maintenance, compaction and dedicated panel views remain on the [acceptance ledger](integration-plan.md).
