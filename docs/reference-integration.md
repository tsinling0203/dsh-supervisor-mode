# 参考项目能力对照与集成记录

[English](reference-integration.en.md) · [命令参考](COMMANDS.md)

研究日期：2026-12-01。对照的是本机克隆的固定版本，结论不代表上游今后的版本。

- [dsh-task-suite](https://github.com/qiqll/dsh-task-suite/tree/15f3e1af1f49db94a3fa22ed971b1bbd74d81ed5)：重点阅读 `lib/verify.js`、`filesnapshot.js`、`accept.js`、任务池与循环接口。
- [harness-supervisor](https://github.com/Chenpi-Sakura/harness-supervisor/tree/b67ab392e5e8a08f46d4d727a2aaa2708772d5e7)：重点阅读生命周期、事件、请求幂等、通知、结构化结果和维护接口。

本项目按 Python 3.9 / 标准库约束持续融合这些能力。总体目标与逐项验收状态见[融合验收账本](integration-plan.md)，尚未全部完成。来源和 MIT 许可见 [NOTICE](../NOTICE.md)。

| 来源能力 | 集成情况 | 本项目入口与边界 |
|---|---|---|
| 测试改弱审计 | 已集成并扩展 | `--protect-tests`：用例删除、断言减少、skip/only/todo、注释断言、测试配置过滤；启发式告警，允许单次明确认可 |
| 机器验收、产物检查 | 已有并增强 | `--verify` / `--expect`；SHA-256 凭据与 `verify --check` |
| 开工前后测试比较 | 已集成 | `--baseline` 在 worker 启动前运行同一 gate；识别 pytest / unittest / Go / TAP 的部分失败身份 |
| 既有失败与新增失败分开 | 已集成 | 默认任何非零 gate 仍失败；只有显式 `--allow-preexisting` 才认可已识别的既有失败，保留真实退出码；未知格式、超时、命令改变不放行 |
| 测试命令范围约束 | 部分采用 | `--strict-tests` 拒绝 shell 组合和常见缩小范围参数；不推测不同 runner 的路径覆盖率 |
| Git / 普通目录文件快照 | 已集成 | `--snapshot` 保存开工时的实际文件，包括未提交内容；Git 遵循 ignore，无 Git 也可运行；默认上限 100 MB / 10000 文件 |
| 隔离工作区与可控集成 | 已集成 | `--isolate copy/git` 带入实际脏文件，detached worktree 不改变原目录暂存区；`apply` 暂存校验并备份，`unapply` 撤销及显式恢复中断，拒绝覆盖后续编辑 |
| 文件变更与范围审计 | 已集成 | `diff` 显示新增、修改、删除；`--scope` 的范围外变化阻止通过，忽略文件与依赖缓存不在审计范围 |
| 回滚 | 已集成显式恢复 | `restore` 默认预览，`--apply` 先备份；只恢复记录交付时发生变化的文件，拒绝覆盖之后的编辑，不自动 reset Git |
| 同工作目录单任务执行 | 已集成为可选机制 | 所有相关任务加 `--exclusive`；相同 SW_HOME 与 cwd 的 worker、开工基线、自动 gate 串行；不协调外部编辑器和其他 SW_HOME |
| 人工最后确认 | 已集成显式收尾记录 | `confirm --note` 先检查验收、审查与文件指纹；不增加必经状态，也不把命令调用者身份当作人工认证 |
| 事件重启恢复、完整行提交 | 已集成 | `agent.offset`、消费者锁、失败重试、轮次守卫；首次启动跳过历史 |
| 有界增量生命周期查询与历史压缩 | 已集成 | `events --cursor --limit` 与 `/events.json`；逻辑字节游标独立于消费者并跨分段 gzip 压缩稳定，写前日志恢复、校验与受保护清理见[指南](history.md)；已删除范围明确 expired |
| 进度与诊断日志长期保留 | 核心已集成 | 协作日志 1 MiB 尾部轮转，分段校验后提交 / 清空；`logs read/compact --bg` 保留逻辑游标，进度与 status 有界读取，不再截断旧样本。已结束 worker / 质量日志支持手动压缩并保留原始校验凭据，见[指南](history.md) |
| 请求幂等与结果不确定性 | 已集成 | `run` / `dispatch` / `continue --request-id`，先持久化准入再执行；冲突拒绝，不确定时 exit 3，保留原 job，不盲目重启 |
| 持久化通知、稳定 ID、确认与保留 | 已集成并扩展 | SQLite 事务索引、快照分页、逐 ID / 按页确认、旧 JSONL 迁移、已读压缩、去重 ID 保留、一致性备份与待投递重试；不重跑已完成工作，不增加外部消息发送，见[指南](notifications.md) |
| pin / archive / retire / prune | 已集成 | `admin` 可逆管理；清理保护运行、验收、执行器、固定及未读通知任务；原生会话文件保留 |
| 会话归属 | 已修正 | overview 的任务与通知按 owner 精确筛选；不把后缀相似的 ID 当作同一会话；本地 HTTP 仍无认证 |
| 分页任务工作台与执行证据 | 核心展示已集成并经真实宿主验证 | 会话 / 全局切换、整个范围的计数、数字轮次日志、原生退出与报告分离、gate / review 和当前任务池阻断、事件翻页；未知费用不填 0，错误保留过期提示，历史轮次只读。组件 / HTTP / React 夹具及真实 DSH Web 插槽、认证桥接与实际 DSF worker 通过；[指南](workbench.md) |
| 面板显式任务操作 | 已集成 | 当前轮次取消 / 文本续跑 / 后台复验 / DSH 审查 / 按展示 ID 确认通知；认证 Host 操作 RPC、锁内状态凭据、持久化请求与不重复执行；不增加 ACP 或实时 steer |
| 任务度量 | 已集成基础统计 | `metrics` 给出验收覆盖率、通过率、首轮通过任务数和耗时样本；不采集费用，缺失 Token 保持 null |
| 原生会话续跑 | 已有 | 继续沿用各 CLI 支持的 session/thread；不伪造进程接管或 ACP 支持 |
| 取消、超时、PID 身份检查 | 已集成并扩展 | worker 和 gate 的独立进程组；TERM 后 KILL；旧任务兼容 PID 终止；Windows 尚未实测 |
| Host 资产与服务归属 | 核心已集成并经真实宿主验证 | 内容校验、原子安装、不可变快照；真实子进程 / 生命周期管道、借用与共享补位；agent / patrol 单所有者与显式升级。真实 DSH Web 冷停用 / 启用及 Host 关闭时 worker 继续已验证，同轮结果 / 通知保留；见[指南](host-lifecycle.md) |
| 优先级任务池与依赖 DAG | 核心已集成 | `queue add/import/start/stop/retry/export`：P0–P3、同级 FIFO、容量准入、失败依赖阻断、审查/确认/集成门；JSON 事实来源与只读 Markdown，批次日志和不确定性恢复见[指南](queue.md) |
| 每轮结构化结果与外部长作业 | 核心已集成 | `result get/submit` 与 `jobs attach/status`；报告不可覆盖真实进程证据，按轮保留 gate / 审查；有界本地读取、PID 身份与未知 / stale / 产物检查；必需关联阻断完成门且不自动重派，见[指南](results.md) |
| 完成操作日志与孤儿恢复 | 核心已集成 | 各次原始 gate / review 独立保存；先记身份再 exec，保护存活后代，`recover` 只补交当前完整凭据；未知结果占位、显式只复验不重跑 worker，巡检告警去重。见[恢复指南](quality-recovery.md)，通用日志轮转与长期负载联合审计继续实施 |
| worker 退出事实与监督中断恢复 | 核心已集成 | 独立观察进程保留真实原生命令退出、原始流校验与超时；恢复结果 / session 和有效 gate，不启动替代 worker。观察器也丢失则保持 unknown，取消核验原进程组，原生 ali DSF 中断后同会话续跑已验证；[恢复指南](quality-recovery.md) |

以下能力仍在总体融合目标内继续研究和实施，当前不能称为已经吸收了两个项目的全部功能。

| 能力 | 当前决定与原因 |
|---|---|
| P0 抢占运行任务、可编辑 Markdown 任务池 | 已提供 P0 下一次优先准入和 Markdown 只读视图；中断活跃工作、编辑冲突与恢复语义仍需评估和验证 |
| 自动合并与提交归属规则 | 已增加可选 worktree 和文件级显式集成；自动 Git merge、提交归属策略和任务依赖集成仍需继续验证 |
| MCP / IPC daemon、操作 RPC / ACP、运行中 steer、权限问答 | 已有 DSH Connection 认证只读 RPC，实际 Web 宿主验证通过；五类面板操作 RPC 已集成；通用 worker 协议、ACP、实时 steer 与权限问答仍需运行时适配，不能用只读查询冒充这些能力 |
| 外部 thread 唤醒与跨宿主通知路由 | 沿用 DSH 后台 job 与本地 inbox；不引入未经实测的主会话唤醒路径 |
| 远程长作业运行时适配、Token 来源度量 | 本地实验关联和结构化结果已实现；远程 location 明确未知，不拿远端 PID 查本机，不伪造费用或 Token 来源 |
| 段内稀疏索引、原始执行流维护与其他传输 | 已有分段范围索引、诊断日志压缩、通知索引、分页工作台及真实 Web 宿主验证；段内索引、其他日志类型维护与其他传输环境继续实施 |

验证分两层：离线套件使用真实 CLI、临时目录和本地模拟 dsh，覆盖失败、恢复和并发；真实 DSH 文件任务单独记录结果。

2026-12-01 首次使用 OpenCode Go 的任务遇到月额度 429，正确记录为 error / gate fail。随后按用户指定，改用 **ali token plan 的 DSF**：`--provider qwen --model deepseek-v4.1-flash --effort high`（底层 provider 为 `qwen-token-plan-cn`）。macOS 上的真实验证通过：

- 首轮创建 `a.txt=ok`，执行开工基线、文件快照和同目录串行；自动 gate 通过，文件指纹复查与收尾确认通过。
- 沿用同一 session 续跑，保留 `a.txt` 并创建 `b.txt=second`；第二轮自动 gate 和指纹复查通过。
- 同一 request ID 重试未产生第三轮；生命周期分页与两轮通知确认通过。
- 快照恢复预览正确列出两个新增文件，实际恢复先创建备份再删除这两个文件，并使旧验收凭据失效。

后续主要验证沿用 ali / qwen 线路。2026-12-02 用户告知 OpenCode Go 已恢复，使用 `--provider opencode` 再次完成真实文件任务与 gate，退出 0、产物正确。以上不代表其他引擎、Windows 或暂缓功能也已获得真实验证。

继续融合后的真实验证：默认配置为 qwen（不传单次 provider），DSF 在 detached worktree 中读取真实开工脏文件并创建交付，原目录保持原样；应用预览、备份写回、原目录 gate 和撤销恢复均通过。规划 / 审查后台调用在同一默认线路通过，模型参数与日志保留。离线另覆盖静默超时、大量 stderr、非零退出伪 PASS、审查中变更、并发集成互斥，以及 unlink 后模拟磁盘失败的显式恢复。

2026-12-02 任务池真实验证：ali DSF 双任务 DAG，第一项在隔离副本创建 A，自动 gate 与只读审查通过；确认前、原目录应用前后继均未启动。确认并 `apply --apply --verify-origin` 后，第二项读取已集成的 A 并生成 A-B；第二项集成后两项 complete。重放批次没有增加轮次，Markdown 导出通过，最后停止调度器。离线覆盖并发 tick、同 cwd 等待者容量、调度器被杀后恢复、部分导入、未知准入不重派、取消 gate / 审查和手工完成动作容量限制。

同日结构化结果真实验证：ali DSF 创建 `a.txt=ok` 并写入 `SW_REPORT_FILE`，报告被自动收录、worker_process 退出 0。独立实验进程仍运行时，shell gate 退出 0 但总 verdict=fail、关联状态 running；实验退出并生成 metrics 后，关联 complete，显式复验、确认和指纹检查通过。离线另覆盖报告自报通过但进程退出 7、并发冲突、旧轮提交、非法报告、缺失 / 过旧 / PID 复用证据、FIFO / 越界路径，以及异常收尾保留真实退出码。

后续真实维护验证：ali DSF 第一项运行中压缩事件，旧查询游标继续有效；完成隔离交付后，在原目录新增文件使集成凭据过期，后继未启动。原目录 gate 复验后第二项才开工并完成。再次压缩不改变逻辑 EOF 和消费者位置，agent 再次消费为 0。离线覆盖锁后依赖复查、旧审查失效、压缩切换两侧中断恢复、并发追加 / 压缩、损坏段与截断不回放、清理预览一致性及未读通知保护。

通知真实验证：OpenCode Go 文件任务通过，通知只产生一条；确认、重复补发、正文压缩、一致性备份、清理任务后的正文移除，以及旧未读副本重放 / 归档均通过，旧 ID 未重新变成未读。另用 ali DSF 配合损坏的旧通知源：worker 保持 verified / ok，队列 awaiting_notice，连续准入检查没有第二次业务执行；修复后 flush 投递原 ID，确认后重放仍为未读 0。离线覆盖事务进程被杀、迁移回滚、并发确认、跨 owner 游标拒绝、压缩后读取和提交后清理前中断。
