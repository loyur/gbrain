#!/usr/bin/env bash
# crg_27b_review.sh — CRG 证据 + 本地 27B 审查（low/medium tier）。
#
# 白虎审查引擎统一（2026-06-24）：替代原 opencode_review_gate.sh 的纯静态检查。
# 用 code-review-graph 的 detect-changes 拿图谱证据（受影响函数/风险评分/测试缺口），
# 加上改动 diff，喂给本地 27B（qwen27b @ Ollama 11434，关思考）做审查。
#
# 输出契约（和 glm_review.sh 一致，review_gate.sh 解析最后一行 verdict JSON）：
#   {"verdict":"PASS|PASS_WITH_NOTE|FAIL","reasons":["..."],"risks":["..."]}
#
# 退出码：0 = 审查完成（verdict 可能 PASS 或 FAIL）；非 0 = 审查本身失败（模型不可用等）。
#
# 向后兼容：27B 不可用时，fallback 到 opencode_review_gate.sh 纯静态检查（不阻断门禁）。
#
# 用法：
#   scripts/crg_27b_review.sh [--paths file1,file2] [--base HEAD~1]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="$(cd "$SCRIPT_DIR/.." && pwd)"
GIT_ROOT="$(git -C "$WORKSPACE" rev-parse --show-toplevel 2>/dev/null || printf '%s\n' "$WORKSPACE")"

# === 配置（可被环境变量覆盖）===

OLLAMA_ENDPOINT="${CRG_27B_ENDPOINT:-http://127.0.0.1:11434/v1}"
OLLAMA_MODEL="${CRG_27B_MODEL:-qwen27b}"
OLLAMA_KEY="${HERMES_OLLAMA_KEY:-hermes-local}"
MAX_DIFF_CHARS="${MAX_REVIEW_DIFF_CHARS:-20000}"
REVIEW_TIMEOUT="${CRG_27B_TIMEOUT:-180}"
BASE="HEAD~1"
PATHS=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --paths) PATHS="$2"; shift 2 ;;
    --base)  BASE="$2"; shift 2 ;;
    -h|--help)
      sed -n '2,22p' "$0"; exit 0 ;;
    *) shift ;;
  esac
done

# === 构建 diff payload ===

