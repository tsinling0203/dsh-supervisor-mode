---
name: supervisor-worker
description: 用独立 dsh headless 进程跑长任务，主会话只做派发、监督、验收（sw CLI：dispatch / wait / inbox / verify / continue）。需要真实进程隔离、并行多路、跨轮次续跑、或给任务留下可审计 Registry 时使用。
whenToUse: 任务超过单轮上下文、需要并行多路、需要独立 workspace/Git 提交、需要失败后按原 session 续跑、或需要给一批任务留可审计的 job registry 时。
---

# Supervisor / Worker 模式

主会话**不亲自干活**，只做四件事：**对话 → 派发 → 监督 → 验收**。
真正执行的是独立 `dsh --profile headless` 进程（自己的 session、自己的上下文、自己的 cwd）。

```
主会话(owner) --sw dispatch--> job Registry --启动--> dsh headless(Worker Session)
      ^                                                   |
      |                                                   v
      +-- sw inbox / sw wait <-- settled 事件 <-- JSON 输出 + session 日志 + 产物
      |
      +-- sw verify（复跑测试/查产物）--fail--> sw continue --session-id--> 同一 Worker 续跑
```

## 引擎分工（默认 dsh，其他引擎显式选择）

| 环节 | 命令 | 默认引擎 |
|---|---|---|
| 规划 | `sw plan "<目标>" --cwd <项目> --bg` | **dsh**（只读；显式 `--agent codex` 可切换） |
| 审查 | `sw review <job> --bg` | **dsh**（只读，输出 `VERDICT: PASS/FAIL`；其他引擎显式指定） |
| 执行（默认） | `sw run "<任务>"` | **dsh**（改代码→lean / 要联网→fast），不自动升级引擎 |
| 执行（显式要更强） | `sw run "<任务>" --agent codex` | codex，gpt-6.1-sol + effort high（走 `~/.codex/.env` 代理） |
| 执行（快/省） | `sw run "<任务>" --patch ~/.dsh/workers/worker-fast.yml` | dsh + deepseek-chat（1.7s/步） |
| 执行（qwen 额度） | `sw run "<任务>" --provider qwen` | qwen-token-plan-cn / deepseek-v4.1-flash / high |
| 执行（opencode 额度） | `sw run "<任务>" --provider opencode` | opencode-go / deepseek-v4.1-flash / high |
| 执行（claude） | `sw run "<任务>" --agent claude --model <m>` | claude -p（stream-json） |
| 执行（opencode） | `sw run "<任务>" --agent opencode [--model provider/model#variant]` | opencode run（私有 server） |

看有哪些、额度是否就绪：`sw models`（provider / 模型 / 档位 / 凭据状态一张表）。

`--provider` 会按名字自动生成 worker overlay（`jobs/<job>/overlay.yml`），**不需要手写 yml**。

引擎/模型/档位/provider 的**默认值**写进配置，之后所有派发自动沿用：

```bash
sw config set worker.provider qwen      # deepseek | qwen | opencode | codex
sw config set worker.agent codex        # dsh | codex | claude | opencode
sw config set worker.codex.model gpt-6.1-sol   # 按引擎覆盖
sw config set worker.codex.effort high        # codex: model_reasoning_effort
sw config set worker.model gpt-5-codex
sw config set worker.sandbox workspace-write
sw config unset worker.agent            # 回到 dsh
sw config show
```

- **`sw plan` / `sw review` 一律加 `--bg`**：长任务在后台写 `plans/*.md` / `jobs/<job>/review.md`；默认 dsh，需要 codex 时显式指定 `--agent codex`。
- codex 单轮输入 token 很大（约 20–60k），**别用它做琐碎小活**；它值钱的地方是判断力：方案、边界、审查。
- 续跑凭据：codex 用 `thread_id`（`codex exec resume`），dsh 用 session id，`sw continue` 自动区分。
- `sw review` 的结论落在 `jobs/<job>/review.md`，与 `verdict.json`（可复跑 gate）互补：**gate 管"跑得过"，review 管"对不对"**。

