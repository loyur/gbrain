#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
LOG_DIR="$ROOT_DIR/logs"
DOWNLOAD_DIR="/tmp/camoufox-manual"
ZIP_PATH="$DOWNLOAD_DIR/camoufox-135.0.1-beta.24-mac.arm64.zip"
INSTALL_DIR="$HOME/Library/Caches/camoufox"
URL="https://github.com/daijro/camoufox/releases/download/v135.0.1-beta.24/camoufox-135.0.1-beta.24-mac.arm64.zip"
EXPECTED_SIZE=297579070

mkdir -p "$LOG_DIR" "$DOWNLOAD_DIR"

echo "[$(date -Iseconds)] camoufox download start"
curl -L --fail \
  --retry 5 \
  --retry-delay 10 \
  --connect-timeout 30 \
  --continue-at - \
  --output "$ZIP_PATH" \
  "$URL"

actual_size="$(stat -f '%z' "$ZIP_PATH")"
if [[ "$actual_size" != "$EXPECTED_SIZE" ]]; then
  echo "[$(date -Iseconds)] size mismatch: expected=$EXPECTED_SIZE actual=$actual_size" >&2
  exit 2
fi

rm -rf "$INSTALL_DIR"
mkdir -p "$INSTALL_DIR"
unzip -q "$ZIP_PATH" -d "$INSTALL_DIR"
printf '{"version":"135.0.1","release":"beta.24"}' > "$INSTALL_DIR/version.json"
chmod -R 755 "$INSTALL_DIR"

npx -y camoufox-js@0.8.5 version
echo "[$(date -Iseconds)] camoufox download complete: $INSTALL_DIR"
