# 监督模式 · dsh-supervisor-mode

> **你验收，它执行。**
> 给 DeepSeek Harness 加一个「只派活、不亲自干活」的主会话模式：
> 主会话负责**对话、派发、监督、验收**，真正的执行交给独立进程里的 worker
> （dsh headless / codex / opencode / agy / claude）。

**中文** · [English](README.en.md) · [安装](docs/INSTALLATION.md) · [命令](docs/COMMANDS.md) · [架构](docs/architecture.md) · [FAQ](docs/FAQ.md)

<img src="docs/shots/architecture.svg" alt="架构图" width="100%">

```mermaid
flowchart LR
  U([用户]) -->|需求| S["主会话 Supervisor<br/>派发 · 监督 · 验收"]
  S -->|"sw run（后台 job）"| W["Worker 进程<br/>dsh / codex / opencode / agy / claude"]
  W -->|"events / mirror / result"| R[("~/.dsh/workers<br/>证据落盘")]
  R -->|"settle"| S
  S -->|"sw verify（复跑 gate）"| G{"gate 通过?"}
  G -->|"fail：sw continue 续跑"| W
  G -->|"pass"| S
  S -->|"job / outcome / verdict / 产物"| U
```


一句话说清它是什么：**一个预设 + 一个 CLI + 一个面板**，把「我让它做 → 它说做完了」变成
「派出去 → 有进度 → 有 gate 证据 → 没过就续跑 → 过了才收」。

worker 有**自己的进程、自己的会话、自己的 cwd**；每个任务都必须过一个**可复跑的 gate**
（`verdict.json`），关键改动再加一道**只读代码审查**（`VERDICT: PASS/FAIL`）。
失败不重来——用 worker 自己的 session/thread 续跑。

---

## Workers 面板

![Workers 面板](docs/shots/workers-dashboard.png)

对话标题栏右侧一个 `Workers` 按钮：running / verified / failed 计数、每个 job 的耗时与验收结论、
最近几行实时日志（`[think]` / `[tool]` / `[result]` / `[say]`）。点 job 进目录，看完整证据。

## 为什么需要它

| 痛点 | 监督模式怎么解 |
|---|---|
| 长任务把主会话上下文撑爆，越跑越慢越贵 | worker 独立会话，主会话上下文不增长 |
| “它说做完了”，但你没证据 | 每个 job 必须过 **gate（可复跑命令）**，产出 `verdict.json` |
| 失败只能重来一遍 | `sw continue` 用 worker 自己的 session/thread **续跑修复** |
| 并行干活要开一堆窗口 | 一个会话派 N 个 worker，实际耗时约等于最慢那一路 |
| 关掉对话就前功尽弃 | `sw dispatch`（detached）关掉会话仍继续；`sw run` 走 DSH job，面板可见 |
| 不知道 worker 在干什么 | `[think]/[tool]/[result]/[say]` 实时日志 + Workers 面板 + 完整会话可点开 |

---

## 安装

### 方式一：本地 bundle 安装（推荐，源码目录）

```bash
git clone https://github.com/tsinling0203/dsh-supervisor-mode.git
```

在 DSH 里让 `plugin_manager` 安装这个目录（绝对路径）：

```
plugin_manager(action: install_bundle, target: /绝对路径/dsh-supervisor-mode)
plugin_manager(action: list_plugins)        # 确认 include:preset-supervisor 为 active
```

装完 **重启一次 DSH**（或刷新页面），模式选择器里会出现 **「监督模式」**。

### 方式二：GitHub Release（tgz）

```
plugin_manager(action: install_bundle,
               target: https://github.com/tsinling0203/dsh-supervisor-mode/releases/download/v1.0.0/dsh-supervisor-mode-1.0.0.tgz)
```

### 方式三：只要 CLI 和技能（不装预设）

```bash
./scripts/install.sh          # 复制 sw 到 ~/.dsh/workers、技能到 ~/.dsh/skills
./scripts/install.sh --check  # 只体检
```

装完自检：

```bash
sw doctor      # dsh / profile / worker patch / 凭据 / registry 规模
sw models      # 可用引擎与额度
sw ps          # 现有 worker
```

> Host 半（`lib/index.js`）在 DSH 启动时会**自动把 `bin/sw`、`overlays/*.yml`、`skills/supervisor-worker/` 落盘**，
> 所以走 `plugin_manager` 安装时不需要手动跑脚本。

