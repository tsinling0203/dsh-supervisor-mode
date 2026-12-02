# 安装与排障

**中文** · [English](INSTALLATION.en.md)

## 0. 前置

| 项 | 要求 | 检查 |
|---|---|---|
| DeepSeek Harness | `>=0.2.1-rc.1 <0.3.0`，desktop 或 web profile | 能打开 DSH |
| Python | `>=3.9`（CLI 只用标准库） | `python3 -V` |
| Node（仅插件） | `>=18` | `node -v` |
| 可选引擎 | `codex` / `opencode` / `agy` / `claude` 在 PATH | `which codex opencode agy claude` |
| 平台 | macOS / Linux 已验证 | Windows 未验证 |

DSH 里需要有 `@deepseek-ai/dsh-agent-preset`（官方 preset registry）与
`@deepseek-ai/dsh-skill-filesystem`（技能目录扫描）——desktop / web 默认都有。

---

## 1. 安装（三种方式）

### A. 本地目录（开发 / 自用推荐）

```bash
git clone https://github.com/tsinling0203/dsh-supervisor-mode.git ~/dsh-supervisor-mode
```

在 DSH 会话里：

```
plugin_manager(action: install_bundle, target: "/Users/<you>/dsh-supervisor-mode")
```

`plugin_manager` 会把它写进当前 profile 的 `package.json`（link 依赖）并选中 bundle。
成功标志：`application: applied`。

### B. GitHub Release（tgz）

```
plugin_manager(action: install_bundle,
               target: https://github.com/tsinling0203/dsh-supervisor-mode/releases/download/v1.0.0/dsh-supervisor-mode-1.0.0.tgz)
```

### C. 只要 CLI + 技能

```bash
cd dsh-supervisor-mode
./scripts/install.sh              # 复制 sw / overlays / skills 到 $DSH_HOME
./scripts/install.sh --check      # 只体检
./scripts/install.sh --uninstall  # 移除 CLI 与技能（保留历史 job）
```

Host 半在 DSH 启动时也会自动就位资产，所以 A/B 方式无需再跑脚本。

`SW_HOME` 可单独指定任务与 CLI 目录，默认 `$DSH_HOME/workers`。升级、服务归属与停用保留语义见 [Host 生命周期](host-lifecycle.md)。

---

## 2. 验证

### 2.1 插件与模式

```
plugin_manager(action: list_plugins)
```

应看到两行 active：

- `include:supervisor-mode`（moduleName `dsh-supervisor-mode`）
- `include:preset-supervisor`（moduleName `@deepseek-ai/dsh-agent-preset`）

**重启 DSH**（Cmd+Q 重开）或刷新页面，模式选择器里出现 **「监督模式」**。

### 2.2 CLI

```bash
sw doctor
```
```json
{"home":"~/.dsh/workers","dsh":"/…/dsh","worker_patch":null,"credentials":["DEEPSEEK_API_KEY", …],"ok":true}
```

```bash
sw models     # 四行：deepseek / qwen / opencode / codex，凭据列 ok
sw ps         # 空列表也正常
```

### 2.3 面板

```bash
sw serve --port 8766
curl -s http://127.0.0.1:8766/overview.json | head -c 200
```

DSH 右侧栏 → 浏览器 tab → 打开 `http://127.0.0.1:8766/dashboard.html` 就是 HTML 看板；
对话标题栏右侧会出现 **Workers** 按钮（面板插件）。

### 2.4 端到端

```bash
rm -rf /tmp/swtest && mkdir -p /tmp/swtest
sw run "创建 a.txt 内容 ok，只回复 DONE" --cwd /tmp/swtest \
       --verify "test -s a.txt" --timeout 200
# → {"state":"verified","outcome":"ok","verdict":{"verdict":"pass",…}}
```

---

## 3. 排障

### 模式选择器里没有「监督模式」

1. `plugin_manager list_plugins` 里 `include:preset-supervisor` 是否 active；显示 `failed` 时看 `diagnostic`。
2. `~/.dsh/profiles/<profile>/cordis.patch.yml` 里 `agent-preset-registry` 的 `selectedDefault` 是否指向一个**还存在**的 preset id（历史版本删过 `supervisor-codex`，若残留会失效）。
3. 整页没变化 → 重启 DSH（client bundle 需要重新加载）。

### Workers 按钮不出现

- 面板注册在 `conversation.session.header.utilities`；确认 `plugin_manager list_plugins` 里 `include:supervisor-mode` active。
- 浏览器 Console 搜 `conversation.session.header.utilities` 是否有报错。
- 面板拉的是 `http://127.0.0.1:8766/overview.json`，端口被占时改 `cordis.patch.yml` 里的 `port` 并重启。

### `sw serve` 起不来 / 端口占用

```bash
lsof -nP -iTCP:8766 -sTCP:LISTEN
sw serve --stop        # 核对实例、进程启动标识与健康响应后停止
sw serve --port 8767   # 换端口，并同步 bundle config
```

同一状态根须先停止原服务再换端口。旧版只有 PID、身份未知或代码版本不同的服务不会被自动杀掉；按 [迁移说明](host-lifecycle.md) 核实归属。

### `sw run` 立刻失败（settled / failed）

看 `jobs/<job>/r1/stderr.log`。最常见：

| 报错 | 原因 | 处理 |
|---|---|---|
| `failed to read overlay …yml: ENOENT` | overlay 没就位 | 重跑 `./scripts/install.sh` 或重启 DSH |
| `MISSING_CREDENTIAL` | worker 环境没有 key | 确认 `~/.dsh/.credentials.yaml` 的 refs 或已 export |
| `UNSUPPORTED_REASONING_EFFORT` | opencode-go/flash 只认 `high` | 别设 `medium`/`off`，改用 `--provider` 换额度 |
| `You've hit your usage limit` | codex（ChatGPT 订阅）额度耗尽 | `--provider qwen`；`sw agent` 也会自动降级重派 |

### worker 看起来“卡住”

```bash
sw brief <job>            # phase / 最近动作 / verify
sw progress <job>         # idle 是否持续增长
sw log <job> -n 20
```

- idle 一直涨且 `进程活` → 大概率在跑长命令；等或 `sw cancel`。
- `进程已退出` 但状态还是 running → `sw reap`（`patrol` 会自动做）。

### 对话被“锁住”

`sw plan` / `sw review` 不加 `--bg` 会前台跑 30s–3min，把对话锁住。
```bash
ps -eo pid,etime,command | grep -E "sw (review|plan)|codex exec" | grep -v grep
```
以后一律 `--bg`。

### preset patch 太大导致崩溃

历史上把模式变体堆到 39 KB 时，`dsh-experimental-inspector` 会因
`inspector: source state exceeds the source-frame byte limit` 让 host 直接退出。
本仓库的 patch 固定 **~5 KB / 单模式**；改 preset 时请守住 `AGENTS.md` 的 15 KB 上限，
并且**不要反复热应用** preset（改文件 → 重启）。

---

## 4. 卸载

```
plugin_manager(action: remove_bundle, target: dsh-supervisor-mode)
./scripts/uninstall.sh
```

`uninstall.sh` 只删 `~/.dsh/workers/sw`、`overlays/*.yml`、`~/.dsh/skills/supervisor-worker/`；
`~/.dsh/workers/jobs/` 保留，方便回查历史。彻底清理：`rm -rf ~/.dsh/workers`。
