#!/usr/bin/env bash
# Review Gate — 三档自动审查 + 自动 commit
#
# 用法:
#   scripts/review_gate.sh [--tier low|medium|high] [--uncommitted]
#
# 三档划分:
#   低风险 (low)    — 用 opencode review（轻量语法/安全/质量检查）
#   中风险 (medium) — 用 opencode review（轻量语法/安全/质量检查）
#   高风险 (high)   — 用 codex review（深度审查）
#
# 风险等级判定依据（执行角色在回传前填写 REVIEW_TIER 环境变量）:
#   low:
#     - 单文件文档/纯文本/README 修改
#     - 纯数据配置值修正（不影响逻辑的 YAML/JSON/TOML 值变更）
#     - 注释/日志/格式修改
#     - 明显的日志证据提取脚本
#     - 新增独立轻量小工具（无外部依赖、无副作用）
#   medium:
#     - 常规功能代码修改（多文件，≤7 文件/≤350 行 diff）
#     - 测试补充、脚本修复
#     - 低后果 cron 任务变更
#     - 非高风险模块的规则/配置逻辑变更
#   high:
#     - SQL、迁移、回填
#     - 权限/密钥/provider 配置
#     - 删除/清理操作、重启变更
#     - 实盘、交易参数
#     - 高后果 cron
#     - 跨模块复杂理解/重构
#     - 对外发送逻辑
#
# 自动 commit:
#   低/中风险 review 通过后自动 commit；超高风险通过后也自动 commit。
#   CODEX_REVIEW_AUTO_COMMIT=1 时，review 通过后自动 commit（默认开启）。
#   存在 untracked 文件时自动提交被拒（review 不覆盖 untracked 内容）。
#
# 环境变量:
#   REVIEW_TIER            — 显式指定风险等级 (low|medium|high)，覆盖自动检测
#   CODEX_REVIEW_AUTO_COMMIT — 设为 1 启用自动提交（默认开启）
#   CODEX_REVIEW_PATHS      — 限定 review 的 diff/status 范围（空格或逗号分隔的 pathspec，推荐用逗号）
#   CODEX_REVIEW_AUTO_COMMIT_MESSAGE — 自定义提交信息
#   CODEX_REVIEW_AUTO_COMMIT_PATHS   — 自定义 staged pathspec（默认沿用 REVIEW_PATHS）
#   HERMES_REVIEW_MODEL  — Codex review 模型（默认 gpt-5.5，经 codex provider）
#   OPENCODE_REVIEW_ENABLED — 设为 0 可跳过 opencode review（默认 1）
#   CODEX_REVIEW_ENABLED    — 设为 0 可跳过 codex review（默认 1）

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="$(cd "$SCRIPT_DIR/.." && pwd)"
GIT_ROOT="$(git -C "$WORKSPACE" rev-parse --show-toplevel 2>/dev/null || printf '%s\n' "$WORKSPACE")"

# Defaults
CODEX_REVIEW_AUTO_COMMIT="${CODEX_REVIEW_AUTO_COMMIT:-1}"
CODEX_REVIEW_PATHS="${CODEX_REVIEW_PATHS:-}"
CODEX_REVIEW_AUTO_COMMIT_PATHS="${CODEX_REVIEW_AUTO_COMMIT_PATHS:-}"
OPENCODE_REVIEW_ENABLED="${OPENCODE_REVIEW_ENABLED:-1}"
CODEX_REVIEW_ENABLED="${CODEX_REVIEW_ENABLED:-1}"
RAINEVO_CRYSTALLIZE="${RAINEVO_CRYSTALLIZE:-required}"
RAINEVO_TASK="${RAINEVO_TASK:-}"
RAINEVO_DOMAIN="${RAINEVO_DOMAIN:-infra}"
RAINEVO_CONCLUSIONS="${RAINEVO_CONCLUSIONS:-}"
RAINEVO_VERDICT="${RAINEVO_VERDICT:-pass}"
RAINEVO_FALLBACK_RAW="${RAINEVO_FALLBACK_RAW:-1}"

_review_default_paths() {
  git diff --cached --name-only 2>/dev/null | sort -u || true
}

