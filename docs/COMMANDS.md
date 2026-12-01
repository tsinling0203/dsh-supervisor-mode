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

## 观测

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
| `sw verify <job> --allow-test-changes` | 复跑 gate，并明确认可本次测试审计告警；认可记录写入 `verdict.json` |
| `sw continue <job> "<差异>"` | 用 worker 自己的 session/thread 续跑；settled 后自动重跑 gate |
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
| `sw serve [--port 8766] [--stop]` | 面板数据服务（`/overview.json`、`/dashboard.html`）；顺带保活 patrol/agent |
| `sw patrol start\|stop\|status\|tick` | 定时对账：进程死→reap、10 分钟无事件→告警、空闲 1h 自退 |
| `sw agent start\|stop\|status\|tick` | 事件消费者：settle→review→continue、额度耗尽→换 qwen 重派 |

pipeline 规则（`sw config set pipeline.*`）：

| 键 | 默认 | 含义 |
|---|---|---|
| `autoReview` | `false` | gate 通过后自动跑 codex 审查 |
| `reviewAgent` | `codex` | 审查引擎 |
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
| `sw reap` | 收尾「进程已死但状态还是 running」的 job |
| `sw prune [--days 7] [--dry-run]` | 清理 canceled / 超龄 job |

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
