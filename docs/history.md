# 凭据时效与历史维护

[English](history.en.md) · [命令参考](COMMANDS.md)

## 依赖凭据会过期

队列用当前文件指纹复核保存的 gate：命令、产物模式、轮次和工作区必须匹配。后继准入前与取得工作目录锁后都会复查依赖。不会为了让队列继续而自动接受旧通过结论或重新执行业务任务。

| 状态 | 处理 |
|---|---|
| awaiting_verification | 检查文件变化，再 `sw verify PARENT` |
| awaiting_review | 当前文件 / 轮次没有匹配的通过审查，重新 `sw review PARENT --bg` |
| awaiting_confirmation | 当前验收和审查完成后，明确 `sw confirm PARENT` |
| awaiting_integration | 检查隔离交付，再 `sw apply PARENT --apply --verify-origin` |

原目录也保存 gate 完成后的完整指纹。即使只是新增无关文件，也会使旧的原目录凭据过期；交付文件没有冲突时，重复 `apply --apply --verify-origin` 只复验，不再次拷贝。交付文件本身变动仍按冲突拒绝，不能用复验覆盖后来编辑。旧集成记录缺少原目录指纹时，须先复验。

准入后、开工前发现依赖变化时，本轮记录为 not_started，任务保持 held，且不消耗自动尝试预算。依赖修复后重新准入，创建新轮次；先前没有完成的隔离 / 基线初始化仍会执行。已经启动的 worker 不会因随后编辑自动撤销或重派。

复验不会让旧审查自动适用于新文件；审查与确认都绑定本轮指纹。文件曾变化又恢复为完全相同内容时，指纹可再次匹配。检查限于实际工作区、HEAD 和声明产物，不证明外部服务或环境永远不变。租约只协调相同 SW_HOME 的参与任务，不阻止外部编辑器；复查也不是文件系统事务。

## 分段压缩

```bash
sw history status
sw history compact                  # 预览
sw history compact --apply --bg     # 后台执行，返回结果 JSON 和日志路径
sw events --cursor 0 --limit 100
```

`registry.jsonl` 是活动尾部；完整行可压缩为 `history/*.jsonl.gz`，每段解压后不超过 8 MiB。未完成的行留在活动文件。压缩不删除事件，原有整数游标仍是全局逻辑字节位置，跨分段 / 压缩保持稳定。查询返回 first_cursor / end_cursor；每页最多 500 项、扫描最多 1000 行和约 2 MiB 原始数据。为保证完整行，扫描字节上限可能多出最后一行（单行最多 1 MiB）。压缩读取使用分段范围索引，不把全部历史解压到内存。

所有当前版本 CLI 的追加、查询和压缩使用同一把 registry 锁。压缩暂时阻塞这些操作，不停止模型进程本身。大历史应使用 `--bg`；返回的 file 写最终结果，失败也会记录 state=error，详细日志使用同名 .log 文件。失败可能发生在部分维护已完成之后，先检查历史目录再决定下一步，不直接重派 worker。

压缩先持久化分段、活动尾部与 rotation.json 写前日志，再切换活动文件和布局。读写入口先恢复未完成的切换；未知内容冲突时停止，不自动截断。分段有长度、SHA-256 和 gzip 校验。活动尾部记录已知位置的末尾校验，检测常见截断 / 重写；它不是对任意外部篡改的完整认证。损坏布局先拒绝，不替换活动内容。

不要混用仍按旧布局直接读取 / 追加 registry.jsonl 的旧版 CLI。压缩后的完整历史通过 `events` / HTTP `/events.json` 读取；裸文件只是尾部。初次 agent 启动仍从当前逻辑 EOF 开始，不回放历史；初次 EOF 位于半行时，等该历史行补齐后跳过它。重启保留游标，发现截断或校验不符时停止，不自动从 0 重放。无法解析的完整事件先完整保存到 `history/invalid.jsonl`（原始字节十六进制和位置），再提交消费位置；该行不触发业务动作。普通 events 查询遇到坏行仍报错。

## 显式清理

```bash
# 先检查 / 确认通知，再决定是否清理任务：
sw inbox --peek
sw prune --days 7 --keep 20 --dry-run
sw prune --days 7 --keep 20

# 预览和执行事件清理：
sw history compact --prune --keep-segments 8 --days 7
sw history compact --prune --keep-segments 8 --days 7 --apply --bg
```

prune 保留活跃、验收 / 审查中、未知执行、固定、未确认通知、仍被依赖引用和有未解决关联作业的任务；`--keep N` 无论年龄保留最新 N 个终态任务。通知损坏会阻止清理，不把解析失败当作已读。原生 harness 的 session 文件不删除。

事件清理只删除最老的连续前缀段，并且必须同时满足：

- agent 已消费完整段；没有消费者检查点或检查点无效则不删。
- 段封存时间超过 days，且保留最新 keep-segments 段（至少 1 段）。
- 该段没有对应现存 job、仍被引用的依赖或未确认通知。先用受保护的 job prune，随后事件清理才可能删除这些历史。

默认不自动删除历史。没有 --apply 的清理是预览；现场不变时，预览与执行选择相同分段。清理不修改 agent 游标，不删除通知内容。已删除范围内的查询游标明确报 expired，使用 `history status` 的 first_cursor 显式选择新起点，不能假装该历史仍在。

