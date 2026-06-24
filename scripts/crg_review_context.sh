#!/usr/bin/env bash
# crg_review_context.sh — Extract code-review-graph evidence for GLM review.
#
# 白虎审查增强（2026-06-24）：在 review_gate.sh high tier 调 GLM 审查前，
# 先用 code-review-graph 的 detect-changes 拿到图谱证据（受影响函数、风险评分、
# 测试缺口），输出结构化文本供 glm_review.sh 注入到审查 prompt。
#
# 这样 GLM 审查从"只看 diff 文本"升级为"看 diff + 调用链影响 + 测试缺口"，
# 能发现纯 diff 看不出的回归风险（例如改了 _calc_fee 但测试缺口里暴露）。
#
# 用法：
#   scripts/crg_review_context.sh [--base HEAD~1] [--paths file1,file2]
#
# 输出：人类可读的 CRG 证据文本（供拼入 LLM prompt）。CRG 不可用时输出空串
# 并返回 0（向后兼容，glm_review.sh 退回纯 diff 审查）。
#
# 依赖：uvx code-review-graph（图谱必须已 build）。图谱缺失不是致命错误。

set -euo pipefail

BASE="HEAD~1"
PATHS=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --base)
      BASE="$2"; shift 2 ;;
    --paths)
      PATHS="$2"; shift 2 ;;
    -h|--help)
      sed -n '2,20p' "$0"
      exit 0 ;;
    *)
      echo "Unknown arg: $1" >&2; exit 2 ;;
  esac
done

# CRG 不可用 → 静默退回（不阻断审查）
if ! command -v uvx >/dev/null 2>&1; then
  exit 0
fi

REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null || echo "$PWD")"

# 图谱未 build → 静默退回
if [[ ! -d "$REPO_ROOT/.code-review-graph" ]]; then
  exit 0
fi

# 调 CRG detect-changes，拿 brief 格式（风险摘要 + token 节省面板）
# 容错：CRG 出错不阻断审查（review 仍走纯 diff）
crg_output=""
crg_output="$(uvx code-review-graph detect-changes --brief --base "$BASE" 2>/dev/null || true)"

if [[ -z "$crg_output" ]]; then
  exit 0
fi

# 输出结构化证据段（供 glm_review.sh 拼入 prompt）
cat <<EOF

=== CODE-REVIEW-GRAPH EVIDENCE (impact analysis) ===
$crg_output
=== END CRG EVIDENCE ===

EOF
