# 持久化任务池

[English](queue.en.md) · [命令参考](COMMANDS.md) · [融合验收账本](integration-plan.md)

任务池复用现有 job、轮次、gate 和通知，只增加优先级、依赖与准入记录。导入不执行任务；`start` 启动后台调度，`tick` 只做一次准入检查。

```bash
sw queue add "创建 a.txt，内容为 A" --job first --cwd /绝对路径/项目 \
  --verify 'test "$(cat a.txt)" = A' --priority P0
sw queue add "读取 a.txt，创建 b.txt，内容为 B" --job second --cwd /绝对路径/项目 \
  --verify 'test "$(cat b.txt)" = B' --depends-on first
sw queue start --max-active 1
sw queue status
sw queue export --out backlog.md
sw queue stop
```

`stop` 停止新准入并终止已确认身份的调度器，已有 worker 继续运行。`start` 恢复观察原 job，不另派替代任务。`tick` 遵守暂停状态；暂停后先 `start` 才能继续。

## 批量任务契约

保存为 `tasks.json`，相对 cwd / patch 以 JSON 所在目录为基准。

```json
{
  "id": "example-delivery",
  "defaults": {
    "cwd": ".",
    "provider": "qwen",
    "isolate": "copy",
    "baseline": true,
    "timeout": 600
  },
  "tasks": [
    {
      "id": "prepare",
      "task": "创建 a.txt，内容为 A。不要修改其他文件。",
      "verify": "test \"$(cat a.txt)\" = A",
      "priority": "P0",
      "require_review": true,
      "require_confirmation": true
    },
    {
      "id": "consume",
      "task": "读取 a.txt，确认内容为 A，创建 b.txt，内容为 B。",
      "verify": "test \"$(cat b.txt)\" = B",
      "deps": ["prepare"]
    }
  ]
}
```

```bash
sw queue import --file tasks.json
sw queue start
# prepare 到 awaiting_confirmation 后，检查审查、diff 和验收证据：
sw confirm prepare --note "已检查交付"
sw apply prepare                         # 预览
sw apply prepare --apply --verify-origin # 集成并在原目录验收，才放行 consume
sw apply consume --apply --verify-origin
```

每项必须有唯一 job ID、非空 task 和 verify。`id` / `job`、`deps` / `depends_on` 分别是别名，不能同时提供。其他字段对应 run 的下划线参数名，例如 `protect_tests`、`scope`、`share_dependency`；队列额外字段如下。

| 字段 / add 参数 | 默认 | 行为 |
|---|---|---|
| `priority` / `--priority` | P2 | P0 → P3；同级按持久化序号 FIFO；不打断运行中的任务 |
| `depends_on` / `--depends-on` | 空 | 可重复 CLI 参数；全部依赖通过所需门后才能启动 |
| `require_review` / `--require-review` | false | gate 通过后自动只读审查，默认 dsh；失败可进入显式预算内重试 |
| `require_confirmation` / `--require-confirmation` | false | 必须有本轮 `confirm` 记录；命令调用者不等同于人工身份认证 |
| `integration_required` / `--require-integration` | 隔离任务 true | 本轮已应用且原目录 gate 通过；`--delivery-only` 显式关闭此门 |
| `max_attempts` / `--max-attempts` | 1 | 自动尝试总次数 1–10，包含首轮；取消和不确定状态不自动重试 |

默认 dsh，可显式选择 provider / 其他引擎。`--provider opencode` 使用 dsh 的 OpenCode Go 线路，`--agent opencode` 使用 OpenCode CLI。不会因额度失败自动切换引擎。自动重试沿用 job，会附带上一轮 gate / 审查反馈和证据路径。每轮 worker 提示包含实际 cwd、gate、产物与允许变更范围，并将调度和验收留给 supervisor。

## 容量与依赖门

默认容量 1，`start --max-active N` 或 `tick --max-active N` 持久化调整为 1–32。准入锁覆盖计数、写入意图与进程启动；已准入但等待同 cwd 锁、worker、自动 gate / 审查以及退出清理都占容量。不确定执行保留容量，避免重复派活；受管理 job 的手工复验 / 审查也检查容量。所有队列任务强制启用参与者之间的同 cwd 串行。

依赖失败 / 取消会阻断后继，不静默跳过；未知执行状态阻断，不把等待时间当作失败。`awaiting_review`、`awaiting_confirmation`、`awaiting_integration` 分别表示还缺哪个门。隔离任务验收通过不表示代码已进入原目录，因此默认要求显式集成。原目录 gate 失败后，可修复环境，再次 `apply JOB --apply --verify-origin` 只复验，不重复拷贝文件。

这些锁限于相同 SW_HOME 的参与进程，不协调外部编辑器。当前任务池入口为 CLI；Workers 面板的专用任务池视图仍在后续融合范围。

## 重放与中断恢复

验收 / 审查监督进程消失时，先用 `sw recover JOB` 查看本次进程与凭据。完整当前凭据可 `--apply` 补交；确认原操作已结束但结论缺失时，用 `--apply --ack-uncertain` 记录 unknown，再显式 `sw verify JOB` 或 `sw review JOB --bg` 完成同一轮。`queue retry` 会重跑业务，不应用来代替完成步骤恢复。详情见[恢复指南](quality-recovery.md)。

批量导入先检查全部字段、执行配置、未知依赖和 DAG 环，再写 preparing 日志和 job；整个批次 ready 后才允许准入。契约每批 1–100 项、文件不超过 1 MiB，单项任务不超过 64000 字符。

同一批次 ID、相同 JSON 内容和基准目录重放只返回原记录，不增加轮次；owner 和初始默认值保留。更改契约必须使用新批次 / job ID。部分导入返回 uncertain / exit 3，先检查 `$SW_HOME/queues/imports/` 与相应 job，再运行：

```bash
sw queue recover-import example-delivery
sw queue retry JOB --message "修正要求"
# 仅在核实旧进程与副作用后，显式认可不确定状态：
sw queue retry JOB --ack-uncertain
```

恢复部分导入要求配置与导入时一致；不会删除身份不明的 job 目录。已知仍存活的 worker / gate / 审查不能通过 `--ack-uncertain` 绕过。执行器死亡留下的外部长进程仍需检查和处理，不能把此标志当作强制接管。缺少开工快照或已应用的隔离交付不能直接重试；应先处理现场，再建立新任务。

`continue` 用于受管理 job 时只重新排队，遵守容量；pipeline 续跑和额度 fallback 不绕过队列。手工 retry 不受自动尝试预算限制，但也不会立即启动进程。清理保留仍被队列依赖引用的 job，删除引用者后可能需要下一次 prune 才清掉父记录。

JSON 契约和 job 记录是事实来源。`export` 生成只读 Markdown 视图，编辑导出文件不会改变队列。依赖凭据时效与事件分段压缩见[维护指南](history.md)。队列 CLI 状态查询尚无分页；[工作台](workbench.md)已支持任务 / 事件翻页，并在任务详情解释当前队列阻断原因。已结束执行流支持手动压缩；其他日志维护与传输环境仍按验收账本实施。
