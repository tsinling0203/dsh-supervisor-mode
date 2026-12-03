# supervisor-worker 参考

## 命令参考

所有命令支持 `--home <dir>`（或环境变量 `SW_HOME`）切换状态根目录，便于隔离测试。

### dispatch

```bash
sw dispatch "<task>" [--cwd DIR] [--owner ID] [--target SESSION] [--job ID]
            [--patch OVERLAY.yml] [--verify "CMD"] [--expect GLOB]... [--timeout SEC]
```

返回：
```json
{"job":"w-20261101-120000-wxyz","owner":"session-…","target":"session-…",
 "state":"running","dir":"~/.dsh/workers/jobs/w-…","follow":"sw wait w-…"}
```

- `--owner` 默认 `$DSH_SESSION_ID`（主会话）；`--target` 默认同 owner，仅用于通知路由。
- `--verify` 在 settled 后自动跑一次；`--expect` 检查产物 glob（相对 `--cwd`）。
- `--patch` 缺省取 `config.json` 的 `workerPatch`，再退到 `~/.dsh/worker-dsf-high.yml`。
- 任务文本经 stdin 递给 headless，不占 argv，不受引号/长度影响。

### 观测

| 命令 | 用途 |
|---|---|
| `sw list [--state settled] [--owner ID] [--limit N]` | Registry 视图 |
| `sw status <job>` | 单个 job 的终态 JSON |
| `sw ps [--state running] [--json]` | 全局一行视图：所有 job 的 state/phase/最近动作 |
| `sw progress <job> [-n 20]` | patrol 的进度采样历史（看匀速还是卡住） |
| `sw patrol start\|restart\|stop\|status\|tick` | 定时巡检守护：120s 采样、10min 无事件告警、1h 连续空闲自退 |
| `sw recover <job> [--apply] [--ack-uncertain]` | 检查 worker / 验收 / 审查中断，恢复已观察退出、原 session 和当前凭据；存活进程或身份未知时阻断 |
| `sw plan "<目标>" [--cwd] [--agent codex\|claude\|dsh] [--model]` | 只读规划：产出 `plans/<ts>-plan.md`（30s–3min，**必须后台跑**） |
| `sw review <job> [--agent codex\|claude\|dsh] [--prompt]` | 只读审查：`jobs/<job>/review.md` + `VERDICT: PASS/FAIL`（30s–2min） |
| `sw brief <job> [--json]` | **一行进度**（state、耗时、阶段、最近动作、verify），<1 秒，主会话随时可用 |
| `sw log <job> [-n 40] [--follow]` | 事件流（text/final/status/tool 摘要）；`--follow` 会阻塞 |
| `sw wait <job…> [--timeout S]` | 阻塞至 settled（**会占住 bash 工具**，只应放进后台 job）；任一失败/验收 fail → exit 1 |

### 事件处理（agent）

`sw agent start` 起一个事件消费者，增量读 `registry.jsonl`，按 `config.json` 的 `pipeline` 段处置：

| 事件 | 默认动作 |
|---|---|
| `settle` + gate fail | `continue` 一次（带 gate 的 exit/stderr 摘要），上限 `autoContinueOnVerifyFail` |
| `settle` + gate pass | `autoReview` 打开时跑 `sw review`（默认 dsh，其他引擎显式配置）；FAIL 则 `continue` 一次（带 review 摘要） |
| `stalled` / `reaped` | `autoContinueOnStall` 次内自动续跑，否则写通知 |

```bash
sw config set pipeline.autoReview true
sw config set pipeline.autoContinueOnVerifyFail 1
sw config set pipeline.maxRounds 3
sw agent status
```

**两道守卫**（踩过坑后加的）：首次启动把 offset 定位到 registry 末尾（绝不回放历史）；只处理 15 分钟内、且 job 状态已落地的 `settle`/`review` 事件。

## 定时巡检（patrol）

`patrol` 是**对账层**，不是事件层：进程死了就 reap、长时间无事件就告警、空闲 1 小时自退。事件由 `sw agent` 处理，两者互补。


`sw dispatch` 会自动 `ensure_patrol`，无需手动启停：