## 何时用它，何时不用

| 场景 | 选择 |
|---|---|
| 一个长任务（>10 分钟）、要独立上下文 | `sw dispatch` |
| 3 路以上互不相干的活、要并行 | 多次 `sw dispatch`（各自独立进程） |
| 只需读几段代码、一次问答式分析 | 原生 `subagent` / 直接自己做 |
| 需要跨小时/跨天的定时动作 | `schedule_create` + `sw inbox`（见下） |
| 需要真实子进程、真实 Git 提交、真实测试输出 | `sw dispatch --cwd <repo> --verify "<test cmd>"` |

**判据**：只要“验收”需要一个可复跑的命令或一份产物，就该走 worker，而不是 subagent。

## 一次完整循环（照抄执行）

### 有依赖的持久化任务池

一批需要优先级、依赖与明确验收门的任务，用 `sw queue add` 或 `sw queue import --file tasks.json` 建立契约，再 `sw queue start --max-active N` 后台调度；默认容量 1、默认引擎 dsh。每项必须有 gate。`sw queue status` 返回阻断原因，`export` 是只读 Markdown 视图。

- P0 优先获得下一次准入，同级 FIFO，不打断已有任务。自动尝试默认仅一次，`--max-attempts` 明确增加预算。
- `--require-review` 自动审查，`--require-confirmation` 等本轮确认；隔离任务默认等 `apply --apply --verify-origin` 后才放行依赖。
- `stop` 只停调度，已有 worker 继续；`start` 观察原 job。不要因等待超时、缺少句柄或 uncertain 重派替代任务。
- 受管理 job 的 `continue` 只重新排队；pipeline / fallback 不绕过容量。已知存活执行不能通过 `retry --ack-uncertain` 绕过；先检查进程与副作用。
- 批次重放不增加轮次，部分导入需检查后 `recover-import BATCH`。完整契约见仓库 `docs/queue.md`。
- Worker 只完成本轮工作和最终答复，不改任务池、确认通知、派生替代 worker 或向主会话注入汇报；机器 gate 与后续调度归 supervisor。
- 依赖通过结论绑定当前文件。awaiting_verification / awaiting_review / awaiting_integration 表示凭据过期，检查后复验；开工前复查失败会 held / not_started，不要派替代 job。旧审查不能因一次复验就自动适用于新代码。
- 历史用 `sw events --cursor` 读取，压缩后裸 registry 只是活动尾部。`sw history compact` 默认预览，`--apply --bg` 后台压缩，游标保持稳定；清理需显式 `--prune`。截断 / 校验错误不从 0 重放，过期游标须按 history status 明确选起点。维护细则见仓库 `docs/history.md`。
- 诊断 / 进度用 `sw logs read --file jobs/JOB/progress.jsonl --cursor 0 --limit 65536`；原路径只是活动尾部，压缩段也要保留。`sw logs compact --file ... --apply --bg` 不删除旧内容，支持已确认结束的 worker / gate / review 原始流，活跃、身份未知或仍有写句柄时拒绝压缩；升级前先停旧版写入者，禁止直接清空日志腾空间。
- Workers 工作台经 DSH Connection 读取当前 Host，可切换会话 / 全局范围、翻页任务与事件、按轮次查看退出及验收证据。面板只读，展开详情不会执行 gate 或恢复；显示的终端命令必须明确执行。费用 / Token unknown 不能汇报为 0，历史通过记录也不能替代当前 `verify --check`。
- inbox 默认每页 100 条，按返回 cursor / has_more 翻页；`--ack` 只确认返回页，`--ack-id` 确认明确 ID。SQLite 是实时收件箱，旧 JSONL 只作迁移源。notice_pending / awaiting_notice 表示投递未完成，修复存储后 `sw notices flush`，不重跑 worker；备份与已读维护见 `docs/notifications.md`。

