"""Utilities for the project Web UI."""

from __future__ import annotations

import csv
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from . import sqlite_store


DISPLAY_TZ = ZoneInfo("Asia/Shanghai")
logger = logging.getLogger(__name__)


# T7：默认对 SQLite 异常做"JSON 回退 + 日志告警"，便于灰度迁移；
# 当设置环境变量 STATE_STORE_STRICT=1 时，所有 SQLite 异常直接抛出，
# 强制运维定位问题，避免"看似正常但状态分散"。
_STRICT_FLAG_ENV = "STATE_STORE_STRICT"


def _state_store_strict() -> bool:
    """读取环境变量决定 SQLite 错误是否抛出。"""

    value = os.environ.get(_STRICT_FLAG_ENV, "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def _handle_state_store_error(operation: str, exc: BaseException) -> None:
    """统一处理 SQLite 异常：STRICT 模式抛出，否则记录告警继续走 JSON 兜底。

    取代了之前散布在 webui_data.py 里的 9 处 `except Exception: pass`，
    既保留灰度兼容，又让"静默状态分歧"变成可观测的告警。
    """

    if _state_store_strict():
        raise RuntimeError(
            f"state store strict mode: {operation} failed: {exc!r}"
        ) from exc
    logger.warning("state store fallback (%s): %s", operation, exc)


def verify_state_store_schema(path: str | Path) -> dict[str, Any]:
    """T7: 启动时调用，对状态库做 schema 自检（不会自动补表）。

    跟 `state_connection` 不同，这里**不**调用 `ensure_schema`，否则缺表会被
    悄悄重建，掩盖问题。函数直接打开 DB → verify_schema → 关闭。
    STRICT 模式下若缺表则抛错；普通模式下记录 warning 并返回结果。
    """

    db_path = sqlite_store.resolve_db_path(path)
    if not db_path.exists():
        # 首次运行：DB 尚未创建，不算异常，由首次写入路径自动建表。
        return {"ok": True, "missing": [], "tables": [], "fresh": True}
    try:
        conn = sqlite_store.connect(db_path)
        try:
            result = sqlite_store.verify_schema(conn)
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        _handle_state_store_error("verify_state_store_schema", exc)
        return {"ok": False, "missing": [], "tables": [], "error": repr(exc)}

    if not result["ok"]:
        msg = (
            f"state store schema missing tables: {result['missing']}; "
            f"present={result['tables']}"
        )
        if _state_store_strict():
            raise RuntimeError(msg)
        logger.warning(msg)
    return result


# T8：DTO 已迁移到 quant_mvp.webui.dto，本模块通过 re-export 保持旧的 import 路径可用。
from .webui import HistoryEntry, TaskEntry


COMPARE_METRIC_CANDIDATES = [
    "decision",
    "risk_state",
    "recommendation",
    "target_exposure",
    "allow_new_positions",
    "total_market_value",
    "total_pnl",
    "summary.stage",
    "summary.overall_score",
    "summary.single_annual_return",
    "summary.single_excess_return",
    "summary.single_sharpe",
    "summary.single_max_drawdown",
    "core_view.risk_state",
    "core_view.recommendation",
    "pipeline.decision",
    "pipeline.annual_return",
    "pipeline.max_drawdown",
    "pipeline.sharpe",
]


FOCUS_COMPARE_METRICS = [
    ("主流程决策", ["decision", "pipeline.decision"], "rank_decision"),
    ("风险状态", ["risk_state", "core_view.risk_state"], "rank_risk"),
    ("允许新开仓", ["allow_new_positions", "core_view.allow_new_positions"], "bool_true"),
    ("目标仓位", ["target_exposure", "core_view.target_exposure"], "higher"),
    ("年化收益", ["initial_eval.single.annual_return", "summary.single_annual_return", "pipeline.annual_return"], "higher"),
    ("夏普比率", ["initial_eval.single.sharpe", "summary.single_sharpe", "pipeline.sharpe"], "higher"),
    ("最大回撤", ["initial_eval.single.max_drawdown", "summary.single_max_drawdown", "pipeline.max_drawdown"], "higher"),
    ("超额收益", ["summary.single_excess_return"], "higher"),
    ("成熟度总分", ["summary.overall_score"], "higher"),
]


def load_json_safe(path: str | Path) -> dict[str, Any]:
    """Read a JSON file safely and return an empty dict on failure."""

    file_path = Path(path)
    if not file_path.exists():
        return {}
    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def load_text_safe(path: str | Path) -> str:
    """Read text content safely."""

    file_path = Path(path)
    if not file_path.exists():
        return ""
    try:
        return file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        # Some legacy logs can be encoded as GBK/ANSI on Windows.
        try:
            return file_path.read_text(encoding="gbk")
        except (OSError, UnicodeDecodeError):
            pass
        try:
            return file_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
    except OSError:
        return ""


def load_positions(path: str | Path) -> dict[str, Any]:
    """Load the real positions payload."""

    file_path = Path(path)
    try:
        with sqlite_store.state_connection(file_path) as conn:
            rows = sqlite_store.load_positions(conn)
        if rows is not None:
            return {"positions": rows}
    except Exception as exc:
        _handle_state_store_error("load_positions", exc)

    payload = load_json_safe(file_path)
    positions = payload.get("positions", [])
    normalized = positions if isinstance(positions, list) else []
    if normalized:
        try:
            with sqlite_store.state_connection(file_path) as conn:
                sqlite_store.save_positions(conn, normalized, source="legacy_json_import")
        except Exception as exc:
            _handle_state_store_error("import_legacy_positions", exc)
    return {"positions": normalized}


def save_positions(path: str | Path, positions: list[dict[str, Any]]) -> None:
    """Persist real positions in SQLite only."""

    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite_store.state_connection(file_path) as conn:
        sqlite_store.save_positions(conn, positions, source="webui")


def load_signal_overrides(path: str | Path) -> list[dict[str, Any]]:
    """Load manual signal overrides for Web UI editing."""

    file_path = Path(path)
    try:
        with sqlite_store.state_connection(file_path) as conn:
            if sqlite_store.has_state(conn, sqlite_store.SIGNAL_OVERRIDES_STATE_KEY):
                return sqlite_store.load_signal_overrides(conn)
            rows = sqlite_store.load_signal_overrides(conn)
        if rows:
            return rows
    except Exception as exc:
        _handle_state_store_error("load_signal_overrides", exc)

    payload = load_json_safe(file_path)
    rows = payload.get("overrides", [])
    if not isinstance(rows, list):
        return []
    normalized = [row for row in rows if isinstance(row, dict)]
    if normalized:
        try:
            with sqlite_store.state_connection(file_path) as conn:
                sqlite_store.save_signal_overrides(conn, normalized)
        except Exception as exc:
            _handle_state_store_error("import_legacy_signal_overrides", exc)
    return normalized


def save_signal_overrides(path: str | Path, overrides: list[dict[str, Any]]) -> None:
    """Persist manual signal overrides in SQLite only."""

    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite_store.state_connection(file_path) as conn:
        sqlite_store.save_signal_overrides(conn, overrides)


def load_trade_records(path: str | Path) -> list[dict[str, Any]]:
    """Load manual trade records."""

    file_path = Path(path)
    try:
        with sqlite_store.state_connection(file_path) as conn:
            if sqlite_store.has_state(conn, sqlite_store.TRADE_RECORDS_STATE_KEY):
                return sqlite_store.load_trade_records(conn)
            rows = sqlite_store.load_trade_records(conn)
        if rows:
            return rows
    except Exception as exc:
        _handle_state_store_error("load_trade_records", exc)

    payload = load_json_safe(file_path)
    rows = payload.get("records", [])
    if not isinstance(rows, list):
        return []
    normalized = [row for row in rows if isinstance(row, dict)]
    if normalized:
        try:
            with sqlite_store.state_connection(file_path) as conn:
                sqlite_store.save_trade_records(conn, normalized)
        except Exception as exc:
            _handle_state_store_error("import_legacy_trade_records", exc)
    return normalized


def save_trade_records(path: str | Path, records: list[dict[str, Any]]) -> None:
    """Persist manual trade records in SQLite only."""

    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite_store.state_connection(file_path) as conn:
        sqlite_store.save_trade_records(conn, records)


def load_run_registry(report_dir: str | Path) -> list[dict[str, str]]:
    """Load the common run registry CSV if present."""

    base = Path(report_dir)
    registry_path = base / "run_registry.csv"
    try:
        with sqlite_store.state_connection(base) as conn:
            rows = sqlite_store.load_run_registry(conn)
            if rows or sqlite_store.has_state(conn, sqlite_store.RUN_REGISTRY_STATE_KEY):
                return rows
    except Exception as exc:
        _handle_state_store_error("load_run_registry", exc)

    if registry_path.exists():
        with registry_path.open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh))
        try:
            with sqlite_store.state_connection(base) as conn:
                sqlite_store.import_run_registry(conn, rows)
        except Exception as exc:
            _handle_state_store_error("import_legacy_run_registry", exc)
        return rows
    return []


