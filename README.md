# dsh-supervisor-mode

**在 DeepSeek Harness 中派发独立 worker，跟踪执行过程，用可复跑的命令验收结果。**

[English](README.en.md) · [架构图](#架构) · [安装](#安装) · [快速开始](#快速开始) · [命令参考](docs/COMMANDS.md) · [常见问题](docs/FAQ.md)

监督模式让主会话负责理解需求、派发任务、监督进度和验收。代码修改、测试和其他执行工作交给独立进程中的 worker，可使用 DSH、Codex、OpenCode、Antigravity 或 Claude。

## 架构

![监督模式架构，展示用户输入、主会话、worker、反馈回路与结果汇报](docs/shots/architecture.png)

用户向主会话提供需求、项目目录和验收条件，主会话负责汇报进度、验收结论与产物路径。主会话通过 `sw` 派发 worker，worker 将事件、结果与错误返回执行器，状态和验收证据写入本地任务记录。反馈通过以下路径回到控制流程。

- **事件反馈**。DSH 后台 `sw run` 完成时通知主会话；`sw agent` 增量消费任务事件，按配置处理可选审查与通知。
- **错误反馈**。执行失败、超时或验收失败进入 `sw agent` 的错误处置，按配置与轮次上限调用 `sw continue`，形成修正和再次验收的回路。
- **定时查看**。`sw patrol` 默认每 120 秒检查进度与进程，将停滞告警和进程退出结果写回任务记录与通知；主会话通过 `sw inbox` 读取。Workers 面板通过 `sw serve` 定时刷新状态。

脱离会话运行的任务配合后台 `sw wait` 等待终态，完成后由 DSH 后台 job 通知主会话。

组件职责和完整数据流见 [架构说明](docs/architecture.md)。

## Workers 面板

对话标题栏的 Workers 支持会话 / 全局切换、任务翻页、按轮次查看执行与验收证据，以及生命周期事件分页。通过 DSH 认证连接读取当前 Host，支持其自定义服务端口。缺失退出码与费用保持 unknown；当前轮次支持显式取消、续跑、后台复验 / 审查和确认通知，历史轮次只读。见[工作台指南](docs/workbench.md)。

![任务看板，展示任务状态、验收结果、执行轮次和最近日志](docs/shots/workers-dashboard.png)

*HTML 任务看板，使用演示数据。DSH 内也可通过对话标题栏的 Workers 按钮查看任务面板。*

- **独立执行**。每个 worker 有独立进程与会话，按 `--cwd` 在指定目录工作，执行日志单独保存。
- **可选工作区隔离**。`--isolate copy` 使用文件副本，`--isolate git` 使用带入开工脏文件的独立 worktree；交付通过验收后，用 `apply` 预览并显式集成，`unapply` 可从备份撤销。
- **可复跑验收**。通过 `--verify` 指定验收命令，worker 结束后自动执行，结果写入 `verdict.json`。
- **验收证据与测试保护**。`sw verify JOB_ID --check` 检查验收后的代码和产物是否变化；派发时加 `--protect-tests`，可审计测试删除、断言减少与跳过标记。详见[命令参考](docs/COMMANDS.md#验收与修复)。
- **按差异续跑**。用 `sw continue` 追加修正要求，已有 worker 会话 ID 时沿用该会话。
- **随时查看进度**。Workers 面板、HTML 看板和 `sw brief` 提供任务状态、耗时与最近活动。
- **基线与范围验收**。`--baseline` 对照开工测试，`--snapshot` 保存实际文件，`--scope` 检查变更范围；`diff` 与 `restore` 支持检查和显式恢复。
- **长期任务管理**。可选 `--exclusive` 同目录串行、`--request-id` 请求去重、稳定通知确认，以及固定 / 归档 / 退役和任务度量。
- **持久化任务池**。`sw queue` 提供优先级、依赖 DAG、并发准入、停止 / 恢复和明确的重试预算；审查、确认、隔离交付集成可作为后继任务的放行条件。见[任务池指南](docs/queue.md)。
- **每轮结果与长作业证据**。结构化报告和真实进程退出分开保存；关联实验 / 导出作业未完成时阻止验收与后继放行，不因证据超时重派。见[结果与长作业](docs/results.md)。
- **凭据时效与历史维护**。依赖准入和实际开工前检查当前文件；事件和进度 / 诊断日志分段压缩保留游标，已结束执行流可手动压缩并保留校验凭据，显式清理保护现存任务与未读通知。见[维护指南](docs/history.md)。
- **通知长期存储**。SQLite 索引、快照分页、逐 ID 确认和已读正文压缩；待投递记录只重试通知，不重跑已完成工作。见[通知指南](docs/notifications.md)。
- **执行事实与中断恢复**。独立观察器保留 worker 真实退出；各次 gate / 审查独立留存。`sw recover` 恢复已观察结果、原会话和有效凭据，未知结果不自动重派。见[恢复指南](docs/quality-recovery.md)。

参考两个同类项目的[完整能力对照与集成记录](docs/reference-integration.md)列明采用情况、验证边界和暂缓项。

## 安装

需要 DSH `>=0.2.1-rc.1 <0.3.0`（desktop / web profile）、Python `>=3.9` 和 Node.js `>=18`。CLI 使用 Python 标准库。macOS / Linux 已验证，Windows 尚未验证。

### 安装到 DSH

克隆仓库，并取得本机目录的绝对路径。

```bash
git clone https://github.com/tsinling0203/dsh-supervisor-mode.git
cd dsh-supervisor-mode
pwd
```

然后在 DSH 会话中发送以下指令，将目录替换为上一步的输出。

```text
请使用 plugin_manager 安装本地 bundle，目录为 /绝对路径/dsh-supervisor-mode。
安装后检查 include:supervisor-mode 和 include:preset-supervisor 是否为 active。
```

**重启 DSH**，在模式选择器中选择「监督模式」。插件启动时会自动安装 CLI、worker 配置和技能，并启动面板数据服务。

也可从 [Releases](https://github.com/tsinling0203/dsh-supervisor-mode/releases) 选择 `.tgz` 安装包，将其下载链接作为 `plugin_manager` 的安装目标。更多配置见 [安装与排障](docs/INSTALLATION.md)。

<details>
<summary>仅安装 CLI 与技能</summary>

在源码目录运行以下命令，CLI、worker 配置和技能会安装到 `$DSH_HOME` 下，默认是 `~/.dsh`。

```bash
./scripts/install.sh
```

</details>

### 检查环境

以下示例使用 `sw`。若终端找不到命令，可使用默认安装路径 `~/.dsh/workers/sw`，或将 `~/.dsh/workers` 加入 `PATH`。

```bash
sw doctor
sw models
```

默认执行引擎是 dsh，需要配置 DSH headless profile 与所用模型线路的凭据。`sw doctor` 检查环境，`sw models` 列出模型线路与凭据状态。使用其他引擎时，需要安装对应 CLI 并完成认证。

## 快速开始

### 在 DSH 会话中使用

切换到「监督模式」，给出项目目录、任务目标和验收命令。例如，针对一个使用 pnpm 的项目，可以发送以下需求。

```text
项目目录为 /绝对路径/项目。
修复登录测试偶发失败的问题，并说明原因。
验收命令为 pnpm test -- login。
完成后给出 job ID、验收结论和修改文件。
```

主会话会通过 DSH 后台任务运行 `sw run`，派发后返回 job ID。你可以继续对话，或打开 Workers 面板查看进度。后台任务结束时，DSH 会通知主会话进行验收和收尾。

### 在终端中跑通首个任务

下面的例子会创建一个临时目录，让默认 dsh worker 写入文件，再检查文件内容。

```bash
sw_demo_dir="$(mktemp -d)"
sw run "在当前目录创建 hello.txt，内容为 hello，只回复 DONE" \
  --cwd "$sw_demo_dir" \
  --verify "grep -qx hello hello.txt" \
  --expect "hello.txt" \
  --timeout 200
```

`sw run` 首行返回 job ID，随后输出执行日志和最终结果。`--verify` 在指定工作目录执行，`--expect` 检查产物是否存在。worker 成功结束且验收通过后，任务状态为 `verified`。

将下列 `JOB_ID` 替换为实际返回值，可以查看进度、读取日志或再次运行验收。

```bash
sw brief JOB_ID
sw log JOB_ID -n 20
sw verify JOB_ID
sw verify JOB_ID --check
```

需要修正结果时，追加具体差异，续跑完成后会再次执行已保存的验收命令。

```bash
sw continue JOB_ID "hello.txt 的内容应为 hello，请修正后重新验收"
```

**后台运行方式**。终端中的 `sw run` 会等待任务结束。在 DSH 中，应由 bash 工具以 `run_in_background: true` 启动。需要脱离当前会话运行时可用 `sw dispatch`，并配合后台 `sw wait JOB_ID` 接收完成通知。

## 常用命令

| 操作 | 命令 |
|---|---|
| 查看全部任务 | `sw ps` |
| 查看任务状态与结果路径 | `sw status JOB_ID` |
| 查看当前进度 | `sw brief JOB_ID` |
| 复跑验收 | `sw verify JOB_ID` |
| 追加修正要求 | `sw continue JOB_ID "修正要求"` |
| 取消任务 | `sw cancel JOB_ID` |
| 生成并提供 HTML 看板 | `sw dashboard --serve` |
| 后台生成实施计划 | `sw plan "任务目标" --cwd /项目目录 --bg` |
| 后台审查任务改动 | `sw review JOB_ID --bg` |

`sw plan` 和 `sw review` 默认使用 dsh，其他引擎通过 `--agent` 显式指定。两者均使用 `--bg` 启动，结果分别写入计划文件和任务目录的 `review.md`，返回值包含文件路径。审查结论使用 `VERDICT: PASS/FAIL`。

全部参数、通知方式和配置项见 [命令参考](docs/COMMANDS.md)。各子命令也可通过 `sw <命令> --help` 查看用法。

## 与同类项目的区别

awesome-dsh-plugin 里已有不少"派活 / 验收"方向的插件，最接近的几个：

| 项目 | 它做什么 | 与本项目的差别 |
|---|---|---|
| [dsh-dev-plan-presets](https://github.com/hongcha-dsh/dsh-dev-plan-presets) | 昂贵主模型只规划/派工/复核，`develop` 子代理施工 | 子代理在**同一进程**；没有独立 cwd、gate 证据文件与续跑 |
| [dsh-outsourcing-expert](https://github.com/Funny1Potato/dsh-outsourcing-expert) | 硬拦截"领导干活"的工具调用，强制外包给 subagent | 同上；不产出验收证据，也没有失败续跑 |
| [dsh-ATN](https://github.com/ff66ccff/dsh-ATN) | 多智能体拓扑 + 数据边界治理 | 团队协作 / 治理视角，不是"单 worker 生命周期" |
| [dsh-artel](https://github.com/ksolodev/dsh-artel) | 隔离副本里跑 agent，逐行审 diff 后手动 apply | 偏人工 review 界面；没有自动 gate 与巡检 |
| [dsh-alpha](https://github.com/songofhawk/dsh-alpha) | 跨机器、跨 runtime 的派发控制面 | 跨设备编排，不是本地进程隔离 |
| [dsh-remote-agent](https://github.com/zbzbhs/dsh-remote-agent) | 把另一台电脑变成远程 agent worker | 远程优先；本项目是本地独立进程 + 同机 gate |

> 一句话：**别人做的是"在同一进程里换角色"，本项目做的是"把活派到另一个进程，再用可复跑的 gate 验收它"。**

具体差异：独立 OS 进程（可 kill、可并行、有自己的会话与 cwd）· `verdict.json` 证据 · codex 只读 review 作为第二道门 · 失败用同一 session/thread 续跑 · 事件消费者 + patrol 对账 · Workers 面板 · 多引擎与额度切换 · CLI 可在 headless / 手机 / CI 里用。

## 执行引擎与模型

执行任务默认使用 **dsh**，内置 worker 配置使用 `deepseek-v4.1-flash`，走 opencode-go 线路。自动选档会根据任务选择精简工具集 `worker-lean` 或联网工具集 `worker-fast`，两者都使用 dsh。

| 执行引擎 | 选择方式 | 调用入口 |
|---|---|---|
| DSH | 默认，或 `--agent dsh` | `dsh --profile headless` |
| Codex | `--agent codex` | `codex exec` |
| OpenCode | `--agent opencode` | `opencode run --standalone` |
| Antigravity | `--agent agy` | `agy --new-project`，续跑使用已有会话 |
| Claude | `--agent claude` | `claude -p` |

`--agent` 选择运行的 CLI。dsh worker 可通过 `--provider` 选择模型线路，通过 `--model` 指定模型。例如，使用 qwen 线路时可以写为以下形式。

```bash
sw run "任务描述" --cwd /项目目录 --verify "验收命令" \
  --provider qwen --model deepseek-v4.1-flash
```

`--provider opencode` 对应 dsh 的 opencode-go 模型线路，`--agent opencode` 对应 OpenCode CLI。可用线路与凭据状态以 `sw models` 输出为准。

## 任务记录与后台服务

任务记录默认保存在 `~/.dsh/workers/`，可以通过 `SW_HOME` 或 `sw --home <目录>` 指定其他位置。

```text
~/.dsh/workers/
├── config.json           执行默认值与自动处理规则
├── registry.jsonl        任务事件流
├── jobs/<job>/
│   ├── meta.json         状态、会话 ID 与执行轮次
│   ├── task.md           任务书
│   ├── r1/、r2/…         每轮事件、日志与 result.md
│   ├── verdict.json      验收命令、退出码、输出与产物检查结果
│   └── review.md         代码审查结果
├── notices/              按主会话归属保存的通知
└── plans/                实施计划
```

`sw serve` 默认在 `127.0.0.1:8766` 提供面板数据，并保活巡检进程 `sw patrol` 与事件消费者 `sw agent`。巡检负责检查进程和停滞情况，事件消费者按 `pipeline` 配置处理失败续跑与可选审查。自动审查默认关闭。

Host 按内容原子同步资产，并从不可变快照启动服务；只复用同状态根和代码版本的服务。停用插件只停止自己拥有的服务，worker 与记录保留。归属核验、共享补位和旧版迁移见[Host 生命周期](docs/host-lifecycle.md)。

## 文档与开发

| 文档 | 中文 | English |
|---|---|---|
| 安装与排障 | [安装文档](docs/INSTALLATION.md) | [Installation](docs/INSTALLATION.en.md) |
| 命令与配置 | [命令参考](docs/COMMANDS.md) | [Commands](docs/COMMANDS.en.md) |
| 组件与数据流 | [架构说明](docs/architecture.md) | [Architecture](docs/architecture.en.md) |
| 常见问题 | [FAQ](docs/FAQ.md) | [FAQ](docs/FAQ.en.md) |

修改代码前请阅读 [工程约定](AGENTS.md)。本地离线自检可运行 `bash scripts/smoke.sh`，发布记录见 [CHANGELOG](CHANGELOG.md)。卸载步骤见 [安装文档](docs/INSTALLATION.md#4-卸载)。

采用 [MIT License](LICENSE)，第三方说明见 [NOTICE](NOTICE.md)。
