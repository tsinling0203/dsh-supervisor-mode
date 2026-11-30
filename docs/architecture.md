# 当前架构（supervisor / worker 模式）

最后更新：2026-11-19 · 由 `sw` CLI + 两个 Cordis bundle 组成

## 1. 全景

```
┌──────────────────────────────────────────────────────────────────────────────┐
│ dsh Web UI（Electron）                                                        │
│   会话列表 · 对话 · 模式选择器〔监督模式〕                     │
│   Workers 面板（header.utilities，来自 @local/dsh-workers-panel）              │
└───────────┬──────────────────────────────────────────────┬───────────────────┘
            │ 工具调用：bash(run_in_background)              │ fetch /overview.json (5s)
            ▼                                              ▼
   ┌──────────────────────────┐                  ┌────────────────────────┐
   │ 主会话 = Supervisor       │                  │ sw serve  :8766        │
   │ persona：五步循环          │                  │  /overview.json (CORS) │
   │ 不亲自干活，只派发/验收     │                  │  /dashboard.html       │
   └────┬─────────────────────┘                  │  顺带保活 patrol/agent  │
        │ sw run / wait / verify / review --bg      └───────────┬────────────┘
        ▼                                                      │ 读
┌───────────────────────────────────────────────────────────┐   │
│ sw CLI（bin/sw，python3 单文件，零依赖）                    │◄──┘
│  run · dispatch · verify · continue · review --bg · plan --bg│
│  brief · ps · progress · models · config · dashboard          │
│  inbox · notify · patrol · agent · serve · reap · cancel      │
└──┬───────────────┬───────────────────┬──────────────────────┘
   │ spawn          │ 事件(registry)     │ 定时(120s)
   ▼                ▼                   ▼
┌────────────┐  ┌──────────────┐  ┌──────────────┐
│ Worker 进程 │  │ sw agent     │  │ sw patrol    │
│ dsh headless│ │ 事件消费者     │  │ 对账：reap    │
│ codex exec  │ │ settle→review │  │ stall 告警    │
│ opencode run│ │ quota→fallback│  │ 空闲自退      │
│ claude -p   │ │ fail→continue │  └──────────────┘
└─────┬──────┘  └──────────────┘
      │ 写
      ▼
~/.dsh/workers/    registry.jsonl · jobs/<job>/{meta,r1..rN,verdict,review,mirror} · notices/ · plans/ · config.json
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