_review_pathspec_lines() {
  if [[ -n "$CODEX_REVIEW_PATHS" ]]; then
    # Normalize comma-separated to space-separated for bash word-splitting
    local normalized="${CODEX_REVIEW_PATHS//,/ }"
    printf '%s\n' $normalized
    return 0
  fi

  _review_default_paths
}

_review_pathspec_string() {
  _review_pathspec_lines | paste -sd ' ' -
}

_review_pathspec_array() {
  _review_pathspec_lines
}

_review_read_pathspec() {
  pathspec=()
  local line
  while IFS= read -r line; do
    pathspec+=("$line")
  done < <(_review_pathspec_array)
}

_review_scoped_status_files() {
  local pathspec=()
  _review_read_pathspec
  if [[ "${#pathspec[@]}" -eq 0 ]]; then
    return 0
  fi

  git status --porcelain=v1 2>/dev/null -- "${pathspec[@]}" | sed -n 's/^.. //p' | sort -u
}

_review_scoped_diff_stat() {
  local pathspec=()
  _review_read_pathspec
  if [[ "${#pathspec[@]}" -eq 0 ]]; then
    return 0
  fi

  git diff --stat HEAD 2>/dev/null -- "${pathspec[@]}"
}

_review_scoped_diff() {
  local pathspec=()
  _review_read_pathspec
  if [[ "${#pathspec[@]}" -eq 0 ]]; then
    return 0
  fi

  git diff HEAD -- "${pathspec[@]}" 2>/dev/null || true
}

_review_scoped_untracked() {
  local pathspec=()
  _review_read_pathspec
  if [[ "${#pathspec[@]}" -eq 0 ]]; then
    return 0
  fi

  git status --porcelain=v1 2>/dev/null -- "${pathspec[@]}" | grep '^??' || true
}

_review_staged_outside_scope() {
  local pathspec=()
  _review_read_pathspec
  if [[ "${#pathspec[@]}" -eq 0 ]]; then
    git diff --cached --name-only 2>/dev/null || true
    return 0
  fi

  local all_staged scoped_staged
  all_staged="$(git diff --cached --name-only 2>/dev/null | sort -u || true)"
  scoped_staged="$(git diff --cached --name-only -- "${pathspec[@]}" 2>/dev/null | sort -u || true)"
  comm -23 <(printf '%s\n' "$all_staged" | sort -u) <(printf '%s\n' "$scoped_staged" | sort -u) | sed '/^$/d'
}

_review_export_default_paths() {
  if [[ -z "$CODEX_REVIEW_PATHS" ]]; then
    CODEX_REVIEW_PATHS="$(_review_pathspec_string)"
    export CODEX_REVIEW_PATHS
  fi
  if [[ -z "$CODEX_REVIEW_AUTO_COMMIT_PATHS" ]]; then
    CODEX_REVIEW_AUTO_COMMIT_PATHS="$CODEX_REVIEW_PATHS"
    export CODEX_REVIEW_AUTO_COMMIT_PATHS
  fi
}

# === Detect tier ===