- 每 **120s**（默认）扫一遍所有 `running/queued` job，往 `jobs/<job>/progress.jsonl` 追加一行（`idle_s`、phase、最近动作）；
- 某 job **超过 10 分钟**（默认）没有新事件 → 往 `notices/index.sqlite3` 写 `job_stalled`（含判读命令与 `continue`/`cancel` 建议）；
- settled 时照旧写完工通知；
- 连续 **1 小时**没有任何在跑的 job → 巡检进程自己退出，下次 dispatch 再拉起（不留僵尸）。

`patrol.jsonl` 记录每次 tick。`agent.daemon.json` / `patrol.daemon.json` 记录实例、启动标识、代码摘要与实际参数；旧 `.pid` 仅兼容副本。`status` 为 unknown / stale 时不能按 PID 直接 kill 或宣称已停止。核实旧版本后用 `restart --instance <ID>`，保留 agent 消费位置；初次启动仍定位末尾。

调间隔（写进 `config.json` 的 `patrol` 段，之后 dispatch 自动沿用；已验证的同版本进程安全重启，旧版本需显式 restart）：

```bash
sw patrol start --interval 300 --stall 900    # 5 分钟采样 / 15 分钟判卡
sw patrol start --interval 120 --stall 600    # 默认：2 分钟 / 10 分钟
```

面板保活错误见 `serve.keepalive.json`。`dispatch` 返回 `patrol_error` 时 worker 已启动：跟踪原 job 并处理巡检故障，不重复派发。插件停用只关闭自身 HTTP 服务，独立 agent / patrol 和 worker 继续运行。

每次 gate / 审查原始输出保存在 `jobs/<job>/r<N>/quality/<kind>-<ID>/`，根目录和各轮结论仅指向最新执行。操作中断先 `sw recover <job>`：完整凭据仍对应当前文件时 `--apply` 补交；确认原进程 / 进程组已退出后，`--ack-uncertain` 只记录 unknown，不代表 PASS。再显式 `verify` 或 `review --bg` 完成同一交付，不增加 worker 轮次。`applied` 是实际恢复是否发生，`actions[].recovered` 给动作；巡检的 `quality_interrupted` 本地通知需要检查，不能据此重派。

worker 从启动时有独立退出观察器。外层 CLI 消失先查 `recover` 的 `kind=worker`：`orphan_active` 等待原 worker，不重新派发；`ready_commit` 可恢复真实退出、最终答复和 session，再只补 gate。观察器也丢失时，DONE / PASS 文本不是退出证明；必须在进程确认结束后记录 unknown，业务续跑仍需显式确认。`worker_interrupted` 是本地检查告警，不是重试指令；取消仍以原进程组身份核验为准。

判卡阈值不要压到 5 分钟以内：实测单步可到 116 秒，`npm install`/构建/截图这类单条命令常跑 3–5 分钟，
阈值太紧会把正常长命令误报成 stalled。采样间隔越长，`progress.jsonl` 行数与磁盘写越少，告警发现延迟最多一个间隔。

## 观测 worker 在干什么

| 通道 | 怎么看 | 内容 |
|---|---|---|
| job 输出（实时） | `job_output <jobId>`；Jobs 面板点开 | `[think]` `[tool]` `[result]` `[say]` 每步一行，带 `HH:MM:SS`；同时落盘 `jobs/<job>/r1/mirror.log` |
| worker 会话（完整） | `sw run` 第二行 `worker_session` 给 session id → UI 切到该 workspace 的会话列表打开 | 完整对话、reasoning、工具参数与结果，等同看一个 teammate 的轨迹 |
| CLI | `sw log <job> -n 30`、`sw brief`、`sw progress`、`sw ps`、`sw dashboard` | 事件流、一行进度、巡检采样、全局视图、HTML 看板 |

**默认引擎一律 dsh**（lean / fast 自动选）；codex / claude / opencode 只有显式指定才启用，不做自动升级。
`sw models` 列出 provider 与凭据状态；`--provider deepseek|qwen|opencode|codex` 单次指定，`sw config set worker.provider qwen` 设默认。
指定 provider 时 sw 自动生成 `jobs/<job>/overlay.yml`（含 providers 行 + agent-default-model），不再需要手写 overlay 文件。

