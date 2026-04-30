#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$ROOT/reports/quant_mvp/cron"
LOCK_DIR="$ROOT/.cache/locks"
LOCK_FILE="$LOCK_DIR/daily_pipeline.lock"
export TZ=Asia/Shanghai
TS="$(date +%Y%m%d_%H%M%S)"
RUN_LOG="$LOG_DIR/pipeline_${TS}.log"
LATEST_LOG="$LOG_DIR/pipeline_latest.log"

mkdir -p "$LOG_DIR" "$LOCK_DIR"

exec > >(tee -a "$RUN_LOG") 2>&1

echo "[$(date '+%F %T')] [INFO] scheduled pipeline run started"
echo "[$(date '+%F %T')] [INFO] project root: $ROOT"

# 确保任何退出路径都打印 finished 行（供健康检查解析）
_on_exit() {
  local code=$?
  ln -sfn "$(basename "$RUN_LOG")" "$LATEST_LOG" 2>/dev/null || true
  echo "[$(date '+%F %T')] [INFO] scheduled pipeline run finished with status=$code"
}
trap _on_exit EXIT

# Cron 环境变量通常很少，补齐 PATH 以避免找不到 python3/bash。
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:${PATH:-}"

command -v flock >/dev/null 2>&1 || { echo "[$(date '+%F %T')] [ERROR] flock not available" >&2; exit 1; }

# 若未显式设置环境变量，自动尝试从 token 文件加载。
if [[ -z "${TUSHARE_TOKEN:-}" && -f "$ROOT/.secrets/tushare_token.txt" ]]; then
  TUSHARE_TOKEN="$(tr -d '\r' < "$ROOT/.secrets/tushare_token.txt" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' | sed -n '1p')"
  export TUSHARE_TOKEN
fi

if [[ -z "${TUSHARE_TOKEN:-}" ]]; then
  echo "[$(date '+%F %T')] [ERROR] missing TUSHARE_TOKEN and .secrets/tushare_token.txt"
  exit 1
fi

overall_status=0
(
  flock -n 9 || {
    echo "[$(date '+%F %T')] [WARN] previous pipeline run is still active, skip this round"
    exit 0
  }
  cd "$ROOT"
  bash "$ROOT/start_daily_pipeline.sh"
) 9>"$LOCK_FILE" || overall_status=$?

ln -sfn "$(basename "$RUN_LOG")" "$LATEST_LOG"
echo "[$(date '+%F %T')] [INFO] scheduled pipeline run finished with status=$overall_status"
exit "$overall_status"