def load_csv_rows(path: str | Path) -> list[dict[str, str]]:
    """Load CSV rows safely."""

    file_path = Path(path)
    if not file_path.exists():
        return []
    with file_path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def build_latest_snapshot(report_dir: str | Path) -> dict[str, dict[str, Any]]:
    """Load the main latest outputs for dashboard display."""

    base = Path(report_dir)
    mapping = {
        "pipeline": base / "daily_pipeline_latest" / "pipeline_summary.json",
        "daily_guard": base / "daily_guard_latest.json",
        "stock_advice": base / "stock_advice_latest.json",
        "today_trade_brief": base / "today_trade_brief_latest.json",
        "intraday": base / "intraday_advice_latest.json",
        "maturity": base / "maturity_review_latest.json",
        "real_positions": base / "real_positions_track_latest.json",
        "combined": base / "combined_advice_latest.json",
    }
    return {name: load_json_safe(path) for name, path in mapping.items()}


def get_latest_snapshot_refresh_time(report_dir: str | Path) -> str:
    """Return the latest mtime among dashboard source files."""

    base = Path(report_dir)
    candidates = [
        base / "daily_pipeline_latest" / "pipeline_summary.json",
        base / "daily_guard_latest.json",
        base / "stock_advice_latest.json",
        base / "today_trade_brief_latest.json",
        base / "intraday_advice_latest.json",
        base / "maturity_review_latest.json",
        base / "real_positions_track_latest.json",
        base / "combined_advice_latest.json",
    ]
    mtimes = [path.stat().st_mtime for path in candidates if path.exists()]
    if not mtimes:
        return ""
    return datetime.fromtimestamp(max(mtimes), tz=DISPLAY_TZ).strftime("%Y-%m-%d %H:%M:%S")


