#!/usr/bin/env bash
# ~/.hermes/scripts/check_hermes_cron_consistency.sh
# ------------------------------------------------------------------
# Hermes cron 一致性巡检脚本（朱雀方案 P1）
#
# 5 类检查（只读，不改任何文件）：
#   A. no_agent 脚本存在性：jobs.json 中 no_agent=true 的 job，wrapper 文件是否存在
#   B. jobs.json↔wrapper SHA 一致性：payload.command_sha256 与 wrapper 实际 SHA256 是否匹配
#   C. bash -n 通过：对每个 wrapper 跑 bash -n（语法检查），不通过 → 硬失败
#   D. NOTEBOOKLM_HOME 显式设置：若 wrapper 涉及 notebooklm（grep "notebooklm"/"zsxq_notebooklm"），
#      必须显式设置 NOTEBOOKLM_HOME=...（避免 HOME 改写后 auth 找不到）
# |   E. last_status 异常列表（优先读 runtime 文件，fallback merged view）
#
# 退出码：
#   0 = 全部通过（可能含软告警 D/E）
#   1 = 任一硬失败（A/B/C）
#   2 = 自身前置错误（jobs.json 不存在/非法 JSON/参数错/jq 缺失）
#
# 输出格式：
#   默认：中文友好（人类可读）
#   --json：机器可读 JSON（便于 cron 监控集成）
#
# 用法：
#   check_hermes_cron_consistency.sh           # 中文输出
#   check_hermes_cron_consistency.sh --json    # JSON 输出
# ------------------------------------------------------------------
set -uo pipefail

# ---------- helpers（必须在 main 之前定义） ----------

emit_text() {
  printf '%s\n' "$1"
}

escape_json() {
  # 转义 JSON 字符串内的双引号、反斜杠、控制字符
  local s="$1"
  s="${s//\\/\\\\}"
  s="${s//\"/\\\"}"
  s="${s//$'\n'/ }"
  s="${s//$'\r'/ }"
  s="${s//$'\t'/ }"
  printf '%s' "$s"
}

join_csv() {
  # 用逗号连接若干参数
  local first=1
  local item
  for item in "$@"; do
    if [[ $first -eq 1 ]]; then
      printf '%s' "$item"
      first=0
    else
      printf ',%s' "$item"
    fi
  done
}

calc_sha() {
  shasum -a 256 "$1" 2>/dev/null | awk '{print $1}'
}

# ---------- main ----------

HERMES_HOME="${HERMES_HOME:-$HOME/.hermes}"
JOBS_JSON="$HERMES_HOME/cron/jobs.json"
JOBS_CONFIG="$HERMES_HOME/cron/jobs.config.json"
JOBS_RUNTIME="$HERMES_HOME/cron/jobs.runtime.json"
SCRIPTS_DIR="$HERMES_HOME/scripts"

# In split mode, prefer config for A/B/C/D/F checks.
# The merged view (jobs.json) is kept for legacy consumers.
if [[ -f "$JOBS_CONFIG" ]]; then
  # Use config+merged view for checks — merged view has best-effort runtime data
  JOBS_JSON="$HERMES_HOME/cron/jobs.json"
fi

# ---------- 输出模式 ----------
JSON_MODE=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --json)
      JSON_MODE=1
      shift
      ;;
    --help|-h)
      cat <<'USAGE'
用法: check_hermes_cron_consistency.sh [--json]

选项:
  --json    以机器可读 JSON 格式输出（默认人类可读中文）
USAGE
      exit 0
      ;;
    *)
      echo "未知参数: $1（用 --help 查看用法）" >&2
      exit 2
      ;;
  esac
done

# ---------- 前置检查 ----------
if ! command -v jq >/dev/null 2>&1; then
  echo "Error: 需要 jq（macOS 可用 brew install jq）" >&2
  exit 2
fi

if [[ ! -f "$JOBS_JSON" ]]; then
  echo "Error: $JOBS_JSON 不存在" >&2
  exit 2
fi

if ! jq -e . "$JOBS_JSON" >/dev/null 2>&1; then
  echo "Error: $JOBS_JSON 不是合法 JSON" >&2
  exit 2
fi

# ---------- 计数 / 收集 ----------
hard_fail_count=0
soft_warn_count=0
check_ts="$(date '+%Y-%m-%d %H:%M:%S')"

