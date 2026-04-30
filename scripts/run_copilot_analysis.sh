#!/usr/bin/env bash
# run_copilot_analysis.sh — 使用本地结构化上下文生成当日量化分析报告
set -uo pipefail
export TZ=Asia/Shanghai
TS="$(date +%Y%m%d_%H%M%S)"
DATE="$(date +%Y%m%d)"
TRIGGER="manual"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --trigger)
            TRIGGER="${2:-manual}"
            shift 2
            ;;
        *)
            echo "[ERROR] unknown arg: $1"
            exit 1
            ;;
    esac
done

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
REPORTS="$ROOT/reports/quant_mvp"
CRON_LOGS="$ROOT/reports/quant_mvp/cron"
OUT_FILE="$REPORTS/copilot_analysis_${DATE}.md"
LATEST_FILE="$REPORTS/copilot_analysis_latest.md"
CONTEXT_FILE="$REPORTS/copilot_analysis_context_${DATE}.json"
LATEST_CONTEXT_FILE="$REPORTS/copilot_analysis_context_latest.json"
RUN_LOG="$CRON_LOGS/copilot_analysis_${TS}.log"
LATEST_LOG="$CRON_LOGS/copilot_analysis_latest.log"
LOCK_FILE="$CRON_LOGS/copilot_analysis.lock"
TMP_PROMPT=""
TMP_OUTPUT=""
CODEX_RUNTIME_HOME="${CODEX_HOME:-$ROOT/.codex-runtime}"
GENERATOR_KIND="fallback"
GENERATOR_LABEL="本地规则回退"
GENERATOR_NOTE=""

mkdir -p "$CRON_LOGS"
mkdir -p "$CODEX_RUNTIME_HOME"
if [[ -f "/root/.codex/auth.json" && ! -f "$CODEX_RUNTIME_HOME/auth.json" ]]; then
    cp /root/.codex/auth.json "$CODEX_RUNTIME_HOME/auth.json"
fi
if [[ -f "/root/.codex/config.toml" && ! -f "$CODEX_RUNTIME_HOME/config.toml" ]]; then
    cp /root/.codex/config.toml "$CODEX_RUNTIME_HOME/config.toml"
fi
exec > >(tee "$RUN_LOG") 2>&1

_on_exit() {
    local status=$?
    [[ -n "$TMP_PROMPT" && -f "$TMP_PROMPT" ]] && rm -f "$TMP_PROMPT"
    [[ -n "$TMP_OUTPUT" && -f "$TMP_OUTPUT" ]] && rm -f "$TMP_OUTPUT"
    echo "[$(date '+%H:%M:%S')] finished with status=$status"
}
trap _on_exit EXIT

echo "[$(date '+%H:%M:%S')] start copilot_analysis"

# flock: 防止重复运行
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
    echo "[WARN] Another copilot_analysis instance is running, exiting."
    exit 0
fi

PYTHON_BIN="${PYTHON_BIN:-python3}"

echo "[$(date '+%H:%M:%S')] building structured latest context..."
if ! "$PYTHON_BIN" "$ROOT/scripts/build_copilot_analysis_context.py" --trigger "$TRIGGER" >/dev/null; then
    echo "[ERROR] failed to build analysis context"
    exit 1
fi

ANALYSIS_OUTPUT=""
TMP_PROMPT="$(mktemp)"
TMP_OUTPUT="$(mktemp)"

echo "[$(date '+%H:%M:%S')] building codex analysis prompt..."
if ! "$PYTHON_BIN" "$ROOT/scripts/build_copilot_analysis_prompt.py" --context "$LATEST_CONTEXT_FILE" > "$TMP_PROMPT"; then
    echo "[ERROR] failed to build codex prompt"
    exit 1
fi

if command -v codex >/dev/null 2>&1; then
    echo "[$(date '+%H:%M:%S')] generating report with codex cli..."
    if CODEX_HOME="$CODEX_RUNTIME_HOME" codex exec -s read-only --skip-git-repo-check -C "$ROOT" -o "$TMP_OUTPUT" - < "$TMP_PROMPT"; then
        ANALYSIS_OUTPUT="$(cat "$TMP_OUTPUT")"
        GENERATOR_KIND="codex_cli"
        GENERATOR_LABEL="Codex CLI"
    else
        echo "[WARN] codex cli generation failed, fallback to local renderer"
        GENERATOR_NOTE="codex cli generation failed, fallback to local renderer"
    fi
else
    echo "[WARN] codex cli not available or not logged in, fallback to local renderer"
    GENERATOR_NOTE="codex cli not available in current runtime"
fi

if [[ -z "$ANALYSIS_OUTPUT" ]]; then
    echo "[$(date '+%H:%M:%S')] rendering fallback local report..."
    ANALYSIS_OUTPUT="$("$PYTHON_BIN" "$ROOT/scripts/render_copilot_analysis_report.py")"
fi
if [[ -z "$ANALYSIS_OUTPUT" ]]; then
    echo "[ERROR] report generation returned empty output"
    exit 1
fi

# ---- 写入输出文件 ----
printf '%s\n' "$ANALYSIS_OUTPUT" > "$OUT_FILE"

"$PYTHON_BIN" - <<PY
import json
from datetime import datetime
from pathlib import Path

latest_context = Path("$LATEST_CONTEXT_FILE")
if latest_context.exists():
    payload = json.loads(latest_context.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        payload["analysis_engine"] = {
            "kind": "$GENERATOR_KIND",
            "label": "$GENERATOR_LABEL",
            "note": "$GENERATOR_NOTE",
            "generated_at": datetime.now().isoformat(timespec="seconds"),
        }
        latest_context.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
PY

cp "$LATEST_CONTEXT_FILE" "$CONTEXT_FILE"

ln -sf "$(basename "$OUT_FILE")" "$LATEST_FILE"
ln -sf "$(basename "$RUN_LOG")" "$LATEST_LOG"

echo "[$(date '+%H:%M:%S')] analysis saved to $OUT_FILE"
echo "--- output preview ---"
head -30 "$OUT_FILE"