def list_history_entries(report_dir: str | Path, limit: int = 200) -> list[HistoryEntry]:
    """Scan the reports directory and build a history list."""

    base = Path(report_dir)
    patterns = {
        "daily_pipeline": "daily_pipeline_*",
        "auto_tune": "auto_tune_run_*.json",
        "stock_advice": "stock_advice_*.json",
        "intraday": "intraday_advice_*.json",
        "maturity": "maturity_review_*.json",
        "real_positions": "real_positions_track_*.json",
        "combined": "combined_advice_*.json",
    }

    entries: list[HistoryEntry] = []
    for category, pattern in patterns.items():
        for path in base.glob(pattern):
            if "latest" in path.name:
                continue
            stat = path.stat()
            entries.append(
                HistoryEntry(
                    category=category,
                    path=str(path),
                    name=path.name,
                    modified_at=stat.st_mtime,
                    size_bytes=stat.st_size,
                )
            )
    entries.sort(key=lambda item: (item.modified_at, item.name), reverse=True)
    return entries[:limit]


def delete_history_path(path: str | Path) -> bool:
    """Delete a single history file or a pipeline directory."""

    target = Path(path)
    if not target.exists():
        return False
    if target.is_dir():
        children = sorted(target.rglob("*"), key=lambda child: len(child.parts), reverse=True)
        for child in children:
            if child.is_file():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
        target.rmdir()
        return True
    target.unlink()
    return True


