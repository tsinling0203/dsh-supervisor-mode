# Changelog

## Unreleased — 2026-12-10

- 监督模式 persona 增补「心跳必须自己挂上」：任务预计 >15 分钟时必须在同一回合 `schedule_create(target=this_session)` 定时投 `sw brief <job>`，任务收尾后删除；并写明 `sw` 只写 `notices/` 收件箱、**不能唤醒会话**，健康推进期间 `sw inbox` 恒为空（patrol 仅在停滞 / 进程退出时写 notice）。原因：persona 原文只有「怎么读进度」（`sw brief` / `sw inbox`），没有「多久读一次」，长任务派发后会话静默，只能等用户发问；该兜底此前只写在 `skills/supervisor-worker/SKILL.md`，未加载该 skill 时规则丢失。

## Unreleased — 2026-12-09

- `sw continue` 新增 `--follow` / `--timeout`：默认行为不变（spawn 后立即返回，供面板与 hooks 调用），显式加 `--follow` 时阻塞到本轮 settle / verify 再返回。原因：`continue` 的调用方多为主会话的后台 bash job，进程立即退出后主会话收不到完成通知，通知只落在 `sw inbox` 里静默堆积；`--follow` 让后台 job 保持存活，恢复执行侧与监督会话之间的完成唤醒链路。queued 输出同时新增 `wake` 与 `hint` 提示。
- 新增离线回归 `test_cli_continue_follow_blocks_until_settle`，断言 `--follow` 返回时任务已 `verified` 且轮次为 2。

## Unreleased — 2026-12-03

- 修复 `continue` 轮监督进程组消失后任务永久卡在 `running`：`patrol` / `recover --apply` 在 `patrol.stall` 租约后，仅对 `kind=continue`、不处于 queue `pending` / `held`、当前轮无真实退出且 `pid` / `watcher_pid` / `launcher_pid`、`meta.pgid` 与轮次内 `process.json` / `engine.json` 的进程身份及进程组全部缺失或已退出的孤儿轮次确定性落定 `settled` / `unknown`，轮次 `exit` 保持 `null` 并记录明确 `error`、registry settle 与通知；锁内复核保证重复 / 并发恢复只发布一次，`orphan_active`、PID 复用、存活身份或进程组、已有真实退出及进行中的 gate / 审查均不改判，落定后可正常 `prune`。

- Workers 当前轮次支持取消、文本续跑、后台复验 / 审查及按展示 ID 确认通知；独立认证操作 RPC 复用不可变 CLI 与现有调度 / 验收门，状态凭据在修改锁内复核。请求先持久化，同 ID 不重复执行；历史只读、未知结果不自动重试。

- 支持手动压缩已确认结束的 worker / gate / review 原始流；核验监督进程、原生进程组及写句柄，未知或活跃时拒绝。分段读取保留 SHA-256、修改时间、真实退出与历史轮次，日志追踪按有界字节增量读取，拒绝覆盖旧执行输出。

- 修复客户端工厂 ID 与包名不一致导致真实 DSH Web 无法启动；严格校验模块注册名。工作台改经 DSH Connection 认证 RPC → 当前 Host → 身份核验后的本地服务读取，支持 Host 自定义端口，避免误读浏览器机器的另一套状态。
- 桥接只接受三类只读资源与参数白名单，限制请求 / 响应字节并传递取消；错误 / 错误服务身份不冒充空数据。真实 DSH Web 完成插槽、非默认端口、未认证拒绝及冷停用 / 重新启用验证；实际 ali DSF worker 跨 Host 关闭后仍首轮交付，原通知 / 轮次不重复。

- Workers 工作台增加会话 / 全局切换、稳定排序任务分页、全范围计数、历史轮次证据与事件分页；原生退出和自报结果分开展示，缺失用量保持 unknown。请求互斥、超时取消、过期数据提示与窄屏布局通过真实 React 浏览器验证。
- 修复阶段 React 元素被拼成 `[object Object]`、超过 30 项不可查看、按字符串误选第 2 / 10 轮日志的问题；日志尾部读取有界，新增只读 job 详情 HTTP 接口与中英文指南。

- 进度 / 诊断日志改为锁内分段 gzip 轮转，移除进度历史的破坏性截断；新增 `sw logs status/read/compact`、稳定逻辑字节游标、有界尾部读取与后台维护。写前日志在分段校验通过后才清空原始尾部，保留全部诊断历史，不轮转活跃执行流。

- worker 增加独立退出观察器、原始事件校验和双层启动身份；监督进程消失后仍保留原生退出事实与超时，启动错误不冒充原生退出码。
- `recover` / 巡检按实际退出恢复结果与原会话、补交有效 gate，缺失时只需显式复验；观察器也丢失则保留 unknown，取消仍可停止已核实孤儿进程组。真实 ali DSF 中断恢复和同 session 续跑通过。

