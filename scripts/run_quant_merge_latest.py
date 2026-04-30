"""合并量化最新结果，生成一份可直接执行的综合建议。"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any


def _parse_args() -> argparse.Namespace:
    """解析命令行参数。"""

    parser = argparse.ArgumentParser(description="合并 latest 结果为综合建议")
    parser.add_argument("--report-dir", default="reports/quant_mvp", help="报告目录")
    return parser.parse_args()


def _load_json(path: Path) -> dict[str, Any]:
    """读取 JSON 文件并返回字典。"""

    return json.loads(path.read_text(encoding="utf-8"))


def _find_pipeline_summary(report_dir: Path) -> Path:
    """优先读取 daily_pipeline_latest，下探不到再回退到最近一次流水线目录。"""

    latest = report_dir / "daily_pipeline_latest" / "pipeline_summary.json"
    if latest.exists():
        return latest

    candidates = sorted(
        report_dir.glob("daily_pipeline_*/pipeline_summary.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        raise FileNotFoundError("未找到 pipeline_summary.json")
    return candidates[0]


def _make_action_items(stock: dict[str, Any], intraday: dict[str, Any]) -> list[str]:
    """根据日线与分钟结果生成执行要点。"""

    items: list[str] = []
    risk_state = str(stock.get("risk_state", "UNKNOWN"))
    allow_new = bool(stock.get("allow_new_positions", False))
    target_exposure = float(stock.get("target_exposure", 0.0))

    # 先给出总仓位层面的动作建议。
    if risk_state == "NORMAL" and allow_new:
        items.append(f"总体建议：可开新仓，目标总仓位 {target_exposure:.0%}。")
    elif risk_state in {"CAUTION", "RISK_OFF"}:
        items.append(f"总体建议：风控优先（{risk_state}），降低仓位并减少追涨。")
    else:
        items.append("总体建议：维持现有仓位，等待更强信号。")

    # 再给出日线候选池的重点观察标的。
    watchlist = stock.get("watchlist_top", []) or []
    top_watch = [str(x.get("symbol", "")) for x in watchlist[:5] if x.get("symbol")]
    if top_watch:
        items.append("日线重点观察：%s。" % ", ".join(top_watch))

    # 最后补充分钟级可执行信号，用于择时。
    top_signals = intraday.get("top_signals", []) or []
    buy_list = [str(x.get("symbol", "")) for x in top_signals if str(x.get("signal", "")).lower() == "buy"]
    if buy_list:
        items.append("分钟级偏多信号：%s（分批执行，避免一次性冲击成本）。" % ", ".join(buy_list[:5]))
    else:
        items.append("分钟级暂无明确买入信号，优先观察成交量与突破确认。")

    return items


def _build_markdown(payload: dict[str, Any]) -> str:
    """将综合结果渲染为 Markdown 文档。"""

    core = payload["core_view"]
    pipeline = payload["pipeline"]
    stock = payload["stock_advice"]
    intraday = payload["intraday_advice"]
    benchmark = payload.get("benchmark_excess", [])
    capacity = payload.get("capacity_summary", {})

    lines: list[str] = []
    lines.append("# A股量化综合建议（最新）")
    lines.append("")
    lines.append(f"- 生成时间: {payload['generated_at']}")
    lines.append(f"- 评估目标: {payload['objective']}")
    lines.append(f"- 风险状态: {core['risk_state']}")
    lines.append(f"- 建议等级: {core['recommendation']}")
    lines.append(f"- 目标仓位: {core['target_exposure']:.0%}")
    lines.append("")

    lines.append("## 回测与门控")
    lines.append(f"- 流程决策: {pipeline.get('decision')}")
    lines.append(f"- 年化收益: {pipeline.get('annual_return'):.4f}")
    lines.append(f"- 最大回撤: {pipeline.get('max_drawdown'):.4f}")
    lines.append(f"- 夏普比率: {pipeline.get('sharpe'):.4f}")
    lines.append("")
    if benchmark:
        lines.append("## 基准超额")
        for row in benchmark:
            code = row.get("benchmark_code", "")
            if row.get("error"):
                lines.append(f"- {code}: error={row.get('error')}")
            else:
                lines.append(
                    f"- {code}: bm_total={row.get('benchmark_total_return', 0.0):.4f}, "
                    f"excess_total={row.get('excess_total_return', 0.0):.4f}, "
                    f"excess_annual={row.get('excess_annual_return', 0.0):.4f}"
                )
        lines.append("")

    lines.append("## 日线选股")
    lines.append(f"- 观察池数量: {stock.get('watchlist_size')}")
    lines.append(f"- 持仓数量: {stock.get('holdings_size')}")
    lines.append(f"- 前五标的: {', '.join(stock.get('top5_watchlist', [])) or '无'}")
    lines.append("")
    if capacity:
        lines.append("## 容量估算")
        lines.append(f"- 状态: {capacity.get('status', 'unknown')}")
        lines.append(f"- safe_capacity: {capacity.get('safe_capacity', 0.0):.2f}")
        lines.append(f"- p50_capacity: {capacity.get('p50', 0.0):.2f}")
        lines.append(f"- p75_capacity: {capacity.get('p75', 0.0):.2f}")
        lines.append("")

    lines.append("## 分钟级择时")
    lines.append(f"- 数据可用数量: {intraday.get('data_ok_count')}")
    lines.append(f"- 前三信号: {', '.join(intraday.get('top3_signals', [])) or '无'}")
    lines.append("")

    lines.append("## 执行清单")
    for idx, item in enumerate(payload["action_items"], start=1):
        lines.append(f"{idx}. {item}")
    lines.append("")
    lines.append("> 说明：以上内容基于历史与当前数据模型输出，仅作为研究与决策参考，不构成保证收益的投资承诺。")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    """主流程：读取 latest，合并后输出 latest 与归档文件。"""

    args = _parse_args()
    report_dir = Path(args.report_dir)

    pipeline_path = _find_pipeline_summary(report_dir)
    stock_path = report_dir / "stock_advice_latest.json"
    intraday_path = report_dir / "intraday_advice_latest.json"

    pipeline_raw = _load_json(pipeline_path)
    stock_raw = _load_json(stock_path)
    intraday_raw = _load_json(intraday_path)

    single = (pipeline_raw.get("initial_eval") or {}).get("single") or {}
    watchlist = stock_raw.get("watchlist_top", []) or []
    holdings = stock_raw.get("portfolio_holdings", []) or []
    top_signals = intraday_raw.get("top_signals", []) or []
    cap_core = ((stock_raw.get("capacity_estimate") or {}).get("capacity_estimate") or {})

    now = datetime.now().strftime("%Y%m%d_%H%M%S")

    # 统一提取关键指标，便于后续做跨日对比。
    payload: dict[str, Any] = {
        "run_id": now,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "objective": pipeline_raw.get("objective", stock_raw.get("objective", "return_first")),
        "source_files": {
            "pipeline_summary": str(pipeline_path.as_posix()),
            "stock_advice": str(stock_path.as_posix()),
            "intraday_advice": str(intraday_path.as_posix()),
        },
        "core_view": {
            "risk_state": stock_raw.get("risk_state", intraday_raw.get("risk_state", "UNKNOWN")),
            "recommendation": stock_raw.get("recommendation", intraday_raw.get("recommendation", "未知")),
            "allow_new_positions": bool(stock_raw.get("allow_new_positions", False)),
            "target_exposure": float(stock_raw.get("target_exposure", 0.0)),
        },
        "pipeline": {
            "decision": pipeline_raw.get("decision"),
            "final_eval_tag": pipeline_raw.get("final_eval_tag"),
            "annual_return": float(single.get("annual_return", 0.0)),
            "max_drawdown": float(single.get("max_drawdown", 0.0)),
            "sharpe": float(single.get("sharpe", 0.0)),
        },
        "benchmark_excess": pipeline_raw.get("benchmark_excess", []) or [],
        "stock_advice": {
            "asof": stock_raw.get("asof"),
            "watchlist_size": len(watchlist),
            "holdings_size": len(holdings),
            "top5_watchlist": [str(x.get("symbol")) for x in watchlist[:5] if x.get("symbol")],
        },
        "capacity_summary": {
            "status": ((stock_raw.get("capacity_estimate") or {}).get("status", "unknown")),
            "safe_capacity": float(cap_core.get("safe_capacity", 0.0)),
            "p50": float(cap_core.get("p50", 0.0)),
            "p75": float(cap_core.get("p75", 0.0)),
        },
        "intraday_advice": {
            "generated_at": intraday_raw.get("generated_at"),
            "frequency": intraday_raw.get("frequency"),
            "data_ok_count": int(intraday_raw.get("data_ok_count", 0)),
            "top3_signals": [
                f"{x.get('symbol')}:{x.get('signal')}:{float(x.get('score', 0.0)):.4f}"
                for x in top_signals[:3]
                if x.get("symbol")
            ],
        },
    }
    payload["action_items"] = _make_action_items(stock_raw, intraday_raw)

    md_text = _build_markdown(payload)
    json_text = json.dumps(payload, ensure_ascii=False, indent=2)

    # 同时输出归档版和 latest 版，满足“可回溯 + 可快速读取”。
    archive_md = report_dir / f"combined_advice_{now}.md"
    archive_json = report_dir / f"combined_advice_{now}.json"
    latest_md = report_dir / "combined_advice_latest.md"
    latest_json = report_dir / "combined_advice_latest.json"

    for path, content in [
        (archive_md, md_text),
        (archive_json, json_text),
        (latest_md, md_text),
        (latest_json, json_text),
    ]:
        path.write_text(content, encoding="utf-8")

    print("=== Combined Advice ===")
    print(f"Run ID        : {now}")
    print(f"Latest MD     : {latest_md}")
    print(f"Latest JSON   : {latest_json}")
    print(f"Archive MD    : {archive_md}")
    print(f"Archive JSON  : {archive_json}")


if __name__ == "__main__":
    main()
