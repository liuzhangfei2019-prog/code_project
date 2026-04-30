#!/usr/bin/env bash
set -euo pipefail

START="2021-01-01"
END=""
OBJECTIVE="return_first"
DRY_RUN="0"
FORCE_MULTIFACTOR="1"
RUN_AUTO_TUNE="1"
END_LAG_DAYS="1"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --start)
      START="${2:-}"
      shift 2
      ;;
    --end)
      END="${2:-}"
      shift 2
      ;;
    --objective)
      OBJECTIVE="${2:-}"
      shift 2
      ;;
    --end-lag-days)
      END_LAG_DAYS="${2:-}"
      shift 2
      ;;
    --no-end-lag)
      END_LAG_DAYS="0"
      shift
      ;;
    --dry-run)
      DRY_RUN="1"
      shift
      ;;
    --run-auto-tune)
      RUN_AUTO_TUNE="1"
      shift
      ;;
    --skip-auto-tune)
      RUN_AUTO_TUNE="0"
      shift
      ;;
    --force-enable-multifactor)
      FORCE_MULTIFACTOR="1"
      shift
      ;;
    --no-force-enable-multifactor)
      FORCE_MULTIFACTOR="0"
      shift
      ;;
    -h|--help)
      cat <<'EOF'
Usage: scripts/run_daily_oneclick.sh [options]
  --start YYYY-MM-DD      Start date (default: 2021-01-01)
  --end YYYY-MM-DD        End date (default: today)
  --objective MODE        return_first|balanced (default: return_first)
  --end-lag-days N        Use end_date - N days as effective end (default: 1)
  --no-end-lag            Disable end-date lag (same as --end-lag-days 0)
  --force-enable-multifactor    Enable multifactor in daily pipeline (default: on)
  --no-force-enable-multifactor Disable multifactor override
  --run-auto-tune               Run auto-tune before daily guard/advice (default: on)
  --skip-auto-tune              Skip auto-tune step
  --dry-run               Print command without running
EOF
      exit 0
      ;;
    *)
      echo "[ERROR] Unknown argument: $1" >&2
      exit 1
      ;;
  esac
done

if [[ "$OBJECTIVE" != "return_first" && "$OBJECTIVE" != "balanced" ]]; then
  echo "[ERROR] --objective must be return_first or balanced" >&2
  exit 1
fi

if command -v python3 >/dev/null 2>&1; then
  PYTHON_EXE="python3"
elif command -v python >/dev/null 2>&1; then
  PYTHON_EXE="python"
else
  echo "[ERROR] Python not found in PATH." >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

resolve_tushare_token() {
  if [[ -n "${TUSHARE_TOKEN:-}" ]]; then
    printf '%s' "$TUSHARE_TOKEN"
    return 0
  fi
  local token_file="$PROJECT_ROOT/.secrets/tushare_token.txt"
  if [[ -f "$token_file" ]]; then
    tr -d '\r' < "$token_file" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' | head -n 1
    return 0
  fi
  return 1
}

TOKEN="$(resolve_tushare_token || true)"
if [[ -z "$TOKEN" ]]; then
  echo "[ERROR] Tushare token not found. Set TUSHARE_TOKEN or create .secrets/tushare_token.txt." >&2
  exit 1
fi

if [[ -z "$END" ]]; then
  END="$(date +%F)"
fi
if ! [[ "$END_LAG_DAYS" =~ ^[0-9]+$ ]]; then
  echo "[ERROR] --end-lag-days must be a non-negative integer" >&2
  exit 1
fi

END_EFFECTIVE="$END"
if [[ "$END_LAG_DAYS" -gt 0 ]]; then
  END_EFFECTIVE="$(date -d "$END - ${END_LAG_DAYS} day" +%F)"
fi

# 动态股票池按月快照缓存 + Tushare 请求超时（避免长时间无响应卡住）
: "${TUSHARE_DYNAMIC_CACHE_DIR:=reports/quant_mvp/_dynamic_universe_cache}"
: "${TUSHARE_SOCKET_TIMEOUT_SECONDS:=25}"
export TUSHARE_DYNAMIC_CACHE_DIR
export TUSHARE_SOCKET_TIMEOUT_SECONDS

CMD=(
  "$PYTHON_EXE"
  "scripts/run_quant_daily_pipeline_tushare.py"
  "--token" "$TOKEN"
  "--start" "$START"
  "--end" "$END_EFFECTIVE"
  "--objective" "$OBJECTIVE"
  "--run-daily-guard"
  "--run-intraday-ashare"
  "--intraday-frequency" "15m"
  "--intraday-count" "240"
  "--intraday-top-k" "10"
  "--intraday-bootstrap-ashare"
  "--correction-max-profiles" "3"
  "--retries" "2"
  "--retry-sleep" "2"
)

if [[ "$FORCE_MULTIFACTOR" == "1" ]]; then
  CMD+=("--force-enable-multifactor")
fi
if [[ "$RUN_AUTO_TUNE" == "1" ]]; then
  CMD+=("--run-auto-tune")
fi

echo "=== Quant Daily One-Click ==="
echo "Project Root : $PROJECT_ROOT"
echo "Start Date   : $START"
echo "End Date Raw : $END"
echo "End Date Use : $END_EFFECTIVE (lag=${END_LAG_DAYS}d)"
echo "Objective    : $OBJECTIVE"
echo "Multifactor  : $FORCE_MULTIFACTOR"
echo "Auto Tune    : $RUN_AUTO_TUNE"

if [[ "$DRY_RUN" == "1" ]]; then
  echo
  echo "[DryRun] Command:"
  printf '%q ' "${CMD[@]}"
  echo
  exit 0
fi

cd "$PROJECT_ROOT"
"${CMD[@]}"

echo
echo "=== Completed. Check ==="
echo "1) reports/quant_mvp/daily_pipeline_latest/pipeline_summary.json"
echo "2) reports/quant_mvp/daily_guard_latest.json"
echo "3) reports/quant_mvp/stock_advice_latest.json"
echo "4) reports/quant_mvp/intraday_advice_latest.json"
