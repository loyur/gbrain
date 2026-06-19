#!/usr/bin/env bash
# Codex Review Gate — lightweight wrapper with timeout and structured output
# Writes verdict JSON to reports/review/YYYYMMDD_HHMMSS/

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WORKSPACE="$(cd "$SCRIPT_DIR/.." && pwd)"
GIT_ROOT="$(git -C "$WORKSPACE" rev-parse --show-toplevel 2>/dev/null || printf '%s\n' "$WORKSPACE")"
REVIEW_ROOT="$WORKSPACE/reports/review"
TIMESTAMP=$(date +%Y%m%d_%H%M%S)
REVIEW_DIR="$REVIEW_ROOT/$TIMESTAMP"
VERDICT_FILE="$REVIEW_DIR/verdict.json"
CODEX_TIMEOUT_SECONDS="${CODEX_TIMEOUT_SECONDS:-300}"
CODEX_REVIEW_BACKEND="${CODEX_REVIEW_BACKEND:-codex-cli}"
HERMES_REVIEW_AGENT="${HERMES_REVIEW_AGENT:-baihu}"
HERMES_REVIEW_MODEL="${HERMES_REVIEW_MODEL:-gpt-5.5}"
HERMES_REVIEW_THINKING="${HERMES_REVIEW_THINKING:-off}"
CODEX_CLI_REVIEW_MODEL="${CODEX_CLI_REVIEW_MODEL:-gpt-5.5}"
MAX_REVIEW_DIFF_CHARS="${MAX_REVIEW_DIFF_CHARS:-60000}"
REVIEW_PRESCAN_PATH="${REVIEW_PRESCAN_PATH:-}"
CODEX_REVIEW_PATHS="${CODEX_REVIEW_PATHS:-}"
CODEX_REVIEW_AUTO_COMMIT="${CODEX_REVIEW_AUTO_COMMIT:-0}"
CODEX_REVIEW_AUTO_COMMIT_MESSAGE="${CODEX_REVIEW_AUTO_COMMIT_MESSAGE:-}"
CODEX_REVIEW_AUTO_COMMIT_PATHS="${CODEX_REVIEW_AUTO_COMMIT_PATHS:-}"

CODEX_BIN="${CODEX_BIN:-}"
if [[ -z "$CODEX_BIN" ]]; then
  if [[ -x "/opt/homebrew/bin/codex" ]]; then
    CODEX_BIN="/opt/homebrew/bin/codex"
  else
    CODEX_BIN="$(command -v codex || true)"
  fi
fi

HERMES_BIN="${HERMES_BIN:-}"
if [[ -z "$HERMES_BIN" ]]; then
  HERMES_BIN="$(command -v hermes || true)"
  if [[ -z "$HERMES_BIN" && -x "/Users/loyuruan/.local/bin/hermes" ]]; then
    HERMES_BIN="/Users/loyuruan/.local/bin/hermes"
  fi
  if [[ -z "$HERMES_BIN" && -x "/Users/loyuruan/hermes-agent/venv/bin/hermes" ]]; then
    HERMES_BIN="/Users/loyuruan/hermes-agent/venv/bin/hermes"
  fi
fi

if [[ "$CODEX_REVIEW_BACKEND" == "codex-cli" && ( -z "$CODEX_BIN" || ! -x "$CODEX_BIN" ) ]]; then
  mkdir -p "$REVIEW_DIR"
  cat > "$VERDICT_FILE" <<EOF
{
  "verdict": "fail",
  "reason": "codex CLI not found; set CODEX_BIN or install codex",
  "timestamp": "$(date -Iseconds)",
  "review_dir": "$REVIEW_DIR"
}
EOF
  echo '{"verdict":"fail","reason":"codex CLI not found"}' >&2
  exit 1
fi

if [[ "$CODEX_REVIEW_BACKEND" == "hermes-agent" && ( -z "$HERMES_BIN" || ! -x "$HERMES_BIN" ) ]]; then
  mkdir -p "$REVIEW_DIR"
  cat > "$VERDICT_FILE" <<EOF
{
  "verdict": "fail",
  "reason": "hermes CLI not found; set HERMES_BIN or use CODEX_REVIEW_BACKEND=codex-cli",
  "timestamp": "$(date -Iseconds)",
  "review_dir": "$REVIEW_DIR"
}
EOF
  echo '{"verdict":"fail","reason":"hermes CLI not found"}' >&2
  exit 1
fi

