// Connection owns authentication; these adapters bound read and explicit action RPCs.
import assert from 'node:assert/strict'
import { createServer } from 'node:http'
import test from 'node:test'
import { inject, workbenchRoute } from '../lib/index.js'

async function fixture(t, respond) {
  const calls = []
  const expected = { home: '/private/test-workers', cli_sha256: 'a'.repeat(64), keepalive: false }
  const server = createServer((req, res) => {
    calls.push(req.url)
    res.setHeader('Content-Type', 'application/json')
    if (respond?.(req, res)) return
    if (req.url === '/health.json') res.end(JSON.stringify({ ...expected, kind: 'sw-overview', protocol: 1 }))
    else res.end(JSON.stringify({ ok: true, path: req.url }))
  })
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve))
  t.after(() => new Promise(resolve => { server.close(resolve); server.closeAllConnections() }))
  const route = workbenchRoute(server.address().port, actual => actual.home === expected.home && actual.cli_sha256 === expected.cli_sha256)
  const message = (resource = 'overview', params = {}) => ({ type: 'client-request', rpcId: 'r1', method: 'dsh-supervisor/read', payload: { resource, params } })
  const request = (body, options = {}) => new Request('http://host/api/dsh-supervisor/read', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: typeof body === 'string' ? body : JSON.stringify(body), ...options })
  const read = async (resource, params) => (await route.fetch(request(message(resource, params)))).json()
  return { calls, route, message, request, read, port: server.address().port }
}

test('bridge declares Connection and uses an owner-only exact read route', async t => {
  assert.ok(inject.includes('connection'))
  const f = await fixture(t)
  assert.equal(f.route.path, '/api/dsh-supervisor/read')
  assert.deepEqual(f.route.methods, ['POST'])
  assert.equal(f.route.requestBody, 'streaming')
  const result = await f.read('overview', { owner: 'a&owner=other', limit: 20 })
  assert.equal(result.type, 'server-response'); assert.equal(result.rpcId, 'r1')
  assert.equal(result.result.ok, true)
  const url = new URL(result.result.value.path, 'http://local')
  assert.equal(url.pathname, '/overview.json'); assert.equal(url.searchParams.get('owner'), 'a&owner=other')
})

test('job and event pages pass exact allowed parameters on the configured port', async t => {
  const f = await fixture(t)
  for (const [resource, params, path] of [['job', { job: 'j1', round: 2 }, '/job.json'], ['events', { job: 'j1', cursor: 'first', limit: 50 }, '/events.json']]) {
    const result = await f.read(resource, params)
    assert.equal(result.result.ok, true)
    assert.ok(result.result.value.path.startsWith(path + '?'))
  }
})

test('unknown resources, mutations and parameter objects never reach the service', async t => {
  const f = await fixture(t)
  for (const [resource, params] of [['run', {}], ['http://remote/overview.json', {}], ['__proto__', {}],
    ['overview', { action: 'cancel' }], ['job', { job: { path: '../' } }], ['events', { cursor: 'x'.repeat(2049) }]]) {
    assert.equal((await f.read(resource, params)).result.ok, false)
  }
  assert.equal(f.calls.length, 0)
})

test('invalid envelopes/media and oversized streamed bodies are refused before reads', async t => {
  const f = await fixture(t)
  const malformed = [null, [], { ...f.message(), method: 'sw/run' }, { ...f.message(), extra: true }, { ...f.message(), rpcId: '' }]
  for (const body of malformed) assert.equal((await f.route.fetch(f.request(body))).status, 400)
  assert.equal((await f.route.fetch(f.request('{invalid'))).status, 400)
  assert.equal((await f.route.fetch(f.request('abc', { headers: { 'Content-Type': 'text/plain' } }))).status, 415)
  let canceled = false
  const body = new ReadableStream({ pull(controller) { controller.enqueue(new Uint8Array(5000)) }, cancel() { canceled = true } })
  const response = await f.route.fetch(f.request('', { body, duplex: 'half' }))
  assert.equal(response.status, 413); assert.equal(canceled, true); assert.equal(f.calls.length, 0)
})

test('wrong service root/version is refused without reading job data', async t => {
  const f = await fixture(t, (req, res) => {
    if (req.url === '/health.json') { res.end(JSON.stringify({ kind: 'sw-overview', protocol: 1, home: '/other', cli_sha256: 'b'.repeat(64) })); return true }
  })
  const result = await f.read('job', { job: 'j1' })
  assert.equal(result.result.ok, false); assert.match(result.result.error.message, /identity\/version/)
  assert.deepEqual(f.calls, ['/health.json'])
})