引擎选择：`sw run/dispatch --agent dsh|codex|claude|opencode [--model M] [--effort high] [--sandbox read-only|workspace-write|danger-full-access]`。
默认值（不给参数时）来自 `config.json` 的 `worker` 段，用 `sw config set worker.agent …` 改。

实测（本机）：
| 引擎 | 小任务耗时 | 续跑凭据 | 备注 |
|---|---|---|---|
| dsh + worker-fast.yml | 5s | dsh session id | 最便宜，1.7s/步 |
| codex（gpt-6.1-sol / high，默认） | 20–75s | `thread_id` → `codex exec resume` | 判断力最好，输入 token 大 |
| opencode | 6s | `ses_…` → `--session` | 必须 `--standalone` 且 `PWD` 指向 cwd（sw 已内置） |
| claude | 未实测 | `--resume <id>` | 走 `claude -p --output-format stream-json` |
codex 走 `codex exec --json`（thread_id 可 `resume`），claude 走 `claude -p --output-format stream-json --resume`。

`sw run` 的 stdout 结构固定为三段：`job_started` → `worker_session` → 逐条镜像 → 终态 JSON（最后一行）。所以自动化和人眼都不需要额外查询。

`--quiet` 关掉镜像，只留首尾两行。

## 两种承载模式

| 模式 | 命令 | 谁托管进程 | UI/通知 | 适用 |
|---|---|---|---|---|
| **job 托管**（默认） | `sw run "<task>"`，放在 `run_in_background: true` 的 bash 里 | dsh 的 jobs 服务 | **Jobs 面板可见**、完成自动通知、`job_output` 拿 JSON | 绝大多数任务 |
| detached | `sw dispatch "<task>"` | sw 自己 nohup | 面板看不到；要挂 `sw wait` 唤醒器 + patrol 巡检 | 会话关掉也要继续、跨会话、>1 小时 |

两者共用同一套 registry / verdict / continue：job 里跑完照样能用 `sw verify` / `sw continue`。

## 通知（谁能唤醒会话）

`sw` 是普通进程，通知保存在本地 `notices/index.sqlite3`，不能靠写数据库唤醒会话。旧 JSONL 自动导入；待投递记录保存在 job/outbox。唤醒通道只有三条：

| 通道 | 做法 | 特点 |
|---|---|---|
| **后台 job 完成通知**（首选） | dispatch 后 `run_in_background: true` 跑 `sw wait <job> --timeout 3600` | 精确、零配置；job 一结束 harness 就叫醒主会话，拿 `sw wait` 的 JSON 直接验收 |
| schedule 定时投递 | `schedule_create` 每 10 分钟投 `sw inbox --mode followup --ack` | 兜底，后台 job 意外死掉时仍能收到；有轮询延迟 |
| 用户下句话 | 用户主动问时 `sw brief` / `sw inbox` | 被动，不能算通知 |

典型事故：dispatch 完直接结束本轮、没挂后台 job → worker 完成了，`notices/` 里躺着，主会话静默直到用户自己打字问。

## 通知

| 命令 | 用途 |
|---|---|
| `sw inbox [--owner ID] [--mode followup\|inject] [--ack] [--peek]` | 读完工通知 |
| `sw suggest <job>` | 打印 followup / inject 两套投递模板 |
| `sw notify <job> [--mode …] [--target …]` | 手动补一条通知（重试投递时用） |

通知不做网络投递：`sw` 只产出**结构化消息**，真正的投递由 dsh 的会话机制完成
（主会话 followup 即“下一轮用户消息”，inject 即“下一步插入”，跨会话用
`schedule_create` 或 `remote_send_message`）。

### 验收

| 命令 | 用途 |
|---|---|
| `sw verify <job> [--cmd CMD] [--expect GLOB]` | 复跑 gate，写 `verdict.json`，pass→exit 0 |
| `sw continue <job> "<msg>" [--session-id SID]` | 同 session 续跑；无 session 时转为新一轮 |

`verdict.json` 字段：`verdict / cmd / exit / stdout_tail / stderr_tail / artifacts[] / expect_ok`。

### 运维

| 命令 | 用途 |
|---|---|
| `sw doctor` | 检查 dsh、profile、worker patch、凭据 refs、Registry 规模 |
| `sw cancel <job>` | SIGTERM 进程组，state=canceled |
| `sw prune --days 7 [--dry-run]` | 清理 canceled/超龄 job 目录 |

