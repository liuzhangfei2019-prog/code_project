#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUNNER="$ROOT/scripts/run_daily_pipeline_cron.sh"
CRON_LOG_DIR="$ROOT/reports/quant_mvp/cron"
CRON_DISPATCH_LOG="$CRON_LOG_DIR/cron_dispatch.log"

normalize_schedule() {
  local raw="${1:-}"
  local normalized=""
  local token=""
  local hour=""
  local minute=""
  local hour_num=0
  local minute_num=0

  if [[ -z "$raw" ]]; then
    raw="08:00 11:30 15:00 20:00"
  fi

  # 兼容标准 cron 多行表达式输入（带 *）
  if grep -q '\*' <<<"$raw"; then
    printf '%s\n' "$raw"
    return 0
  fi

  raw="$(tr ',\t' '  ' <<<"$raw" | tr '\n' ' ')"
  for token in $raw; do
    if [[ "$token" =~ ^([0-9]{1,2}):([0-9]{1,2})$ ]]; then
      hour="${BASH_REMATCH[1]}"
      minute="${BASH_REMATCH[2]}"
    elif [[ "$token" =~ ^[0-9]{1,2}$ ]]; then
      hour="$token"
      minute="0"
    else
      echo "[ERROR] invalid schedule token: $token" >&2
      echo "        expected HH or HH:MM, e.g. 08 11:30 15 20" >&2
      exit 1
    fi

    hour_num=$((10#$hour))
    minute_num=$((10#$minute))

    if ((hour_num < 0 || hour_num > 23 || minute_num < 0 || minute_num > 59)); then
      echo "[ERROR] invalid time: ${hour}:${minute}" >&2
      exit 1
    fi

    normalized+="${minute_num} ${hour_num} * * *"$'\n'
  done

  printf '%s' "$normalized"
}

CRON_EXPRS="$(normalize_schedule "${1:-}")"

mkdir -p "$CRON_LOG_DIR"
chmod +x "$RUNNER"

tmp_current="$(mktemp)"
tmp_next="$(mktemp)"
trap 'rm -f "$tmp_current" "$tmp_next"' EXIT

crontab -l 2>/dev/null > "$tmp_current" || true

# 移除旧任务，防止重复。
grep -v "run_daily_pipeline_cron.sh" "$tmp_current" | grep -v "^CRON_TZ=" > "$tmp_next" || true

{
  cat "$tmp_next"
  echo "CRON_TZ=Asia/Shanghai"
  while IFS= read -r expr; do
    [[ -z "$expr" ]] && continue
    echo "$expr cd $ROOT && bash $RUNNER >> $CRON_DISPATCH_LOG 2>&1"
  done <<< "$CRON_EXPRS"
} | crontab -

echo "Installed pipeline cron job."
echo "Schedule :"
while IFS= read -r expr; do
  [[ -z "$expr" ]] && continue
  echo "  - $expr (Asia/Shanghai)"
done <<< "$CRON_EXPRS"
echo "Runner   : $RUNNER"
echo "Logs     : $CRON_LOG_DIR"
echo "Show all : crontab -l"
