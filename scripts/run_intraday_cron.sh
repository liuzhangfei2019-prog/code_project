#!/usr/bin/env bash
# 盘中分钟级信号更新（交易日 11:15 / 14:45 触发）
# 依赖：stock_advice_latest.json 由主流程生成
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$ROOT/reports/quant_mvp/cron"
LOCK_DIR="$ROOT/.cache/locks"
LOCK_FILE="$LOCK_DIR/intraday.lock"
export TZ=Asia/Shanghai
TS="$(date +%Y%m%d_%H%M%S)"
RUN_LOG="$LOG_DIR/intraday_${TS}.log"
LATEST_LOG="$LOG_DIR/intraday_latest.log"

mkdir -p "$LOG_DIR" "$LOCK_DIR"
exec > >(tee -a "$RUN_LOG") 2>&1

echo "[$(date '+%F %T')] [INFO] intraday cron started"

export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:${PATH:-}"

command -v flock >/dev/null 2>&1 || { echo "[$(date '+%F %T')] [ERROR] flock not available" >&2; exit 1; }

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

# ── 非交易日跳过 ──────────────────────────────────────────────
if ! "$PYTHON_EXE" "$ROOT/scripts/check_trade_day.py"; then
  echo "[$(date '+%F %T')] [SKIP] not a trading day"
  exit 0
fi

# ── 上游文件新鲜度检查（stock_advice_latest 必须是今天产出）──
ADVICE_FILE="$ROOT/reports/quant_mvp/stock_advice_latest.json"
TODAY="$(date +%F)"
if [[ ! -f "$ADVICE_FILE" ]]; then
  echo "[$(date '+%F %T')] [SKIP] stock_advice_latest.json not found, main pipeline not yet run"
  exit 0
fi
# 用文件修改时间判断当日 pipeline 是否已跑（asof 因 lag=1d 固定为昨天，不适合比较）
ADVICE_MDATE="$(date -r "$ADVICE_FILE" +%F 2>/dev/null || stat -c '%y' "$ADVICE_FILE" | cut -d' ' -f1)"
if [[ "$ADVICE_MDATE" != "$TODAY" ]]; then
  echo "[$(date '+%F %T')] [SKIP] stock_advice_latest.json not updated today (mtime=$ADVICE_MDATE), main pipeline not yet run"
  exit 0
fi

overall_status=0
(
  flock -n 9 || {
    echo "[$(date '+%F %T')] [WARN] intraday already running, skip"
    exit 0
  }
  cd "$ROOT"
  "$PYTHON_EXE" scripts/run_quant_intraday_ashare.py \
    --bootstrap-ashare \
    --frequency 15m \
    --count 240 \
    --top-k 10 \
    --objective return_first
) 9>"$LOCK_FILE" || overall_status=$?

ln -sfn "$(basename "$RUN_LOG")" "$LATEST_LOG"
echo "[$(date '+%F %T')] [INFO] intraday cron finished status=$overall_status"
exit "$overall_status"
