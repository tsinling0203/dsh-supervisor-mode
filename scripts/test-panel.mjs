// Component behavior without installing any production/runtime dependencies.
// Real React/browser rendering is verified separately with the HTTP fixture.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import vm from 'node:vm'

const source = readFileSync(new URL('../client.js', import.meta.url), 'utf8')
function fixture(fetch = () => { throw new Error('unexpected request') }, action = () => { throw new Error('unexpected action') }) {
  let Entry, active
  const timers = new Map(), events = new Map()
  let serial = 0
  const React = {
    createElement: (type, props, ...children) => ({ type, props: props || {}, children: children.flat(Infinity) }),
    useState: initial => {
      const index = active.index++
      const value = index < active.values.length ? active.values[index] : typeof initial === 'function' ? initial() : initial
      const target = active
      return [value, update => target.updates.push({ index, update })]
    },
    useEffect: (effect, deps) => active.effects.push({ effect, deps }),
    useRef: value => ({ current: value }),
  }
  const ctx = { connection: { rpc: { call: async (channel, method, payload, signal) => {
    assert.equal(channel, '/api')
    if (method === 'dsh-supervisor/action') return action(payload, { signal })
    assert.equal(method, 'dsh-supervisor/read')
    const response = await fetch(payload, { signal })
    const value = await response.json()
    return response.ok ? { ok: true, value } : { ok: false, error: { message: value.error || `HTTP ${response.status}` } }
  } } }, slots: {
    inject: (slot, register) => { assert.equal(slot, 'conversation.session.header.utilities'); register() },
    register: (options, component) => { Entry = component; return component },
  } }
  const context = {
    document: { addEventListener: (name, fn) => events.set(name, fn), removeEventListener: name => events.delete(name) },
    window: { addEventListener: (name, fn) => events.set(name, fn), removeEventListener: name => events.delete(name), crypto: { randomUUID: () => 'test-request-' + ++serial }, __ModuleLoader__: { load: definition => { assert.equal(definition.id, JSON.parse(readFileSync(new URL('../package.json', import.meta.url))).name); definition.factory(name => { assert.equal(name, 'react'); return React }).apply(ctx) } } },
    URL, AbortController, fetch,
    setTimeout: (fn, delay) => { const id = ++serial; timers.set(id, { fn, delay }); return id },
    clearTimeout: id => timers.delete(id),
  }
  vm.runInNewContext(source, context)
  function render(Type, props = {}, values = []) {
    active = { values, index: 0, effects: [], updates: [] }
    const tree = Type(props)
    return { tree, ...active }
  }
  const entry = (props = {}, values = []) => render(Entry, props, values)
  const workbench = (data, error = null) => {
    const node = entry({ sessionId: 'mine' }).tree
    return render(node.type, { ...node.props, open: true }, [null, [], { data, error, loading: false }, 0])
  }
  return { Entry, entry, render, workbench, timers, events }
}
function nodes(tree) { return tree && typeof tree === 'object' ? [tree, ...tree.children.flatMap(nodes)] : [] }
function text(tree) { return tree && typeof tree === 'object' ? tree.children.map(text).join('') : tree == null || tree === false ? '' : String(tree) }
const data = jobs => ({ ok: true, ts: '2026-12-03', counts: { running: 0, total: 51, queued: 1, verified: 1, failed: 0 }, unread: { total: 2 }, page: { has_more: true, next_cursor: 'next' }, jobs })
function row(f, job, expanded = false) {
  const work = f.workbench(data([job]))
  const node = nodes(work.tree).find(x => x.type.name === 'Row')
  return f.render(node.type, node.props, [expanded])
}

test('registration has no debug/probe request and scopes by exact session', () => {
  const f = fixture()
  const a = f.entry({ sessionId: 'owner' }).tree
  const b = f.entry({ session: { id: 'long-owner' } }).tree
  assert.equal(a.props.owner, 'owner'); assert.equal(b.props.owner, 'long-owner')
  assert.notEqual(a.props.key, b.props.key)
  const all = f.entry({ sessionId: 'owner' }, [false, true, null]).tree
  assert.equal(all.props.owner, null)
})

test('row phase remains a React child and never stringifies an element', () => {
  const f = fixture()
  const tree = row(f, { job: 'j', state: 'running', phase: 'tool', last: 'working', secs: null }).tree
  assert.match(text(tree), /tool · working/)
  assert.doesNotMatch(text(tree), /\[object Object\]|NaN/)
  assert.match(text(tree), /耗时未知/)
})

test('collapsed entry retains unread/failure indicators and rows explain lost processes', () => {
  const f = fixture()
  const snapshot = data([]); snapshot.counts.failed = 2
  const entry = f.entry({ sessionId: 'mine' }).tree
  const closed = f.render(entry.type, entry.props, [null, [], { data: snapshot, loading: false, error: null }, 0]).tree
  assert.match(text(closed), /失败 2/); assert.match(text(closed), /未读 2/)
  const tree = row(f, { job: 'j', state: 'running', alive: false, pending: ['worker_pending'], cwd: '/project', mode: 'run' }).tree
  assert.match(text(tree), /进程已退出 · 待核实/)
  assert.match(text(tree), /run · project/)
  assert.doesNotMatch(text(tree), /worker_pending/)
})

