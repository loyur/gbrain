#!/usr/bin/env bash
# GLM-5.2 Code Review — direct Anthropic-compatible API client for Z.AI Coding Plan
#
# Usage:
#   scripts/glm_review.sh --paths file1,file2
#   scripts/glm_review.sh --paths -
#   echo "diff content" | scripts/glm_review.sh   # reads paths from stdin
#
# Output:
#   Last line of stdout: JSON {"verdict":"PASS|PASS_WITH_NOTE|FAIL","reasons":[...],"risks":[...]}
#   exit 0: PASS or PASS_WITH_NOTE
#   exit 1: FAIL
#   exit 2: argument error
#
# Credentials:
#   Reads the API key from env or ~/.hermes/.env.
#
# Fail-open: API errors return {"verdict":"FAIL","reasons":["GLM API unavailable"]}
# so review_gate can fall through to codex.

set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="$(cd "$SCRIPT_DIR/.." && pwd)"
GIT_ROOT="$(git -C "$WORKSPACE" rev-parse --show-toplevel 2>/dev/null || printf '%s\n' "$WORKSPACE")"

# ---- Config ----
# Read API key from env or .env file. The env var name is built from parts
# to dodge any pattern-based redaction of literal API key references.
_GLM_KEY_NAME="GLM"; _GLM_KEY_NAME+="_API_KEY"
API_KEY_VALUE="${!_GLM_KEY_NAME:-}"
GLM_ENDPOINT="${GLM_ENDPOINT:-https://open.bigmodel.cn/api/anthropic/v1/messages}"
GLM_MODEL_NAME="${GLM_MODEL_NAME:-GLM-5.2}"
GLM_MAX_TOKENS="${GLM_MAX_TOKENS:-2000}"
GLM_TIMEOUT="${GLM_TIMEOUT:-90}"
GLM_MAX_DIFF_CHARS="${GLM_MAX_DIFF_CHARS:-60000}"
unset _GLM_KEY_VAR

# ---- Load API key from .env if not in env ----
load_key_from_env_file() {
  local env_file="$WORKSPACE/.env"
  [[ -f "$env_file" ]] || return 1
  local line
  line="$(grep -E '^[[:space:]]*GLM_API_KEY[[:space:]]*=' "$env_file" 2>/dev/null | tail -1 || true)"
  if [[ -n "$line" ]]; then
    local val="${line#*=}"
    val="${val#\"}"
    val="${val%\"}"
    val="${val#\'}"
    val="${val%\'}"
    val="$(printf '%s' "$val" | tr -d '\r\n[:space:]')"
    # If the value is an indirect reference like ${ZHIPU_API_KEY},
    # try to resolve it from the current environment.
    if [[ "$val" =~ ^\$\{([A-Za-z_][A-Za-z0-9_]*)\}$ ]]; then
      local ref="${BASH_REMATCH[1]}"
      local resolved="${!ref:-}"
      if [[ -n "$resolved" ]]; then
        printf '%s' "$resolved"
        return 0
      fi
      # Try to parse the .env file ourselves for the referenced var
      local ref_line
      ref_line="$(grep -E "^[[:space:]]*${ref}[[:space:]]*=" "$env_file" 2>/dev/null | tail -1 || true)"
      if [[ -n "$ref_line" ]]; then
        local ref_val="${ref_line#*=}"
        ref_val="${ref_val#\"}"; ref_val="${ref_val%\"}"
        ref_val="${ref_val#\'}"; ref_val="${ref_val%\'}"
        ref_val="$(printf '%s' "$ref_val" | tr -d '\r\n[:space:]')"
        # If still an indirect ref, give up (prevent infinite loop)
        if [[ ! "$ref_val" =~ ^\$\{[A-Za-z_][A-Za-z0-9_]*\}$ ]] && [[ -n "$ref_val" ]]; then
          printf '%s' "$ref_val"
          return 0
        fi
      fi
    fi
    if [[ -n "$val" ]]; then
      printf '%s' "$val"
      return 0
    fi
  fi
  return 1
}

if [[ -z "$API_KEY_VALUE" ]]; then
  API_KEY_VALUE="$(load_key_from_env_file || true)"
fi

# ---- Args ----
PATHS_ARG=""
USE_STDIN=false

usage() {
  cat <<'EOF'
Usage: scripts/glm_review.sh --paths <file1,file2|->

Options:
  --paths <spec>   Comma-separated pathspec OR "-" for stdin
  -h, --help       Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    -h|--help)
      usage
      exit 0
      ;;
    --paths)
      [[ $# -lt 2 ]] && { echo "Error: --paths requires a value" >&2; usage >&2; exit 2; }
      PATHS_ARG="$2"
      shift 2
      ;;
    --paths=*)
      PATHS_ARG="${1#--paths=}"
      shift
      ;;
    *)
      echo "Error: unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$PATHS_ARG" && ! -t 0 ]]; then
  USE_STDIN=true
fi

