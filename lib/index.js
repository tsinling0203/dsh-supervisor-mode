// Host: verify assets, own a real service child, and borrow only verified peers.
import { spawn } from 'node:child_process'
import { createHash, randomUUID } from 'node:crypto'
import { chmod, lstat, mkdir, open, readFile, realpath, rename, rm } from 'node:fs/promises'
import { get } from 'node:http'
import { homedir } from 'node:os'
import { dirname, join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

export const name = 'dsh-supervisor-mode'
export const inject = []
const PKG_ROOT = fileURLToPath(new URL('..', import.meta.url))
const ASSETS = [
  ['bin/sw', 'sw', 0o755],
  ...['worker-lean.yml', 'worker-fast.yml', 'worker-qwen.yml', 'worker-high.yml'].map(name => ['overlays/' + name, name, 0o644]),
  ...['SKILL.md', 'reference.md'].map(name => ['skills/supervisor-worker/' + name, null, 0o644]),
]
const sha = data => createHash('sha256').update(data).digest('hex')
const expand = value => resolve(value === '~' ? homedir() : value.startsWith('~/') ? join(homedir(), value.slice(2)) : value)
const pause = ms => new Promise(resolve => setTimeout(resolve, ms))

async function info(path) {
  try { return await lstat(path) } catch (error) {
    if (error.code === 'ENOENT') return null
    throw error
  }
}

async function writeAsset(path, data, mode) {
  const current = await info(path)
  if (current && !current.isFile()) throw new Error('managed asset is not a regular file: ' + path)
  if (current && (await readFile(path)).equals(data)) {
    if ((current.mode & 0o777) === mode) return false
    await chmod(path, mode)
    return true
  }
  const temporary = join(dirname(path), '.asset-' + randomUUID())
  try {
    const file = await open(temporary, 'wx', mode)
    try { await file.writeFile(data); await file.chmod(mode); await file.sync() } finally { await file.close() }
    await rename(temporary, path)
  } finally { await rm(temporary, { force: true }) }
  return true
}

async function verifySnapshot(root, assets, id) {
  const state = await info(root)
  if (!state?.isDirectory()) throw new Error('runtime snapshot is missing or redirected: ' + root)
  const manifest = JSON.parse(await readFile(join(root, 'assets.json'), 'utf8'))
  if (manifest.id !== id) throw new Error('runtime snapshot identity changed')
  for (const asset of assets) {
    const path = join(root, asset.source)
    const state = await info(path)
    if (!state?.isFile() || (state.mode & 0o777) !== asset.mode || !(await readFile(path)).equals(asset.data)) throw new Error('runtime snapshot is damaged: ' + path)
  }
}

/** Immutable snapshots separate running code from later public CLI updates. */
export async function installAssets(log, options = {}) {
  const home = expand(options.home || process.env.DSH_HOME || join(homedir(), '.dsh'))
  let workers = expand(options.workers || process.env.SW_HOME || join(home, 'workers'))
  const skills = join(home, 'skills', 'supervisor-worker')
  await mkdir(workers, { recursive: true }); await mkdir(skills, { recursive: true })
  workers = await realpath(workers)
  const assets = await Promise.all(ASSETS.map(async ([source, target, mode]) => ({
    source, target, mode, data: await readFile(join(PKG_ROOT, source)),
  })))
  const hashes = assets.map(asset => [asset.source, sha(asset.data)])
  const id = sha(JSON.stringify(hashes))
  const runtimes = join(workers, 'runtimes')
  await mkdir(runtimes, { recursive: true })
  const root = join(runtimes, id)
  if (!await info(root)) {
    const stage = join(runtimes, '.stage-' + randomUUID())
    try {
      await mkdir(stage)
      for (const asset of assets) {
        const path = join(stage, asset.source)
        await mkdir(dirname(path), { recursive: true })
        await writeAsset(path, asset.data, asset.mode)
      }
      await writeAsset(join(stage, 'assets.json'), Buffer.from(JSON.stringify({ id, hashes })), 0o644)
      try { await rename(stage, root) } catch (error) {
        if (!['EEXIST', 'ENOTEMPTY'].includes(error.code)) throw error
      }
    } finally { await rm(stage, { recursive: true, force: true }) }
  }
  await verifySnapshot(root, assets, id)
  let changed = 0
  for (const asset of assets) {
    const destination = asset.target ? join(workers, asset.target) : join(skills, asset.source.split('/').at(-1))
    if (await writeAsset(destination, asset.data, asset.mode)) changed++
  }
  log?.info?.('supervisor-mode: assets verified (%s updated) → %s', changed, workers)
  return { workers, sw: join(root, 'bin', 'sw'), cliSha: hashes[0][1], snapshot: root, changed }
}

function health(port) {
  return new Promise((resolve, reject) => {
    const request = get({ hostname: '127.0.0.1', port, path: '/health.json', timeout: 500 }, response => {
      const chunks = []; let size = 0
      response.on('data', chunk => {
        size += chunk.length
        if (size > 32768) request.destroy(new Error('overview health response is oversized'))
        else chunks.push(chunk)
      })
      response.on('error', reject)
      response.on('end', () => {
        try {
          const value = JSON.parse(Buffer.concat(chunks).toString())
          if (response.statusCode !== 200 || value.kind !== 'sw-overview' || value.protocol !== 1) throw new Error('unrecognized service occupies overview port')
          resolve(value)
        } catch (error) { reject(error) }
      })
    })
    request.on('timeout', () => request.destroy(new Error('overview health timed out; process state is unconfirmed')))
    request.on('error', error => error.code === 'ECONNREFUSED' ? resolve(null) : reject(error))
  })
}

async function stopChild(child) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return
  await new Promise((resolve, reject) => {
    const finish = error => {
      clearTimeout(killTimer); clearTimeout(deadline)
      child.off('close', closed); child.off('error', failed)
      error ? reject(error) : resolve()
    }
    const closed = () => finish()
    const failed = error => finish(child.pid ? error : null)
    const killTimer = setTimeout(() => { child.kill('SIGKILL') }, 1500)
    const deadline = setTimeout(() => finish(new Error('owned overview child exit is unconfirmed')), 3000)
    child.once('close', closed); child.once('error', failed)
    if (child.exitCode !== null || child.signalCode !== null) { finish(); return }
    child.stdin?.end()
    child.kill('SIGTERM')
  })
}