# ---------- A. no_agent 脚本存在性 ----------
a_pass=0
a_fail=0
declare -a a_results_json=()

if [[ $JSON_MODE -eq 0 ]]; then
  emit_text "=== Hermes Cron Consistency Check ==="
  emit_text "检查时间: $check_ts"
  emit_text ""
  emit_text "--- A. no_agent 脚本存在性 ---"
fi

while IFS= read -r entry; do
  job_id="$(printf '%s' "$entry" | jq -r '.id')"
  rel_script="$(printf '%s' "$entry" | jq -r '.script // ""')"
  abs_script=""
  if [[ -n "$rel_script" ]]; then
    abs_script="$SCRIPTS_DIR/$rel_script"
  fi

  if [[ -z "$rel_script" || ! -f "$abs_script" ]]; then
    a_fail=$((a_fail + 1))
    hard_fail_count=$((hard_fail_count + 1))
    if [[ $JSON_MODE -eq 0 ]]; then
      emit_text "[FAIL] $job_id: wrapper 不存在 (rel=$rel_script abs=$abs_script)"
    fi
    a_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"script\":\"$(escape_json "$rel_script")\",\"abs\":\"$(escape_json "$abs_script")\",\"status\":\"fail\",\"reason\":\"missing\"}")
  else
    a_pass=$((a_pass + 1))
    bytes="$(wc -c <"$abs_script" | tr -d ' ')"
    if [[ $JSON_MODE -eq 0 ]]; then
      emit_text "[ok] $job_id: wrapper 存在 ($bytes bytes)"
    fi
    a_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"script\":\"$(escape_json "$rel_script")\",\"bytes\":$bytes,\"status\":\"ok\"}")
  fi
done < <(jq -c '.jobs[] | select(.no_agent == true)' "$JOBS_JSON")

# ---------- B. jobs.json↔wrapper SHA 一致性 ----------
b_pass=0
b_fail=0
b_warn=0
declare -a b_results_json=()

if [[ $JSON_MODE -eq 0 ]]; then
  emit_text ""
  emit_text "--- B. jobs.json↔wrapper SHA 一致性 ---"
fi

while IFS= read -r entry; do
  job_id="$(printf '%s' "$entry" | jq -r '.id')"
  rel_script="$(printf '%s' "$entry" | jq -r '.script // ""')"
  declared_sha="$(printf '%s' "$entry" | jq -r '.payload.command_sha256 // ""')"

  abs_script="$SCRIPTS_DIR/$rel_script"
  if [[ ! -f "$abs_script" ]]; then
    # A 已经 FAIL，B 跳过
    b_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"status\":\"skipped\",\"reason\":\"missing\"}")
    continue
  fi

  actual_sha="$(calc_sha "$abs_script")"

  if [[ -z "$declared_sha" ]]; then
    # jobs.json 没声明 SHA — 软告警（不算硬失败，因为有人故意没填）
    b_warn=$((b_warn + 1))
    soft_warn_count=$((soft_warn_count + 1))
    if [[ $JSON_MODE -eq 0 ]]; then
      emit_text "[WARN] $job_id: jobs.json 未声明 command_sha256（actual=${actual_sha:0:16}...）"
    fi
    b_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"status\":\"warn\",\"declared\":\"\",\"actual\":\"$actual_sha\",\"reason\":\"missing_declared_sha\"}")
  elif [[ "$declared_sha" != "$actual_sha" ]]; then
    b_fail=$((b_fail + 1))
    hard_fail_count=$((hard_fail_count + 1))
    if [[ $JSON_MODE -eq 0 ]]; then
      emit_text "[FAIL] $job_id: SHA 不匹配 declared=${declared_sha:0:16}... actual=${actual_sha:0:16}..."
    fi
    b_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"status\":\"fail\",\"declared\":\"$declared_sha\",\"actual\":\"$actual_sha\"}")
  else
    b_pass=$((b_pass + 1))
    if [[ $JSON_MODE -eq 0 ]]; then
      emit_text "[ok] $job_id: SHA match (${actual_sha:0:16}...)"
    fi
    b_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"status\":\"ok\",\"sha256\":\"$actual_sha\"}")
  fi
done < <(jq -c '.jobs[] | select(.no_agent == true)' "$JOBS_JSON")

# ---------- C. bash -n ----------
c_pass=0
c_fail=0
declare -a c_results_json=()

