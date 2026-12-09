# 命令参考

**中文** · [English](COMMANDS.en.md)

`sw` 是单文件 Python CLI（3.9+，无第三方依赖）。所有命令都支持 `--home <dir>`（或 `$SW_HOME`）指向别的状态根目录，便于隔离测试。

```
sw <command> [options]
```

---

## 派发与执行

### `sw run "<任务>" [选项]`

前台跑一个 worker。**放进 DSH 的后台任务里（`run_in_background: true`）就是 DSH 的 job**：
Jobs 面板可见、完成时 harness 自动通知、`job_output` 直接拿到终态 JSON。

```bash
sw run "在 src/utils/date.ts 里改用 IANA 时区，跑通 tests，只回复 DONE" \
  --cwd ~/code/proj --verify "pnpm test -- date" --timeout 1800
```

| 参数 | 说明 |
|---|---|
| `--cwd <dir>` | worker 的工作目录（默认当前目录） |
| `--verify "<cmd>"` | 验收 gate（可复跑命令）；settled 后自动执行 |
| `--expect <glob>` | 产物 glob，可重复；与 gate 共同决定 `verdict` |
| `--protect-tests` | 开工前保存测试结构基线；验收时检查测试删除、断言减少、新增 skip/only/todo |
| `--baseline` | worker 启动前运行同一 gate，保存真实退出码、失败用例身份与日志；隐含文件快照 |
| `--allow-preexisting` | 仅配合 `--baseline`；明确允许已识别的既有失败通过，保留非零退出码 |
| `--snapshot` / `--scope <glob>` | 保存开工文件；scope 可重复，范围外变化使验收失败（即使没有 gate） |
| `--snapshot-max-mb` / `--snapshot-max-files` | 快照上限，默认 100 MB / 10000 文件，超限在 worker 开工前失败 |
| `--strict-tests` | 拒绝复合 shell 命令及常见缩小测试范围的参数；可与 `--protect-tests` 合用 |
| `--exclusive` | 相同 SW_HOME 和 cwd 的参与任务串行，包含开工基线和自动 gate；排队可取消 |
| `--request-id <id>` | run / dispatch 请求去重；相同参数复用原 job，冲突拒绝，不确定结果返回 exit 3 |
| `--timeout <sec>` | worker 超时（0 = 不限） |
| `--agent dsh\|codex\|claude\|opencode` | 执行引擎，默认 dsh |
| `--provider deepseek\|qwen\|opencode\|codex` | 用哪条额度（自动生成 overlay） |
| `--model <m>` / `--effort <e>` / `--sandbox <mode>` | 覆盖模型 / 思考档位 / 沙箱 |
| `--patch <yml>` | 直接用现成 overlay（优先级最高） |
| `--owner <session-id>` | 归属会话（默认 `$DSH_SESSION_ID`） |
| `--quiet` | 不把 worker 的实时动静打到 stdout |

输出三段：`job_started` → `worker_session` → 实时镜像 → 终态 JSON。

### `sw dispatch "<任务>" [选项]`

detached 模式（`nohup` 起进程，关掉会话仍继续）。**不在 Jobs 面板**，完成也**不会通知**——
必须自己挂唤醒器：

```bash
sw dispatch "<任务>" --cwd ~/proj --verify "<gate>"
# 然后（run_in_background: true）
sw wait <job> --timeout 3600
```

参数同 `sw run`。

---

## 持久化任务池

| 命令 | 说明 |
|---|---|
| `sw queue add "<任务>" --job ID --verify "<gate>" [run 参数]` | 只写任务；支持 `--priority P0..P3`、可重复 `--depends-on ID` |
| `sw queue import --file tasks.json` | 校验整批字段、执行配置与 DAG，再提交持久化任务契约 |
| `sw queue recover-import BATCH` | 检查现场后，显式恢复中断的 preparing 批次 |
| `sw queue start [--max-active N]` / `sw queue stop` | 后台调度 / 暂停新准入；默认容量 1，已有 worker 继续 |
| `sw queue tick [--max-active N]` | 单次准入，遵守暂停、容量和依赖门 |
| `sw queue status [--owner ID]` | 队列状态、阻断原因、容量与调度器状态 |
| `sw queue retry ID [--message "修正要求"] [--ack-uncertain]` | 显式重新排队；已知活跃执行不能绕过 |
| `sw queue export [--out backlog.md]` | 生成只读 Markdown 视图 |

