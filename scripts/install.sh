#!/usr/bin/env bash
# dsh-supervisor-mode · CLI + 技能安装器（不含 agent preset）
#   ./scripts/install.sh            安装 / 更新
#   ./scripts/install.sh --check    只体检
#   ./scripts/install.sh --uninstall
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DSH_HOME="${DSH_HOME:-$HOME/.dsh}"
WORKERS="$DSH_HOME/workers"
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

mkdir -p "$WORKERS" "$SKILLS"
install -m 0755 "$ROOT/bin/sw" "$WORKERS/sw"
for f in "$ROOT"/overlays/*.yml; do install -m 0644 "$f" "$WORKERS/$(basename "$f")"; done
install -m 0644 "$ROOT/skills/supervisor-worker/SKILL.md" "$SKILLS/SKILL.md"
install -m 0644 "$ROOT/skills/supervisor-worker/reference.md" "$SKILLS/reference.md"

# 首次安装：写一份最小 config（不动已有配置）
if [[ ! -f "$WORKERS/config.json" ]]; then
  cat > "$WORKERS/config.json" <<JSON
{
  "worker": { "agent": "dsh", "autoTier": true },
  "patrol": { "interval": 120, "stall": 600 },
  "note": "worker 默认引擎 / 巡检间隔；用 sw config set 修改"
}
JSON
  say "已写 $WORKERS/config.json"
fi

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