---

## 快速开始

```bash
# ① 派一个 worker（默认 dsh；改代码→lean 档，要联网→fast 档）
sw run "把 src/utils/date.ts 的时区处理改成 IANA 时区，跑通 tests，只回复 DONE" \
       --cwd ~/code/proj --verify "pnpm test -- date" --timeout 1800

# ② 看进度（1 秒一行，不阻塞）
sw brief w-20261101-120000-wxyz

# ③ 验收（复跑 gate）
sw verify w-20261101-120000-wxyz

# ④ 没过就续跑（用同一个 worker 会话，不重来）
sw continue w-20261101-120000-wxyz "scenario 2 还在用本地时区，改成 UTC 后重跑"
```

主会话里正确姿势是**把 `sw run` 放进后台任务**（`run_in_background: true`），
派完立刻回一句「已派 worker w-…，预计 N 分钟」并结束本轮——worker 完成时 DSH 会把它叫醒。

---

## 五个执行引擎

| 引擎 | 命令 | 说明 |
|---|---|---|
| **dsh**（默认） | `sw run "…"` | **默认模型 `deepseek-v4.1-flash`**（opencode-go 线路）；自动选档：改代码→`worker-lean`（精简工具集），要联网→`worker-fast`。`--model` 可换模型，`--provider qwen\|opencode\|deepseek\|pro` 换线路 |
| **codex** | `sw run "…" --agent codex` | `gpt-6.1-sol` + effort high，读 `~/.codex/.env` 的代理；判断力最强 |
| **opencode** | `sw run "…" --agent opencode` | 走 `opencode run --standalone`：**必须用私有 server**，否则工具会执行在后台 server 的目录里（我们踩过）；实测"写一个文件 + 回 DONE"这类小任务约 **6 秒** |
| **agy** | `sw run "…" --agent agy` | Antigravity CLI：`agy --new-project --print`（同样必须 `--new-project`，否则会写进上一个项目）；`--effort low\|medium\|high\|xhigh\|max`，实测小任务 **14–17 秒** |
| **claude** | `sw run "…" --agent claude` | `claude -p --output-format stream-json --resume` |

**默认永远不会自动升级到 codex/claude/opencode**——只有你显式写 `--agent` / `--provider` 才会用。

规划与审查默认走 codex（只读）：

```bash
sw plan "给 X 设计实施方案" --cwd ~/code/proj --bg     # → plans/<ts>-plan.md
sw review <job> --bg                                   # → jobs/<job>/review.md（含 VERDICT: PASS/FAIL）
```

---

## 命令一览

| 命令 | 作用 |
|---|---|
| `sw run "<任务>" --cwd <项目> --verify "<gate>"` | 前台跑 worker（放进 DSH 后台 job：面板可见、完成自动通知） |
| `sw dispatch "<任务>"` | detached 跑 worker（关掉会话仍继续；需配 `sw wait` 唤醒器） |
| `sw brief <job>` | 一行进度：状态 / 耗时 / 阶段 / 最近动作 / verify |
| `sw ps` | 全局一行视图 |
| `sw verify <job> [--cmd] [--expect]` | 复跑 gate，写 `verdict.json` |
| `sw continue <job> "<差异>"` | 同 session/thread 续跑 |
| `sw review <job> --bg` | codex 只读审查 → `VERDICT` |
| `sw plan "<目标>" --bg` | codex 只读规划 |
| `sw log <job> -n 30` | worker 事件流 |
| `sw progress <job>` | 巡检采样（看匀速还是卡住） |
| `sw dashboard [--serve]` | HTML 看板 |
| `sw models` | 引擎 / 模型 / 档位 / 凭据状态 |
| `sw config show\|set\|unset` | 默认引擎、额度、巡检间隔 |
| `sw patrol start\|status` | 定时对账（reap / stall / 空闲自退） |
| `sw agent start\|status` | 事件消费者（settle→review→continue） |
| `sw serve start\|stop` | 面板数据服务（127.0.0.1:8766） |
| `sw inbox` / `sw notify` | 完工通知（按会话归属） |

完整参数见 [docs/COMMANDS.md](docs/COMMANDS.md)。

---

## 数据落在哪