每项必须有 gate。自动尝试默认 1 次，`--max-attempts 1..10` 显式增加预算；P0 优先获得下一次准入，同级 FIFO，不打断运行任务。隔离任务默认等 `apply --apply --verify-origin` 后才放行依赖，可显式 `--delivery-only`。`--require-review` / `--require-confirmation` 增加相应完成门。受管理任务的 `continue` 只排队；手工验收 / 审查也遵守容量。

批次 ID 重放不重复派活；中断和不确定性恢复、完整 JSON 示例见[任务池指南](queue.md)。

## 观测

### 通知索引与维护

| 命令 | 说明 |
|---|---|
| `sw inbox [--owner ID] [--cursor TOKEN] [--limit 100] [--all] [--ack]` | 快照分页；ack 仅确认返回页，逐 ID 确认仍可用 |
| `sw notices status` / `sw notices check [--deep] [--bg]` | 索引统计与完整性检查；deep 校验正文 |
| `sw notices backup [--file BACKUP.sqlite3] [--bg]` | 一致性备份，不覆盖现有文件 |
| `sw notices compact [--days 7] [--keep 1000] [--apply] [--bg]` | 默认预览；压缩已读旧正文，保留每个 owner 最新 N 项 |
| `sw notices compact --prune-read ...` | 显式删除无现存 job 的已读正文，保留去重 ID 与确认状态 |
| `sw notices compact --archive-legacy [--apply] [--bg]` | 提交导入后压缩归档旧 JSONL 源文件 |
| `sw notices flush [--bg]` | 重试待投递通知；不执行 worker，失败项保留并非零退出 |

通知现在以 SQLite 为准，旧 JSONL 自动事务导入；格式不合法、缺失 / 损坏数据库不会被当作空收件箱。字段、游标和恢复边界见[通知指南](notifications.md)。

### 事件历史维护

| 命令 | 说明 |
|---|---|
| `sw history status` | 可用游标范围、活动尾部大小、压缩段和消费者位置 |
| `sw logs status/read --file jobs/JOB/progress.jsonl [--cursor 0 --limit 65536]` | 诊断 / 进度日志的原始字节游标分页；完整历史包含压缩段 |
| `sw logs compact --file patrol.jsonl [--apply] [--bg]` | 默认预览；锁内压缩诊断日志，保留全部旧内容，不压缩活跃执行流 |
| `sw logs compact --file jobs/JOB/r1/events.jsonl [--apply] [--bg]` | 压缩已确认结束的执行日志；身份未知或存在写句柄时拒绝，见[指南](history.md)。 |
| `sw history compact [--apply] [--bg]` | 默认预览；分段 gzip 压缩，逻辑字节游标保持稳定 |
| `sw history compact --prune --keep-segments 8 --days 7 [--apply] [--bg]` | 只清理已消费、无现存 job / 未读通知保护的最老前缀段 |
| `sw prune --days 7 --keep 20 [--dry-run]` | 清理可删除的任务，额外保留最新 N 个终态任务；损坏通知阻止删除 |

依赖凭据过期时显示 awaiting_verification / awaiting_review / awaiting_integration，必须检查并复验；开工前复查失败记录 held / not_started，不自动执行。原目录新增文件也会使集成凭据过期。完整清理顺序、后台结果和恢复边界见[维护指南](history.md)。

### 结构化报告与外部长作业

| 命令 | 说明 |
|---|---|
| `sw result get JOB [--round N]` | 本轮 / 历史报告、实际进程证据、gate / 审查与关联作业 |
| `sw result submit JOB --round N --file report.json` | 每轮一份、有界校验、相同内容幂等；不能覆盖退出事实 |
| `sw jobs attach JOB --round N --file link.json` | 关联外部实验 / 导出，默认作为完成门；不接管进程 |
| `sw jobs status JOB [--round N]` | 有界读取本地执行侧证据；缺失、过旧和退出码未知分别显示 |

Worker 可选写 `SW_REPORT_FILE` 自动收录。所需长作业未 complete 时，队列保留容量并阻断后继，完成后须复跑 verify；取消 worker 不终止外部长作业。完整格式、读取边界与重试规则见[结果指南](results.md)。

