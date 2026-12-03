#!/usr/bin/env node
// Real child processes and temporary state roots; no DSH restart or model calls.
import assert from 'node:assert/strict'
import { spawn, execFile } from 'node:child_process'
import { createServer } from 'node:net'
import { get } from 'node:http'
import { chmod, mkdtemp, readFile, realpath, rm, stat, symlink, utimes, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { promisify } from 'node:util'
import test from 'node:test'
import { apply, installAssets } from '../lib/index.js'

const execute = promisify(execFile)
const python = process.env.DSH_SUPERVISOR_PYTHON || 'python3'
const cli = new URL('../bin/sw', import.meta.url).pathname
const hostModule = new URL('../lib/index.js', import.meta.url).href
const installer = new URL('./install.sh', import.meta.url).pathname
const sleep = ms => new Promise(resolve => setTimeout(resolve, ms))
const alive = pid => { try { process.kill(pid, 0); return true } catch { return false } }
async function freePort() {
  const socket = createServer()
  await new Promise(resolve => socket.listen(0, '127.0.0.1', resolve))
  const port = socket.address().port
  await new Promise(resolve => socket.close(resolve))
  return port
}
function health(port) {
  return new Promise((resolve, reject) => {
    const req = get({ hostname: '127.0.0.1', port, path: '/health.json', timeout: 500 }, res => {
      let body = ''; res.on('data', data => { body += data })
      res.on('end', () => { try { resolve(JSON.parse(body)) } catch (error) { reject(error) } })
    })
    req.on('timeout', () => req.destroy(new Error('timeout')))
    req.on('error', error => error.code === 'ECONNREFUSED' ? resolve(null) : reject(error))
  })
}
async function until(check, timeout = 6000) {
  const deadline = Date.now() + timeout
  do {
    try { const value = await check(); if (value) return value } catch (error) {
      if (!['ECONNRESET', 'ECONNREFUSED'].includes(error.code)) throw error
    }
    await sleep(50)
  } while (Date.now() < deadline)
  throw new Error('condition did not become true')
}
async function fixture(t) {
  const root = await realpath(await mkdtemp(join(tmpdir(), 'sw-host-test-')))
  const previous = { DSH_HOME: process.env.DSH_HOME, SW_HOME: process.env.SW_HOME, DSH_SUPERVISOR_PYTHON: process.env.DSH_SUPERVISOR_PYTHON }
  process.env.DSH_HOME = join(root, 'dsh'); process.env.SW_HOME = join(root, 'workers')
  process.env.DSH_SUPERVISOR_PYTHON = python
  const cleanups = []
  t.after(async () => {
    try { for (const cleanup of cleanups.reverse()) await cleanup() }
    finally {
      for (const [key, value] of Object.entries(previous)) value === undefined ? delete process.env[key] : process.env[key] = value
      await rm(root, { recursive: true, force: true })
    }
  })
  const start = async (port, extra = {}) => {
    let dispose
    const messages = []
    const ctx = { effect: effect => { dispose = effect() }, logger: { info: (...args) => messages.push(args), warn: (...args) => messages.push(args) } }
    cleanups.push(async () => { if (dispose) await dispose() })
    await apply(ctx, { port, keepalive: false, checkInterval: 100, ...extra })
    return { dispose, messages }
  }
  const run = async (...args) => JSON.parse((await execute(python, [cli, ...args], { env: { ...process.env, SW_HOME: join(root, 'workers') }, timeout: 12000 })).stdout)
  return { root, workers: process.env.SW_HOME, home: process.env.DSH_HOME, start, run, cleanups }
}

test('content installation repairs same-size newer assets and modes without touching state', async t => {
  const f = await fixture(t)
  const first = await installAssets(null)
  const publicCli = join(f.workers, 'sw'), source = await readFile(cli)
  await writeFile(publicCli, Buffer.alloc(source.length, 120)); await utimes(publicCli, new Date('2099-01-01'), new Date('2099-01-01'))
  await writeFile(join(f.workers, 'config.json'), 'keep me')
  const installed = await installAssets(null)
  assert.equal(installed.sw, first.sw)
  assert.deepEqual(await readFile(publicCli), source)
  await chmod(publicCli, 0o600); await installAssets(null)
  assert.equal((await stat(publicCli)).mode & 0o777, 0o755)
  assert.equal(await readFile(join(f.workers, 'config.json'), 'utf8'), 'keep me')
  assert.equal(installed.workers, await realpath(f.workers))
})

test('concurrent installs converge on one verified immutable snapshot', async t => {
  await fixture(t)
  const results = await Promise.all(Array.from({ length: 6 }, () => installAssets(null)))
  assert.equal(new Set(results.map(value => value.sw)).size, 1)
  assert.deepEqual(await readFile(results[0].sw), await readFile(cli))
})

test('Connection bridge registers for the Host lifetime and reads its actual service', async t => {
  const f = await fixture(t), port = await freePort(), effects = [], routes = []
  let removed = false
  const ctx = {
    effect: effect => { effects.push(effect()) },
    connection: { fetch: { register: route => { routes.push(route); return async () => { removed = true } } } },
    logger: { info() {}, warn() {} },
  }
  f.cleanups.push(async () => { for (const dispose of effects.splice(0).reverse()) await dispose() })
  await apply(ctx, { port, keepalive: false })
  assert.equal(routes.length, 2)
  assert.equal(routes[1].path, '/api/dsh-supervisor/action')
  const request = new Request('http://host/api/dsh-supervisor/read', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ type: 'client-request', rpcId: 'owned', method: 'dsh-supervisor/read', payload: { resource: 'overview', params: { owner: 'session' } } }) })
  const response = await routes[0].fetch(request)
  const result = await response.json()
  assert.equal(result.result.ok, true)
  assert.equal(result.result.value.home, f.workers)
  await f.run('queue', 'add', 'sample', '--job', 'panel-task', '--cwd', f.root, '--owner', 'mine', '--verify', 'true')
  const readRequest = new Request('http://host/api/dsh-supervisor/read', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ type: 'client-request', rpcId: 'detail', method: 'dsh-supervisor/read', payload: { resource: 'job', params: { job: 'panel-task', owner: 'mine' } } }) })
  const detail = (await (await routes[0].fetch(readRequest)).json()).result.value
  const payload = { id: 'cancel-once', action: 'cancel', job: 'panel-task', owner: 'mine', token: detail.controls.token }
  const act = async () => (await (await routes[1].fetch(new Request('http://host/api/dsh-supervisor/action', { method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ type: 'client-request', rpcId: 'action', method: 'dsh-supervisor/action', payload }) }))).json()).result
  assert.equal((await act()).ok, true)
  const completed = await until(async () => { const record = JSON.parse(await readFile(join(f.workers, 'jobs/panel-task/panel.json'), 'utf8')); return record.state === 'complete' && record })
  assert.equal(completed.exit, 0)
  assert.equal(JSON.parse(await readFile(join(f.workers, 'jobs/panel-task/meta.json'), 'utf8')).state, 'canceled')
  assert.equal((await act()).value.state, 'complete')
  for (const dispose of effects.splice(0).reverse()) await dispose()
  assert.equal(removed, true)
  assert.equal(await health(port), null)
})