export async function apply(ctx, config = {}) {
  const port = Number(config.port ?? 8766)
  if (!Number.isInteger(port) || port < 1 || port > 65535) throw new Error('overview port must be 1..65535')
  const interval = Number(config.checkInterval ?? 2000)
  if (!Number.isInteger(interval) || interval < 100 || interval > 60000) throw new Error('checkInterval must be 100..60000 ms')
  let disposed = false, child = null, timer = null, connecting = false, lastError = ''
  const dispose = async () => {
    disposed = true
    if (timer) clearInterval(timer)
    await stopChild(child)
  }
  ctx.effect(() => dispose)
  try {
    let runtime
    if (config.autoInstallAssets !== false) runtime = await installAssets(ctx.logger)
    else {
      const home = expand(process.env.DSH_HOME || join(homedir(), '.dsh'))
      const workers = await realpath(expand(process.env.SW_HOME || join(home, 'workers')))
      const sw = join(workers, 'sw')
      runtime = { workers, sw, cliSha: sha(await readFile(sw)) }
    }
    const keepalive = config.keepalive !== false
    const matches = value => value.home === runtime.workers && value.port === port && value.cli_sha256 === runtime.cliSha && value.keepalive === keepalive
    const connect = async () => {
      if (disposed || connecting) return
      connecting = true
      try {
        let current = await health(port)
        if (current) {
          if (!matches(current)) throw new Error('overview port belongs to another state root, CLI version or keepalive configuration')
          lastError = ''; return
        }
        if (child && child.exitCode === null && child.signalCode === null) throw new Error('owned overview child is alive but not ready')
        if (disposed) return
        const instance = randomUUID().replaceAll('-', '')
        const args = [runtime.sw, '_serve', '--port', String(port), '--instance', instance, '--follow-parent']
        if (!keepalive) args.push('--no-keepalive')
        const log = await open(join(runtime.workers, 'serve.log'), 'a', 0o600)
        let candidate, failure
        try {
          if (disposed) return
          candidate = spawn(process.env.DSH_SUPERVISOR_PYTHON || process.env.PYTHON || 'python3', args, {
            detached: true, stdio: ['pipe', log.fd, log.fd], env: { ...process.env, SW_HOME: runtime.workers },
          })
          child = candidate
          candidate.on('error', error => { failure = error })
          candidate.stdin.on('error', () => {})
          candidate.unref(); candidate.stdin.unref?.()
        } finally { await log.close() }
        const deadline = Date.now() + 8000
        while (!disposed && Date.now() < deadline) {
          if (failure) throw failure
          current = await health(port)
          if (current) {
            if (!matches(current)) throw new Error('overview startup met an incompatible service')
            if (current.instance !== instance) await stopChild(candidate)
            ctx.logger?.info?.('supervisor-mode: overview ready on 127.0.0.1:%s (owned=%s)', port, current.instance === instance)
            lastError = ''; return
          }
          if (candidate.exitCode !== null || candidate.signalCode !== null) throw new Error('overview child exited before readiness; inspect serve.log')
          await pause(50)
        }
        if (!disposed) throw new Error('overview readiness is unconfirmed; inspect serve.log')
      } finally { connecting = false }
    }
    if (disposed) return
    await connect()
    if (!disposed) {
      timer = setInterval(() => {
        void connect().catch(error => {
          if (!disposed && error.message !== lastError) {
            lastError = error.message
            ctx.logger?.warn?.('supervisor-mode: overview unavailable: %s', error.message)
          }
        })
      }, interval)
      timer.unref()
    }
  } catch (error) {
    await dispose()
    ctx.logger?.warn?.('supervisor-mode: startup failed: %s', error.message)
    throw error
  }
}
