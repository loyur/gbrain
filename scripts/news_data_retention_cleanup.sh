#!/usr/bin/env bash
# news_data 保留清理：删除 supremeformless.news_data 中超过 2 个月的行。
#
# 清理依据：news 提炼结果已落入 macraw（skills/rainevo/memory/macraw/finance/raw/），
# PG 库里的原始 news_data 行属于爬虫快照，按 2 个月滚动保留即可。
# 顺序约束：本任务排在 pg-db-backup-weekly(01:17) 之后，保证"先备份、后清理"。
#
# 默认 dry-run（不删任何行）；cron 包装层显式传 --apply 才真正删除。
set -euo pipefail

PG_HOST="127.0.0.1"
PG_PORT="5432"
PG_USER="loyuruan"
PG_DB="supremeformless"
RETENTION_MONTHS="2"

DRY_RUN=1

usage() {
  cat <<'EOF'
Usage: news_data_retention_cleanup.sh [--apply|--dry-run] [--months N]

删除 supremeformless.news_data 中 COALESCE(pub_date, created_at) 早于
(now() - interval 'N months') 的行。

默认 dry-run（仅统计，不删除）。--apply 才真正 DELETE。
默认保留窗口：2 个月。
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --apply)
      DRY_RUN=0
      shift
      ;;
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --months)
      if [[ $# -lt 2 ]]; then echo "Missing value for --months" >&2; usage >&2; exit 2; fi
      RETENTION_MONTHS="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown argument: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if ! [[ "$RETENTION_MONTHS" =~ ^[0-9]+$ ]] || [[ "$RETENTION_MONTHS" -lt 1 ]]; then
  echo "Retention months must be a positive integer" >&2
  exit 2
fi

export PGHOST="$PG_HOST" PGPORT="$PG_PORT" PGUSER="$PG_USER" PGDATABASE="$PG_DB"

# ── 前置校验：PG 可连 + 表存在 + 行数合理 ──────────────
if ! psql -tA -c "SELECT 1;" >/dev/null 2>&1; then
  echo "[FATAL] 无法连接 PG: $PG_USER@$PG_HOST:$PG_PORT/$PG_DB" >&2
  exit 1
fi

if [ -z "$(psql -tA -c "SELECT to_regclass('public.news_data');")" ]; then
  echo "[FATAL] 表不存在: public.news_data（库=$PG_DB）" >&2
  exit 1
fi

TOTAL_ROWS=$(psql -tA -c "SELECT count(*) FROM news_data;")
# 待删行数（与 cutoff 口径一致）
TO_DELETE=$(psql -tA -c "SELECT count(*) FROM news_data WHERE COALESCE(pub_date, created_at) < (now() - interval '${RETENTION_MONTHS} months');")
CUTOFF=$(psql -tA -c "SELECT (now() - interval '${RETENTION_MONTHS} months')::date;")
MIN_TS=$(psql -tA -c "SELECT min(COALESCE(pub_date, created_at))::date FROM news_data;")
MAX_TS=$(psql -tA -c "SELECT max(COALESCE(pub_date, created_at))::date FROM news_data;")

echo "db=$PG_DB table=news_data"
echo "total_rows=$TOTAL_ROWS"
echo "retention_months=$RETENTION_MONTHS"
echo "cutoff=$CUTOFF (COALESCE(pub_date, created_at) < cutoff)"
echo "date_range=${MIN_TS}..${MAX_TS}"
echo "rows_to_delete=$TO_DELETE"
echo "dry_run=$DRY_RUN"

# 安全阀：若待删占比 > 60%，疑似口径错误，拒绝执行（dry-run 仍打印）
if [[ "$TOTAL_ROWS" -gt 0 ]]; then
  RATIO=$((TO_DELETE * 100 / TOTAL_ROWS))
  if [[ "$RATIO" -gt 60 ]]; then
    echo "[ABORT] 待删行占比 ${RATIO}%（>${TO_DELETE}/${TOTAL_ROWS}）超 60% 安全阀，疑似口径异常，拒绝执行。" >&2
    exit 3
  fi
fi

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "DRY-RUN: 不删除任何行。用 --apply 实际删除。"
  exit 0
fi

if [[ "$TO_DELETE" -eq 0 ]]; then
  echo "无需删除（待删行数=0）。"
  exit 0
fi

# ── 留痕：删除前 dump 待删 id 清单到 state/rainevo/ ─────
HERMES_HOME="${HERMES_HOME:-/Users/loyuruan/.hermes}"
AUDIT_DIR="$HERMES_HOME/state/rainevo"
mkdir -p "$AUDIT_DIR"
stamp="$(date +%Y%m%d_%H%M%S)"
AUDIT_FILE="$AUDIT_DIR/news_data_retention_deleted_${stamp}.txt"
psql -tA -c "SELECT id || '|' || COALESCE(pub_date, created_at)::text FROM news_data WHERE COALESCE(pub_date, created_at) < (now() - interval '${RETENTION_MONTHS} months') ORDER BY id;" > "$AUDIT_FILE"
echo "audit_file=$AUDIT_FILE ($(wc -l < "$AUDIT_FILE" | tr -d ' ') ids)"

# ── 实际删除 ──────────────────────────────────────────
DELETED=$(psql -tA -c "WITH del AS (DELETE FROM news_data WHERE COALESCE(pub_date, created_at) < (now() - interval '${RETENTION_MONTHS} months') RETURNING 1) SELECT count(*) FROM del;")
REMAINING=$(psql -tA -c "SELECT count(*) FROM news_data;")

echo "APPLY completed."
echo "rows_deleted=$DELETED"
echo "rows_remaining=$REMAINING"
echo "VACUUM ANALYZE news_data; (建议但不自动执行)"
