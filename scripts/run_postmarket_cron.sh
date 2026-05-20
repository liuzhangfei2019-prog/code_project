#!/usr/bin/env bash
# 盘后复盘任务（交易日 15:30 触发）
# 包含：paper trade、real positions（可选）、daily recap
# 顺序：paper_trade → real_positions → recap（recap 汇总当天执行结果）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$ROOT/reports/quant_mvp/cron"
LOCK_DIR="$ROOT/.cache/locks"
LOCK_FILE="$LOCK_DIR/postmarket.lock"
export TZ=Asia/Shanghai
TS="$(date +%Y%m%d_%H%M%S)"
RUN_LOG="$LOG_DIR/postmarket_${TS}.log"
LATEST_LOG="$LOG_DIR/postmarket_latest.log"

mkdir -p "$LOG_DIR" "$LOCK_DIR"
exec > >(tee -a "$RUN_LOG") 2>&1

echo "[$(date '+%F %T')] [INFO] postmarket cron started"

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

# 尝试加载 token（real positions 需要）
if [[ -z "${TUSHARE_TOKEN:-}" && -f "$ROOT/.secrets/tushare_token.txt" ]]; then
  TUSHARE_TOKEN="$(tr -d '\r' < "$ROOT/.secrets/tushare_token.txt" \
    | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' | sed -n '1p')"
  export TUSHARE_TOKEN
fi

overall_status=0
(
  flock -n 9 || {
    echo "[$(date '+%F %T')] [WARN] postmarket already running, skip"
    exit 0
  }

  cd "$ROOT"
  step_fail=0

  # ── Step 1: 模拟盘交易（先于 recap，使当天结果进 recap）────
  echo "[$(date '+%F %T')] [INFO] step1: paper trade"
  "$PYTHON_EXE" scripts/run_quant_paper_trade.py || { echo "[WARN] paper trade failed"; step_fail=1; }

  # ── Step 2: 实盘持仓跟踪（有 token 且持仓状态已维护时才跑）──
  POSITIONS_FILE="$ROOT/reports/quant_mvp/real_positions.json"
  POSITIONS_DB="$ROOT/reports/quant_mvp/quant_state.sqlite"
  if [[ -n "${TUSHARE_TOKEN:-}" && ( -f "$POSITIONS_DB" || -f "$POSITIONS_FILE" ) ]]; then
    echo "[$(date '+%F %T')] [INFO] step2: real positions tracking"
    "$PYTHON_EXE" scripts/run_quant_real_positions_tushare.py \
      --token "$TUSHARE_TOKEN" \
      --positions-file "$POSITIONS_FILE" \
      --skip-existing || { echo "[WARN] real positions failed"; step_fail=1; }
  else
    echo "[$(date '+%F %T')] [SKIP] step2: no token or no positions state"
  fi

  # ── Step 3: 每日复盘汇总（最后跑，汇总上面的结果）─────────
  echo "[$(date '+%F %T')] [INFO] step3: daily recap"
  "$PYTHON_EXE" scripts/run_quant_daily_recap.py || { echo "[WARN] daily recap failed"; step_fail=1; }

  exit "$step_fail"
) 9>"$LOCK_FILE" || overall_status=$?

ln -sfn "$(basename "$RUN_LOG")" "$LATEST_LOG"
echo "[$(date '+%F %T')] [INFO] postmarket cron finished status=$overall_status"
exit "$overall_status"
