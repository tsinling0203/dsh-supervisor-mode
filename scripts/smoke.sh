#!/usr/bin/env bash
# 不依赖 LLM 的自检：语法、3.9 兼容、选档逻辑、CLI 回归、敏感信息扫描
#   ./scripts/smoke.sh
set -uo pipefail
cd "$(dirname "$0")/.."
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
fail=0
ok()  { printf '  ok    %s\n' "$*"; }
bad() { printf '  FAIL  %s\n' "$*"; fail=1; }

echo "== 语法 =="
python3 -c "import ast;ast.parse(open('bin/sw').read())" && ok "bin/sw parses" || bad "bin/sw parses"
/usr/bin/python3 bin/sw --help >/dev/null 2>&1 && ok "runs on /usr/bin/python3 (3.9)" || bad "python 3.9 run"
if command -v node >/dev/null 2>&1; then
  node --check lib/index.js && ok "lib/index.js" || bad "lib/index.js"
  node -e "new Function(require('fs').readFileSync('client.js','utf8'))" && ok "client.js" || bad "client.js"
else
  echo "  skip  node 不在 PATH（跳过 JS 语法检查）"
fi
python3 -c "
import json
for f in ('package.json','locale/zh-CN.json','locale/en-US.json'):
    json.load(open(f))
print('ok')" >/dev/null && ok "json manifests" || bad "json manifests"

echo "== 选档逻辑（默认一律 dsh） =="
python3 - <<'PY' && ok "auto_tier" || exit 1
src = open('bin/sw').read().split('if __name__ ==')[0]
ns = {'__name__': 'smoke'}
exec(compile(src, 'bin/sw', 'exec'), ns)
at = ns['auto_tier']
assert at('把目录页间距改紧凑，只改样式') == ('lean', 'dsh', 'worker-lean.yml')
assert at('查一下 vite 6 的文档并更新配置') == ('fast', 'dsh', 'worker-fast.yml')
assert at('重构日期工具，修 bug')[1] == 'dsh', at('重构日期工具，修 bug')
print('  auto_tier 正确：默认 dsh，不自动升级 codex')
PY

echo "== CLI 基本行为 =="
export SW_HOME="$TMP/workers"
# CI 里没有 DSH、没有凭据，doctor 会返回 1；只要命令本身能跑就算通过
./bin/sw doctor >/dev/null 2>&1; rc=$?
[[ $rc -le 1 ]] && ok "doctor runs (exit $rc)" || bad "doctor (exit $rc)"
./bin/sw models | grep -q "agy" && ok "models 含 agy" || bad "models 含 agy"
./bin/sw config set patrol.interval 90 >/dev/null && \
  ./bin/sw config show | grep -q '"interval": 90' && ok "config set/show" || bad "config set/show"
./bin/sw dashboard --out "$TMP/dash.html" >/dev/null && [ -s "$TMP/dash.html" ] && ok "dashboard 生成" || bad "dashboard 生成"
./bin/sw ps >/dev/null 2>&1 && ok "ps" || bad "ps"

echo "== 敏感信息 =="
./scripts/check-secrets.sh >/dev/null && ok "check-secrets" || bad "check-secrets"

echo "== 验收、事件恢复与进程取消（离线回归） =="
python3 scripts/test-reliability.py && ok "reliability" || bad "reliability"

echo "== Host 资产与服务归属（离线联调） =="
python3 scripts/test-service.py && ok "service ownership" || bad "service ownership"
python3 scripts/test-daemons.py && ok "independent daemon ownership" || bad "independent daemon ownership"
python3 scripts/test-quality.py && ok "quality logs and recovery" || bad "quality logs and recovery"
python3 scripts/test-worker-recovery.py && ok "worker fact recovery" || bad "worker fact recovery"
python3 scripts/test-logs.py && ok "diagnostic log archives" || bad "diagnostic log archives"
python3 scripts/test-execution-logs.py && ok "closed execution log archives" || bad "closed execution log archives"
python3 scripts/test-controls.py && ok "panel controls and durable replay" || bad "panel controls and durable replay"
python3 scripts/test-workbench.py && ok "workbench HTTP pages and evidence" || bad "workbench HTTP pages and evidence"
if command -v node >/dev/null 2>&1; then
  node --test scripts/test-panel.mjs && ok "panel behavior" || bad "panel behavior"
  node --test scripts/test-host-rpc.mjs && ok "Host workbench read bridge" || bad "Host workbench read bridge"
  node --test scripts/test-host.mjs && ok "host lifecycle" || bad "host lifecycle"
fi

echo
[[ $fail -eq 0 ]] && echo "smoke: PASS" || echo "smoke: FAIL"
exit $fail
