#!/usr/bin/env bash
# 日志轮转：每天 03:00 触发
#   - 删除 cron/ 目录下超过 30 天的时间戳日志（*_latest.log 保留）
#   - cron_dispatch.log 超过 50MiB 时截断
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export TZ=Asia/Shanghai

LOG_DIR="$ROOT/reports/quant_mvp/cron"
LOCK_DIR="$ROOT/.cache/locks"
LOCK_FILE="$LOCK_DIR/log_cleanup.lock"
TS="$(date +%Y%m%d_%H%M%S)"
RUN_LOG="$LOG_DIR/log_cleanup_${TS}.log"
LATEST_LOG="$LOG_DIR/log_cleanup_latest.log"

mkdir -p "$LOG_DIR" "$LOCK_DIR"
exec > >(tee -a "$RUN_LOG") 2>&1

echo "[$(date '+%F %T')] [INFO] log cleanup started"

command -v flock >/dev/null 2>&1 || { echo "[$(date '+%F %T')] [ERROR] flock not available" >&2; exit 1; }

overall_status=0
(
  flock -n 9 || { echo "[$(date '+%F %T')] [WARN] log cleanup already running, skip"; exit 0; }

  CRON_LOG_DIR="$LOG_DIR"

  # 删除 30 天前的时间戳日志（保留 *_latest.log）
  find "$CRON_LOG_DIR" -maxdepth 1 -name '*.log' \
    ! -name '*_latest.log' -mtime +30 -delete 2>/dev/null \
    && echo "[$(date '+%F %T')] [INFO] old logs (>30d) removed" \
    || echo "[$(date '+%F %T')] [WARN] find/delete encountered errors (non-fatal)"

  # cron_dispatch.log 超 50MiB 则截断
  DISPATCH="$CRON_LOG_DIR/cron_dispatch.log"
  if [[ -f "$DISPATCH" ]]; then
    size_bytes=$(stat -c%s "$DISPATCH" 2>/dev/null || echo 0)
    if [[ "$size_bytes" -gt 52428800 ]]; then
      truncate -s 0 "$DISPATCH"
      echo "[$(date '+%F %T')] [INFO] cron_dispatch.log truncated (was $((size_bytes / 1048576))MB)"
    fi
  fi

) 9>"$LOCK_FILE" || overall_status=$?

ln -sfn "$(basename "$RUN_LOG")" "$LATEST_LOG"
echo "[$(date '+%F %T')] [INFO] log cleanup finished status=$overall_status"
exit "$overall_status"