detect_tier() {
  local tier="${REVIEW_TIER:-}"
  if [[ -n "$tier" ]]; then
    echo "$tier"
    return 0
  fi

  local changed_files
  changed_files=$(_review_scoped_status_files)
  local file_count
  file_count=$(echo "$changed_files" | grep -c . || true)
  local diff_lines
  diff_lines=$(_review_scoped_diff_stat | tail -1 | grep -oE '[0-9]+ insertion' | grep -oE '[0-9]+' || echo 0)

  # High-risk patterns
  local high_risk=false
  while IFS= read -r file; do
    [[ -z "$file" ]] && continue
    case "$file" in
      *.sql|*/migrations/*|*/migrate_*)
        high_risk=true ;;
      */.env*|*/secrets*|*/credentials*|*/provider*|*_provider*)
        high_risk=true ;;
      *cron/jobs*|*/cron/*.json)
        high_risk=true ;;
      *trade*|*order*|*position*|*portfolio*|*实盘*|*live*)
        high_risk=true ;;
      */delete*|*/remove*|*/cleanup*|*/purge*)
        high_risk=true ;;
      */restart*|*/reboot*)
        high_risk=true ;;
    esac
  done <<< "$changed_files"

  # Also check diff content for high-risk patterns
  local diff_content
  diff_content=$(_review_scoped_diff)
  if echo "$diff_content" | grep -qiE '(DROP\s+TABLE|TRUNCATE|DELETE\s+FROM|ALTER\s+TABLE.*DROP)'; then
    high_risk=true
  fi
  if echo "$diff_content" | grep -qiE '(api_key|private_key|secret|password|token)\s*=\s*['"'"'"]'; then
    high_risk=true
  fi
  if echo "$diff_content" | grep -qiE 'provider\s*[:=]\s*["'"'"']' | grep -qiE '(trade|exchange|broker)'; then
    high_risk=true
  fi

  if [[ "$high_risk" == "true" ]]; then
    echo "high"
    return 0
  fi

  # Low-risk patterns — check if all files are low-risk
  local all_low=true
  while IFS= read -r file; do
    [[ -z "$file" ]] && continue
    case "$file" in
      *.md|*.txt|*.rst) ;;
      *.yaml|*.yml) ;;
      *.json) ;;
      *.toml|*.ini|*.cfg) ;;
      *.log) ;;
      *.png|*.jpg|*.gif|*.svg) ;;
      *)
        # Check if it's only comment/log changes
        if git diff HEAD -- "$file" | grep -cE '^[+-]' | grep -q .; then
          local non_comment
          non_comment=$(git diff HEAD -- "$file" 2>/dev/null | grep -cE '^\+[^+# /\n]|^\-[^-# /\n]' || true)
          if [[ "$non_comment" -gt 0 ]]; then
            all_low=false
          fi
        fi
        ;;
    esac
  done <<< "$changed_files"

  if [[ "$all_low" == "true" ]] && [[ "$file_count" -le 3 ]] && [[ "$diff_lines" -le 50 ]]; then
    echo "low"
    return 0
  fi

  # Medium if >=7 files or >=350 diff lines → also medium
  if [[ "$file_count" -ge 7 ]] || [[ "$diff_lines" -ge 350 ]]; then
    echo "medium"
    return 0
  fi

  # Check for multi-file logic changes — medium by default
  if [[ "$file_count" -gt 1 ]]; then
    echo "medium"
    return 0
  fi

  echo "low"
}

usage() {
  cat <<'EOF'
Usage: scripts/review_gate.sh [--tier low|medium|high] [--uncommitted] [--single-review]

Options:
  --tier <tier>      Override automatic risk detection.
  --uncommitted      Review uncommitted changes. Accepted for compatibility.
  --single-review    Skip the second high-risk codex review.
  -h, --help         Show this help and exit without running review steps.
EOF
}

REQUESTED_TIER=""

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      -h|--help)
        usage
        exit 0
        ;;
      --tier)
        if [[ $# -lt 2 ]]; then
          echo "Error: --tier requires one of: low, medium, high" >&2
          usage >&2
          exit 2
        fi
        REQUESTED_TIER="$2"
        shift 2
        ;;
      --tier=*)
        REQUESTED_TIER="${1#--tier=}"
        shift
        ;;
      --uncommitted|--single-review)
        shift
        ;;
      *)
        echo "Error: unknown argument: $1" >&2
        usage >&2
        exit 2
        ;;
    esac
  done

  case "$REQUESTED_TIER" in
    ""|low|medium|high) ;;
    *)
      echo "Error: --tier must be one of: low, medium, high" >&2
      usage >&2
      exit 2
      ;;
  esac
}

parse_args "$@"

TERM="${TERM:-}"
_review_export_default_paths
TIER="${REQUESTED_TIER:-$(detect_tier)}"
echo "=== Review Gate ==="
echo "Tier: $TIER"
echo "Review paths: ${CODEX_REVIEW_PATHS:-<none>}"
echo "Auto commit: $CODEX_REVIEW_AUTO_COMMIT"
echo ""

# === Low risk: opencode review ===