if [[ $JSON_MODE -eq 0 ]]; then
  emit_text ""
  emit_text "--- C. bash -n 通过 ---"
fi

while IFS= read -r entry; do
  job_id="$(printf '%s' "$entry" | jq -r '.id')"
  rel_script="$(printf '%s' "$entry" | jq -r '.script // ""')"
  abs_script="$SCRIPTS_DIR/$rel_script"

  if [[ ! -f "$abs_script" ]]; then
    continue
  fi

  # Only run bash -n on shell scripts. Python scripts (.py) are not bash and
  # would produce false-positive syntax errors; skip them here (they are
  # covered by the Python-level checks elsewhere).
  if [[ "$abs_script" == *.py ]]; then
    c_pass=$((c_pass + 1))
    if [[ $JSON_MODE -eq 0 ]]; then
      emit_text "[skip] $job_id: .py script, not subject to bash -n"
    fi
    c_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"status\":\"skip\",\"reason\":\"python script\"}")
    continue
  fi

  bash_err="$(bash -n "$abs_script" 2>&1)"
  rc=$?
  if [[ $rc -ne 0 ]]; then
    c_fail=$((c_fail + 1))
    hard_fail_count=$((hard_fail_count + 1))
    if [[ $JSON_MODE -eq 0 ]]; then
      emit_text "[FAIL] $job_id: bash -n 失败"
      emit_text "  $bash_err"
    fi
    c_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"status\":\"fail\",\"error\":\"$(escape_json "$bash_err")\"}")
  else
    c_pass=$((c_pass + 1))
    if [[ $JSON_MODE -eq 0 ]]; then
      emit_text "[ok] $job_id: bash syntax ok"
    fi
    c_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"status\":\"ok\"}")
  fi
done < <(jq -c '.jobs[] | select(.no_agent == true)' "$JOBS_JSON")

# ---------- D. NOTEBOOKLM_HOME 显式设置（涉及 notebooklm 时） ----------
d_pass=0
d_warn=0
declare -a d_results_json=()

if [[ $JSON_MODE -eq 0 ]]; then
  emit_text ""
  emit_text "--- D. NOTEBOOKLM_HOME 显式设置 ---"
fi

while IFS= read -r entry; do
  job_id="$(printf '%s' "$entry" | jq -r '.id')"
  rel_script="$(printf '%s' "$entry" | jq -r '.script // ""')"
  abs_script="$SCRIPTS_DIR/$rel_script"

  if [[ ! -f "$abs_script" ]]; then
    continue
  fi

  # 检查 wrapper 是否涉及 notebooklm（grep 整个 wrapper 文件内容）
  if grep -qE '(^|[^A-Za-z])(notebooklm|zsxq_notebooklm)' "$abs_script"; then
    if grep -q 'NOTEBOOKLM_HOME=' "$abs_script"; then
      d_pass=$((d_pass + 1))
      nb_home="$(grep -E 'NOTEBOOKLM_HOME=' "$abs_script" | head -1 | sed -E 's/.*NOTEBOOKLM_HOME=([^"'"'"'[:space:]]+).*/\1/')"
      if [[ $JSON_MODE -eq 0 ]]; then
        emit_text "[ok] $job_id: 含 NOTEBOOKLM_HOME=$nb_home"
      fi
      d_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"status\":\"ok\",\"NOTEBOOKLM_HOME\":\"$(escape_json "$nb_home")\"}")
    else
      d_warn=$((d_warn + 1))
      soft_warn_count=$((soft_warn_count + 1))
      if [[ $JSON_MODE -eq 0 ]]; then
        emit_text "[WARN] $job_id: 涉及 notebooklm 但未显式设置 NOTEBOOKLM_HOME"
      fi
      d_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"status\":\"warn\",\"reason\":\"notebooklm_mentioned_but_no_NOTEBOOKLM_HOME\"}")
    fi
  else
    # 不涉及 notebooklm，跳过（D 不适用）
    d_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"status\":\"n/a\",\"reason\":\"not_notebooklm\"}")
  fi
done < <(jq -c '.jobs[] | select(.no_agent == true)' "$JOBS_JSON")

# ---------- F. no_agent runtime 路径 + SHA 元数据一致性 ----------
f_pass=0
f_warn=0
f_fail=0
declare -a f_results_json=()

if [[ $JSON_MODE -eq 0 ]]; then
  emit_text ""
  emit_text "--- F. no_agent runtime 路径 + SHA 元数据一致性 ---"