### 单任务派发与监督

结果证据：`sw result get JOB [--round N]` 分开查看报告与进程退出、gate、审查。Worker 可选写 `SW_REPORT_FILE`，或 `sw result submit JOB --round N --file report.json`；每轮一份，8 KiB 上限，相同内容幂等，不同内容冲突，不能用自报 passed 覆盖真实 exit。

长实验 / 导出用 `sw jobs attach JOB --round N --file link.json` 关联执行侧证据，`sw jobs status JOB` 只读观察，不接管或重启进程。required 默认 true，未 complete 时保留队列容量、阻止后继 / 确认 / 集成；完成后重新 verify。未知或 stale 不等于进程已停，不能因此派替代任务。含必需关联的任务不自动续跑 / fallback / 重试，取消 worker 不停止关联作业。格式见仓库 `docs/results.md`。

1. **派发**（默认 `sw run` = dsh 的 job）
   ```bash
   # 主会话这样调（run_in_background: true）：
   sw run "<完整任务书>" --cwd <workspace> --verify "<验收命令>" --expect "<产物glob>" --timeout 1800
   # → 出现在 dsh 的 Jobs 面板；完成时 harness 自动叫你；job_output 拿终态 JSON
   ```
   - **dispatch 返回后本轮就结束**：不要在同一个响应里再等它（`sw wait`/`sleep` 都不行），否则用户看到界面静止。
   - **同时挂唤醒器**：`run_in_background: true` 跑 `sw wait <job> --timeout 3600`。`sw` 只会写 `notices/` 文件，**不能唤醒会话**；只有后台 job 完成通知能把你叫回来做 `sw verify`。没有它，worker 干完了你也不会知道。
   - 兜底：> 15 分钟的任务再加 `schedule_create` 每 10 分钟投 `sw inbox --ack`。
   - 任务书必须自包含：目标、边界（改哪些文件）、验收标准、完成时要回复的标志文本（例如 `DONE`）。
   - `--verify` 必须是**可复跑的判定命令**（`pytest -q`、`npm test`、`bash tests/smoke.sh`），不是描述。
   - `--timeout 1800` 给可能卡死的活加护栏。
   - 快档：探索/调研/清单类任务加 `--patch ~/.dsh/workers/worker-fast.yml`（reasoning=medium，单步 5–8s vs high 的 10–16s）。
   - 需要特殊模型/配置：`--patch <overlay.yml>`；需要在另一台/另一个 workspace：`--cwd`。

2. **监督**（`sw wait` 会阻塞 bash 工具，等待期间发不出任何消息——别在前台调）
   ```bash
   # 首选：派发完立刻回一句话，然后结束本轮；等待交给后台 job 或下一次被唤起
   sw wait <job> --timeout 1800      # 只在 run_in_background: true 的后台 job 里跑
   sw brief <job>                    # <1s 一行进度：state/耗时/阶段/最近动作/verify
   sw inbox --mode followup [--ack]  # 非阻塞：读完工通知（空闲用 followup，忙碌用 inject）
   sw log <job> -n 20                # 判读最近事件（--follow 会一直挂住，慎用）
   # 观测 worker 在干什么（三条通道）
   # ① job 输出 = 实时工作日志：job_output <id> 看到 [think]/[tool]/[result]/[say]
   # ② 第二行 worker_session 给出的 session id → UI 会话列表打开完整对话
   # ③ CLI：sw log / sw brief / sw progress / sw dashboard
   sw ps                             # 全局一行视图：所有 job 的 state/phase/最近动作
   sw progress <job>                  # 巡检采样历史（看是匀速还是卡住）
   sw patrol status                   # 巡检守护状态（dispatch 会自动 start）
   ```
   **硬规则**：不许为了让用户等而在前台 `sw wait`；用户问"到哪了"只跑 `sw brief`。

   **事件处理 + 定时对账（两层，不要混用）**：
   - `sw agent`（事件消费者）：tail `registry.jsonl`，`settle` → 依规则动作（gate fail 自动 `continue`、review fail 自动 `continue`、可选自动 review）。幂等 + 只处理 15 分钟内的新事件。
   - `sw patrol`（定时对账）：每 120s 扫一遍补偿——进程死了就 reap、长时间无事件就告警；它不替代事件处理。
   - 主会话唤醒仍靠后台 job 完成通知；`sw inbox` 是收件箱。

   **定时巡检**：`sw dispatch` 会自动拉起 `sw patrol`（默认每 2 分钟采样、10 分钟无新事件 → `job_stalled` 通知，
   settled → 完工通知，连续 1 小时无在跑 job 自动退出；间隔/阈值可用 `sw patrol start --interval --stall` 改并持久化）。主会话不用自己轮询，`sw inbox` 就是收件箱。

