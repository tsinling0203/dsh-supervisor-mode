# Host 资产与服务生命周期

[English](host-lifecycle.en.md) · [安装](INSTALLATION.md) · [融合账本](integration-plan.md)

## 安装与升级

Host 默认安装 CLI、四份 overlay 和模型侧协议。资产按实际内容校验，不依赖文件大小或修改时间；每个文件先写临时文件、落盘，再原子替换。已有配置、任务、事件与通知保留。托管文件是符号链接或非常规文件时明确报错，不跟随覆盖。

`SW_HOME` 指定任务状态和公共 CLI 目录；未指定时使用 `$DSH_HOME/workers`，`DSH_HOME` 默认 `~/.dsh`。技能仍位于 `$DSH_HOME/skills/supervisor-worker`。Host、CLI 和手动安装脚本遵循相同的状态根选择。

自动安装还创建 `SW_HOME/runtimes/<内容摘要>/`，其中保存完整的 CLI、overlays 与协议快照。服务从该快照启动，之后安装公共 `sw` 不会改写正在运行的服务代码。并发安装使用独立暂存目录，复用前校验整个快照；损坏快照拒绝使用。旧快照暂不自动清理。

显式设置 `autoInstallAssets: false` 时，Host 使用已安装的 `SW_HOME/sw`；此模式要求使用者先安装资产，不创建快照。手动 `scripts/install.sh` 也逐文件原子更新并保留已有配置。

## 服务归属

Host 直接持有 `_serve` 的真实子进程，不再启动一个立即退出的 `serve` 启动器。只有 `/health.json` 返回相同的状态根、端口、CLI SHA-256 与 keepalive 设置，才认为服务可用。

- 自己启动的服务：插件清理时关闭生命周期管道，并终止该子进程；必要时仅对它升级为 KILL。
- 借用已有服务：清理时不终止它。手动 `sw serve` 启动的服务属于这种情况。
- 多个 Host：后启动者借用兼容服务。原所有者离开后，其他 Host 会重新探测并启动替代服务，可能有短暂中断；没有共享进程接管承诺。
- Host 进程突然退出：其生命周期管道关闭，所属服务自行退出。其他 Host 可以补位。
- 探测超时、格式错误或版本不同：报告不可确认或不兼容，不把网络错误当作服务死亡，也不杀占用端口的进程。

默认每两秒检查一次服务。高级配置 `checkInterval` 可设为 100–60000 毫秒；`keepalive: false` 禁止该服务的读请求拉起 patrol / agent。健康检查本身始终只读，不触发保活，也不逐次写访问日志。

**停用插件不会取消 worker，也不删除记录或安装资产。** worker、agent、patrol 与任务池都有独立生命周期；Host 清理只针对自己拥有的 HTTP 服务。需要停止调度、取消任务或停止其他守护进程时，分别使用对应 CLI。卸载脚本保留任务历史和运行时快照。

## 手动服务与排错

```bash
sw serve --port 8766
curl http://127.0.0.1:8766/health.json
sw serve --stop --instance <启动时返回的-instance>

# 诊断用：只读取记录，不拉起 patrol / agent
sw serve --port 8766 --no-keepalive
```

`serve.json` 记录实例 ID、真实 PID、进程启动标识、状态根、端口与代码摘要；`serve.pid` 仅保留兼容用途。每个状态根只允许一个服务，完整生命周期持有所有者锁。更换端口前须先停止该状态根原有服务。

`serve --stop` 在发信号前核对持久化记录、进程启动标识和健康响应。`--instance` 额外防止调用期间换了服务所有者。已退出的记录可清理；PID 被复用、标识未知或健康不匹配时拒绝发信号。

只有旧版 `serve.pid` 而没有可验证记录时，不会自动停止旧进程或覆盖其状态。先通过 `lsof -nP -iTCP:<端口> -sTCP:LISTEN`、进程命令与旧版日志确认归属，再用原启动方式停止并重启插件。不要直接删除活服务的记录绕过保护。

