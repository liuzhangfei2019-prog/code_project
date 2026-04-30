#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

WEBUI_HOST="${WEBUI_HOST:-0.0.0.0}"
WEBUI_PORT="${WEBUI_PORT:-8501}"

pick_python() {
  local c
  for c in "${QUANT_PYTHON:-}" python3.12 python3.11 python3.10 python3; do
    [[ -z "$c" ]] && continue
    if command -v "$c" >/dev/null 2>&1; then
      if "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
        echo "$c"
        return 0
      fi
    fi
  done
  return 1
}

if ! PYTHON_EXE="$(pick_python)"; then
  echo "[ERROR] Need Python 3.10+ on PATH (this project uses modern syntax and dependencies)."
  echo "       On RHEL/CentOS you may have python3.11 — install pip: python3.11 -m ensurepip --upgrade"
  echo "       Then: cd \"$(pwd)\" && python3.11 -m pip install -e '.[quant,ui]'"
  exit 1
fi

bash "$ROOT/stop_webui.sh" >/dev/null 2>&1 || true

if ! "$PYTHON_EXE" -c "import streamlit" >/dev/null 2>&1; then
  echo "[ERROR] Missing dependency: streamlit."
  echo "Run: $PYTHON_EXE -m pip install -e '.[quant,ui]'"
  exit 1
fi

mkdir -p "$ROOT/.streamlit" "$ROOT/reports/quant_mvp"
cat > "$ROOT/.streamlit/config.toml" <<'EOF'
[browser]
gatherUsageStats = false
[server]
headless = true
address = "__WEBUI_HOST__"
port = __WEBUI_PORT__
EOF
sed -i "s/__WEBUI_HOST__/$WEBUI_HOST/g" "$ROOT/.streamlit/config.toml"
sed -i "s/__WEBUI_PORT__/$WEBUI_PORT/g" "$ROOT/.streamlit/config.toml"

nohup "$PYTHON_EXE" -m streamlit run "$ROOT/scripts/run_quant_webui.py" \
  --server.headless true \
  --server.address "$WEBUI_HOST" \
  --browser.gatherUsageStats false \
  --server.port "$WEBUI_PORT" \
  > "$ROOT/reports/quant_mvp/webui.log" 2>&1 &

echo $! > "$ROOT/.streamlit/webui.pid"
READY="0"
for _ in $(seq 1 10); do
  sleep 1
  if command -v curl >/dev/null 2>&1; then
    if curl --noproxy '*' -sSI --max-time 2 "http://127.0.0.1:${WEBUI_PORT}" >/dev/null 2>&1; then
      READY="1"
      break
    fi
  fi
  WEBUI_PID="$(cat "$ROOT/.streamlit/webui.pid" 2>/dev/null || true)"
  if [[ -n "$WEBUI_PID" ]] && kill -0 "$WEBUI_PID" >/dev/null 2>&1; then
    READY="1"
  fi
done

if [[ "$READY" != "1" ]]; then
  echo "[ERROR] Web UI process exited unexpectedly."
  echo "[ERROR] Last logs:"
  tail -n 40 "$ROOT/reports/quant_mvp/webui.log" 2>/dev/null || true
  exit 1
fi

HOST_IPS="$(hostname -I 2>/dev/null || true)"
if [[ -z "${HOST_IPS:-}" ]]; then
  HOST_IPS="127.0.0.1"
fi

echo "Web UI is starting..."
echo "Listen: ${WEBUI_HOST}:${WEBUI_PORT}"
echo "Access URLs:"
for ip in ${HOST_IPS}; do
  echo "  - http://${ip}:${WEBUI_PORT}"
done
echo "Log file: reports/quant_mvp/webui.log"

PROXY_VAL="${http_proxy:-${HTTP_PROXY:-}}"
NO_PROXY_VAL="${no_proxy:-${NO_PROXY:-}}"
if [[ -n "$PROXY_VAL" ]] && [[ ",${NO_PROXY_VAL}," != *",64.176.62.74,"* ]] && [[ ",${NO_PROXY_VAL}," != *",192.168.0.0/16,"* ]]; then
  echo "[WARN] Proxy detected: $PROXY_VAL"
  echo "[WARN] If http://64.176.62.74:${WEBUI_PORT} is not reachable, add this to NO_PROXY/no_proxy:"
  echo "       127.0.0.1,localhost,::1,64.176.62.74,192.168.0.0/16"
fi

if command -v xdg-open >/dev/null 2>&1; then
  xdg-open "http://127.0.0.1:${WEBUI_PORT}" >/dev/null 2>&1 || true
fi
