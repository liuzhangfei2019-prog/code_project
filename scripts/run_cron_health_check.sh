#!/usr/bin/env bash
# Cron 任务运维健康检查包装器（每天 17:30 触发）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export TZ=Asia/Shanghai

LOG_DIR="$ROOT/reports/quant_mvp/cron"
LOCK_DIR="$ROOT/.cache/locks"
LOCK_FILE="$LOCK_DIR/health_check.lock"
TS="$(date +%Y%m%d_%H%M%S)"
RUN_LOG="$LOG_DIR/health_check_${TS}.log"
LATEST_LOG="$LOG_DIR/health_check_latest.log"

mkdir -p "$LOG_DIR" "$LOCK_DIR"
exec > >(tee -a "$RUN_LOG") 2>&1

export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:${PATH:-}"

_pick_python() {
  local c
  for c in "${QUANT_PYTHON:-}" python3.12 python3.11 python3.10 python3; do
    [[ -z "$c" ]] && continue
    if command -v "$c" >/dev/null 2>&1; then
      if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
        echo "$c"; return 0
      fi
    fi
  done
  return 1
}
if ! PYTHON_EXE="$(_pick_python)"; then
  echo "[$(date '+%F %T')] [ERROR] Python 3.10+ not found" >&2; exit 1
fi

command -v flock >/dev/null 2>&1 || { echo "[$(date '+%F %T')] [ERROR] flock not available" >&2; exit 1; }

overall_status=0
(
  flock -n 9 || { echo "[$(date '+%F %T')] [WARN] health check already running, skip"; exit 0; }
  cd "$ROOT"
  "$PYTHON_EXE" scripts/run_cron_health_check.py
) 9>"$LOCK_FILE" || overall_status=$?

ln -sfn "$(basename "$RUN_LOG")" "$LATEST_LOG"
echo "[$(date '+%F %T')] [INFO] health check finished status=$overall_status"
exit "$overall_status"