if [[ $# -eq 0 ]]; then
  set -- --uncommitted
fi

REVIEW_PATHSPEC_ARGS=()
if [[ -n "$CODEX_REVIEW_PATHS" ]]; then
  # Intentionally split pathspecs on shell whitespace for env-driven usage.
  # shellcheck disable=SC2206
  REVIEW_PATHSPEC_ARGS=($CODEX_REVIEW_PATHS)
else
  REVIEW_PATHSPEC_ARGS=(':/'
    ':(exclude)reports/review'
    ':(exclude)reports/agent_artifacts'
    ':(exclude)reports/review'
    ':(exclude)reports/agent_artifacts')
fi

IS_UNCOMMITTED_REVIEW=false
for arg in "$@"; do
  if [[ "$arg" == "--uncommitted" ]]; then
    IS_UNCOMMITTED_REVIEW=true
    break
  fi
done

mkdir -p "$REVIEW_DIR"
echo "Review dir: $REVIEW_DIR" > "$REVIEW_DIR/metadata.txt"
echo "Backend: $CODEX_REVIEW_BACKEND" >> "$REVIEW_DIR/metadata.txt"
echo "Command: $CODEX_BIN review $*" >> "$REVIEW_DIR/metadata.txt"
echo "Git root: $GIT_ROOT" >> "$REVIEW_DIR/metadata.txt"
echo "Hermes agent: $HERMES_REVIEW_AGENT" >> "$REVIEW_DIR/metadata.txt"
echo "Hermes review model: $HERMES_REVIEW_MODEL" >> "$REVIEW_DIR/metadata.txt"
echo "Hermes review thinking: $HERMES_REVIEW_THINKING" >> "$REVIEW_DIR/metadata.txt"
echo "Codex CLI review model: $CODEX_CLI_REVIEW_MODEL" >> "$REVIEW_DIR/metadata.txt"
if [[ -n "$CODEX_REVIEW_PATHS" ]]; then
  echo "Review pathspecs: $CODEX_REVIEW_PATHS" >> "$REVIEW_DIR/metadata.txt"
fi
echo "Auto commit: $CODEX_REVIEW_AUTO_COMMIT" >> "$REVIEW_DIR/metadata.txt"
if [[ -n "$CODEX_REVIEW_AUTO_COMMIT_PATHS" ]]; then
  echo "Auto commit pathspecs: $CODEX_REVIEW_AUTO_COMMIT_PATHS" >> "$REVIEW_DIR/metadata.txt"
fi
if [[ -n "$REVIEW_PRESCAN_PATH" ]]; then
  echo "Prescan attachment: $REVIEW_PRESCAN_PATH" >> "$REVIEW_DIR/metadata.txt"
fi
echo "Timeout: ${CODEX_TIMEOUT_SECONDS}s" >> "$REVIEW_DIR/metadata.txt"

EXIT_CODE=0

PRE_REVIEW_DIFF_FILE="$REVIEW_DIR/pre_review_tracked.diff"
POST_REVIEW_DIFF_FILE="$REVIEW_DIR/post_review_tracked.diff"
PRE_REVIEW_CACHED_DIFF_FILE="$REVIEW_DIR/pre_review_cached.diff"
PRE_REVIEW_UNSTAGED_DIFF_FILE="$REVIEW_DIR/pre_review_unstaged.diff"
PRE_REVIEW_STATUS_FILE="$REVIEW_DIR/pre_review_status.txt"
POST_REVIEW_STATUS_FILE="$REVIEW_DIR/post_review_status.txt"
UNTRACKED_DIFF_FILE="$REVIEW_DIR/pre_review_untracked.diff"
CRON_PREFLIGHT_FILE="$REVIEW_DIR/cron_preflight.txt"
if [[ "$IS_UNCOMMITTED_REVIEW" == "true" ]]; then
  git diff --binary HEAD -- "${REVIEW_PATHSPEC_ARGS[@]}" > "$PRE_REVIEW_DIFF_FILE" 2>/dev/null || true
  git diff --cached --binary HEAD -- "${REVIEW_PATHSPEC_ARGS[@]}" > "$PRE_REVIEW_CACHED_DIFF_FILE" 2>/dev/null || true
  git diff --binary -- "${REVIEW_PATHSPEC_ARGS[@]}" > "$PRE_REVIEW_UNSTAGED_DIFF_FILE" 2>/dev/null || true
  git status --porcelain=v1 --untracked-files=all -- "${REVIEW_PATHSPEC_ARGS[@]}" > "$PRE_REVIEW_STATUS_FILE" 2>/dev/null || true
fi

run_with_timeout() {
  local output_path="$1"
  shift

  set +e
  if command -v timeout >/dev/null 2>&1; then
    timeout "$CODEX_TIMEOUT_SECONDS" "$@" > "$output_path" 2>&1
    EXIT_CODE=$?
  elif command -v gtimeout >/dev/null 2>&1; then
    gtimeout "$CODEX_TIMEOUT_SECONDS" "$@" > "$output_path" 2>&1
    EXIT_CODE=$?
  elif command -v python3 >/dev/null 2>&1; then
    python3 - "$CODEX_TIMEOUT_SECONDS" "$output_path" "$@" <<'PY'
import subprocess
import sys
import os
import signal

timeout = int(sys.argv[1])
output_path = sys.argv[2]
cmd = sys.argv[3:]

with open(output_path, "wb") as output:
    proc = subprocess.Popen(cmd, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        sys.exit(proc.wait(timeout=timeout))
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
        output.write(f"\nERROR: command timed out after {timeout}s\n".encode())
        sys.exit(124)
PY
    EXIT_CODE=$?
  else
    "$@" > "$output_path" 2>&1
    EXIT_CODE=$?
  fi
  set -e
}

extract_hermes_text() {
  local raw_json="$1"
  local output_path="$2"

  python3 - "$raw_json" "$output_path" <<'PY'
import json
import sys
from pathlib import Path

raw_path = Path(sys.argv[1])
output_path = Path(sys.argv[2])

try:
    raw_text = raw_path.read_text(encoding="utf-8")
    start = raw_text.find("{")
    end = raw_text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("no JSON object found")
    payload = json.loads(raw_text[start : end + 1])
except Exception:
    output_path.write_text(raw_path.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
    raise SystemExit(0)

texts = []
for item in payload.get("payloads", []):
    text = item.get("text")
    if text:
        texts.append(text)

meta_text = payload.get("meta", {}).get("finalAssistantVisibleText")
if meta_text and meta_text not in texts:
    texts.append(meta_text)

output_path.write_text("\n\n".join(texts).strip() + "\n", encoding="utf-8")
PY
}

extract_prescan_text() {
  local raw_json="$1"
  python3 - "$raw_json" <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys.argv[1])
text = path.read_text(encoding="utf-8", errors="replace")
payload = None
try:
    payload = json.loads(text)
except Exception:
    pass

if not isinstance(payload, dict):
    text = text.strip()
    print(text[:8000])
    sys.exit(0)

parsed = payload.get("parsed")
if isinstance(parsed, (dict, list)):
    rendered = json.dumps(parsed, ensure_ascii=False, indent=2)
    print(rendered[:8000])
    sys.exit(0)

raw_text = payload.get("raw_text") or payload.get("text") or ""
if raw_text:
    print(str(raw_text).strip()[:8000])
    sys.exit(0)

print(json.dumps(payload, ensure_ascii=False, indent=2)[:8000])
PY
}

write_untracked_diff() {
  local status_file="$1"
  local output_file="$2"
  local max_file_bytes="${CODEX_REVIEW_UNTRACKED_MAX_BYTES:-200000}"

  : > "$output_file"
  [[ -f "$status_file" ]] || return 0

  while IFS= read -r line; do
    [[ "$line" == '?? '* ]] || continue
    local path="${line#?? }"
    local base
    base="$(basename "$path")"
    local abs_path="$path"
    if [[ ! -e "$abs_path" ]]; then
      abs_path="$GIT_ROOT/$path"
    fi

    {
      printf 'diff --git a/%s b/%s\n' "$path" "$path"
      printf 'new file mode 100644\n'
      printf -- '--- /dev/null\n'
      printf '+++ b/%s\n' "$path"
    } >> "$output_file"

    case "$path" in
      *.env|*.env.*|*.pem|*.key|*.p12|*.pfx|*secret*|*secrets*|*credential*|*credentials*|*token*|*private_key*|id_rsa|id_ed25519|*/id_rsa|*/id_ed25519)
        printf '+[untracked sensitive-looking file omitted]\n' >> "$output_file"
        continue
        ;;
    esac
    case "$base" in
      .env|.env.*|credentials|secrets|token|private_key)
        printf '+[untracked sensitive-looking file omitted]\n' >> "$output_file"
        continue
        ;;
    esac

    case "$path" in
      config/*|auth/*|credentials/*|keys/*|*/config/*|*/auth/*|*/credentials/*|*/keys/*)
        printf '+[untracked sensitive-looking file omitted]\n' >> "$output_file"
        continue
        ;;
    esac
    if [[ ! -f "$abs_path" ]]; then
      printf '+[untracked path is not a regular file]\n' >> "$output_file"
      continue
    fi
    if [[ ! -r "$abs_path" ]]; then
      printf '+[untracked file is not readable]\n' >> "$output_file"
      continue
    fi
    local size
    size="$(wc -c < "$abs_path" 2>/dev/null | tr -d '[:space:]' || printf '0')"
    if [[ "$size" =~ ^[0-9]+$ ]] && ((size > max_file_bytes)); then
      printf '+[untracked file omitted: %s bytes exceeds %s]\n' "$size" "$max_file_bytes" >> "$output_file"
      continue
    fi
    if ! LC_ALL=C grep -Iq . "$abs_path"; then
      printf '+[untracked binary file omitted]\n' >> "$output_file"
      continue
    fi
    sed 's/^/+/' "$abs_path" >> "$output_file"
  done < "$status_file"
}

run_cron_preflight() {
  local status_file="$1"
  local jobs_path="$GIT_ROOT/cron/jobs.json"
  local sqlite_path="$HOME/.hermes/state.db"

  if [[ ! -f "$status_file" ]] || ! grep -qE '(^|[[:space:]])(cron/jobs\.json|\.\./cron/jobs\.json)([[:space:]]|$)' "$status_file"; then
    echo "cron/jobs.json preflight: not applicable"
    return 0
  fi

  # If jobs.json was deleted (migrated to SQLite), validate from SQLite instead
  if [[ ! -f "$jobs_path" ]]; then
    if [[ -f "$sqlite_path" ]]; then
      echo "cron/jobs.json preflight: migrated to SQLite, validating from $sqlite_path"
      python3 - "$sqlite_path" <<'PYSQL'
from __future__ import annotations
import json, sys
from pathlib import Path

sqlite_path = Path(sys.argv[1])
errors = []
try:
    import sqlite3
    conn = sqlite3.connect(str(sqlite_path)); conn.row_factory = sqlite3.Row
    rows = conn.cursor().execute("SELECT job_id, job_json, enabled FROM cron_jobs ORDER BY sort_order, job_id").fetchall()
    conn.close()
except Exception as exc:
    print(f"cron/jobs.json preflight: FAIL SQLite read: {exc}")
    raise SystemExit(1)

seen = set()
for row in rows:
    jid = row["job_id"] or ""
    job = json.loads(row["job_json"]) if row["job_json"] else {}
    if not isinstance(job, dict):
        continue
    job_id_val = str(job.get("id") or jid)
    if not job_id_val:
        errors.append(f"job missing id: {jid}")
        continue
    if job_id_val in seen:
        errors.append(f"duplicate job id: {job_id_val}")
    seen.add(job_id_val)
if errors:
    print("cron/jobs.json preflight: FAIL")
    for e in errors:
        print(f"- {e}")
    raise SystemExit(1)
print("cron/jobs.json preflight: PASS (SQLite)")
PYSQL
      return $?
    else
      echo "cron/jobs.json preflight: SKIP (file deleted, SQLite not found)"
      return 0
    fi
  fi

  python3 - "$jobs_path" <<'PY'
from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

path = Path(sys.argv[1])
errors: list[str] = []

try:
    data = json.loads(path.read_text(encoding="utf-8"))
except Exception as exc:
    print(f"cron/jobs.json preflight: FAIL invalid JSON: {exc}")
    raise SystemExit(1)

jobs = data.get("jobs")
if not isinstance(jobs, list):
    errors.append("jobs must be a list")
    jobs = []

seen: set[str] = set()
for index, job in enumerate(jobs):
    if not isinstance(job, dict):
        errors.append(f"jobs[{index}] is not an object")
        continue
    jid = str(job.get("id") or "")
    if not jid:
        errors.append(f"jobs[{index}] missing id")
        continue
    if jid in seen:
        errors.append(f"duplicate job id: {jid}")
    seen.add(jid)

    enabled = bool(job.get("enabled", False))
    schedule = job.get("schedule") if isinstance(job.get("schedule"), dict) else {}
    if enabled:
        if schedule.get("kind") != "cron":
            errors.append(f"{jid}: enabled job schedule.kind is not cron")
        if not schedule.get("expr"):
            errors.append(f"{jid}: enabled cron job missing schedule.expr")
        if not schedule.get("tz"):
            errors.append(f"{jid}: enabled cron job missing schedule.tz")

    payload = job.get("payload") if isinstance(job.get("payload"), dict) else {}
    message = str(payload.get("message") or "")
    if enabled and jid.startswith("crawl-") and "run_all.sh" in message and "run_all_cron_launcher.sh" not in message:
        if "HERMES_CRAWLER_EXIT" not in message:
            errors.append(f"{jid}: direct run_all.sh payload missing HERMES_CRAWLER_EXIT marker")

    if "set -e" in message and "| tee" in message and "pipestatus" in message and "set +e" not in message:
        errors.append(f"{jid}: pipeline under set -e captures pipestatus without set +e guard")

    if message.startswith("exec:/bin/zsh -lc "):
        try:
            parts = shlex.split(message[len("exec:"):])
        except ValueError as exc:
            errors.append(f"{jid}: cannot parse exec zsh payload: {exc}")
            continue
        if len(parts) >= 3 and parts[0].endswith("zsh") and parts[1] == "-lc":
            proc = subprocess.run(["/bin/zsh", "-n"], input=parts[2], text=True, capture_output=True)
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout).strip().splitlines()
                errors.append(f"{jid}: zsh -n failed: {detail[0] if detail else proc.returncode}")

if errors:
    print("cron/jobs.json preflight: FAIL")
    for error in errors:
        print(f"- {error}")
    raise SystemExit(1)

print("cron/jobs.json preflight: PASS")
PY
}

GIT_STATUS=$(git status --short --untracked-files=all -- "${REVIEW_PATHSPEC_ARGS[@]}" 2>/dev/null || true)
GIT_DIFF_STAT=$(git diff --stat HEAD -- "${REVIEW_PATHSPEC_ARGS[@]}" 2>/dev/null || true)
GIT_DIFF=$(git diff --text --no-ext-diff HEAD -- "${REVIEW_PATHSPEC_ARGS[@]}" 2>/dev/null || true)
UNTRACKED_PREFLIGHT_EXIT=0
if [[ "$IS_UNCOMMITTED_REVIEW" == "true" ]]; then
  if grep -q '^?? ' "$PRE_REVIEW_STATUS_FILE" 2>/dev/null; then
    if [[ "${CODEX_REVIEW_INCLUDE_UNTRACKED_CONTENT:-0}" == "1" ]]; then
      write_untracked_diff "$PRE_REVIEW_STATUS_FILE" "$UNTRACKED_DIFF_FILE"
    else
      {
        echo "[untracked file contents omitted by default; set CODEX_REVIEW_INCLUDE_UNTRACKED_CONTENT=1 to include non-sensitive text files]"
        grep '^?? ' "$PRE_REVIEW_STATUS_FILE" || true
      } > "$UNTRACKED_DIFF_FILE"
      UNTRACKED_PREFLIGHT_EXIT=1
    fi
  fi
  if [[ -s "$UNTRACKED_DIFF_FILE" && "${CODEX_REVIEW_INCLUDE_UNTRACKED_CONTENT:-0}" == "1" ]]; then
    GIT_DIFF+=$'\n\nUNTRACKED FILE CONTENTS:\n'
    GIT_DIFF+="$(cat "$UNTRACKED_DIFF_FILE")"
    GIT_DIFF_STAT+=$'\n'"untracked contents attached: $UNTRACKED_DIFF_FILE"
    if grep -qE '\+\[untracked (sensitive-looking file omitted|binary file omitted|file omitted:|file is not readable|path is not a regular file)' "$UNTRACKED_DIFF_FILE"; then
      UNTRACKED_PREFLIGHT_EXIT=1
    fi
  fi
fi

CRON_PREFLIGHT_EXIT=0
run_cron_preflight "$PRE_REVIEW_STATUS_FILE" > "$CRON_PREFLIGHT_FILE" 2>&1 || CRON_PREFLIGHT_EXIT=$?
REVIEW_SIDE_EFFECTS_DETECTED=0

UNDERSTAND_ANYTHING_NOTICE=""
if [[ -d "$WORKSPACE/.understand-anything" ]]; then
  UNDERSTAND_ANYTHING_STATE="$(git status --short --ignored -- .understand-anything 2>/dev/null || true)"
  if [[ -n "$UNDERSTAND_ANYTHING_STATE" ]]; then
    UNDERSTAND_ANYTHING_NOTICE="ℹ️ .understand-anything/ runtime graph files are present or changed; keep them out of commits and verify source files for authoritative review."
  fi
fi
PRE_SCAN_TEXT=""
if [[ -f "$REVIEW_PRESCAN_PATH" ]]; then
  PRE_SCAN_TEXT="$(extract_prescan_text "$REVIEW_PRESCAN_PATH")"
fi

if [[ ${#GIT_DIFF} -gt "$MAX_REVIEW_DIFF_CHARS" ]]; then
  GIT_DIFF="${GIT_DIFF:0:$MAX_REVIEW_DIFF_CHARS}"$'\n[diff truncated by codex_review_gate.sh]'
fi

REVIEW_PROMPT=$(cat <<EOF
Review the supplied uncommitted git changes.

Do not call tools or inspect files. Use only the STATUS, DIFF STAT, and DIFF sections below.

Focus only on blocking issues: bugs, behavior regressions, security or credential risks, unintended dirty changes, and missing verification for high-risk code paths.

Return exactly this structure:
VERDICT: PASS or FAIL
FINDINGS:
- If PASS, write "No blocking findings."
- If FAIL, list each blocking finding with file/path evidence and the concrete fix needed.

PRESCAN NOTES:
${PRE_SCAN_TEXT}

UNDERSTAND-ANYTHING NOTICE:
${UNDERSTAND_ANYTHING_NOTICE:-none}

LOCAL PREFLIGHT:
$(cat "$CRON_PREFLIGHT_FILE")

STATUS:
$GIT_STATUS

DIFF STAT:
$GIT_DIFF_STAT

DIFF:
$GIT_DIFF
EOF
)


# === Local fail-closed: empty diff/status ===
# If there is nothing to review, distinguish between:
#   (A) Clean working tree → PASS with note "no uncommitted changes to review"
#       (this is a healthy state; reviewers are not needed)
#   (B) Untracked files present without tracked changes → FAIL (fail-closed;
#       reviewer cannot assess untracked content)
LOCAL_FAIL_CLOSED=""
LOCAL_FAIL_CLOSED_TYPE=""  # "pass" or "fail"
if [[ "$IS_UNCOMMITTED_REVIEW" == "true" ]]; then
  if [[ -z "$GIT_DIFF" ]]; then
    if [[ -z "$GIT_DIFF_STAT" ]]; then
      if [[ -z "$GIT_STATUS" ]] || ! printf '%s' "$GIT_STATUS" | grep -qE '^[^?]'; then
        # No tracked changes and no staged changes at all
        UNTRACKED_LINES=""
        if [[ -f "$PRE_REVIEW_STATUS_FILE" ]]; then
          UNTRACKED_LINES="$(grep '^?? ' "$PRE_REVIEW_STATUS_FILE" || true)"
        fi
        if [[ -n "$UNTRACKED_LINES" ]]; then
          LOCAL_FAIL_CLOSED="fail: no tracked or staged changes to review; untracked files present (not covered by review diff):
$(printf '%s' "$UNTRACKED_LINES")"
          LOCAL_FAIL_CLOSED_TYPE="fail"
        else
          LOCAL_FAIL_CLOSED="pass: no uncommitted changes to review"
          LOCAL_FAIL_CLOSED_TYPE="pass"
        fi
      fi
    fi
  fi
fi

if [[ -n "$LOCAL_FAIL_CLOSED" ]]; then
  mkdir -p "$REVIEW_DIR"
  {
    echo "$LOCAL_FAIL_CLOSED"
    echo ""
    echo "---"
    echo "STATUS:"
    echo "$GIT_STATUS"
    echo ""
    echo "DIFF STAT:"
    echo "$GIT_DIFF_STAT"
  } > "$REVIEW_DIR/review_output.txt"
  if [[ "$LOCAL_FAIL_CLOSED_TYPE" == "pass" ]]; then
    VERDICT="pass"
    REASON="no uncommitted changes to review"
    EXIT_CODE=0
  else
    VERDICT="fail"
    REASON="untracked files present without tracked changes (fail-closed)"
    EXIT_CODE=1
  fi
  cat > "$VERDICT_FILE" <<EOF
{
  "verdict": "$VERDICT",
  "reason": "$REASON",
  "exit_code": $EXIT_CODE,
  "backend": "local-fail-closed",
  "timestamp": "$(date -Iseconds)",
  "review_dir": "$REVIEW_DIR"
}
EOF
  cat "$REVIEW_DIR/review_output.txt"
  echo ""
  echo "---"
  cat "$VERDICT_FILE"
  echo ""
  exit $EXIT_CODE
fi

case "$CODEX_REVIEW_BACKEND" in
  hermes-agent)
    echo "Hermes command: $HERMES_BIN -p $HERMES_REVIEW_AGENT -m $HERMES_REVIEW_MODEL -z <review prompt>" >> "$REVIEW_DIR/metadata.txt"
    run_with_timeout "$REVIEW_DIR/review_output.txt" "$HERMES_BIN" -p "$HERMES_REVIEW_AGENT" -m "$HERMES_REVIEW_MODEL" -z "$REVIEW_PROMPT"
    ;;
  codex-cli)
    # The local Hermes app-server exports CODEX_API_KEY=codex-app-server as a
    # sentinel; Codex CLI mis-reads it as a real OpenAI Responses API key and
    # hits api.openai.com 401. Strip it ONLY when it is that sentinel, so a real
    # API key (CI / API-key-only setups) is preserved.
    if [[ "${CODEX_API_KEY:-}" == "codex-app-server" ]]; then
      run_with_timeout "$REVIEW_DIR/review_output.txt" env -u CODEX_API_KEY "$CODEX_BIN" review -c "model=\"$CODEX_CLI_REVIEW_MODEL\"" "$@"
    else
      run_with_timeout "$REVIEW_DIR/review_output.txt" "$CODEX_BIN" review -c "model=\"$CODEX_CLI_REVIEW_MODEL\"" "$@"
    fi
    ;;
  *)
    echo "Unsupported CODEX_REVIEW_BACKEND: $CODEX_REVIEW_BACKEND" > "$REVIEW_DIR/review_output.txt"
    EXIT_CODE=2
    ;;
esac

# Determine verdict
VERDICT="pass"
REASON="all checks passed"

if [[ "$EXIT_CODE" -eq 124 ]] || [[ "$EXIT_CODE" -eq 137 ]]; then
  VERDICT="fail"
  REASON="codex review timed out after ${CODEX_TIMEOUT_SECONDS}s"
elif [[ "$EXIT_CODE" -ne 0 ]]; then
  if grep -qiE "401 Unauthorized|Missing bearer|Incorrect API key|invalid_api_key|authentication" "$REVIEW_DIR/review_output.txt" 2>/dev/null; then
    VERDICT="fail"
    REASON="codex auth unavailable"
  elif grep -qi "blocking\|FAILED\|error\|security" "$REVIEW_DIR/review_output.txt" 2>/dev/null; then
    VERDICT="fail"
    REASON="blocking issues found"
  else
    VERDICT="fail"
    REASON="codex exited with code $EXIT_CODE"
  fi
elif grep -qiE "^VERDICT:[[:space:]]*(FAIL|BLOCK)" "$REVIEW_DIR/review_output.txt" 2>/dev/null; then
  VERDICT="fail"
  REASON="blocking issues found"
elif grep -qiE "^VERDICT:[[:space:]]*(PASS|CLEAR)" "$REVIEW_DIR/review_output.txt" 2>/dev/null; then
  VERDICT="pass"
  REASON="all checks passed"
elif [[ "$CODEX_REVIEW_BACKEND" == "hermes-agent" ]]; then
  VERDICT="fail"
  REASON="review verdict unclear"
fi

if [[ "$CRON_PREFLIGHT_EXIT" -ne 0 ]]; then
  VERDICT="fail"
  REASON="cron jobs preflight failed"
elif [[ "$UNTRACKED_PREFLIGHT_EXIT" -ne 0 ]]; then
  VERDICT="fail"
  REASON="untracked file contents were not fully reviewable"
fi

cat > "$VERDICT_FILE" <<EOF
{
  "verdict": "$VERDICT",
  "reason": "$REASON",
  "exit_code": $EXIT_CODE,
  "backend": "$CODEX_REVIEW_BACKEND",
  "timestamp": "$(date -Iseconds)",
  "review_dir": "$REVIEW_DIR"
}
EOF

restore_review_side_effects() {
  if [[ "$IS_UNCOMMITTED_REVIEW" != "true" ]]; then
    return 0
  fi

  git status --porcelain=v1 --untracked-files=all -- "${REVIEW_PATHSPEC_ARGS[@]}" > "$POST_REVIEW_STATUS_FILE" 2>/dev/null || true
  git diff --binary HEAD -- "${REVIEW_PATHSPEC_ARGS[@]}" > "$POST_REVIEW_DIFF_FILE" 2>/dev/null || true
  if cmp -s "$PRE_REVIEW_STATUS_FILE" "$POST_REVIEW_STATUS_FILE" && cmp -s "$PRE_REVIEW_DIFF_FILE" "$POST_REVIEW_DIFF_FILE"; then
    return 0
  fi

  {
    echo ""
    echo "[codex_review_gate] uncommitted review changed the worktree; restoring pre-review tracked/index state and failing closed"
    echo "[codex_review_gate] pre/post status snapshots: $PRE_REVIEW_STATUS_FILE $POST_REVIEW_STATUS_FILE"
    echo "[codex_review_gate] pre/post diff snapshots: $PRE_REVIEW_DIFF_FILE $POST_REVIEW_DIFF_FILE"
  } >> "$REVIEW_DIR/review_output.txt"
  REVIEW_SIDE_EFFECTS_DETECTED=1

  if ! git restore --source=HEAD --staged --worktree -- "${REVIEW_PATHSPEC_ARGS[@]}" >> "$REVIEW_DIR/review_output.txt" 2>&1; then
    echo "[codex_review_gate] failed to restore tracked files to HEAD before reapplying pre-review diffs" >> "$REVIEW_DIR/review_output.txt"
    return 1
  fi
  if [[ -s "$PRE_REVIEW_CACHED_DIFF_FILE" ]]; then
    if ! git apply --index --3way "$PRE_REVIEW_CACHED_DIFF_FILE" >> "$REVIEW_DIR/review_output.txt" 2>&1; then
      echo "[codex_review_gate] failed to restore pre-review staged diff from $PRE_REVIEW_CACHED_DIFF_FILE" >> "$REVIEW_DIR/review_output.txt"
      return 1
    fi
  fi
  if [[ -s "$PRE_REVIEW_UNSTAGED_DIFF_FILE" ]]; then
    if ! git apply --3way "$PRE_REVIEW_UNSTAGED_DIFF_FILE" >> "$REVIEW_DIR/review_output.txt" 2>&1; then
      echo "[codex_review_gate] failed to restore pre-review unstaged diff from $PRE_REVIEW_UNSTAGED_DIFF_FILE" >> "$REVIEW_DIR/review_output.txt"
      return 1
    fi
  fi

  git status --porcelain=v1 --untracked-files=all -- "${REVIEW_PATHSPEC_ARGS[@]}" > "$POST_REVIEW_STATUS_FILE" 2>/dev/null || true
  git diff --binary HEAD -- "${REVIEW_PATHSPEC_ARGS[@]}" > "$POST_REVIEW_DIFF_FILE" 2>/dev/null || true
  if ! cmp -s "$PRE_REVIEW_STATUS_FILE" "$POST_REVIEW_STATUS_FILE" || ! cmp -s "$PRE_REVIEW_DIFF_FILE" "$POST_REVIEW_DIFF_FILE"; then
    echo "[codex_review_gate] review side effects remain after restore; see $POST_REVIEW_STATUS_FILE and $POST_REVIEW_DIFF_FILE" >> "$REVIEW_DIR/review_output.txt"
    return 1
  fi

  return 0
}

if ! restore_review_side_effects; then
  VERDICT="fail"
  REASON="review gate side-effect restore failed"
  cat > "$VERDICT_FILE" <<EOF
{
  "verdict": "$VERDICT",
  "reason": "$REASON",
  "exit_code": $EXIT_CODE,
  "backend": "$CODEX_REVIEW_BACKEND",
  "timestamp": "$(date -Iseconds)",
  "review_dir": "$REVIEW_DIR"
}
EOF
elif [[ "$REVIEW_SIDE_EFFECTS_DETECTED" == "1" ]]; then
  VERDICT="fail"
  REASON="review gate detected and restored worktree side effects"
  cat > "$VERDICT_FILE" <<EOF
{
  "verdict": "$VERDICT",
  "reason": "$REASON",
  "exit_code": $EXIT_CODE,
  "backend": "$CODEX_REVIEW_BACKEND",
  "timestamp": "$(date -Iseconds)",
  "review_dir": "$REVIEW_DIR"
}
EOF
fi

write_verdict_file() {
  cat > "$VERDICT_FILE" <<EOF
{
  "verdict": "$VERDICT",
  "reason": "$REASON",
  "exit_code": $EXIT_CODE,
  "backend": "$CODEX_REVIEW_BACKEND",
  "timestamp": "$(date -Iseconds)",
  "review_dir": "$REVIEW_DIR"
}
EOF
}

run_auto_commit_if_requested() {
  if [[ "$CODEX_REVIEW_AUTO_COMMIT" != "1" ]]; then
    return 0
  fi

  local auto_commit_file="$REVIEW_DIR/auto_commit.json"
  if [[ "$IS_UNCOMMITTED_REVIEW" != "true" ]]; then
    cat > "$auto_commit_file" <<EOF
{
  "status": "skipped",
  "reason": "auto commit only supports --uncommitted review"
}
EOF
    return 0
  fi

  if [[ "$VERDICT" != "pass" ]]; then
    cat > "$auto_commit_file" <<EOF
{
  "status": "skipped",
  "reason": "review verdict is not pass"
}
EOF
    return 0
  fi

  local untracked
  untracked="$(git status --porcelain=v1 --untracked-files=all -- "${REVIEW_PATHSPEC_ARGS[@]}" 2>/dev/null | grep '^??' || true)"
  if [[ -n "$untracked" ]]; then
    cat > "$auto_commit_file" <<EOF
{
  "status": "failed",
  "reason": "untracked files are present; review diff does not cover their contents",
  "untracked": $(python3 -c 'import json,sys; print(json.dumps(sys.stdin.read().splitlines()))' <<< "$untracked")
}
EOF
    VERDICT="fail"
    REASON="auto commit refused because untracked files are present"
    write_verdict_file
    return 1
  fi

  local preexisting_staged
  preexisting_staged="$(git diff --cached --name-only 2>/dev/null || true)"
  if [[ -n "$preexisting_staged" ]]; then
    cat > "$auto_commit_file" <<EOF
{
  "status": "failed",
  "reason": "staged changes are already present; refusing to mix pre-staged content with review-gate auto commit",
  "staged": $(python3 -c 'import json,sys; print(json.dumps(sys.stdin.read().splitlines()))' <<< "$preexisting_staged")
}
EOF
    VERDICT="fail"
    REASON="auto commit refused because staged changes are already present"
    write_verdict_file
    return 1
  fi

  AUTO_COMMIT_PATHSPEC_ARGS=()
  if [[ -n "$CODEX_REVIEW_AUTO_COMMIT_PATHS" ]]; then
    # Intentionally split pathspecs on shell whitespace for env-driven usage.
    # shellcheck disable=SC2206
    AUTO_COMMIT_PATHSPEC_ARGS=($CODEX_REVIEW_AUTO_COMMIT_PATHS)
  else
    AUTO_COMMIT_PATHSPEC_ARGS=("${REVIEW_PATHSPEC_ARGS[@]}")
  fi

  git add -- "${AUTO_COMMIT_PATHSPEC_ARGS[@]}"

  if git diff --cached --quiet --exit-code; then
    cat > "$auto_commit_file" <<EOF
{
  "status": "skipped",
  "reason": "no staged changes"
}
EOF
    return 0
  fi

  local commit_message="$CODEX_REVIEW_AUTO_COMMIT_MESSAGE"
  if [[ -z "$commit_message" ]]; then
    commit_message="chore: apply reviewed changes"
  fi

  if ! git commit -m "$commit_message" > "$REVIEW_DIR/auto_commit_output.txt" 2>&1; then
    cat > "$auto_commit_file" <<EOF
{
  "status": "failed",
  "reason": "git commit failed",
  "output_path": "$REVIEW_DIR/auto_commit_output.txt"
}
EOF
    VERDICT="fail"
    REASON="auto commit failed"
    write_verdict_file
    return 1
  fi

  local commit_hash
  commit_hash="$(git rev-parse HEAD)"
  cat > "$auto_commit_file" <<EOF
{
  "status": "committed",
  "commit": "$commit_hash",
  "message": $(python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$commit_message"),
  "output_path": "$REVIEW_DIR/auto_commit_output.txt"
}
EOF
  echo "[codex_review_gate] auto commit created $commit_hash" >> "$REVIEW_DIR/review_output.txt"
  return 0
}

AUTO_COMMIT_EXIT=0
run_auto_commit_if_requested || AUTO_COMMIT_EXIT=$?

# Print output
cat "$REVIEW_DIR/review_output.txt"
echo ""
echo "---"
cat "$VERDICT_FILE"
echo ""

if [[ "$VERDICT" == "fail" && "$EXIT_CODE" -eq 0 ]]; then
  exit 1
fi
if [[ "$AUTO_COMMIT_EXIT" -ne 0 ]]; then
  exit "$AUTO_COMMIT_EXIT"
fi
exit "$EXIT_CODE"
