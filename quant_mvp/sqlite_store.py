"""SQLite backed state storage for Web UI mutable state.

The reports themselves remain files. This module stores small mutable state
with transactions and mirrors the legacy JSON files through callers.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator
from uuid import uuid4


DB_FILENAME = "quant_state.sqlite"
CURRENT_POSITIONS_KEY = "current_position_snapshot_id"
TRADE_RECORDS_STATE_KEY = "trade_records_initialized"
SIGNAL_OVERRIDES_STATE_KEY = "signal_overrides_initialized"
RUN_REGISTRY_STATE_KEY = "run_registry_initialized"


def resolve_db_path(path: str | Path) -> Path:
    """Resolve a state file/directory path to its report-local SQLite DB."""

    target = Path(path)
    if target.name == "webui_tasks":
        return target.parent / DB_FILENAME
    if target.suffix:
        return target.parent / DB_FILENAME
    return target / DB_FILENAME


def resolve_task_db_path(path: str | Path) -> Path:
    """Resolve task JSON path or task directory to its SQLite DB."""

    target = Path(path)
    if target.suffix == ".json":
        return target.parent.parent / DB_FILENAME
    return target.parent / DB_FILENAME


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open a SQLite connection and enable WAL-oriented pragmas."""

    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def state_connection(path: str | Path) -> Iterator[sqlite3.Connection]:
    """Open a schema-ready connection for a state path."""

    conn = connect(resolve_db_path(path))
    try:
        ensure_schema(conn)
        yield conn
    finally:
        conn.close()


@contextmanager
def task_connection(path: str | Path) -> Iterator[sqlite3.Connection]:
    """Open a schema-ready connection for a task path or directory."""

    conn = connect(resolve_task_db_path(path))
    try:
        ensure_schema(conn)
        yield conn
    finally:
        conn.close()


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Create all first-stage state tables if missing."""

    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS kv_state (
          key TEXT PRIMARY KEY,
          value TEXT NOT NULL,
          updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS position_snapshots (
          snapshot_id TEXT PRIMARY KEY,
          source TEXT NOT NULL,
          note TEXT,
          created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS positions (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          snapshot_id TEXT NOT NULL,
          symbol TEXT NOT NULL,
          shares INTEGER NOT NULL,
          cost_price REAL NOT NULL,
          opened_at TEXT,
          stop_loss REAL,
          take_profit_1 REAL,
          take_profit_2 REAL,
          note TEXT,
          FOREIGN KEY(snapshot_id) REFERENCES position_snapshots(snapshot_id)
        );

        CREATE INDEX IF NOT EXISTS idx_positions_snapshot_symbol
          ON positions(snapshot_id, symbol);

        CREATE TABLE IF NOT EXISTS trade_records (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          trade_date TEXT NOT NULL,
          symbol TEXT NOT NULL,
          side TEXT NOT NULL,
          shares INTEGER NOT NULL,
          price REAL NOT NULL,
          fee REAL DEFAULT 0,
          note TEXT,
          created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS signal_overrides (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          symbol TEXT NOT NULL,
          enabled INTEGER NOT NULL DEFAULT 0,
          override_action TEXT,
          override_buy_1 TEXT,
          override_buy_2 TEXT,
          override_sell_1 TEXT,
          override_sell_2 TEXT,
          override_stop_loss TEXT,
          reason TEXT,
          sort_order INTEGER NOT NULL DEFAULT 0,
          updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS task_records (
          task_id TEXT PRIMARY KEY,
          title TEXT NOT NULL,
          category TEXT NOT NULL,
          status TEXT NOT NULL,
          command_json TEXT NOT NULL,
          workdir TEXT,
          path TEXT NOT NULL,
          log_path TEXT,
          returncode INTEGER,
          runner_pid INTEGER,
          command_pid INTEGER,
          started_at TEXT,
          finished_at TEXT,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          payload_json TEXT
        );

        CREATE TABLE IF NOT EXISTS run_registry (
          run_id TEXT PRIMARY KEY,
          run_prefix TEXT,
          title TEXT,
          created_at TEXT,
          md_path TEXT,
          json_path TEXT,
          summary_json TEXT
        );
        """
    )


EXPECTED_TABLES = {
    "kv_state",
    "position_snapshots",
    "positions",
    "trade_records",
    "signal_overrides",
    "task_records",
    "run_registry",
}


def verify_schema(conn: sqlite3.Connection) -> dict[str, Any]:
    """T7: 启动时自检 SQLite schema，确保 7 张表全部存在。

    返回 {"ok": bool, "missing": list[str], "tables": list[str]}。
    调用方可决定 STRICT 模式下抛错，普通模式下记日志。
    """

    cur = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    )
    tables = [row[0] for row in cur.fetchall()]
    missing = sorted(EXPECTED_TABLES - set(tables))
    return {
        "ok": not missing,
        "missing": missing,
        "tables": tables,
    }


def _empty_to_none(value: Any) -> Any:
    return None if value == "" else value


def _none_to_empty(value: Any) -> Any:
    return "" if value is None else value