## 状态机

```
queued ──start──> running ──settle──> settled ──verify pass──> verified
   │                 │                   │
   │                 └──timeout/error────┴──> settled(outcome=timeout|error|failed|empty)
   └──cancel──────────────────────────────> canceled
```

- `outcome` 与 `verdict` 正交：`outcome` 说 worker 跑得怎样，`verdict` 说产物合不合格。
- `state=verified` 只在 `outcome=ok` **且** `verdict=pass` 时出现。
- 续跑会清空 `verdict`，settled 后重跑 gate，所以“修好了”会自动变成 verified。

## headless JSON 事件（`r*/events.jsonl`）

| type | 关键字段 | 用途 |
|---|---|---|
| `session` | `sessionId`, `cwd` | 捕获 Worker session id（续跑凭据） |
| `status` | `phase`(turn_start/step_start/step_end/turn_end), `turn`, `step`, `usage`, `reason` | 进度与错误原因 |
| `text` | `text` | 增量回答 |
| `final` | `text` | 终态回答 = `result.md` |
| `error` | `message` | 启动级错误（如参数错误） |

`turn_end.reason.kind == "error"` 即判定本轮失败，`reason.error.message` 记入 `rounds[].error`。


## 性能基线（本机实测，2026-11-11）

同一任务（读 README、抽二级标题、写文件）：

| 配置 | 墙钟 | 步数 | 每步 |
|---|---|---|---|
| `--patch worker-fast.yml`（deepseek-chat） | **5s** | 3 | 1.7s |
| 默认 high（opencode-go / deepseek-v4.1-flash） | **35s** | 4 | 8.8s |

真实项目任务（40–58 步）：high 档 549s / 656s。取消的三个 job 分别空转 1037s / 1314s / 4206s。

结论：模式固定开销只有 2–5 秒（dsh 冷启动）；墙钟 ≈ 步数 × 每步 LLM 往返。想快就压两处：
1. **换档**：探索类走 fast overlay（每步 1.7s vs 8.8s）；
2. **砍步**：任务书给导航、验收写清、失败用 `sw continue` 续跑而不是重派。

opencode-go 的 deepseek-v4.1-flash 只接受 `reasoningEffort: high`；配 `medium`/`off` 会直接
`UNSUPPORTED_REASONING_EFFORT` 失败——快档要换 route，不是调档位。

## 故障排查

| 症状 | 原因 | 处理 |
|---|---|---|
| `unknown option '--patch'` | launcher 参数排在 app 参数后 | 已在 `build_headless_cmd` 修正：`dsh --profile headless --patch F --json …` |
| `MISSING_CREDENTIAL` | worker 环境没带 key | `sw` 从 `~/.dsh/.credentials.yaml` 的 `refs` 注入；已 export 的优先 |
| 一直 running 不动 | headless 卡在审批/网络 | `--timeout` 护栏；`sw log --follow` 看事件；必要时 `sw cancel` |
| 通知看不到 | owner 与当前 session 不一致 | `sw inbox --owner <$DSH_SESSION_ID>`；`sw list` 查 owner |
| verdict 一直 fail | gate 命令本身有误 | `sw verify <job> --cmd "<正确命令>"`，新命令会写回 job |
| 多个 worker 抢同一文件 | 共用 cwd | 每个 job 独立 `--cwd`（或独立 worktree） |

## 与 dsh 原生能力的对应

| 图中节点 | 原生等价 | 本模式补充 |
|---|---|---|
| 后台 bash 调用启动器 | 后台 job（`run_in_background`） | 结构化 job id + Registry + owner |
| tool-jobs 完成通知 | job 完成通知事件 | `settled` 事件 + `notices/*.jsonl` + followup/inject 模板 |
| 主会话空闲 followup / 忙碌 inject | 会话消息投递 | `sw inbox --mode` 产出可直接发送的消息体 |
| Schedule 定时投递 | `schedule_create` | 定时跑 `sw inbox --ack` 做完工巡检 |
| 验收失败用 session id 续跑 | `dsh headless --session-id` | `sw continue` + 自动重跑 gate |
| Worker Session / JSON 日志 | headless 自身 session 日志 | 每轮 `events.jsonl` + `result.md` 快照 |