### 常规观测

| 命令 | 说明 |
|---|---|
| `sw brief <job> [--json]` | 一行进度：state / 耗时 / 阶段 / 最近动作 / verify —— **<1 秒，随时可用** |
| `sw ps [--state running] [--json]` | 全局一行视图 |
| `sw progress <job> [-n 20]` | patrol 采样历史（看匀速还是卡住） |
| `sw log <job> [-n 40] [--follow]` | worker 事件流（`--follow` 会阻塞） |
| `sw status <job>` | 全量 meta（session_id、rounds、verdict 路径） |
| `sw list [--state] [--owner] [--limit]` | 列出 job |
| `sw dashboard [--serve] [--open] [--refresh N] [--log-lines N]` | HTML 看板；`--serve` 起本地服务 |
| `sw inbox [--owner] [--mode followup\|inject] [--ack] [--peek]` | 读完工通知 |
| `sw notify <job> [--mode]` / `sw suggest <job>` | 补发通知 / 打印投递模板 |

---

## 验收与修复

| 命令 | 说明 |
|---|---|
| `sw verify <job> [--cmd "<gate>"] [--expect <glob>]` | 复跑 gate，写 `verdict.json`；pass → exit 0 |
| `sw verify <job> --check` | 不执行 gate，只检查上次通过验收时记录的工作目录与产物指纹；失效 → exit 1 |
| `sw recover <job> [--apply] [--ack-uncertain]` | 核对 worker / 验收 / 审查中断；恢复实际退出、原会话和完整当前凭据，或确认 unknown；超过租约的孤儿 continue 轮落定 settled / unknown 且 exit 保持 null，不运行任务；[恢复指南](quality-recovery.md) |
| `sw verify <job> --allow-test-changes` | 复跑 gate，并明确认可本次测试审计告警；认可记录写入 `verdict.json` |
| `sw continue <job> "<差异>"` | 用 worker 自己的 session/thread 续跑；settled 后自动重跑 gate。默认 spawn 后立即返回 |
| `sw continue <job> "<差异>" --follow [--timeout 秒]` | 阻塞到本轮 settle/verify 再返回；放进后台 bash job 时主会话才能收到完成通知 |
| `sw review <job> [--agent codex\|claude\|dsh] [--bg]` | 只读审查 → `jobs/<job>/review.md` + `VERDICT: PASS/FAIL` |
| `sw plan "<目标>" [--cwd] [--agent] [--bg] [--out]` | 只读规划 → `plans/<ts>-plan.md` |

**`review` / `plan` 一定要加 `--bg`**：它们跑 30s–3min，前台跑会把对话锁住。

```bash
sw run "修复日期转换，保留测试，只回复 DONE" --cwd ~/code/proj \
  --verify "pnpm test -- date" --protect-tests
sw verify <job> --check
```

`--protect-tests` 是可选的测试结构审计，基线保存为 `test-baseline.json`，各轮续跑都使用开工基线。
它识别 Python / JS / TS / Go 等常见测试文件中的部分用例、断言和跳过标记，属于启发式检查，不能证明测试语义没有变弱。
合法重构也可能触发告警；检查具体差异后，可用 `--allow-test-changes` 认可本次告警，gate 和产物检查仍须通过。
该认可不会修改基线，也不会自动沿用到下次验收。

每次验收结束后会记录文件内容、权限、符号链接目标及 Git HEAD 的 SHA-256 指纹。
Git 工作目录遵循 ignore，普通目录跳过依赖与缓存；显式 `--expect` 的产物即使被 ignore 也会纳入。
sw 自身状态目录排除在外。链接指向的外部内容不会递归记录。
`--check` 对照这些记录和已保存的 gate / 产物规则，不执行测试，也不更新看板状态。
代码、未忽略的新文件、产物或 HEAD 改变后，应重新运行 `sw verify`。
旧版本没有指纹的验收记录需要重新验收一次。

验收要求 worker 已结束；验收运行期间禁止续跑，`sw wait` 会等待自动 gate 完成。
续跑会清空上一轮验收、审查和结果，避免沿用旧结论。

### 开工基线、范围与恢复