def prune_history(report_dir: str | Path, category: str, keep: int) -> list[str]:
    """Keep only the latest N records in a category."""

    kept = max(0, int(keep))
    entries = [entry for entry in list_history_entries(report_dir, limit=1000) if entry.category == category]
    deleted: list[str] = []
    for entry in entries[kept:]:
        if delete_history_path(entry.path):
            deleted.append(entry.path)
    return deleted


def get_nested_value(payload: dict[str, Any], dotted_key: str) -> Any:
    """Get a nested value from a dict using dotted path syntax."""

    current: Any = payload
    for part in dotted_key.split('.'):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def _get_first_nested_value(payload: dict[str, Any], keys: list[str]) -> Any:
    """返回第一个存在的字段值。"""

    for key in keys:
        value = get_nested_value(payload, key)
        if value is not None:
            return value
    return None


def _to_float(value: Any) -> float | None:
    """尽量转成数字，失败则返回 None。"""

    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip().replace("%", "")
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None
    return None


def _rank_decision(value: Any) -> float | None:
    """将 PASS/FAIL 决策映射为可比较分值。"""

    if not isinstance(value, str):
        return None
    mapping = {"FAIL": 0.0, "WARN": 1.0, "PASS": 2.0}
    return mapping.get(value.upper())


def _rank_risk(value: Any) -> float | None:
    """将风险状态映射为可比较分值。"""

    if not isinstance(value, str):
        return None
    mapping = {"STOP": 0.0, "WARN": 1.0, "CAUTION": 1.0, "NORMAL": 2.0}
    return mapping.get(value.upper())


def build_focus_compare_table(path_a: str | Path, path_b: str | Path) -> list[dict[str, Any]]:
    """构建更有业务意义的核心指标对比。"""

    payload_a = load_json_safe(path_a)
    payload_b = load_json_safe(path_b)
    rows: list[dict[str, Any]] = []
    for label, keys, mode in FOCUS_COMPARE_METRICS:
        left = _get_first_nested_value(payload_a, keys)
        right = _get_first_nested_value(payload_b, keys)
        if left is None and right is None:
            continue

        better = "持平"
        delta: float | None = None
        if mode == "bool_true":
            left_score = 1.0 if bool(left) else 0.0
            right_score = 1.0 if bool(right) else 0.0
        elif mode == "rank_decision":
            left_score = _rank_decision(left)
            right_score = _rank_decision(right)
        elif mode == "rank_risk":
            left_score = _rank_risk(left)
            right_score = _rank_risk(right)
        else:
            left_score = _to_float(left)
            right_score = _to_float(right)

        if left_score is not None and right_score is not None:
            delta = right_score - left_score
            if delta > 0:
                better = "右侧更优"
            elif delta < 0:
                better = "左侧更优"

        rows.append(
            {
                "指标": label,
                "左侧": left,
                "右侧": right,
                "变化(右-左)": delta,
                "判读": better,
            }
        )
    return rows