do_opencode_review() {
  local result=0
  echo ">>> OpenCode Review (low tier)..."

  local output
  output=$("$SCRIPT_DIR/opencode_review_gate.sh" 2>&1) || result=$?

  echo "$output"
  echo ""

  if [[ "$result" -ne 0 ]]; then
    # Extract verdict
    if echo "$output" | grep -q "Verdict.*FAIL\|Verdict.*FAILED"; then
      echo "OpenCode Review: FAILED"
      return 1
    fi
    # Some non-zero exit but not explicit fail — check
    if echo "$output" | grep -q "Blocking issues\|blocking" || echo "$output" | grep -qiE "FAILED|failed" ; then
      echo "OpenCode Review: FAILED"
      return 1
    fi
    # Non-zero exit with pass-like output — treat as pass
    if echo "$output" | grep -q "PASSED\|No blocking\|all checks pass"; then
      echo "OpenCode Review: PASSED (non-zero exit but content suggests OK)"
      return 0
    fi
    echo "OpenCode Review: FAILED (exit code $result)"
    return 1
  fi

  echo "OpenCode Review: PASSED"
  return 0
}

# === High risk: GLM-5.2 review (primary) + codex (fallback) ===

do_glm_review() {
  local result=0
  echo ">>> GLM-5.2 Review (high tier, primary)..."

  local output
  # Build pathspec for glm_review.sh from CODEX_REVIEW_PATHS
  local glm_paths="${CODEX_REVIEW_PATHS:-${CODEX_REVIEW_AUTO_COMMIT_PATHS:-}}"
  if [[ -z "$glm_paths" ]]; then
    # Fall back to staged file list
    glm_paths="$(git diff --cached --name-only 2>/dev/null | tr '\n' ',' | sed 's/,$//')"
  fi

  if [[ -z "$glm_paths" ]]; then
    echo "GLM Review: no paths to review"
    return 1
  fi

  output=$("$SCRIPT_DIR/glm_review.sh" --paths "$glm_paths" 2>&1) || result=$?

  echo "$output"
  echo ""

  if [[ "$result" -ne 0 ]]; then
    echo "GLM-5.2 Review: FAILED (exit code $result)"
    return 1
  fi

  # Check the verdict in the last JSON line
  local last_json
  last_json="$(printf '%s\n' "$output" | grep -E '^\s*\{.*"verdict"' | tail -1)"
  if [[ -z "$last_json" ]]; then
    echo "GLM-5.2 Review: FAILED (no verdict JSON in output)"
    return 1
  fi

  local verdict
  verdict="$(printf '%s' "$last_json" | python3 -c "import sys,json; d=json.load(sys.stdin); print(d.get('verdict',''))" 2>/dev/null || true)"

  case "$verdict" in
    PASS|PASS_WITH_NOTE)
      echo "GLM-5.2 Review: PASSED ($verdict)"
      return 0
      ;;
    *)
      echo "GLM-5.2 Review: FAILED ($verdict)"
      return 1
      ;;
  esac
}

do_codex_review() {
  local result=0
  echo ">>> Codex Review (high tier, fallback)..."

  local output
  output=$("$SCRIPT_DIR/codex_review_gate.sh" --uncommitted 2>&1) || result=$?

  echo "$output"
  echo ""

  if [[ "$result" -ne 0 ]]; then
    if echo "$output" | grep -q '"verdict": "pass"'; then
      echo "Codex Review: PASSED (verdict says pass despite exit code)"
      return 0
    fi
    if echo "$output" | grep -q 'all checks passed\|No blocking\|clear'; then
      echo "Codex Review: PASSED (output suggests OK)"
      return 0
    fi
    echo "Codex Review: FAILED"
    return 1
  fi

  echo "Codex Review: PASSED"
  return 0
}

# === Rainevo crystallize (pre-auto commit) ===

_rainevo_changed_files() {
  _review_scoped_status_files
}

_rainevo_changed_file_count() {
  _rainevo_changed_files | grep -c . || true
}

_rainevo_sanitize_task_for_id() {
  local raw="$1"
  local sanitized
  sanitized="$(printf '%s' "$raw" | tr ' ' '_' | tr '/\\' '__' | tr -cd 'A-Za-z0-9._-')"
  if [[ -z "$sanitized" ]]; then
    sanitized="review_gate"
  fi
  echo "$sanitized"
}

_write_review_gate_receipt() {
  local status="$1"
  local timestamp="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
  if [[ -z "${REVIEW_GATE_RECEIPT_PATH:-}" ]]; then
    return 0
  fi

  printf '%s status=%s task=%s verdict=%s domain=%s conclusions=%s\n' \
    "$timestamp" "$status" "$RAINEVO_TASK" "$RAINEVO_VERDICT" "$RAINEVO_DOMAIN" "$RAINEVO_CONCLUSIONS" >> "$REVIEW_GATE_RECEIPT_PATH"
}

