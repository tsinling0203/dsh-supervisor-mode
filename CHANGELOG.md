# Changelog

## 1.0.1 — 2026-11-30

- **默认 worker 模型改为 `deepseek-v4.1-flash`**（opencode-go 线路），不再默认 `deepseek-chat`
- `sw run --model <id>` 对 dsh 引擎生效：自动生成 `jobs/<job>/overlay.yml`，无需手写 overlay
- `sw run --effort <level>` 对 dsh 引擎生效（opencode-go/qwen 自动校正为 `high`）
- `sw models` 线路修正为官方现行模型名：`deepseek` → `deepseek-flash`，新增 `pro` → `deepseek-v4-pro`

## 1.0.0 — 2026-11-30

首个可发布版本。

- 监督模式 agent preset（`preset-supervisor`）：主会话只派发/监督/验收
- `sw` CLI：run / dispatch / verify / continue / review / plan / brief / ps / progress /
  models / config / dashboard / patrol / agent / serve / reap / cancel
- 多引擎：dsh（lean / fast 自动选档）、codex、opencode、claude
- 额度：deepseek / qwen / opencode / codex（`sw models` 查看）
- gate 验收 + codex 只读审查（`VERDICT: PASS/FAIL`）
- 事件消费者 `sw agent`（settle→review→continue、额度耗尽自动换 qwen）
- 定时对账 `sw patrol`（reap / stall 告警 / 空闲自退）
- Workers 面板（`conversation.session.header.utilities`）+ `/overview.json`
- 自愈：`sw serve` 保活 `patrol` / `agent`