def build_compare_table(path_a: str | Path, path_b: str | Path) -> list[dict[str, Any]]:
    """Build a simple side-by-side comparison table for two JSON files."""

    payload_a = load_json_safe(path_a)
    payload_b = load_json_safe(path_b)
    rows: list[dict[str, Any]] = []
    for metric in COMPARE_METRIC_CANDIDATES:
        value_a = get_nested_value(payload_a, metric)
        value_b = get_nested_value(payload_b, metric)
        if value_a is None and value_b is None:
            continue
        rows.append(
            {
                "metric": metric,
                "left": value_a,
                "right": value_b,
                "same": value_a == value_b,
            }
        )
    return rows


def load_chart_bundle(report_dir: str | Path) -> dict[str, list[dict[str, str]]]:
    """Load the main history CSV files used for trend charts."""

    base = Path(report_dir)
    return {
        "maturity": load_csv_rows(base / "maturity_review_history.csv"),
        "auto_tune": load_csv_rows(base / "auto_tune_eval_history.csv"),
        "factor_ab": load_csv_rows(base / "factor_ab_history.csv"),
    }


def load_pipeline_history(report_dir: str | Path, limit: int = 100) -> list[dict[str, Any]]:
    """Load archived daily pipeline summaries as a chart-ready list."""

    base = Path(report_dir)
    rows: list[dict[str, Any]] = []
    for path in sorted(base.glob("daily_pipeline_*/pipeline_summary.json")):
        if "latest" in str(path.parent.name):
            continue
        payload = load_json_safe(path)
        single = ((payload.get("initial_eval") or {}).get("single") or {})
        rows.append(
            {
                "run_id": payload.get("run_id", path.parent.name),
                "decision": payload.get("decision"),
                "annual_return": single.get("annual_return"),
                "max_drawdown": single.get("max_drawdown"),
                "sharpe": single.get("sharpe"),
                "path": str(path),
            }
        )
    rows.sort(key=lambda row: str(row.get("run_id", "")))
    return rows[-limit:]


def load_run_templates(path: str | Path) -> list[dict[str, Any]]:
    """读取运行模板列表。"""

    payload = load_json_safe(path)
    rows = payload.get("templates", [])
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]