- 各次 baseline / gate / 原目录复验 / 审查使用独立日志目录，保存启动意图、原始输出、真实退出与具体凭据；重复执行不再覆盖旧记录。
- 新增 `sw recover`：核验监督进程、子进程组、当前轮次与文件凭据，只补交完整结论；缺失结论明确 unknown，保护容量与清理，不自动重跑业务。先记录身份再 exec，防止迟到启动器执行已放弃命令。
- 巡检覆盖验收 / 审查阶段并产生去重的中断告警，安全补交完成通知；`result get` 增加具体操作与待恢复信息，补齐中英文恢复指南和协议。

- agent / patrol 增加实例与版本记录、生命周期互斥和只读存活身份响应；并发启动单所有者，停止核对 PID 启动标识与响应，旧版本显式 restart，保留消费游标和重启参数。
- 保活错误持久化，dispatch 后巡检失败仍返回原 job；配置互斥与原子修改拒绝覆盖损坏内容，status 有界读取日志，巡检空闲退出改按实际单调时间的一小时计算。

- Host 按内容校验并原子安装资产，从不可变快照启动真实服务子进程；健康响应核实状态根 / 代码版本，借用与归属清理分开，Host 崩溃由生命周期管道回收服务，共享 Host 可补位。
- CLI 服务提供就绪检查、实例与 PID 启动身份核验；健康读取不触发保活。统一 SW_HOME / DSH_HOME 选择，手动安装也原子更新；停用保留 worker 与历史，增加 Host / 服务离线联调和中英文说明。

- 通知改为标准库 SQLite 事务索引，支持快照分页、逐 ID / 按页确认、旧 JSONL 原子迁移、已读正文压缩、永久去重 ID 与一致性备份；不会因旧副本重放撤销确认。
- 完成通知增加持久化待投递记录，通道失败不再把已完成 worker 改判失败或自动重跑；agent / 队列与 notices flush 只重试投递，清理保护待投递任务。

- 队列在准入和取得目录锁后复核依赖文件、审查、确认与原目录集成凭据；过期阻断，开工前变化记录 held / not_started，不消耗尝试预算。
- 增加游标稳定的事件分段 gzip 压缩、写前日志恢复、完整性检查和后台维护；显式前缀清理保护消费者、现存任务与未确认通知。
- 损坏事件完整隔离后再提交消费位置，截断不自动回放；任务清理新增 keep，损坏通知与存活执行阻止删除。

- 每轮结构化报告、实际进程执行凭据与 gate / 审查副本；报告 schema 有界校验、幂等冲突与旧轮守卫，自报成功不能覆盖真实退出码。
- 外部长作业关联、PID 身份与有界本地证据读取；缺失 / stale / 退出码未知 / 产物缺失阻断完成门并保留队列容量，不因观察超时重派；真实 DSH 报告与独立实验链通过。

- 增加持久化 JSON 任务池和 Markdown 视图：P0–P3 / 同级 FIFO、依赖 DAG、全局容量、同 cwd 串行、后台停止 / 恢复、明确重试预算与反馈契约。
- 批次写前日志、重放去重、部分导入显式恢复和不确定准入保留；审查 / 确认 / 原目录集成门阻断后继，pipeline 不绕过容量。
- gate / 审查保留实际进程证据，取消覆盖验收阶段；修正 macOS 进程组回收期间探测 EPERM 的竞态。真实 ali DSF 依赖交付链与恢复后的 OpenCode Go 文件任务通过。

- 增加隔离副本 / detached Git worktree、真实脏文件带入、交付暂存校验、原目录冲突保护、备份集成和可恢复撤销；均默认预览，真实 DSH 链路通过。
- 统一执行 / 规划 / 审查的配置选择；默认 provider 不再被自动选档覆盖，后台转发模型 / 档位 / 线路 / patch。
- 规划 / 审查改用文件输出与独立进程组，静默超时与大量 stderr 不再吊死；非零退出或审查中工作区变化不能被 PASS 文本覆盖。
- 使用 ali token plan / qwen 的 DSF 完成真实 DSH 文件任务验证：自动 gate、指纹、确认、同 session 续跑、请求去重、事件、通知确认与快照恢复均通过。
- 补齐固定上游版本的能力对照，中英文列明已集成与暂缓项。
- 新增开工 gate 基线比较、显式既有失败认可、实际文件快照、范围审计、diff、备份后恢复和显式收尾确认。
- 可选同 cwd 串行与持久化请求去重；不确定的请求重试返回原 job 和 exit 3，不重新执行。
- 通知稳定 ID、去重、按 ID 确认与并发保护；新增增量事件 CLI / HTTP 和基础任务度量。
- 新增 pin / archive / retire；清理保护活跃、验收中、执行器存活、固定及未读通知任务；修正 owner 筛选。
- 测试审计增加配置筛选与注释断言检测；gate 输出落盘、有界摘要，超时清理进程组。
- 按工程约定统一 plan / review / pipeline 的默认引擎为 dsh；保留显式其他引擎选择。
- 参考 dsh-task-suite 的验收审计思路，新增可选 `--protect-tests` 测试结构基线与 `--allow-test-changes` 单次人工认可记录。
- 验收凭据增加工作目录 / 产物 SHA-256 指纹；`sw verify --check` 检查凭据是否仍对应当前文件，不执行 gate。
- 参考 harness-supervisor 的事件与进程生命周期处理，事件游标重启恢复、完整行提交、异常重试、消费者互斥和轮次守卫。
- worker 独立进程组、PID 启动标识、TERM / KILL 超时清理；保留取消终态，防止重复续跑和旧验收 / 审查结论被沿用。
- 自动 gate 完成后再发布 settle；新增离线 CLI / 进程回归测试并接入 smoke。

