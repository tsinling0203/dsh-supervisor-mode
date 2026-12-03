# 当前架构（supervisor / worker 模式）

**中文** · [English](architecture.en.md)

最后更新：2026-12-03 · 由 `sw` CLI + Host / Client 插件与监督模式预设组成

## 1. 全景

![架构图](shots/architecture.svg)

### 反馈回路

- 事件反馈沿 worker → sw 执行器 → registry → `sw agent` 流动，完成与审查结果写入通知。由 DSH 后台 job 托管的 `sw run` 完成后，DSH 会通知主会话。
- 错误反馈包括执行失败、超时、gate 失败与可选审查 FAIL。`sw agent` 按 pipeline 配置和轮次上限调用 `sw continue`，将修正要求送回 worker，执行后再次验收。
- 定时查看由 `sw patrol` 默认每 120 秒检查任务进度、事件更新时间与进程是否存活。退出有事实时对账恢复，证据不足写检查告警；不把失联猜成 stalled，也不重复派发。
- 主会话通过 `sw inbox` 读取通知，使用 `sw brief` / `sw status` 查看当前状态。detached 任务配合后台 `sw wait` 等待终态，由该 DSH 后台 job 发出完成通知。
- 面板通过 DSH Connection 认证 RPC → 当前 Host → 该 Host 的 `sw serve` 读取记录，展开时每 3 秒刷新，收起时每 8 秒刷新；不访问浏览器自己的回环地址。默认服务请求仍会触发 `patrol` / `agent` 保活。

事件反馈与错误处置由同一个 `sw agent` 进程处理。自动审查默认关闭，停滞自动续跑默认关闭，具体处理受 `pipeline` 配置约束。

队列任务由 `sw queue start` 的后台调度器读取同一份 job 记录：优先级 / 依赖 → 容量准入 → worker → gate / 可选审查 → 可选确认 / 集成 → 后继。失败按明确的尝试预算回到准入；不确定执行保留位置并等待检查，pipeline 不另派替代任务。停止调度不停止已有 worker。详见[任务池指南](queue.md)。

### 一次任务的路径

```mermaid
sequenceDiagram
  participant U as 用户
  participant S as 主会话 (Supervisor)
  participant C as sw CLI
  participant W as Worker 进程
  participant G as gate / review

  U->>S: 需求
  S->>S: 判断要不要派（≤3 次工具调用、≤2 分钟 → 自己做）
  S->>C: sw run "任务书" --cwd R --verify "pytest -q"（后台 job）
  C->>W: spawn（dsh 自动选档：lean / fast）
  S-->>U: 「已派 w-…，预计 N 分钟」并结束本轮
  W-->>C: events.jsonl / mirror.log（[think]/[tool]/[result]/[say]）
  W->>C: settled + result.md
  C->>G: sw verify（复跑 gate）→ verdict.json
  G-->>C: pass / fail
  alt verdict = fail
    C->>W: sw continue（同一 session/thread）→ 回到 gate
  else pass
    C-->>S: DSH 后台 job 完成通知
    S->>U: job / outcome / verdict / 产物路径
  end
```

## 2. 组件职责

| 组件 | 位置 | 职责 | 触发 |
|---|---|---|---|
| Supervisor（主会话） | dsh preset | 对话、派发、监督、验收、汇报；不写业务代码 | 用户消息 |
| `sw run` | CLI | 前台跑 worker（放进 dsh 后台 job → 面板可见 + 完成自动通知） | 主会话 bash 工具 |
| `sw dispatch` | CLI | detached 跑 worker（会话关掉也活着），须配 `sw wait` 唤醒器 | 需要脱离会话时 |
| `sw queue` | CLI / 后台调度器 | 持久化任务契约、优先级、依赖与容量；完成门放行后继 | start / tick |
| `sw result` / `sw jobs` | CLI / 执行器 | 每轮结构化报告与真实进程事实分开保存；只读观察关联长作业，未完成阻断门 | 提交 / 查询 / 验收 |
| Worker | 子进程 | 真正干活：`dsh headless` / `codex exec` / `opencode run` / `claude -p` | sw spawn |
| `sw verify` | CLI | 复跑 gate（命令 + 产物 glob）→ `verdict.json` | settle 后 / 手动 |
| `sw review --bg` | CLI | 默认 dsh 只读审查 → `review.md` + `VERDICT: PASS/FAIL` | 关键改动 |
| `sw plan --bg` | CLI | 默认 dsh 只读规划 → `plans/<ts>-plan.md` | 动工前 |
| `sw continue` | CLI | 用 worker 自己的 session/thread 续跑（修复而非重做） | gate/review fail |
| `sw agent` | 常驻 | 事件消费者：幂等处理 settle/review/stalled | registry 增量 |
| `sw patrol` | 常驻 | 对账已观察退出；失联检查告警、10 分钟无事件告警、空闲 1h 自退 | 每 120s |
| `sw serve` | 常驻 | 面板数据源 + HTML 看板 + **保活 patrol/agent** | 面板轮询 |

## 3. 一次任务的路径

1. 用户说需求 → Supervisor 判断「要不要派」：
   - ≤3 次工具调用、≤2 分钟、无交付物 → 自己做；
   - 否则派发。
2. `sw run "<任务书>" --cwd <项目> --verify "<gate>"`（`run_in_background: true`）
   - 自动选档：改代码→lean，要联网→fast（**都是 dsh**，不自动升级引擎）；
   - 需要更强时显式 `--agent codex|claude|opencode` 或 `--provider qwen|opencode|codex`。
