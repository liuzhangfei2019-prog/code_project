#!/usr/bin/env python3
"""Build structured context for copilot analysis from latest quant outputs."""

from __future__ import annotations

import argparse
import json
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any


def _load_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"failed to load json: {path} ({exc})") from exc
    if not isinstance(payload, dict):
        raise RuntimeError(f"json root is not object: {path}")
    return payload


def _latest_pipeline_summary(report_dir: Path) -> Path:
    latest = report_dir / "daily_pipeline_latest" / "pipeline_summary.json"
    if latest.exists():
        return latest

    candidates: list[Path] = []
    for path in report_dir.glob("daily_pipeline_*/pipeline_summary.json"):
        suffix = path.parent.name.removeprefix("daily_pipeline_")
        if re.fullmatch(r"\d{8}_\d{6}", suffix):
            candidates.append(path)
    candidates.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    if not candidates:
        raise RuntimeError("missing daily pipeline summary")
    return candidates[0]


def _date_part(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text:
        return ""
    if "T" in text:
        return text.split("T", 1)[0]
    if " " in text:
        return text.split(" ", 1)[0]
    return text


def _parse_date(value: str) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _fmt_mtime(path: Path) -> str:
    if not path.exists():
        return ""
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S")


def _refresh_plan(trigger: str) -> dict[str, Any]:
    mapping: dict[str, dict[str, Any]] = {
        "daily_pipeline": {
            "scope": "全量刷新",
            "label": "主流程",
            "sections": ["整篇报告"],
        },
        "daily_guard": {
            "scope": "局部刷新",
            "label": "日常风控",
            "sections": ["执行摘要", "环境与风险"],
        },
        "stock_advice": {
            "scope": "局部刷新",
            "label": "选股建议",
            "sections": ["执行摘要", "候选与观察名单"],
        },
        "intraday": {
            "scope": "局部刷新",
            "label": "分钟级信号",
            "sections": ["候选与观察名单"],
        },
        "real_positions": {
            "scope": "局部刷新",
            "label": "真实持仓",
            "sections": ["真实持仓分析"],
        },
        "manual": {
            "scope": "手动刷新",
            "label": "手动刷新",
            "sections": ["整篇报告"],
        },
    }
    return mapping.get(trigger, {"scope": "手动刷新", "label": trigger or "unknown", "sections": ["整篇报告"]})


def _pick_effective_eval(pipeline: dict[str, Any]) -> dict[str, Any]:
    final_tag = str(pipeline.get("final_eval_tag", "") or "").strip()
    for key in ("correction_eval", "fallback_eval", "initial_eval"):
        payload = pipeline.get(key)
        if isinstance(payload, dict) and str(payload.get("tag", "") or "").strip() == final_tag:
            return payload
    for key in ("correction_eval", "fallback_eval", "initial_eval"):
        payload = pipeline.get(key)
        if isinstance(payload, dict):
            return payload
    return {}


def _holding_symbol_set(rows: Any) -> set[str]:
    if not isinstance(rows, list):
        return set()
    result: set[str] = set()
    for row in rows:
        if isinstance(row, dict):
            symbol = str(row.get("symbol", "") or "").strip()
            if symbol:
                result.add(symbol)
    return result


def _validate_context(
    pipeline: dict[str, Any],
    guard: dict[str, Any],
    advice: dict[str, Any],
    intraday: dict[str, Any],
    real_positions: dict[str, Any],
    today_brief: dict[str, Any],
) -> list[str]:
    errors: list[str] = []

    advice_asof = _date_part(advice.get("asof"))
    real_asof = _date_part(real_positions.get("asof"))
    brief_summary = today_brief.get("summary", {}) if isinstance(today_brief.get("summary"), dict) else {}
    recap_date = _date_part(today_brief.get("date")) or _date_part(brief_summary.get("generated_at"))
    intraday_date = _date_part(intraday.get("generated_at"))
    pipeline_end = _date_part(((pipeline.get("eval_universe") or {}) if isinstance(pipeline.get("eval_universe"), dict) else {}).get("window_end"))

    if not advice_asof:
        errors.append("stock_advice_latest.json missing asof")
    if not real_asof:
        errors.append("real_positions_track_latest.json missing asof")
    if not recap_date and not _date_part(brief_summary.get("generated_at")):
        errors.append("today_trade_brief_latest.json missing date/summary.generated_at")
    if not pipeline_end:
        errors.append("pipeline_summary.json missing eval_universe.window_end")

    pipeline_dt = _parse_date(pipeline_end)
    advice_dt = _parse_date(advice_asof)
    real_dt = _parse_date(real_asof)
    intraday_dt = _parse_date(intraday_date)
    recap_dt = _parse_date(recap_date)

    if pipeline_dt and advice_dt and advice_dt > pipeline_dt:
        errors.append(
            "stock_advice_latest.json asof is later than pipeline window_end: "
            f"advice={advice_asof}, pipeline={pipeline_end}"
        )
    if pipeline_dt and intraday_dt and intraday_dt < pipeline_dt:
        errors.append(
            "intraday_advice_latest.json generated_at is earlier than pipeline window_end: "
            f"intraday={intraday_date}, pipeline={pipeline_end}"
        )
    if pipeline_dt and recap_dt and recap_dt < pipeline_dt:
        errors.append(
            "today_trade_brief_latest.json generated date is earlier than pipeline window_end: "
            f"brief={recap_date}, pipeline={pipeline_end}"
        )

    guard_state = str(guard.get("summary", {}).get("risk_state", "") or "") if isinstance(guard.get("summary"), dict) else ""
    advice_state = str(advice.get("risk_state", "") or "")
    intraday_state = str(intraday.get("risk_state", "") or "")
    brief_state = str(brief_summary.get("risk_state", "") or "")
    states = {item for item in (guard_state, advice_state, intraday_state, brief_state) if item}
    if len(states) > 1:
        errors.append(f"risk_state mismatch across latest files: {sorted(states)}")

    top_signals = intraday.get("top_signals")
    if not isinstance(top_signals, list) or not top_signals:
        errors.append("intraday_advice_latest.json missing top_signals")

    tracked_positions = real_positions.get("tracked_positions")
    if not isinstance(tracked_positions, list):
        errors.append("real_positions_track_latest.json missing tracked_positions")

    return errors


def _collect_context_warnings(
    pipeline: dict[str, Any],
    advice: dict[str, Any],
    intraday: dict[str, Any],
    real_positions: dict[str, Any],
    today_brief: dict[str, Any],
) -> list[str]:
    warnings: list[str] = []

    advice_asof = _date_part(advice.get("asof"))
    real_asof = _date_part(real_positions.get("asof"))
    brief_summary = today_brief.get("summary", {}) if isinstance(today_brief.get("summary"), dict) else {}
    recap_date = _date_part(today_brief.get("date")) or _date_part(brief_summary.get("generated_at"))
    intraday_date = _date_part(intraday.get("generated_at"))
    pipeline_end = _date_part(((pipeline.get("eval_universe") or {}) if isinstance(pipeline.get("eval_universe"), dict) else {}).get("window_end"))

    pipeline_dt = _parse_date(pipeline_end)
    advice_dt = _parse_date(advice_asof)
    real_dt = _parse_date(real_asof)
    intraday_dt = _parse_date(intraday_date)
    recap_dt = _parse_date(recap_date)

    if pipeline_dt and advice_dt and advice_dt < pipeline_dt:
        warnings.append(
            "stock_advice_latest.json is stale versus pipeline window_end: "
            f"advice={advice_asof}, pipeline={pipeline_end}"
        )
    if pipeline_dt and real_dt and real_dt < pipeline_dt:
        warnings.append(
            "real_positions_track_latest.json is stale versus pipeline window_end: "
            f"real_positions={real_asof}, pipeline={pipeline_end}"
        )
    if pipeline_dt and intraday_dt and intraday_dt > pipeline_dt:
        warnings.append(
            "intraday_advice_latest.json is newer than daily pipeline window_end: "
            f"intraday={intraday_date}, pipeline={pipeline_end}"
        )
    if pipeline_dt and recap_dt and recap_dt > pipeline_dt:
        warnings.append(
            "today_trade_brief_latest.json is newer than daily pipeline window_end: "
            f"brief={recap_date}, pipeline={pipeline_end}"
        )

    return warnings


def _round_pct(value: Any) -> float | None:
    if not isinstance(value, (int, float)):
        return None
    return round(float(value) * 100.0, 2)


def _build_context(
    report_dir: Path,
    pipeline_path: Path,
    pipeline: dict[str, Any],
    guard: dict[str, Any],
    advice: dict[str, Any],
    intraday: dict[str, Any],
    real_positions: dict[str, Any],
    today_brief: dict[str, Any],
    trigger: str,
    warnings: list[str],
) -> dict[str, Any]:
    effective_eval = _pick_effective_eval(pipeline)
    single = effective_eval.get("single", {}) if isinstance(effective_eval.get("single"), dict) else {}
    guard_summary = guard.get("summary", {}) if isinstance(guard.get("summary"), dict) else {}
    brief_summary = today_brief.get("summary", {}) if isinstance(today_brief.get("summary"), dict) else {}
    intraday_decision = intraday.get("intraday_decision", {}) if isinstance(intraday.get("intraday_decision"), dict) else {}
    intraday_pipeline_context = (
        intraday.get("pipeline_context", {}) if isinstance(intraday.get("pipeline_context"), dict) else {}
    )
    pipeline_window = (pipeline.get("eval_universe") or {}) if isinstance(pipeline.get("eval_universe"), dict) else {}
    source_dates = {
        "pipeline_window_end": _date_part(pipeline_window.get("window_end")),
        "daily_guard_period_end": _date_part(guard_summary.get("period_end")),
        "stock_advice_asof": _date_part(advice.get("asof")),
        "today_trade_brief_generated_date": _date_part(today_brief.get("date")) or _date_part(brief_summary.get("generated_at")),
        "intraday_generated_date": _date_part(intraday.get("generated_at")),
        "real_positions_asof": _date_part(real_positions.get("asof")),
    }
    refresh_plan = _refresh_plan(trigger)
    guard_path = report_dir / "daily_guard_latest.json"
    advice_path = report_dir / "stock_advice_latest.json"
    intraday_path = report_dir / "intraday_advice_latest.json"
    real_positions_path = report_dir / "real_positions_track_latest.json"
    today_brief_path = report_dir / "today_trade_brief_latest.json"

    context: dict[str, Any] = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "data_asof": source_dates["real_positions_asof"] or source_dates["intraday_generated_date"] or source_dates["stock_advice_asof"],
        "source_dates": source_dates,
        "source_date_policy": "允许日线/选股使用 T-1 稳定口径，盘中/真实持仓使用 T 当日口径；报告必须显式说明该组合。",
        "context_warnings": warnings,
        "report_dir": str(report_dir),
        "report_refresh": {
            "trigger": trigger,
            "trigger_label": refresh_plan["label"],
            "scope": refresh_plan["scope"],
            "updated_sections": refresh_plan["sections"],
            "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        },
        "sources": {
            "pipeline_summary": str(pipeline_path),
            "daily_guard_latest": str(guard_path),
            "stock_advice_latest": str(advice_path),
            "intraday_advice_latest": str(intraday_path),
            "real_positions_track_latest": str(real_positions_path),
            "today_trade_brief_latest": str(today_brief_path),
        },
        "section_update_times": {
            "执行摘要": max(filter(None, [_fmt_mtime(pipeline_path), _fmt_mtime(guard_path), _fmt_mtime(advice_path)]), default=""),
            "真实持仓分析": _fmt_mtime(real_positions_path),
            "环境与风险": _fmt_mtime(guard_path),
            "候选与观察名单": max(filter(None, [_fmt_mtime(intraday_path), _fmt_mtime(today_brief_path), _fmt_mtime(advice_path)]), default=""),
        },
        "pipeline": {
            "run_id": pipeline.get("run_id"),
            "decision": pipeline.get("decision"),
            "final_eval_tag": pipeline.get("final_eval_tag"),
            "annual_return_pct": _round_pct(single.get("annual_return")),
            "max_drawdown_pct": _round_pct(single.get("max_drawdown")),
            "sharpe": round(float(single.get("sharpe", 0.0) or 0.0), 3) if single else None,
            "universe_count": pipeline_window.get("count"),
            "window_start": pipeline_window.get("window_start"),
            "window_end": pipeline_window.get("window_end"),
        },
        "guard": {
            "risk_state": guard_summary.get("risk_state"),
            "recommendation": guard_summary.get("recommendation"),
            "annual_return_pct": _round_pct(guard_summary.get("annual_return")),
            "max_drawdown_pct": _round_pct(guard_summary.get("max_drawdown")),
            "sharpe": round(float(guard_summary.get("sharpe", 0.0) or 0.0), 3) if guard_summary else None,
            "recent_sharpe": round(float(guard_summary.get("recent_sharpe", 0.0) or 0.0), 3) if guard_summary else None,
            "recent_drawdown_pct": _round_pct(guard_summary.get("recent_drawdown")),
        },
        "execution_gate": {
            "allow_new_positions": advice.get("allow_new_positions"),
            "target_exposure": advice.get("target_exposure"),
            "freeze_until": brief_summary.get("freeze_until"),
        },
        "real_positions": {
            "asof": real_positions.get("asof"),
            "total_market_value": real_positions.get("total_market_value"),
            "total_pnl": real_positions.get("total_pnl"),
            "tracked_positions": real_positions.get("tracked_positions", []),
        },
        "intraday": {
            "generated_at": intraday.get("generated_at"),
            "frequency": intraday.get("frequency"),
            "count": intraday.get("count"),
            "decision": intraday_decision,
            "pipeline_context": intraday_pipeline_context,
            "top_signals": intraday.get("top_signals", [])[:10] if isinstance(intraday.get("top_signals"), list) else [],
        },
        "today_trade_brief": {
            "intraday_decision": today_brief.get("intraday_decision", {}),
            "intraday_pipeline_context": today_brief.get("intraday_pipeline_context", {}),
            "top_watchlist_symbols": today_brief.get("top_watchlist_symbols", []),
            "final_execution_plan": today_brief.get("final_execution_plan", [])[:10] if isinstance(today_brief.get("final_execution_plan"), list) else [],
        },
        "invariants": [
            "real_positions 是唯一允许写成当前持仓的来源",
            "watchlist 和 intraday 信号只能写成观察或候选，不得写成已持仓",
            "若上下文无字段支持，不得自行推断 symbol 的持仓身份或操作状态",
        ],
    }
    return context


def _render_prompt_context(context: dict[str, Any]) -> str:
    return "\n".join(
        [
            "# Copilot Analysis Context",
            "",
            "## Rules",
            "- 只能依据下方结构化上下文写结论，不允许补充未出现的持仓、动作或价格关系。",
            "- `real_positions` 是唯一的当前持仓来源；watchlist 和 intraday 只允许写成候选或观察对象。",
            "- 若某个结论缺少字段支持，必须明确写“数据未提供”，不能猜测。",
            "- 所有引用的 symbol、signal、action 必须逐项来自上下文字段。",
            "",
            "## Structured Context",
            "```json",
            json.dumps(context, ensure_ascii=False, indent=2),
            "```",
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Build structured context for copilot analysis")
    parser.add_argument("--trigger", default="manual")
    args = parser.parse_args()

    root_dir = Path(__file__).resolve().parents[1]
    report_dir = root_dir / "reports" / "quant_mvp"
    report_dir.mkdir(parents=True, exist_ok=True)

    pipeline_path = _latest_pipeline_summary(report_dir)
    pipeline = _load_json(pipeline_path)
    guard = _load_json(report_dir / "daily_guard_latest.json")
    advice = _load_json(report_dir / "stock_advice_latest.json")
    intraday = _load_json(report_dir / "intraday_advice_latest.json")
    real_positions = _load_json(report_dir / "real_positions_track_latest.json")
    today_brief = _load_json(report_dir / "today_trade_brief_latest.json")

    errors = _validate_context(pipeline, guard, advice, intraday, real_positions, today_brief)
    if errors:
        raise SystemExit("context validation failed:\n- " + "\n- ".join(errors))
    warnings = _collect_context_warnings(pipeline, advice, intraday, real_positions, today_brief)

    context = _build_context(
        report_dir,
        pipeline_path,
        pipeline,
        guard,
        advice,
        intraday,
        real_positions,
        today_brief,
        args.trigger,
        warnings,
    )
    prompt_context = _render_prompt_context(context)

    json_path = report_dir / "copilot_analysis_context_latest.json"
    md_path = report_dir / "copilot_analysis_context_latest.md"
    json_path.write_text(json.dumps(context, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(prompt_context + "\n", encoding="utf-8")
    print(prompt_context)


if __name__ == "__main__":
    main()