build_diff_payload() {
  local -a paths=()
  if [[ -n "$PATHS" ]]; then
    IFS=',' read -ra paths <<< "$PATHS"
  else
    # 默认拿 staged + unstaged 改动（和 review_gate.sh 的 git diff HEAD 一致）
    while IFS= read -r f; do
      [[ -n "$f" ]] && paths+=("$f")
    done < <(git -C "$GIT_ROOT" diff --name-only HEAD 2>/dev/null || true)
  fi

  if [[ ${#paths[@]} -eq 0 ]]; then
    printf ''
    return 0
  fi

  local payload=""
  local file
  for file in "${paths[@]}"; do
    [[ ! -e "$file" && -e "$GIT_ROOT/$file" ]] && file="$GIT_ROOT/$file"
    # 用 HEAD 做 base：含 staged + unstaged（和 review_gate.sh 一致）
    local diff
    diff="$(git -C "$GIT_ROOT" diff --no-color --no-ext-diff HEAD -- "$file" 2>/dev/null || true)"
    if [[ -z "$diff" && -f "$file" ]]; then
      local git_status
      git_status="$(git -C "$GIT_ROOT" ls-files --others --exclude-standard -- "$file" 2>/dev/null || true)"
      if [[ -n "$git_status" ]]; then
        diff="+++ NEW FILE: $file +++
$(cat "$file" 2>/dev/null | head -c 10000)"
      fi
    fi
    [[ -z "$diff" ]] && continue
    payload+="
=== FILE: $file ===
$diff
"
  done
  printf '%s' "$payload"
}

# === CRG 证据 ===

get_crg_evidence() {
  if ! command -v uvx >/dev/null 2>&1; then return 0; fi
  if [[ ! -d "$GIT_ROOT/.code-review-graph" ]]; then return 0; fi
  local out
  out="$(uvx code-review-graph detect-changes --brief --base "$BASE" 2>/dev/null || true)"
  [[ -z "$out" ]] && return 0
  printf '\n=== CODE-REVIEW-GRAPH EVIDENCE ===\n%s\n=== END CRG EVIDENCE ===\n\n' "$out"
}

# === 审查 prompt ===

read -r -d '' PROMPT_TEMPLATE <<'EOF' || true
You are a strict code review AI. Review the following changes (diff + code-review-graph evidence) against these criteria:

1. Does the change match the intent (does it actually solve the task)?
2. Does it introduce new risks (hardcoded secrets, SQL injection, unsafe eval/exec, path traversal, command injection, destructive operations, race conditions, state inconsistencies)?
3. Is it complete (no missing changes)?
4. Is it over-scoped (unrelated renames, unrelated files)?

Use the code-review-graph evidence (affected functions, risk score, test gaps) to identify regression risks that pure diff review would miss.

You MUST output valid JSON only (no prose, no markdown fences). Format:
{"verdict":"PASS|PASS_WITH_NOTE|FAIL","reasons":["..."],"risks":["..."]}

Rules:
- verdict=PASS: clean, no obvious risks, scope is reasonable
- verdict=PASS_WITH_NOTE: acceptable with improvement suggestions (reasons = suggestions)
- verdict=FAIL: blocker present (hardcoded secret, SQL injection, unsafe eval, destructive change, untested high-risk function, etc.)

Output ONLY the JSON. No other text.
EOF

# === 调 27B ===

call_27b_review() {
  local user_content="$1"

  local payload
  payload="$(python3 - "$PROMPT_TEMPLATE" "$user_content" "$OLLAMA_MODEL" <<'PY'
import json, sys
template, user_content, model = sys.argv[1], sys.argv[2], sys.argv[3]
payload = {
    "model": model,
    "max_tokens": 4096,
    "temperature": 0,
    "reasoning_effort": "none",
    "messages": [
        {"role": "user", "content": template + "\n\n" + user_content}
    ],
}
print(json.dumps(payload, ensure_ascii=False))
PY
)"

  local http_body http_exit http_status body_only
  set +e
  http_body="$(curl -sS \
    --max-time "$REVIEW_TIMEOUT" \
    -X POST "$OLLAMA_ENDPOINT/chat/completions" \
    -H "Authorization: Bearer $OLLAMA_KEY" \
    -H "content-type: application/json" \
    --data-binary "$payload" \
    -w '\n__HTTP_STATUS__:%{http_code}' 2>&1)"
  http_exit=$?
  set -e

  if [[ "$http_exit" -ne 0 ]]; then
    echo "{\"verdict\":\"FAIL\",\"reasons\":[\"27B review request failed (curl exit $http_exit)\"],\"risks\":[\"review unavailable\"]}"
    return 1
  fi

  http_status="${http_body##*__HTTP_STATUS__:}"
  body_only="${http_body%__HTTP_STATUS__:*}"

  if [[ "$http_status" != "200" ]]; then
    echo "{\"verdict\":\"FAIL\",\"reasons\":[\"27B HTTP $http_status\"],\"risks\":[\"review unavailable\"]}"
    return 1
  fi

  # 提取 content（OpenAI 兼容格式）
  local content
  content="$(printf '%s' "$body_only" | python3 -c '
import json, sys
try:
    d = json.load(sys.stdin)
    c = d["choices"][0]["message"]["content"]
    print(c)
except Exception as e:
    print(json.dumps({"verdict":"FAIL","reasons":["27B response parse failed: " + str(e)],"risks":["review unavailable"]}))
' 2>/dev/null)"

  # content 可能含 markdown fence 或多行 JSON，用 python 提取 verdict JSON
  # （grep 单行匹配不可靠：27B 常输出多行 JSON，{ 和 verdict 不在同一行）
  local json_line
  json_line="$(printf '%s' "$content" | python3 -c '
import json, sys, re
raw = sys.stdin.read()
# 去 markdown fence
raw = re.sub(r"^.*?```(?:json)?\s*", "", raw, flags=re.S)
raw = re.sub(r"\s*```\s*$", "", raw, flags=re.S).strip()
try:
    d = json.loads(raw)
    print(json.dumps(d, ensure_ascii=False))
except Exception:
    # 尝试找第一个 { 到最后一个 } 的子串
    m = re.search(r"\{.*\}", raw, flags=re.S)
    if m:
        try:
            d = json.loads(m.group(0))
            print(json.dumps(d, ensure_ascii=False))
        except Exception:
            print(json.dumps({"verdict":"FAIL","reasons":["27B output not valid JSON"],"risks":["review unclear"]}, ensure_ascii=False))
    else:
        print(json.dumps({"verdict":"FAIL","reasons":["27B output has no JSON"],"risks":["review unclear"]}, ensure_ascii=False))
' 2>/dev/null)" || json_line='{"verdict":"FAIL","reasons":["27B JSON extract failed"],"risks":["review unclear"]}'

  printf '%s' "$json_line"
}

# === Fallback：27B 不可用时退回静态检查 ===

fallback_static_review() {
  if [[ ! -x "$SCRIPT_DIR/opencode_review_gate.sh" ]]; then
    echo '{"verdict":"FAIL","reasons":["27B unavailable and static reviewer missing"],"risks":["review unavailable"]}'
    return 1
  fi
  echo ">>> 27B unavailable, falling back to static checks (opencode_review_gate.sh)..." >&2
  local out result=0
  out="$("$SCRIPT_DIR/opencode_review_gate.sh" 2>&1)" || result=$?
  echo "$out" >&2
  if [[ "$result" -eq 0 ]]; then
    echo '{"verdict":"PASS","reasons":["static checks passed (27B fallback)"],"risks":[]}'
  else
    echo '{"verdict":"FAIL","reasons":["static checks failed (27B fallback)"],"risks":["see opencode_review_gate output"]}'
  fi
  return "$result"
}

# === Main ===

main() {
  local diff_payload
  diff_payload="$(build_diff_payload)"

  if [[ -z "$diff_payload" ]]; then
    echo "CRG+27B Review: no diff payload to review"
    echo '{"verdict":"PASS","reasons":["no changes to review"],"risks":[]}'
    return 0
  fi

  if [[ "${#diff_payload}" -gt "$MAX_DIFF_CHARS" ]]; then
    diff_payload="${diff_payload:0:$MAX_DIFF_CHARS}

[diff truncated at ${MAX_DIFF_CHARS} chars]"
  fi

  # 注入 CRG 证据
  local crg_evidence
  crg_evidence="$(get_crg_evidence)"
  local full_payload="${crg_evidence}${diff_payload}"

  # 检查 27B 端点可达
  if ! curl -sf --max-time 5 "$OLLAMA_ENDPOINT/models" -H "Authorization: Bearer $OLLAMA_KEY" >/dev/null 2>&1; then
    echo ">>> 27B endpoint unavailable ($OLLAMA_ENDPOINT), using static fallback..." >&2
    fallback_static_review
    return $?
  fi

  echo ">>> CRG + 27B Review (low/medium tier)..."
  echo "    Endpoint: $OLLAMA_ENDPOINT"
  echo "    Model: $OLLAMA_MODEL"
  echo "    CRG evidence: $([[ -n "$crg_evidence" ]] && echo 'yes' || echo 'no (graph unavailable)')"
  echo "    Diff chars: ${#full_payload}"
  echo ""

  local verdict_json
  verdict_json="$(call_27b_review "$full_payload")"
  echo "$verdict_json"
}

main "$@"