def mark_state(conn: sqlite3.Connection, key: str, value: str = "1") -> None:
    now = _now()
    conn.execute(
        """
        INSERT INTO kv_state(key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
        """,
        (key, value, now),
    )


def has_state(conn: sqlite3.Connection, key: str) -> bool:
    row = conn.execute("SELECT 1 FROM kv_state WHERE key = ?", (key,)).fetchone()
    return row is not None


def save_positions(conn: sqlite3.Connection, rows: list[dict[str, Any]], *, source: str = "webui") -> str:
    """Persist current positions as a new immutable snapshot."""

    now = _now()
    snapshot_id = now.replace("-", "").replace(":", "").replace("T", "_") + "_" + uuid4().hex[:8]
    with conn:
        conn.execute(
            "INSERT INTO position_snapshots(snapshot_id, source, note, created_at) VALUES (?, ?, ?, ?)",
            (snapshot_id, source, "", now),
        )
        conn.executemany(
            """
            INSERT INTO positions(
              snapshot_id, symbol, shares, cost_price, opened_at,
              stop_loss, take_profit_1, take_profit_2, note
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    snapshot_id,
                    str(row.get("symbol", "")).strip().upper(),
                    int(row.get("shares", 0) or 0),
                    float(row.get("cost_price", 0.0) or 0.0),
                    str(row.get("opened_at", "") or ""),
                    _empty_to_none(row.get("stop_loss", "")),
                    _empty_to_none(row.get("take_profit_1", "")),
                    _empty_to_none(row.get("take_profit_2", "")),
                    str(row.get("note", "") or ""),
                )
                for row in rows
                if isinstance(row, dict) and str(row.get("symbol", "")).strip()
            ],
        )
        conn.execute(
            """
            INSERT INTO kv_state(key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at
            """,
            (CURRENT_POSITIONS_KEY, snapshot_id, now),
        )
    return snapshot_id


def load_positions(conn: sqlite3.Connection) -> list[dict[str, Any]] | None:
    """Load current positions. Return None if no current snapshot exists."""

    state = conn.execute(
        "SELECT value FROM kv_state WHERE key = ?",
        (CURRENT_POSITIONS_KEY,),
    ).fetchone()
    if state is None:
        return None
    rows = conn.execute(
        """
        SELECT symbol, shares, cost_price, opened_at, stop_loss,
               take_profit_1, take_profit_2, note
        FROM positions
        WHERE snapshot_id = ?
        ORDER BY id
        """,
        (str(state["value"]),),
    ).fetchall()
    return [
        {
            "symbol": row["symbol"],
            "shares": row["shares"],
            "cost_price": row["cost_price"],
            "opened_at": row["opened_at"] or "",
            "stop_loss": _none_to_empty(row["stop_loss"]),
            "take_profit_1": _none_to_empty(row["take_profit_1"]),
            "take_profit_2": _none_to_empty(row["take_profit_2"]),
            "note": row["note"] or "",
        }
        for row in rows
    ]


def count_position_snapshots(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) AS n FROM position_snapshots").fetchone()
    return int(row["n"] if row else 0)


def save_trade_records(conn: sqlite3.Connection, rows: list[dict[str, Any]]) -> None:
    """Replace trade records with the provided normalized rows."""

    now = _now()
    with conn:
        conn.execute("DELETE FROM trade_records")
        conn.executemany(
            """
            INSERT INTO trade_records(trade_date, symbol, side, shares, price, fee, note, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    str(row.get("trade_date", "") or ""),
                    str(row.get("symbol", "")).strip().upper(),
                    str(row.get("side", "")).strip().upper(),
                    int(row.get("shares", 0) or 0),
                    float(row.get("price", 0.0) or 0.0),
                    float(row.get("fee", 0.0) or 0.0),
                    str(row.get("note", "") or ""),
                    now,
                )
                for row in rows
                if isinstance(row, dict) and str(row.get("symbol", "")).strip()
            ],
        )
        mark_state(conn, TRADE_RECORDS_STATE_KEY)


def load_trade_records(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT trade_date, symbol, side, shares, price, fee, note
        FROM trade_records
        ORDER BY trade_date, id
        """
    ).fetchall()
    return [dict(row) for row in rows]


def save_signal_overrides(conn: sqlite3.Connection, rows: list[dict[str, Any]]) -> None:
    """Replace manual signal overrides with the provided rows."""

    now = _now()
    with conn:
        conn.execute("DELETE FROM signal_overrides")
        conn.executemany(
            """
            INSERT INTO signal_overrides(
              symbol, enabled, override_action, override_buy_1, override_buy_2,
              override_sell_1, override_sell_2, override_stop_loss, reason,
              sort_order, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    str(row.get("symbol", "")).strip().upper(),
                    1 if bool(row.get("enabled", False)) else 0,
                    str(row.get("override_action", "") or ""),
                    str(row.get("override_buy_1", "") or ""),
                    str(row.get("override_buy_2", "") or ""),
                    str(row.get("override_sell_1", "") or ""),
                    str(row.get("override_sell_2", "") or ""),
                    str(row.get("override_stop_loss", "") or ""),
                    str(row.get("reason", "") or ""),
                    idx,
                    now,
                )
                for idx, row in enumerate(rows)
                if isinstance(row, dict) and str(row.get("symbol", "")).strip()
            ],
        )
        mark_state(conn, SIGNAL_OVERRIDES_STATE_KEY)


