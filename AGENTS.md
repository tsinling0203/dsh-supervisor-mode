# 工程约定（给贡献者和 AI 代理）

## 结构

```
bin/sw                    单文件 Python CLI（3.9+，只用标准库；改完必须跑 py39 语法与 --help 自检）
lib/index.js              Host 半：资产就位 + 拉起 sw serve
client.js                 Client 半：Workers 面板（conversation.session.header.utilities）
cordis.patch.yml          bundle patch：Host 行 + preset-supervisor 行
overlays/                 worker 的 profile overlay（模型/额度/工具集）
skills/supervisor-worker/ 模型侧协议（会复制到 $DSH_HOME/skills）
docs/                     架构、安装、命令、FAQ
scripts/                  安装 / 卸载脚本
```

## 硬性约束

1. **preset patch 保持精简**：单文件 < 15 KB、模式变体 ≤ 1。
   过大触发 `dsh-experimental-inspector` 的 source-frame 上限，**会导致 host 崩溃**。
2. **preset 改动不要热应用**（`plugin_manager set_bundle` 反复调用有崩溃风险）：
   改文件 → 重启 DSH → 验证。
3. `bin/sw` 必须保持：
   - Python 3.9 兼容（`from __future__ import annotations`，不用 3.10+ 语法在运行时求值）；
   - 零第三方依赖；
   - 每个子命令的 `--help` 可用。
4. **默认引擎一律 dsh**，不得自动升级到 codex/claude/opencode（只有显式 flag 才切换）。
5. 长命命令（`sw plan` / `sw review`）必须提供 `--bg`；前台阻塞是 bug。
6. 事件消费者（`sw agent`）必须幂等：首次启动 offset 定位到 registry 末尾，不回放历史。

## 本地验证

```bash
/usr/bin/python3 bin/sw --help                 # 3.9 兼容
python3 bin/sw doctor
python3 bin/sw models
rm -rf /tmp/swtest && mkdir /tmp/swtest
SW_HOME=/tmp/swtest python3 bin/sw run "创建 a.txt 内容 ok，只回复 DONE" \
  --cwd /tmp/swtest --verify "test -s a.txt" --timeout 200
```

## 发布

```bash
# 改 package.json version → CHANGELOG.md 记一条
git tag v1.0.0 && git push origin v1.0.0       # 触发 .github/workflows/release.yml
```