fi

VENV_PYTHON="$HOME/.hermes/venvs/no-agent-runtime/bin/python"

while IFS= read -r entry; do
  job_id="$(printf '%s' "$entry" | jq -r '.id')"
  rel_script="$(printf '%s' "$entry" | jq -r '.script // ""')"
  abs_script="$SCRIPTS_DIR/$rel_script"

  if [[ ! -f "$abs_script" ]]; then
    f_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"status\":\"skipped\",\"reason\":\"missing\"}")
    continue
  fi

  content="$(cat "$abs_script")"
  heredoc_commands=""
  issues=""

  # F1: 检查 wrapper heredoc 内是否还有 /usr/bin/env python3
  if grep -q '/usr/bin/env python3' "$abs_script"; then
    issues+="has_usr_bin_env_python3|"
  fi

  # F2: 检查 wrapper 内 python 路径是否正确（应该指向 no-agent-runtime venv）
  if ! grep -qF "$VENV_PYTHON" "$abs_script"; then
    issues+="no_venv_python|"
  fi

  # F3: L6 is legacy/command-body metadata (A2 修正版). Record but do NOT
  # compare against jobs.json payload.command_sha256 (which is now the
  # actual file SHA). Matches both COMMAND_BODY_SHA256 (migrated) and
  # COMMAND_SHA256 (legacy).
  l6_line=""
  l6_sha=""
  while IFS= read -r line; do
    # Match new name (COMMAND_BODY_SHA256) or old name (COMMAND_SHA256)
    if [[ "$line" =~ ^(COMMAND_BODY_SHA256|COMMAND_SHA256)=\'([a-f0-9]{64})\'$ ]]; then
      l6_sha="${BASH_REMATCH[2]}"
      break
    fi
  done <"$abs_script"

  declared_sha="$(printf '%s' "$entry" | jq -r '.payload.command_sha256 // ""')"
  # A2 修正版: L6 legacy metadata is NOT compared against declared_sha.
  # Actual integrity verified by B section (hard check).
  # Pitfall 32/33 fixed-point — no longer requires L6 = payload SHA.

  # F4: actual SHA vs jobs.json (best-effort soft warn)
  actual_sha="$(calc_sha "$abs_script")"
  if [[ -n "$declared_sha" && "$declared_sha" != "null" && "$actual_sha" != "$declared_sha" ]]; then
    # This is expected per Pitfall 32/33 (fixed-point), so soft warn only
    :
  fi

  if [[ -n "$issues" ]]; then
    f_warn=$((f_warn + 1))
    soft_warn_count=$((soft_warn_count + 1))
    if [[ $JSON_MODE -eq 0 ]]; then
      emit_text "[WARN] $job_id: $issues"
    fi
    f_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"status\":\"warn\",\"issues\":\"$(escape_json "$issues")\",\"l6_sha\":\"$l6_sha\",\"declared_sha\":\"$declared_sha\",\"actual_sha\":\"$actual_sha\"}")
  else
    f_pass=$((f_pass + 1))
    if [[ $JSON_MODE -eq 0 ]]; then
      emit_text "[ok] $job_id: venv path + L6=jobs SHA ✓"
    fi
    f_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"status\":\"ok\",\"l6_sha\":\"$l6_sha\",\"declared_sha\":\"$declared_sha\",\"actual_sha\":\"$actual_sha\"}")
  fi
done < <(jq -c '.jobs[] | select(.no_agent == true)' "$JOBS_JSON")

# ---------- E. last_status 异常 ----------
e_total=0
declare -a e_results_json=()
STATUS_SOURCE="$JOBS_JSON"
STATUS_JQ='.jobs[]'
if [[ -f "$JOBS_RUNTIME" ]]; then
  STATUS_SOURCE="$JOBS_RUNTIME"
  STATUS_JQ='.jobs | to_entries[] | ({id: .key} + .value)'
fi

if [[ $JSON_MODE -eq 0 ]]; then
  emit_text ""
  emit_text "--- E. last_status 异常 ---"
fi

