#!/usr/bin/env bash
# cron_guard_lint.sh — no_agent wrapper 加固覆盖门禁
#
# 杜绝 I-004 式漏补：禁止任何 wrapper 用 mktemp hermes-cron 模板却不 source cron_guard.sh。
# 用法: bash scripts/cron/lib/cron_guard_lint.sh [--quiet]
#   退出码 0=全部覆盖 | 1=有漏补(打印漏补清单)
# 可接入 .githooks/pre-commit 或手动跑。
set -uo pipefail

_QUIET=0
[ "${1:-}" = "--quiet" ] && _QUIET=1

# 兼容 no_agent 目录在不同部署下的位置；realpath 去重避免同一目录被检查两次
_LIB_DIR="$(cd "$(dirname "$0")" && pwd)"
_WRAPPER_DIRS=(
  "$_LIB_DIR/../no_agent"
  "${HERMES_HOME:-/Users/loyuruan/.hermes}/scripts/cron/no_agent"
)

_MISSING=0
_CHECKED=0
_OFFENDERS=""

# 收集所有 wrapper 的真实路径并去重（macOS bash 3.2 无关联数组，用 find + sort -u）
_ALL_FILES=""
for _dir in "${_WRAPPER_DIRS[@]}"; do
  [ -d "$_dir" ] || continue
  for _f in "$_dir"/*.sh; do
    [ -f "$_f" ] || continue
    _real_f="$(cd "$(dirname "$_f")" && pwd -P)/$(basename "$_f")"
    _ALL_FILES="${_ALL_FILES}${_real_f}"$'\n'
  done
done
# 去重
_ALL_FILES="$(printf '%s' "$_ALL_FILES" | sort -u | sed '/^$/d')"

while IFS= read -r _f; do
  [ -f "$_f" ] || continue
  _CHECKED=$((_CHECKED + 1))
  _bn="$(basename "$_f")"

  # 防护标记：用了 cron_guard 库，或自带 SIGKILL 处理（rc -9/137），任一即可
  if grep -qE 'cron_guard::|source.*cron_guard\.sh' "$_f"; then
    _GUARDED=1
  elif grep -qE 'rc -eq -9|rc.*-eq.*137|\bSIGKILL\b' "$_f"; then
    _GUARDED=1
  else
    _GUARDED=0
  fi

    # 规则1: 残留坑8a — mktemp 调用里 .XXXXXX.sh 字面量模板（应无 .sh 后缀）
    # 只匹配真正的 mktemp 模板参数，不匹配注释里的描述文字
    if grep -qE 'mktemp[^#]*\.XXXXXX\.sh' "$_f"; then
      _OFFENDERS="${_OFFENDERS}  - $_bn  (mktemp-template-residual-pit8a)"$'\n'
      _MISSING=$((_MISSING + 1))
      continue
    fi

  # 规则2: 用 mktemp hermes-cron 模板的 wrapper 必须有 SIGKILL 防护
  if grep -q 'mktemp.*hermes-cron' "$_f" && [ "$_GUARDED" -eq 0 ]; then
    _OFFENDERS="${_OFFENDERS}  - $_bn  (mktemp-without-sigkill-guard)"$'\n'
    _MISSING=$((_MISSING + 1))
    continue
  fi
done <<< "$_ALL_FILES"

if [ "$_MISSING" -eq 0 ]; then
  [ "$_QUIET" -eq 0 ] && echo "OK: $_CHECKED wrappers checked, all covered by cron_guard."
  exit 0
fi

echo "FAIL: $_MISSING / $_CHECKED wrappers missing cron_guard coverage:"
printf '%s' "$_OFFENDERS"
echo ""
echo "Fix: source \"\${HERMES_HOME:-/Users/loyuruan/.hermes}/scripts/cron/lib/cron_guard.sh\""
echo "     and use cron_guard:: functions (see cron_guard.sh header for usage)."
exit 1
