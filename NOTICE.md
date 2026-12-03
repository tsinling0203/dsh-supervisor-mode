# NOTICE

## 本仓库包含的东西

- `bin/sw` —— 单文件 Python CLI（标准库，零第三方依赖），MIT。
- `lib/index.js`、`client.js` —— DeepSeek Harness 的 Host / Client 插件半，MIT。
- `cordis.patch.yml` —— bundle patch（Host 行 + agent preset 声明）。
- `overlays/*.yml` —— worker 的 profile overlay（模型 / provider / 工具集）。
- `skills/supervisor-worker/` —— 模型侧协议说明（SKILL.md + reference.md）。

## 第三方

- 本次 CLI 可靠性改进参考了以下 MIT 项目的设计，并按本项目的 Python 标准库约束重新实现：
  - [qiqll/dsh-task-suite](https://github.com/qiqll/dsh-task-suite/tree/15f3e1af1f49db94a3fa22ed971b1bbd74d81ed5)：
    `lib/verify.js`、`lib/accept.js`、`lib/filesnapshot.js` 的测试改弱审计、基线比较、文件快照与显式恢复思路。
  - [Chenpi-Sakura/harness-supervisor](https://github.com/Chenpi-Sakura/harness-supervisor/tree/b67ab392e5e8a08f46d4d727a2aaa2708772d5e7)：
    `src/store.ts`、`src/supervisor.ts`、`src/util/process.ts`、`src/dsh-host-lifecycle.ts` 的事件恢复、请求幂等、通知确认、记录维护、进程身份与宿主生命周期思路；`packages/dsh-plugin/src/bridge.js`、`client.cjs` 的 Connection 认证路由与当前 Host 读取思路。
  本仓库不引入这两个项目的运行依赖。上游版权与共同的 MIT 许可文本保留如下。
- 运行需要 **DeepSeek Harness（DSH）**：https://github.com/deepseek-ai
  本仓库不含 DSH 任何代码，只通过其公开插件 / preset / 工具接口工作。
- 可选引擎：**codex**（OpenAI Codex CLI）、**opencode**、**claude**（Claude CLI）。
  均以用户本机已安装的命令行程序形式被调用，本仓库不打包、不修改它们。
- 截图中的界面元素属于 DSH 本体。

## 商标

DeepSeek、DeepSeek Harness、DSH、Codex、OpenCode、Claude 等名称归各自所有者。
本项目与上述公司无隶属关系。

## 参考项目许可（MIT）

```text
Copyright (c) 2026 qiqll
Copyright (c) 2026 Harness Supervisor contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
