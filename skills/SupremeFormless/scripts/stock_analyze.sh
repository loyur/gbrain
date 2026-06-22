#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="/Users/loyuruan/.hermes/skills/SupremeFormless"
PYTHON_BIN="/Users/loyuruan/.hermes/venvs/SupremeFormless/venv/bin/python"
CLI_PATH="${REPO_ROOT}/analysis/stock_analysis/cli.py"
SMTP_CONFIG="${HOME}/.hermes/smtp.json"

usage() {
  cat <<'EOF'
Usage: ./scripts/stock_analyze.sh STOCK_CODE [--to EMAIL] [--output PATH|-o PATH]

Generate an HTML stock report, save it to a file, and email it.

Arguments:
  STOCK_CODE        Stock code or name, for example 300724.SZ, 300724, 600519.SH.

Options:
  --to EMAIL        Extra recipient email address. Can be used multiple times.
  --output PATH,
  -o PATH           HTML output path. Defaults to outputs/stock_reports/<code>_<timestamp>.html.
  --help, -h        Show this help.
EOF
}

fail() {
  echo "Error: $*" >&2
  exit 1
}

require_file() {
  local path="$1"
  local label="$2"
  [[ -e "$path" ]] || fail "${label} not found: ${path}"
}

stock_code=""
output_path=""
to_args=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --help|-h)
      usage
      exit 0
      ;;
    --to)
      [[ $# -ge 2 ]] || fail "--to requires an email address"
      [[ -n "$2" ]] || fail "--to requires a non-empty email address"
      to_args+=(--to "$2")
      shift 2
      ;;
    --output|-o)
      [[ $# -ge 2 ]] || fail "$1 requires a path"
      [[ -n "$2" ]] || fail "$1 requires a non-empty path"
      output_path="$2"
      shift 2
      ;;
    --*)
      fail "unknown option: $1"
      ;;
    *)
      [[ -z "$stock_code" ]] || fail "only one stock code is supported"
      stock_code="$1"
      shift
      ;;
  esac
done

[[ -n "$stock_code" ]] || fail "stock code is required"
[[ "$stock_code" != -* ]] || fail "stock code cannot start with '-'"

require_file "$REPO_ROOT" "repo"
require_file "$PYTHON_BIN" "python"
require_file "$CLI_PATH" "stock report CLI"
require_file "$SMTP_CONFIG" "SMTP config"

if [[ -z "$output_path" ]]; then
  timestamp="$(date +%Y%m%d_%H%M%S)"
  safe_code="${stock_code//[^A-Za-z0-9._-]/_}"
  output_path="${REPO_ROOT}/outputs/stock_reports/${safe_code}_${timestamp}.html"
fi

mkdir -p "$(dirname "$output_path")"

log_file="$(mktemp "${TMPDIR:-/tmp}/stock_analyze.XXXXXX.log")"
trap 'rm -f "$log_file"' EXIT

cmd=(
  "$PYTHON_BIN"
  -m analysis.stock_analysis.cli
  "$stock_code"
  --format html
  --output "$output_path"
  --email
)
if [[ ${#to_args[@]} -gt 0 ]]; then
  cmd+=("${to_args[@]}")
fi

echo "Stock code: $stock_code"
echo "Report path: $output_path"
echo "SMTP config: $SMTP_CONFIG"

set +e
(cd "$REPO_ROOT" && "${cmd[@]}") >"$log_file" 2>&1
exit_code=$?
set -e

echo "Exit code: $exit_code"
if [[ $exit_code -eq 0 ]]; then
  echo "CLI summary:"
  tail -n 20 "$log_file"
  exit 0
fi

echo "CLI failed; last output:" >&2
tail -n 40 "$log_file" >&2
exit "$exit_code"
