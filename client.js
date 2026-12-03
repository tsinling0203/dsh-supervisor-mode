// Workers workbench: authenticated reads and explicit, durable background actions.
window.__ModuleLoader__.load({
  id: 'dsh-supervisor-mode',
  factory(require) {
    const React = require('react')
    const h = React.createElement
    const { useState, useEffect, useRef } = React
    let read, act
    const T = {
      text: 'var(--dsw-alias-label-primary, #e3e8ef)', dim: 'var(--dsw-alias-label-secondary, #a2aec0)',
      line: 'var(--dsw-alias-border-l1, #303948)', surface: 'var(--dsw-alias-bg-layer-1, #141923)',
      surface2: 'var(--dsw-alias-bg-layer-2, #1c2330)', overlay: 'var(--dsw-alias-bg-overlay, #111722)',
      ok: 'var(--dsw-alias-state-success-primary, #8adeb1)', bad: 'var(--dsw-alias-state-error-primary, #ff938c)',
      warn: 'var(--dsw-alias-state-warn-primary, #e9c574)',
    }
    const mono = 'ui-monospace, SFMono-Regular, Menlo, monospace'
    const control = { background: T.surface2, border: '1px solid ' + T.line, color: T.text, borderRadius: 5, padding: '4px 8px', cursor: 'pointer', font: 'inherit' }
    const pre = { fontFamily: mono, fontSize: 11, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', background: T.surface, padding: 8, maxHeight: 260, overflow: 'auto', borderRadius: 6 }
    const line = { display: 'flex', gap: 6, alignItems: 'center', flexWrap: 'wrap' }
    const button = (label, onClick, extra = {}) => h('button', { type: 'button', style: control, onClick, ...extra }, label)
    const badge = (text, color = T.dim) => h('span', { style: { color, fontFamily: mono, fontSize: 10, border: '1px solid ' + T.line, borderRadius: 4, padding: '1px 5px' } }, text)
    const clock = s => Number.isFinite(s) && s >= 0 ? `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}` : '耗时未知'
    const verdictColor = value => value === 'pass' ? T.ok : value === 'fail' || value === 'error' ? T.bad : T.warn
    function stateColor(job) {
      if (job.completion_uncertain || job.alive === false && job.state === 'running') return T.warn
      if (job.verdict === 'fail' || job.review === 'fail' || ['failed', 'error', 'timeout', 'stalled'].includes(job.outcome)) return T.bad
      return job.state === 'verified' ? T.ok : T.dim
    }
    async function request(path, params, signal) {
      if (!read) throw new Error('DSH Connection 尚未就绪')
      const resource = { '/overview.json': 'overview', '/job.json': 'job', '/events.json': 'events' }[path]
      const response = await read(resource, params, signal)
      if (!response.ok) throw new Error(response.error && response.error.message || 'Host 读取失败')
      const data = response.value
      if (!data || data.error) throw new Error(data && data.error || 'Host 返回空记录')
      if (path === '/overview.json' && (!data.ok || !data.counts || !Array.isArray(data.jobs) || !data.page || !data.unread)) throw new Error('服务响应版本不匹配，请更新并重启 sw serve')
      if (path === '/job.json' && (!data.commands || typeof data.commands !== 'object')) throw new Error('任务证据响应格式错误')
      if (path === '/events.json' && (!Array.isArray(data.events) || !Number.isInteger(data.cursor))) throw new Error('事件响应格式错误')
      return data
    }
    // One outstanding request; cleanup aborts both fetch and timeout. Polling
    // never lets a slow previous response overwrite newer scope/page state.
    function useResource(path, params, interval = 0) {
      const [state, setState] = useState({ data: null, error: null, loading: true })
      const [revision, setRevision] = useState(0)
      const key = JSON.stringify(params)
      const source = useRef(path + '|' + key)
      useEffect(() => {
        let alive = true, timer, controller, deadline
        const changed = source.current !== path + '|' + key
        source.current = path + '|' + key
        setState(old => changed ? { data: null, error: null, loading: true } : { ...old, error: null, loading: !old.data })
        async function tick() {
          controller = new AbortController()
          deadline = setTimeout(() => controller.abort(), 10000)
          try {
            const data = await request(path, JSON.parse(key), controller.signal)
            if (alive) setState({ data, error: null, loading: false })
          } catch (error) {
            if (alive) setState(old => ({ ...old, error: error.name === 'AbortError' ? '请求超时' : String(error.message || error), loading: false }))
          } finally {
            clearTimeout(deadline)
            if (alive && interval) timer = setTimeout(tick, interval)
          }
        }
        tick()
        return () => { alive = false; clearTimeout(timer); clearTimeout(deadline); if (controller) controller.abort() }
      }, [path, key, interval, revision])
      return { ...state, refresh: () => setRevision(n => n + 1) }
    }
    function ResourceError({ error }) {
      return error ? h('p', { role: 'alert', style: { color: T.bad, overflowWrap: 'anywhere' } }, '读取失败：', error, '。检查 DSH Host 服务；此处显示的旧数据可能已过期。') : null
    }
    function Evidence({ job, owner, onChange }) {
      const [tab, setTab] = useState('result')
      const [round, setRound] = useState('')
      const [cursor, setCursor] = useState('first')
      const [previous, setPrevious] = useState([])
      return h('section', { 'aria-label': job.job + ' 详情', style: { borderTop: '1px solid ' + T.line, paddingTop: 8 } },
        h('div', { style: line }, button('结果与验收', () => setTab('result'), { 'aria-pressed': tab === 'result' }), button('生命周期事件', () => setTab('events'), { 'aria-pressed': tab === 'events' })),
        tab === 'result' ? h('div', null,
          h('label', null, '轮次（空为当前） ', h('input', { type: 'number', min: 1, max: job.rounds || undefined, value: round, style: { ...control, width: 90, marginTop: 8 }, onChange: e => setRound(e.target.value), 'aria-label': '查看轮次' })),
          h(Result, { key: round, job: job.job, owner, round, onChange }))
          : h(Events, { key: String(cursor), job: job.job, owner, cursor, previous,
            next: next => { setPrevious(old => [...old, cursor]); setCursor(next) },
            back: () => { setCursor(previous[previous.length - 1]); setPrevious(old => old.slice(0, -1)) } }))
    }
    function Result({ job, owner, round, onChange }) {
      const resource = useResource('/job.json', { job, owner, round: round || null }, 3000)
      const data = resource.data
      const execution = data && data.execution
      return h('div', null,
        h(ResourceError, { error: resource.error }),
        resource.loading ? h('p', { role: 'status' }, '正在读取执行证据…') : null,
        data ? h('div', null,
          h('p', { style: line }, badge('轮次 ' + (data.round || '未启动')),
            badge('实际退出 ' + (execution && Number.isInteger(execution.exit) ? execution.exit : 'unknown'), execution && execution.exit === 0 ? T.ok : T.warn),
            badge('证据 ' + (execution && execution.source || 'missing'))),
          data.queue ? h('p', null, '任务池：', data.queue.state, ' · ', data.queue.reason || '无阻断原因') : null,
          h('p', { style: { color: T.dim, overflowWrap: 'anywhere' } }, '目录：', data.cwd || 'unknown', ' · 会话：', data.session || 'unknown'),
          h('pre', { style: pre }, JSON.stringify({ verification: data.verification, review: data.review, report: data.report, pending: data.pending }, null, 2)),
          h(Actions, { key: data.round, job, controls: data.controls, refresh: () => { resource.refresh(); onChange && onChange() } }),
          h('p', { style: { color: T.dim } }, '也可在终端执行；复验或恢复不会由面板自动发起：'),
          h('pre', { style: pre }, Object.values(data.commands).join('\n')),
          button('重新读取证据', resource.refresh)) : null)
    }
    function Actions({ job, controls, refresh }) {
      const [selected, setSelected] = useState(null)
      const [message, setMessage] = useState('')
      const [status, setStatus] = useState(null)
      const [busy, setBusy] = useState(false)
      const flight = useRef(false), retry = useRef(null), accepted = useRef(null), mounted = useRef(true), controller = useRef(null)
      useEffect(() => { mounted.current = true; return () => { mounted.current = false; controller.current && controller.current.abort() } }, [])
      if (!controls) return h('p', { style: { color: T.dim } }, '历史轮次只读；切回当前轮次后可操作。')
      const labels = { cancel: '取消任务', continue: '续跑', verify: '重新验收', review: '发起审查', ack: '确认本任务通知' }
      const descriptions = { cancel: '将停止此任务当前的 worker。', continue: '将创建新轮次，并沿原生会话续跑；任务池任务重新排队。', verify: '将在后台执行任务已保存的验收命令。', review: '将在后台启动只读模型审查，使用现有 DSH 配置和额度。', ack: '只将本次展示的本任务通知标为已读，不代表验收通过。' }
      async function submit() {
        if (flight.current || !selected || selected === 'continue' && !message.trim()) return
        flight.current = true; setBusy(true); setStatus(null)
        const payload = { action: selected, job, owner: controls.owner, token: controls.token }
        if (selected === 'continue') payload.message = message.trim()
        if (selected === 'ack') payload.notice_ids = controls.notice_ids
        const signature = JSON.stringify(payload)
        if (!retry.current) retry.current = { signature, payload: { ...payload, id: window.crypto.randomUUID() } }
        controller.current = new AbortController()
        const timer = setTimeout(() => controller.current.abort(), 15000)
        try {
          const response = await act(retry.current.payload, controller.current.signal)
          if (!response.ok) throw new Error(response.error && response.error.message || '操作提交失败')
          if (mounted.current) { accepted.current = response.value; setStatus({ error: false, text: '操作已提交，结果见上方状态。' }); setSelected(null); retry.current = null; refresh() }
        } catch (error) {
          if (mounted.current) setStatus({ error: true, text: (error.name === 'AbortError' ? '请求超时，操作可能已登记' : String(error.message || error)) + '。可先刷新核对；重试会沿用同一请求 ID。' })
        } finally {
          clearTimeout(timer); flight.current = false
          if (mounted.current) setBusy(false)
        }
      }
      const operation = accepted.current && (!controls.operation || controls.operation.id !== accepted.current.id) ? accepted.current : controls.operation
      const executing = operation && ['accepted', 'running'].includes(operation.state)
      return h('section', { 'aria-label': '任务操作', style: { borderTop: '1px solid ' + T.line, paddingTop: 8 } },
        h('div', { style: line }, ...Object.entries(labels).map(([action, label]) => button(label, () => { retry.current = null; setSelected(action); setStatus(null) }, { disabled: busy || executing && !['cancel', 'ack'].includes(action) || !controls.available[action], 'aria-pressed': selected === action }))),
        operation ? h('p', { role: 'status', style: { color: operation.state === 'error' || operation.exit ? T.bad : T.dim, overflowWrap: 'anywhere' } },
          (labels[operation.action] || operation.action) + ' · ' + ({ accepted: '已登记', running: '后台执行中', complete: operation.exit ? '执行完成 · 未通过' : '执行完成', error: '操作失败', uncertain: '结果不确定' }[operation.state] || operation.state), operation.error ? ' · ' + operation.error : '') : null,
        selected ? h('div', null,
          h('p', null, descriptions[selected], selected === 'ack' ? ' 本次 ' + controls.notice_ids.length + ' 条。' : ''),
          selected === 'continue' ? h('textarea', { value: message, maxLength: 4000, rows: 3, 'aria-label': '续跑要求', style: { ...control, boxSizing: 'border-box', width: '100%' }, onChange: e => { setMessage(e.target.value); retry.current = null } }) : null,
          h('div', { style: line }, button(busy ? '正在提交…' : selected === 'ack' ? '标记为已读' : '确认' + labels[selected], submit, { disabled: busy || selected === 'continue' && !message.trim() }), button('返回', () => setSelected(null), { disabled: busy }))) : null,
        status ? h('p', { role: status.error ? 'alert' : 'status', style: { color: status.error ? T.bad : T.ok, overflowWrap: 'anywhere' } }, status.text) : null)
    }
    function Events({ job, owner, cursor, previous, next, back }) {
      const resource = useResource('/events.json', { job, owner, cursor, limit: 50 })
      const data = resource.data
      return h('div', null, h(ResourceError, { error: resource.error }),
        resource.loading ? h('p', { role: 'status' }, '正在读取可用历史…') : null,
        data ? h('div', null,
          h('pre', { style: pre }, data.events.length ? data.events.map(event => JSON.stringify(event)).join('\n') : '本次扫描范围内没有此任务的事件'),
          h('p', { style: { color: T.dim } }, `扫描至 ${data.cursor} / ${data.end_cursor} 字节；可用起点 ${data.first_cursor}`),
          h('div', { style: line }, button('上一页事件', back, { disabled: !previous.length }), button('下一页事件', () => next(data.cursor), { disabled: !data.has_more }))) : null)
    }
    function Row({ job, owner, onChange }) {
      const [expanded, setExpanded] = useState(false)
      const color = stateColor(job)
      return h('article', { 'data-job': job.job, style: { padding: 10, marginBottom: 8, borderRadius: 8, border: '1px solid ' + T.line, borderLeft: '3px solid ' + color, background: T.surface2, overflowWrap: 'anywhere' } },
        h('div', { style: line }, h('strong', { style: { fontFamily: mono } }, job.job), badge(job.state, color),
          job.state === 'running' && job.alive === false ? badge('进程已退出 · 待核实', T.warn) : null,
          job.completion_uncertain ? badge('完成状态 unknown', T.warn) : null,
          job.verdict ? badge('verify ' + job.verdict, verdictColor(job.verdict)) : null,
          job.review ? badge('review ' + job.review, verdictColor(job.review)) : null,
          job.unread ? badge('未读 ' + job.unread, T.warn) : null,
          job.pinned ? badge('已固定') : null, job.confirmed ? badge('已确认', T.ok) : null),
        h('p', { style: { margin: '6px 0' } }, job.task || '未提供任务描述'),
        h('p', { style: { color: T.dim, fontFamily: mono, fontSize: 10, margin: '6px 0' } }, clock(job.secs), ' · ', job.agent || 'unknown', ' · ', job.mode || 'dispatch', ' · ', String(job.cwd || '目录未知').split('/').pop(), ' · ', job.owner || '归属未知'),
        h('div', { style: { fontFamily: mono, fontSize: 11 } }, h('span', { style: { color: T.dim } }, job.phase || '阶段未知'), ' · ', job.last || '—'),
        job.queue ? h('p', { style: { color: T.dim } }, job.queue.priority, ' · admission ', job.queue.admission || '未准入', ' · 依赖 ', (job.queue.depends_on || []).join(', ') || '无') : null,
        job.pending && job.pending.length ? h('p', { style: { color: T.dim } }, '执行 / 收尾中：', job.pending.map(key => ({ worker_pending: 'worker', verification_pending: '验收', review_pending: '审查' })[key] || key).join('、')) : null,
        job.logs && job.logs.length ? h('pre', { style: { ...pre, maxHeight: 96 } }, job.logs.slice(-6).join('\n')) : null,
        button(expanded ? '收起详情' : '查看证据与事件', () => setExpanded(old => !old), { 'aria-expanded': expanded }),
        expanded ? h(Evidence, { job, owner, onChange }) : null)
    }
    function Workbench({ owner, open, onToggle, btnRef, anchor, scopeControl }) {
      const [cursor, setCursor] = useState(null)
      const [previous, setPrevious] = useState([])
      const resource = useResource('/overview.json', { owner, cursor, limit: 20 }, open ? 3000 : 8000)
      const data = resource.data
      const counts = data && data.counts
      const toolbar = h('button', { ref: btnRef, type: 'button', onClick: onToggle, title: 'Workers', 'aria-expanded': open, 'aria-controls': 'sw-workbench', style: { ...control, height: 28 } },
        'Workers ', counts ? `${counts.running}/${counts.total}` : '…',
        counts && counts.failed ? badge('失败 ' + counts.failed, T.bad) : null,
        data && data.unread.total ? badge('未读 ' + data.unread.total, T.warn) : null,
        resource.error ? ' · 连接异常' : '')
      if (!open) return toolbar
      return h('span', { style: { display: 'inline-flex' } }, toolbar,
        h('section', { id: 'sw-workbench', 'data-sw-popover': 'workers', 'aria-label': 'Workers 工作台', style: {
          position: 'fixed', top: anchor ? anchor.top : 64, right: anchor ? anchor.right : 12,
          width: 'min(560px, calc(100vw - 24px))', maxHeight: `min(75vh, calc(100vh - ${(anchor ? anchor.top : 64) + 12}px))`, overflow: 'auto', boxSizing: 'border-box',
          zIndex: 60, padding: 12, display: 'flex', flexDirection: 'column', gap: 8, color: T.text, background: T.overlay, border: '1px solid ' + T.line, borderRadius: 12, boxShadow: '0 16px 40px #0005', fontSize: 12,
        } },
        h('header', { style: line }, h('strong', null, 'Workers'), scopeControl, button('关闭', onToggle)),
        h('p', { style: { margin: 0, color: T.dim } }, owner ? '当前会话：' + owner : '全部会话 · 本机任务'),
        h(ResourceError, { error: resource.error }),
        resource.loading ? h('p', { role: 'status' }, '正在连接任务记录…') : null,
        data ? h('div', null,
          h('div', { style: line }, badge('全部 ' + counts.total), badge('运行 ' + counts.running), badge('排队 ' + counts.queued), badge('验收通过 ' + counts.verified, T.ok), badge('失败 ' + counts.failed, counts.failed ? T.bad : T.dim), counts.uncertain ? badge('unknown ' + counts.uncertain, T.warn) : null),
          h('p', { style: { color: T.dim } }, '未读通知 ', data.unread.total, ' · Token unknown · 费用 unknown'),
          h('p', { style: { color: T.dim } }, '记录时间 ', String(data.ts || 'unknown'), ' · 本页 ', data.jobs.length, ' 项'),
          data.jobs.length ? data.jobs.map(job => h(Row, { key: job.job, job, owner, onChange: resource.refresh })) : h('p', null, '此范围内还没有 worker。'),
          h('nav', { 'aria-label': '任务分页', style: { ...line, marginTop: 10 } },
            button('最新任务', () => { setCursor(null); setPrevious([]); resource.refresh() }),
            button('上一页任务', () => { setCursor(previous[previous.length - 1]); setPrevious(old => old.slice(0, -1)) }, { disabled: !previous.length }),
            button('下一页任务', () => { setPrevious(old => [...old, cursor]); setCursor(data.page.next_cursor) }, { disabled: !data.page.has_more }))) : null))
    }
    function WorkersEntry(props) {
      const sid = props && (props.sessionId || props.session && (props.session.id || props.session.sessionId)) || null
      const [open, setOpen] = useState(false)
      const [global, setGlobal] = useState(false)
      const [anchor, setAnchor] = useState(null)
      const btnRef = useRef(null)
      const owner = global ? null : sid
      const toggle = () => {
        if (btnRef.current) {
          const r = btnRef.current.getBoundingClientRect()
          setAnchor({ top: Math.min(r.bottom + 8, Math.max(12, window.innerHeight - 180)),
            right: Math.min(Math.max(12, window.innerWidth - r.right), Math.max(12, window.innerWidth - Math.min(560, window.innerWidth - 24) - 12)) })
        }
        setOpen(old => !old)
      }
      useEffect(() => {
        if (!open) return undefined
        const close = e => {
          if (btnRef.current && btnRef.current.contains(e.target)) return
          if (e.target && e.target.closest && e.target.closest('[data-sw-popover]')) return
          setOpen(false)
        }
        const esc = e => { if (e.key === 'Escape') setOpen(false) }
        const resize = () => setAnchor(null)
        window.addEventListener('resize', resize)
        document.addEventListener('mousedown', close); document.addEventListener('keydown', esc)
        return () => { window.removeEventListener('resize', resize); document.removeEventListener('mousedown', close); document.removeEventListener('keydown', esc) }
      }, [open])
      return h(Workbench, { key: owner || '__all__', owner, open, onToggle: toggle, btnRef, anchor,
        scopeControl: sid ? button(global ? '切回当前会话' : '查看全部会话', () => setGlobal(old => !old)) : badge('未收到会话 ID；全局视图', T.warn) })
    }
    return {
      inject: ['slots', 'connection'],
      apply(ctx) {
        read = (resource, params, signal) => ctx.connection.rpc.call('/api', 'dsh-supervisor/read', { resource, params }, signal)
        act = (payload, signal) => ctx.connection.rpc.call('/api', 'dsh-supervisor/action', payload, signal)
        ctx.slots.inject('conversation.session.header.utilities', () => ctx.slots.register({
          name: 'conversation.session.header.utilities', id: 'workers-panel', order: 30, label: 'Workers',
        }, WorkersEntry))
      },
    }
  },
})
