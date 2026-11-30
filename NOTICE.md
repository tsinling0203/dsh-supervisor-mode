# NOTICE

## 本仓库包含的东西

- `bin/sw` —— 单文件 Python CLI（标准库，零第三方依赖），MIT。
- `lib/index.js`、`client.js` —— DeepSeek Harness 的 Host / Client 插件半，MIT。
- `cordis.patch.yml` —— bundle patch（Host 行 + agent preset 声明）。
- `overlays/*.yml` —— worker 的 profile overlay（模型 / provider / 工具集）。
- `skills/supervisor-worker/` —— 模型侧协议说明（SKILL.md + reference.md）。

## 第三方

- 运行需要 **DeepSeek Harness（DSH）**：https://github.com/deepseek-ai
  本仓库不含 DSH 任何代码，只通过其公开插件 / preset / 工具接口工作。
- 可选引擎：**codex**（OpenAI Codex CLI）、**opencode**、**claude**（Claude CLI）。
  均以用户本机已安装的命令行程序形式被调用，本仓库不打包、不修改它们。
- 截图中的界面元素属于 DSH 本体。

## 商标

DeepSeek、DeepSeek Harness、DSH、Codex、OpenCode、Claude 等名称归各自所有者。
本项目与上述公司无隶属关系。