```bash
sw run "修复日期转换，只改 src/date.py 和 tests/test_date.py" --cwd ~/code/proj \
  --verify "python3 -m unittest discover -s tests" --baseline --protect-tests \
  --scope "src/date.py" --scope "tests/test_date.py" --exclusive --request-id date-fix-1
sw diff <job>
sw restore <job>                  # 只预览
sw restore <job> --apply          # 先备份，再恢复记录交付时发生变化的文件
sw confirm <job> --note "已检查结果与差异"
```

`--baseline` 在实际 cwd 中先运行测试，首次执行会比普通派发多一次 gate；这是可选的，命令自身的副作用也会发生。
快照随后保存，保留开工时的未提交内容。各轮续跑沿用同一开工基线。
比较识别 pytest、unittest、Go 与 TAP 的部分失败身份，不比较断言错误的语义。
默认非零 gate 仍失败；显式 `--allow-preexisting` 才能认可同一命令下只有已识别既有失败的结果。
无法解析、输出过大导致身份不完整、超时或命令变更都不会被当作既有失败放行。
完整日志位于 `baseline-gate/` 和 `verify-logs/`，凭据保留真实退出码和比较明细。

文件快照、diff 与 scope 使用 Git 跟踪及未忽略文件；普通目录跳过依赖和缓存，不处理 Git 子模块内容。
`--scope` 对相对路径按 Python fnmatch 匹配，`*` 可匹配路径分隔符；忽略文件不在范围审计中。
快照不复制符号链接指向的外部内容。`restore` 只处理记录交付时的新增/修改/删除，检查文件指纹和快照完整性，拒绝覆盖交付后再次修改的文件。
预览 `diff` 不刷新恢复依据；恢复备份保存在 job 目录的 `restore-backup-*`，多文件恢复不具备事务原子性。
恢复清空验收、审查和收尾确认，需要重新验收；Git HEAD 和提交历史不回退。

`--exclusive` 仅协调同一状态根目录下也使用该选项的任务；不是操作系统沙箱，不能防止编辑器和其他程序写入。
`confirm` 是可选的显式收尾记录，要求新鲜的通过凭据和没有失败/错误审查。它不替代请求者判断，也不认证操作者身份。

### 隔离执行与交付集成

```bash
sw run "修复日期转换" --cwd ~/code/proj --isolate git \
  --verify "python3 -m unittest discover -s tests" --provider qwen
sw apply <job>                         # 预览交付变更及冲突
sw apply <job> --apply --verify-origin  # 先备份，再写回原目录并复跑 gate
sw unapply <job>                       # 预览撤销这次集成
sw unapply <job> --apply               # 恢复原目录开工内容，拒绝覆盖后续编辑
```

`--isolate copy` 支持普通目录与 Git 目录，复制实际开工文件；`--isolate git` 要求 cwd 为有 HEAD 的 Git 根目录，创建 detached worktree，再带入未提交文件和实际删除状态。
原目录的工作区和暂存区不被初始化操作改写；隔离副本不复刻原暂存区。共享 Git 对象库和配置仍受原生 Git 语义约束，隔离不构成沙箱。
默认不复制忽略文件、依赖和缓存。必要时用重复 `--share-dependency node_modules` 显式链接依赖目录；共享内容可写，不能宣称它与原目录隔离。

worker、基线、gate 和续跑使用 `status.cwd` 指向的隔离目录，`origin_cwd` 是原目录。隔离隐含文件快照，沿用快照容量上限。
`restore` 只恢复隔离目录；`apply` / `unapply` 操作原目录。原目录包含 h 或普通目录均支持原有忽略规则。
交付通过验收且审查没有 fail/error 后才能集成；代码在验收后变化、原目录相关文件有后续改动，或 Git HEAD / 分支变化时均拒绝集成。
应用前把交付文件暂存并校验指纹，保存 `integration-backup-*`，先写 `integration.json` 意图再改文件。
`--verify-origin` 在原目录执行已保存的 gate，保留真实日志与退出码。gate 的副作用属于该次显式调用；撤销仅覆盖记录中的交付文件，不是整个项目的事务回滚。

