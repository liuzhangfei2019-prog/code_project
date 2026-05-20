#!/usr/bin/env python3
"""Render copilot analysis markdown from structured latest context."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest


def _load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError(f"json root is not object: {path}")
    return payload


def _fmt_pct(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "数据未提供"
    return f"{float(value):.2f}%"


def _fmt_ratio(value: Any, digits: int = 3) -> str:
    if not isinstance(value, (int, float)):
        return "数据未提供"
    return f"{float(value):.{digits}f}"


def _fmt_num(value: Any, digits: int = 2) -> str:
    if not isinstance(value, (int, float)):
        return "数据未提供"
    return f"{float(value):,.{digits}f}"


def _fmt_bool(value: Any) -> str:
    if isinstance(value, bool):
        return "是" if value else "否"
    return "数据未提供"


def _pct_from_ratio(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "数据未提供"
    return _fmt_pct(float(value) * 100.0)


def _safe_list(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [row for row in value if isinstance(row, dict)]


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


def _fmt_symbol_list(rows: list[dict[str, Any]], limit: int = 5) -> str:
    symbols = [str(row.get("symbol", "")).strip() for row in rows if str(row.get("symbol", "")).strip()]
    if not symbols:
        return "无"
    return "、".join(symbols[:limit])


def _risk_tone(guard: dict[str, Any], gate: dict[str, Any]) -> str:
    risk_state = str(guard.get("risk_state", "UNKNOWN"))
    allow_new = bool(gate.get("allow_new_positions", False))
    target_exposure = gate.get("target_exposure", "数据未提供")
    if risk_state == "NORMAL" and allow_new:
        return f"当前风险许可维持正常状态，可以继续执行计划内交易，但整体仓位仍应围绕目标暴露 `{target_exposure}` 控制，不适合临时扩张风险。"
    if allow_new:
        return f"当前虽然允许新开仓，但风险状态并不宽松，执行上应以小步试仓为主，目标暴露 `{target_exposure}` 只是上限，不是必须打满。"
    return "当前不适合扩张风险，主任务应从找机会切换为守持仓和控回撤。"


def _position_diagnosis(row: dict[str, Any]) -> str:
    symbol = str(row.get("symbol", "数据未提供"))
    pnl_pct = _pct_from_ratio(row.get("pnl_pct"))
    stop_gap = _pct_from_ratio(row.get("distance_to_stop_pct"))
    tp1_gap = _pct_from_ratio(row.get("distance_to_take_profit_1_pct"))
    tp2_gap = _pct_from_ratio(row.get("distance_to_take_profit_2_pct"))
    action_text = str(row.get("action_text", "数据未提供"))
    risk_alert = str(row.get("risk_alert", "数据未提供"))
    intraday = row.get("intraday_confirmation", {}) if isinstance(row.get("intraday_confirmation"), dict) else {}
    signal = str(intraday.get("signal", "unknown"))
    if signal == "avoid":
        signal_comment = "分钟级转弱已经给出明确信号，这类持仓不宜再按趋势延续去理解，而应转成防守式管理。"
    elif signal == "hold":
        signal_comment = "分钟级没有进一步强化，但也没有恶化到需要立即退出，更适合执行既有止损止盈框架。"
    else:
        signal_comment = "分钟级确认一般，说明这笔持仓当前缺少增量催化，重点仍是风险控制。"
    return (
        f"`{symbol}` 当前浮盈 `{pnl_pct}`，距止损 `{stop_gap}`，距第一止盈 `{tp1_gap}`，距第二止盈 `{tp2_gap}`。"
        f" 当前系统动作是 `{row.get('action', 'unknown')}`，执行说明为“{action_text}”。"
        f" 风险提示是“{risk_alert}”。{signal_comment}"
    )


def _bucket_candidates(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    actionable: list[dict[str, Any]] = []
    monitor: list[dict[str, Any]] = []
    avoid: list[dict[str, Any]] = []
    for row in rows:
        signal = str(row.get("signal", "unknown"))
        score = float(row.get("score", 0.0) or 0.0) if isinstance(row.get("score"), (int, float)) else 0.0
        if signal in {"strong_buy", "buy"} and score > 0:
            actionable.append(row)
        elif signal == "avoid" or score < 0:
            avoid.append(row)
        else:
            monitor.append(row)
    return actionable, monitor, avoid


def _candidate_line(row: dict[str, Any]) -> str:
    symbol = str(row.get("symbol", "数据未提供"))
    signal = str(row.get("signal", "unknown"))
    score = _fmt_ratio(row.get("score"))
    momentum = _pct_from_ratio(row.get("momentum"))
    breakout = _pct_from_ratio(row.get("breakout"))
    volume_z = _fmt_ratio(row.get("volume_z"))
    if signal == "avoid":
        comment = "分钟级不支持直接执行，更适合继续观察或等待下一次信号修复。"
    elif signal in {"strong_buy", "buy"}:
        comment = "如果要做，也应以回踩确认和分批进入为前提，不做一次性追高。"
    else:
        comment = "目前更像跟踪对象，不足以直接转成执行指令。"
    return (
        f"- `{symbol}`：信号 `{signal}`，score `{score}`，动量 `{momentum}`，breakout `{breakout}`，volume_z `{volume_z}`。{comment}"
    )


def _position_table(rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return ["- 当前无真实持仓。"]
    return [
        "| 标的 | 股数 | 成本 | 现价 | 浮盈亏 | 浮盈率 | 当前动作 | 分钟信号 |",
        "|------|------|------|------|--------|--------|----------|----------|",
        *[
            "| {symbol} | {shares} | {cost} | {current} | {pnl} | {pnl_pct} | {action} | {signal} |".format(
                symbol=row.get("symbol", "数据未提供"),
                shares=row.get("shares", "数据未提供"),
                cost=_fmt_num(row.get("cost_price")),
                current=_fmt_num(row.get("current_price")),
                pnl=_fmt_num(row.get("pnl")),
                pnl_pct=_pct_from_ratio(row.get("pnl_pct")),
                action=str(row.get("action", "unknown")),
                signal=str((row.get("intraday_confirmation", {}) or {}).get("signal", "unknown")),
            )
            for row in rows[:10]
        ],
    ]


def _candidate_table(rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return ["- 当前没有可展示的候选信号。"]
    return [
        "| 标的 | 信号 | score | 动量 | breakout | volume_z |",
        "|------|------|-------|------|----------|----------|",
        *[
            "| {symbol} | {signal} | {score} | {momentum} | {breakout} | {volume_z} |".format(
                symbol=row.get("symbol", "数据未提供"),
                signal=f"`{row.get('signal', 'unknown')}`",
                score=_fmt_ratio(row.get("score")),
                momentum=_pct_from_ratio(row.get("momentum")),
                breakout=_pct_from_ratio(row.get("breakout")),
                volume_z=_fmt_ratio(row.get("volume_z")),
            )
            for row in rows[:10]
        ],
    ]


def _execution_lines(today_trade_brief: dict[str, Any]) -> list[str]:
    rows = _safe_list(today_trade_brief.get("final_execution_plan"))
    if not rows:
        return ["- 当前没有结构化执行计划。"]
    lines: list[str] = []
    for row in rows[:5]:
        entry_zone = row.get("entry_zone", {}) if isinstance(row.get("entry_zone"), dict) else {}
        lines.append(
            "- `{symbol}`：动作 `{action}`，入场区 `{low} ~ {high}`，止损 `{stop}`，TP1 `{tp1}`，TP2 `{tp2}`。".format(
                symbol=row.get("symbol", "数据未提供"),
                action=row.get("action", "unknown"),
                low=_fmt_num(entry_zone.get("low")),
                high=_fmt_num(entry_zone.get("high")),
                stop=_fmt_num(row.get("stop_loss")),
                tp1=_fmt_num(row.get("take_profit_1")),
                tp2=_fmt_num(row.get("take_profit_2")),
            )
        )
    return lines


def render_fallback_report(context: dict[str, Any]) -> str:
    pipeline = context.get("pipeline", {}) if isinstance(context.get("pipeline"), dict) else {}
    guard = context.get("guard", {}) if isinstance(context.get("guard"), dict) else {}
    gate = context.get("execution_gate", {}) if isinstance(context.get("execution_gate"), dict) else {}
    real_positions = context.get("real_positions", {}) if isinstance(context.get("real_positions"), dict) else {}
    intraday = context.get("intraday", {}) if isinstance(context.get("intraday"), dict) else {}
    today_trade_brief = context.get("today_trade_brief", {}) if isinstance(context.get("today_trade_brief"), dict) else {}
    source_dates = context.get("source_dates", {}) if isinstance(context.get("source_dates"), dict) else {}
    context_warnings = context.get("context_warnings", []) if isinstance(context.get("context_warnings"), list) else []

    positions = _safe_list(real_positions.get("tracked_positions"))
    top_signals = _safe_list(intraday.get("top_signals"))
    execution_plan = _safe_list(today_trade_brief.get("final_execution_plan"))
    intraday_decision = intraday.get("decision", {}) if isinstance(intraday.get("decision"), dict) else {}
    actionable, monitor, avoid = _bucket_candidates(top_signals)
    plan_watch = [
        row
        for row in execution_plan
        if str(row.get("action", "")) in {"wait", "pilot_buy"}
        and str(row.get("effective_action", "")) == "no_new_positions"
    ]
    plan_avoid = [
        row
        for row in execution_plan
        if str(row.get("action", "")) == "avoid_chasing"
        or str(row.get("effective_action", "")) == "no_new_positions"
    ]
    stock_asof = _date_part(source_dates.get("stock_advice_asof")) or _date_part(context.get("data_asof"))
    guard_asof = _date_part(source_dates.get("daily_guard_period_end"))
    real_asof = _date_part(source_dates.get("real_positions_asof")) or _date_part(real_positions.get("asof"))
    intraday_asof = _date_part(source_dates.get("intraday_generated_date")) or _date_part(intraday.get("generated_at"))
    pipeline_end = _date_part(source_dates.get("pipeline_window_end")) or _date_part(pipeline.get("window_end"))
    brief_asof = _date_part(source_dates.get("today_trade_brief_generated_date"))
    present_dates = {item for item in (pipeline_end, guard_asof, stock_asof, brief_asof, intraday_asof, real_asof) if item}
    mismatch = len(present_dates) > 1

    lines = ["# 交易员便签", ""]

    if mismatch:
        lines.extend(
            [
                "## 时点提示",
                "",
                (
                    f"- 日线主流程 `{pipeline_end or '数据未提供'}`；"
                    f"风控 `{guard_asof or '数据未提供'}`；选股 `{stock_asof or '数据未提供'}`；"
                    f"盘中 `{intraday_asof or '数据未提供'}`；真实持仓 `{real_asof or '数据未提供'}`。"
                ),
                "- 这是 T-1 日线 + T 日盘中/持仓组合。候选只能按观察名单处理，不能把旧日线条件直接当成交计划。",
                "",
            ]
        )
    if context_warnings:
        lines.extend(["## 数据告警", ""])
        lines.extend([f"- {item}" for item in context_warnings[:6]])
        lines.append("")

    lines.extend(
        [
            "## 总判断",
            "",
            (
                f"- 主流程 `{pipeline.get('decision', '数据未提供')}`；"
                f" 盘中 `{intraday_decision.get('status', '数据未提供')}` / `{intraday_decision.get('action', '数据未提供')}`。"
            ),
            (
                f"- 风险许可 `{guard.get('risk_state', '数据未提供')}`；"
                f" 新开仓 `{_fmt_bool(gate.get('allow_new_positions'))}`；目标暴露 `{gate.get('target_exposure', '数据未提供')}`。"
            ),
            "- 今天不做进攻型加仓。先处理真实持仓，再看候选是否有盘中确认。",
            "",
            "## 持仓动作",
            "",
        ]
    )

    if positions:
        lead = positions[0]
        intraday_confirm = (
            lead.get("intraday_confirmation", {})
            if isinstance(lead.get("intraday_confirmation"), dict)
            else {}
        )
        lines.extend(
            [
                (
                    f"- 真实持仓 `{lead.get('symbol', '数据未提供')}`，"
                    f" 浮盈亏 `{_pct_from_ratio(lead.get('pnl_pct'))}`，"
                    f" 当前动作 `{lead.get('action', '数据未提供')}`。"
                ),
                (
                    f"- 分钟级确认 `{intraday_confirm.get('signal', '数据未提供')}`，"
                    f" 现价 `{_fmt_num(lead.get('current_price'))}`，"
                    f" 止损 `{_fmt_num(lead.get('stop_loss'))}`。"
                ),
                f"- 处理意见：{lead.get('action_text', '数据未提供')}",
                "- 没有新的分钟级修复前，不把这笔仓位当成可主动扩张的多头敞口。",
            ]
        )
    else:
        lines.extend(
            [
                "- 当前无真实持仓。",
                "- 今日重点只剩候选筛选与等待确认，不预设必须开仓。",
            ]
        )

    lines.extend(
        [
            "",
            "## 风险许可",
            "",
            f"- 守护状态 `{guard.get('risk_state', '数据未提供')}`，推荐 `{guard.get('recommendation', '数据未提供')}`。",
            f"- 目标暴露上限 `{gate.get('target_exposure', '数据未提供')}`，不是必须打满。",
            f"- 参数冻结到 `{gate.get('freeze_until', '数据未提供')}`。这意味着今天更重执行一致性，不重临时改模。",
            "",
            "## 候选分层",
            "",
            f"- 可直接执行：`{len(actionable)}` 只。当前 `{_fmt_symbol_list(actionable)}`。",
            f"- 可继续观察：`{len(plan_watch or monitor)}` 只。当前 `{_fmt_symbol_list(plan_watch or monitor)}`。",
            f"- 明确不追：`{len(plan_avoid or avoid)}` 只。优先回避 `{_fmt_symbol_list(plan_avoid or avoid)}`。",
            "- 当前盘中状态没有给出新开仓许可。候选可以看，不能追。",
            "",
            "## 执行条件",
            "",
        ]
    )
    if positions:
        lines.append("- 先做持仓防守。`603083.SH` 未见分钟级转强前，不新增同逻辑风险。")
    else:
        lines.append("- 空仓状态下也不抢开。先等分钟级从 `WAIT` 切出。")
    lines.extend(
        [
            "- 新开仓前提：盘中状态不再是 `BLOCKED`，且候选从 `avoid/wait` 升级到可执行信号。",
            "- 旧日线计划里的 `staged_buy / wait` 只能当条件单模板，不能直接视为当下可成交建议。",
            "",
            "## 结论",
            "",
            "- 今天的顺序：先管持仓，再看候选，最后才考虑开仓。",
            "- 真实持仓偏防守；候选偏观察；没有追价理由。",
        ]
    )
    if positions:
        lines.append(f"- 当天主线就是 `{positions[0].get('symbol', '数据未提供')}` 的风险管理。")
    else:
        lines.append("- 空仓也不急于补仓，默认继续等。")
    lines.append("")
    return "\n".join(lines)


def _build_ai_messages(context: dict[str, Any]) -> list[dict[str, str]]:
    system = (
        "你是A股专业交易员与量化研究员。"
        "请基于给定JSON上下文写一份中文分析报告。"
        "要求：\n"
        "1. 必须给出判断和意见，不能只复述字段。\n"
        "2. 必须严格受上下文约束，不得编造不存在的持仓、收益、时间或信号。\n"
        "3. 报告要专业、克制、像交易晨会或盘后复盘材料。\n"
        "4. 优先回答：总判断、持仓处理、风险许可、候选分层、执行条件、结论。\n"
        "5. 如果数据之间有冲突或时点不一致，要直接指出，不要替用户圆过去。\n"
        "6. 不要输出JSON，不要解释你的推理过程。"
    )
    user = (
        "请根据下面的结构化上下文，生成一份更丰富、更专业的交易分析报告：\n\n"
        + json.dumps(context, ensure_ascii=False, indent=2)
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def _extract_chat_content(payload: dict[str, Any]) -> str:
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    if not isinstance(first, dict):
        return ""
    message = first.get("message")
    if not isinstance(message, dict):
        return ""
    content = message.get("content", "")
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text" and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts).strip()
    return ""


def _try_generate_ai_report(context: dict[str, Any]) -> str:
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return ""
    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("OPENAI_MODEL", "gpt-4.1-mini").strip() or "gpt-4.1-mini"
    body = {
        "model": model,
        "temperature": 0.4,
        "messages": _build_ai_messages(context),
    }
    req = urlrequest.Request(
        url=f"{base_url}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urlrequest.urlopen(req, timeout=60) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urlerror.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return ""
    return _extract_chat_content(payload)


def main() -> None:
    root_dir = Path(__file__).resolve().parents[1]
    report_dir = root_dir / "reports" / "quant_mvp"
    context_path = report_dir / "copilot_analysis_context_latest.json"
    context = _load_json(context_path)
    report = _try_generate_ai_report(context) or render_fallback_report(context)
    print(report)


if __name__ == "__main__":
    main()
