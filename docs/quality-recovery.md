# 执行事实、验收日志与中断恢复

[English](quality-recovery.en.md) · [命令](COMMANDS.md) · [结构化结果](results.md)

## 各次执行独立留存

每次开工基线、验收、原目录复验和审查都使用独立目录：

```text
jobs/<job>/r<N>/quality/
├── baseline-<ID>/
├── verify-<ID>/
├── integration-<ID>/
└── review-<ID>/
```

gate 保存完整 `stdout.log` / `stderr.log`、`launch.json`、`process.json` 和 `gate-result.json`。验收还保存 `operation.json` 与该次 `verdict.json`。审查保存 prompt、原生事件、stderr、实际执行记录、意图和该次结论。重复验收、重复原目录复验或同轮重新审查不覆盖已有执行目录。

任务根目录的 `verdict.json` / `review.md` 和各轮的结论文件仍表示最新结果；其中的 `logs` / `operation` 指向具体执行。历史原始文件保留到相应任务显式清理。它们目前没有通用自动压缩策略；长时间运行的日志维护仍在融合账本内继续实施。

## 先记录身份，再执行命令

内部 `_exec` 在真正运行 gate 或模型命令前，持久化本次启动 ID、PID、进程组和启动标识。监督进程消失后，恢复仍能识别存活子进程。处于启动窗口、尚未执行命令的启动器可被恢复流程围住：恢复先将意图改为 `not_started`，迟到的启动器随后退出，不再执行旧命令。

恢复同时检查监督进程和子进程。即使 shell 组长已经退出，只要同组后代仍运行，就保留保护。PID 复用不作为原进程存活证据；身份未知或权限不足则继续阻断。

## 查看与应用恢复

```bash
sw recover <job>                    # 只查看诊断
sw recover <job> --apply            # 提交已完整落盘且仍有效的结论
sw recover <job> --apply --ack-uncertain
```

| 状态 | 含义与处理 |
|---|---|
| `none` | 没有待恢复的操作 |
| `active` | 原监督进程仍在运行，等待它完成 |
| `orphan_active` | 监督进程已消失，子进程或进程组仍运行；不接管、不终止、不重派 |
| `unknown` | 身份、路径、意图或过程证据无法核实；即使加确认标志也不绕过保护 |
| `ready_commit` | 结论与真实退出记录完整，轮次、操作和当前工作区仍一致，可提交而不重跑 |
| `interrupted` | 原进程已退出，但没有完整有效结论；查看日志后才能确认记录为中断 |

`--ack-uncertain` 只允许记录未知结果并清理已证实结束的操作占位，不代表验收通过。`apply_requested` 表示请求应用，`applied` 表示确实发生了恢复，具体动作列在 `actions[].recovered`；原日志与 `recovery.json` 始终保留。应用请求因活跃或未知操作受阻时返回 exit 3；已处理或没有待恢复操作返回 0。

完整凭据恢复还检查实际退出码、workspace 指纹、当前轮次、命令 / 产物契约以及审查期间的工作区一致性。错误退出不能因 PASS 文本变为通过，旧轮次或过期凭据不能晋升为当前结果。恢复不运行 gate、审查模型或 worker。

## 继续完成同一交付

确认中断后，结果标记为 `unknown`，相关队列保持 `uncertain` 并占用容量，后继不放行，自动 pipeline 不重复执行业务任务。可以显式只重跑缺失的完成步骤：

```bash
sw verify <job> --cmd '<gate>'
sw review <job> --provider qwen --model deepseek-v4.1-flash --effort high --bg
sw verify <job> --check
```

新 gate / 审查完成后清理相应的未知标记，原 worker 的轮次不增加。确实要重新执行业务任务时，仍需显式使用 `continue --ack-uncertain` 或 `queue retry --ack-uncertain`，并遵守容量、存活进程与关联作业保护。

巡检涵盖已 settled 但正在验收 / 审查的任务；只有完整且当前有效的凭据可以自动补交，未知结果留待检查。已确认结束但结果未知的操作不算活进程；任务记录仍保护清理。通用日志轮转和远程进程接管仍需继续实施和运行时适配。

巡检对待检查操作写入稳定 ID 的 `quality_interrupted` 本地通知，不因重复 tick 增加同一告警。完整凭据补交后会投递完成通知，沿用已有 outbox 机制；通知失败不改变 worker 的执行事实。

## worker 监督进程中断

worker 从启动时就有独立退出观察进程。外层 CLI 消失后，观察进程继续等待原生命令，并保存实际退出、原始事件 / stderr 的 SHA-256 与字节数。它继续执行原有超时约束；恢复不会创建替代 worker，也不附着或接管一个原本没有观察器的进程。

