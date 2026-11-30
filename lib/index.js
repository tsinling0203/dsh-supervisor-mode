// dsh-supervisor-mode · Host 半
//
// 负责三件事，全部幂等：
//   1) 把包内资产就位到 $DSH_HOME（bin/sw、overlays/*.yml、skills/supervisor-worker/）；
//   2) 拉起本地 overview 服务（sw serve，供 Workers 面板轮询 /overview.json）；
//   3) 卸载时回收自己拉起的进程。
import { spawn } from 'node:child_process'
import { existsSync } from 'node:fs'
import { chmod, copyFile, mkdir, stat } from 'node:fs/promises'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

export const name = 'dsh-supervisor-mode'
export const inject = []

const PKG_ROOT = fileURLToPath(new URL('..', import.meta.url))
const OVERLAYS = ['worker-lean.yml', 'worker-fast.yml', 'worker-qwen.yml', 'worker-high.yml']
const SKILL_FILES = ['SKILL.md', 'reference.md']

function dshHome() {
  return process.env.DSH_HOME || join(homedir(), '.dsh')
}

async function copyIfChanged(src, dest, mode) {
  try {
    const [s, d] = [await stat(src), await stat(dest).catch(() => null)]
    if (d && d.size === s.size && d.mtimeMs >= s.mtimeMs) return false
    await copyFile(src, dest)
    if (mode) await chmod(dest, mode)
    return true
  } catch {
    return false
  }
}

/** 把 CLI / overlays / skills 落到 $DSH_HOME（不动已有 config.json）。 */
async function installAssets(log) {
  const home = dshHome()
  const workers = join(home, 'workers')
  const skills = join(home, 'skills', 'supervisor-worker')
  await mkdir(workers, { recursive: true })
  await mkdir(skills, { recursive: true })

  let changed = 0
  if (await copyIfChanged(join(PKG_ROOT, 'bin', 'sw'), join(workers, 'sw'), 0o755)) changed++
  for (const f of OVERLAYS) {
    const src = join(PKG_ROOT, 'overlays', f)
    if (existsSync(src) && (await copyIfChanged(src, join(workers, f)))) changed++
  }
  for (const f of SKILL_FILES) {
    const src = join(PKG_ROOT, 'skills', 'supervisor-worker', f)
    if (existsSync(src) && (await copyIfChanged(src, join(skills, f)))) changed++
  }
  log?.info?.('supervisor-mode: assets installed (%s updated) → %s', changed, workers)
  return changed
}

function pythonBin() {
  return process.env.DSH_SUPERVISOR_PYTHON || process.env.PYTHON || 'python3'
}

/** 拉起 sw serve（单例：脚本自己看 pid 文件，重复调用只会复用）。 */
function startServe(port) {
  const sw = join(dshHome(), 'workers', 'sw')
  if (!existsSync(sw)) return null
  try {
    const child = spawn(pythonBin(), [sw, 'serve', '--port', String(port)], {
      detached: true,
      stdio: 'ignore',
      env: { ...process.env },
    })
    child.unref()
    return child
  } catch {
    return null
  }
}

export async function apply(ctx, config = {}) {
  const port = Number(config.port || 8766)
  if (config.autoInstallAssets !== false) {
    try {
      await installAssets(ctx.logger)
    } catch (error) {
      ctx.logger?.warn?.('supervisor-mode: asset install failed: %s', error?.message ?? error)
    }
  }
  const child = startServe(port)
  ctx.logger?.info?.('supervisor-mode: overview service on 127.0.0.1:%s', port)
  ctx.effect(() => () => {
    try {
      child?.kill()
    } catch {
      /* already gone */
    }
  })
}