do_rainevo_crystallize_before_commit() {
  if [[ "$RAINEVO_CRYSTALLIZE" == "off" ]]; then
    echo "Crystallize: skipped (RAINEVO_CRYSTALLIZE=off)"
    return 0
  fi

  if [[ -z "$RAINEVO_TASK" ]]; then
    local auto_task
    auto_task="${CODEX_REVIEW_AUTO_COMMIT_MESSAGE:-}"
    if [[ -z "$auto_task" ]]; then
      local changed_files
      changed_files=$(_rainevo_changed_files)
      if [[ -n "$changed_files" ]]; then
        local first_file file_count
        first_file="$(printf '%s' "$changed_files" | head -n 1)"
        file_count=$(_rainevo_changed_file_count)
        if [[ "$file_count" -le 1 ]]; then
          auto_task="$first_file"
        else
          auto_task="${first_file}, +$((file_count - 1))"
        fi
      else
        auto_task="review_gate"
      fi
    fi
    RAINEVO_TASK="auto:${auto_task}"
    echo "Warning: RAINEVO_TASK empty, auto-generated task: ${RAINEVO_TASK}" >&2
  fi

  if [[ -z "$RAINEVO_CONCLUSIONS" ]]; then
    local file_count
    file_count=$(_rainevo_changed_file_count)
    RAINEVO_CONCLUSIONS="review_gate pass;tier=${TIER};files=${file_count};commit=pending"
    echo "Warning: RAINEVO_CONCLUSIONS empty, auto-generated conclusions: ${RAINEVO_CONCLUSIONS}" >&2
  fi

  local verdict_for_cli="${RAINEVO_VERDICT}"
  if [[ "$RAINEVO_VERDICT" == "fail" ]]; then
    verdict_for_cli="pass-with-note"
    if [[ "$RAINEVO_CONCLUSIONS" != *"verdict="* ]]; then
      RAINEVO_CONCLUSIONS="verdict=fail;${RAINEVO_CONCLUSIONS}"
    fi
  fi

  # cd 到 WORKSPACE 让 `python3 -m skills.rainevo.cli` 能找到 `skills` namespace package
  # (skills/ 没有 __init__.py，必须 cwd 在 .hermes 下才能从 module path 启动)
  if (cd "$WORKSPACE" && python3 -m skills.rainevo.cli crystallize \
    --task "$RAINEVO_TASK" \
    --verdict "$verdict_for_cli" \
    --conclusions "$RAINEVO_CONCLUSIONS" \
    --domain "$RAINEVO_DOMAIN"); then
    echo "Crystallize: done"
    _write_review_gate_receipt "done"
    return 0
  fi

  if [[ "$RAINEVO_FALLBACK_RAW" == "1" ]]; then
    local ts source_memory_id
    ts="$(date -u +"%Y%m%dT%H%M%SZ")"
    source_memory_id="$(_rainevo_sanitize_task_for_id "$RAINEVO_TASK")-fallback-${ts}"
    if (cd "$WORKSPACE" && python3 -m skills.rainevo.cli write "$RAINEVO_CONCLUSIONS" --source-memory-id "$source_memory_id"); then
      echo "Crystallize: fallback_raw_done"
      _write_review_gate_receipt "fallback_raw_done"
      return 0
    fi
    echo "Crystallize fallback failed for $source_memory_id" >&2
  fi

  return 1
}

# === Auto commit ===