test('unknown completion/verdict and review errors have distinct warning/error colors', () => {
  const f = fixture()
  const unknown = row(f, { job: 'j', state: 'verified', completion_uncertain: true, verdict: 'unknown' }).tree
  const failed = row(f, { job: 'j', state: 'verified', verdict: 'fail' }).tree
  assert.match(text(unknown), /完成状态 unknown/)
  assert.notEqual(unknown.props.style.borderLeft, failed.props.style.borderLeft)
})

test('paging uses server cursor and total rather than truncating to 30 rows', () => {
  const f = fixture()
  const result = f.workbench(data(Array.from({ length: 40 }, (_, n) => ({ job: 'j' + n }))))
  assert.equal(nodes(result.tree).filter(x => x.type.name === 'Row').length, 40)
  assert.match(text(result.tree), /全部 51/)
  const next = nodes(result.tree).find(x => x.type === 'button' && text(x) === '下一页任务')
  assert.equal(next.props.disabled, false); next.props.onClick()
  assert.equal(result.updates.find(x => x.index === 0).update, 'next')
  assert.match(text(result.tree), /Token unknown · 费用 unknown/)
})

test('connection errors remain visible beside stale records', () => {
  const f = fixture()
  const tree = f.workbench(data([]), 'HTTP 500').tree
  const alert = nodes(tree).find(x => x.type.name === 'ResourceError')
  assert.equal(alert.props.error, 'HTTP 500')
  const rendered = f.render(alert.type, alert.props).tree
  assert.match(text(rendered), /HTTP 500.*旧数据可能已过期/)
})

test('result view keeps missing exit unknown and displays observed zero as zero', () => {
  const f = fixture()
  const expanded = row(f, { job: 'j', state: 'settled', rounds: 1 }, true)
  const evidence = nodes(expanded.tree).find(x => x.type.name === 'Evidence')
  const evidenceTree = f.render(evidence.type, evidence.props).tree
  const component = nodes(evidenceTree).find(x => x.type.name === 'Result')
  for (const exit of [null, 0, 7]) {
    const record = { execution: { source: 'worker_process', exit }, commands: { verify: 'sw verify j' }, round: 1 }
    const tree = f.render(component.type, component.props, [{ data: record, loading: false, error: null }, 0]).tree
    assert.match(text(tree), new RegExp('实际退出 ' + (exit === null ? 'unknown' : exit)))
    assert.match(text(tree), /复验或恢复不会由面板自动发起/)
  }
})

test('one in-flight poll, encoded owner, cleanup abort and ignored late response', async () => {
  let resolve, signal, target
  const f = fixture((url, options) => { target = url; signal = options.signal; return new Promise(done => { resolve = done }) })
  const node = f.entry({ sessionId: 'a&owner=evil' }).tree
  const rendered = f.render(node.type, { ...node.props, open: true })
  const cleanup = rendered.effects[0].effect()
  assert.equal(target.params.owner, 'a&owner=evil')
  assert.equal(f.timers.size, 1) // deadline only, no overlapping interval
  const before = rendered.updates.length
  cleanup(); assert.equal(signal.aborted, true)
  resolve({ ok: true, json: async () => data([]) })
  await new Promise(setImmediate)
  assert.equal(rendered.updates.length, before)
  assert.equal(f.timers.size, 0)
})

test('HTTP failures and incompatible old service become readable request errors', async () => {
  for (const reply of [{ ok: false, status: 403, json: async () => ({ error: 'scope denied' }) },
    { ok: true, json: async () => ({ ok: true, jobs: [] }) }]) {
    const f = fixture(async () => reply)
    const node = f.entry().tree
    const rendered = f.render(node.type, { ...node.props, open: true })
    const cleanup = rendered.effects[0].effect()
    await new Promise(setImmediate)
    const last = rendered.updates.at(-1).update
    const state = typeof last === 'function' ? last({ data: null }) : last
    assert.match(state.error, /scope denied|服务响应版本不匹配/)
    cleanup()
  }
})

test('request deadline reports timeout and schedules only the next completed poll', async () => {
  const f = fixture((url, { signal }) => new Promise((resolve, reject) => {
    signal.addEventListener('abort', () => reject(Object.assign(new Error('aborted'), { name: 'AbortError' })))
  }))
  const node = f.entry().tree
  const rendered = f.render(node.type, { ...node.props, open: true })
  const cleanup = rendered.effects[0].effect()
  const deadline = [...f.timers.entries()][0]
  assert.equal(deadline[1].delay, 10000)
  f.timers.delete(deadline[0]); deadline[1].fn()
  await new Promise(setImmediate)
  const update = rendered.updates.at(-1).update
  assert.equal(update({ data: null }).error, '请求超时')
  assert.equal(f.timers.size, 1)
  assert.equal([...f.timers.values()][0].delay, 3000)
  cleanup(); assert.equal(f.timers.size, 0)
})

