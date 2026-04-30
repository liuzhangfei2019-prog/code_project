#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PID_FILE="$ROOT/.streamlit/webui.pid"

find_port_pids() {
  if command -v lsof >/dev/null 2>&1; then
    lsof -ti tcp:8501 2>/dev/null || true
    return
  fi
  if command -v ss >/dev/null 2>&1; then
    ss -lptn 'sport = :8501' 2>/dev/null | awk -F',' 'NR>1 {print $2}' | awk -F'=' '{print $2}' | sed '/^$/d' || true
    return
  fi
  true
}

PIDS="$(find_port_pids)"
if [[ -n "$PIDS" ]]; then
  echo "$PIDS" | xargs -r kill -9
  echo "Web UI server on port 8501 has been stopped."
else
  echo "No process is listening on port 8501."
fi

if [[ -f "$PID_FILE" ]]; then
  rm -f "$PID_FILE"
fi
