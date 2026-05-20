"""A-share quant project Web UI."""

from __future__ import annotations

import os
import re
import subprocess
from html import escape
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

try:
    import pandas as pd
except ImportError:  # pragma: no cover
    pd = None

try:
    import streamlit as st
except ImportError as exc:  # pragma: no cover
    raise SystemExit("Missing dependency: streamlit. Run `pip install -e .[quant,ui]` first.") from exc

try:
    import altair as alt
except ImportError:  # pragma: no cover
    alt = None

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
# Allow importing scripts/run_cron_health_check.py as a module
_SCRIPTS_DIR = str(ROOT / "scripts")
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import quant_mvp.webui_data as _webui_data  # noqa: E402
from quant_mvp.webui_data import (  # noqa: E402
    build_compare_table,
    build_focus_compare_table,
    build_latest_snapshot,
    build_trend_insights,
    create_task_record,
    delete_history_path,
    delete_run_template,
    list_history_entries,
    list_pipeline_batches,
    list_task_records,
    load_chart_bundle,
    load_json_safe,
    load_pipeline_history,
    load_positions,
    load_trade_records,
    load_signal_overrides,
    load_run_templates,
    load_text_safe,
    save_positions,
    save_trade_records,
    save_signal_overrides,
    upsert_run_template,
)

reconcile_task_record = getattr(_webui_data, "reconcile_task_record", load_json_safe)

REPORT_DIR = ROOT / "reports" / "quant_mvp"
POSITIONS_FILE = REPORT_DIR / "real_positions.json"
TEMPLATES_FILE = REPORT_DIR / "webui_run_templates.json"
TASKS_DIR = REPORT_DIR / "webui_tasks"
SIGNAL_OVERRIDES_FILE = REPORT_DIR / "manual_signal_overrides.json"
TRADE_RECORDS_FILE = REPORT_DIR / "trade_records.json"
DISPLAY_TZ = ZoneInfo("Asia/Shanghai")

DATA_SOURCE_PATHS = {
    "pipeline": REPORT_DIR / "daily_pipeline_latest" / "pipeline_summary.json",
    "daily_guard": REPORT_DIR / "daily_guard_latest.json",
    "stock_advice": REPORT_DIR / "stock_advice_latest.json",
    "today_trade_brief": REPORT_DIR / "today_trade_brief_latest.json",
    "today_trade_brief_md": REPORT_DIR / "today_trade_brief_latest.md",
    "intraday": REPORT_DIR / "intraday_advice_latest.json",
    "maturity": REPORT_DIR / "maturity_review_latest.json",
    "real_positions": REPORT_DIR / "real_positions_track_latest.json",
    "positions_config": POSITIONS_FILE,
    "signal_overrides": SIGNAL_OVERRIDES_FILE,
    "trade_records": TRADE_RECORDS_FILE,
}

OVERVIEW_SOURCE_KEYS = (
    "pipeline",
    "daily_guard",
    "stock_advice",
    "today_trade_brief",
    "intraday",
    "maturity",
    "real_positions",
    "signal_overrides",
)
ACTION_SOURCE_KEYS = (
    "daily_guard",
    "stock_advice",
    "today_trade_brief",
    "today_trade_brief_md",
    "intraday",
    "real_positions",
    "signal_overrides",
)
TRADER_SOURCE_KEYS = (
    "stock_advice",
    "today_trade_brief",
    "intraday",
    "signal_overrides",
)
POSITIONS_SOURCE_KEYS = (
    "positions_config",
    "real_positions",
    "stock_advice",
    "today_trade_brief",
    "intraday",
    "signal_overrides",
    "trade_records",
)


def _load_default_token() -> str:
    token = os.environ.get("TUSHARE_TOKEN", "").strip()
    if token:
        return token
    secret_path = ROOT / ".secrets" / "tushare_token.txt"
    if secret_path.exists():
        text = secret_path.read_text(encoding="utf-8").strip()
        if text:
            return text.splitlines()[0].strip()
    return ""


DEFAULT_TOKEN = _load_default_token()

TASK_STOCK = "选股建议"
TASK_INTRADAY = "分钟分析"
TASK_POSITIONS = "真实持仓"
TASK_MATURITY = "成熟度评估"

TAB_TODAY = "今日操盘"
TAB_POSITIONS = "持仓跟踪"
TAB_REBALANCE = "调仓计划"
TAB_AI = "AI分析"
TAB_OPS = "运维"


def zh(text: str) -> str:
    if "\\u" in text or "\\x" in text:
        return text.encode("utf-8").decode("unicode_escape")
    return text