test('manual installer honors SW_HOME and preserves existing configuration', async t => {
  const f = await fixture(t)
  await Promise.all(Array.from({ length: 2 }, () => execute('bash', [installer], { env: process.env, timeout: 20000 })))
  assert.equal(JSON.parse(await readFile(join(f.workers, 'config.json'))).worker.agent, 'dsh')
  await writeFile(join(f.workers, 'sw'), 'broken')
  await writeFile(join(f.workers, 'config.json'), '{"custom":true}')
  await execute('bash', [installer], { env: process.env, timeout: 20000 })
  assert.deepEqual(await readFile(join(f.workers, 'sw')), await readFile(cli))
  assert.deepEqual(JSON.parse(await readFile(join(f.workers, 'config.json'))), { custom: true })
  await assert.rejects(stat(join(f.home, 'workers', 'sw')), { code: 'ENOENT' })
})

test('damaged snapshots and redirected public files fail visibly', async t => {
  const f = await fixture(t), installed = await installAssets(null)
  await writeFile(installed.sw, 'damaged')
  await assert.rejects(installAssets(null), /snapshot is damaged/)
  await writeFile(installed.sw, await readFile(cli))
  const target = join(f.root, 'target'); await writeFile(target, 'untouched')
  await rm(join(f.workers, 'sw')); await symlink(target, join(f.workers, 'sw'))
  await assert.rejects(installAssets(null), /not a regular file/)
  assert.equal(await readFile(target, 'utf8'), 'untouched')
})