重复应用同一交付不会再次写入；已应用后又续跑产生新交付时，需要新 job 才能再次集成。
`unapply` 可撤销已应用的交付，检查原目录当前内容和备份完整性，不回退 Git 提交历史。
多文件应用与撤销不具备整体原子性；中断会保留 applying / reverting 状态，不自动重试。
检查备份和当前文件后，可用 `sw unapply <job> --apply --ack-uncertain` 显式恢复该次中断；检测到其他内容变化仍拒绝覆盖。
prune 删除合格的 Git 隔离任务时会注销对应 worktree；有价值的任务应先 pin 或完成集成和 Git 归档。

### 请求、通知与生命周期

`run` / `dispatch` / `continue` 支持 `--request-id`（1–128 字符）。重试必须保留原参数和 cwd。
准入记录先落盘再执行；进程中断或尚未完成时返回原 job、`request_status=uncertain`、exit 3，不会再次启动 worker。
此时使用 `status`、`wait` 或 `events` 核实；新 request ID 表示新的副作用请求，不能用来盲目重试。
`dispatch` 返回 queued 代表已派发，完成状态仍由 wait/status 确认。

| 命令 | 说明 |
|---|---|
| `sw events [job] [--owner ID] [--cursor 0] [--limit 100]` | 生命周期事件分页；最多 500 条、扫描最多 1000 行；返回下一字节游标，半行等待补齐，截断/损坏明确报错 |
| `sw inbox --owner ID --ack-id ID` | 按稳定通知 ID 确认，可重复；`--ack` 只确认当前返回页 |
| `sw admin <job> pin\|unpin` | 固定记录，保护其不被 prune 删除 |
| `sw admin <job> archive\|unarchive` | 终态任务从默认 list 和看板隐藏/恢复，`list --all` 可查看 |
| `sw admin <job> retire\|unretire` | 禁止/恢复后续续跑，保留原生会话 |
| `sw metrics [--owner ID]` | 验收覆盖率、通过率、首轮通过任务数、含验收的耗时中位数及样本数；缺失 Token / 费用为 null |

通知按 job、owner、轮次和结论生成稳定 ID，重复收尾与补发不会生成相同通知；明确的新验收结论可产生新通知。
通知使用事务索引，旧 read 标志与 ID 迁移保留；缺少 ID 的旧记录生成稳定 legacy ID。分页和维护见[通知指南](notifications.md)。
`/events.json?job=...&owner=...&cursor=0&limit=100` 提供同样的只读查询，不改变 agent 游标。
工作台支持 `/overview.json?owner=ID&limit=20&cursor=...` 的稳定排序翻页、整个筛选范围的计数，以及 `/job.json?job=JOB&owner=ID&round=1` 的历史执行 / 验收详情。`events.json` 的 `cursor=first` 显式选择最早可用范围。见[工作台指南](workbench.md)。
逻辑字节游标跨 `history compact` 压缩保持稳定；显式清理后的旧范围会报 expired，截断 / 校验错误不自动重放。owner 精确筛选不构成本地 HTTP 认证。

---

## 引擎与额度

```bash
sw models                       # 引擎 / 模型 / 档位 / 凭据状态
sw config show                  # 当前默认（含 perAgent 覆盖）
sw config set worker.agent dsh
sw config set worker.provider qwen
sw config set worker.codex.model gpt-6.1-sol
sw config set worker.codex.effort high
sw config set patrol.interval 120
sw config set pipeline.autoContinueOnVerifyFail 1
sw config unset worker.provider
```

优先级：**单次参数 > `worker.<engine>.*` > `worker.*` > 模式人设默认**。

内置线路（`--provider`）：

| provider | 引擎 | 默认模型 | 档位 | 说明 |
|---|---|---|---|---|
| （默认） | dsh | **deepseek-v4.1-flash** | high | 走 opencode-go 线路 |
| `opencode` | dsh | deepseek-v4.1-flash | high | 显式指定同上 |
| `qwen` | dsh | deepseek-v4.1-flash | high | qwen token-plan 额度 |
| `deepseek` | dsh | deepseek-flash | – | 官方线路（当前官方模型名：`deepseek-flash` / `deepseek-v4-pro`） |
| `pro` | dsh | deepseek-v4-pro | – | 官方 pro（更强） |
| `codex` | codex | gpt-6.1-sol | high | 规划/审查/疑难 |
| `agy` | agy | Antigravity 默认 | 可选 | `agy --new-project --print`，小任务 14–17s |

