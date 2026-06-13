#!/usr/bin/env bash
# scripts/task_crystallize.sh — 任务收口结晶薄包装
# 用法:
#   scripts/task_crystallize.sh --task "<task>" --verdict <pass|fail> --domain <domain> --conclusions "<a;b>" [--carrier <carrier>] [--role <role>] [--evidence <path>]
#
# 行为:
#   - 自动加 session/role/carrier/timestamp
#   - crystallize 失败时统一 fallback raw
#   - 与 review_gate.sh 共享一致的 fallback 策略
set -euo pipefail

TASK=""
VERDICT=""
DOMAIN=""
CONCLUSIONS=""
CARRIER=""
ROLE=""
EVIDENCE=""
MAX_CONCLUSIONS=5

usage() {
  cat <<'EOF'
Usage:
  scripts/task_crystallize.sh --task "<task>" --verdict <pass|fail> --domain <domain> --conclusions "<a;b>" [--carrier <carrier>] [--role <role>] [--evidence <path>]

Required:
  --task        任务名，不能为空
  --verdict     pass | fail
  --domain      任务域
  --conclusions 结论（1-5 条，分号分隔）

Optional:
  --carrier     载体标识（例如 hermes-profile/manual）
  --role        角色（例如 qinglong/baihu）
  --evidence    证据路径或命令
EOF
}