function actions(f, controls, selected = null, message = '') {
  const expanded = row(f, { job: 'j', state: 'settled', rounds: 1 }, true)
  const evidence = nodes(expanded.tree).find(x => x.type.name === 'Evidence')
  const detail = f.render(evidence.type, evidence.props).tree
  const result = nodes(detail).find(x => x.type.name === 'Result')
  const tree = f.render(result.type, result.props, [{ data: { controls, commands: {}, round: 1 }, loading: false, error: null }, 0]).tree
  const node = nodes(tree).find(x => x.type.name === 'Actions')
  return f.render(node.type, node.props, [selected, message, null, false])
}
const controls = () => ({ token: 'a'.repeat(64), owner: 'mine', available: { cancel: false, continue: true, verify: true, review: true, ack: true }, notice_ids: ['notice-1'] })

test('actions are explicit, unavailable actions disabled and history remains read-only', () => {
  const f = fixture(); const result = actions(f, controls())
  const cancel = nodes(result.tree).find(x => x.type === 'button' && text(x) === '取消任务')
  assert.equal(cancel.props.disabled, true)
  assert.doesNotMatch(text(result.tree), /确认重新验收/)
  assert.match(text(actions(f, null).tree), /历史轮次只读/)
  const continuation = actions(f, controls(), 'continue')
  assert.equal(nodes(continuation.tree).find(x => x.type === 'button' && text(x) === '确认续跑').props.disabled, true)
})

test('one explicit action submission survives double click and refreshes after admission', async () => {
  let resolve; const calls = []
  const f = fixture(undefined, payload => { calls.push(payload); return new Promise(done => { resolve = done }) })
  const rendered = actions(f, controls(), 'verify')
  const submit = nodes(rendered.tree).find(x => x.type === 'button' && text(x) === '确认重新验收').props.onClick
  const first = submit(); await submit(); assert.equal(calls.length, 1)
  assert.equal(calls[0].action, 'verify'); assert.equal(calls[0].owner, 'mine')
  resolve({ ok: true, value: { state: 'accepted' } }); await first
  assert.ok(rendered.updates.some(x => x.update && x.update.text === '操作已提交，结果见上方状态。'))
  assert.equal(f.timers.size, 0)
})

test('uncertain response retries the same ID and snapshot even after polling changed state', async () => {
  const calls = []; const f = fixture(undefined, async payload => { calls.push(payload); return { ok: false, error: { message: 'connection lost' } } })
  const state = controls(); const rendered = actions(f, state, 'verify')
  const submit = nodes(rendered.tree).find(x => x.type === 'button' && text(x) === '确认重新验收').props.onClick
  await submit(); state.token = 'b'.repeat(64); await submit()
  assert.equal(calls.length, 2); assert.equal(calls[0].id, calls[1].id); assert.equal(calls[1].token, 'a'.repeat(64))
})

test('ack submits only displayed notice IDs and unmount ignores late results', async () => {
  let resolve, signal;const calls=[]
  const f=fixture(undefined,(payload,options)=>{calls.push(payload);signal=options.signal;return new Promise(done=>{resolve=done})})
  const rendered=actions(f,controls(),'ack');const cleanup=rendered.effects[0].effect()
  const promise=nodes(rendered.tree).find(x=>x.type==='button'&&text(x)==='标记为已读').props.onClick()
  assert.deepEqual(Array.from(calls[0].notice_ids),['notice-1'])
  cleanup();assert.equal(signal.aborted,true);const count=rendered.updates.length
  resolve({ok:true,value:{state:'accepted'}});await promise
  assert.equal(rendered.updates.length,count)
})

test('refresh retains loaded records so expanded rows and action forms stay mounted', () => {
  const f=fixture(()=>new Promise(()=>{}));const snapshot=data([{job:'j'}]);const rendered=f.workbench(snapshot)
  const cleanup=rendered.effects[0].effect();const update=rendered.updates[0].update
  const next=update({data:snapshot,error:'old',loading:false})
  assert.equal(next.data,snapshot);assert.equal(next.loading,false);assert.equal(next.error,null)
  cleanup()
})

test('resizing an open panel clears the old desktop anchor and cleans listeners', () => {
  const f=fixture();const rendered=f.entry({sessionId:'mine'},[true,false,{top:40,right:1100}])
  const cleanup=rendered.effects[0].effect();f.events.get('resize')()
  assert.ok(rendered.updates.some(x=>x.index===2&&x.update===null))
  cleanup();assert.equal(f.events.size,0)
})
