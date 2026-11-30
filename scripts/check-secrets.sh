#!/usr/bin/env bash
# 发布前扫描：凭据、家目录绝对路径、真实 session / job id、私钥文件
#   ./scripts/check-secrets.sh
set -uo pipefail
cd "$(dirname "$0")/.."
fail=0

scan() { # scan <regex> <描述>
  local hits
  hits=$(grep -rIn --exclude-dir=.git --exclude-dir=node_modules --exclude=check-secrets.sh -E "$1" . 2>/dev/null | head -5)
  if [[ -n "$hits" ]]; then
    printf '✗ %s\n%s\n\n' "$2" "$hits"
    fail=1
  fi
}

scan 'sk-[A-Za-z0-9]{16,}'                       '疑似 DeepSeek API key（sk-…）'
scan 'oc_sk_[A-Za-z0-9_-]{10,}'                  '疑似 opencode key'
scan 'sk-sp-[A-Za-z0-9._-]{16,}'                 '疑似 qwen token-plan key'
scan '/Users/[A-Za-z0-9._-]+/'                   '家目录绝对路径（泄露用户名）'
scan '/home/[A-Za-z0-9._-]+/'                    '家目录绝对路径（泄露用户名）'
scan 'session-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}' '真实 session id'
scan 'w-20[0-9]{6}-[0-9]{6}-[0-9a-f]{4}'         '真实 job id'
scan 'BEGIN (RSA|OPENSSH|EC|DSA) PRIVATE KEY'    '私钥'
scan '(ghp|gho|github_pat)_[A-Za-z0-9_]{20,}'    'GitHub token'

for f in .env .env.local .credentials.yaml credentials.json id_rsa id_ed25519; do
  [[ -e "$f" ]] && { printf '✗ 存在敏感文件：%s\n' "$f"; fail=1; }
done

echo
if [[ $fail -eq 0 ]]; then
  echo "✓ 未发现凭据 / 私人路径 / 真实会话标识"
else
  echo "✗ 发现可疑内容，修正后再发布"
fi
exit $fail
