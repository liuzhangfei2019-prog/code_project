#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STAMP="$(date +%Y%m%d_%H%M%S)"
OUT_DIR="$ROOT/backups/source_snapshots/$STAMP"

mkdir -p "$OUT_DIR/scripts" "$OUT_DIR/quant_mvp" "$OUT_DIR/tests"

copy_if_exists() {
  local src="$1"
  local dst="$2"
  if [[ -f "$src" ]]; then
    cp "$src" "$dst"
  fi
}

copy_if_exists "$ROOT/scripts/run_quant_webui.py" "$OUT_DIR/scripts/run_quant_webui.py"
copy_if_exists "$ROOT/quant_mvp/webui_data.py" "$OUT_DIR/quant_mvp/webui_data.py"
copy_if_exists "$ROOT/scripts/run_webui_task.py" "$OUT_DIR/scripts/run_webui_task.py"
copy_if_exists "$ROOT/tests/test_webui_text.py" "$OUT_DIR/tests/test_webui_text.py"
copy_if_exists "$ROOT/tests/test_webui_data.py" "$OUT_DIR/tests/test_webui_data.py"

cat > "$OUT_DIR/README.txt" <<EOF
Source snapshot created at: $STAMP
Root: $ROOT

Included files:
- scripts/run_quant_webui.py
- quant_mvp/webui_data.py
- scripts/run_webui_task.py
- tests/test_webui_text.py
- tests/test_webui_data.py
EOF

echo "$OUT_DIR"