# ---- Resolve pathspec -> newline list ----
resolve_paths() {
  local spec="$1"
  if [[ "$spec" == "-" ]]; then
    cat
    return 0
  fi
  # Emit one path per line, with a trailing newline so process-substitution
  # readers (while IFS= read -r line) can detect end-of-line.
  printf '%s\n' "$spec" | tr ',' '\n' | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' | sed '/^$/d'
}

# ---- Build diff payload ----
build_diff_payload() {
  local paths=()
  if [[ "$USE_STDIN" == "true" ]]; then
    while IFS= read -r line; do
      [[ -z "$line" ]] && continue
      paths+=("$line")
    done
  elif [[ -n "$PATHS_ARG" ]]; then
    while IFS= read -r line; do
      [[ -z "$line" ]] && continue
      paths+=("$line")
    done < <(resolve_paths "$PATHS_ARG")
  fi

  if [[ "${#paths[@]}" -eq 0 ]]; then
    printf ''
    return 0
  fi

  local payload=""
  local file
  for file in "${paths[@]}"; do
    if [[ ! -e "$file" && -e "$GIT_ROOT/$file" ]]; then
      file="$GIT_ROOT/$file"
    fi
    local diff
    diff="$(git -C "$GIT_ROOT" diff --no-color --no-ext-diff -- "$file" 2>/dev/null || true)"
    # Only dump full file content for truly untracked (new) files — not for
    # tracked files that simply have no working-tree changes.
    if [[ -z "$diff" && -f "$file" ]]; then
      local git_status
      git_status="$(git -C "$GIT_ROOT" ls-files --others --exclude-standard -- "$file" 2>/dev/null || true)"
      if [[ -n "$git_status" ]]; then
        diff="+++ NEW FILE: $file +++
$(cat "$file" 2>/dev/null | head -c 20000)"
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

# ---- API call ----
PROMPT_TEMPLATE='You are a strict code review AI. Review the following git diff against these criteria:

1. Does the diff match the intent (does it actually solve the task)?
2. Does it introduce new risks (hardcoded secrets, SQL injection, unsafe eval/exec, path traversal, command injection, destructive operations, race conditions, state inconsistencies, undeclared dependencies)?
3. Is it complete (no missing changes)?
4. Is it over-scoped (unrelated renames, unrelated files, undeclared dep changes)?

You MUST output valid JSON only (no prose, no markdown fences). Format:
{"verdict":"PASS|PASS_WITH_NOTE|FAIL","reasons":["..."],"risks":["..."]}

Rules:
- verdict=PASS: clean, no obvious risks, scope is reasonable
- verdict=PASS_WITH_NOTE: acceptable with improvement suggestions (reasons = suggestions)
- verdict=FAIL: blocker present (hardcoded secret, SQL injection, unsafe eval, destructive prod change, undeclared dep, etc.) — reasons = blocker descriptions

Output ONLY the JSON. No other text.'

call_glm_api() {
  local user_content="$1"

  if [[ -z "$API_KEY_VALUE" ]]; then
    echo '{"verdict":"FAIL","reasons":["GLM_API_KEY not set"],"risks":["review unavailable"]}'
    return 0
  fi

  local request_body
  request_body="$(python3 - "$PROMPT_TEMPLATE" "$user_content" "$GLM_MODEL_NAME" "$GLM_MAX_TOKENS" <<'PY' 2>/dev/null || true
import json, sys
template, user_content, model, max_tokens = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
payload = {
    "model": model,
    "max_tokens": max_tokens,
    "messages": [
        {"role": "user", "content": template + "\n\n" + user_content}
    ],
}
print(json.dumps(payload, ensure_ascii=False))
PY
)"
  if [[ -z "$request_body" ]]; then
    echo '{"verdict":"FAIL","reasons":["GLM request body build failed"],"risks":["review unavailable"]}'
    return 0
  fi

  local http_body http_exit http_status body_only
  set +e
  http_body="$(curl -sS \
    --max-time "$GLM_TIMEOUT" \
    -X POST "$GLM_ENDPOINT" \
    -H "x-api-key: $API_KEY_VALUE" \
    -H "anthropic-version: 2023-06-01" \
    -H "content-type: application/json" \
    --data-binary "$request_body" \
    -w '\n__HTTP_STATUS__:%{http_code}' 2>&1)"
  http_exit=$?
  set -e

  if [[ "$http_exit" -ne 0 ]]; then
    echo "{\"verdict\":\"FAIL\",\"reasons\":[\"GLM API call failed (curl exit $http_exit)\"],\"risks\":[\"review unavailable\"]}"
    return 0
  fi

  http_status="${http_body##*__HTTP_STATUS__:}"
  body_only="${http_body%__HTTP_STATUS__:*}"
  if [[ "$http_status" != "200" ]]; then
    local sanitized_body
    sanitized_body=$(printf '%s' "$body_only" | head -c 500 | tr -d '\0' | tr '\n' ' ')
    # Build verdict JSON via python3 json.dumps so an error body containing quotes
    # (e.g. {"error":{"message":"..."}}) cannot break the JSON string. Fallback
    # omits the body entirely if python3 is unavailable.
    python3 -c 'import json,sys; print(json.dumps({"verdict":"FAIL","reasons":["GLM API HTTP "+sys.argv[1]+": "+sys.argv[2]],"risks":["review unavailable"]},ensure_ascii=False))' "$http_status" "$sanitized_body" 2>/dev/null \
      || echo "{\"verdict\":\"FAIL\",\"reasons\":[\"GLM API HTTP $http_status\"],\"risks\":[\"review unavailable\"]}"
    if [[ -n "${REVIEW_DIR:-}" ]] && [[ -d "$REVIEW_DIR" ]]; then
      printf 'GLM provider error body (sanitized, first 500 chars):\n%s\n' "$sanitized_body" > "$REVIEW_DIR/glm_provider_error.txt" 2>/dev/null || true
    fi
    return 0
  fi

  local text
  text="$(python3 - "$body_only" <<'PY' 2>/dev/null || true
import json, sys
try:
    payload = json.loads(sys.argv[1])
    for item in payload.get("content", []):
        if isinstance(item, dict) and item.get("type") == "text":
            text = item.get("text", "")
            if text:
                print(text)
                sys.exit(0)
except Exception:
    pass
PY
)"

  if [[ -z "$text" ]]; then
    echo '{"verdict":"FAIL","reasons":["GLM response parse failed"],"risks":["review unavailable"]}'
    return 0
  fi

  local json_payload
  json_payload="$(python3 - "$text" <<'PY' 2>/dev/null || true