parse_args() {
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --task)
        if [[ $# -lt 2 ]]; then
          echo "Error: --task requires a non-empty value" >&2
          usage >&2
          return 1
        fi
        TASK="${2:-}"
        if [[ -z "$TASK" ]]; then
          echo "Error: --task requires a non-empty value" >&2
          usage >&2
          return 1
        fi
        shift 2
        ;;
      --verdict)
        if [[ $# -lt 2 ]]; then
          echo "Error: --verdict requires a value" >&2
          usage >&2
          return 1
        fi
        VERDICT="${2:-}"
        shift 2
        ;;
      --domain)
        if [[ $# -lt 2 ]]; then
          echo "Error: --domain requires a value" >&2
          usage >&2
          return 1
        fi
        DOMAIN="${2:-}"
        shift 2
        ;;
      --conclusions)
        if [[ $# -lt 2 ]]; then
          echo "Error: --conclusions requires a value" >&2
          usage >&2
          return 1
        fi
        CONCLUSIONS="${2:-}"
        shift 2
        ;;
      --carrier)
        if [[ $# -lt 2 ]]; then
          echo "Error: --carrier requires a value" >&2
          usage >&2
          return 1
        fi
        CARRIER="${2:-}"
        shift 2
        ;;
      --role)
        if [[ $# -lt 2 ]]; then
          echo "Error: --role requires a value" >&2
          usage >&2
          return 1
        fi
        ROLE="${2:-}"
        shift 2
        ;;
      --evidence)
        if [[ $# -lt 2 ]]; then
          echo "Error: --evidence requires a value" >&2
          usage >&2
          return 1
        fi
        EVIDENCE="${2:-}"
        shift 2
        ;;
      --help|-h)
        usage
        exit 0
        ;;
      --)
        shift
        break
        ;;
      *)
        echo "Unknown argument: $1" >&2
        usage >&2
        return 1
        ;;
    esac
  done

  if [[ -z "$TASK" ]]; then
    echo "Error: --task is required and must not be empty" >&2
    usage >&2
    return 1
  fi

  if [[ "$VERDICT" != "pass" && "$VERDICT" != "fail" ]]; then
    echo "Error: --verdict must be pass or fail" >&2
    usage >&2
    return 1
  fi

  if [[ -z "$DOMAIN" ]]; then
    echo "Error: --domain is required" >&2
    usage >&2
    return 1
  fi

  if [[ -z "$CONCLUSIONS" ]]; then
    echo "Error: --conclusions is required" >&2
    usage >&2
    return 1
  fi

  CONCLUSIONS="$(compact_conclusions "$CONCLUSIONS")"

  return 0
}

compact_conclusions() {
  local raw="$1"
  if [[ -z "$raw" ]]; then
    echo ""
    return
  fi

  local count
  count="$(count_conclusions "$raw")"
  if (( count <= MAX_CONCLUSIONS )); then
    echo "$raw"
    return
  fi

  local -a parts
  local -a kept_parts
  local overflow=""
  local kept_count=0

  IFS=';' read -r -a parts <<< "$raw"
  for part in "${parts[@]}"; do
    if [[ -z "${part//[[:space:]]/}" ]]; then
      continue
    fi

    if (( kept_count < MAX_CONCLUSIONS - 1 )); then
      kept_parts+=("$part")
      kept_count=$((kept_count + 1))
      continue
    fi

    if [[ -z "$overflow" ]]; then
      overflow="$part"
    else
      overflow="${overflow} / ${part}"
    fi
  done

  if [[ -n "$overflow" ]]; then
    kept_parts+=("extra=${overflow}")
  fi

  if (( ${#kept_parts[@]} > MAX_CONCLUSIONS )); then
    kept_parts=("${kept_parts[@]:0:MAX_CONCLUSIONS}")
  fi

  local joined
  local old_ifs="$IFS"
  IFS=';'
  joined="${kept_parts[*]}"
  IFS="$old_ifs"
  echo "$joined"
}

count_conclusions() {
  local text="$1"
  local -a parts
  local count=0
  local item

  if [[ -z "$text" ]]; then
    echo 0
    return
  fi

  IFS=';' read -r -a parts <<< "$text"
  for item in "${parts[@]}"; do
    if [[ -n "${item//[[:space:]]/}" ]]; then
      count=$((count + 1))
    fi
  done
  echo "$count"
}

append_if_missing() {
  local key="$1"
  local value="$2"
  local text="$3"
  local needle="${key}="

  if [[ "$text" == *"$needle"* ]]; then
    echo "$text"
    return 0
  fi

  local current_count
  current_count="$(count_conclusions "$text")"
  if (( current_count >= MAX_CONCLUSIONS )); then
    echo "$text"
    return 0
  fi

  if [[ -n "$text" ]]; then
    text="${text};${key}=${value}"
  else
    text="${key}=${value}"
  fi
  echo "$text"
}

run_crystallize() {
  local timestamp
  timestamp="$(date -u +"%Y-%m-%dT%H:%M:%SZ")"
  local session
  session="${HERMES_SESSION_ID:-manual-session}"
  local role
  role="${ROLE:-${HERMES_AGENT_ID:-unknown}}"
  local carrier
  carrier="${CARRIER:-hermes-profile}"

  local conclusions_with_meta
  conclusions_with_meta="$(append_if_missing session "$session" "$CONCLUSIONS")"
  conclusions_with_meta="$(append_if_missing role "$role" "$conclusions_with_meta")"
  conclusions_with_meta="$(append_if_missing carrier "$carrier" "$conclusions_with_meta")"
  conclusions_with_meta="$(append_if_missing timestamp "$timestamp" "$conclusions_with_meta")"
  if [[ -n "$EVIDENCE" ]]; then
    conclusions_with_meta="$(append_if_missing evidence "$EVIDENCE" "$conclusions_with_meta")"
  fi

  local verdict_for_cli="$VERDICT"
  if [[ "$VERDICT" == "fail" ]]; then
    verdict_for_cli="pass-with-note"
    conclusions_with_meta="$(append_if_missing verdict "fail" "$conclusions_with_meta")"
  fi

  if python3 -m skills.rainevo.cli crystallize \
    --task "$TASK" \
    --verdict "$verdict_for_cli" \
    --conclusions "$conclusions_with_meta" \
    --domain "$DOMAIN"; then
    echo "crystallize=done"
    return 0
  fi

  local ts
  ts="$(date -u +"%Y%m%dT%H%M%SZ")"
  local safe_task
  safe_task="$(printf '%s' "$TASK" | tr ' ' '_' | tr '/\\' '__' | tr -cd 'A-Za-z0-9._-')"
  if [[ -z "$safe_task" ]]; then
    safe_task="task"
  fi

  if python3 -m skills.rainevo.cli write "$conclusions_with_meta" --source-memory-id "${safe_task}-fallback-${ts}"; then
    echo "crystallize=fallback_raw_done"
    return 0
  fi

  echo "crystallize=fallback_raw_failed" >&2
  return 1
}

main() {
  parse_args "$@"
  run_crystallize
}

main "$@"