3. **验收**（不是看它说什么，而是复跑）
   ```bash
   sw verify <job>                                  # 用派发时的 gate
   sw verify <job> --cmd "<新gate>" --expect "dist/*.js"   # 换更严的 gate
   ```
   读 `verdict.json`：`verdict=pass` 才归档；`fail` 就进第 4 步。

4. **补救 / 续跑**（关键能力：不重来，接着原上下文干）
   ```bash
   sw continue <job> "验收失败：<具体差异>。修正后只回复 DONE。"
   ```
   它用**同一个 Worker session id** 续跑，Worker 记得自己刚做了什么；settled 后自动重跑 gate。
   同一 job 可无限续跑，轮次记在 `rounds[]` 里（`r1`, `r2`, …）。

5. **收尾**
   - `sw status <job>` 存档要点（cwd、session_id、verdict、轮次）。
   - 任务成功且产物已验证 → 在回复里给用户结论与产物路径。
   - 长期不用的 job：`sw prune --days 7`。

## 投递语义（对应图中两条回流箭头）

- **主会话空闲 → followup**：把 `sw inbox --mode followup` 的 `message` 原样作为下一轮用户消息投给自己（或 `schedule_create target=this_session` 定时投递）。
- **主会话忙碌 → inject**：用 `--mode inject` 的短消息，插在下一步之前，不改写当前步骤。
- **投到别的会话**：`--target <session-id>` 记录下来，配合 `schedule_create`（`target: new_once/this_session`）或 `remote_send_message` 投递。

## 定时投递（图右上角 Schedule）

需要“每 N 分钟收一次完工通知”或“到点验收”时，建一个定时任务把 `sw inbox` 拉到的内容送进会话：

```
schedule_create(
  title: "worker 完工巡检",
  rrule: "DTSTART;TZID=Asia/Shanghai:20261111T090000\nRRULE:FREQ=MINUTELY;INTERVAL=30",
  target: "this_session",
  prompt: "运行 `sw inbox --mode followup --ack`；有通知就按 followup 处理（验收/续跑），没有就只回复：无新完工。"
)
```

## 纪律

- **不要用 shell 后台 `&` 自己起 headless**：走 `sw dispatch`，否则没有 Registry、没有 settled 事件、没有续跑凭据。
- **验收必须复跑命令**，不采信 worker 的自述。
- **一个 job 一个 cwd**；跨项目就派多个 job，不要共用目录。
- **并行的 job 之间不要共享可写文件**（除只读依赖）。
- **成本**：每个 worker 是完整 dsh 会话，按需派发，不要一次开十几个。
- **失败先读证据**：`sw log <job> -n 80`、`sw logs read --file jobs/JOB/rN/stderr.log`、`verdict.json` 再决定续跑还是重派。

## 存储布局（可审计）