def load_signal_overrides(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT symbol, enabled, override_action, override_buy_1, override_buy_2,
               override_sell_1, override_sell_2, override_stop_loss, reason
        FROM signal_overrides
        ORDER BY sort_order, id
        """
    ).fetchall()
    return [
        {
            "symbol": row["symbol"],
            "enabled": bool(row["enabled"]),
            "override_action": row["override_action"] or "",
            "override_buy_1": row["override_buy_1"] or "",
            "override_buy_2": row["override_buy_2"] or "",
            "override_sell_1": row["override_sell_1"] or "",
            "override_sell_2": row["override_sell_2"] or "",
            "override_stop_loss": row["override_stop_loss"] or "",
            "reason": row["reason"] or "",
        }
        for row in rows
    ]


def upsert_task_record(conn: sqlite3.Connection, payload: dict[str, Any], *, task_path: str | Path) -> None:
    """Insert or update a Web UI task record."""

    task_id = str(payload.get("task_id", Path(task_path).stem))
    now = str(payload.get("updated_at") or _now())
    command = payload.get("command", [])
    command_json = json.dumps(command if isinstance(command, list) else [], ensure_ascii=False)
    payload_json = json.dumps(payload, ensure_ascii=False, default=str)
    with conn:
        conn.execute(
            """
            INSERT INTO task_records(
              task_id, title, category, status, command_json, workdir, path,
              log_path, returncode, runner_pid, command_pid, started_at,
              finished_at, created_at, updated_at, payload_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(task_id) DO UPDATE SET
              title = excluded.title,
              category = excluded.category,
              status = excluded.status,
              command_json = excluded.command_json,
              workdir = excluded.workdir,
              path = excluded.path,
              log_path = excluded.log_path,
              returncode = excluded.returncode,
              runner_pid = excluded.runner_pid,
              command_pid = excluded.command_pid,
              started_at = excluded.started_at,
              finished_at = excluded.finished_at,
              updated_at = excluded.updated_at,
              payload_json = excluded.payload_json
            """,
            (
                task_id,
                str(payload.get("title", "")),
                str(payload.get("category", "")),
                str(payload.get("status", "")),
                command_json,
                str(payload.get("workdir", "")),
                str(task_path),
                str(payload.get("log_path", "")),
                payload.get("returncode") if isinstance(payload.get("returncode"), int) else None,
                payload.get("runner_pid") if isinstance(payload.get("runner_pid"), int) else None,
                payload.get("command_pid") if isinstance(payload.get("command_pid"), int) else None,
                str(payload.get("started_at", "")),
                str(payload.get("finished_at", "")),
                str(payload.get("created_at", now)),
                now,
                payload_json,
            ),
        )


def get_task_record(conn: sqlite3.Connection, task_path: str | Path) -> dict[str, Any]:
    task_id = Path(task_path).stem
    row = conn.execute(
        "SELECT payload_json FROM task_records WHERE task_id = ?",
        (task_id,),
    ).fetchone()
    if row is None:
        return {}
    try:
        payload = json.loads(str(row["payload_json"] or "{}"))
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def list_task_records(conn: sqlite3.Connection, *, limit: int = 100) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT payload_json
        FROM task_records
        ORDER BY created_at DESC, task_id DESC
        LIMIT ?
        """,
        (int(limit),),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        try:
            payload = json.loads(str(row["payload_json"] or "{}"))
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            out.append(payload)
    return out


def import_run_registry(conn: sqlite3.Connection, rows: list[dict[str, str]]) -> None:
    """Import run_registry.csv rows idempotently."""

    with conn:
        conn.executemany(
            """
            INSERT INTO run_registry(run_id, run_prefix, title, created_at, md_path, json_path, summary_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
              run_prefix = excluded.run_prefix,
              title = excluded.title,
              created_at = excluded.created_at,
              md_path = excluded.md_path,
              json_path = excluded.json_path,
              summary_json = excluded.summary_json
            """,
            [
                (
                    str(row.get("run_id", "")),
                    str(row.get("run_prefix", "")),
                    str(row.get("title", "")),
                    str(row.get("created_at", "")),
                    str(row.get("md_path", "")),
                    str(row.get("json_path", "")),
                    str(row.get("summary_json", "")),
                )
                for row in rows
                if row.get("run_id")
            ],
        )
        mark_state(conn, RUN_REGISTRY_STATE_KEY)


def load_run_registry(conn: sqlite3.Connection) -> list[dict[str, str]]:
    rows = conn.execute(
        """
        SELECT run_id, run_prefix, title, created_at, md_path, json_path, summary_json
        FROM run_registry
        ORDER BY created_at, run_id
        """
    ).fetchall()
    return [{key: str(row[key] or "") for key in row.keys()} for row in rows]


def checkpoint_truncate(path: str | Path) -> None:
    """Run a truncating WAL checkpoint for maintenance."""

    with connect(resolve_db_path(path)) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