def _run_command(cmd: list[str]) -> tuple[int, str]:
    proc = subprocess.run(
        cmd,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    output = proc.stdout
    if proc.stderr:
        output += "\n[stderr]\n" + proc.stderr
    return proc.returncode, output


def _ensure_ui_state() -> None:
    defaults: dict[str, Any] = {
        "ui_token": DEFAULT_TOKEN,
        "ui_start": date(2026, 1, 1),
        "ui_end": date.today(),
        "ui_objective": "return_first",
        "ui_run_daily_guard": True,
        "ui_run_intraday": True,
        "ui_run_real_positions": True,
        "ui_bootstrap_ashare": False,
        "ui_template_name": "",
        "ui_last_task_path": "",
        "ui_compare_left": "",
        "ui_compare_right": "",
        "ui_confirm_pipeline_rerun": False,
        "ui_active_page": "dashboard",
        "ui_pending_page": "",
        "ui_home_resolved_alerts": [],
    }
    for key, value in defaults.items():
        st.session_state.setdefault(key, value)


def _source_paths(keys: tuple[str, ...]) -> list[Path]:
    return [DATA_SOURCE_PATHS[key] for key in keys if key in DATA_SOURCE_PATHS]


def _format_data_refresh_time(paths: list[Path]) -> str:
    mtimes = [path.stat().st_mtime for path in paths if path.exists()]
    if not mtimes:
        return "-"
    return datetime.fromtimestamp(max(mtimes), tz=DISPLAY_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _dataframe_viewport_height(row_count: int, *, min_h: int = 120, header_px: int = 44, row_px: int = 36, max_h: int = 360) -> int:
    """表格可视高度随行数增减，减轻空少行时整块留白。"""
    if row_count <= 0:
        return min_h
    return int(min(max_h, max(min_h, header_px + row_count * row_px)))


def _caption_refresh_time(source_keys: tuple[str, ...]) -> None:
    st.caption("本页引用数据更新：" + _format_data_refresh_time(_source_paths(source_keys)))


def _file_mtime_label(path: Path) -> str:
    if not path.exists():
        return "-"
    return datetime.fromtimestamp(path.stat().st_mtime, tz=DISPLAY_TZ).strftime("%Y-%m-%d %H:%M:%S")


def _file_mtime_label_kpi(path: Path) -> str:
    """KPI 窄格单行时间，避免出现两行导致左右 bordered 大卡底边不齐。"""
    if not path.exists():
        return "-"
    return datetime.fromtimestamp(path.stat().st_mtime, tz=DISPLAY_TZ).strftime("%m-%d %H:%M")


def _ai_report_excerpt(limit: int = 4) -> list[str]:
    report_file = REPORT_DIR / "copilot_analysis_latest.md"
    if not report_file.exists():
        return []
    lines = load_text_safe(report_file).splitlines()
    capture = False
    excerpt: list[str] = []
    for line in lines:
        text = line.strip()
        if text.startswith("## 总判断"):
            capture = True
            continue
        if capture and text.startswith("## "):
            break
        if capture and text:
            excerpt.append(text)
    if excerpt:
        return excerpt[:limit]
    for line in lines:
        text = line.strip()
        if text and not text.startswith("#"):
            excerpt.append(text)
        if len(excerpt) >= limit:
            break
    return excerpt


_CANDIDATE_BUY_INTENT_ACTIONS = {
    "buy",
    "strong_buy",
    "staged_buy",
    "pilot_buy",
    "small_probe",
    "normal_execute",
    "low_absorb_only",
}
_CANDIDATE_EXECUTABLE_ACTIONS = {
    "buy",
    "strong_buy",
    "staged_buy",
    "pilot_buy",
    "normal_execute",
    "small_probe",
    "low_absorb_only",
}
_CANDIDATE_INTRADAY_BLOCK_ACTIONS = {
    "no_new_positions",
    "risk_reduce_only",
    "wait_for_pipeline",
    "manage_existing",
}
_CANDIDATE_INTRADAY_TIMING_ACTIONS = {
    "normal_execute",
    "small_probe",
    "low_absorb_only",
    "wait_for_better_entry",
    "avoid_chasing",
}


def _resolve_candidate_effective_action(
    *,
    base_action: str,
    previous_action: str,
    global_intraday_action: str,
    symbol_intraday_action: str,
) -> str:
    base = str(base_action or "").strip().lower()
    previous = str(previous_action or "").strip().lower()
    global_action = str(global_intraday_action or "").strip().lower()
    symbol_action = str(symbol_intraday_action or "").strip().lower()

    if global_action in _CANDIDATE_INTRADAY_BLOCK_ACTIONS:
        return global_action
    if base in _CANDIDATE_BUY_INTENT_ACTIONS:
        if global_action in {"wait_for_better_entry", "avoid_chasing"}:
            return global_action
        if symbol_action in _CANDIDATE_INTRADAY_TIMING_ACTIONS:
            return symbol_action
    return previous or base


def _candidate_effective_action_text(effective_action: str, fallback: object) -> str:
    action = str(effective_action or "").strip().lower()
    mapping = {
        "normal_execute": "分钟级确认，可按计划分批执行",
        "small_probe": "分钟级允许小仓试探，确认后再补仓",
        "low_absorb_only": "仅低吸，不追高",
        "wait_for_better_entry": "分钟级未确认，继续观察等待更好入场",
        "avoid_chasing": "分钟级偏弱，避免追高或延后执行",
        "no_new_positions": "全局限制新开仓，仅观察",
        "risk_reduce_only": "全局风险收缩，仅减仓或管理已有持仓",
        "wait_for_pipeline": "等待主流程确认后再执行",
        "manage_existing": "仅管理已有持仓",
    }
    return mapping.get(action, str(fallback or ""))


def _classify_candidate_layers(snapshot: dict[str, dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    brief = snapshot.get("today_trade_brief", {}) or {}
    intraday = snapshot.get("intraday", {}) or {}
    stock = snapshot.get("stock_advice", {}) or {}
    plan_rows = brief.get("final_execution_plan", []) if isinstance(brief, dict) else []
    stock_plan_rows = stock.get("final_execution_plan", []) if isinstance(stock, dict) else []
    stock_plan_map: dict[str, dict[str, Any]] = {
        str(row.get("symbol", "")).strip().upper(): row
        for row in stock_plan_rows
        if isinstance(row, dict) and str(row.get("symbol", "")).strip()
    }
    signal_rows_raw = intraday.get("all_signals", []) if isinstance(intraday, dict) else []
    if not isinstance(signal_rows_raw, list) or not signal_rows_raw:
        signal_rows_raw = intraday.get("top_signals", []) if isinstance(intraday, dict) else []
    signal_rows = signal_rows_raw if isinstance(signal_rows_raw, list) else []
    signal_map: dict[str, dict[str, Any]] = {
        str(row.get("symbol", "")).strip().upper(): row
        for row in signal_rows
        if isinstance(row, dict) and str(row.get("symbol", "")).strip()
    }
    intraday_decision = (
        intraday.get("intraday_decision")
        if isinstance(intraday.get("intraday_decision"), dict)
        else {}
    )
    global_intraday_action = str(intraday_decision.get("action", ""))

    actionable: list[dict[str, Any]] = []
    monitor: list[dict[str, Any]] = []
    avoid: list[dict[str, Any]] = []

    for plan_order, plan in enumerate(plan_rows if isinstance(plan_rows, list) else [], start=1):
        if not isinstance(plan, dict):
            continue
        symbol = str(plan.get("symbol", "")).strip().upper()
        if not symbol:
            continue
        stock_plan = stock_plan_map.get(symbol, {})
        signal = signal_map.get(symbol, {})
        base_action = str(
            plan.get("base_action")
            or stock_plan.get("action")
            or plan.get("action")
            or stock_plan.get("final_action")
            or plan.get("final_action", "")
        )
        previous_action = str(
            plan.get("effective_action")
            or plan.get("action")
            or stock_plan.get("final_action")
            or base_action
        )
        effective_action = _resolve_candidate_effective_action(
            base_action=base_action,
            previous_action=previous_action,
            global_intraday_action=global_intraday_action,
            symbol_intraday_action=str(signal.get("execution_action", "")),
        )
        fallback_text = plan.get("action_text", stock_plan.get("final_action_text", ""))
        row = {
            "rank": plan_order,
            "plan_order": plan_order,
            "symbol": symbol,
            "action": base_action
            or str(plan.get("action", signal.get("execution_action", "-")) or "-"),
            "effective_action": (
                effective_action
                or str(plan.get("effective_action", signal.get("execution_action", "-")) or "-")
            ),
            "signal": str(signal.get("signal", "-") or "-"),
            "score": signal.get("score", None),
            "momentum": signal.get("momentum", None),
            "breakout": signal.get("breakout", None),
            "entry_zone": plan.get("entry_zone", {}) if isinstance(plan.get("entry_zone"), dict) else {},
            "action_text": _candidate_effective_action_text(effective_action, fallback_text or "-"),
            "stop_loss": plan.get("stop_loss", ""),
            "take_profit_1": plan.get("take_profit_1", ""),
            "take_profit_2": plan.get("take_profit_2", ""),
        }
        action = str(row["effective_action"]).strip().lower()
        if action in _CANDIDATE_EXECUTABLE_ACTIONS:
            actionable.append(row)
        elif action == "avoid_chasing":
            avoid.append(row)
        else:
            monitor.append(row)

    def _sort_layer(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        ordered = sorted(
            rows,
            key=lambda item: (
                _score_chartable(item.get("score")) is None,
                -(_score_chartable(item.get("score")) or 0.0),
                int(item.get("plan_order", 9999) or 9999),
                str(item.get("symbol", "")),
            ),
        )
        for rank, item in enumerate(ordered, start=1):
            item["rank"] = rank
        return ordered

    actionable = _sort_layer(actionable)
    monitor = _sort_layer(monitor)
    avoid = _sort_layer(avoid)
    return {"actionable": actionable, "monitor": monitor, "avoid": avoid}


def _candidate_layers_as_execution_plan(layers: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    return [
        *layers.get("actionable", []),
        *layers.get("monitor", []),
        *layers.get("avoid", []),
    ]


def _fmt_entry_zone_display(value: Any) -> str:
    if isinstance(value, dict) and value:
        lo = value.get("low", "-")
        hi = value.get("high", "-")
        style = value.get("style", "")
        base = f"{lo}～{hi}"
        return f"{base} ({style})" if style else base
    if value in (None, "", {}):
        return ""
    return str(value)


def _fmt_price_pair(value_1: Any, value_2: Any) -> str:
    values: list[str] = []
    for item in (value_1, value_2):
        if item is None:
            continue
        text = str(item).strip()
        if text and text not in {"-", "None"}:
            values.append(text)
    if not values:
        return ""
    return " / ".join(values)


def _candidate_layer_rows_zh(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """候选分层表格展示用中文列标题。"""
    out: list[dict[str, Any]] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        out.append(
            {
                "排名": r.get("rank", ""),
                "标的": r.get("symbol", ""),
                "动作": r.get("action", ""),
                "执行状态": r.get("effective_action", ""),
                "门控原因": r.get("action_text", ""),
                "分钟信号": r.get("signal", ""),
                "分钟得分": r.get("score", ""),
                "动量": r.get("momentum", ""),
                "突破": r.get("breakout", ""),
                "入场区间": _fmt_entry_zone_display(r.get("entry_zone")),
                "止损": r.get("stop_loss", ""),
                "买入点位": _fmt_entry_zone_display(r.get("entry_zone")),
                "卖出点位": _fmt_price_pair(r.get("take_profit_1", ""), r.get("take_profit_2", "")),
                "止盈1": r.get("take_profit_1", ""),
                "止盈2": r.get("take_profit_2", ""),
            }
        )
    return out


def _select_columns(rows: list[dict[str, Any]], columns: list[str]) -> list[dict[str, Any]]:
    return [{column: row.get(column, "") for column in columns} for row in rows]


def _fmt_score_display(value: Any) -> str:
    score = _score_chartable(value)
    if score is None:
        return ""
    return f"{score:.2f}"


def _candidate_home_rows_zh(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        buy = _fmt_entry_zone_display(r.get("entry_zone"))
        stop = str(r.get("stop_loss", "") or "").strip()
        sell = _fmt_price_pair(r.get("take_profit_1", ""), r.get("take_profit_2", ""))
        points = " | ".join(part for part in (f"买 {buy}" if buy else "", f"止 {stop}" if stop else "", f"卖 {sell}" if sell else "") if part)
        status = str(r.get("effective_action", r.get("action", "")) or "")
        score = _fmt_score_display(r.get("score"))
        out.append(
            {
                "排名": r.get("rank", ""),
                "标的": r.get("symbol", ""),
                "状态/分": f"{status} / {score}" if score else status,
                "点位": points,
            }
        )
    return out


_CANDIDATE_COMPACT_COLUMNS = ["排名", "标的", "执行状态", "分钟得分", "买入点位", "止损", "卖出点位"]
_CANDIDATE_DETAIL_COLUMNS = ["排名", "标的", "门控原因", "分钟信号", "动量", "突破", "动作", "入场区间", "止盈1", "止盈2"]
_MINUTE_COMPACT_COLUMNS = ["标的", "信号", "分钟得分"]
_MINUTE_DETAIL_COLUMNS = ["标的", "信号", "分钟得分", "动量", "突破", "量能Z"]
_EXECUTION_COMPACT_COLUMNS = ["顺序", "标的", "动作", "买入点1", "买入点2", "止损", "卖出点1", "置信度"]


def _score_chartable(value: Any) -> float | None:
    """将得分类字段转成可画图数值；非数值则无图。"""
    if value is None or value is False:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        t = value.strip().lower()
        if not t or t in {"-", "n/a", "na", "none", "nan", "--"}:
            return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        x = float(str(value).strip().replace(",", ""))
    except (TypeError, ValueError):
        return None
    if x != x:  # NaN
        return None
    return x


def _df_symbol_scores_bars_zh(rows_zh: list[dict[str, Any]], *, limit: int = 18) -> Any | None:
    """单列「分钟得分」，标的为索引；得分倒序（高→低），无有效得分时返回 None。"""
    if pd is None or not rows_zh:
        return None
    pts: list[tuple[str, float]] = []
    for r in rows_zh:
        sym = str(r.get("标的", "") or "").strip()
        sv = _score_chartable(r.get("分钟得分", r.get("得分")))
        if sym and sv is not None:
            pts.append((sym, sv))
    if not pts:
        return None
    frame = pd.DataFrame(pts, columns=("标的", "得分"))
    frame = frame.groupby("标的", as_index=False)["得分"].max()
    frame = frame.sort_values("得分", ascending=False).reset_index(drop=True).head(limit)
    return frame.set_index("标的")


def _df_intraday_scores_bars(signal_rows: list[dict[str, Any]], *, limit: int = 12) -> Any | None:
    """分钟前排信号：标的 × 得分，得分倒序（高→低）。"""
    if pd is None:
        return None
    pts: list[tuple[str, float]] = []
    for row in signal_rows[:limit]:
        if not isinstance(row, dict):
            continue
        sym = str(row.get("symbol", "") or "").strip()
        sv = _score_chartable(row.get("score"))
        if sym and sv is not None:
            pts.append((sym, sv))
    if not pts:
        return None
    frame = pd.DataFrame(pts, columns=("标的", "得分"))
    frame = frame.groupby("标的", as_index=False)["得分"].max()
    frame = frame.sort_values("得分", ascending=False).reset_index(drop=True).head(limit)
    return frame.set_index("标的")


def _render_altair_score_bars(df: Any, *, height_px: int, title: str) -> bool:
    """Altair 横向得分条形图（降序）；不可用时返回 False。"""
    if alt is None or pd is None or df is None or getattr(df, "empty", True):
        return False
    chart_df = df.reset_index().copy()
    if "标的" not in chart_df.columns or "得分" not in chart_df.columns:
        return False
    chart_df["标的"] = chart_df["标的"].astype(str)
    chart_df["得分"] = pd.to_numeric(chart_df["得分"], errors="coerce")
    chart_df = chart_df.dropna(subset=["得分"]).sort_values("得分", ascending=False)
    if chart_df.empty:
        return False
    y_sort = chart_df["标的"].tolist()
    chart = (
        alt.Chart(chart_df)
        .mark_bar(cornerRadiusEnd=6)
        .encode(
            x=alt.X("得分:Q", title="得分"),
            y=alt.Y("标的:N", sort=y_sort, title=None),
            color=alt.Color("得分:Q", scale=alt.Scale(scheme="blues"), legend=None),
            tooltip=["标的:N", alt.Tooltip("得分:Q", format=".2f")],
        )
        .properties(height=height_px, title=title)
    )
    st.altair_chart(chart, use_container_width=True)
    return True


def _render_altair_freshness_timeline(values: list[dict[str, Any]], *, height_px: int) -> bool:
    """Altair 时间线柱图（更新时间->现在）；不可用时返回 False。"""
    if alt is None or pd is None or not values:
        return False
    rows = sorted(values, key=lambda item: float(item.get("距今小时", 0.0)))
    chart_df = pd.DataFrame(rows)
    if chart_df.empty or "更新时间" not in chart_df.columns:
        return False
    chart_df["更新时间_dt"] = pd.to_datetime(chart_df["更新时间"], errors="coerce")
    chart_df["当前时间_dt"] = pd.Timestamp.now(tz=str(DISPLAY_TZ))
    chart_df = chart_df.dropna(subset=["更新时间_dt"])
    if chart_df.empty:
        return False
    y_sort = chart_df["数据源"].astype(str).tolist()
    chart = (
        alt.Chart(chart_df)
        .mark_bar(cornerRadiusEnd=5)
        .encode(
            y=alt.Y("数据源:N", sort=y_sort, title=None),
            x=alt.X("更新时间_dt:T", title="更新时间"),
            x2="当前时间_dt:T",
            color=alt.Color("距今小时:Q", scale=alt.Scale(scheme="yelloworangered"), title="距今小时"),
            tooltip=[
                "数据源:N",
                alt.Tooltip("更新时间_dt:T", title="更新时间"),
                alt.Tooltip("距今小时:Q", format=".2f"),
            ],
        )
        .properties(height=height_px)
    )
    st.altair_chart(chart, use_container_width=True)
    return True


def _build_data_freshness_rows(snapshot: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    pipeline = snapshot.get("pipeline", {}) or {}
    guard = snapshot.get("daily_guard", {}) or {}
    stock = snapshot.get("stock_advice", {}) or {}
    brief = snapshot.get("today_trade_brief", {}) or {}
    intraday = snapshot.get("intraday", {}) or {}
    maturity = snapshot.get("maturity", {}) or {}
    positions = snapshot.get("real_positions", {}) or {}

    brief_summary = brief.get("summary", {}) if isinstance(brief, dict) else {}
    pipeline_window = ((pipeline.get("eval_universe") or {}) if isinstance(pipeline.get("eval_universe"), dict) else {})
    guard_summary = guard.get("summary", {}) if isinstance(guard.get("summary"), dict) else {}
    maturity_summary = maturity.get("summary", {}) if isinstance(maturity.get("summary"), dict) else {}

    rows = [
        {
            "数据源": "主流程",
            "数据口径": str(pipeline_window.get("window_end", "-")),
            "文件更新时间": _file_mtime_label(DATA_SOURCE_PATHS["pipeline"]),
            "说明": f"{pipeline.get('decision', '-')} / {pipeline.get('final_eval_tag', '-')}",
        },
        {
            "数据源": "风控",
            "数据口径": str(guard_summary.get("period_end", "-")),
            "文件更新时间": _file_mtime_label(DATA_SOURCE_PATHS["daily_guard"]),
            "说明": str(guard_summary.get("risk_state", "-")),
        },
        {
            "数据源": "选股",
            "数据口径": str(stock.get("asof", "-")),
            "文件更新时间": _file_mtime_label(DATA_SOURCE_PATHS["stock_advice"]),
            "说明": str(stock.get("recommendation", "-")),
        },
        {
            "数据源": "今日清单",
            "数据口径": str(brief_summary.get("generated_at", brief.get("date", "-"))),
            "文件更新时间": _file_mtime_label(DATA_SOURCE_PATHS["today_trade_brief"]),
            "说明": str(brief_summary.get("intraday_action", "-")),
        },
        {
            "数据源": "盘中",
            "数据口径": str(intraday.get("generated_at", "-")),
            "文件更新时间": _file_mtime_label(DATA_SOURCE_PATHS["intraday"]),
            "说明": str(intraday.get("recommendation", "-")),
        },
        {
            "数据源": "真实持仓",
            "数据口径": str(positions.get("asof", "-")),
            "文件更新时间": _file_mtime_label(DATA_SOURCE_PATHS["real_positions"]),
            "说明": f"{_to_float(positions.get('total_market_value', 0.0)):.2f}",
        },
        {
            "数据源": "成熟度",
            "数据口径": str(maturity.get("created_at", "-")),
            "文件更新时间": _file_mtime_label(DATA_SOURCE_PATHS["maturity"]),
            "说明": str(maturity_summary.get("stage", "-")),
        },
        {
            "数据源": "AI 分析",
            "数据口径": _file_mtime_label(REPORT_DIR / "copilot_analysis_latest.md"),
            "文件更新时间": _file_mtime_label(REPORT_DIR / "copilot_analysis_context_latest.json"),
            "说明": "上下文与成文报告",
        },
    ]
    return rows


def _build_freshness_timeline_values(fresh_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """将文件更新时间转换为时间线柱图数据（起点=更新时间，终点=当前）。"""
    if not fresh_rows:
        return []
    now = datetime.now(tz=DISPLAY_TZ)
    values: list[dict[str, Any]] = []
    for row in fresh_rows:
        if not isinstance(row, dict):
            continue
        name = str(row.get("数据源", "") or "").strip()
        ts = str(row.get("文件更新时间", "") or "").strip()
        if not name:
            continue
        if not ts or ts == "-":
            continue
        try:
            dt = datetime.strptime(ts, "%Y-%m-%d %H:%M:%S").replace(tzinfo=DISPLAY_TZ)
        except ValueError:
            continue
        age_h = max(0.0, (now - dt).total_seconds() / 3600.0)
        values.append(
            {
                "数据源": name,
                "更新时间": dt.isoformat(),
                "当前时间": now.isoformat(),
                "距今小时": round(age_h, 2),
            }
        )
    values.sort(key=lambda item: float(item.get("距今小时", 0.0)))
    return values


def _to_float(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool):
        return 1.0 if value else 0.0
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip().replace("%", "")
        if not text:
            return default
        try:
            return float(text)
        except ValueError:
            return default
    return default


def _fmt_num(value: Any, digits: int = 2) -> str:
    if not isinstance(value, (int, float)):
        return "数据未提供"
    return f"{float(value):,.{digits}f}"


def _pct_from_ratio(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "数据未提供"
    return f"{float(value) * 100.0:.2f}%"


def _pct_cell(value: Any) -> str:
    """将小数字符串或 ratio 字段格式化为百分数字符串；空值为 —。"""
    if value is None or (isinstance(value, str) and not str(value).strip()):
        return "—"
    return _pct_from_ratio(_to_float(value))


def _parse_iso_date(value: str) -> date | None:
    text = str(value or "").strip()
    if not text:
        return None
    for parser in (date.fromisoformat, lambda raw: datetime.fromisoformat(raw.replace("Z", "+00:00")).date()):
        try:
            return parser(text)
        except ValueError:
            continue
    return None


def _get_data_freshness(snapshot: dict[str, dict[str, Any]]) -> dict[str, Any]:
    candidates = [
        _parse_iso_date(str((snapshot.get("stock_advice", {}) or {}).get("asof", ""))),
        _parse_iso_date(str((snapshot.get("intraday", {}) or {}).get("generated_at", ""))),
        _parse_iso_date(str((snapshot.get("real_positions", {}) or {}).get("asof", ""))),
        _parse_iso_date(str((snapshot.get("daily_guard", {}) or {}).get("created_at", ""))),
    ]
    latest = max((item for item in candidates if item is not None), default=None)
    if latest is None:
        return {"latest_date": "-", "days_stale": None, "status": "未知"}
    days_stale = max(0, (date.today() - latest).days)
    if days_stale >= 3:
        status = "过期"
    elif days_stale >= 1:
        status = "有滞后"
    else:
        status = "最新"
    return {"latest_date": latest.isoformat(), "days_stale": days_stale, "status": status}


def _build_overview_summary(snapshot: dict[str, dict[str, Any]]) -> str:
    pipeline = snapshot.get("pipeline", {}) or {}
    stock = snapshot.get("stock_advice", {}) or {}
    brief = snapshot.get("today_trade_brief", {}) or {}
    intraday = snapshot.get("intraday", {}) or {}
    summary = brief.get("summary", {}) if isinstance(brief, dict) else {}
    decision = str(pipeline.get("decision", "-"))
    risk = str(summary.get("risk_state", stock.get("risk_state", "-")))
    allow_new = bool(summary.get("allow_new_positions", stock.get("allow_new_positions", False)))
    target_exposure = _to_float(summary.get("target_exposure", stock.get("target_exposure", 0.0)))
    intraday_signal = str(intraday.get("recommendation", "-"))
    if not allow_new:
        action = "暂停扩张新仓，优先执行减仓、防守和持仓管理。"
    elif risk.upper() in {"WARN", "CAUTION", "RISK_OFF"}:
        action = "仅分批执行高确定性信号，避免追高。"
    else:
        action = "可按清单执行，但总仓位不要超过目标仓位。"
    return (
        f"主流程 {decision}，当前风险状态 {risk}，"
        f"{'允许' if allow_new else '不允许'}新开仓，目标仓位 {target_exposure:.0%}，"
        f"分钟信号 {intraday_signal}。{action}"
    )


def _intraday_indicator(snapshot: dict[str, dict[str, Any]]) -> dict[str, Any]:
    brief = snapshot.get("today_trade_brief", {}) or {}
    intraday = snapshot.get("intraday", {}) or {}
    decision = {}
    if isinstance(intraday.get("intraday_decision"), dict):
        decision = intraday.get("intraday_decision") or {}
    elif isinstance(brief.get("intraday_decision"), dict):
        decision = brief.get("intraday_decision") or {}
    top_signals = intraday.get("top_signals", []) if isinstance(intraday, dict) else []
    signal_count = len(top_signals) if isinstance(top_signals, list) else 0
    return {
        "status": str(decision.get("status", "-")),
        "action": str(decision.get("action", "-")),
        "position_scale": _to_float(decision.get("position_scale", 0.0)) or 0.0,
        "reason": str(decision.get("reason", "")),
        "recommendation": str(intraday.get("recommendation", "-")),
        "signal_count": signal_count,
    }


def _format_task_result_hint(task: Any) -> str:
    category = str(getattr(task, "category", "") or "")
    if category == "pipeline":
        return "结果会刷新 daily_pipeline_latest、daily_guard_latest、stock_advice_latest、intraday_advice_latest；查看总览、交易员视图、运行批次"
    if category == TASK_STOCK:
        return "结果会刷新 stock_advice_latest.json；查看总览、今日操作"
    if category == TASK_INTRADAY:
        return "结果会刷新 intraday_advice_latest.json；查看交易员视图"
    if category == TASK_POSITIONS:
        return "结果会刷新 real_positions_track_latest.json；查看总览、持仓配置"
    if category == TASK_MATURITY:
        return "结果会刷新 maturity_review_latest.json；查看总览、趋势图表"
    return "-"


def _latest_impact_hint(task_name: str) -> str:
    if task_name == "主流程":
        return "会覆盖多个 latest 文件，适用于人工补跑、排障、定时任务失败后的兜底。"
    if task_name == TASK_STOCK:
        return "只刷新选股建议 latest，适合单独校正选股结果。"
    if task_name == TASK_INTRADAY:
        return "只刷新分钟分析 latest，适合盘中补跑。"
    if task_name == TASK_POSITIONS:
        return "只刷新持仓跟踪 latest，适合校验真实仓位映射。"
    if task_name == TASK_MATURITY:
        return "只刷新成熟度评估 latest，适合复盘或阶段性评估。"
    return "-"


def _build_execution_rows(final_plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
    override_map = {
        str(row.get("symbol", "")).strip(): row
        for row in load_signal_overrides(SIGNAL_OVERRIDES_FILE)
        if isinstance(row, dict) and bool(row.get("enabled", False))
    }
    rows: list[dict[str, Any]] = []
    for index, row in enumerate(final_plan, start=1):
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol", "-"))
        override = override_map.get(symbol, {})
        action = str(
            override.get("override_action")
            or row.get("action_text")
            or row.get("action")
            or "-"
        )
        entry_zone = row.get("entry_zone") or {}
        if isinstance(entry_zone, dict):
            buy_1 = override.get("override_buy_1", entry_zone.get("low", "-"))
            buy_2 = override.get("override_buy_2", entry_zone.get("high", "-"))
            buy_style = str(entry_zone.get("style", "-"))
        else:
            buy_1 = override.get("override_buy_1", "-")
            buy_2 = override.get("override_buy_2", "-")
            buy_style = "-"
        position_hint = str(row.get("position_hint", "-"))
        stop_loss = override.get("override_stop_loss", row.get("stop_loss", "-"))
        take_profit_1 = override.get("override_sell_1", row.get("take_profit_1", "-"))
        take_profit_2 = override.get("override_sell_2", row.get("take_profit_2", "-"))
        confidence = str(row.get("confidence", "-"))
        rows.append(
            {
                "顺序": index,
                "标的": symbol,
                "动作": action,
                "买入点1": buy_1,
                "买入点2": buy_2,
                "买入风格": buy_style,
                "仓位提示": position_hint,
                "止损": stop_loss,
                "卖出点1": take_profit_1,
                "卖出点2": take_profit_2,
                "置信度": confidence,
                "已调整": "是" if override else "",
            }
        )
    return rows


def _safe_str(value: Any) -> str:
    return "" if value is None else str(value)


def _build_signal_override_rows(snapshot: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    brief = snapshot.get("today_trade_brief", {}) or {}
    final_plan = brief.get("final_execution_plan", []) if isinstance(brief, dict) else []
    existing = {
        str(row.get("symbol", "")).strip(): row
        for row in load_signal_overrides(SIGNAL_OVERRIDES_FILE)
        if isinstance(row, dict)
    }
    rows: list[dict[str, Any]] = []
    for row in final_plan:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol", "")).strip()
        if not symbol:
            continue
        entry_zone = row.get("entry_zone") or {}
        override = existing.get(symbol, {})
        rows.append(
            {
                "enabled": bool(override.get("enabled", False)),
                "symbol": symbol,
                "base_action": _safe_str(row.get("action_text") or row.get("action")),
                "base_buy_1": entry_zone.get("low", "") if isinstance(entry_zone, dict) else "",
                "base_buy_2": entry_zone.get("high", "") if isinstance(entry_zone, dict) else "",
                "base_sell_1": row.get("take_profit_1", ""),
                "base_sell_2": row.get("take_profit_2", ""),
                "base_stop_loss": row.get("stop_loss", ""),
                "override_action": _safe_str(override.get("override_action", "")),
                "override_buy_1": override.get("override_buy_1", ""),
                "override_buy_2": override.get("override_buy_2", ""),
                "override_sell_1": override.get("override_sell_1", ""),
                "override_sell_2": override.get("override_sell_2", ""),
                "override_stop_loss": override.get("override_stop_loss", ""),
                "reason": _safe_str(override.get("reason", "")),
            }
        )
    return rows


def _clean_signal_override_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol", "")).strip()
        if not symbol:
            continue
        enabled = bool(row.get("enabled", False))
        payload = {
            "symbol": symbol,
            "enabled": enabled,
            "override_action": _safe_str(row.get("override_action", "")).strip(),
            "override_buy_1": row.get("override_buy_1", ""),
            "override_buy_2": row.get("override_buy_2", ""),
            "override_sell_1": row.get("override_sell_1", ""),
            "override_sell_2": row.get("override_sell_2", ""),
            "override_stop_loss": row.get("override_stop_loss", ""),
            "reason": _safe_str(row.get("reason", "")).strip(),
        }
        if enabled or any(str(payload[key]).strip() for key in payload if key not in {"symbol", "enabled"}):
            cleaned.append(payload)
    return cleaned


def _render_real_positions_tracking() -> None:
    _render_real_positions_tracking_for([])


def _get_position_symbol_set(rows: list[dict[str, Any]]) -> set[str]:
    return {
        str(row.get("symbol", "")).strip().upper()
        for row in rows
        if isinstance(row, dict) and str(row.get("symbol", "")).strip()
    }


def _get_effective_positions_rows() -> tuple[list[dict[str, Any]], bool]:
    """返回当前应展示的持仓：优先会话草稿，其次落盘数据。"""

    draft_rows = st.session_state.get("positions_workbench_rows")
    if isinstance(draft_rows, list):
        return [row for row in draft_rows if isinstance(row, dict)], True
    payload = load_positions(POSITIONS_FILE)
    rows = payload.get("positions", []) if isinstance(payload, dict) else []
    return ([row for row in rows if isinstance(row, dict)], False)


def _render_real_positions_tracking_for(current_rows: list[dict[str, Any]]) -> None:
    track = load_json_safe(REPORT_DIR / "real_positions_track_latest.json")
    st.markdown("**收益跟踪**")
    if not track:
        st.info("还没有最新的真实持仓跟踪结果。请先在“人工补跑”里运行“真实持仓”。")
        return
    tracked_rows = track.get("tracked_positions", []) if isinstance(track, dict) else []
    current_symbols = _get_position_symbol_set(current_rows)
    tracked_symbols = _get_position_symbol_set(tracked_rows if isinstance(tracked_rows, list) else [])
    stale_symbols = sorted(tracked_symbols - current_symbols)
    if current_symbols != tracked_symbols:
        st.warning(
            "当前维护的持仓和最近一次收益跟踪结果不一致。"
            + (" 旧结果仍包含：" + "、".join(stale_symbols) + "。" if stale_symbols else "")
            + " 请先点击“保存当前持仓并重新计算”或“仅重新计算收益跟踪”。"
        )
        preview_rows = []
        for row in current_rows:
            if not isinstance(row, dict):
                continue
            preview_rows.append(
                {
                    "symbol": row.get("symbol", ""),
                    "shares": row.get("shares", ""),
                    "cost_price": row.get("cost_price", ""),
                    "current_price": "",
                    "pnl": "待重算",
                    "pnl_pct": "待重算",
                    "risk_alert": "待重算",
                    "action": "待重算",
                    "intraday_signal": "",
                }
            )
        if preview_rows:
            st.dataframe(_as_df(preview_rows), width="stretch", height=240)
        return
    col1, col2, col3 = st.columns(3)
    col1.metric("跟踪日期", str(track.get("asof", "-")))
    col2.metric("总市值", f"{_to_float(track.get('total_market_value', 0.0)):.2f}")
    col3.metric("总盈亏", f"{_to_float(track.get('total_pnl', 0.0)):.2f}")
    rows = tracked_rows
    if isinstance(rows, list) and rows:
        view_rows = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            intraday = row.get("intraday_confirmation", {}) or {}
            view_rows.append(
                {
                    "symbol": row.get("symbol", ""),
                    "shares": row.get("shares", ""),
                    "cost_price": row.get("cost_price", ""),
                    "current_price": row.get("current_price", ""),
                    "pnl": row.get("pnl", ""),
                    "pnl_pct": row.get("pnl_pct", ""),
                    "risk_alert": row.get("risk_alert", ""),
                    "action": row.get("action_text", row.get("action", "")),
                    "intraday_signal": intraday.get("signal", ""),
                }
            )
        st.dataframe(_as_df(view_rows), width="stretch", height=280)


def _build_positions_overview_rows(
    rows: list[dict[str, Any]], track: dict[str, Any]
) -> list[dict[str, Any]]:
    track_map = {
        str(row.get("symbol", "")).strip().upper(): row
        for row in (track.get("tracked_positions", []) if isinstance(track, dict) else [])
        if isinstance(row, dict)
    }
    view_rows: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol", "")).strip().upper()
        if not symbol:
            continue
        tracked = track_map.get(symbol, {})
        view_rows.append(
            {
                "symbol": symbol,
                "shares": row.get("shares", ""),
                "cost_price": row.get("cost_price", ""),
                "current_price": tracked.get("current_price", ""),
                "pnl": tracked.get("pnl", ""),
                "pnl_pct": tracked.get("pnl_pct", ""),
                "action": tracked.get("action_text", tracked.get("action", "")),
                "note": row.get("note", ""),
            }
        )
    return view_rows


def _build_rebalance_analysis(
    current_rows: list[dict[str, Any]], track: dict[str, Any]
) -> dict[str, Any]:
    stock = load_json_safe(REPORT_DIR / "stock_advice_latest.json")
    intraday = load_json_safe(REPORT_DIR / "intraday_advice_latest.json")
    brief = load_json_safe(REPORT_DIR / "today_trade_brief_latest.json")
    tracked_positions = track.get("tracked_positions", []) if isinstance(track, dict) else []
    portfolio_holdings = stock.get("portfolio_holdings", []) if isinstance(stock, dict) else []
    holding_plan = stock.get("holding_management_plan", []) if isinstance(stock, dict) else []
    final_plan = stock.get("final_execution_plan", []) if isinstance(stock, dict) else []
    top_signals = intraday.get("top_signals", []) if isinstance(intraday, dict) else []
    brief_plan = brief.get("final_execution_plan", []) if isinstance(brief, dict) else []

    tracked_map = {
        str(row.get("symbol", "")).strip().upper(): row
        for row in tracked_positions
        if isinstance(row, dict)
    }
    current_map = {
        str(row.get("symbol", "")).strip().upper(): row
        for row in current_rows
        if isinstance(row, dict) and str(row.get("symbol", "")).strip()
    }
    portfolio_map = {
        str(row.get("symbol", "")).strip().upper(): row
        for row in portfolio_holdings
        if isinstance(row, dict)
    }
    holding_map = {
        str(row.get("symbol", "")).strip().upper(): row
        for row in holding_plan
        if isinstance(row, dict)
    }
    final_map: dict[str, dict[str, Any]] = {}
    for source in (final_plan, brief_plan):
        for row in source:
            if not isinstance(row, dict):
                continue
            symbol = str(row.get("symbol", "")).strip().upper()
            if symbol and symbol not in final_map:
                final_map[symbol] = row
    intraday_map = {
        str(row.get("symbol", "")).strip().upper(): row
        for row in top_signals
        if isinstance(row, dict)
    }

    rows: list[dict[str, Any]] = []
    overlap_count = 0
    review_count = 0
    stale_symbols = sorted(set(tracked_map) - set(current_map))
    for symbol, current in current_map.items():
        tracked = tracked_map.get(symbol, {})
        target = portfolio_map.get(symbol, {})
        manage = holding_map.get(symbol, {})
        plan = final_map.get(symbol, {})
        intraday_row = intraday_map.get(symbol, {})
        in_target = bool(target)
        if in_target:
            overlap_count += 1
            target_direction = "保留在目标组合"
            suggested_action = str(
                manage.get("action_text")
                or tracked.get("action_text")
                or "继续持有并按计划管理"
            )
        else:
            review_count += 1
            target_direction = "当前不在目标组合"
            suggested_action = "复核是否减仓或切换到目标组合"
        reasons = [
            str(
                tracked.get("action_text")
                or manage.get("action_text")
                or "-"
            ),
        ]
        if target:
            reasons.append(f"目标权重 {_to_float(target.get('weight', 0.0)):.1%}")
        if plan:
            reasons.append(str(plan.get("final_action_text") or plan.get("action_text") or "-"))
        signal = (
            (tracked.get("intraday_confirmation", {}) or {}).get("signal")
            or (manage.get("intraday_confirmation", {}) or {}).get("signal")
            or intraday_row.get("signal")
            or "-"
        )
        reasons.append(f"分钟信号 {signal}")
        rows.append(
            {
                "标的": symbol,
                "当前持仓": int(_to_float(current.get("shares", tracked.get("shares", 0.0)))),
                "当前动作": str(tracked.get("action_text") or tracked.get("action") or "-"),
                "调仓建议": suggested_action,
                "目标方向": target_direction,
                "主要依据": "；".join(item for item in reasons if item and item != "-"),
            }
        )

    add_watch_count = 0
    for symbol, target in portfolio_map.items():
        if symbol in tracked_map:
            continue
        add_watch_count += 1
        plan = final_map.get(symbol, {})
        intraday_row = intraday_map.get(symbol, {})
        reasons = []
        if target:
            reasons.append(f"目标权重 {_to_float(target.get('weight', 0.0)):.1%}")
        reasons.append(str(plan.get("final_action_text") or plan.get("action_text") or "纳入目标组合跟踪"))
        signal = (
            (plan.get("intraday_confirmation", {}) or {}).get("signal")
            or intraday_row.get("signal")
            or "-"
        )
        reasons.append(f"分钟信号 {signal}")
        rows.append(
            {
                "标的": symbol,
                "当前持仓": 0,
                "当前动作": "未持有",
                "调仓建议": str(plan.get("final_action_text") or plan.get("action_text") or "新增关注"),
                "目标方向": "目标组合候选",
                "主要依据": "；".join(item for item in reasons if item and item != "-"),
            }
        )

    risk_state = str(stock.get("risk_state", track.get("risk_state", "-")))
    allow_new = bool(stock.get("allow_new_positions", False))
    target_exposure = _to_float(stock.get("target_exposure", 0.0))
    if current_map:
        summary = (
            f"当前真实持仓 {len(current_map)} 只，与目标组合重合 {overlap_count} 只，"
            f"需要复核的非目标持仓 {review_count} 只，"
            f"目标组合里仍有 {add_watch_count} 只未持有。"
        )
    else:
        summary = f"当前为空仓，目标组合里有 {len(portfolio_map)} 只可继续跟踪。"
    if allow_new:
        summary += f" 当前风险状态 {risk_state}，允许新开仓，目标仓位 {target_exposure:.0%}。"
    else:
        summary += f" 当前风险状态 {risk_state}，暂不建议新增仓位。"
    if stale_symbols:
        summary += " 最近一次收益跟踪结果仍包含旧持仓：" + "、".join(stale_symbols) + "。请重新计算后再看动作建议。"
    return {
        "summary": summary,
        "rows": rows,
        "metrics": {
            "real_count": len(current_map),
            "overlap_count": overlap_count,
            "review_count": review_count,
            "add_watch_count": add_watch_count,
        },
    }


def _round_buy_shares(raw_shares: float, lot_size: int = 100) -> int:
    if raw_shares <= 0:
        return 0
    return int(raw_shares // lot_size) * lot_size


def _round_sell_shares(raw_shares: float, held_shares: int, lot_size: int = 100) -> int:
    if raw_shares <= 0 or held_shares <= 0:
        return 0
    if raw_shares >= held_shares:
        return held_shares
    return min(held_shares, int(raw_shares // lot_size) * lot_size)


def _current_price_for_symbol(
    symbol: str,
    *,
    tracked_map: dict[str, dict[str, Any]],
    target_map: dict[str, dict[str, Any]],
    plan_map: dict[str, dict[str, Any]],
) -> float:
    tracked = tracked_map.get(symbol, {})
    target = target_map.get(symbol, {})
    plan = plan_map.get(symbol, {})
    return _to_float(
        tracked.get(
            "current_price",
            target.get("last_close", plan.get("last_close", 0.0)),
        )
    )


def _build_latest_plan_map(snapshot: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    brief = snapshot.get("today_trade_brief", {}) or {}
    stock = snapshot.get("stock_advice", {}) or {}
    plan_map: dict[str, dict[str, Any]] = {}
    for source in (
        brief.get("final_execution_plan", []) if isinstance(brief, dict) else [],
        stock.get("final_execution_plan", []) if isinstance(stock, dict) else [],
    ):
        for row in source if isinstance(source, list) else []:
            if not isinstance(row, dict):
                continue
            symbol = str(row.get("symbol", "")).strip().upper()
            if symbol and symbol not in plan_map:
                plan_map[symbol] = row
    return plan_map


def _build_rebalance_plan(
    *,
    current_rows: list[dict[str, Any]],
    snapshot: dict[str, dict[str, Any]],
    account_total: float,
    available_cash: float | None = None,
    max_single_buy_value: float = 0.0,
    min_trade_value: float = 1000.0,
    lot_size: int = 100,
) -> dict[str, Any]:
    stock = snapshot.get("stock_advice", {}) or {}
    brief = snapshot.get("today_trade_brief", {}) or {}
    track = snapshot.get("real_positions", {}) or {}
    summary = brief.get("summary", {}) if isinstance(brief, dict) else {}
    target_exposure = _to_float(summary.get("target_exposure", stock.get("target_exposure", 0.0)))
    allow_new = bool(summary.get("allow_new_positions", stock.get("allow_new_positions", False)))
    intraday_action = str(summary.get("intraday_action", "") or "")
    risk_state = str(summary.get("risk_state", stock.get("risk_state", "-")) or "-")
    block_new = (not allow_new) or intraday_action in {
        "no_new_positions",
        "risk_reduce_only",
        "wait_for_pipeline",
        "manage_existing",
        "avoid_chasing",
    }

    tracked_rows = track.get("tracked_positions", []) if isinstance(track, dict) else []
    tracked_map = {
        str(row.get("symbol", "")).strip().upper(): row
        for row in tracked_rows
        if isinstance(row, dict) and str(row.get("symbol", "")).strip()
    }
    current_map = {
        str(row.get("symbol", "")).strip().upper(): row
        for row in current_rows
        if isinstance(row, dict) and str(row.get("symbol", "")).strip()
    }
    target_rows = stock.get("portfolio_holdings", []) if isinstance(stock, dict) else []
    target_map = {
        str(row.get("symbol", "")).strip().upper(): row
        for row in target_rows
        if isinstance(row, dict) and str(row.get("symbol", "")).strip()
    }
    plan_map = _build_latest_plan_map(snapshot)
    fresh_layers = _classify_candidate_layers(snapshot)
    for row in _candidate_layers_as_execution_plan(fresh_layers):
        symbol = str(row.get("symbol", "")).strip().upper()
        if symbol:
            plan_map[symbol] = row
    holding_plan = stock.get("holding_management_plan", []) if isinstance(stock, dict) else []
    holding_map = {
        str(row.get("symbol", "")).strip().upper(): row
        for row in holding_plan
        if isinstance(row, dict) and str(row.get("symbol", "")).strip()
    }

    effective_account_total = float(account_total or 0.0)
    if effective_account_total <= 0:
        effective_account_total = _to_float(track.get("total_market_value", 0.0))
    target_gross_value = max(0.0, effective_account_total * target_exposure)
    cash_budget = None if available_cash is None or available_cash <= 0 else float(available_cash)
    symbols = sorted(set(current_map) | set(target_map))

    rows: list[dict[str, Any]] = []
    buy_value_total = 0.0
    sell_value_total = 0.0
    remaining_cash = cash_budget

    for symbol in symbols:
        current = current_map.get(symbol, {})
        tracked = tracked_map.get(symbol, {})
        target = target_map.get(symbol, {})
        plan = plan_map.get(symbol, {})
        manage = holding_map.get(symbol, {})
        price = _current_price_for_symbol(
            symbol,
            tracked_map=tracked_map,
            target_map=target_map,
            plan_map=plan_map,
        )
        current_shares = int(_to_float(current.get("shares", tracked.get("shares", 0))))
        current_value = _to_float(tracked.get("market_value", current_shares * price))
        target_weight = _to_float(target.get("weight", 0.0))
        target_value = target_gross_value * target_weight if target else 0.0
        target_shares = _round_buy_shares(target_value / price, lot_size) if price > 0 else 0
        delta_shares = target_shares - current_shares
        theoretical_delta_value = delta_shares * price
        action = "持有"
        priority = "低"
        risk_note = ""
        reason_parts: list[str] = []

        if target:
            reason_parts.append(f"目标权重 {target_weight:.1%}")
        else:
            reason_parts.append("不在目标组合")
        plan_action = str(plan.get("effective_action", plan.get("final_action", plan.get("action", ""))))
        if plan_action:
            reason_parts.append(f"执行状态 {plan_action}")
        manage_text = str(manage.get("action_text", tracked.get("action_text", "")) or "")
        if manage_text:
            reason_parts.append(manage_text)

        if delta_shares > 0:
            if block_new:
                action = "观察"
                priority = "中"
                risk_note = "当前风控或盘中动作限制新增买入"
                delta_shares = 0
                theoretical_delta_value = 0.0
            elif not plan_action or plan_action not in _CANDIDATE_EXECUTABLE_ACTIONS:
                action = "观察"
                priority = "中" if plan_action == "wait_for_better_entry" else "低"
                risk_note = "最新执行状态尚未允许新增买入"
                delta_shares = 0
                theoretical_delta_value = 0.0
            else:
                desired_buy_value = theoretical_delta_value
                if max_single_buy_value > 0:
                    desired_buy_value = min(desired_buy_value, max_single_buy_value)
                if remaining_cash is not None:
                    desired_buy_value = min(desired_buy_value, remaining_cash)
                rounded_buy = _round_buy_shares(desired_buy_value / price, lot_size) if price > 0 else 0
                if rounded_buy * price < min_trade_value:
                    action = "观察"
                    priority = "低"
                    risk_note = "调仓金额低于最小阈值或现金不足"
                    delta_shares = 0
                    theoretical_delta_value = 0.0
                else:
                    action = "买入"
                    priority = "高" if plan_action in {"normal_execute", "buy", "strong_buy"} else "中"
                    delta_shares = rounded_buy
                    theoretical_delta_value = rounded_buy * price
                    buy_value_total += theoretical_delta_value
                    if remaining_cash is not None:
                        remaining_cash = max(0.0, remaining_cash - theoretical_delta_value)
        elif delta_shares < 0:
            sell_shares = _round_sell_shares(abs(delta_shares), current_shares, lot_size)
            if sell_shares * price < min_trade_value and sell_shares < current_shares:
                action = "持有"
                priority = "低"
                risk_note = "减仓金额低于最小阈值"
                delta_shares = 0
                theoretical_delta_value = 0.0
            else:
                action = "清仓" if sell_shares >= current_shares and not target else "卖出"
                priority = "高" if (not target or "止损" in manage_text or "降低仓位" in manage_text) else "中"
                delta_shares = -sell_shares
                theoretical_delta_value = -sell_shares * price
                sell_value_total += abs(theoretical_delta_value)
        elif current_shares > 0:
            if "降低仓位" in manage_text or "收紧止损" in manage_text:
                action = "减仓"
                priority = "中"
                risk_note = manage_text
            else:
                action = "持有"
                priority = "低"
        else:
            action = "观察"
            priority = "低"

        rows.append(
            {
                "标的": symbol,
                "建议动作": action,
                "优先级": priority,
                "当前股数": current_shares,
                "当前市值": round(current_value, 2),
                "目标权重": f"{target_weight:.1%}" if target else "0.0%",
                "目标市值": round(target_value, 2),
                "目标股数": target_shares,
                "差额股数": delta_shares,
                "建议金额": round(theoretical_delta_value, 2),
                "现价": round(price, 3) if price else "",
                "依据": "；".join(reason_parts),
                "风险提示": risk_note,
            }
        )

    order = {"高": 0, "中": 1, "低": 2}
    action_order = {"清仓": 0, "卖出": 1, "减仓": 2, "买入": 3, "观察": 4, "持有": 5}
    rows.sort(key=lambda row: (order.get(str(row.get("优先级")), 9), action_order.get(str(row.get("建议动作")), 9), str(row.get("标的"))))
    return {
        "rows": rows,
        "summary": {
            "account_total": round(effective_account_total, 2),
            "target_exposure": target_exposure,
            "target_gross_value": round(target_gross_value, 2),
            "current_market_value": round(_to_float(track.get("total_market_value", 0.0)), 2),
            "buy_value_total": round(buy_value_total, 2),
            "sell_value_total": round(sell_value_total, 2),
            "net_cash_need": round(buy_value_total - sell_value_total, 2),
            "risk_state": risk_state,
            "allow_new_positions": allow_new,
            "block_new_positions": block_new,
        },
    }


def _validate_trade_records(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    cleaned: list[dict[str, Any]] = []
    errors: list[str] = []
    for idx, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            continue
        trade_date = _safe_str(row.get("trade_date", "")).strip()
        symbol = _safe_str(row.get("symbol", "")).strip().upper()
        side = _safe_str(row.get("side", "")).strip().upper()
        shares_text = _safe_str(row.get("shares", "")).strip()
        price_text = _safe_str(row.get("price", "")).strip()
        fee_text = _safe_str(row.get("fee", "")).strip()
        note = _safe_str(row.get("note", "")).strip()
        if not any([trade_date, symbol, side, shares_text, price_text, fee_text, note]):
            continue
        try:
            date.fromisoformat(trade_date)
        except ValueError:
            errors.append(f"第 {idx} 行成交日期必须是 YYYY-MM-DD。")
            continue
        if not symbol:
            errors.append(f"第 {idx} 行缺少 symbol。")
            continue
        if side not in {"BUY", "SELL"}:
            errors.append(f"第 {idx} 行 {symbol} 的 side 只能是 BUY 或 SELL。")
            continue
        try:
            shares = int(float(shares_text))
            if shares <= 0:
                raise ValueError
        except ValueError:
            errors.append(f"第 {idx} 行 {symbol} 的 shares 必须是正整数。")
            continue
        try:
            price = float(price_text)
            if price <= 0:
                raise ValueError
        except ValueError:
            errors.append(f"第 {idx} 行 {symbol} 的 price 必须是正数。")
            continue
        try:
            fee = float(fee_text) if fee_text else 0.0
        except ValueError:
            errors.append(f"第 {idx} 行 {symbol} 的 fee 必须是数字。")
            continue
        cleaned.append(
            {
                "trade_date": trade_date,
                "symbol": symbol,
                "side": side,
                "shares": shares,
                "price": price,
                "fee": fee,
                "note": note,
            }
        )
    return cleaned, errors


def _derive_positions_from_trade_records(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str], dict[str, float]]:
    ledger: dict[str, dict[str, Any]] = {}
    errors: list[str] = []
    realized_pnl = 0.0
    ordered = sorted(rows, key=lambda row: (str(row.get("trade_date", "")), str(row.get("symbol", ""))))
    for idx, row in enumerate(ordered, start=1):
        symbol = str(row.get("symbol", "")).strip().upper()
        side = str(row.get("side", "")).strip().upper()
        shares = int(row.get("shares", 0) or 0)
        price = float(row.get("price", 0.0) or 0.0)
        fee = float(row.get("fee", 0.0) or 0.0)
        if not symbol or shares <= 0 or price <= 0:
            continue
        slot = ledger.setdefault(symbol, {"shares": 0, "cost_price": 0.0, "opened_at": row.get("trade_date", ""), "note": ""})
        held = int(slot["shares"])
        avg_cost = float(slot["cost_price"])
        if side == "BUY":
            total_cost = (held * avg_cost) + (shares * price) + fee
            new_shares = held + shares
            slot["shares"] = new_shares
            slot["cost_price"] = 0.0 if new_shares <= 0 else total_cost / new_shares
            if not slot.get("opened_at"):
                slot["opened_at"] = row.get("trade_date", "")
        elif side == "SELL":
            if shares > held:
                errors.append(f"成交记录第 {idx} 行 {symbol} 卖出 {shares} 股，但当前仅持有 {held} 股。")
                continue
            realized_pnl += (price - avg_cost) * shares - fee
            remaining = held - shares
            slot["shares"] = remaining
            if remaining == 0:
                slot["cost_price"] = 0.0
                slot["note"] = "closed_by_trade_records"
        else:
            errors.append(f"成交记录第 {idx} 行 {symbol} 的 side 无效。")
    positions: list[dict[str, Any]] = []
    for symbol, row in sorted(ledger.items()):
        shares = int(row.get("shares", 0) or 0)
        if shares <= 0:
            continue
        positions.append(
            {
                "symbol": symbol,
                "shares": shares,
                "cost_price": round(float(row.get("cost_price", 0.0) or 0.0), 4),
                "opened_at": str(row.get("opened_at", "")),
                "stop_loss": "",
                "take_profit_1": "",
                "take_profit_2": "",
                "note": str(row.get("note", "")),
            }
        )
    summary = {
        "position_count": float(len(positions)),
        "realized_pnl": round(realized_pnl, 2),
    }
    return positions, errors, summary


def _validate_position_rows(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    cleaned: list[dict[str, Any]] = []
    errors: list[str] = []
    for idx, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol", "")).strip().upper()
        shares_text = _safe_str(row.get("shares", "")).strip()
        cost_text = _safe_str(row.get("cost_price", "")).strip()
        opened_at = _safe_str(row.get("opened_at", "")).strip()
        stop_loss = _safe_str(row.get("stop_loss", "")).strip()
        tp1 = _safe_str(row.get("take_profit_1", "")).strip()
        tp2 = _safe_str(row.get("take_profit_2", "")).strip()
        note = _safe_str(row.get("note", "")).strip()
        if not any([symbol, shares_text, cost_text, opened_at, stop_loss, tp1, tp2, note]):
            continue
        if not symbol:
            errors.append(f"第 {idx} 行缺少 symbol。")
            continue
        try:
            shares = int(float(shares_text))
            if shares <= 0:
                raise ValueError
        except ValueError:
            errors.append(f"第 {idx} 行 {symbol} 的 shares 必须是正整数。")
            continue
        try:
            cost_price = float(cost_text)
            if cost_price <= 0:
                raise ValueError
        except ValueError:
            errors.append(f"第 {idx} 行 {symbol} 的 cost_price 必须是正数。")
            continue
        if opened_at:
            try:
                date.fromisoformat(opened_at)
            except ValueError:
                errors.append(f"第 {idx} 行 {symbol} 的 opened_at 必须是 YYYY-MM-DD。")
                continue
        valid_numeric = True
        for field_name, field_value in [("stop_loss", stop_loss), ("take_profit_1", tp1), ("take_profit_2", tp2)]:
            if field_value:
                try:
                    float(field_value)
                except ValueError:
                    errors.append(f"第 {idx} 行 {symbol} 的 {field_name} 必须是数字。")
                    valid_numeric = False
                    break
        if not valid_numeric:
            continue
        cleaned.append(
            {
                "symbol": symbol,
                "shares": shares,
                "cost_price": cost_price,
                "opened_at": opened_at,
                "stop_loss": float(stop_loss) if stop_loss else "",
                "take_profit_1": float(tp1) if tp1 else "",
                "take_profit_2": float(tp2) if tp2 else "",
                "note": note,
            }
        )
    return cleaned, errors


def _build_action_stage_rows(snapshot: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    stock = snapshot.get("stock_advice", {}) or {}
    brief = snapshot.get("today_trade_brief", {}) or {}
    intraday = snapshot.get("intraday", {}) or {}
    guard = snapshot.get("daily_guard", {}) or {}
    summary = brief.get("summary", {}) if isinstance(brief, dict) else {}
    watchlist = brief.get("top_watchlist_symbols", []) if isinstance(brief, dict) else []
    final_plan = brief.get("final_execution_plan", []) if isinstance(brief, dict) else []
    daily_actions = brief.get("daily_action_list", []) if isinstance(brief, dict) else []
    freshness = _get_data_freshness(snapshot)

    pre_open = [
        {"检查项": "确认数据时效", "说明": f"最新日期 {freshness.get('latest_date', '-')}, 状态 {freshness.get('status', '-')}", "来源": "latest outputs"},
        {"检查项": "确认风险状态", "说明": str(summary.get("risk_state", stock.get("risk_state", "-"))), "来源": "today_trade_brief.summary"},
        {"检查项": "确认是否允许新开仓", "说明": "允许" if bool(summary.get("allow_new_positions", stock.get("allow_new_positions", False))) else "禁止", "来源": "today_trade_brief.summary"},
        {"检查项": "确认目标仓位", "说明": f"{_to_float(summary.get('target_exposure', stock.get('target_exposure', 0.0))):.0%}", "来源": "today_trade_brief.summary"},
        {"检查项": "确认观察列表", "说明": ", ".join(str(item) for item in watchlist[:8]) if isinstance(watchlist, list) and watchlist else "-", "来源": "top_watchlist_symbols"},
    ]

    intraday_rows = _build_execution_rows(final_plan[:10] if isinstance(final_plan, list) else [])
    if not intraday_rows:
        intraday_rows = [
            {"顺序": 1, "标的": "-", "动作": "暂无明确执行单", "仓位提示": "-", "止损": "-", "止盈1": "-"}
        ]

    post_close: list[dict[str, Any]] = [
        {"收盘后动作": "复核执行结果", "说明": "核对实际成交与 Final Plan 是否一致"},
        {"收盘后动作": "更新持仓与盈亏", "说明": "检查 real_positions 与 total_pnl 变化"},
        {"收盘后动作": "记录偏差原因", "说明": "记录未执行、追价、止损提前触发等情况"},
        {"收盘后动作": "准备复盘", "说明": "结合运行批次与趋势图表查看今日结果"},
    ]
    if isinstance(daily_actions, list) and daily_actions:
        for row in daily_actions[:6]:
            if not isinstance(row, dict):
                continue
            post_close.append(
                {
                    "收盘后动作": str(row.get("action", row.get("type", "补充动作"))),
                    "说明": str(row.get("note", row.get("action_text", "-"))),
                }
            )
    if isinstance(guard, dict) and guard.get("summary"):
        post_close.append(
            {
                "收盘后动作": "复核风控快照",
                "说明": str((guard.get("summary") or {}).get("conclusion", "查看 daily_guard_latest.json")),
            }
        )

    if isinstance(intraday, dict) and intraday:
        intraday_rows.insert(
            0,
            {
                "顺序": 0,
                "标的": "全局",
                "动作": f"分钟信号：{intraday.get('recommendation', '-')}",
                "仓位提示": str(intraday.get("action_hint", "-")),
                "止损": "-",
                "止盈1": "-",
            },
        )
    return pre_open, intraday_rows, post_close


def _symbol_list(rows: list[dict[str, Any]], limit: int = 5) -> str:
    symbols = [str(row.get("symbol", "")).strip() for row in rows if isinstance(row, dict) and str(row.get("symbol", "")).strip()]
    if not symbols:
        return "无"
    return "、".join(symbols[:limit])


_COCKPIT_CSS = """<style>
/* 驾驶舱 KPI 卡片与语义色 — 独立于 Streamlit 主题 */
.cb-wrap {font-family: ui-sans-serif, system-ui, -apple-system, sans-serif;}
.cb-card {
  border-radius: 14px;
  border: 1px solid rgba(148,163,184,0.33);
  background: linear-gradient(165deg, #ffffff 0%, #f8fafc 100%);
  box-shadow: 0 2px 8px rgba(15,23,42,0.06);
  padding: 13px 15px;
  min-height: 72px;
  max-width: 100%;
  display: flex;
  flex-direction: column;
  justify-content: center;
}
/* 大卡片内部的指标格：弱化描边以免套娃太重 */
.cb-card.cb-inset {
  border: 1px solid rgba(148,163,184,0.22);
  background: rgba(255,255,255,0.85);
  box-shadow: none;
  padding: 11px 10px;
  min-height: 78px;
}
.cb-card.cb-inset .cb-val {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  max-width: 100%;
}
/* 单卡片内双区：横向标题带 5:4 视觉比重 */
.cb-kpi-merge-head {
  display: flex;
  flex-direction: row;
  align-items: stretch;
  margin: 0 0 10px 0;
  padding-bottom: 8px;
  border-bottom: 1px solid #e2e8f0;
}
.cb-kmh-zone {
  flex: 1.25;
  margin: 0 !important;
  padding: 0;
  font-size: 0.95rem;
  font-weight: 700;
  color: #0f172a;
  display: flex;
  align-items: center;
}
.cb-kmh-zone.cb-kmh-r {
  flex: 1;
  padding-left: 8px;
}
.cb-kmh-sep {
  flex: 0 0 2px;
  background: #e2e8f0;
  align-self: stretch;
  margin: 2px 14px 2px 6px;
}
.cb-kpi-vdiv {
  margin: 6px auto;
  width: 100%;
  border-left: 2px solid #e5e7eb;
  min-height: 78px;
}
/* 驾驶舱三列明细：轻分区底色（外框已由单层 bordered 包住）*/
.cb-dash-subsec-title {
  font-size: 0.88rem;
  font-weight: 700;
  color: #0f172a;
  margin: 4px 0 8px 0;
}
.cb-lab {
  font-size: 0.68rem;
  font-weight: 650;
  letter-spacing: .05em;
  text-transform: uppercase;
  color: #64748b;
  margin: 0 0 8px 0;
}
.cb-val {
  margin: 0;
  font-size: 1.22rem;
  font-weight: 750;
  line-height: 1.22;
  font-variant-numeric: tabular-nums;
  letter-spacing: -0.02em;
  color: #0f172a;
}
.cb-val.cb-ok { color: #059669;}
.cb-val.cb-warn { color: #ca8a04;}
.cb-val.cb-bad { color: #dc2626;}
.cb-val.cb-muted { color: #475569;}
.cb-val.cb-val-sm {font-size:1.06rem; line-height:1.14; font-variant-numeric: tabular-nums;}
.cb-panel-title {
  font-size: 0.95rem;
  font-weight: 700;
  color: #0f172a;
  margin-bottom: 10px;
  padding-bottom: 6px;
  border-bottom: 1px solid #e2e8f0;
}
.cb-bullet {margin: 0.28em 0; color:#334155; font-size: 0.92rem;}
.cb-candidate-count {font-weight:750; font-size:1.15rem;}
.cb-candidate-count.cb-ok{color:#059669;}
.cb-candidate-count.cb-warn{color:#ca8a04;}
.cb-candidate-count.cb-bad{color:#dc2626;}
.cb-candidate-count.cb-cc-sm {font-size:1.05rem; line-height:1.12;}
/* 候选分析页头：左对齐窄幅 KPI，减少全宽三列 metrics 的空白与纵向占位 */
.cb-cand-panel-head {margin-bottom: 2px;}
.cb-cand-title {font-size:1.06rem; font-weight:700; color:#0f172a; margin:0 0 2px 0; line-height:1.28;}
.cb-cand-refresh {color:#64748b; font-size:0.74rem; margin:0 0 6px 0; line-height:1.34;}
/* 风险绩效：整块卡面包住标题 + 四格 KPI */
.cb-risk-face {
  border-radius: 14px;
  border: 1px solid rgba(148, 163, 184, 0.38);
  background: linear-gradient(165deg, #ffffff 0%, #eef2ff 42%, #f8fafc 100%);
  box-shadow: 0 6px 20px rgba(15, 23, 42, 0.08);
  padding: 14px 16px 16px;
  margin: 0 0 14px 0;
  max-width: 760px;
}
/* 与 Benchmark 并排时铺满列宽，避免卡面右侧大块留白 */
.cb-risk-face.cb-risk-face--pair {
  max-width: none;
  width: 100%;
  margin-bottom: 14px;
  box-sizing: border-box;
}
.cb-risk-face-top {
  margin-bottom: 12px;
  padding-bottom: 10px;
  border-bottom: 1px solid #e2e8f0;
}
.cb-risk-face .cb-risk-title {
  font-size: 1.11rem;
  font-weight: 800;
  color: #0f172a;
  margin: 0 0 4px 0;
  line-height: 1.28;
  letter-spacing: -0.02em;
}
.cb-risk-face .cb-risk-refresh {
  color: #64748b;
  font-size: 0.74rem;
  margin: 0;
  line-height: 1.35;
}
.cb-risk-kpi-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: stretch;
  gap: 10px;
}
.cb-risk-mini {
  flex: 1 1 120px;
  min-width: 108px;
  border-radius: 11px;
  border: 1px solid rgba(148, 163, 184, 0.25);
  background: rgba(255, 255, 255, 0.88);
  box-shadow: 0 1px 4px rgba(15, 23, 42, 0.05);
  padding: 10px 11px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 4px;
  min-height: 66px;
}
.cb-risk-mini .cb-risk-val-line {
  min-height: 1.55em;
  display: flex;
  align-items: center;
}
.cb-pill {
  display: inline-flex;
  align-items: center;
  padding: 3px 9px;
  border-radius: 999px;
  font-size: 0.76rem;
  font-weight: 750;
  letter-spacing: 0.04em;
  line-height: 1.25;
  font-variant-numeric: tabular-nums;
}
.cb-pill-bad { background: #fee2e2; color: #b91c1c;}
.cb-pill-ok { background: #d1fae5; color: #047857;}
.cb-pill-warn { background: #fef3c7; color: #b45309;}
.cb-pill-muted { background: #f1f5f9; color: #475569;}
/* Benchmark 超额表标题（与风险卡同列内 bordered 容器搭配） */
.cb-bench-card-title {
  font-size: 0.88rem;
  font-weight: 750;
  color: #0f172a;
  margin: 0 0 8px 0;
}
.cb-cand-kpi-row {
  display: flex;
  flex-wrap: wrap;
  align-items: flex-end;
  gap: 18px 24px;
  max-width: 400px;
  padding: 0 0 2px 0;
}
.cb-cand-kpi {display: flex; flex-direction: column; align-items: flex-start; gap: 1px;}
.cb-lab-micro {font-size:0.65rem; font-weight:650; color:#64748b; line-height:1.15; margin:0;}
.cb-layer-list-label {
  font-size: 0.875rem;
  font-weight: 700;
  color: #0f172a;
  margin: 4px 0 8px 0;
}
.cb-caption-muted {color:#64748b;font-size:0.8rem;line-height:1.45;}
.cb-sub {margin:4px 0 0;font-size:0.78rem;color:#94a3b8;}
/* 右侧运维：收起为贴边窄列，展开向左加宽 */
.cb-ops-rail-shell {
  border-left: 2px solid #e2e8f0;
  padding-left: 6px;
}
.cb-ops-grip-caption {
  color: #64748b;
  font-size: 0.74rem;
  writing-mode: vertical-rl;
  text-orientation: mixed;
  letter-spacing: 0.1em;
  user-select: none;
  margin: 10px 0 6px 0;
}
.cb-ops-drawer-header {
  margin-bottom: 8px;
}
.dataframe-container {margin-top:4px!important;}
</style>"""


def _ensure_cockpit_css() -> None:
    # Streamlit rebuilds the DOM on every rerun, while session_state survives
    # page switches. Re-emit the style block so returning from ops keeps the
    # dashboard layout classes active.
    st.markdown(_COCKPIT_CSS, unsafe_allow_html=True)


def _class_pipeline_decision(decision: str) -> str:
    u = str(decision).upper().strip()
    if u in {"PASS", "OK", "SUCCESS"}:
        return "cb-ok"
    if u == "FAIL" or "FAIL" in u:
        return "cb-bad"
    if "WARN" in u:
        return "cb-warn"
    return "cb-muted"


def _class_intraday_status(status: str) -> str:
    u = str(status).upper().strip()
    if u == "BLOCKED":
        return "cb-bad"
    if u in {"ACTIVE", "OK", "CLEAR"}:
        return "cb-ok"
    return "cb-warn"


def _risk_pill_class(val_cls: str) -> str:
    """将小标签配色类映射到药丸底色类。"""
    return {
        "cb-bad": "cb-pill-bad",
        "cb-ok": "cb-pill-ok",
        "cb-warn": "cb-pill-warn",
        "cb-muted": "cb-pill-muted",
    }.get(val_cls, "cb-pill-muted")


def _class_risk_state(risk: str) -> str:
    u = str(risk).upper().strip()
    if u in {"NORMAL", "OK", "SAFE"}:
        return "cb-ok"
    if u in {"WARN", "CAUTION"}:
        return "cb-warn"
    if u in {"RISK_OFF", "CRITICAL", "HALT", "BLOCK"}:
        return "cb-bad"
    return "cb-muted"


def _class_pnl(total_pnl: float) -> str:
    if total_pnl > 0:
        return "cb-ok"
    if total_pnl < 0:
        return "cb-bad"
    return "cb-muted"


def _kpi_cell(label: str, value_str: str, value_class: str, *, inset: bool = False) -> None:
    cls = "cb-wrap cb-card" + (" cb-inset" if inset else "")
    st.markdown(
        f'<div class="{cls}">'
        f'<div class="cb-lab">{escape(label)}</div>'
        f'<div class="cb-val {escape(value_class)}">{escape(value_str)}</div>'
        "</div>",
        unsafe_allow_html=True,
    )


def _build_home_alerts(snapshot: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = []
    pipeline = snapshot.get("pipeline", {}) or {}
    stock = snapshot.get("stock_advice", {}) or {}
    brief = snapshot.get("today_trade_brief", {}) or {}
    summary = brief.get("summary", {}) if isinstance(brief, dict) else {}
    risk_state = str(summary.get("risk_state", stock.get("risk_state", "-"))).upper()
    allow_new = bool(summary.get("allow_new_positions", stock.get("allow_new_positions", False)))
    if risk_state in {"RISK_OFF", "CRITICAL", "HALT", "BLOCK", "WARN", "CAUTION"}:
        sev = "P1" if risk_state in {"RISK_OFF", "CRITICAL", "HALT", "BLOCK"} else "P2"
        alerts.append(
            {
                "id": f"risk-{risk_state.lower()}",
                "severity": sev,
                "domain": "风控域",
                "title": f"风险状态 {risk_state}",
                "duration": "持续监控中",
                "action": "优先执行减仓与保护性动作",
                "target": "risk",
            }
        )
    if not allow_new:
        alerts.append(
            {
                "id": "newpos-blocked",
                "severity": "P2",
                "domain": "仓位域",
                "title": "新开仓已禁止",
                "duration": "当前批次",
                "action": "暂停扩张，处理持仓风险后再恢复",
                "target": "rebalance",
            }
        )
    if str(pipeline.get("decision", "-")).upper() not in {"PASS", "OK", "SUCCESS"}:
        alerts.append(
            {
                "id": "pipeline-not-pass",
                "severity": "P2",
                "domain": "主流程域",
                "title": f"主流程结果 {pipeline.get('decision', '-')}",
                "duration": "最近批次",
                "action": "进入运维中心复跑并查看批次对比",
                "target": "ops",
            }
        )
    tasks = list_task_records(TASKS_DIR, limit=20)
    failed = [t for t in tasks if str(getattr(t, "status", "")).lower() == "failed"]
    if failed:
        alerts.append(
            {
                "id": "task-failed",
                "severity": "P1",
                "domain": "调度域",
                "title": f"近20任务失败 {len(failed)} 个",
                "duration": "最近运行窗口",
                "action": "进入运维中心任务页定位失败日志",
                "target": "ops",
            }
        )
    return sorted(alerts, key=lambda row: str(row.get("severity", "P3")))


@st.cache_data(ttl=60, show_spinner=False)
def _cached_home_rebalance(
    current_rows: list[dict[str, Any]],
    current_rows_signature: str,
    snapshot_signature: str,
    account_total: float,
) -> dict[str, Any]:
    """首页只读摘要的轻量 rebalance 缓存包装。

    通过 signature 字符串保证 snapshot/positions 变化时缓存自动失效。
    """
    current_rows, _err = _validate_position_rows(
        current_rows if isinstance(current_rows, list) else []
    )
    snapshot = build_latest_snapshot(REPORT_DIR)
    return _build_rebalance_plan(
        current_rows=current_rows,
        snapshot=snapshot,
        account_total=float(account_total or 0.0),
        min_trade_value=1000.0,
    )


def _ai_excerpt_truncated(limit: int = 3, char_cap: int = 80) -> list[str]:
    """AI 便签：限定行数与单行长度，避免首页小卡爆行。"""
    rows = _ai_report_excerpt(limit=limit)
    out: list[str] = []
    for line in rows:
        text = str(line).strip()
        if len(text) > char_cap:
            text = text[: char_cap - 1] + "…"
        out.append(text)
    return out


def _section_title(idx: int, title: str) -> str:
    """章节标题：序号 chip + 标题。统一首页五个区域视觉层级。"""
    return (
        f'<div style="display:flex;align-items:center;gap:8px;margin:0 0 6px 0">'
        f'<span style="background:#e2e8f0;color:#0f172a;border-radius:999px;'
        f'padding:1px 10px;font-size:0.78rem;font-weight:700">{idx}</span>'
        f'<span style="font-size:1.02rem;font-weight:700;color:#0f172a">{escape(title)}</span>'
        f"</div>"
    )


def _render_dashboard_panel(snapshot: dict[str, dict[str, Any]]) -> None:
    """首页：量化股民的 5 个操盘核心 —— 持仓/调仓/候选/AI/运维。"""

    pipeline = snapshot.get("pipeline", {}) or {}
    stock = snapshot.get("stock_advice", {}) or {}
    brief = snapshot.get("today_trade_brief", {}) or {}
    positions_data = snapshot.get("real_positions", {}) or {}
    summary = brief.get("summary", {}) if isinstance(brief, dict) else {}
    intraday_ind = _intraday_indicator(snapshot)
    current_rows_raw, from_workbench = _get_effective_positions_rows()
    current_rows, _ = _validate_position_rows(current_rows_raw)
    current_symbols = _get_position_symbol_set(current_rows)

    decision_txt = str(pipeline.get("decision", "-"))
    risk_txt = str(summary.get("risk_state", stock.get("risk_state", "-")))
    allow_new = bool(summary.get("allow_new_positions", stock.get("allow_new_positions", False)))
    intra_txt = str(intraday_ind["status"])

    # ── 顶部状态摘要条 + 全局刷新 ─────────────────────────────
    with st.container(border=True):
        head_l, head_r = st.columns([3, 1])
        with head_l:
            st.markdown(
                '<div class="cb-kpi-merge-head">'
                '<p class="cb-kmh-zone">今日操盘状态</p>'
                "</div>",
                unsafe_allow_html=True,
            )
        with head_r:
            if st.button("刷新数据", key="home_refresh_top", use_container_width=True):
                st.cache_data.clear()
                st.rerun()
        kc = st.columns([1, 1, 1, 1, 0.06, 2])
        with kc[0]:
            _kpi_cell("主流程", decision_txt, _class_pipeline_decision(decision_txt), inset=True)
        with kc[1]:
            _kpi_cell("风控", risk_txt, _class_risk_state(risk_txt), inset=True)
        with kc[2]:
            _kpi_cell("盘中", intra_txt, _class_intraday_status(intra_txt), inset=True)
        with kc[3]:
            _kpi_cell("新开仓", "允许" if allow_new else "禁止", "cb-ok" if allow_new else "cb-bad", inset=True)
        with kc[4]:
            st.markdown('<div class="cb-kpi-vdiv"></div>', unsafe_allow_html=True)
        with kc[5]:
            st.info(_build_overview_summary(snapshot))

    st.divider()

    # ── 区域 1 & 2：持仓情况 | 如何调仓 ─────────────────────────
    sec1, sec2 = st.columns([1.1, 1.0], gap="medium")

    # ── 1. 持仓情况 ──
    with sec1:
        with st.container(border=True):
            h1, h2 = st.columns([2.5, 1])
            h1.markdown(_section_title(1, "持仓情况"), unsafe_allow_html=True)
            if h2.button("进入持仓跟踪 →", key="nav_positions", use_container_width=True):
                _navigate_to_page("positions")
            tracked = positions_data.get("tracked_positions", []) if isinstance(positions_data, dict) else []
            tracked = tracked if isinstance(tracked, list) else []
            tracked_symbols = _get_position_symbol_set(tracked)
            track_is_stale = current_symbols != tracked_symbols
            pos_count = len(current_rows)
            has_pos = len(tracked) > 0 and not track_is_stale
            total_mv = _to_float(positions_data.get("total_market_value", 0.0)) if has_pos else None
            total_pnl = _to_float(positions_data.get("total_pnl", 0.0)) if has_pos else None
            pos_risk = str(positions_data.get("risk_state", stock.get("risk_state", "-")))
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("持仓数", pos_count)
            m2.metric("总市值", f"{total_mv:,.0f}" if total_mv is not None else "-")
            m3.metric("总盈亏", f"{total_pnl:,.2f}" if total_pnl is not None else "-")
            m4.metric("风险状态", pos_risk)
            if track_is_stale:
                if from_workbench:
                    st.warning("当前持仓草稿与最近一次收益跟踪结果不一致，首页已按草稿显示持仓数。")
                else:
                    st.warning("当前持仓与最近一次收益跟踪结果不一致，首页已按当前持仓显示持仓数。")
            if tracked and not track_is_stale:
                pos_df = [
                    {
                        "标的": r.get("symbol", ""),
                        "股数": r.get("shares", ""),
                        "成本": r.get("cost_price", ""),
                        "现价": r.get("current_price", ""),
                        "浮盈率": r.get("pnl_pct", ""),
                        "动作建议": r.get("action_text", r.get("action", "")),
                    }
                    for r in tracked
                    if isinstance(r, dict)
                ]
                st.dataframe(
                    _as_df(pos_df),
                    width="stretch",
                    height=_dataframe_viewport_height(len(pos_df), min_h=120, max_h=280),
                    hide_index=True,
                )
            elif current_rows:
                preview_df = [
                    {
                        "标的": r.get("symbol", ""),
                        "股数": r.get("shares", ""),
                        "成本": r.get("cost_price", ""),
                        "现价": "",
                        "浮盈率": "待重算",
                        "动作建议": "待重算",
                    }
                    for r in current_rows
                    if isinstance(r, dict)
                ]
                st.dataframe(
                    _as_df(preview_df),
                    width="stretch",
                    height=_dataframe_viewport_height(len(preview_df), min_h=120, max_h=280),
                    hide_index=True,
                )
            else:
                st.info("暂无持仓记录。请在「持仓跟踪」页录入持仓并运行重算。")

    # ── 2. 如何调仓 ──
    with sec2:
        with st.container(border=True):
            h1, h2 = st.columns([2.5, 1])
            h1.markdown(_section_title(2, "如何调仓"), unsafe_allow_html=True)
            if h2.button("进入调仓计划 →", key="nav_rebalance", use_container_width=True):
                _navigate_to_page("rebalance")
            acct_total = _to_float(positions_data.get("total_market_value", 0.0))
            pos_sig = repr(current_rows)
            snap_sig = (
                f"{positions_data.get('asof', '')}|{stock.get('asof', '')}|"
                f"{(snapshot.get('today_trade_brief', {}) or {}).get('date', '')}"
            )
            try:
                plan = _cached_home_rebalance(current_rows, pos_sig, snap_sig, acct_total)
            except Exception:
                plan = {"rows": [], "summary": {}}
            plan_summary = plan.get("summary", {})
            plan_rows = plan.get("rows", []) if isinstance(plan.get("rows"), list) else []
            k1, k2, k3, k4 = st.columns(4)
            tgt_exp = _to_float(plan_summary.get("target_exposure"))
            k1.metric("目标仓位", f"{tgt_exp:.0%}" if plan_summary else "-")
            k2.metric("建议买入", f"{_to_float(plan_summary.get('buy_value_total')):,.0f}" if plan_summary else "-")
            k3.metric("建议卖出", f"{_to_float(plan_summary.get('sell_value_total')):,.0f}" if plan_summary else "-")
            k4.metric("净资金需求", f"{_to_float(plan_summary.get('net_cash_need')):,.0f}" if plan_summary else "-")
            if bool(plan_summary.get("block_new_positions")):
                st.warning("风控或盘中动作限制新增买入，仅展示持有/观察/减仓建议。")

            def _action_of(row: dict[str, Any]) -> str:
                return str(row.get("建议动作", "")).strip()

            buy_rows = [r for r in plan_rows if _action_of(r) == "买入"][:5]
            sell_rows = [r for r in plan_rows if _action_of(r) in {"卖出", "清仓", "减仓"}][:5]
            watch_rows = [r for r in plan_rows if _action_of(r) in {"观察", "持有"}][:5]
            if buy_rows:
                st.caption(f"建议买入（Top {len(buy_rows)}）")
                st.dataframe(
                    _as_df(buy_rows),
                    width="stretch",
                    height=_dataframe_viewport_height(len(buy_rows), min_h=80, max_h=180),
                    hide_index=True,
                )
            if sell_rows:
                st.caption(f"建议卖出/减仓/清仓（{len(sell_rows)} 只）")
                st.dataframe(
                    _as_df(sell_rows),
                    width="stretch",
                    height=_dataframe_viewport_height(len(sell_rows), min_h=80, max_h=180),
                    hide_index=True,
                )
            if not buy_rows and not sell_rows:
                if watch_rows:
                    st.caption(f"持有/观察（{len(watch_rows)} 只）")
                    st.dataframe(
                        _as_df(watch_rows),
                        width="stretch",
                        height=_dataframe_viewport_height(len(watch_rows), min_h=80, max_h=160),
                        hide_index=True,
                    )
                else:
                    st.info("暂无调仓建议，请先录入持仓并生成调仓计划。")

    # ── 区域 3：候选标的 ─────────────────────────────────────────
    st.markdown(_section_title(3, "候选标的"), unsafe_allow_html=True)
    layers = _classify_candidate_layers(snapshot)
    la = layers.get("actionable", [])
    lm = layers.get("monitor", [])
    lv = layers.get("avoid", [])
    ca, cm, cv = st.columns(3)

    def _mini_layer_table(title: str, rows: list[dict[str, Any]], cls: str, col: Any) -> None:
        with col:
            with st.container(border=True):
                top_score = None
                for r in rows:
                    sv = _score_chartable(r.get("score"))
                    if sv is not None:
                        top_score = sv if top_score is None else max(top_score, sv)
                top_html = (
                    f'<span style="margin-left:8px;color:#64748b;font-size:0.78rem">Top1 分钟得分 {top_score:.2f}</span>'
                    if top_score is not None
                    else ""
                )
                count_html = (
                    f'<div style="display:flex;align-items:baseline;gap:6px;margin:0 0 4px 0">'
                    f'<span class="cb-candidate-count cb-cc-sm {cls}" style="font-size:0.95rem">{len(rows)} {title}</span>'
                    f"{top_html}"
                    f"</div>"
                )
                st.markdown(count_html, unsafe_allow_html=True)
                if rows:
                    display = _candidate_home_rows_zh(rows[:8])
                    st.dataframe(
                        _as_df(display),
                        width="stretch",
                        height=_dataframe_viewport_height(len(display), min_h=80, max_h=220),
                        hide_index=True,
                    )
                else:
                    st.caption("暂无")

    _mini_layer_table("可执行", la, "cb-ok", ca)
    _mini_layer_table("继续观察", lm, "cb-warn", cm)
    _mini_layer_table("明确不追", lv, "cb-bad", cv)

    if not la and not lm and not lv:
        st.info("暂无候选标的数据。请先运行主流程或选股建议任务（运维 → 补跑）。")

    st.divider()

    # ── 区域 4 & 5：AI分析建议 | 运维状态 ──────────────────────
    sec4, sec5 = st.columns([1.1, 1.0], gap="medium")

    # ── 4. AI 分析建议 ──
    with sec4:
        with st.container(border=True):
            h1, h2 = st.columns([2.5, 1])
            h1.markdown(_section_title(4, "AI 分析建议"), unsafe_allow_html=True)
            if h2.button("进入 AI 分析 →", key="nav_ai", use_container_width=True):
                _navigate_to_page("ai")
            ai_excerpt = _ai_excerpt_truncated(limit=3, char_cap=80)
            if ai_excerpt:
                for line in ai_excerpt:
                    st.markdown(f"- {line}")
            else:
                st.caption("暂无 AI 分析报告。请在「AI 分析」页触发生成。")
            ai_mtime = _file_mtime_label_kpi(REPORT_DIR / "copilot_analysis_latest.md")
            st.caption(f"报告更新：{ai_mtime}")

    # ── 5. 运维状态 ──
    with sec5:
        with st.container(border=True):
            h1, h2 = st.columns([2.5, 1])
            h1.markdown(_section_title(5, "运维状态"), unsafe_allow_html=True)
            if h2.button("进入运维 →", key="nav_ops", use_container_width=True):
                _navigate_to_page("ops")
            tasks = list_task_records(TASKS_DIR, limit=20)
            run_cnt = len([t for t in tasks if str(getattr(t, "status", "")).lower() == "running"])
            fail_cnt = len([t for t in tasks if str(getattr(t, "status", "")).lower() == "failed"])
            ok_cnt = len([t for t in tasks if str(getattr(t, "status", "")).lower() == "success"])
            pending_cnt = len([t for t in tasks if str(getattr(t, "status", "")).lower() == "pending"])
            op1, op2, op3, op4 = st.columns(4)
            op1.metric("运行中", run_cnt)
            op2.metric(
                "失败",
                fail_cnt,
                delta=f"+{fail_cnt}" if fail_cnt else None,
                delta_color="inverse",
            )
            op3.metric("成功", ok_cnt)
            op4.metric("排队", pending_cnt)
            alerts = _build_home_alerts(snapshot)
            severity_order = {"P1": 0, "P2": 1, "P3": 2}
            alerts.sort(key=lambda a: severity_order.get(str(a.get("severity", "P3")), 3))
            resolved_ids = set(st.session_state.get("ui_home_resolved_alerts", []))
            open_alerts = [a for a in alerts if str(a.get("id")) not in resolved_ids]
            if open_alerts:
                hl, hr = st.columns([3, 1])
                hl.markdown("**待处理告警**")
                if hr.button("全部已处理", key="home_resolve_all", use_container_width=True):
                    st.session_state.ui_home_resolved_alerts = list(
                        resolved_ids | {str(a.get("id", "")) for a in open_alerts}
                    )
                    st.rerun()
                for alert in open_alerts:
                    aid = str(alert.get("id", ""))
                    sev = str(alert.get("severity", "P3"))
                    if sev == "P1":
                        bg, border = "#fee2e2", "2px solid #b91c1c"
                    elif sev == "P2":
                        bg, border = "#fef3c7", "1px solid #b45309"
                    else:
                        bg, border = "#f1f5f9", "1px solid #94a3b8"
                    st.markdown(
                        f'<div style="background:{bg};border-left:{border};padding:6px 10px;'
                        f'border-radius:6px;margin-bottom:4px">'
                        f'<b>{escape(sev)}</b> {escape(str(alert.get("title", "-")))}<br>'
                        f'<span style="font-size:0.8rem;color:#555">{escape(str(alert.get("action", "-")))}</span>'
                        "</div>",
                        unsafe_allow_html=True,
                    )
                    if st.button("已处理", key=f"home_resolve_{aid}"):
                        st.session_state.ui_home_resolved_alerts = list(resolved_ids | {aid})
                        st.rerun()
            else:
                st.caption("无待处理告警")
            freshness = _get_data_freshness(snapshot)
            st.caption(
                f"数据日期：{freshness.get('latest_date', '-')} | "
                f"时效：{freshness.get('status', '-')} | "
                f"滞后：{freshness.get('days_stale', '-')} 天"
            )


def _render_candidate_analysis_panel(snapshot: dict[str, dict[str, Any]]) -> None:
    layers = _classify_candidate_layers(snapshot)
    a_n = len(layers["actionable"])
    m_n = len(layers["monitor"])
    v_n = len(layers["avoid"])
    rt = escape(_format_data_refresh_time(_source_paths(ACTION_SOURCE_KEYS)))
    st.markdown(
        f'<div class="cb-cand-panel-head">'
        f'<div class="cb-cand-title">候选分析</div>'
        f'<div class="cb-cand-refresh">本页引用数据更新：{rt}</div>'
        f'<div class="cb-cand-kpi-row">'
        f'<div class="cb-cand-kpi"><span class="cb-lab-micro">可执行</span>'
        f'<span class="cb-candidate-count cb-cc-sm cb-ok">{a_n}</span></div>'
        f'<div class="cb-cand-kpi"><span class="cb-lab-micro">继续观察</span>'
        f'<span class="cb-candidate-count cb-cc-sm cb-warn">{m_n}</span></div>'
        f'<div class="cb-cand-kpi"><span class="cb-lab-micro">明确不追</span>'
        f'<span class="cb-candidate-count cb-cc-sm cb-bad">{v_n}</span></div>'
        f"</div></div>",
        unsafe_allow_html=True,
    )
    top_signals = snapshot.get("intraday", {}) or {}
    signal_rows = top_signals.get("top_signals", []) if isinstance(top_signals, dict) else []
    brief = snapshot.get("today_trade_brief", {}) or {}
    final_plan = brief.get("final_execution_plan", []) if isinstance(brief, dict) else []

    st.markdown('<p class="cb-layer-list-label">分层列表</p>', unsafe_allow_html=True)
    if pd is not None and a_n + m_n + v_n > 0:
        st.caption("分层体量（标的数由高到低排序；与上方 KPI 汇总一致）")
        _dist_df = pd.DataFrame(
            {"标的数": [a_n, m_n, v_n]},
            index=pd.Index(["可执行", "继续观察", "明确不追"], name="分层"),
        ).sort_values("标的数", ascending=False)
        st.bar_chart(_dist_df, horizontal=True, height=168, sort=False)
    la, lm, lv = layers["actionable"], layers["monitor"], layers["avoid"]
    la_zh, lm_zh, lv_zh = (_candidate_layer_rows_zh(la), _candidate_layer_rows_zh(lm), _candidate_layer_rows_zh(lv))

    def _render_candidate_layer_detail(title: str, rows_zh: list[dict[str, Any]]) -> None:
        if not rows_zh:
            st.caption("暂无")
            return
        _df_s = _df_symbol_scores_bars_zh(rows_zh)
        if _df_s is not None and not _df_s.empty:
            if not _render_altair_score_bars(
                _df_s, height_px=min(260, 72 + len(_df_s) * 22), title=f"{title}分钟得分"
            ):
                st.bar_chart(_df_s, horizontal=True, height=min(260, 72 + len(_df_s) * 22), sort=False)
        compact_rows = _select_columns(rows_zh, _CANDIDATE_COMPACT_COLUMNS)
        st.dataframe(
            _as_df(compact_rows),
            width="stretch",
            height=_dataframe_viewport_height(len(compact_rows), max_h=300),
            hide_index=True,
        )
        with st.expander("查看详细因子与门控原因"):
            detail_rows = _select_columns(rows_zh, _CANDIDATE_DETAIL_COLUMNS)
            st.dataframe(
                _as_df(detail_rows),
                width="stretch",
                height=_dataframe_viewport_height(len(detail_rows), max_h=360),
                hide_index=True,
            )

    tab_a, tab_b, tab_c = st.tabs([f"可执行 {len(la)}", f"继续观察 {len(lm)}", f"明确不追 {len(lv)}"])
    with tab_a:
        _render_candidate_layer_detail("可执行", la_zh)
    with tab_b:
        _render_candidate_layer_detail("继续观察", lm_zh)
    with tab_c:
        _render_candidate_layer_detail("明确不追", lv_zh)

    st.markdown("**分钟级前排信号**")
    if signal_rows:
        sig_rows_data = signal_rows[:10]
        minute_rows_zh = [
            {
                "标的": row.get("symbol", ""),
                "信号": row.get("signal", ""),
                "分钟得分": row.get("score", ""),
                "动量": row.get("momentum", ""),
                "突破": row.get("breakout", ""),
                "量能Z": row.get("volume_z", ""),
            }
            for row in sig_rows_data
        ]
        _minute_df = _as_df(minute_rows_zh)
        score_df = _df_intraday_scores_bars(signal_rows[:10])
        if pd is not None and score_df is not None and not score_df.empty:
            ch_col, tbl_col = st.columns([1.0, 1.12])
            with ch_col:
                st.caption("前排「分钟得分」条形：由高到低排序（右侧为同源明细表）")
                if not _render_altair_score_bars(
                    score_df, height_px=min(300, 100 + len(score_df) * 26), title="分钟前排分钟得分"
                ):
                    st.bar_chart(score_df, horizontal=True, height=min(300, 100 + len(score_df) * 26), sort=False)
            with tbl_col:
                st.dataframe(
                    _as_df(_select_columns(minute_rows_zh, _MINUTE_COMPACT_COLUMNS)),
                    width="stretch",
                    height=_dataframe_viewport_height(len(sig_rows_data), max_h=280),
                    hide_index=True,
                )
        else:
            st.dataframe(
                _as_df(_select_columns(minute_rows_zh, _MINUTE_COMPACT_COLUMNS)),
                width="stretch",
                height=_dataframe_viewport_height(len(sig_rows_data), max_h=280),
                hide_index=True,
            )
        with st.expander("查看分钟级详细因子"):
            st.dataframe(
                _minute_df,
                width="stretch",
                height=_dataframe_viewport_height(len(sig_rows_data), max_h=320),
                hide_index=True,
            )
    else:
        st.info("暂无分钟级信号。请运行盘中分析任务（运维中心 → 补跑 → 分钟分析）。")
    if final_plan:
        st.markdown("**执行模板**")
        exec_plan_rows = final_plan[:10]
        exec_rows_zh = _build_execution_rows(exec_plan_rows)
        st.dataframe(
            _as_df(_select_columns(exec_rows_zh, _EXECUTION_COMPACT_COLUMNS)),
            width="stretch",
            height=_dataframe_viewport_height(len(exec_plan_rows), max_h=260),
            hide_index=True,
        )
        with st.expander("查看执行模板完整字段"):
            st.dataframe(
                _as_df(exec_rows_zh),
                width="stretch",
                height=_dataframe_viewport_height(len(exec_plan_rows), max_h=360),
                hide_index=True,
            )


def _render_risk_panel(snapshot: dict[str, dict[str, Any]]) -> None:
    pipeline = snapshot.get("pipeline", {}) or {}
    guard = snapshot.get("daily_guard", {}) or {}
    maturity = load_json_safe(REPORT_DIR / "maturity_review_latest.json")
    benchmark_excess = pipeline.get("benchmark_excess", []) if isinstance(pipeline.get("benchmark_excess"), list) else []
    pipeline_eval = pipeline.get("initial_eval", {}) if isinstance(pipeline.get("initial_eval"), dict) else {}
    single = pipeline_eval.get("single", {}) if isinstance(pipeline_eval.get("single"), dict) else {}
    guard_summary = guard.get("summary", {}) if isinstance(guard.get("summary"), dict) else {}
    mat_summary = maturity.get("summary", {}) if isinstance(maturity.get("summary"), dict) else {}

    rt = escape(
        _format_data_refresh_time(_source_paths(("pipeline", "daily_guard", "maturity", "stock_advice")))
    )
    pip_dec_raw = str(pipeline.get("decision", "-"))
    guard_risk_raw = str(guard_summary.get("risk_state", "-"))
    pip_cls = _class_pipeline_decision(pip_dec_raw)
    grd_cls = _class_risk_state(guard_risk_raw)
    ann_raw = _to_float(single.get("annual_return", 0.0))
    dd_raw = _to_float(single.get("max_drawdown", 0.0))
    ann_pct = escape(f"{ann_raw:.2%}")
    dd_pct = escape(f"{dd_raw:.2%}")
    ann_cls = _class_pnl(ann_raw)
    dd_cls = _class_pnl(dd_raw)
    pip_pill = _risk_pill_class(pip_cls)
    grd_pill = _risk_pill_class(grd_cls)

    bench_rows = [
        {
            "基准": str(row.get("benchmark_code") or "").strip() or "—",
            "基准年化": _pct_cell(row.get("benchmark_annual_return")),
            "超额年化": _pct_cell(row.get("excess_annual_return")),
            "基准总收益": _pct_cell(row.get("benchmark_total_return")),
            "超额总收益": _pct_cell(row.get("excess_total_return")),
        }
        for row in (benchmark_excess if isinstance(benchmark_excess, list) else [])
        if isinstance(row, dict)
    ]

    pair = bool(bench_rows)
    face_outer = "cb-risk-face cb-wrap" + (" cb-risk-face--pair" if pair else "")
    risk_html = (
        f'<div class="{face_outer}">'
        f'<div class="cb-risk-face-top">'
        f'<div class="cb-risk-title">风险绩效</div>'
        f'<div class="cb-risk-refresh">本页引用数据更新：{rt}</div>'
        f"</div>"
        f'<div class="cb-risk-kpi-strip">'
        f'<div class="cb-risk-mini"><span class="cb-lab-micro">主流程</span>'
        f'<div class="cb-risk-val-line"><span class="cb-pill {pip_pill}">{escape(pip_dec_raw)}</span></div>'
        f"</div>"
        f'<div class="cb-risk-mini"><span class="cb-lab-micro">风控</span>'
        f'<div class="cb-risk-val-line"><span class="cb-pill {grd_pill}">{escape(guard_risk_raw)}</span></div>'
        f"</div>"
        f'<div class="cb-risk-mini"><span class="cb-lab-micro">年化</span>'
        f'<div class="cb-risk-val-line"><span class="cb-val cb-val-sm {escape(ann_cls)}">{ann_pct}</span></div>'
        f"</div>"
        f'<div class="cb-risk-mini"><span class="cb-lab-micro">回撤</span>'
        f'<div class="cb-risk-val-line"><span class="cb-val cb-val-sm {escape(dd_cls)}">{dd_pct}</span></div>'
        f"</div>"
        f"</div></div>"
    )

    if pair:
        kpi_col, bench_col = st.columns([1.0, 1.05], gap="medium", vertical_alignment="top")
        with kpi_col:
            st.markdown(risk_html, unsafe_allow_html=True)
        with bench_col:
            with st.container(border=True):
                st.markdown(
                    '<p class="cb-bench-card-title">Benchmark 超额明细</p>',
                    unsafe_allow_html=True,
                )
                st.dataframe(
                    _as_df(bench_rows),
                    width="stretch",
                    hide_index=True,
                    height=_dataframe_viewport_height(len(bench_rows), max_h=260, min_h=96),
                )
    else:
        st.markdown(risk_html, unsafe_allow_html=True)

    st.markdown('<p class="cb-dash-subsec-title" style="margin-top:12px;">成熟度</p>', unsafe_allow_html=True)
    st.info(
        "\n".join(
            [
                f"阶段：{mat_summary.get('stage', '-')}",
                f"得分：{mat_summary.get('overall_score', '-')}/{mat_summary.get('max_score', '-')}",
                str((maturity.get("interpretation") or [""])[0]) if isinstance(maturity.get("interpretation"), list) and maturity.get("interpretation") else str(maturity.get("interpretation", "")),
            ]
        )
    )
    if isinstance(mat_summary, dict):
        st.caption("建议：使用更长样本与更多 OOS 窗口继续验证。")


def _render_ops_tools() -> None:
    """补跑、任务、批次、调度与图表运维工具（无外层标题）。"""
    op_tabs = st.tabs(["补跑", "任务", "批次", "调度", "图表"])
    with op_tabs[0]:
        _render_run_panel()
    with op_tabs[1]:
        _render_tasks_panel()
    with op_tabs[2]:
        _render_batches_panel()
    with op_tabs[3]:
        _render_cron_panel()
    with op_tabs[4]:
        _render_advanced_panel()


def _build_pipeline_command() -> list[str]:
    cmd = [
        sys.executable,
        str(ROOT / "scripts" / "run_quant_daily_pipeline_tushare.py"),
        "--token",
        str(st.session_state.get("ui_token", "")),
        "--start",
        st.session_state["ui_start"].isoformat(),
        "--end",
        st.session_state["ui_end"].isoformat(),
        "--objective",
        str(st.session_state.get("ui_objective", "return_first")),
    ]
    if st.session_state.get("ui_run_daily_guard", True):
        cmd.append("--run-daily-guard")
    if st.session_state.get("ui_run_intraday", True):
        cmd.append("--run-intraday-ashare")
    if st.session_state.get("ui_run_real_positions", True):
        cmd.extend(["--run-real-positions", "--positions-file", str(POSITIONS_FILE)])
    if st.session_state.get("ui_bootstrap_ashare", False):
        cmd.append("--intraday-bootstrap-ashare")
    return cmd


def _build_single_task_command(task: str) -> list[str]:
    token = str(st.session_state.get("ui_token", DEFAULT_TOKEN))
    if task == TASK_STOCK:
        return [
            sys.executable,
            str(ROOT / "scripts" / "run_quant_stock_advice_tushare.py"),
            "--token",
            token,
            "--start",
            "2026-01-01",
            "--end",
            date.today().isoformat(),
            "--dynamic-universe",
            "--universe-size",
            "70",
            "--dynamic-max-symbols",
            "110",
            "--skip-existing",
        ]
    if task == TASK_INTRADAY:
        return [
            sys.executable,
            str(ROOT / "scripts" / "run_quant_intraday_ashare.py"),
            "--frequency",
            "15m",
            "--count",
            "240",
            "--top-k",
            "10",
            "--objective",
            "return_first",
        ]
    if task == TASK_POSITIONS:
        return [
            sys.executable,
            str(ROOT / "scripts" / "run_quant_real_positions_tushare.py"),
            "--token",
            token,
            "--positions-file",
            str(POSITIONS_FILE),
            "--stock-advice-file",
            str(REPORT_DIR / "stock_advice_latest.json"),
            "--intraday-file",
            str(REPORT_DIR / "intraday_advice_latest.json"),
        ]
    return [
        sys.executable,
        str(ROOT / "scripts" / "run_quant_maturity_review.py"),
    ]


def _launch_background_task(*, title: str, category: str, command: list[str]) -> str:
    task = create_task_record(
        TASKS_DIR,
        title=title,
        category=category,
        command=command,
        workdir=ROOT,
    )
    task_path = str(TASKS_DIR / f"{task['task_id']}.json")
    subprocess.Popen(
        [
            sys.executable,
            str(ROOT / "scripts" / "run_webui_task.py"),
            "--task-file",
            task_path,
        ],
        cwd=ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    st.session_state["ui_last_task_path"] = task_path
    return task_path


def _render_last_task_status() -> None:
    task_path = str(st.session_state.get("ui_last_task_path", "")).strip()
    if not task_path:
        return
    payload = reconcile_task_record(task_path)
    if not payload:
        st.info("最近任务记录不存在。")
        return
    st.markdown("**最近任务状态**")
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("任务 ID", str(payload.get("task_id", "")))
    col2.metric("状态", str(payload.get("status", "")))
    col3.metric("退出码", "-" if payload.get("returncode") is None else str(payload.get("returncode")))
    col4.metric("命令 PID", "-" if payload.get("command_pid") is None else str(payload.get("command_pid")))
    st.dataframe(
        _as_df(
            [
                {
                    "创建时间": str(payload.get("created_at", "")),
                    "开始时间": str(payload.get("started_at", "")),
                    "结束时间": str(payload.get("finished_at", "")),
                    "执行器 PID": str(payload.get("runner_pid", "")),
                    "命令 PID": str(payload.get("command_pid", "")),
                }
            ]
        ),
        width="stretch",
        height=80,
    )
    log_path = str(payload.get("log_path", ""))
    if log_path:
        log_text = load_text_safe(log_path)
        if log_text:
            st.text_area("最近任务日志（末尾）", "\n".join(log_text.splitlines()[-40:]), height=220)


def _as_df(rows: list[dict[str, Any]]) -> Any:
    if pd is None:
        return rows
    frame = pd.DataFrame(rows)
    for column in frame.columns:
        if frame[column].dtype == "object":
            frame[column] = frame[column].map(lambda value: value if isinstance(value, (str, bytes)) or value is None else str(value))
    return frame


def _render_trader_panel(snapshot: dict[str, dict[str, Any]]) -> None:
    st.subheader("执行看板")
    _caption_refresh_time(TRADER_SOURCE_KEYS)
    brief = snapshot.get("today_trade_brief", {}) or {}
    stock = snapshot.get("stock_advice", {}) or {}
    intraday = snapshot.get("intraday", {}) or {}
    summary = brief.get("summary", {}) if isinstance(brief, dict) else {}
    intraday_indicator = _intraday_indicator(snapshot)

    st.markdown("**先看执行约束**")
    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("风险状态", str(summary.get("risk_state", stock.get("risk_state", "-"))))
    col2.metric("新开仓", "允许" if bool(summary.get("allow_new_positions", stock.get("allow_new_positions", False))) else "禁止")
    col3.metric("目标仓位", f"{_to_float(summary.get('target_exposure', stock.get('target_exposure', 0.0))):.0%}")
    col4.metric("硬停机", "是" if bool(summary.get("hard_stop", False)) else "否")
    col5.metric("分钟建议", str(intraday.get("recommendation", "-")))

    st.markdown("**盘中执行指标**")
    in1, in2, in3, in4 = st.columns(4)
    in1.metric("分钟状态", str(intraday_indicator["status"]))
    in2.metric("盘中动作", str(intraday_indicator["action"]))
    in3.metric("建议仓位", f"{intraday_indicator['position_scale']:.0%}")
    in4.metric("信号数量", str(intraday_indicator["signal_count"]))

    st.markdown("**再看下单顺序**")
    final_plan = brief.get("final_execution_plan", []) if isinstance(brief, dict) else []
    if isinstance(final_plan, list) and final_plan:
        st.dataframe(_as_df(_build_execution_rows(final_plan)), width="stretch", height=360)
    else:
        st.info("暂无 final_execution_plan。请先运行主流程补跑（运维中心 → 补跑 → 主流程）。")

    st.caption("这个页面只负责下单执行，不再重复展示盘前/盘后流程性动作。")


def _render_actions_panel(snapshot: dict[str, dict[str, Any]]) -> None:
    st.subheader("今日清单")
    _caption_refresh_time(ACTION_SOURCE_KEYS)
    st.markdown("**按时间顺序执行**")
    pre_open, intraday_rows, post_close = _build_action_stage_rows(snapshot)

    stage1, stage2, stage3 = st.tabs(["盘前", "盘中", "盘后"])
    with stage1:
        st.caption("目标：先确认今天能不能做，再确认能做到什么程度。")
        st.dataframe(_as_df(pre_open), width="stretch", height=240)
    with stage2:
        st.caption("目标：盘中只关注流程动作，不在这里展开完整下单细节。")
        intraday_summary = [
            {"盘中动作": "查看执行看板", "说明": "需要下单时，去“执行看板”按顺序执行 Final Plan"},
            {"盘中动作": "关注分钟信号", "说明": intraday_rows[0]["动作"] if intraday_rows else "-"},
            {"盘中动作": "控制追价与仓位", "说明": "不追高，不突破目标仓位"},
        ]
        st.dataframe(_as_df(intraday_summary), width="stretch", height=220)
    with stage3:
        st.caption("目标：收盘后完成核对、记录和复盘准备。")
        st.dataframe(_as_df(post_close), width="stretch", height=280)

    with st.expander("原始简报参考", expanded=False):
        brief_json = snapshot.get("today_trade_brief", {}) or {}
        brief_md = REPORT_DIR / "today_trade_brief_latest.md"
        if brief_md.exists():
            st.markdown(load_text_safe(brief_md))
        else:
            st.json(brief_json)


def _render_run_panel() -> None:
    st.subheader("人工补跑")
    st.caption("这是运营/研究/排障使用的后台工作台，不是日常交易主入口。")
    st.warning("运行任务可能会刷新 latest 文件。正式使用前，先确认是否会覆盖当前对外展示结果。")

    st.markdown("**任务说明**")
    task_guide = [
        {"任务": "主流程", "预计耗时": "5-20 分钟", "主要输出": "daily_pipeline_latest / daily_guard_latest / stock_advice_latest / intraday_advice_latest", "查看位置": "总览、交易员视图、运行批次", "影响说明": _latest_impact_hint("主流程")},
        {"任务": TASK_STOCK, "预计耗时": "1-5 分钟", "主要输出": "stock_advice_latest.json", "查看位置": "总览、今日操作", "影响说明": _latest_impact_hint(TASK_STOCK)},
        {"任务": TASK_INTRADAY, "预计耗时": "1-3 分钟", "主要输出": "intraday_advice_latest.json", "查看位置": "交易员视图", "影响说明": _latest_impact_hint(TASK_INTRADAY)},
        {"任务": TASK_POSITIONS, "预计耗时": "1-3 分钟", "主要输出": "real_positions_track_latest.json", "查看位置": "总览、持仓配置", "影响说明": _latest_impact_hint(TASK_POSITIONS)},
        {"任务": TASK_MATURITY, "预计耗时": "1-3 分钟", "主要输出": "maturity_review_latest.json", "查看位置": "总览、趋势图表", "影响说明": _latest_impact_hint(TASK_MATURITY)},
    ]
    st.dataframe(_as_df(task_guide), width="stretch", height=220)

    st.markdown("**使用建议**")
    st.info("优先在“任务中心”观察任务状态，在“运行批次”查看主流程结果，在“总览/交易员视图”确认 latest 是否刷新到预期内容。")

    with st.form("run_pipeline_form"):
        col1, col2 = st.columns(2)
        st.session_state["ui_token"] = col1.text_input("Tushare Token", value=str(st.session_state.get("ui_token", "")), type="password")
        st.session_state["ui_objective"] = col2.selectbox("目标", ["return_first", "balanced"], index=0 if st.session_state.get("ui_objective") == "return_first" else 1)
        col3, col4 = st.columns(2)
        st.session_state["ui_start"] = col3.date_input("开始日期", value=st.session_state["ui_start"])
        st.session_state["ui_end"] = col4.date_input("结束日期", value=st.session_state["ui_end"])
        c1, c2, c3 = st.columns(3)
        st.session_state["ui_run_daily_guard"] = c1.checkbox("运行 Daily Guard", value=bool(st.session_state.get("ui_run_daily_guard", True)))
        st.session_state["ui_run_intraday"] = c2.checkbox("运行 Intraday", value=bool(st.session_state.get("ui_run_intraday", True)))
        st.session_state["ui_run_real_positions"] = c3.checkbox("运行 Real Positions", value=bool(st.session_state.get("ui_run_real_positions", True)))
        st.session_state["ui_bootstrap_ashare"] = st.checkbox("启用 A 股补启动", value=bool(st.session_state.get("ui_bootstrap_ashare", False)))
        st.session_state["ui_confirm_pipeline_rerun"] = st.checkbox(
            "我确认本次主流程补跑会刷新 latest 文件，且我愿意覆盖当前展示结果",
            value=bool(st.session_state.get("ui_confirm_pipeline_rerun", False)),
        )
        submitted = st.form_submit_button("后台启动主流程补跑", width="stretch")
    if submitted:
        if not st.session_state.get("ui_confirm_pipeline_rerun", False):
            st.error("请先确认会刷新 latest 文件，再启动主流程补跑。")
        else:
            cmd = _build_pipeline_command()
            task_path = _launch_background_task(title="daily pipeline", category="pipeline", command=cmd)
            st.success(f"已启动后台任务：{task_path}")
            st.info("建议后续查看：后台任务 -> 运行结果 -> 首页总览 / 执行看板")

    st.markdown("**单项补跑**")
    cols = st.columns(4)
    tasks = [TASK_STOCK, TASK_INTRADAY, TASK_POSITIONS, TASK_MATURITY]
    for col, task in zip(cols, tasks):
        if col.button(task, width="stretch"):
            cmd = _build_single_task_command(task)
            task_path = _launch_background_task(title=task, category=task, command=cmd)
            st.success(f"已启动后台任务：{task_path}")
            st.info(_format_task_result_hint(type("TaskStub", (), {"category": task})()))

    st.markdown("**运行模板**")
    templates = load_run_templates(TEMPLATES_FILE)
    template_names = [str(row.get("name", "")) for row in templates]
    selected_name = st.selectbox("选择模板", [""] + template_names, index=0)
    col_a, col_b = st.columns(2)
    template_name = col_a.text_input("模板名", value=str(st.session_state.get("ui_template_name", "")))
    if col_b.button("保存当前模板", width="stretch"):
        upsert_run_template(
            TEMPLATES_FILE,
            {
                "name": template_name,
                "token": st.session_state.get("ui_token", ""),
                "start": st.session_state["ui_start"].isoformat(),
                "end": st.session_state["ui_end"].isoformat(),
                "objective": st.session_state.get("ui_objective", "return_first"),
            },
        )
        st.success("模板已保存。")
    if selected_name:
        selected = next((row for row in templates if str(row.get("name", "")) == selected_name), None)
        if selected and st.button("载入模板", width="stretch"):
            st.session_state["ui_template_name"] = str(selected.get("name", ""))
            st.session_state["ui_token"] = str(selected.get("token", ""))
            st.session_state["ui_start"] = date.fromisoformat(str(selected.get("start", date.today().isoformat())))
            st.session_state["ui_end"] = date.fromisoformat(str(selected.get("end", date.today().isoformat())))
            st.session_state["ui_objective"] = str(selected.get("objective", "return_first"))
            st.rerun()
        if st.button("删除模板", width="stretch"):
            delete_run_template(TEMPLATES_FILE, selected_name)
            st.success("模板已删除。")
            st.rerun()

    _render_last_task_status()


def _render_tasks_panel() -> None:
    st.subheader("任务中心")
    rows = list_task_records(TASKS_DIR, limit=50)
    if not rows:
        st.info("暂无后台任务。任务会在补跑或手动触发后出现在这里。")
        return
    view_rows = [
        {
            "task_id": getattr(row, "task_id", ""),
            "title": getattr(row, "title", ""),
            "category": getattr(row, "category", ""),
            "status": getattr(row, "status", ""),
            "created_at": getattr(row, "created_at", ""),
            "started_at": getattr(row, "started_at", ""),
            "finished_at": getattr(row, "finished_at", ""),
            "command_pid": getattr(row, "command_pid", None),
            "updated_at": getattr(row, "updated_at", ""),
            "returncode": getattr(row, "returncode", None),
            "result_hint": _format_task_result_hint(row),
            "path": getattr(row, "path", ""),
        }
        for row in rows
    ]
    st.dataframe(_as_df(view_rows), width="stretch", height=320)
    latest = rows[0]
    st.markdown("**最新任务去向**")
    st.info(_format_task_result_hint(latest))
    if latest.log_path:
        log_text = load_text_safe(latest.log_path)
        if log_text:
            st.text_area("最新任务日志（末尾）", "\n".join(log_text.splitlines()[-60:]), height=260)


def _render_batches_panel() -> None:
    st.subheader("运行批次")
    st.caption("这里看每次主流程补跑后的结果摘要。普通使用优先看最新批次。")
    rows = list_pipeline_batches(REPORT_DIR, limit=50)
    if not rows:
        st.info("暂无主流程批次。请在运维中心运行补跑任务产生第一批结果。")
        return
    summary_rows = [
        {
            "run_id": row.get("run_id", ""),
            "decision": row.get("decision", ""),
            "有主流程": "是" if row.get("pipeline_path") else "否",
            "有选股建议": "是" if row.get("stock_advice_path") else "否",
            "有分钟分析": "是" if row.get("intraday_path") else "否",
        }
        for row in rows
    ]
    st.dataframe(_as_df(summary_rows), width="stretch", height=320)
    selected = rows[0]
    st.markdown("**最新批次结果入口**")
    st.success(
        f"最新批次 {selected.get('run_id', '-')}，主流程决策 {selected.get('decision', '-')}"
    )
    entry_col1, entry_col2, entry_col3 = st.columns(3)
    entry_col1.metric("主流程结果", "可查看" if selected.get("pipeline_path") else "缺失")
    entry_col2.metric("选股建议", "可查看" if selected.get("stock_advice_path") else "缺失")
    entry_col3.metric("分钟分析", "可查看" if selected.get("intraday_path") else "缺失")
    with st.expander("查看结果文件路径", expanded=False):
        st.code(
            "\n".join(
                [
                    f"pipeline: {selected.get('pipeline_path', '-')}",
                    f"stock_advice: {selected.get('stock_advice_path', '-')}",
                    f"intraday: {selected.get('intraday_path', '-')}",
                    f"daily_guard: {selected.get('daily_guard_path', '-')}",
                    f"batch_dir: {selected.get('batch_dir', '-')}",
                ]
            )
        )
    pipeline_path = str(selected.get("pipeline_path", ""))
    if pipeline_path:
        payload = load_json_safe(pipeline_path)
        summary = {
            "run_id": payload.get("run_id", ""),
            "decision": payload.get("decision", ""),
            "objective": payload.get("objective", ""),
            "final_eval_tag": payload.get("final_eval_tag", ""),
        }
        st.markdown("**主流程摘要**")
        st.json(summary)


def _render_positions_editor() -> None:
    st.subheader("持仓跟踪")
    _caption_refresh_time(POSITIONS_SOURCE_KEYS)
    st.caption("查看持仓收益、编辑持仓信息、保存并重算收益跟踪。")

    # ── 与工作区对齐后，再判断「归档跟踪」是否与当前草稿/落盘一致 ──
    payload = load_positions(POSITIONS_FILE)
    rows = payload.get("positions", []) if isinstance(payload, dict) else []
    template_row = {
        "symbol": "",
        "shares": "",
        "cost_price": "",
        "opened_at": "",
        "stop_loss": "",
        "take_profit_1": "",
        "take_profit_2": "",
        "note": "",
    }
    source_signature = repr(rows)
    if (
        "positions_workbench_rows" not in st.session_state
        or st.session_state.get("positions_workbench_source") != source_signature
    ):
        st.session_state["positions_workbench_rows"] = [
            dict(template_row, **row) for row in rows if isinstance(row, dict)
        ] or [dict(template_row)]
        st.session_state["positions_workbench_source"] = source_signature
        st.session_state["positions_workbench_selected"] = 0
    draft_rows = st.session_state["positions_workbench_rows"]
    if not draft_rows:
        draft_rows.append(dict(template_row))
    selected_index = int(st.session_state.get("positions_workbench_selected", 0))
    selected_index = max(0, min(selected_index, len(draft_rows) - 1))
    st.session_state["positions_workbench_selected"] = selected_index

    track = load_json_safe(REPORT_DIR / "real_positions_track_latest.json")
    stock = load_json_safe(REPORT_DIR / "stock_advice_latest.json")
    tracked_rows_raw = track.get("tracked_positions", []) if isinstance(track, dict) else []
    tracked_list = tracked_rows_raw if isinstance(tracked_rows_raw, list) else []
    current_symbols = _get_position_symbol_set(draft_rows)
    tracked_symbols = _get_position_symbol_set(tracked_list)
    track_is_stale = current_symbols != tracked_symbols

    # ── 只读：上次重算写入的归档（可能与当前左侧维护不一致）──
    if tracked_list:
        with st.expander("最新收益跟踪概览（上次重算归档）", expanded=not track_is_stale):
            if track_is_stale:
                st.warning(
                    "以下内容来自最近一次跟踪文件快照，与您当前在工作区维护的持仓不一致。"
                    " 请勿当作实时盈亏；请先使用下方「保存当前持仓并重新计算」或「仅重新计算收益跟踪」。"
                )
            else:
                st.caption("与当前持仓一致，可作为当前参考。")
            col1, col2, col3, col4 = st.columns(4)
            col1.metric("跟踪日期", str(track.get("asof", "-")))
            col2.metric("总市值", f"{_to_float(track.get('total_market_value', 0.0)):.2f}")
            col3.metric("总盈亏", f"{_to_float(track.get('total_pnl', 0.0)):.2f}")
            col4.metric("风险状态", str(track.get("risk_state", "-")))
            pos_df = [
                {
                    "标的": row.get("symbol", ""),
                    "股数": row.get("shares", ""),
                    "成本": row.get("cost_price", ""),
                    "现价": row.get("current_price", ""),
                    "浮盈亏": row.get("pnl", ""),
                    "浮盈率": row.get("pnl_pct", ""),
                    "动作": row.get("action_text", row.get("action", "")),
                    "分钟信号": (row.get("intraday_confirmation", {}) or {}).get("signal", ""),
                }
                for row in tracked_list
                if isinstance(row, dict)
            ]
            st.dataframe(
                _as_df(pos_df),
                width="stretch",
                height=_dataframe_viewport_height(len(pos_df), min_h=120, max_h=320),
            )
    else:
        st.info('还没有最新的收益跟踪结果。请先在运维中心运行"真实持仓"任务。')

    st.divider()

    # ── 可编辑持仓：指标 ──
    overview1, overview2, overview3, overview4, overview5 = st.columns(5)
    overview1.metric("当前持仓数", len([row for row in draft_rows if str(row.get("symbol", "")).strip()]))
    overview2.metric("最近重算日期", "待重算" if track_is_stale else (str(track.get("asof", "-")) if track else "-"))
    overview3.metric("总市值", "待重算" if track_is_stale else (f"{_to_float(track.get('total_market_value', 0.0)):.2f}" if track else "-"))
    overview4.metric("总盈亏", "待重算" if track_is_stale else (f"{_to_float(track.get('total_pnl', 0.0)):.2f}" if track else "-"))
    overview5.metric("风险状态", str(stock.get("risk_state", track.get("risk_state", "-"))) if (stock or track) else "-")
    if track_is_stale:
        st.warning("当前持仓已经变化，但收益跟踪结果还没刷新。页面里的收益相关信息暂不采用旧结果。")

    def _reset_positions_editor_state() -> None:
        for key in list(st.session_state.keys()):
            k = str(key)
            if k.startswith("positions_editor_") or k == "positions_workbench_picker":
                st.session_state.pop(key, None)

    st.markdown("**1. 当前持仓**")
    left_col, right_col = st.columns([1.1, 1.9])
    with left_col:
        st.caption("先选择要处理的持仓。新增、删除也都在这里完成。")
        labels = []
        for idx, row in enumerate(draft_rows, start=1):
            symbol = str(row.get("symbol", "")).strip() or "未命名持仓"
            shares = str(row.get("shares", "")).strip() or "-"
            labels.append(f"{idx}. {symbol} / {shares} 股")
        new_index = st.selectbox(
            "现有持仓列表",
            options=list(range(len(labels))),
            index=selected_index,
            format_func=lambda idx: labels[idx],
            key="positions_workbench_picker",
        )
        if new_index != selected_index:
            st.session_state["positions_workbench_selected"] = new_index
            _reset_positions_editor_state()
            st.rerun()
        list_rows = _build_positions_overview_rows(draft_rows, track)
        if list_rows:
            st.dataframe(_as_df(list_rows), width="stretch", height=240)
        action_col1, action_col2 = st.columns(2)
        if action_col1.button("新增持仓", width="stretch"):
            draft_rows.append(dict(template_row))
            st.session_state["positions_workbench_selected"] = len(draft_rows) - 1
            _reset_positions_editor_state()
            st.rerun()
        if action_col2.button("删除当前持仓", width="stretch"):
            if len(draft_rows) <= 1:
                draft_rows[0] = dict(template_row)
            else:
                draft_rows.pop(selected_index)
            cleaned_after_delete, delete_errors = _validate_position_rows(draft_rows)
            if delete_errors:
                st.error("删除后持仓数据校验失败，未落盘：\n- " + "\n- ".join(delete_errors))
            else:
                save_positions(POSITIONS_FILE, cleaned_after_delete)
                st.session_state["positions_workbench_rows"] = [
                    dict(template_row, **row) for row in cleaned_after_delete
                ] or [dict(template_row)]
                st.session_state["positions_workbench_source"] = repr(cleaned_after_delete)
            st.session_state["positions_workbench_selected"] = max(0, min(selected_index, len(draft_rows) - 1))
            _reset_positions_editor_state()
            st.rerun()

    with right_col:
        st.caption("只编辑当前选中的这只持仓，避免整页到处录入。")
        current = dict(template_row, **draft_rows[selected_index])
        field_prefix = f"positions_editor_{selected_index}"
        symbol = st.text_input("股票代码", value=str(current.get("symbol", "")), key=f"{field_prefix}_symbol").strip().upper()
        col1, col2 = st.columns(2)
        shares = col1.text_input("持股数量", value=str(current.get("shares", "")), key=f"{field_prefix}_shares").strip()
        cost_price = col2.text_input("成本价", value=str(current.get("cost_price", "")), key=f"{field_prefix}_cost").strip()
        col3, col4 = st.columns(2)
        opened_at = col3.text_input("开仓日期", value=str(current.get("opened_at", "")), key=f"{field_prefix}_opened").strip()
        stop_loss = col4.text_input("止损价", value=str(current.get("stop_loss", "")), key=f"{field_prefix}_stop").strip()
        col5, col6 = st.columns(2)
        tp1 = col5.text_input("止盈1", value=str(current.get("take_profit_1", "")), key=f"{field_prefix}_tp1").strip()
        tp2 = col6.text_input("止盈2", value=str(current.get("take_profit_2", "")), key=f"{field_prefix}_tp2").strip()
        note = st.text_area("备注", value=str(current.get("note", "")), key=f"{field_prefix}_note", height=100).strip()
        edited_row = {
            "symbol": symbol,
            "shares": shares,
            "cost_price": cost_price,
            "opened_at": opened_at,
            "stop_loss": stop_loss,
            "take_profit_1": tp1,
            "take_profit_2": tp2,
            "note": note,
        }
        draft_rows[selected_index] = edited_row
        preview_rows = [dict(row) for row in draft_rows]
        cleaned_preview, validation_errors = _validate_position_rows(preview_rows)
        st.caption(f"当前有效持仓行数：{len(cleaned_preview)}")
        if validation_errors:
            st.error("录入校验未通过：\n- " + "\n- ".join(validation_errors))
        else:
            st.caption("当前持仓草稿已自动更新；点击下方主按钮后才会正式保存并触发重算。")

    st.markdown("**2. 保存并重新计算**")
    save_col, refresh_col = st.columns([3, 2])
    if save_col.button("保存当前持仓并重新计算", width="stretch", type="primary"):
        cleaned, errors = _validate_position_rows(st.session_state["positions_workbench_rows"])
        if errors:
            st.error("保存失败，请先修正这些问题：\n- " + "\n- ".join(errors))
        else:
            save_positions(POSITIONS_FILE, cleaned)
            st.session_state["positions_workbench_rows"] = [dict(template_row, **row) for row in cleaned] or [dict(template_row)]
            st.session_state["positions_workbench_source"] = repr(cleaned)
            cmd = _build_single_task_command(TASK_POSITIONS)
            task_path = _launch_background_task(title=TASK_POSITIONS, category=TASK_POSITIONS, command=cmd)
            st.success(f"真实持仓已保存，并已启动重算：{task_path}")
    if refresh_col.button("仅重新计算收益跟踪", width="stretch"):
        cmd = _build_single_task_command(TASK_POSITIONS)
        task_path = _launch_background_task(title=TASK_POSITIONS, category=TASK_POSITIONS, command=cmd)
        st.success(f"已启动后台任务：{task_path}")

    with st.expander("查看最新收益跟踪", expanded=False):
        _render_real_positions_tracking_for(st.session_state["positions_workbench_rows"])

    with st.expander("辅助工具：根据成交记录回推持仓", expanded=False):
        st.caption("这不是主入口，只在你更习惯维护真实成交流水时使用。")
        trade_rows = load_trade_records(TRADE_RECORDS_FILE)
        if not trade_rows:
            trade_rows = [
                {
                    "trade_date": "",
                    "symbol": "",
                    "side": "BUY",
                    "shares": "",
                    "price": "",
                    "fee": "",
                    "note": "",
                }
            ]
            st.info("当前还没有成交记录。请录入真实买卖流水。")
        if pd is not None:
            edited_trades = st.data_editor(pd.DataFrame(trade_rows), width="stretch", num_rows="dynamic")
            normalized_trades = edited_trades.fillna("").to_dict(orient="records")
        else:
            st.dataframe(trade_rows, width="stretch")
            normalized_trades = trade_rows
        cleaned_trades, trade_errors = _validate_trade_records(normalized_trades)
        st.caption(f"当前有效成交记录数：{len(cleaned_trades)}")
        if trade_errors:
            st.error("成交记录校验未通过：\n- " + "\n- ".join(trade_errors))
        positions_preview, derive_errors, derive_summary = _derive_positions_from_trade_records(cleaned_trades)
        aux1, aux2 = st.columns(2)
        aux1.metric("回推持仓数", int(derive_summary.get("position_count", 0)))
        aux2.metric("已实现盈亏", f"{float(derive_summary.get('realized_pnl', 0.0)):.2f}")
        if positions_preview:
            st.dataframe(_as_df(positions_preview), width="stretch", height=220)
        if derive_errors:
            st.error("回推持仓失败：\n- " + "\n- ".join(derive_errors))
        if st.button("按成交记录覆盖当前持仓并重新计算", width="stretch"):
            cleaned, errors = _validate_trade_records(normalized_trades)
            derived_positions, derive_errors, _ = _derive_positions_from_trade_records(cleaned)
            if errors or derive_errors:
                st.error("更新持仓失败，请先修正成交记录。")
            else:
                save_trade_records(TRADE_RECORDS_FILE, cleaned)
                save_positions(POSITIONS_FILE, derived_positions)
                cmd = _build_single_task_command(TASK_POSITIONS)
                task_path = _launch_background_task(title=TASK_POSITIONS, category=TASK_POSITIONS, command=cmd)
                st.success(f"已按成交记录更新持仓，并已启动重算：{task_path}")

    with st.expander("高级：信号调整", expanded=False):
        st.caption("这部分不是主入口，只用于人工覆盖建议。")
        override_rows = _build_signal_override_rows(build_latest_snapshot(REPORT_DIR))
        if not override_rows:
            st.info("当前没有可调整的执行清单。请先刷新主流程数据。")
        else:
            if pd is not None:
                edited_override = st.data_editor(pd.DataFrame(override_rows), width="stretch", num_rows="fixed")
                override_normalized = edited_override.fillna("").to_dict(orient="records")
            else:
                st.dataframe(override_rows, width="stretch")
                override_normalized = override_rows
            col_save, col_clear = st.columns(2)
            if col_save.button("保存信号调整", width="stretch"):
                save_signal_overrides(SIGNAL_OVERRIDES_FILE, _clean_signal_override_rows(override_normalized))
                st.success("信号调整已保存。")
            if col_clear.button("清空全部信号调整", width="stretch"):
                save_signal_overrides(SIGNAL_OVERRIDES_FILE, [])
                st.success("已清空全部人工信号调整。")
                st.rerun()


def _render_rebalance_plan_page(snapshot: dict[str, dict[str, Any]]) -> None:
    st.subheader("调仓计划")
    _caption_refresh_time(POSITIONS_SOURCE_KEYS)
    st.caption("生成建议清单，不自动写成交记录，也不修改真实持仓。")

    current_rows_raw, _from_workbench = _get_effective_positions_rows()
    current_rows, errors = _validate_position_rows(current_rows_raw if isinstance(current_rows_raw, list) else [])
    if errors:
        st.error("当前持仓文件校验未通过，请先到“持仓跟踪”修正：\n- " + "\n- ".join(errors))
        return

    track = snapshot.get("real_positions", {}) or {}
    tracked_symbols = _get_position_symbol_set(
        track.get("tracked_positions", []) if isinstance(track, dict) else []
    )
    current_symbols = _get_position_symbol_set(current_rows)
    if current_symbols != tracked_symbols:
        st.warning("当前持仓和最新收益跟踪不一致，建议先在“持仓跟踪”里重新计算。")

    total_market_value = _to_float(track.get("total_market_value", 0.0))
    default_account_total = max(total_market_value, 0.0)
    cfg1, cfg2, cfg3, cfg4 = st.columns(4)
    account_total = cfg1.number_input(
        "账户总资产",
        min_value=0.0,
        value=float(default_account_total),
        step=10000.0,
        help="为 0 时退回使用最新持仓总市值。",
    )
    available_cash = cfg2.number_input(
        "可用现金",
        min_value=0.0,
        value=0.0,
        step=10000.0,
        help="为 0 时不按现金约束压缩买入建议。",
    )
    max_single_buy = cfg3.number_input(
        "单票买入上限",
        min_value=0.0,
        value=0.0,
        step=5000.0,
        help="为 0 时不限制单票买入金额。",
    )
    min_trade = cfg4.number_input(
        "最小调仓金额",
        min_value=0.0,
        value=1000.0,
        step=500.0,
    )

    plan = _build_rebalance_plan(
        current_rows=current_rows,
        snapshot=snapshot,
        account_total=float(account_total),
        available_cash=None if float(available_cash) <= 0 else float(available_cash),
        max_single_buy_value=float(max_single_buy),
        min_trade_value=float(min_trade),
    )
    summary = plan.get("summary", {})
    rows = plan.get("rows", [])

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("账户总资产", f"{_to_float(summary.get('account_total')):.2f}")
    k2.metric("目标仓位", f"{_to_float(summary.get('target_exposure')):.0%}")
    k3.metric("预计买入", f"{_to_float(summary.get('buy_value_total')):.2f}")
    k4.metric("预计卖出", f"{_to_float(summary.get('sell_value_total')):.2f}")
    k5.metric("净资金需求", f"{_to_float(summary.get('net_cash_need')):.2f}")

    if bool(summary.get("block_new_positions")):
        st.warning("当前风控或盘中动作限制新增买入，调仓计划只保留持有、观察、减仓或卖出建议。")
    else:
        st.success("当前允许生成新增买入建议。")

    if rows:
        st.dataframe(
            _as_df(rows),
            width="stretch",
            height=_dataframe_viewport_height(len(rows), min_h=220, max_h=520),
        )
    else:
        st.info("暂无可生成的调仓建议。请先维护真实持仓或刷新选股建议。")


def _render_charts_panel() -> None:
    st.subheader("趋势图表")
    bundle = load_chart_bundle(REPORT_DIR)
    pipeline_rows = load_pipeline_history(REPORT_DIR)
    insights = build_trend_insights(bundle, pipeline_rows)
    for row in insights:
        st.write("- " + row)
    if pd is not None and pipeline_rows:
        frame = pd.DataFrame(pipeline_rows)
        for metric in ("annual_return", "sharpe", "max_drawdown"):
            if metric in frame.columns:
                chart = frame[["run_id", metric]].set_index("run_id")
                st.line_chart(chart)


def _render_compare_panel() -> None:
    st.subheader("结果对比")
    st.caption("高级功能：用于复盘不同批次差异，不是日常查看主入口。")
    batches = list_pipeline_batches(REPORT_DIR, limit=100)
    options = {row["run_id"]: row["pipeline_path"] for row in batches if row.get("pipeline_path")}
    run_ids = list(options.keys())
    if len(run_ids) < 2:
        st.info("至少需要两个批次才能对比。")
        return
    left_id = st.selectbox("左侧批次", run_ids, index=0)
    right_id = st.selectbox("右侧批次", run_ids, index=1 if len(run_ids) > 1 else 0)
    left_path = options[left_id]
    right_path = options[right_id]
    st.markdown("**核心指标对比**")
    st.dataframe(_as_df(build_focus_compare_table(left_path, right_path)), width="stretch")
    st.markdown("**完整字段对比**")
    st.dataframe(_as_df(build_compare_table(left_path, right_path)), width="stretch", height=320)


def _render_history_panel() -> None:
    st.subheader("历史管理")
    st.caption("高级功能：用于清理和排查历史文件，普通用户通常不需要进入。")
    entries = list_history_entries(REPORT_DIR, limit=200)
    if not entries:
        st.info("暂无历史文件。")
        return
    view_rows = [
        {
            "category": row.category,
            "name": row.name,
            "modified_at": row.modified_at,
            "size_bytes": row.size_bytes,
            "path": row.path,
        }
        for row in entries
    ]
    st.dataframe(_as_df(view_rows), width="stretch", height=320)
    selected_path = st.selectbox("选择删除目标", [""] + [row.path for row in entries])
    if selected_path and st.button("删除所选历史文件", width="stretch"):
        ok = delete_history_path(selected_path)
        if ok:
            st.success("已删除。")
            st.rerun()
        st.error("删除失败。")


def _render_advanced_panel() -> None:
    st.subheader("高级工具")
    st.caption("这里放复盘、对比和历史维护功能。普通使用通常不需要进入。")
    tab1, tab2, tab3 = st.tabs(["趋势复盘", "批次对比", "历史维护"])
    with tab1:
        _render_charts_panel()
    with tab2:
        _render_compare_panel()
    with tab3:
        _render_history_panel()


def _fmt_pct_text(value: Any) -> str:
    num = _to_float(value, default=0.0)
    return f"{num * 100:.2f}%"


def _render_ai_panel() -> None:
    """AI 分析：展示本地生成的量化结果分析报告，并支持触发新分析。"""
    st.subheader("🤖 AI 分析")

    REPORTS_DIR = ROOT / "reports" / "quant_mvp"
    SCRIPTS_DIR = Path(_SCRIPTS_DIR)
    latest_file = REPORTS_DIR / "copilot_analysis_latest.md"
    latest_context_file = REPORTS_DIR / "copilot_analysis_context_latest.json"
    pending_switch_to_latest = bool(st.session_state.pop("ai_force_latest", False))

    def _load_ai_meta(path: Path) -> dict[str, str]:
        context_file = latest_context_file
        match = re.fullmatch(r"copilot_analysis_(\d{8})\.md", path.name)
        if match:
            dated_context = REPORTS_DIR / f"copilot_analysis_context_{match.group(1)}.json"
            if dated_context.exists():
                context_file = dated_context
        if not context_file.exists():
            return {}
        payload = load_json_safe(context_file)
        refresh = payload.get("report_refresh", {}) if isinstance(payload.get("report_refresh"), dict) else {}
        section_times = payload.get("section_update_times", {}) if isinstance(payload.get("section_update_times"), dict) else {}
        updated_sections = refresh.get("updated_sections", [])
        engine = payload.get("analysis_engine", {}) if isinstance(payload.get("analysis_engine"), dict) else {}
        return {
            "trigger": str(refresh.get("trigger_label", "") or ""),
            "scope": str(refresh.get("scope", "") or ""),
            "sections": "、".join(str(x) for x in updated_sections) if isinstance(updated_sections, list) else "",
            "updated_at": str(refresh.get("updated_at", "") or ""),
            "engine": str(engine.get("label", "") or ""),
            "engine_note": str(engine.get("note", "") or ""),
            "summary_time": str(section_times.get("执行摘要", "") or ""),
            "positions_time": str(section_times.get("真实持仓分析", "") or ""),
            "risk_time": str(section_times.get("环境与风险", "") or ""),
            "watchlist_time": str(section_times.get("候选与观察名单", "") or ""),
        }

    # 按日期选历史报告
    history_files = sorted(REPORTS_DIR.glob("copilot_analysis_2*.md"), reverse=True)
    history_dates = [f.stem.replace("copilot_analysis_", "") for f in history_files]
    select_options = ["最新"] + (history_dates if history_dates else ["(无历史报告)"])

    col_sel, col_run = st.columns([4, 1])
    with col_sel:
        if pending_switch_to_latest:
            st.session_state["ai_date_select"] = "最新"
        selected_date = st.selectbox(
            "日期",
            options=select_options,
            index=0,
            key="ai_date_select",
        )
    with col_run:
        st.write("")
        run_now = st.button("生成", key="ai_run_btn", help="生成最新分析")

    # 触发新分析
    if run_now:
        with st.spinner("正在生成分析报告，请稍候（约 2 分钟）..."):
            import subprocess
            script = SCRIPTS_DIR / "run_copilot_analysis.sh"
            result = subprocess.run(
                ["bash", str(script)],
                capture_output=True, text=True, timeout=180
            )
        if result.returncode == 0:
            st.session_state["ai_force_latest"] = True
            st.success("分析完成")
            st.rerun()
        else:
            st.error(f"分析失败（exit={result.returncode}）")
            st.code(result.stderr[-1000:] if result.stderr else result.stdout[-1000:])

    # 读取并展示报告
    if selected_date == "最新":
        report_file = latest_file
    elif history_dates and selected_date != "(无历史报告)":
        report_file = REPORTS_DIR / f"copilot_analysis_{selected_date}.md"
    else:
        report_file = latest_file

    if report_file.exists():
        mtime = datetime.fromtimestamp(report_file.stat().st_mtime, tz=DISPLAY_TZ).strftime("%Y-%m-%d %H:%M:%S")
        st.caption(f"更新时间：{mtime}")
        content = report_file.read_text(encoding="utf-8")
        st.markdown(content)
    else:
        st.info("暂无分析报告，点击“生成”。")


def _render_cron_panel() -> None:
    """调度运维：展示各 cron 任务的今日执行健康状况。"""
    st.subheader("🕐 调度任务健康检查")

    col_date, col_btn = st.columns([3, 1])
    check_date: date = col_date.date_input(  # type: ignore[assignment]
        "检查日期", value=date.today(), max_value=date.today()
    )
    col_btn.write("")  # 垂直对齐
    col_btn.button("🔄 刷新", key="cron_refresh")

    # 动态导入健康检查逻辑（scripts 目录已加入 sys.path）
    try:
        import importlib
        import run_cron_health_check as _hc
        importlib.reload(_hc)  # 开发期每次刷新都重新加载
    except ImportError:
        st.error("找不到 scripts/run_cron_health_check.py，请确认文件存在。")
        return

    config_path = ROOT / "config" / "cron_schedule.conf"
    if not config_path.exists():
        st.error(f"配置文件不存在：{config_path}")
        return

    jobs = _hc.load_config(config_path)
    if not jobs:
        st.warning("config/cron_schedule.conf 中没有启用的任务。")
        return

    results = [_hc.check_job(j["name"], j["script"], j["cron"], check_date) for j in jobs]

    # ── 汇总指标 ─────────────────────────────────────────────
    ok_cnt   = sum(1 for r in results if r["status"] in ("OK", "SKIP"))
    fail_cnt = sum(1 for r in results if r["status"] in ("FAIL", "MISSED", "RUNNING"))
    ns_cnt   = sum(1 for r in results if r["status"] == "NOT_SCHEDULED")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("✅ 正常", ok_cnt)
    m2.metric("❌ 异常", fail_cnt, delta=None if fail_cnt == 0 else f"-{fail_cnt}", delta_color="inverse")
    m3.metric("🔄 运行中", sum(1 for r in results if r["status"] == "RUNNING"))
    m4.metric("── 未排期", ns_cnt)

    st.divider()

    # ── 状态着色映射 ──────────────────────────────────────────
    _STATUS_COLOR = {
        "OK":            "#d4edda",  # 绿
        "SKIP":          "#d1ecf1",  # 蓝
        "FAIL":          "#f8d7da",  # 红
        "MISSED":        "#f8d7da",  # 红
        "RUNNING":       "#fff3cd",  # 黄
        "NOT_SCHEDULED": "#f5f5f5",  # 灰
        "SPECIAL":       "#e2e3e5",
        "UNKNOWN":       "#f8d7da",
    }
    _STATUS_ICON = {
        "OK":            "✅ OK",
        "SKIP":          "⏭ SKIP",
        "FAIL":          "❌ FAIL",
        "MISSED":        "🔴 MISSED",
        "RUNNING":       "🔄 RUNNING",
        "NOT_SCHEDULED": "── 未排期",
        "SPECIAL":       "ℹ️  特殊",
        "UNKNOWN":       "❓ 未知",
    }

    # ── 逐行渲染（用 st.container + columns 实现彩色行）────────
    hdr = st.columns([3, 2, 3, 2, 1, 4])
    for col, label in zip(hdr, ["任务名称", "Cron 表达式", "状态", "运行时间", "次数", "说明"]):
        col.markdown(f"**{label}**")
    st.markdown("<hr style='margin:4px 0'>", unsafe_allow_html=True)

    for r in results:
        color = _STATUS_COLOR.get(r["status"], "#fff")
        icon_label = _STATUS_ICON.get(r["status"], r["status"])
        run_time = r["run_time"] or "—"
        count = str(r["count"]) if r["count"] else "—"

        row_html = (
            f"<div style='background:{color};padding:4px 8px;border-radius:4px;"
            f"margin-bottom:2px;display:flex;align-items:center;gap:8px'>"
            f"<span style='min-width:160px;font-weight:500'>{escape(r['name'])}</span>"
            f"<span style='min-width:140px;font-family:monospace;font-size:0.85em'>{escape(r['cron'])}</span>"
            f"<span style='min-width:130px'>{icon_label}</span>"
            f"<span style='min-width:80px'>{run_time}</span>"
            f"<span style='min-width:30px'>{count}</span>"
            f"<span style='color:#555;font-size:0.9em'>{escape(r['detail'])}</span>"
            f"</div>"
        )
        st.markdown(row_html, unsafe_allow_html=True)

    # ── 最新日志快速查看 ──────────────────────────────────────
    st.divider()
    with st.expander("📄 查看最新日志（health_check_latest.log）"):
        latest_log = ROOT / "reports" / "quant_mvp" / "cron" / "health_check_latest.log"
        if latest_log.exists():
            st.code(latest_log.read_text(encoding="utf-8", errors="replace")[-4000:], language="")
        else:
            st.info("尚无 health_check 日志（首次运行需等待 17:30 cron 触发）。")

    # ── 配置预览 ──────────────────────────────────────────────
    with st.expander("⚙️ 当前调度配置（config/cron_schedule.conf）"):
        st.code(config_path.read_text(encoding="utf-8"), language="ini")


PAGE_OPTIONS: list[tuple[str, str]] = [
    ("dashboard", TAB_TODAY),
    ("positions", TAB_POSITIONS),
    ("rebalance", TAB_REBALANCE),
    ("ai", TAB_AI),
    ("ops", TAB_OPS),
]
PAGE_LABEL_BY_KEY = dict(PAGE_OPTIONS)


def _navigate_to_page(page_key: str) -> None:
    if page_key not in PAGE_LABEL_BY_KEY:
        return
    st.session_state["ui_pending_page"] = page_key
    st.rerun()


def main() -> None:
    st.set_page_config(page_title="A股量化操盘工作台", layout="wide", initial_sidebar_state="collapsed")
    _ensure_ui_state()
    _ensure_cockpit_css()
    snapshot = build_latest_snapshot(REPORT_DIR)
    refresh_bar = _format_data_refresh_time(_source_paths(OVERVIEW_SOURCE_KEYS))

    head_l, head_r = st.columns([2.05, 0.95])
    with head_l:
        st.title("A股量化操盘工作台")
    with head_r:
        st.markdown(
            '<div style="text-align:right;padding-top:8px;line-height:1.35;color:#64748b;font-size:0.82rem">'
            "数据更新时间<br>"
            f'<span style="color:#334155;font-weight:600;font-variant-numeric:tabular-nums">{escape(refresh_bar)}</span>'
            "</div>",
            unsafe_allow_html=True,
        )

    page_keys = [opt[0] for opt in PAGE_OPTIONS]
    page_labels = [opt[1] for opt in PAGE_OPTIONS]
    pending_key = str(st.session_state.get("ui_pending_page", "") or "")
    if pending_key in page_keys:
        st.session_state["ui_active_page"] = pending_key
        st.session_state["ui_nav_radio"] = PAGE_LABEL_BY_KEY[pending_key]
    st.session_state["ui_pending_page"] = ""
    active_key = str(st.session_state.get("ui_active_page", "dashboard"))
    if active_key not in page_keys:
        active_key = "dashboard"
        st.session_state["ui_active_page"] = active_key
    active_label = st.radio(
        "导航",
        options=page_labels,
        index=page_keys.index(active_key),
        horizontal=True,
        label_visibility="collapsed",
        key="ui_nav_radio",
    )
    selected_key = page_keys[page_labels.index(active_label)]
    if selected_key != active_key:
        st.session_state.ui_active_page = selected_key
        st.rerun()

    st.caption("量化操盘工作台：首页聚合持仓/调仓/候选/AI分析/运维，点击各区域按钮可直接跳转。")
    st.divider()

    if selected_key == "dashboard":
        _render_dashboard_panel(snapshot)
    elif selected_key == "positions":
        _render_positions_editor()
    elif selected_key == "rebalance":
        _render_rebalance_plan_page(snapshot)
    elif selected_key == "ai":
        _render_ai_panel()
    elif selected_key == "ops":
        _render_ops_tools()


if __name__ == "__main__":
    main()
