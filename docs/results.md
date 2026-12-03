# 结构化结果与外部长作业

[English](results.en.md) · [命令参考](COMMANDS.md)

`result.md` 保留 worker 的自然语言答复；结构化报告独立保存实验输入、配置、阈值、检查项、异常和产物路径。报告中的 passed 是报告者的判断，机器进程退出、gate 和审查结论分别保存。

## 每轮结果

```bash
sw result get JOB                     # 当前轮
sw result get JOB --round 1           # 历史轮
sw result submit JOB --round 1 --file report.json
```

报告格式如下。只有 v 和 summary 必填；不接受额外字段。

```json
{
  "v": 1,
  "summary": "导出完成，一项检查失败",
  "inputs": {"dataset": "sample", "frames": 120},
  "config": {"mode": "fast", "cache": true},
  "thresholds": [{"name": "score", "requested": "0.9", "adopted": "0.8", "met": false}],
  "items": [{"name": "export", "status": "passed", "artifact": "output.json"}],
  "anomalies": ["score 未达到要求，不能据此宣布验收通过"],
  "artifacts": [{"name": "output", "path": "output.json", "note": "完整数据"}]
}
```

报告上限 8192 字节、summary 2000 字符；inputs / config 各最多 64 个标量字段，thresholds 20 项、items 50 项、anomalies 20 项、artifacts 30 项。检查项 status 为 passed / failed / skipped / unknown。大段明细放产物文件，产物路径仅作引用，不因报告列出路径就读取该文件或证明它通过验收。数值必须有限，拒绝重复 JSON 字段。

每个轮次只能提交一份报告。内容相同（忽略键顺序）时幂等返回，内容不同时报冲突。旧轮次不能新建或修改报告，已提交的旧报告可重复读取 / 幂等重放。报告提交不修改 job 状态、退出码或验收结论。

Worker 子进程获得 `SW_JOB_ID`、`SW_ROUND`、`SW_HOME` 和 `SW_REPORT_FILE`。可选把上述 JSON 写到 `SW_REPORT_FILE`，supervisor 在进程退出后校验并收录；也可运行显式 submit。无报告兼容原有流程。格式错误保存为本轮 `report-error.json`，不把模型运行成功改成失败，也不能据此通过机器验收。协议是协作约定，本地 worker 与状态文件不是彼此隔离的安全边界。

`result get` 将报告和事实分别返回：

- `report`：原始报告及来源 worker_file / cli、提交时间、摘要哈希。
- `execution`：supervisor 的进程启动标识、真实 exit、引擎、cwd、超时与运行结果。进程还在运行时 exit 为 null；未记录退出事实时不能推断成功。旧记录标为 legacy_round 或 missing。

- `verification` / `review`：本轮最近一次 gate / 审查凭据；历史轮保留自己的副本。
- `quality`：本轮独立执行目录；当前轮还包含待恢复意图与未知结果。每次原始日志和结论保留在 `r<N>/quality/`，重复验收不会覆盖；中断用 `sw recover JOB` 诊断，见[恢复指南](quality-recovery.md)。
- `jobs`：本轮关联长作业的当前只读观察。`status` 只附当前报告的紧凑摘要，完整内容按轮读取。

新 worker 从启动时有独立退出观察器；外层监督进程退出后，`result get` 仍可读取其已验证的原生退出记录。`observed_by=worker_exit_witness` 标明来源，`engine_pid` 与进程组所有者 PID 分开，包装层退出不是原生退出。启动失败的 `native_started=false` / exit=null 与真实执行失败分开保存。

## 关联外部长作业

训练、批处理或导出可能在 worker 结束后继续运行。建立关联后，supervisor 读取执行侧证据文件，既不接管也不重启外部进程。保存 `link.json`：

```json
{
  "id": "training-42",
  "location": "local",
  "evidence_path": "training-status.json",
  "stage": "train",
  "expected_artifacts": ["metrics"],
  "required": true
}
```

```bash
sw jobs attach JOB --round 1 --file link.json
sw jobs status JOB
sw jobs status JOB --round 1
```

可选 pid 必须是正整数。关联时记录本机 PID 的启动标识，后续检查身份；PID 消失或被复用不能证明任务失败或成功。同轮同 ID 相同契约重放幂等，不同契约冲突；每轮最多 10 个关联，旧轮不能新增。路径相对关联时的实际 worker cwd 解析；隔离工作区必须完成 setup 后才能关联，避免错误绑定到原目录。

执行侧应原子更新证据文件，并在运行期间更新带时区的时间戳。例如，退出后：

```json
{
  "v": 1,
  "id": "training-42",
  "state": "exited",
  "updated_at": "2026-12-02T08:00:00+08:00",
  "exit": 0,
  "stage": "export",
  "artifacts": [{"name": "metrics", "path": "metrics.json"}]
}
```

state 为 running / exited / failed；running 不得填写 exit。终态缺少 exit 仍未知，exited 且非零 exit 或 failed 表示失败。running 超过 30 分钟没更新显示 stale，不代表进程已停。缺少文件、ID 错误、无时区 / 过度未来时间、格式错误、运行证据与 PID 身份不符、终态与已记录活进程冲突，均显示 unknown。退出 0 但预期产物未列出或实际文件不存在时显示 incomplete。

证据只读本机 cwd 内的普通文件。`SW_EVIDENCE_ROOTS` 可显式增加绝对根目录（以系统 PATH 分隔符连接）；根目录外和越界符号链接拒绝读取。单文件上限 256 KiB，每次证据读取放入独立辅助进程并限制为 1 秒；单轮最多 10 项，整体观察可能需要约 10 秒。FIFO、目录和过大文件不读取。产物只检查是否为允许根目录内实际文件，不执行代码或推断内容有效性。local / localhost / 本机 hostname 才执行本地读取；远程 location 显示 unknown，不用远端 PID 查询本机进程。

观察返回的 exit 来自证据文件，`source` 明确为 linked_evidence_file，不能冒充 supervisor 观察到的 worker_process 退出事实；提供证据的本地执行器仍须可信。证明业务正确还要运行 gate。

## 验收、重试和保留

关联默认 required=true。所需关联未 complete 时：gate 的真实退出码照常保留，但总验收不通过；队列显示 awaiting_jobs，保留容量，阻止后继、确认和隔离交付集成。关联完成后，显式 `sw verify JOB` 重新验收，再确认或集成。可用 required=false 表达只供查看的关联，它不会成为完成门。

有必需关联的任务不自动 pipeline 续跑、额度 fallback 或队列重试，避免重复启动外部作业。明确重试前仍检查运行与不确定证据；已知运行的作业不能通过 `--ack-uncertain` 绕过，未知状态须先检查现场再明确认可。取消 worker 不终止关联的外部进程。prune 保留任一尚未确认 complete / failed 的关联记录，即使该关联只供查看。观察和重试都不会根据等待超时重新派活。

事件压缩、长时间历史维护和面板专用展示继续见[融合验收账本](integration-plan.md)。
