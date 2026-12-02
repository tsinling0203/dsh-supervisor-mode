#!/usr/bin/env bash
# dsh-supervisor-mode · CLI + 技能安装器（不含 agent preset）
#   ./scripts/install.sh            安装 / 更新
#   ./scripts/install.sh --check    只体检
#   ./scripts/install.sh --uninstall
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DSH_HOME="${DSH_HOME:-$HOME/.dsh}"
WORKERS="${SW_HOME:-$DSH_HOME/workers}"
SKILLS="$DSH_HOME/skills/supervisor-worker"
MODE="${1:-install}"

say() { printf '%s\n' "$*"; }

if [[ "$MODE" == "--uninstall" ]]; then
  rm -f  "$WORKERS/sw"
  rm -f  "$WORKERS"/worker-lean.yml "$WORKERS"/worker-fast.yml "$WORKERS"/worker-qwen.yml "$WORKERS"/worker-high.yml
  rm -rf "$SKILLS"
  say "已移除 CLI / overlays / 技能（历史 job 保留在 $WORKERS/jobs）"
  exit 0
fi

need() { command -v "$1" >/dev/null 2>&1 || { say "缺少依赖：$1"; exit 1; }; }
need python3
python3 - <<'PY' || { echo "需要 Python >= 3.9"; exit 1; }
import sys
raise SystemExit(0 if sys.version_info >= (3, 9) else 1)
PY

if [[ "$MODE" == "--check" ]]; then
  say "Python  $(python3 -V 2>&1 | awk '{print $2}')"
  say "DSH_HOME $DSH_HOME"
  [[ -f "$ROOT/bin/sw" ]] && say "包内 CLI 存在" || { say "包内 bin/sw 缺失"; exit 1; }
  [[ -d "$ROOT/overlays" ]] && say "overlays $(ls "$ROOT/overlays" | tr '\n' ' ')"
  [[ -d "$ROOT/skills/supervisor-worker" ]] && say "技能目录存在"
  say "安装态：$([[ -f "$WORKERS/sw" ]] && echo 已安装 || echo 未安装)"
  exit 0
fi

# Atomic per-file replacement also keeps an executing CLI from seeing a partial file.
python3 - "$ROOT" "$WORKERS" "$SKILLS" <<'PY'
import json, os, stat, sys, tempfile
from pathlib import Path
root, workers, skills = (Path(p).expanduser().resolve() for p in sys.argv[1:])
workers.mkdir(parents=True, exist_ok=True)
skills.mkdir(parents=True, exist_ok=True)
assets = [(root / 'bin/sw', workers / 'sw', 0o755)]
assets += [(source, workers / source.name, 0o644) for source in (root / 'overlays').glob('*.yml')]
assets += [(root / 'skills/supervisor-worker' / name, skills / name, 0o644) for name in ('SKILL.md', 'reference.md')]
loaded = [(target, source.read_bytes(), mode) for source, target, mode in assets]
for target, data, mode in loaded:
    if target.is_symlink() or (target.exists() and not stat.S_ISREG(target.stat().st_mode)):
        raise ValueError('managed asset is not a regular file: ' + str(target))
    fd, temporary = tempfile.mkstemp(prefix='.asset-', dir=str(target.parent))
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            os.fchmod(stream.fileno(), mode)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
config = {'worker': {'agent': 'dsh', 'autoTier': True}, 'patrol': {'interval': 120, 'stall': 600}}
fd, temporary = tempfile.mkstemp(prefix='.config-', dir=str(workers))
try:
    with os.fdopen(fd, 'w') as stream:
        json.dump(config, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        # Publish a complete file without replacing a concurrent install's config.
        os.link(temporary, workers / 'config.json')
    except FileExistsError:
        pass
finally:
    os.unlink(temporary)
PY

say ""
say "--- doctor ---"
"$WORKERS/sw" doctor || true

cat <<TIP

装好了。
  快速开始：sw run "<任务>" --cwd <项目> --verify "<gate>" --timeout 1800
  看进度：  sw brief <job>      全局：sw ps      看板：sw dashboard --serve
  面板服务：sw serve

如果还没装 agent preset（模式选择器里没有「监督模式」）：
  plugin_manager(action: install_bundle, target: "$ROOT")
TIP
