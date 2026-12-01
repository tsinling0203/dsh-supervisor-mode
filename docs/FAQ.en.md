# FAQ

**English** · [中文](FAQ.md)

**How is this different from a subagent?**
A subagent is an in-process child session: convenient, but shares the host. A worker here is a
**separate process with its own session and cwd** — killable, parallel, independently auditable,
and every job leaves gate evidence on disk.

**Why `run_in_background: true` in the supervisor session?**
`sw run` blocks. Only inside a DSH background job does it become a DSH job: panel visible,
completion notice delivered. Running it in the foreground locks the conversation.

**`sw run` vs `sw dispatch`?**
`sw run` is the default (DSH job, visible, notified). `sw dispatch` is detached — survives closing
the session, but invisible to the panel and silent on completion unless you attach `sw wait`.

**Why is dsh the default engine instead of codex?**
Codex is sharper but expensive and slow (20–60k input tokens per turn). Default dsh keeps cost low;
use `--agent codex` for hard work, and `sw plan` / `sw review` (default dsh, read-only, with `--bg`) for thinking.

**What should a gate be?**
A re-runnable command, not prose: `pytest -q`, `pnpm test -- date`, `bash tests/smoke.sh`,
`test -s dist/app.js && grep -q 'export' dist/app.js`. Add `--expect "dist/*.js"` for artifacts.

**Gate passed but the result is still wrong?**
Add `sw review <job> --bg`. Gate answers "does it run", review answers "is it right".

**The worker changed things it shouldn't.**
`sw log <job> -n 60` to see what it touched; `git -C <cwd> status` to roll back. Next time put the
boundary in the task text: "only touch A and B, never `src/`, no git commit".

**How many workers in parallel?**
Practically ≤4. Each is a full model session; keep active jobs in single digits (`sw ps`).

**Job says running but the process is gone?**
`sw reap` (patrol does it every 120s automatically).

**Too many notices?**
`sw inbox --mode followup --ack` drains them; `sw config set pipeline.autoReview false` reduces
automatic actions. Unread counts are per session, never mixed.

**Mobile?**
Works well: dispatch, answer one line, end the turn; the completion notice wakes you up.

**Why do opencode / agy need special flags?**
Both keep a "current project / server directory": `opencode run` talks to a background server, so tools execute
in the **server's** directory; `agy` reuses the **previous project**. sw therefore always passes
`opencode --standalone` and `agy --new-project`, and pins `PWD` to the worker cwd — otherwise files land in
another repository (we hit this and verified the fix).

**Cost?**
Depends on steps and engine. Measured: small tasks 5s (dsh), 6s (opencode), 20–75s (codex);
real tasks 40–58 steps / 9–11 min with 94.7%–97.4% prompt-cache hit rate.
Three levers: default dsh, navigation hints in the task (fewer exploration steps),
and `sw continue` instead of re-dispatching.
