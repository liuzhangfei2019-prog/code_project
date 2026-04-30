#!/usr/bin/env bash
# 周度自检任务（本周首个交易日 16:30 触发，周一至周五均判断）
# 包含：strategy self-check、self acceptance check、paper trade acceptance
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="$ROOT/reports/quant_mvp/cron"
LOCK_DIR="$ROOT/.cache/locks"
LOCK_FILE="$LOCK_DIR/weekly_check.lock"
export TZ=Asia/Shanghai
TS="$(date +%Y%m%d_%H%M%S)"
RUN_LOG="$LOG_DIR/weekly_check_${TS}.log"
LATEST_LOG="$LOG_DIR/weekly_check_latest.log"

mkdir -p "$LOG_DIR" "$LOCK_DIR"
exec > >(tee -a "$RUN_LOG") 2>&1

echo "[$(date '+%F %T')] [INFO] weekly check cron started"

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

# ── 只在本周首个交易日运行（向前回看最多4天，找到首个交易日）
is_first_trade_day_of_week() {
  local today
  today="$(date +%F)"
  # 若昨天（往前最多4天内）存在交易日则今天不是本周首个
  for offset in 1 2 3 4; do
    local prev
    prev="$(date -d "$today - $offset day" +%F)"
    # 如果 prev 是本自然周内的交易日，则今天不是首个
    local prev_weekday
    prev_weekday="$(date -d "$prev" +%u)"  # 1=Mon ... 7=Sun
    if [[ "$prev_weekday" -le 5 ]]; then
      if "$PYTHON_EXE" "$ROOT/scripts/check_trade_day.py" "$prev" >/dev/null 2>&1; then
        return 1  # 有更早的交易日，今天不是本周首个
      fi
    else
      # 到达上周（周六/周日），停止向前查找
      break
    fi
  done
  return 0
}

if ! is_first_trade_day_of_week; then
  echo "[$(date '+%F %T')] [SKIP] not the first trading day of the week"
  exit 0
fi

overall_status=0
(
  flock -n 9 || {
    echo "[$(date '+%F %T')] [WARN] weekly check already running, skip"
    exit 0
  }

  cd "$ROOT"
  step_fail=0

  # ── Step 1: 策略与因子自检 ─────────────────────────────────
  echo "[$(date '+%F %T')] [INFO] step1: strategy self check"
  "$PYTHON_EXE" scripts/run_quant_strategy_self_check.py || { echo "[WARN] strategy self check failed"; step_fail=1; }

  # ── Step 2: 项目验收清单自检 ──────────────────────────────
  echo "[$(date '+%F %T')] [INFO] step2: self acceptance check"
  "$PYTHON_EXE" scripts/run_self_acceptance_check.py || { echo "[WARN] self acceptance check failed"; step_fail=1; }

  # ── Step 3: 模拟盘验收 ────────────────────────────────────
  echo "[$(date '+%F %T')] [INFO] step3: paper trade acceptance"
  "$PYTHON_EXE" scripts/run_quant_paper_trade_acceptance.py || { echo "[WARN] paper trade acceptance failed"; step_fail=1; }

  exit "$step_fail"
) 9>"$LOCK_FILE" || overall_status=$?

ln -sfn "$(basename "$RUN_LOG")" "$LATEST_LOG"
echo "[$(date '+%F %T')] [INFO] weekly check cron finished status=$overall_status"
exit "$overall_status"
