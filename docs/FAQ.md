# FAQ

**中文** · [English](FAQ.en.md)

**它和直接用 subagent 有什么区别？**
subagent 是同进程子会话，省事但共享宿主：卡死会拖住主会话、上下文无法独立审计、没有独立 cwd/进程。
监督模式的 worker 是**独立进程 + 独立会话**：可以 kill、可以并行、会话日志是独立文件、验收证据落盘。

**为什么主会话里要 `run_in_background: true`？**
`sw run` 是前台阻塞进程。放进 DSH 后台任务后，它才成为 DSH 的 job —— 面板可见、完成自动通知。
直接前台调等于把对话锁住。

**`sw dispatch` 和 `sw run` 怎么选？**
- `sw run`：默认。走 DSH job，可见、可通知、关掉会话即停。
- `sw dispatch`：detached，关掉会话仍继续；但**不在面板、不会自动通知**，必须自己挂 `sw wait` 唤醒器。

**为什么 worker 默认都是 dsh，不自动用 codex？**
codex 判断力强但贵且慢（gpt-6.1-sol 单轮输入 20–60k token）。默认 dsh 最省；
需要更强时显式 `--agent codex`，规划/审查用 `sw plan` / `sw review`（默认 dsh，只读，使用 `--bg`）。

**gate 写什么？**
可复跑的判定命令，不是描述。好例子：
`pytest -q`、`pnpm test -- date`、`bash tests/smoke.sh`、`test -s dist/app.js && grep -q 'export' dist/app.js`。
必要时配 `--expect "dist/*.js"` 检查产物。

**gate 过了但结果还是不对怎么办？**
加 `sw review <job> --bg`（codex 只读审查），它会给出 `VERDICT: PASS/FAIL` 与证据。
gate 管“跑得过”，review 管“对不对”。

**worker 跑偏了（改了不该改的）？**
先 `sw log <job> -n 60` 看它动了什么；必要时 `git -C <cwd> status` 回滚。
下次把边界写进任务书：“只改 A 和 B，不要碰 src/ 以外的文件，不要 git commit”。

**能并行几个？**
实践 ≤4。每个 worker 是完整模型会话，成本与并发线性相关；用 `sw ps` 保持个位数活跃。

**job 一直显示 running，但进程没了？**
`sw reap`（`patrol` 每 120s 会自动做）；根因通常是 watcher/子进程句柄问题，已在 1.0.0 修掉。

**通知很多，看不过来？**
`sw inbox --mode followup --ack` 一次消费；或 `sw config set pipeline.autoReview false` 减少自动动作。
面板里的“未读”是按会话统计的，不会串到别人。

**能在手机端用吗？**
可以。这套本来就是短回合 + 异步：派发后回一行就结束本轮，worker 完成会把你叫醒。
（配合 DSH 的消息通道，比如 QQ bot 插件，手机上派活/收验收结论很顺。）

**默认用哪个模型？**
`deepseek-v4.1-flash`（opencode-go 线路，`reasoningEffort: high`）。想换：`--model <id>`
（如 `--model deepseek-flash --provider deepseek` 走官方线路），或 `--provider qwen|opencode|deepseek` 换线路。

**为什么 opencode / agy 要加特殊参数？**
两者都有"当前项目/服务目录"的概念：`opencode run` 默认连后台 server，工具会在 **server 启动的目录**里执行；
`agy` 默认复用**上一个项目**。所以 sw 固定加 `opencode --standalone` 和 `agy --new-project`，
并把 `PWD` 指向 worker cwd——否则文件会写到别的仓库里（我们踩过，实测确认）。

**会不会很贵？**
取决于步数与引擎。实测：小任务 dsh-fast 5s、opencode 6s、codex 20–75s；
真实长任务 40–58 步 / 9–11 分钟，prompt 缓存命中 94.7%–97.4%。
省钱的三个杠杆：默认走 dsh、任务书给导航（少探索步）、失败用 `sw continue` 而不是重派。
