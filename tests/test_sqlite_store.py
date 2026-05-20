import json
from pathlib import Path

from quant_mvp import sqlite_store
from quant_mvp.webui_data import (
    create_task_record,
    list_task_records,
    load_positions,
    save_positions,
    update_task_record,
)


def test_sqlite_connection_uses_wal(tmp_path: Path) -> None:
    db_path = tmp_path / "quant_state.sqlite"

    with sqlite_store.connect(db_path) as conn:
        sqlite_store.ensure_schema(conn)
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]

    assert mode.lower() == "wal"
    assert db_path.exists()


def test_positions_are_versioned_and_current_snapshot_is_latest(tmp_path: Path) -> None:
    target = tmp_path / "real_positions.json"

    save_positions(target, [{"symbol": "000001.SZ", "shares": 100, "cost_price": 10.5}])
    save_positions(target, [{"symbol": "000002.SZ", "shares": 200, "cost_price": 20.5}])

    loaded = load_positions(target)
    with sqlite_store.state_connection(target) as conn:
        snapshot_count = sqlite_store.count_position_snapshots(conn)

    assert snapshot_count == 2
    assert loaded["positions"] == [
        {
            "symbol": "000002.SZ",
            "shares": 200,
            "cost_price": 20.5,
            "opened_at": "",
            "stop_loss": "",
            "take_profit_1": "",
            "take_profit_2": "",
            "note": "",
        }
    ]
    assert not target.exists()


def test_positions_import_from_legacy_json_when_sqlite_empty(tmp_path: Path) -> None:
    target = tmp_path / "real_positions.json"
    target.write_text(
        json.dumps({"positions": [{"symbol": "000001.SZ", "shares": 100, "cost_price": 10.5}]}),
        encoding="utf-8",
    )

    loaded = load_positions(target)

    assert loaded["positions"][0]["symbol"] == "000001.SZ"
    with sqlite_store.state_connection(target) as conn:
        assert sqlite_store.count_position_snapshots(conn) == 1


def test_task_records_are_mirrored_to_sqlite(tmp_path: Path) -> None:
    tasks_dir = tmp_path / "webui_tasks"
    task = create_task_record(
        tasks_dir,
        title="真实持仓",
        category="真实持仓",
        command=["python3", "demo.py"],
        workdir=tmp_path,
    )
    task_path = tasks_dir / f"{task['task_id']}.json"

    updated = update_task_record(task_path, status="success", returncode=0)
    rows = list_task_records(tasks_dir)

    assert not task_path.exists()
    assert updated["status"] == "success"
    assert rows[0].task_id == task["task_id"]
    assert rows[0].status == "success"
    with sqlite_store.task_connection(tasks_dir) as conn:
        payloads = sqlite_store.list_task_records(conn)
    assert payloads[0]["task_id"] == task["task_id"]