## 诊断与进度日志

```bash
sw logs status --file jobs/JOB/progress.jsonl
sw logs read --file jobs/JOB/progress.jsonl --cursor 0 --limit 65536
sw logs compact --file jobs/JOB/progress.jsonl                # 预览
sw logs compact --file jobs/JOB/progress.jsonl --apply --bg   # 后台压缩
sw progress JOB -n 20
```

支持 `pipeline.jsonl`、`patrol.jsonl`、`queues/scheduler-errors.jsonl` 和 `jobs/JOB/progress.jsonl`。新版本写入者与维护共用每个日志的锁；原始尾部达到 1 MiB 后，在下一次追加前分段 gzip 压缩，每段原文不超过 8 MiB。旧进度不再截断为最后 400 行。所有历史默认保留，不改通知、事件消费者或任务结果。

原路径只保存活动尾部；`.parts/` 与 `.index.json` 一起构成完整日志，不要单独拷贝或删除。`logs read` 最多返回 65536 个原始字节，cursor 是跨轮转稳定的逻辑字节位置；UTF-8 切分边界按替换字符展示，游标仍精确计字节。`progress` 和守护进程 status 最多读取末尾 64 KiB，最多展示 1000 行，因此超长单行或更早的样本需按游标读取。

压缩先保存并校验分段，再提交写前日志，最后清空已保存的原始尾部。两次提交之间中断可恢复；发现分段损坏或原始尾部被其他写入者修改时拒绝截断。准备中但未提交的文件不纳入查询，下一次压缩清除这些临时副本。大文件使用 `--bg`，返回的 file 保存维护结果；处理失败时记录 state=error。`--out` 位于 SW_HOME 内时只能选 `history/logs-NAME.json`，防止覆盖任务状态。

升级前先停止使用同一 SW_HOME 的旧 agent / patrol / queue 和其他旧版 CLI，更新后再启动；旧版写入者不认识新锁和逻辑布局，不能混用。默认不会清理诊断压缩段；任务内进度随受保护的 job prune 一并删除。仍持有 stdout 的守护进程日志、独立 plan / capture 日志不在此命令的压缩范围；持续输出仍会占用磁盘，需要监控空间。

通知索引、正文维护与投递恢复见[通知指南](notifications.md)，独立执行日志及孤儿恢复见[恢复指南](quality-recovery.md)。[工作台](workbench.md)已提供任务 / 事件分页；整体长期负载与其他传输环境仍在[融合验收账本](integration-plan.md)中继续实施。

## 已结束的执行日志

```bash
sw logs compact --file jobs/JOB/r1/events.jsonl                # 检查并预览
sw logs compact --file jobs/JOB/r1/events.jsonl --apply --bg   # 后台压缩
sw logs read --file jobs/JOB/r1/events.jsonl --cursor 0
```

支持各轮 `events.jsonl`、`stderr.log`、`mirror.log`，以及 `quality/baseline-*`、`verify-*`、`review-*`、`integration-*` 下的 `stdout.log`、`stderr.log`、`events.jsonl`。不会自动轮转执行日志。压缩前核验对应启动记录、监督进程、原生进程与进程组均已结束，并检查当前用户可见的文件写句柄；Linux 使用 `/proc`，其他系统需要 `lsof`。仍活跃、身份未知、缺少完整启动记录或无法检查句柄时拒绝压缩，旧版无追踪记录不能强制绕过。

压缩保留完整逻辑字节、SHA-256 凭据、原始修改时间、实际退出码和轮次元数据。`sw log`、结果证据和工作台通过分段视图读取；直接读取原路径只能看到尾部，应使用 `logs read` 导出完整内容。继续任务创建新轮次，不覆盖旧日志；分段损坏时证据检查保留真实退出事实，但不再把结果判为成功。

## 孤儿 continue 轮的历史

`continue` 在启动新监督进程前会清空上一轮的 `pid` / `watcher_pid` / `launcher_pid` 等身份。若整个监督进程组随即被 OS 杀掉，轮次可能永远没有 settle 记录，旧任务会一直显示 `running`，也会被 `prune` 的 in-flight 保护挡住。现在 `patrol` / `recover` 在超过可配置的 `patrol.stall` 租约后，仅对 `kind=continue`、不处于 queue `pending` / `held`，且“当前轮仍无 `exit`，全部 PID 身份、`meta.pgid` 与 process/engine 记录的进程组均缺失或已退出”的孤儿轮次落定 `settled` / `unknown`：轮次 `exit` 保持 `null`，只记录明确的 `error`、`orphan-round.json`、一次 registry settle 和一次通知，不新增模型轮次，也不重跑业务。

该判定在任务锁内复核，因此重复巡检 / 恢复和并发恢复都只发布一次；真实退出、`orphan_active`、存活且启动标识匹配的进程、同组存活后代、queue `pending` / `held` 的等待轮次、正在跑的 gate / 审查以及无法确认启动标识的复用 PID / 进程组都不会被改判。落定后终态与普通中断恢复一样进入受保护的历史清理路径：确认通知后可 `prune`，旧轮次事件、失败门结果与 `error` 原文仍保留，不会因为补写 unknown 而删除原始执行证据。