每轮增加 `worker-intent.json`、`supervision.json`、`process.json`、`engine.json`、`observed-exit.json`。`execution.pid` 是进程组所有者，`engine_pid` 是原生命令 PID，`exit` 来自原生命令；`wrapper_exit` 单独记录包装层退出。引擎无法启动时 `native_started=false`、`state=not_started`、`exit=null`，不把启动器的 127 冒充原生退出码。

`sw recover JOB` 的 `actions` 同时返回 `kind=worker` 的诊断：

- 原监督进程或 worker / 观察器 / 进程组仍活着时保留保护。未知 PID 身份不允许确认绕过；已验证复用的 PID 不会收到信号。
- 原生命令已被观察到退出、事件校验一致时，`--apply` 恢复实际结果、会话 ID 和退出事实，轮次不增加。已经完整且仍有效的 gate 可以补交；否则保持队列占位，只需显式 `verify` 完成原交付。
- 观察进程也消失且没有真实退出记录时，即使日志里有 DONE / PASS，也只能在所有记录进程确认结束后用 `--ack-uncertain` 记录 unknown。它不会触发自动业务重试；确需续跑必须显式确认。
- 取消保持终态。即使元数据已变为 unknown，`cancel` 仍会核对并停止属于该任务的孤儿进程组；组内进程结束后可清理观察占位，不虚构退出码。

`worker-recovery.json` 保存恢复前状态与原因；原执行记录先备份到 `execution-before-recovery.json`。巡检用稳定 ID 的 `worker_interrupted` 本地告警提示检查。`reap` 只补交可核实事实，不再把“进程不见了”直接改成 stalled。

### 孤儿 continue 轮

`continue` 会先清空上一轮的进程身份再启动新监督进程；如果整个监督进程组在启动前后被系统杀掉，可能没有角色来得及写 settle，任务会永久停在 `queued` / `running`。现在 `patrol` 与 `recover --apply` 使用同一套确定性判定：仅当前轮 `kind=continue`、不处于 queue `pending` / `held`、`exit` 仍为 `null`，且 `pid` / `watcher_pid` / `launcher_pid`、`meta.pgid` 以及轮次内 `process.json` / `engine.json` 的 PID 和进程组全部缺失或已退出，并超过 `patrol.stall` 租约窗口时，落定为 `state=settled`、`outcome=unknown`。

落定不臆造退出码：该轮 `exit` 保持 `null`，只写入 `error="supervisor lost before the round finished"`、`orphan-round.json`、一条 registry `settle` 事件和一条完成通知。判定在任务锁内复核，重复巡检 / 恢复或并发两个 `recover` 只发布一次事实；不会新增模型轮次，也不会自动重跑业务。存在真实退出、`orphan_active`、仍存活的匹配 PID 或同组后代、正在运行的 gate / 审查，或 PID / 进程组已复用、启动标识不可确认时，一律不改判。queue `pending` / `held` 的轮次继续等待准入，不会按孤儿落定。落定后 `ps` / `list` / `brief` / dashboard 不再显示 running，`prune` 可在通知确认后正常清理；`verify` 仍可按显式复验路径重新运行 gate，worker 结论保持 unknown。

事件按流读取：单条 JSON 事件上限 1 MiB，重建的最终答复上限 8 MiB。越限、格式损坏或校验失败保留原始文件，结果保持不确定；已经观察到的真实退出码仍单独保留。旧记录已有可信退出与结果时支持恢复；没有原始退出事实的旧记录不能反推成功。

## 证据

离线测试实际终止监督进程，覆盖仍活着的 gate、组长退出后存活的后代、审查中断、持久化结论后崩溃、过期 / 损坏 / 假成功凭据、并发恢复、迟到启动器以及队列容量与依赖保护。

2026-12-02 的真实 ali DSF 任务仅执行一轮：worker 生成 `a.txt=ok` 后，验收监督进程被终止；恢复先拒绝仍活着的 gate，再将缺失的结论记录为 unknown。随后只重跑 gate 并后台审查，最终 verified / review pass、凭据仍有效，旧日志保留且只有一条完成通知。

同日还用此前真实任务的旧 `verify-logs` 记录验证升级：新版只复验 gate，生成独立目录，原日志内容不变，凭据仍有效且 worker 仍为一轮。

2026-12-03 的真实 ali DSF worker 在外层监督进程被终止后继续生成 `a.txt=ok`。恢复重建真实 exit 0 和原 session，只补 gate，仍为第一轮；随后显式沿同一原生 session 续跑生成 `b.txt=second`，两轮均通过验收，各一条完成通知，第一轮退出证据仍可查询。离线另覆盖观察器死亡、独立超时、监督层存储异常、取消、PID 复用、日志损坏、旧记录、并发恢复与迟到启动器。