def save_run_templates(path: str | Path, templates: list[dict[str, Any]]) -> None:
    """保存运行模板列表。"""

    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(
        [row for row in templates if isinstance(row, dict)],
        key=lambda row: str(row.get("name", "")),
    )
    file_path.write_text(
        json.dumps({"templates": ordered}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def upsert_run_template(path: str | Path, template: dict[str, Any]) -> None:
    """按名称新增或覆盖运行模板。"""

    name = str(template.get("name", "")).strip()
    if not name:
        return
    rows = load_run_templates(path)
    now = datetime.now().isoformat(timespec="seconds")
    normalized = dict(template)
    normalized["name"] = name
    normalized["updated_at"] = now
    for idx, row in enumerate(rows):
        if str(row.get("name", "")).strip() == name:
            normalized["created_at"] = str(row.get("created_at", now))
            rows[idx] = normalized
            save_run_templates(path, rows)
            return
    normalized["created_at"] = now
    rows.append(normalized)
    save_run_templates(path, rows)


def delete_run_template(path: str | Path, name: str) -> bool:
    """按名称删除运行模板。"""

    target = str(name).strip()
    if not target:
        return False
    rows = load_run_templates(path)
    filtered = [row for row in rows if str(row.get("name", "")).strip() != target]
    if len(filtered) == len(rows):
        return False
    save_run_templates(path, filtered)
    return True


def _task_entry_from_payload(payload: dict[str, Any], fallback_path: str | Path) -> TaskEntry:
    file_path = Path(fallback_path)
    return TaskEntry(
        task_id=str(payload.get("task_id", file_path.stem)),
        title=str(payload.get("title", file_path.stem)),
        category=str(payload.get("category", "")),
        status=str(payload.get("status", "")),
        created_at=str(payload.get("created_at", "")),
        updated_at=str(payload.get("updated_at", "")),
        path=str(file_path),
        log_path=str(payload.get("log_path", "")),
        returncode=payload.get("returncode") if isinstance(payload.get("returncode"), int) else None,
        runner_pid=payload.get("runner_pid") if isinstance(payload.get("runner_pid"), int) else None,
        command_pid=payload.get("command_pid") if isinstance(payload.get("command_pid"), int) else None,
        started_at=str(payload.get("started_at", "")),
        finished_at=str(payload.get("finished_at", "")),
    )


def create_task_record(
    tasks_dir: str | Path,
    *,
    title: str,
    category: str,
    command: list[str],
    workdir: str | Path,
) -> dict[str, Any]:
    """创建后台任务记录文件。"""

    base = Path(tasks_dir)
    base.mkdir(parents=True, exist_ok=True)
    task_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:8]
    created_at = datetime.now().isoformat(timespec="seconds")
    log_path = base / f"{task_id}.log"
    task_path = base / f"{task_id}.json"
    payload = {
        "task_id": task_id,
        "title": title,
        "category": category,
        "status": "pending",
        "created_at": created_at,
        "updated_at": created_at,
        "command": command,
        "workdir": str(workdir),
        "log_path": str(log_path),
        "returncode": None,
        "runner_pid": None,
        "command_pid": None,
        "started_at": "",
        "finished_at": "",
    }
    with sqlite_store.task_connection(task_path) as conn:
        sqlite_store.upsert_task_record(conn, payload, task_path=task_path)
    return payload


def update_task_record(task_path: str | Path, **changes: Any) -> dict[str, Any]:
    """更新后台任务记录。"""

    file_path = Path(task_path)
    try:
        with sqlite_store.task_connection(file_path) as conn:
            payload = sqlite_store.get_task_record(conn, file_path)
    except Exception:
        payload = {}
    if not payload:
        payload = load_json_safe(file_path)
    if not payload:
        return {}
    payload.update(changes)
    payload["updated_at"] = datetime.now().isoformat(timespec="seconds")
    with sqlite_store.task_connection(file_path) as conn:
        sqlite_store.upsert_task_record(conn, payload, task_path=file_path)
    return payload


def _pid_is_running(pid: int | None) -> bool:
    """检查 PID 是否仍然存活。"""

    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def reconcile_task_record(task_path: str | Path) -> dict[str, Any]:
    """在读取任务前校正明显过期的 running 状态。"""

    file_path = Path(task_path)
    try:
        with sqlite_store.task_connection(file_path) as conn:
            payload = sqlite_store.get_task_record(conn, file_path)
    except Exception:
        payload = {}
    if not payload:
        payload = load_json_safe(file_path)
        if payload:
            with sqlite_store.task_connection(file_path) as conn:
                sqlite_store.upsert_task_record(conn, payload, task_path=file_path)
    if not payload:
        return {}
    status = str(payload.get("status", "")).strip().lower()
    if status != "running":
        return payload

    runner_pid = payload.get("runner_pid")
    command_pid = payload.get("command_pid")
    runner_alive = _pid_is_running(runner_pid if isinstance(runner_pid, int) else None)
    command_alive = _pid_is_running(command_pid if isinstance(command_pid, int) else None)
    if runner_alive or command_alive:
        return payload

    # 任务记录显示 running，但执行器与子进程都不在了，视为异常中止。
    payload = update_task_record(
        task_path,
        status="failed",
        finished_at=datetime.now().isoformat(timespec="seconds"),
        note="任务进程已结束，但未正常回写状态；已自动标记为 failed。",
    )
    return payload


def list_task_records(tasks_dir: str | Path, limit: int = 100) -> list[TaskEntry]:
    """列出最近的后台任务。"""

    base = Path(tasks_dir)
    db_path = sqlite_store.resolve_task_db_path(base)
    if not base.exists() and not db_path.exists():
        return []

    try:
        with sqlite_store.task_connection(base) as conn:
            payloads = sqlite_store.list_task_records(conn, limit=limit)
        if payloads:
            rows = [
                _task_entry_from_payload(
                    payload,
                    payload.get("path", base / f"{payload.get('task_id', '')}.json"),
                )
                for payload in payloads
            ]
            rows.sort(key=lambda row: (row.created_at, row.task_id), reverse=True)
            return rows[:limit]
    except Exception as exc:
        _handle_state_store_error("list_task_records", exc)

    rows: list[TaskEntry] = []
    if base.exists():
        for path in base.glob("*.json"):
            payload = reconcile_task_record(path)
            if not payload:
                continue
            rows.append(_task_entry_from_payload(payload, path))
    rows.sort(key=lambda row: (row.created_at, row.task_id), reverse=True)
    return rows[:limit]


def list_pipeline_batches(report_dir: str | Path, limit: int = 100) -> list[dict[str, Any]]:
    """列出可用于复盘的主流程运行批次。"""

    base = Path(report_dir)
    rows: list[dict[str, Any]] = []
    for directory in sorted(base.glob("daily_pipeline_*")):
        if not directory.is_dir() or "latest" in directory.name:
            continue
        summary_path = directory / "pipeline_summary.json"
        payload = load_json_safe(summary_path)
        run_id = str(payload.get("run_id", directory.name.replace("daily_pipeline_", "")))
        decision = str(payload.get("decision", ""))
        guard_path = base / f"daily_guard_{run_id}.json"
        stock_path = base / f"stock_advice_{run_id}.json"
        intraday_path = base / f"intraday_advice_{run_id}.json"
        maturity_path = base / f"maturity_review_{run_id}.json"
        real_positions_path = base / f"real_positions_track_{run_id}.json"
        rows.append(
            {
                "run_id": run_id,
                "decision": decision,
                "pipeline_path": str(summary_path),
                "daily_guard_path": str(guard_path) if guard_path.exists() else "",
                "stock_advice_path": str(stock_path) if stock_path.exists() else "",
                "intraday_path": str(intraday_path) if intraday_path.exists() else "",
                "maturity_path": str(maturity_path) if maturity_path.exists() else "",
                "real_positions_path": str(real_positions_path) if real_positions_path.exists() else "",
                "batch_dir": str(directory),
            }
        )
    rows.sort(key=lambda row: str(row.get("run_id", "")), reverse=True)
    return rows[:limit]


def _extract_numeric_series(rows: list[dict[str, Any]], key: str) -> list[float]:
    """Extract numeric values from rows by key."""

    values: list[float] = []
    for row in rows:
        value = _to_float(row.get(key))
        if value is None:
            continue
        values.append(value)
    return values


def _describe_trend(values: list[float]) -> tuple[str, float]:
    """Return trend direction and delta."""

    if len(values) < 2:
        return ("flat", 0.0)
    delta = values[-1] - values[0]
    if delta > 0:
        return ("up", delta)
    if delta < 0:
        return ("down", delta)
    return ("flat", delta)


def build_trend_insights(
    bundle: dict[str, list[dict[str, str]]],
    pipeline_rows: list[dict[str, Any]],
) -> list[str]:
    """Build concise chart interpretations for the UI."""

    insights: list[str] = []

    annual = _extract_numeric_series(pipeline_rows, "annual_return")
    sharpe = _extract_numeric_series(pipeline_rows, "sharpe")
    drawdown = _extract_numeric_series(pipeline_rows, "max_drawdown")
    if annual:
        direction, delta = _describe_trend(annual[-6:])
        if direction == "up":
            insights.append(
                f"\u4e3b\u6d41\u7a0b\u5e74\u5316\u6536\u76ca\u8fd1\u671f\u4e0a\u884c\uff0c\u6700\u65b0\u503c {annual[-1]:.2%}\uff0c\u8f83\u7a97\u53e3\u8d77\u70b9\u63d0\u5347 {delta:.2%}\u3002"
            )
        elif direction == "down":
            insights.append(
                f"\u4e3b\u6d41\u7a0b\u5e74\u5316\u6536\u76ca\u8fd1\u671f\u8d70\u5f31\uff0c\u6700\u65b0\u503c {annual[-1]:.2%}\uff0c\u8f83\u7a97\u53e3\u8d77\u70b9\u56de\u843d {abs(delta):.2%}\u3002"
            )
        else:
            insights.append(
                f"\u4e3b\u6d41\u7a0b\u5e74\u5316\u6536\u76ca\u8fd1\u671f\u57fa\u672c\u6301\u5e73\uff0c\u6700\u65b0\u503c {annual[-1]:.2%}\u3002"
            )
    if sharpe:
        direction, _ = _describe_trend(sharpe[-6:])
        word = "\u6539\u5584" if direction == "up" else ("\u8d70\u5f31" if direction == "down" else "\u6301\u5e73")
        insights.append(f"\u590f\u666e\u6bd4\u7387\u8fd1\u671f{word}\uff0c\u6700\u65b0\u503c {sharpe[-1]:.2f}\u3002")
    if drawdown:
        latest_dd = drawdown[-1]
        insights.append(f"\u6700\u5927\u56de\u64a4\u6700\u65b0\u503c {latest_dd:.2%}\uff0c\u4ecd\u9700\u6301\u7eed\u5173\u6ce8\u56de\u64a4\u98ce\u9669\u3002")

    maturity_rows = bundle.get("maturity", [])
    maturity_score = _extract_numeric_series(maturity_rows, "overall_score")
    if maturity_score:
        direction, delta = _describe_trend(maturity_score[-8:])
        if direction == "up":
            insights.append(
                f"\u6210\u719f\u5ea6\u603b\u5206\u4e0a\u5347\u81f3 {maturity_score[-1]:.1f}\uff0c\u8f83\u7a97\u53e3\u8d77\u70b9 +{delta:.1f}\u3002"
            )
        elif direction == "down":
            insights.append(
                f"\u6210\u719f\u5ea6\u603b\u5206\u56de\u843d\u81f3 {maturity_score[-1]:.1f}\uff0c\u8f83\u7a97\u53e3\u8d77\u70b9 -{abs(delta):.1f}\u3002"
            )
        else:
            insights.append(f"\u6210\u719f\u5ea6\u603b\u5206\u8fd1\u671f\u6301\u5e73\uff0c\u6700\u65b0\u503c {maturity_score[-1]:.1f}\u3002")

    auto_rows = bundle.get("auto_tune", [])
    final_score = _extract_numeric_series(auto_rows, "best_final_score")
    if final_score:
        direction, _ = _describe_trend(final_score[-8:])
        label = "\u5411\u4e0a" if direction == "up" else ("\u5411\u4e0b" if direction == "down" else "\u6a2a\u76d8")
        insights.append(
            f"\u81ea\u52a8\u8c03\u53c2\u6700\u7ec8\u5206\u6570\u8fd1\u671f{label}\uff0c\u6700\u65b0\u503c {final_score[-1]:.4f}\u3002"
        )

    factor_rows = bundle.get("factor_ab", [])
    delta_ret = _extract_numeric_series(factor_rows, "delta_annual_return")
    if delta_ret:
        positive = len([x for x in delta_ret[-12:] if x > 0])
        total = len(delta_ret[-12:])
        insights.append(
            f"\u56e0\u5b50 AB \u8fd1 {total} \u6b21\u4e2d\uff0c\u589e\u5f3a\u56e0\u5b50\u5e74\u5316\u76f8\u5bf9\u4f18\u52bf {positive} \u6b21\u3002"
        )

    if not insights:
        insights.append("\u6682\u65e0\u8db3\u591f\u7684\u5386\u53f2\u6570\u636e\u751f\u6210\u89e3\u8bfb\u3002")
    return insights