test('invalid configuration and missing Python cannot report readiness', async t => {
  const f = await fixture(t)
  await assert.rejects(f.start(0), /port must be/)
  process.env.DSH_SUPERVISOR_PYTHON = join(f.root, 'missing-python')
  await assert.rejects(f.start(await freePort()), /ENOENT|exited before readiness/)
})

test('Host owns the service process, stops it on disposal, and preserves unrelated workers', async t => {
  const f = await fixture(t), port = await freePort()
  const worker = spawn(python, ['-c', 'import time;time.sleep(60)'], { stdio: 'ignore' })
  f.cleanups.push(async () => { worker.kill(); await new Promise(resolve => worker.exitCode !== null || worker.signalCode !== null ? resolve() : worker.once('exit', resolve)) })
  const host = await f.start(port), before = await health(port)
  assert.equal(before.home, f.workers); assert.equal(before.keepalive, false)
  await host.dispose()
  await until(async () => !await health(port))
  assert.equal(alive(worker.pid), true)
  await assert.rejects(readFile(join(f.workers, 'serve.json')), { code: 'ENOENT' })
  assert.equal((await readFile(join(f.workers, 'sw'))).length > 0, true)
})

test('borrowed CLI service survives plugin disposal and rejects another root', async t => {
  const f = await fixture(t), port = await freePort()
  const service = await f.run('serve', '--port', String(port), '--no-keepalive')
  f.cleanups.push(() => f.run('serve', '--stop', '--instance', service.instance))
  const borrowed = await f.start(port)
  await borrowed.dispose()
  assert.equal((await health(port)).instance, service.instance)
  process.env.SW_HOME = join(f.root, 'other-root')
  await assert.rejects(f.start(port), /another state root/)
  assert.equal((await health(port)).instance, service.instance)
  process.env.SW_HOME = f.workers
})

test('shared Host takes ownership after the original owner leaves', async t => {
  const f = await fixture(t), port = await freePort()
  const first = await f.start(port), identity = (await health(port)).instance
  const second = await f.start(port)
  await first.dispose()
  const replacement = await until(async () => { const value = await health(port); return value && value.instance !== identity ? value : null })
  assert.notEqual(replacement.instance, identity)
  await second.dispose(); await until(async () => !await health(port))
})

test('a service from another CLI version is refused and remains alive', async t => {
  const f = await fixture(t), port = await freePort()
  const older = join(f.root, 'older-sw')
  await writeFile(older, Buffer.concat([await readFile(cli), Buffer.from('\n# alternate installed version\n')]))
  const service = JSON.parse((await execute(python, [older, 'serve', '--port', String(port), '--no-keepalive'], { env: process.env, timeout: 12000 })).stdout)
  f.cleanups.push(() => f.run('serve', '--stop', '--instance', service.instance))
  await assert.rejects(f.start(port), /another state root, CLI version/)
  assert.equal((await health(port)).instance, service.instance)
})

test('unexpected service exit is reconciled without reusing the dead instance', async t => {
  const f = await fixture(t), port = await freePort()
  await f.start(port)
  const before = await health(port)
  process.kill(before.pid, 'SIGKILL')
  const after = await until(async () => { const value = await health(port); return value && value.instance !== before.instance ? value : null })
  assert.notEqual(after.pid, before.pid)
})

test('disposal fences startup while asset installation is still pending', async t => {
  await fixture(t)
  const port = await freePort(); let dispose
  const started = apply({ effect: effect => { dispose = effect() } }, { port, keepalive: false })
  await dispose(); await started
  assert.equal(await health(port), null)
})

test('abrupt Host process death closes only its service lifecycle pipe', async t => {
  const f = await fixture(t), port = await freePort()
  const source = `import {apply} from ${JSON.stringify(hostModule)}; await apply({effect: f=>f()}, {port:${port},keepalive:false}); setInterval(()=>{},1000)`
  const parent = spawn(process.execPath, ['--input-type=module', '-e', source], { env: process.env, stdio: ['ignore', 'ignore', 'pipe'] })
  let errors = ''; parent.stderr.on('data', chunk => { errors += chunk })
  f.cleanups.push(async () => { if (parent.exitCode === null && parent.signalCode === null) parent.kill('SIGKILL') })
  const service = await until(() => health(port))
  assert.equal(errors, '')
  parent.kill('SIGKILL')
  await until(async () => !await health(port))
  assert.equal(service.home, f.workers)
  await until(async () => { try { await readFile(join(f.workers, 'serve.json')); return false } catch (error) { return error.code === 'ENOENT' } })
})