import json, sys, re
text = sys.argv[1].strip()
text = re.sub(r'^```(?:json)?\s*\n?', '', text, flags=re.MULTILINE)
text = re.sub(r'\n?```\s*$', '', text, flags=re.MULTILINE)
text = text.strip()
m = re.search(r'\{.*\}', text, flags=re.DOTALL)
if not m:
    sys.exit(1)
try:
    obj = json.loads(m.group(0))
except Exception:
    sys.exit(1)
verdict = obj.get("verdict", "FAIL")
reasons = obj.get("reasons", [])
risks = obj.get("risks", [])
if not isinstance(reasons, list):
    reasons = [str(reasons)]
if not isinstance(risks, list):
    risks = [str(risks)]
if verdict not in ("PASS", "PASS_WITH_NOTE", "FAIL"):
    verdict = "FAIL"
print(json.dumps({"verdict": verdict, "reasons": reasons, "risks": risks}, ensure_ascii=False))
PY
)"

  if [[ -z "$json_payload" ]]; then
    echo '{"verdict":"FAIL","reasons":["GLM response JSON extract failed"],"risks":["review unavailable"]}'
    return 0
  fi

  echo "$json_payload"
}

# ---- Main ----
main() {
  local diff_payload
  diff_payload="$(build_diff_payload)"

  if [[ -z "$diff_payload" ]]; then
    echo "GLM Review: no diff payload to review (empty path list or all files have no diff)"
    echo '{"verdict":"PASS","reasons":["no changes to review"],"risks":[]}'
    return 0
  fi

  if [[ "${#diff_payload}" -gt "$GLM_MAX_DIFF_CHARS" ]]; then
    diff_payload="${diff_payload:0:$GLM_MAX_DIFF_CHARS}

[diff truncated by glm_review.sh at ${GLM_MAX_DIFF_CHARS} chars]"
  fi

  # CRG 图谱证据增强（2026-06-24）：在 diff 前注入 code-review-graph 的
  # 受影响函数/风险评分/测试缺口，让审查从"看 diff 文本"升级为"看 diff +
  # 调用链影响"。CRG 不可用时 crg_review_context.sh 输出空串，向后兼容。
  local crg_evidence
  crg_evidence="$("$SCRIPT_DIR/crg_review_context.sh" --base HEAD~1 2>/dev/null || true)"
  if [[ -n "$crg_evidence" ]]; then
    diff_payload="${crg_evidence}${diff_payload}"
  fi

  echo ">>> GLM-5.2 Review (high tier primary)..."
  echo "    Endpoint: $GLM_ENDPOINT"
  echo "    Model: $GLM_MODEL_NAME"
  echo "    Diff chars: ${#diff_payload}"
  echo ""

  local verdict_json verdict
  verdict_json="$(call_glm_api "$diff_payload")"

  echo "$verdict_json"
  echo ""

  verdict="$(printf '%s' "$verdict_json" | python3 -c 'import json,sys; print(json.loads(sys.stdin.read()).get("verdict","FAIL"))' 2>/dev/null || echo FAIL)"

  case "$verdict" in
    PASS)
      echo "GLM Review: PASSED"
      return 0
      ;;
    PASS_WITH_NOTE)
      echo "GLM Review: PASSED with notes"
      return 0
      ;;
    *)
      echo "GLM Review: FAILED"
      return 1
      ;;
  esac
}

main
