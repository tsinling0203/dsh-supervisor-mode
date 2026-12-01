// Client 半：会话标题栏右侧的 Workers 入口（点击展开卡片浮层）。
// 数据来自 Host 拉起的 `sw serve` 的 /overview.json。
window.__ModuleLoader__.load({
  id: '@local/dsh-workers-panel',
  factory(require) {
    const React = require('react')
    const h = React.createElement
    const { useState, useEffect, useRef } = React

    const ENDPOINT = 'http://127.0.0.1:8766/overview.json'

    const T = {
      text: 'var(--dsw-alias-label-primary)',
      dim: 'var(--dsw-alias-label-secondary)',
      line: 'var(--dsw-alias-border-l1)',
      line2: 'var(--dsw-alias-border-l2)',
      surface: 'var(--dsw-alias-bg-layer-1)',
      surface2: 'var(--dsw-alias-bg-layer-2)',
      overlay: 'var(--dsw-alias-bg-overlay)',
      brand: 'var(--dsw-alias-brand-primary)',
      ok: 'var(--dsw-alias-state-success-primary)',
      bad: 'var(--dsw-alias-state-error-primary)',
      warn: 'var(--dsw-alias-state-warn-primary)',
      idle: 'var(--dsw-alias-state-idle-primary)',
    }
    const mono = 'ui-monospace, SFMono-Regular, "SF Mono", Menlo, monospace'

    function stateColor(job) {
      if (job.state === 'running') return job.alive === false ? T.warn : T.ok
      if (job.state === 'verified') return T.brand
      if (job.state === 'canceled' || job.outcome === 'canceled') return T.idle
      if (job.verdict === 'fail') return T.bad
      if (job.outcome && job.outcome !== 'ok') return T.bad
      return T.idle
    }

    function badge(text, color) {
      return h('span', {
        style: {
          fontFamily: mono, fontSize: 10, lineHeight: '16px', padding: '0 6px',
          borderRadius: 4, border: '1px solid ' + (color || T.line2),
          color: color || T.dim, whiteSpace: 'nowrap',
        },
      }, text)
    }

    const clock = (s) => String(Math.floor(s / 60)).padStart(2, '0') + ':' + String(s % 60).padStart(2, '0')

    function Row({ job }) {
      const color = stateColor(job)
      return h('div', {
        style: {
          display: 'flex', flexDirection: 'column', gap: 4, padding: '8px 10px 8px 12px',
          borderRadius: 8, background: T.surface2, border: '1px solid ' + T.line,
          borderLeft: '3px solid ' + color,
        },
      },
        h('div', { style: { display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' } },
          h('span', { style: { fontFamily: mono, fontSize: 11, color: T.text, fontWeight: 600 } }, job.job),
          badge(job.state + (job.alive === false ? ' · 进程已退' : ''), color),
          job.verdict ? badge('verify ' + job.verdict, job.verdict === 'pass' ? T.ok : T.bad) : null,
          job.unread ? badge('未读通知 ' + job.unread, T.warn) : null,
          job.pinned ? badge('已固定', T.dim) : null,
          job.confirmed ? badge('已确认', T.ok) : null,
          h('span', { style: { flex: 1 } }),
          h('span', { style: { fontFamily: mono, fontSize: 10, color: T.dim } },
            clock(job.secs) + ' · ' + job.mode + ' · ' + String(job.cwd || '').split('/').pop()),
        ),
        h('div', {
          style: {
            fontSize: 11, color: T.dim, display: '-webkit-box', WebkitLineClamp: 1,
            WebkitBoxOrient: 'vertical', overflow: 'hidden',
          },
        }, job.task || ''),
        h('div', { style: { fontFamily: mono, fontSize: 10, color: T.dim } },
          h('span', { style: { color: T.text, opacity: 0.75 } }, job.phase || '') + ' · ' + (job.last || '—')),
        job.logs && job.logs.length
          ? h('pre', {
            style: {
              margin: '2px 0 0', padding: '6px 8px', borderRadius: 6, background: T.surface,
              border: '1px solid ' + T.line, fontFamily: mono, fontSize: 10, lineHeight: 1.55,
              color: T.dim, maxHeight: 96, overflow: 'auto', whiteSpace: 'pre-wrap',
            },
          }, job.logs.slice(-6).join('\n'))
          : null,
      )
    }

    function WorkersEntry(props) {
      const sid = (props && (props.sessionId || (props.session && props.session.id))) || null
      const [probeSent] = useState(() => {
        try {
          const keys = Object.keys(props || {})
          fetch(ENDPOINT + '?probe=' + encodeURIComponent(keys.join(',')) , { cache: 'no-store' }).catch(() => {})
        } catch { /* ignore */ }
        return true
      })
      const [data, setData] = useState(null)
      const [err, setErr] = useState(null)
      const [open, setOpen] = useState(false)
      const [anchor, setAnchor] = useState(null)
      const btnRef = useRef(null)

      useEffect(() => {
        let alive = true
        const url = ENDPOINT + (sid ? '?owner=' + encodeURIComponent(sid) : '')
        const tick = () => {
          fetch(url, { cache: 'no-store' })
            .then((r) => r.json())
            .then((json) => { if (alive) { setData(json); setErr(null) } })
            .catch((e) => { if (alive) setErr(e && e.message ? e.message : String(e)) })
        }
        tick()
        const t = setInterval(tick, open ? 2000 : 5000)
        return () => { alive = false; clearInterval(t) }
      }, [open, sid])

      useEffect(() => {
        if (!open) return undefined
        const close = (e) => {
          const box = btnRef.current
          if (box && box.contains(e.target)) return
          if (e.target && e.target.closest && e.target.closest('[data-sw-popover]')) return
          setOpen(false)
        }
        const esc = (e) => { if (e.key === 'Escape') setOpen(false) }
        document.addEventListener('mousedown', close)
        document.addEventListener('keydown', esc)
        return () => {
          document.removeEventListener('mousedown', close)
          document.removeEventListener('keydown', esc)
        }
      }, [open])

      const counts = (data && data.counts) || { running: 0, verified: 0, failed: 0, total: 0 }
      const unread = (data && data.unread && data.unread.total) || 0
      const jobs = (data && data.jobs) || []
      const dot = counts.failed ? T.bad : counts.running ? T.ok : T.idle

      const toggle = () => {
        const box = btnRef.current
        if (box) {
          const r = box.getBoundingClientRect()
          setAnchor({ top: r.bottom + 8, right: Math.max(12, window.innerWidth - r.right) })
        }
        setOpen((v) => !v)
      }

      const button = h('button', {
        ref: btnRef,
        type: 'button',
        onClick: toggle,
        title: 'Workers',
        style: {
          display: 'inline-flex', alignItems: 'center', gap: 6, height: 26, padding: '0 9px',
          borderRadius: 7, background: open ? T.surface2 : 'transparent',
          border: '1px solid ' + (open ? T.line2 : 'transparent'), color: T.dim,
          font: 'inherit', fontSize: 11, cursor: 'pointer', whiteSpace: 'nowrap',
        },
      },
        h('span', { style: { width: 6, height: 6, borderRadius: '50%', background: dot, flex: 'none' } }),
        h('span', { style: { color: counts.running ? T.text : T.dim, fontWeight: 500 } }, 'Workers'),
        h('span', { style: { fontFamily: mono, fontSize: 10, color: T.dim } },
          counts.running + '/' + counts.total),
        counts.failed ? badge(String(counts.failed), T.bad) : null,
        unread ? badge(unread + ' 未读', T.warn) : null,
      )

      if (!open) return button

      const popover = h('div', {
        'data-sw-popover': 'workers',
        style: {
          position: 'fixed',
          top: (anchor && anchor.top) || 64,
          right: (anchor && anchor.right) || 16,
          width: 460,
          maxHeight: '70vh',
          overflow: 'auto',
          zIndex: 60,
          padding: 10,
          display: 'flex',
          flexDirection: 'column',
          gap: 6,
          borderRadius: 12,
          background: T.overlay,
          border: '1px solid ' + T.line2,
          boxShadow: '0 16px 40px rgba(0,0,0,.28)',
        },
      },
        h('div', {
          style: {
            display: 'flex', alignItems: 'center', gap: 6, padding: '2px 2px 6px',
            borderBottom: '1px solid ' + T.line,
          },
        },
          h('span', { style: { fontSize: 11, fontWeight: 600, color: T.text } }, 'Workers'),
          badge('running ' + counts.running, counts.running ? T.ok : T.idle),
          counts.failed ? badge('failed ' + counts.failed, T.bad) : null,
          badge('verified ' + counts.verified, T.brand),
          unread ? badge('未读通知 ' + unread, T.warn) : null,
          h('span', { style: { flex: 1 } }),
          h('span', { style: { fontFamily: mono, fontSize: 10, color: T.dim } },
            err ? '服务未启动：sw serve' : (data ? data.ts.slice(11, 19) : '…')),
        ),
        err
          ? h('div', { style: { fontFamily: mono, fontSize: 11, color: T.bad } },
            'overview 服务未启动：在终端跑 `sw serve`')
          : null,
        jobs.length
          ? jobs.slice(0, 30).map((j) => h(Row, { key: j.job, job: j }))
          : h('div', { style: { fontSize: 11, color: T.dim, padding: '10px 4px' } },
            '还没有 worker。派一个：sw run "<任务>" --cwd <项目> --verify "<gate>"'),
      )

      return h('span', { style: { display: 'inline-flex' } }, button, popover)
    }

    return {
      inject: ['slots'],
      apply(ctx) {
        ctx.slots.inject('conversation.session.header.utilities', () => ctx.slots.register({
          name: 'conversation.session.header.utilities',
          id: 'workers-panel',
          order: 30,
          label: 'Workers',
        }, WorkersEntry))
      },
    }
  },
})