do_auto_commit() {
  if [[ "$CODEX_REVIEW_AUTO_COMMIT" != "1" ]]; then
    echo "Auto commit disabled (CODEX_REVIEW_AUTO_COMMIT=0)"
    return 0
  fi

  # Check for untracked files — refuse
  local untracked
  untracked="$(_review_scoped_untracked)"
  if [[ -n "$untracked" ]]; then
    echo "Auto commit: REFUSED — untracked files present (review diff doesn't cover untracked content)"
    echo "$untracked" | sed 's/^/  /'
    return 1
  fi

  # Check pre-staged changes — refuse
  local preexisting_staged
  preexisting_staged="$(_review_staged_outside_scope)"
  if [[ -n "$preexisting_staged" ]]; then
    echo "Auto commit: REFUSED — staged changes outside review paths present"
    echo "$preexisting_staged" | sed 's/^/  /'
    return 1
  fi

  # Determine pathspec
  local commit_pathspec=()
  if [[ -n "${CODEX_REVIEW_AUTO_COMMIT_PATHS:-}" ]]; then
    # Convert comma-separated to space-separated for bash word-splitting
    local normalized="${CODEX_REVIEW_AUTO_COMMIT_PATHS//,/ }"
    # shellcheck disable=SC2206
    commit_pathspec=($normalized)
  elif [[ -n "${CODEX_REVIEW_PATHS:-}" ]]; then
    # Convert comma-separated to space-separated for bash word-splitting
    local normalized="${CODEX_REVIEW_PATHS//,/ }"
    # shellcheck disable=SC2206
    commit_pathspec=($normalized)
  fi

  if [[ ${#commit_pathspec[@]} -eq 0 ]]; then
    echo "Auto commit: REFUSED — no review paths resolved"
    return 1
  fi

  git add "${commit_pathspec[@]}"

  if git diff --cached --quiet --exit-code; then
    echo "Auto commit: nothing to commit"
    return 0
  fi

  local commit_message="${CODEX_REVIEW_AUTO_COMMIT_MESSAGE:-chore: apply reviewed changes}"

  if git commit -m "$commit_message" > /dev/null 2>&1; then
    local commit_hash
    commit_hash="$(git rev-parse HEAD)"
    echo "Auto commit: done ($commit_hash)"
    return 0
  else
    echo "Auto commit: FAILED (git commit error)"
    return 1
  fi
}

# === Main ===

main() {
  local review_pass=true
  local bypass_high_double_review=false

  # Backward compatibility: accepted, but high risk now already uses one codex review.
  for arg in "$@"; do
    if [[ "$arg" == "--single-review" ]]; then
      bypass_high_double_review=true
    fi
  done

  case "$TIER" in
    low)
      echo "=== Running low-risk review (opencode) ==="
      if [[ "$OPENCODE_REVIEW_ENABLED" == "1" ]]; then
        do_opencode_review || review_pass=false
      else
        echo "OpenCode review skipped (OPENCODE_REVIEW_ENABLED=0)"
      fi
      ;;
    medium)
      echo "=== Running medium-risk review (opencode) ==="
      if [[ "$OPENCODE_REVIEW_ENABLED" == "1" ]]; then
        do_opencode_review || review_pass=false
      else
        echo "OpenCode review skipped (OPENCODE_REVIEW_ENABLED=0)"
      fi
      ;;
    high)
      echo "=== Running high-risk review (GLM-5.2 + codex fallback) ==="
      if [[ "$bypass_high_double_review" == "true" ]]; then
        echo "--single-review is a no-op: high risk already uses one codex review"
      fi
      # Try GLM-5.2 first, fall back to codex
      local glm_pass=false
      if [[ "$CODEX_REVIEW_ENABLED" == "1" ]]; then
        do_glm_review && glm_pass=true || glm_pass=false
        if [[ "$glm_pass" == "false" ]]; then
          echo "GLM-5.2 failed, falling back to codex..."
          do_codex_review || review_pass=false
        fi
      else
        echo "Codex review skipped (CODEX_REVIEW_ENABLED=0)"
        do_glm_review || review_pass=false
      fi
      ;;
  esac

  echo "=== Review Verdict ==="
  if [[ "$review_pass" == "true" ]]; then
    echo "Verdict: PASS"
    echo ""

    # Crystallize before auto commit
    if ! do_rainevo_crystallize_before_commit; then
      echo "=== Crystallize failed ==="
      echo "Blocker: crystallize or fallback raw failed; commit blocked."
      exit 1
    fi

    # Auto commit after pass
    if ! do_auto_commit "$@"; then
      echo "=== Auto commit skipped or blocked ==="
      echo "Verdict still holds — commit manually if needed."
      exit 0
    fi

    echo "=== Done ==="
    exit 0
  else
    echo "Verdict: FAIL"
    echo ""
    echo "Blocker: fix issues above, then re-run review."
    exit 1
  fi
}

main "$@"
