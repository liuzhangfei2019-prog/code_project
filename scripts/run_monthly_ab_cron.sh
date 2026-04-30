#!/usr/bin/env bash
# 月度因子 A/B 验证任务（每月1日 02:00 触发）
# 需要 TUSHARE_TOKEN 或 .secrets/tushare_token.txt
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$ROOT/reports/quant_mvp/cron"
LOCK_DIR="$ROOT/.cache/locks"
LOCK_FILE="$LOCK_DIR/monthly_ab.lock"
export TZ=Asia/Shanghai
TS="$(date +%Y%m%d_%H%M%S)"
RUN_LOG="$LOG_DIR/monthly_ab_${TS}.log"
LATEST_LOG="$LOG_DIR/monthly_ab_latest.log"

mkdir -p "$LOG_DIR" "$LOCK_DIR"
exec > >(tee -a "$RUN_LOG") 2>&1

echo "[$(date '+%F %T')] [INFO] monthly factor AB cron started"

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

if [[ -z "${TUSHARE_TOKEN:-}" && -f "$ROOT/.secrets/tushare_token.txt" ]]; then
  TUSHARE_TOKEN="$(tr -d '\r' < "$ROOT/.secrets/tushare_token.txt" \
    | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' | sed -n '1p')"
  export TUSHARE_TOKEN
fi

if [[ -z "${TUSHARE_TOKEN:-}" ]]; then
  echo "[$(date '+%F %T')] [ERROR] missing TUSHARE_TOKEN" && exit 1
fi

# ── 检查 auto_tune_best_params_latest.json 是否存在（必要前置文件）
PARAMS_FILE="$ROOT/reports/quant_mvp/auto_tune_best_params_latest.json"
if [[ ! -f "$PARAMS_FILE" ]]; then
  FALLBACK="$(ls -t "$ROOT/reports/quant_mvp/auto_tune_best_params_"*.json 2>/dev/null | head -n 1 || true)"
  if [[ -n "$FALLBACK" ]]; then
    echo "[$(date '+%F %T')] [WARN] auto_tune_best_params_latest.json not found, using fallback: $FALLBACK"
    PARAMS_FILE="$FALLBACK"
  else
    echo "[$(date '+%F %T')] [ERROR] no auto_tune_best_params*.json found — run main pipeline first" && exit 1
  fi
fi

# 使用最近1年的数据做因子AB对比
START_DATE="$(date -d '1 year ago' +%F)"
END_DATE="$(date -d '1 day ago' +%F)"

overall_status=0
(
  flock -n 9 || {
    echo "[$(date '+%F %T')] [WARN] monthly AB already running, skip"
    exit 0
  }

  cd "$ROOT"

  echo "[$(date '+%F %T')] [INFO] factor AB: $START_DATE -> $END_DATE, params: $PARAMS_FILE"
  "$PYTHON_EXE" scripts/run_quant_factor_ab_tushare.py \
    --token "$TUSHARE_TOKEN" \
    --start "$START_DATE" \
    --end   "$END_DATE" \
    --skip-existing \
    --snapshot-frequency monthly \
    --params-json "$PARAMS_FILE"

) 9>"$LOCK_FILE" || overall_status=$?

ln -sfn "$(basename "$RUN_LOG")" "$LATEST_LOG"
echo "[$(date '+%F %T')] [INFO] monthly factor AB cron finished status=$overall_status"
exit "$overall_status"