test('CLI JSON errors stay errors rather than successful empty evidence', async t => {
  const f = await fixture(t, (req, res) => {
    if (req.url.startsWith('/job.json')) { res.writeHead(400); res.end(JSON.stringify({ error: 'invalid round' })); return true }
  })
  const result = await f.read('job', { job: 'j1', round: -1 })
  assert.equal(result.result.ok, false); assert.match(result.result.error.message, /invalid round/)
})

test('response cap rejects oversized evidence instead of returning a partial object', async t => {
  const f = await fixture(t, (req, res) => {
    if (req.url.startsWith('/job.json')) { res.end(JSON.stringify({ value: 'x'.repeat(8 * 1024 * 1024 + 1) })); return true }
  })
  const result = await f.read('job', { job: 'j1' })
  assert.equal(result.result.ok, false); assert.match(result.result.error.message, /8 MiB/)
})

test('client abort propagates to the local read and returns no guessed result', async t => {
  let started
  const ready = new Promise(resolve => { started = resolve })
  const f = await fixture(t, (req, res) => { if (req.url.startsWith('/events.json')) { started(); return true } })
  const abort = new AbortController()
  const response = f.route.fetch(f.request(f.message('events'), { signal: abort.signal }))
  await ready; abort.abort()
  const result = await (await response).json()
  assert.equal(result.result.ok, false); assert.match(result.result.error.message, /abort/i)
})

test('disposed bridge rejects both new reads and results racing with disposal', async t => {
  let active = true
  const f = await fixture(t, (req, res) => { if (req.url.startsWith('/overview.json')) { active = false; res.end('{"ok":true}'); return true } })
  const route = workbenchRoute(f.port, () => true, () => active)
  assert.equal((await (await route.fetch(f.request(f.message()))).json()).result.ok, false)
  const count = f.calls.length
  assert.equal((await (await route.fetch(f.request(f.message()))).json()).result.ok, false)
  assert.equal(f.calls.length, count)
})

test('action route validates the whitelist before execution and keeps request IDs', async t => {
  const f = await fixture(t)
  const executions = []
  const route = workbenchRoute(f.port, () => true, () => true, async payload => { executions.push(payload); return { id: payload.id, state: 'accepted' } })
  const payload = { id: 'request-1', action: 'continue', job: 'j1', owner: 'mine', token: 'a'.repeat(64), message: 'fix it' }
  const request = value => f.request({ ...f.message(), method: 'dsh-supervisor/action', payload: value })
  assert.equal(route.path, '/api/dsh-supervisor/action')
  for (const extra of [{ action: 'run' }, { command: 'bad' }, { job: '../bad' }, { owner: '' }, { token: 'old' }, { message: '' }, { id: null }, { notice_ids: ['bad'] }]) {
    assert.equal((await (await route.fetch(request({ ...payload, ...extra }))).json()).result.ok, false)
  }
  assert.equal(executions.length, 0); assert.equal(f.calls.length, 0)
  const response = await (await route.fetch(request(payload))).json()
  assert.equal(response.result.value.id, payload.id); assert.deepEqual(executions, [payload])
})

test('action route refuses a mismatched or disposed Host without launching', async t => {
  const f = await fixture(t); let launches = 0
  const payload = { id: 'request-1', action: 'verify', job: 'j1', owner: 'mine', token: 'a'.repeat(64) }
  for (const [matches, active] of [[() => false, () => true], [() => true, () => false]]) {
    const route = workbenchRoute(f.port, matches, active, async () => { launches++; return {} })
    const request = f.request({ ...f.message(), method: 'dsh-supervisor/action', payload })
    assert.equal((await (await route.fetch(request)).json()).result.ok, false)
  }
  assert.equal(launches, 0)
})

test('disposal during the health probe fences action execution', async t => {
  let active=true,launches=0
  const f=await fixture(t,(req)=>{if(req.url==='/health.json')active=false;return false})
  const route=workbenchRoute(f.port,()=>true,()=>active,async()=>{launches++;return {}})
  const payload={id:'request-1',action:'verify',job:'j1',owner:'mine',token:'a'.repeat(64)}
  const response=await(await route.fetch(f.request({...f.message(),method:'dsh-supervisor/action',payload}))).json()
  assert.equal(response.result.ok,false);assert.equal(launches,0)
})