```
~/.dsh/workers/
├── config.json            worker 默认（agent/provider/model/effort/patch）· patrol · pipeline
├── registry.jsonl         全局事件流：dispatch start settle verify review continue stalled fallback
├── jobs/<job>/
│   ├── meta.json          状态机（state/outcome/session_id/rounds[]/verdict/review）
│   ├── task.md            任务书原文        verify.txt  gate
│   ├── overlay.yml        按 provider 生成的 worker overlay
│   ├── r1/ r2/ …          events.jsonl · mirror.log · stdout/stderr · result.md
│   ├── verdict.json       gate 证据（cmd/exit/stdout/stderr 尾部/产物命中）
│   └── review.md          codex 审查结论
├── notices/<owner>.jsonl  完工/卡住通知（按会话归属）
├── plans/<ts>-plan.md     规划稿
└── serve.log / patrol.jsonl / agent.log
```

磁盘上的东西都可以直接看、直接 diff——没有数据库。

---

## 工作原理

```
主会话（监督模式）
   │ sw run + run_in_background
   ▼
DSH 后台 job ──spawn──► worker 进程（dsh / codex / opencode / agy / claude）
   │                        │ 写 events.jsonl / mirror.log / result.md
   │                        ▼
   │                    gate 复跑（sw verify）→ verdict.json
   └── 完成通知 ◄── settle ◄── registry.jsonl ◄── sw agent（事件消费者）
                                  ├─ gate fail → sw continue 一次
                                  ├─ codex 额度耗尽 → 换 qwen 额度重派
                                  └─ 写 notices/<owner>.jsonl
sw patrol（定时对账）→ 进程死了 reap、10 分钟无事件告警、空闲 1h 自退
sw serve + Workers 面板 → /overview.json（2 秒刷新）
```

细节见 [docs/architecture.md](docs/architecture.md)。

---

## 兼容性

| 项 | 要求 |
|---|---|
| DSH | `>=0.2.1-rc.1 <0.3.0`（desktop / web profile） |
| Python | `>=3.9`（CLI 是单文件标准库脚本，无第三方依赖） |
| Node | `>=18`（仅插件本身） |
| 可选引擎 | `codex` / `opencode` / `agy` / `claude` 命令在 PATH 即可；不用则无需安装 |
| 平台 | **macOS / Linux 已验证**；Windows 未验证（`sw` 本身跨平台，但 `scripts/install.sh` 是 bash） |

---

## 卸载

```
plugin_manager(action: remove_bundle, target: dsh-supervisor-mode)
./scripts/uninstall.sh          # 移除 CLI 与技能（保留历史 job，便于回查）
```

---

## 隐私与安全

- **本仓库不含任何凭据**：API key 只在运行时从环境变量或 `~/.dsh/.credentials.yaml` 读取，
  绝不写入仓库、日志、文档或截图。
- **文档与截图使用合成数据**：示例 job id 形如 `w-20261101-120000-wxyz`，
  截图里的 cwd 是 `acme-*`、session 是 `session-demo-*`，不含真实项目名与路径。
- **运行时数据全部留在本机**：`~/.dsh/workers/`，没有任何上传行为；`sw serve` 只监听 `127.0.0.1`。
- 发布前自检：

  ```bash
  ./scripts/check-secrets.sh
  ```

  它会拦截 `sk-…` / `oc_sk_…` / `sk-sp-…`、家目录绝对路径、真实 session / job id、私钥与 GitHub token。

## 安全说明

- worker 是**真实进程**，会按 `--cwd` 改文件、跑命令；派发前确认任务书里的边界。
- 默认 `sandbox=workspace-write`（codex 引擎），dsh 引擎沿用 DSH 的权限配置。
- 所有进程监听 `127.0.0.1`；`sw serve` 只读、CORS 仅本机使用。
- 建议在专用工作区/分支上跑大改动，用 `git` 兜底回滚。

---

## License

MIT · 见 [LICENSE](LICENSE) 与 [NOTICE.md](NOTICE.md)

## 文档

| 文档 | 中文 | English |
|---|---|---|
| 安装与排障 | [INSTALLATION.md](docs/INSTALLATION.md) | [INSTALLATION.en.md](docs/INSTALLATION.en.md) |
| 命令参考 | [COMMANDS.md](docs/COMMANDS.md) | [COMMANDS.en.md](docs/COMMANDS.en.md) |
| 架构 | [architecture.md](docs/architecture.md) | [architecture.en.md](docs/architecture.en.md) |
| FAQ | [FAQ.md](docs/FAQ.md) | [FAQ.en.md](docs/FAQ.en.md) |
