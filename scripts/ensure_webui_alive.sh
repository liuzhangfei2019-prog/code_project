#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${WEBUI_PORT:-8501}"
LOG_DIR="$ROOT/reports/quant_mvp"
LOG_FILE="$LOG_DIR/webui_keepalive.log"

mkdir -p "$LOG_DIR"

is_up() {
  curl --noproxy '*' -sS -I --max-time 3 "http://127.0.0.1:${PORT}" >/dev/null 2>&1
}

if is_up; then
  exit 0
fi

{
  echo "[$(date '+%F %T')] webui down, restarting..."
  cd "$ROOT"
  unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY all_proxy ALL_PROXY
  bash "$ROOT/start_webui.sh"
} >>"$LOG_FILE" 2>&1
