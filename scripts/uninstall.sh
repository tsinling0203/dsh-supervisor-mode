#!/usr/bin/env bash
# 卸载 CLI / overlays / 技能；保留 jobs 便于回查
set -uo pipefail
exec "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/install.sh" --uninstall