## 1.0.7 — 2026-11-30

- README（中/英）新增「与同类项目的区别」：对比 awesome-dsh-plugin 里最接近的 6 个项目，
  说明本项目是"独立进程 + 可复跑 gate"，而多数同类是"同进程 subagent 换角色"

## 1.0.6 — 2026-11-30

- 修复 CI：`scripts/smoke.sh` 在无 DSH / 无凭据 / 无 node 的环境里也能通过
  （doctor 允许 exit 1，node 缺失时跳过 JS 检查）——此前导致 v1.0.5 的 release workflow 中断

## 1.0.5 — 2026-11-30

- `sw review` / `sw plan` 的 `--agent` 补上 `agy`；架构图与所有文档的引擎列表同步 agy
- 新增 `scripts/smoke.sh`：不依赖 LLM 的自检（语法 / Python 3.9 / 选档逻辑 / config / dashboard / 敏感信息），CI 里跑
- README 与安装文档补平台声明：macOS / Linux 已验证，Windows 未验证

## 1.0.4 — 2026-11-30

- 新增 **agy（Antigravity CLI）** 引擎：`sw run --agent agy`，事件流解析（init/step_update/result）、会话续跑、
  `--new-project` 锁定 cwd（否则会写进上一个项目，已实测修正）
- 文档修正 **opencode** 的说明：为什么必须 `--standalone`（否则工具落在后台 server 的目录里）、
  6s 是什么任务的实测值
- FAQ（中英）补充"为什么 opencode / agy 要加特殊参数"
- `sw models` 增加 agy 行

## 1.0.3 — 2026-11-30

- **全部文档中英双语**：`docs/{architecture,INSTALLATION,COMMANDS,FAQ}.en.md`
- README（中/英）把架构图作为满宽 SVG + mermaid 流程图直接嵌在首页
- 各文档顶部加 `中文 · English` 切换

## 1.0.2 — 2026-11-30

- **README.md 改为中文主版**，英文移至 `README.en.md`（GitHub 首页直接是中文）
- 新增**架构图** `docs/shots/architecture.svg`（分层泳道图），README 与 `docs/architecture.md` 引用
- `docs/architecture.md` 增加 **mermaid** 全景图与一次任务的时序图（GitHub 原生渲染）
- Workers 面板截图独立成节，说明每个字段含义

## 1.0.1 — 2026-11-30

- **默认 worker 模型改为 `deepseek-v4.1-flash`**（opencode-go 线路），不再默认 `deepseek-chat`
- `sw run --model <id>` 对 dsh 引擎生效：自动生成 `jobs/<job>/overlay.yml`，无需手写 overlay
- `sw run --effort <level>` 对 dsh 引擎生效（opencode-go/qwen 自动校正为 `high`）
- `sw models` 线路修正为官方现行模型名：`deepseek` → `deepseek-flash`，新增 `pro` → `deepseek-v4-pro`

## 1.0.0 — 2026-11-30

首个可发布版本。

- 监督模式 agent preset（`preset-supervisor`）：主会话只派发/监督/验收
- `sw` CLI：run / dispatch / verify / continue / review / plan / brief / ps / progress /
  models / config / dashboard / patrol / agent / serve / reap / cancel
- 多引擎：dsh（lean / fast 自动选档）、codex、opencode、claude
- 额度：deepseek / qwen / opencode / codex（`sw models` 查看）
- gate 验收 + codex 只读审查（`VERDICT: PASS/FAIL`）
- 事件消费者 `sw agent`（settle→review→continue、额度耗尽自动换 qwen）
- 定时对账 `sw patrol`（reap / stall 告警 / 空闲自退）
- Workers 面板（`conversation.session.header.utilities`）+ `/overview.json`
- 自愈：`sw serve` 保活 `patrol` / `agent`