```
$SW_HOME (默认 ~/.dsh/workers)
├── registry.jsonl               # dispatch/start/settle/verify/continue/cancel 事件流
├── jobs/<job>/
│   ├── meta.json                # 状态机快照：state/outcome/session_id/rounds/verdict
│   ├── task.md                  # 原始任务书
│   ├── r1/events.jsonl          # dsh headless --json 原始事件流
│   ├── r1/{stdout.log,stderr.log,result.md}
│   ├── r2/…                     # continue 的后续轮次
│   └── verdict.json             # 验收证据（命令、exit、产物命中）
└── notices/index.sqlite3        # 实时通知索引（旧 JSONL 自动导入，待投递记录在 job/outbox）
```

## 可选的基线、范围与可靠请求

需要并行修改同一项目时，可加 `--isolate git`（Git 根目录）或 `--isolate copy`（普通目录也可）。
它们保留实际开工文件，worker 与 gate 在 `status.cwd` 的隔离目录执行；`origin_cwd` 记录原目录。
验收后先用 `sw apply <job>` 看差异和冲突，请求者授权集成时用 `--apply --verify-origin`。
原目录后续改动会阻止覆盖，原内容先备份。需要撤销时 `sw unapply <job>` 预览，明确要求后再用 `--apply`。
中断的集成保持不确定，先检查备份，再决定是否 `--ack-uncertain`；不要自动覆盖或新建替代请求。
依赖缓存默认不复制，只有显式 `--share-dependency` 才共享，而且共享目录可写；不把这些机制称为沙箱。

`plan` / `review` 也支持 `--provider` / `--patch`，后台参数保持一致；审查过程中代码或轮次变化时必须重新审查。

对代码任务，可在正常 `sw run` 命令中加入以下参数，仍放进 DSH 后台 job：

```bash
sw run "<任务书>" --cwd <项目> --verify "<同一条测试命令>" \
  --baseline --snapshot --protect-tests --exclusive --request-id <本次唯一请求ID>
```

- `--baseline` 会先在实际 cwd 运行一次 gate，再捕获开工文件；派发成本包含这次测试，命令自身的副作用也会发生。
- 已有失败默认仍不通过。确认属于既有测试问题后，才显式采用 `--allow-preexisting`；未知格式和新失败不能放行。
- 已知允许修改的路径时，用重复 `--scope "<相对路径glob>"` 约束变更。Git ignore、依赖和缓存不在范围审计中。
- `--strict-tests` 可拒绝 shell 复合命令及常见缩小范围参数；测试改弱审计为启发式规则，合法重构先看差异再明确认可告警。
- `--exclusive` 只协调同 SW_HOME / cwd 且也加该选项的任务；不阻止用户或其他程序编辑。
- 请求重试沿用相同 `--request-id` 和原参数；exit 3 表示不确定，查原 job，不换 ID 盲目重派。
- `sw events <job> --cursor <上一页cursor>` 增量读生命周期；完整原始 worker 输出仍用 `sw log`。
- `sw diff <job>` 查看交付变更。`sw restore <job>` 仅预览；请求者明确要求恢复时才用 `--apply`，先备份并拒绝覆盖后续改动。
- 结果验收后按请求者结论运行 `sw confirm <job> --note "<结论>"`。这是显式记录，不代表命令调用者已获人工身份认证。
- inbox 的稳定通知 ID 可用 `--ack-id` 确认；归档 / 固定 / 退役用 `sw admin`，费用与未知用量不要自行猜测。

完整的采用范围和暂缓能力见包内 `docs/reference-integration.md`。

## 与多任务编排的关系

`supervised-workers` 管**多任务编排**（DAG、调度器、独立 worktree、集成合并门），适合 4–8 个子任务、小时级工程。
`supervisor-worker`（本技能）管**单个 worker 生命周期**：派发 → settled → 验收 → 同 session 续跑，轻、贴 dsh 原生。
要编排就先用 DAG 拆，再用本技能逐个 job 派发与验收。

Workers 面板当前轮次可显式取消、续跑、后台复验 / 审查和确认已展示通知；历史轮次只读。状态过期需刷新，超时先核对持久化操作记录，不自动换请求 ID 重派。未知执行仍先检查 `sw recover`，面板不隐式认可未知结果。