3. Supervisor 回一行「已派 worker w-…，预计 N 分钟」→ **结束本轮**（不阻塞）。
4. Worker 跑完 → dsh 后台 job 完成通知 → Supervisor 被唤醒。
5. `sw verify <job>`（gate）；fail → `sw continue <job> "<差异>"`。
6. 关键改动：`sw review <job> --bg` → 默认 dsh 给 `VERDICT`。
7. 汇报：`job / outcome / verdict / 产物路径`。

## 4. 数据布局

```
~/.dsh/workers/
├── config.json           worker 默认（agent/provider/model/effort/patch）· patrol 间隔 · pipeline 规则
├── registry.jsonl        全局事件流：dispatch start settle verify review continue stalled reaped fallback
├── history/              分段 gzip · layout.json（逻辑字节范围）· rotation.json（中断恢复）· invalid.jsonl
├── queues/               control.json · imports/<batch>.json · scheduler.log · backlog.md（只读）
├── jobs/<job>/
│   ├── meta.json         状态机：state/outcome/session_id/rounds[]/verdict/review/pipeline
│   ├── outbox/           待投递的稳定 ID 通知，不改变 worker 执行事实
│   ├── task.md           任务书原文        verify.txt   gate
│   ├── overlay.yml       按 provider 自动生成的 worker overlay
│   ├── r1/ r2/ …         events.jsonl · mirror.log · result.md · execution.json · report.json · links.json · verdict.json · review.json
│   │   ├── worker-intent.json / process.json / engine.json / observed-exit.json  独立观察身份与真实退出
│   │   └── quality/      各次 baseline / verify / integration / review 意图、原始输出、退出事实与结论
│   ├── verdict.json      gate 证据（cmd/exit/stdout/stderr 尾部/产物命中）
│   └── review.md         审查结论
├── notices/              index.sqlite3 · store.json · legacy/ · backups/（旧 JSONL 自动导入）
├── agent.daemon.json / patrol.daemon.json   实例 / 启动标识 / 代码摘要 / 身份端口与参数
├── serve.json / serve.keepalive.json       HTTP 服务归属 / 独立守护进程保活结果
├── plans/<ts>-plan.md    规划稿
└── patrol.jsonl / agent.log / serve.log / fallback.log
```

## 5. 自愈链

```
面板轮询 /overview.json ──► keepalive（60s 节流）
                              ├─ ensure_patrol → 核实退出才拉起；未知阻断
                              └─ ensure_agent  → 核实退出才拉起；旧版本显式 restart
patrol ──► 已观察退出 → 恢复事实；失联未知 → 保留占位与检查通知
agent  ──► settle →（gate fail）continue 一次
        ──► settle →（review fail）continue 一次
        ──► codex 额度耗尽 → 自动换 qwen 额度重派
```

HTTP 服务与独立守护进程分别持有生命周期锁与实例身份；Host 清理不停止 agent / patrol 或 worker。并发启动、旧版本升级、PID 复用保护和保活失败说明见 [Host 生命周期](host-lifecycle.md)。

守卫（踩过的坑）：agent 首次启动把 offset 定位到 registry 末尾（不回放历史）；只处理 15 分钟内且状态已落地的事件；`sw plan/review` 默认 `--bg`，禁止前台阻塞。

事件压缩后 registry 是活动尾部，agent 和查询 API 都使用跨分段稳定的逻辑字节游标。维护先持久化恢复日志，再切换活动文件；显式清理保护消费者、现存任务与未读通知。依赖准入与实际开工前复核当前文件、审查和集成凭据，过期时阻断。详见[维护指南](history.md)。

诊断 / 进度日志同样以原文件活动尾部、`.parts/` 压缩段和 `.index.json` 组成逻辑流；按日志加锁，分段校验及写前提交后才清空尾部。`logs read` 游标跨压缩稳定，status / progress 只读有界尾部。worker / gate 的原始执行流不参与此轮转，独立保存的执行凭据保持原义。

Workers 工作台通过只读 overview / job / events HTTP 接口读取会话范围、分页任务、按轮执行与验收凭据及生命周期事件。全范围统计不受本页条数影响；详情查询不消费 agent 事件或启动业务操作。日志只为本页读取，任务元数据仍需扫描；[工作台指南](workbench.md)说明边界。

## 6. 引擎 / 额度矩阵

| provider | 引擎 | 模型 | 档位 | 适用 |
|---|---|---|---|---|
| deepseek | dsh | deepseek-chat | – | 机械活，1.7s/步，最便宜 |
| qwen | dsh | deepseek-v4.1-flash | high | qwen token-plan 额度 |
| opencode | dsh | deepseek-v4.1-flash | high | opencode-go 额度 |
| codex | codex | gpt-6.1-sol | high | 规划/审查/疑难；走 `~/.codex/.env` 代理 |

## 7. 历史实测（2026-11-30）

- job 累计 **135**：verified 85 · canceled 28 · settled 22；引擎分布 dsh 121 / codex 11 / opencode 3
- 小任务墙钟：dsh-fast 5s · opencode 6s · codex(gpt-6.1-sol/high) 20–75s
- 真实长任务：40–58 步 / 549–656s；缓存命中率 94.7%–97.4%
- 模式：只有 `监督模式`（bundle 130 行 / 5.4 KB）；默认 worker 一律 dsh，codex/opencode/claude 仅显式指定

当前融合版本的离线与真实 DSH 验证、适用边界见[集成记录](reference-integration.md)，后续验收见[账本](integration-plan.md)。

面板的五类显式操作经认证 Connection → Host → 不可变 `sw _panel`，先记录请求，再后台调用现有 CLI；修改锁内复核 owner 与状态 / 轮次凭据。读取 HTTP 不承担写入，事件 / 错误 / 定时反馈路径保持不变。详见[工作台](workbench.md)。