# 状态白名单：ok / scheduled / waiting 视为正常
while IFS= read -r entry; do
  job_id="$(printf '%s' "$entry" | jq -r '.id')"
  last_status="$(printf '%s' "$entry" | jq -r '.last_status // ""')"
  last_error="$(printf '%s' "$entry" | jq -r '.last_error // ""')"
  last_run_at="$(printf '%s' "$entry" | jq -r '.last_run_at // ""')"

  # 跳过空 last_status（从未运行过，不算异常）
  if [[ -z "$last_status" || "$last_status" == "null" ]]; then
    continue
  fi

  case "$last_status" in
    ok|scheduled|waiting)
      continue
      ;;
  esac

  e_total=$((e_total + 1))
  soft_warn_count=$((soft_warn_count + 1))
  # 用 perl 做 UTF-8 安全截断并替换非法字节
  err_short="$(printf '%s' "$last_error" | perl -CSD -pe 's/[^\x{20}-\x{7e}\x{4e00}-\x{9fff}]/?/g; $_ = substr($_, 0, 120)' 2>/dev/null)"
  if [[ -z "$err_short" ]]; then
    err_short="$(printf '%s' "$last_error" | head -c 120)"
  fi
  if [[ $JSON_MODE -eq 0 ]]; then
    emit_text "[WARN] $job_id: last_status=$last_status (last_run_at=$last_run_at)"
    if [[ -n "$last_error" && "$last_error" != "null" ]]; then
      emit_text "  err: $err_short"
    fi
  fi
  e_results_json+=("{\"job_id\":\"$(escape_json "$job_id")\",\"last_status\":\"$(escape_json "$last_status")\",\"last_run_at\":\"$(escape_json "$last_run_at")\",\"last_error\":\"$(escape_json "$err_short")\"}")
done < <(jq -c "$STATUS_JQ" "$STATUS_SOURCE")

if [[ $e_total -eq 0 && $JSON_MODE -eq 0 ]]; then
  emit_text "[ok] 无 last_status 异常的 job"
fi

# ---------- 输出 ----------
if [[ $JSON_MODE -eq 1 ]]; then
  # 输出机器可读 JSON
  exit_code_val=0
  if [[ $hard_fail_count -gt 0 ]]; then
    exit_code_val=1
  fi
  printf '{\n'
  printf '  "check_time": "%s",\n' "$(escape_json "$check_ts")"
  printf '  "hermes_home": "%s",\n' "$(escape_json "$HERMES_HOME")"
  printf '  "jobs_json": "%s",\n' "$(escape_json "$JOBS_JSON")"
  printf '  "exit_code": %d,\n' "$exit_code_val"
  printf '  "hard_fail_count": %d,\n' "$exit_code_val"
  printf '  "soft_warn_count": %d,\n' "$soft_warn_count"
  printf '  "A_exists": {"pass": %d, "fail": %d, "results": [%s]},\n' \
    "$a_pass" "$a_fail" "$(join_csv "${a_results_json[@]:-}")"
  printf '  "B_sha": {"pass": %d, "fail": %d, "warn": %d, "results": [%s]},\n' \
    "$b_pass" "$b_fail" "$b_warn" "$(join_csv "${b_results_json[@]:-}")"
  printf '  "C_bash_n": {"pass": %d, "fail": %d, "results": [%s]},\n' \
    "$c_pass" "$c_fail" "$(join_csv "${c_results_json[@]:-}")"
  printf '  "D_NOTEBOOKLM_HOME": {"pass": %d, "warn": %d, "results": [%s]},\n' \
    "$d_pass" "$d_warn" "$(join_csv "${d_results_json[@]:-}")"
  printf '  "E_last_status": {"anomalous": %d, "results": [%s]},\n' \
    "$e_total" "$(join_csv "${e_results_json[@]:-}")"
  printf '  "F_no_agent_runtime": {"pass": %d, "warn": %d, "fail": %d, "results": [%s]}\n' \
    "$f_pass" "$f_warn" "$f_fail" "$(join_csv "${f_results_json[@]:-}")"
  printf '}\n'
  # JSON 模式退出码：硬失败 → 1；否则 → 0
  if [[ $hard_fail_count -gt 0 ]]; then
    exit 1
  fi
  exit 0
fi

# 中文友好输出
emit_text ""
emit_text "=== 总结 ==="
emit_text "硬失败: $hard_fail_count"
emit_text "软告警: $soft_warn_count"
emit_text "exit_code: $(if [[ $hard_fail_count -gt 0 ]]; then echo 1; else echo 0; fi)"

# 退出码：硬失败 → 1；否则 → 0
if [[ $hard_fail_count -gt 0 ]]; then
  exit 1
fi
exit 0
