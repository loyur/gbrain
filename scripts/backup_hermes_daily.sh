#!/bin/bash
set -euo pipefail

HERMES_HOME="${HOME}/.hermes"
MEMORY_DIR="${HERMES_HOME}/memory"
DXWX_DIR="${HERMES_HOME}/dxwx"
DXWX_CONFIG="${DXWX_DIR}/config/config.yaml"
BACKUP_ROOT="${HERMES_HOME}/backup/daily-hermes"
RUN_TS="$(date '+%Y%m%d_%H%M%S')"
RUN_DIR="${BACKUP_ROOT}/${RUN_TS}"
CONFIG_ARCHIVE="${RUN_DIR}/hermes-config.tar.gz"
MEMORY_ARCHIVE="${RUN_DIR}/hermes-memory.tar.gz"
DB_ARCHIVE="${RUN_DIR}/dxwx_pgdump.sql.gz"
MANIFEST="${RUN_DIR}/manifest.txt"

mkdir -p "${RUN_DIR}"

find_pg_dump() {
  if command -v pg_dump >/dev/null 2>&1; then
    command -v pg_dump
    return 0
  fi

  local candidates=(
    "/opt/homebrew/opt/postgresql@17/bin/pg_dump"
    "/opt/homebrew/Cellar/postgresql@17/17.9/bin/pg_dump"
    "/usr/local/opt/postgresql@17/bin/pg_dump"
  )

  local candidate
  for candidate in "${candidates[@]}"; do
    if [[ -x "${candidate}" ]]; then
      printf '%s\n' "${candidate}"
      return 0
    fi
  done

  candidate="$(find /opt/homebrew /usr/local -path '*/bin/pg_dump' -type f 2>/dev/null | head -n 1 || true)"
  if [[ -n "${candidate}" && -x "${candidate}" ]]; then
    printf '%s\n' "${candidate}"
    return 0
  fi

  return 1
}

extract_db_value() {
  local key="$1"
  awk -v target="${key}" '
    /^database:[[:space:]]*$/ { in_db=1; next }
    in_db && /^[^[:space:]]/ { in_db=0 }
    in_db && $1 == target ":" {
      sub("^[^:]+:[[:space:]]*", "", $0)
      gsub(/^"|"$/, "", $0)
      print $0
      exit
    }
  ' "${DXWX_CONFIG}"
}

PG_DUMP_BIN="$(find_pg_dump || true)"

CONFIG_ITEMS=(
  ".env"
  ".env.example"
  ".prompt_config.json"
  "config.yaml"
  "auth-profiles.json"
  "exec-approvals.json"
  "config"
  "credentials"
  "hooks"
  "prompts"
  "identity"
  "cron/jobs.json"
)

CONFIG_REL=()
for rel in "${CONFIG_ITEMS[@]}"; do
  if [[ -e "${HERMES_HOME}/${rel}" ]]; then
    CONFIG_REL+=("${rel}")
  fi
done

while IFS= read -r rel; do
  [[ -n "${rel}" ]] && CONFIG_REL+=("${rel}")
done < <(cd "${HERMES_HOME}" && find agents -mindepth 2 -maxdepth 2 -type d -name agent -print 2>/dev/null | sort)

if [[ ${#CONFIG_REL[@]} -eq 0 ]]; then
  echo "ERROR: no Hermes config items found to back up" >&2
  exit 1
fi

tar -czf "${CONFIG_ARCHIVE}" -C "${HERMES_HOME}" "${CONFIG_REL[@]}"

if [[ -d "${MEMORY_DIR}" ]]; then
  tar -czf "${MEMORY_ARCHIVE}" -C "${HERMES_HOME}" memory
fi

if [[ -n "${PG_DUMP_BIN}" && -f "${DXWX_CONFIG}" ]]; then
  DB_HOST="$(extract_db_value host)"
  DB_PORT="$(extract_db_value port)"
  DB_NAME="$(extract_db_value name)"
  DB_USER="$(extract_db_value user)"
  DB_PASSWORD="$(extract_db_value password)"

  if [[ -n "${DB_HOST}" && -n "${DB_PORT}" && -n "${DB_NAME}" && -n "${DB_USER}" ]]; then
    PGPASSWORD="${DB_PASSWORD}" "${PG_DUMP_BIN}" \
      --host="${DB_HOST}" \
      --port="${DB_PORT}" \
      --username="${DB_USER}" \
      --dbname="${DB_NAME}" \
      --no-owner \
      --no-privileges \
      | gzip > "${DB_ARCHIVE}"
  fi
fi

cat > "${MANIFEST}" <<EOF
backup_time=${RUN_TS}
config_archive=${CONFIG_ARCHIVE}
EOF

if [[ -f "${MEMORY_ARCHIVE}" ]]; then
  printf 'memory_archive=%s\n' "${MEMORY_ARCHIVE}" >> "${MANIFEST}"
fi
if [[ -f "${DB_ARCHIVE}" ]]; then
  {
    printf 'database_archive=%s\n' "${DB_ARCHIVE}"
    printf 'database_host=%s\n' "${DB_HOST}"
    printf 'database_port=%s\n' "${DB_PORT}"
    printf 'database_name=%s\n' "${DB_NAME}"
    printf 'database_user=%s\n' "${DB_USER}"
    printf 'pg_dump_bin=%s\n' "${PG_DUMP_BIN}"
  } >> "${MANIFEST}"
fi

CONFIG_SIZE="$(du -sh "${CONFIG_ARCHIVE}" | awk '{print $1}')"

printf '%s\n' "Backup completed: ${RUN_DIR}"
printf '%s\n' "- config: ${CONFIG_ARCHIVE} (${CONFIG_SIZE})"
if [[ -f "${MEMORY_ARCHIVE}" ]]; then
  MEMORY_SIZE="$(du -sh "${MEMORY_ARCHIVE}" | awk '{print $1}')"
  printf '%s\n' "- memory: ${MEMORY_ARCHIVE} (${MEMORY_SIZE})"
fi
if [[ -f "${DB_ARCHIVE}" ]]; then
  DB_SIZE="$(du -sh "${DB_ARCHIVE}" | awk '{print $1}')"
  printf '%s\n' "- database: ${DB_ARCHIVE} (${DB_SIZE})"
fi
printf '%s\n' "- retention: handled by scripts/housekeep_hermes.py"
