# 当前架构（supervisor / worker 模式）

**中文** · [English](architecture.en.md)

最后更新：2026-11-19 · 由 `sw` CLI + 两个 Cordis bundle 组成

## 1. 全景

![架构图](shots/architecture.svg)

```mermaid
flowchart TD
  UI["DSH Web UI<br/>会话 · 模式选择器「监督模式」 · Workers 面板"]
  S["主会话 = Supervisor<br/>对话 / 派发 / 监督 / 验收"]
  V["sw serve :8766<br/>/overview.json · /dashboard.html<br/>保活 patrol/agent"]
  C["sw CLI (bin/sw)<br/>run · dispatch · verify · continue<br/>review · plan · brief · ps · models"]
  W["Worker 进程<br/>dsh headless / codex / opencode / agy / claude"]
  A["sw agent 事件消费者<br/>settle→review→continue<br/>额度耗尽→换 qwen"]
  P["sw patrol 定时对账<br/>reap / stall 告警 / 空闲自退"]
  R[("~/.dsh/workers<br/>registry.jsonl · jobs/&lt;job&gt;/<br/>verdict.json · review.md · notices/")]

  UI -->|"bash(run_in_background)"| S
  UI -.->|"GET /overview.json"| V
  S -->|"sw run / verify / continue"| C
  V -.->|"读 registry"| C
  C -->|"spawn"| W
  C -->|"事件"| A
  C -->|"定时 120s"| P
  W -->|"写 events / mirror / result"| R
  A --> R
  P --> R
  R -.->|"settle → 唤醒主会话"| S
```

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
  C->>W: spawn（自动选档：lean / fast / codex）
  S-->>U: 「已派 w-…，预计 N 分钟」并结束本轮
  W-->>C: events.jsonl / mirror.log（[think]/[tool]/[result]/[say]）
  W->>C: settled + result.md
  C->>G: sw verify（复跑 gate）→ verdict.json
  G-->>C: pass / fail
  alt verdict = fail
    C->>W: sw continue（同一 session/thread）→ 回到 gate
  else pass
    C-->>S: settle 事件 → 唤醒
    S->>U: job / outcome / verdict / 产物路径
  end
```

## 2. 组件职责

| 组件 | 位置 | 职责 | 触发 |
|---|---|---|---|
| Supervisor（主会话） | dsh preset | 对话、派发、监督、验收、汇报；不写业务代码 | 用户消息 |
| `sw run` | CLI | 前台跑 worker（放进 dsh 后台 job → 面板可见 + 完成自动通知） | 主会话 bash 工具 |
| `sw dispatch` | CLI | detached 跑 worker（会话关掉也活着），须配 `sw wait` 唤醒器 | 需要脱离会话时 |
| Worker | 子进程 | 真正干活：`dsh headless` / `codex exec` / `opencode run` / `claude -p` | sw spawn |
| `sw verify` | CLI | 复跑 gate（命令 + 产物 glob）→ `verdict.json` | settle 后 / 手动 |
| `sw review --bg` | CLI | codex 只读审查 → `review.md` + `VERDICT: PASS/FAIL` | 关键改动 |
| `sw plan --bg` | CLI | codex 只读规划 → `plans/<ts>-plan.md` | 动工前 |
| `sw continue` | CLI | 用 worker 自己的 session/thread 续跑（修复而非重做） | gate/review fail |
| `sw agent` | 常驻 | 事件消费者：幂等处理 settle/review/stalled | registry 增量 |
| `sw patrol` | 常驻 | 对账兜底：进程死了 reap、10 分钟无事件告警、空闲 1h 自退 | 每 120s |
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
6. 关键改动：`sw review <job> --bg` → codex 给 `VERDICT`。
7. 汇报：`job / outcome / verdict / 产物路径`。

## 4. 数据布局

```
~/.dsh/workers/
├── config.json           worker 默认（agent/provider/model/effort/patch）· patrol 间隔 · pipeline 规则
├── registry.jsonl        全局事件流：dispatch start settle verify review continue stalled reaped fallback
├── jobs/<job>/
│   ├── meta.json         状态机：state/outcome/session_id/rounds[]/verdict/review/pipeline
│   ├── task.md           任务书原文        verify.txt   gate
│   ├── overlay.yml       按 provider 自动生成的 worker overlay
│   ├── r1/ r2/ …         events.jsonl · mirror.log（think/tool/result/say）· stdout/stderr · result.md
│   ├── verdict.json      gate 证据（cmd/exit/stdout/stderr 尾部/产物命中）
│   └── review.md         codex 审查结论
├── notices/<owner>.jsonl 完工/卡住通知（按会话归属）
├── plans/<ts>-plan.md    codex 规划稿
└── patrol.jsonl / agent.log / serve.log / fallback.log
```

## 5. 自愈链

```
面板轮询 /overview.json ──► keepalive（60s 节流）
                              ├─ ensure_patrol → 死了就拉起
                              └─ ensure_agent  → 死了就拉起
patrol ──► 进程死 → reap（settle/stalled）→ 通知
agent  ──► settle →（gate fail）continue 一次
        ──► settle →（review fail）continue 一次
        ──► codex 额度耗尽 → 自动换 qwen 额度重派
```

守卫（踩过的坑）：agent 首次启动把 offset 定位到 registry 末尾（不回放历史）；只处理 15 分钟内且状态已落地的事件；`sw plan/review` 默认 `--bg`，禁止前台阻塞。

## 6. 引擎 / 额度矩阵

| provider | 引擎 | 模型 | 档位 | 适用 |
|---|---|---|---|---|
| deepseek | dsh | deepseek-chat | – | 机械活，1.7s/步，最便宜 |
| qwen | dsh | deepseek-v4.1-flash | high | qwen token-plan 额度 |
| opencode | dsh | deepseek-v4.1-flash | high | opencode-go 额度 |
| codex | codex | gpt-6.1-sol | high | 规划/审查/疑难；走 `~/.codex/.env` 代理 |

## 7. 当前实测

- job 累计 **135**：verified 85 · canceled 28 · settled 22；引擎分布 dsh 121 / codex 11 / opencode 3
- 小任务墙钟：dsh-fast 5s · opencode 6s · codex(gpt-6.1-sol/high) 20–75s
- 真实长任务：40–58 步 / 549–656s；缓存命中率 94.7%–97.4%
- 模式：只有 `监督模式`（bundle 130 行 / 5.4 KB）；默认 worker 一律 dsh，codex/opencode/claude 仅显式指定