**换模型**：`--model <id>` 会按当前线路生成一份 overlay（`jobs/<job>/overlay.yml`），无需手写 yml：

```bash
sw run "<任务>" --model deepseek-flash --provider deepseek   # 官方线路，最便宜
sw run "<任务>" --model deepseek-v4.1-flash --provider qwen  # qwen 额度
sw run "<任务>" --effort high                               # 只调档位（dsh 引擎同样生效）
```

> opencode-go / qwen 的 `deepseek-v4.1-flash` 只接受 `reasoningEffort: high`，其它档位会让 provider 直接报错，sw 会自动校正为 high。

---

## 守护进程

| 命令 | 说明 |
|---|---|
| `sw serve [--port 8766] [--no-keepalive]` | 核实就绪后返回；`/health.json` 只读，其他读请求默认保活 patrol/agent |
| `sw serve --stop [--instance ID]` | 核对归属、PID 启动标识与健康响应后停止；[生命周期说明](host-lifecycle.md) |
| `sw patrol start\|restart\|stop\|status\|tick [--instance ID]` | 对账、停滞告警、超过 `patrol.stall` 租约的孤儿 continue 轮落定 unknown、连续空闲 1h 自退；已验证的旧版本须显式 restart |
| `sw agent start\|restart\|stop\|status\|tick [--instance ID]` | 事件消费与可选续跑；停止核对实例 / 启动标识 / 存活响应，restart 保留游标 |

`status` 包含实际 `record.options`、`version_current` 与不确定性 `reason`。自动保活不替换旧版本，结果见 `serve.keepalive.json`；详细[归属与升级语义](host-lifecycle.md)。

pipeline 规则（`sw config set pipeline.*`）：

| 键 | 默认 | 含义 |
|---|---|---|
| `autoReview` | `false` | gate 通过后自动跑审查 |
| `reviewAgent` | `dsh` | 审查引擎，其他引擎须显式配置 |
| `autoContinueOnVerifyFail` | `1` | gate 失败自动续跑次数 |
| `autoContinueOnReviewFail` | `1` | 审查失败自动续跑次数 |
| `autoContinueOnStall` | `0` | 卡住自动续跑次数 |
| `maxRounds` | `3` | 单 job 最大轮次 |

事件消费者首次启动定位到 registry 末尾，跳过历史；重启沿用 `agent.offset`，处理停机期间的新事件。
只在完整事件处理成功后提交游标；半条 JSONL 等下次补齐，处理异常会重试，完整的坏行会记录到 `pipeline.jsonl` 后跳过。
消费者共享文件锁，过期轮次和已取消任务不会触发续跑。自动 gate 完成后才发布 settle 事件。

---

## 运维

| 命令 | 说明 |
|---|---|
| `sw doctor` | 自检：dsh / profile / worker patch / 凭据 / registry |
| `sw cancel <job>` | 终止 worker 进程组 |
| `sw reap` | 按已观察退出事实对账；证据缺失不猜测 stalled、不重派 |
| `sw prune [--days 7] [--keep 0] [--dry-run]` | 清理 canceled / 超龄终态 job；保留最新 N 项，保护活跃、验收中、执行器未退出、固定及未读通知记录 |

POSIX 上新 worker 使用独立进程组，取消和超时先发 TERM，等待最多 2 秒后发 KILL。
记录的 PID 启动标识不匹配时拒绝发送信号。旧任务缺少独立进程组记录时仅终止其 PID，避免误杀主会话。
已结束的任务重复取消不会再发送信号；执行器收尾也不能覆盖 `canceled` 状态。

---

## 退出码

| 命令 | 0 | 非 0 |
|---|---|---|
| `sw run` | outcome=ok 且 gate 未失败 | 其它 |
| `sw verify` | verdict=pass | verdict=fail |
| `sw review` | verdict=pass | fail / error |
| `sw wait` | 全部 settled 且非 fail | 有失败或验收失败 |
| `sw doctor` | 环境就绪 | 缺 dsh 或凭据 |

带 `--request-id` 的重试若结果不确定，退出码为 **3**，表示需要观察原任务，不表示任务失败或可以重启。
完整的来源能力、已集成范围与暂缓项见[参考项目集成记录](reference-integration.md)。
