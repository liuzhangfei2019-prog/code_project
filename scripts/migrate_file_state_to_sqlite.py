"""Import existing file-backed Web UI state into SQLite.

This migration is additive: it never deletes or rewrites the legacy JSON/CSV
files. The Web UI keeps exporting those files for compatibility.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp import sqlite_store  # noqa: E402


def _load_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Migrate Web UI file state to SQLite")
    parser.add_argument("--report-dir", default="reports/quant_mvp")
    parser.add_argument(
        "--delete-legacy-files",
        action="store_true",
        help="导入成功后删除已迁移的状态 JSON/CSV 文件，仅保留 SQLite",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    report_dir = Path(args.report_dir)
    db_path = sqlite_store.resolve_db_path(report_dir)
    stats: dict[str, int] = {
        "positions": 0,
        "trade_records": 0,
        "signal_overrides": 0,
        "task_records": 0,
        "run_registry": 0,
    }

    with sqlite_store.state_connection(report_dir) as conn:
        positions_payload = _load_json(report_dir / "real_positions.json")
        positions = positions_payload.get("positions", [])
        if isinstance(positions, list) and positions:
            sqlite_store.save_positions(conn, [row for row in positions if isinstance(row, dict)], source="migration")
            stats["positions"] = len(positions)

        trades_payload = _load_json(report_dir / "trade_records.json")
        trades = trades_payload.get("records", [])
        if isinstance(trades, list):
            trade_rows = [row for row in trades if isinstance(row, dict)]
            sqlite_store.save_trade_records(conn, trade_rows)
            stats["trade_records"] = len(trade_rows)

        overrides_payload = _load_json(report_dir / "manual_signal_overrides.json")
        overrides = overrides_payload.get("overrides", [])
        if isinstance(overrides, list):
            override_rows = [row for row in overrides if isinstance(row, dict)]
            sqlite_store.save_signal_overrides(conn, override_rows)
            stats["signal_overrides"] = len(override_rows)

        registry_path = report_dir / "run_registry.csv"
        if registry_path.exists():
            with registry_path.open("r", encoding="utf-8", newline="") as fh:
                registry_rows = list(csv.DictReader(fh))
            sqlite_store.import_run_registry(conn, registry_rows)
            stats["run_registry"] = len(registry_rows)

    tasks_dir = report_dir / "webui_tasks"
    if tasks_dir.exists():
        with sqlite_store.task_connection(tasks_dir) as conn:
            for task_path in sorted(tasks_dir.glob("*.json")):
                payload = _load_json(task_path)
                if not payload:
                    continue
                sqlite_store.upsert_task_record(conn, payload, task_path=task_path)
                stats["task_records"] += 1
                if args.delete_legacy_files:
                    task_path.unlink(missing_ok=True)

    if args.delete_legacy_files:
        for legacy_file in (
            report_dir / "real_positions.json",
            report_dir / "trade_records.json",
            report_dir / "manual_signal_overrides.json",
            report_dir / "run_registry.csv",
        ):
            legacy_file.unlink(missing_ok=True)

    print(f"SQLite DB: {db_path}")
    for key, value in stats.items():
        print(f"{key}: {value}")


if __name__ == "__main__":
    main()
