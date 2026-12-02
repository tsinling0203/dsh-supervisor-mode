# 通知索引、分页与保留

[English](notifications.en.md) · [维护指南](history.md) · [命令参考](COMMANDS.md)

通知使用 Python 标准库 SQLite 存储在 `$SW_HOME/notices/index.sqlite3`，按 owner、未读状态、序号和 job 建索引。确认不再重写整份 JSONL；相同 owner / ID 的通知只保留一份，确认状态只从未读变成已读。正文与去重 ID 的保留分别管理。

## 读取与确认

```bash
sw inbox --owner SESSION --limit 100 --peek
sw inbox --owner SESSION --limit 100 --ack
sw inbox --owner SESSION --cursor '上一页返回的 cursor' --limit 100 --ack
sw inbox --owner SESSION --ack-id NOTICE_ID
sw inbox --owner SESSION --all --mode followup
```

默认只返回未读通知，每页 100 项，可设置 1–500；正文读取预算约 2 MiB。`count` 是返回页数量，`unread` 是当前 owner 剩余未读数量，`has_more` 表示当前快照还有后续。`--ack` **只确认本次返回页**，不确认尚未返回的通知；`--peek` 禁止确认，指定的 ID 仍会校验。逐 ID 确认不受当前页位置限制，但必须属于精确匹配的 owner。未知 ID 会使整次确认失败，不发生部分确认。

游标绑定数据库身份、owner、mode、是否包括已读以及本次查询的最大序号。翻页期间新增通知留给下一次不带 cursor 的新查询，避免新通知无限延长当前快照。更换 owner / 筛选条件必须开始新查询。分页位置跨正文压缩与清理保持稳定；数据库身份更换或备份缺少该快照时会拒绝旧游标。

返回页描述确认前的记录；`unread` 描述本次确认后的数量。`--all` 包括已读记录。需要消息正文时指定 `--mode followup` 或 `--mode inject`；读取不会向外部应用发消息。

## 旧通知迁移

首次访问自动导入原来的 `notices/*.jsonl`。每个源文件记录指纹和内容哈希，未变文件只检查元数据；变动文件完整校验后，在同一事务内导入。已有稳定 ID、精确 owner 和已读状态保留；缺少 ID 的旧记录生成稳定 legacy ID，缺少 owner 时沿用文件名。文件名清洗发生碰撞时，仍按记录内 owner 区分。

导入不删除或重写源文件。源文件损坏、半行、重复字段、非普通文件、字段不合法或 ID 冲突会回滚本批导入，并阻止把未知内容当成已读；FIFO 不会等待写入者。重新导入旧未读副本不会撤销数据库里的确认，也不会恢复明确删除的正文。初次建库时事务中断可以重试；数据库已登记身份后若缺失、损坏或身份不符，报错，不自动建立空收件箱。

旧 JSONL 不再是新通知的实时存储。不要同时运行仍靠 JSONL 查询 / 确认通知的旧版 CLI；它们看不到数据库里的新记录。使用当前 CLI，并在维护前检查旧进程。

## 检查与备份

```bash
sw notices status
sw notices check
sw notices check --deep --bg
sw notices backup --file /绝对路径/notices-backup.sqlite3
```

status 返回总数、未读数、压缩正文数、去重记录数和正文存储字节。普通 check 检查数据库完整性；deep 还逐条校验正文哈希和压缩内容。backup 使用 SQLite 一致性备份，包含已提交通知和确认状态，完成后检查副本；目标已存在时拒绝覆盖。备份可配合 `--bg` 执行。

数据库使用 WAL / FULL 同步、本机文件锁和私有文件权限。状态目录应使用支持这些机制的本地文件系统；这不是跨机器同步服务。备份只包含备份时刻已入库的状态，不能替代之后的通知 / 确认，也不包含 jobs/outbox 或旧源文件。恢复须在停止相关进程后，使用同一状态根的已核实备份并保留原文件供检查；当前不提供自动覆盖数据库的恢复命令。

## 投递失败与恢复

完成通知先写入 `jobs/JOB/outbox/ID.json`，再按稳定 ID 入库，成功后清掉待投递文件。数据库出错时保留原 worker 退出和验收结论，`status` 的 notice_pending 表示仍需投递；不会把通道错误变成业务失败并自动重跑。队列显示 awaiting_notice，保留容量并阻止后继，直到同一通知入库。

```bash
# 检查并修复通知存储 / 旧源文件后：
sw notices flush
sw inbox --owner SESSION --peek
```

agent 每次 tick 和队列准入前也会有界重试待投递记录；首次 agent 启动仍跳过历史事件。flush 只处理通知，不续跑 worker；未成功的项保留并返回错误，CLI 非零退出。已提交、尚未删除待投递文件时中断，重试也只复用原 ID，不重新变成未读。prune 保护待投递任务。

若更早的收尾存储错误已使任务记录报 error，但实际进程凭据显示本轮成功，队列显示 uncertain，要求检查证据；不会花掉自动预算再执行一次。磁盘写入本身失败仍可能阻止保存待投递意图，这类情况需核对执行凭据和完整状态根。

## 已读正文维护

```bash
# 先备份，再预览：
sw notices backup --file /绝对路径/notices-backup.sqlite3
sw notices compact --days 7 --keep 1000
sw notices compact --days 7 --keep 1000 --apply --bg

# 可选压缩归档已经导入的旧 JSONL 源文件：
sw notices compact --archive-legacy --apply --bg

# 明确删除不再需要的已读正文；去重 ID 仍保留：
sw notices compact --prune-read --days 30 --keep 1000
sw notices compact --prune-read --days 30 --keep 1000 --apply --bg
```

默认预览，`--apply` 才修改正文。每个 owner 保留最新 keep 个已读通知；未读通知永远不进入正文维护。通知时间和确认时间都须超过 days，时间无法解释时保留。正常 compact 用 gzip 压缩旧正文，读取时仍可还原，稳定 ID / 游标 / 确认状态不变。

`--prune-read` 只删除已读且没有现存 job 的正文，保留 ID、owner、序号、结论身份和已读状态，返回记录标记 compacted。再次补发或重新导入旧副本不会重新通知。去重记录不自动过期，因此索引会随历史 ID 数量增长；它比正文小，但不是无限历史的固定大小存储。

`--archive-legacy` 在数据库提交之后，把旧源文件压缩到 `notices/legacy/`，核对源内容未变后才移除原 JSONL。归档不确认通知，也不修改数据库正文。中断可能留下额外归档副本；源文件和数据库中的 ID 使重试不会重复导入。历史备份 / 归档不会随正文清理自动删除。

后台维护返回最终 JSON 和同名 .log 路径。失败也记录 state=error；逻辑变更可能已提交而后续空间回收失败，先检查结果再决定下一步。维护持有通知存储锁，期间其他通知访问可能等待，worker 本身不因此重派。维护不会代替 `sw prune` 删除任务或原生 session。

通用日志维护、孤儿执行恢复和面板入口继续见[融合验收账本](integration-plan.md)。