服务日志位于 `SW_HOME/serve.log`。HTTP 只监听回环地址，现有数据接口没有身份认证；健康校验用于版本与实例协调，不构成访问控制。

## agent / patrol 的归属与升级

两类独立守护进程均使用实例 ID、进程启动标识、CLI 摘要和就绪响应核实归属。`agent.daemon.json` / `patrol.daemon.json` 是归属记录，旧 `.pid` 仅为兼容副本；生命周期持有 `.owner.lock`，启动和停止由 `.start.lock` 串行化。并发的面板保活与 CLI 启动只会得到一个所有者，直接重复运行内部 `_loop` 也不能绕过锁。

每个进程在随机回环端口提供只读身份响应，端口保存在记录内；它不提供派发或取消接口。停止必须同时匹配记录、存活 PID 的启动标识、所有者锁与响应，且只向该 PID 发送 TERM。停止等待期间仍未确认退出时返回 `stopping` / exit 1，不启动替代进程。不会因身份请求失败就判死或重派业务任务。

```bash
sw agent status
sw patrol status
sw agent restart --instance <status中的实例ID>
sw patrol restart --instance <status中的实例ID>
sw agent stop --instance <实例ID>
sw patrol stop --instance <实例ID>
```

自动保活只复用相同代码版本。升级后发现已验证的旧版本时，`start` 拒绝静默替换；显式 `restart` 先停止该实例再启动当前版本，保留事件消费位置。agent 重启未指定间隔时沿用原间隔；显式 `start --interval` 修改已验证的同版本进程设置时会安全重启。patrol 的设置来自 config，启动时显式指定的间隔 / 阈值会持久化。

初次 agent 启动在发布就绪记录前将游标定位到历史末尾；重启保留已有游标，停机期间的新事件继续消费。patrol 按实际单调时间累计连续空闲一小时，随后退出并清理自己的记录。`status` 只读取最近 64 KiB 的日志尾部。

未知的旧 PID、复用 PID、损坏记录、未知启动标识或身份响应不匹配都阻止停止。已证明 PID 复用且所有者锁空闲的陈旧记录可在下一次启动时替换，原进程不会收到信号。只有旧 PID 的迁移仍需按上面的方式核实并停止原实例，不能把它当作安全归属证明。

面板保活结果写入 `serve.keepalive.json`，包括旧版本或不确定性错误。`dispatch` 已经启动 worker 后，巡检维护失败会通过返回值 `patrol_error` 报告，仍返回原 job，避免把监控故障变成重复派发。配置修改使用互斥与原子写入，损坏配置拒绝覆盖。

## 验证范围

`scripts/test-host.mjs` 用临时目录、真实 Node/Python 子进程验证并发安装、内容与权限修复、损坏快照、启动失败、借用、共享补位、崩溃恢复和停用保护。`scripts/test-service.py` 验证 CLI 的健康就绪、归属记录、PID 不确定性和状态根选择。均不重启用户的 DSH，也不热应用 preset。

`scripts/test-daemons.py` 覆盖并发启动、旧版本显式替换、消费位置保留、崩溃恢复、PID 复用、错误实例 / 健康响应、配置并发、巡检时间和派发后维护失败。另一次真实 ali DSF 任务在执行中重启 agent、关闭 Host，仍以首轮 verified / gate pass 完成，只产生一条完成通知；agent / patrol 独立存活并经核验停止。

随后在同一真实任务记录上，从先前的运行时快照启动旧版本 agent。当前 CLI 拒绝自动复用，再通过带实例 ID 的 restart 升级，保留自定义 0.2 秒间隔与原游标；原验收凭据仍有效，任务仍为一轮、完成通知仍为一条。

2026-12-02 的原生 ali DSF 检查使用临时 Host 上下文与真实 Node / Python / DSH 进程：服务就绪后启动 worker，在其 running 阶段清理 Host，HTTP 服务退出而 worker 继续生成 `host-worker.txt=ok`，以退出码 0、首轮 verified / gate pass 完成。真实 DSH 插件启停和面板行为仍须结合最终宿主联调确认，不能用临时上下文测试替代这部分证据。
