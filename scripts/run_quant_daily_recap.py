"""生成自用运营日志的每日复盘总表。"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="生成每日复盘总表")
    p.add_argument("--report-dir", default="reports/quant_mvp")
    return p.parse_args()


def _load_json(path: Path) -> dict[str, object]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def main() -> None:
    args = _parse_args()
    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)

    advice = _load_json(report_dir / "stock_advice_latest.json")
    plan = _load_json(report_dir / "daily_execution_plan_latest.json")
    paper = _load_json(report_dir / "paper_trade_latest.json")
    recon = _load_json(report_dir / "reconciliation_latest.json")
    runtime = _load_json(report_dir / "runtime_verification_latest.json")

    execution = paper.get("execution", {}) if isinstance(paper.get("execution"), dict) else {}
    summary = {
        "date": datetime.now().strftime("%Y-%m-%d"),
        "risk_state": advice.get("risk_state", plan.get("risk_state", "")),
        "allow_new_positions": advice.get("allow_new_positions", plan.get("allow_new_positions", "")),
        "target_exposure": advice.get("target_exposure", plan.get("target_exposure", "")),
        "recommendation": advice.get("recommendation", plan.get("recommendation", "")),
        "runtime_status": runtime.get("overall_status", ""),
        "submitted_orders": execution.get("submitted", 0),
        "filled_orders": execution.get("filled", 0),
        "rejected_orders": execution.get("rejected", 0),
        "portfolio_value_after": execution.get("portfolio_value_after", ""),
        "reconciliation_clean": recon.get("is_clean", ""),
        "reconciliation_over": recon.get("total_over", 0),
        "reconciliation_under": recon.get("total_under", 0),
        "reconciliation_unexpected": recon.get("total_unexpected", 0),
    }

    recap_csv = report_dir / "daily_recap.csv"
    fields = list(summary.keys())
    exists = recap_csv.exists()
    with recap_csv.open("a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if not exists:
            w.writeheader()
        w.writerow(summary)

    latest_json = report_dir / "daily_recap_latest.json"
    latest_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    latest_md = report_dir / "daily_recap_latest.md"
    lines = [
        "# 每日复盘总表",
        "",
        f"- 日期: {summary['date']}",
        f"- 风险状态: {summary['risk_state']}",
        f"- 建议: {summary['recommendation']}",
        f"- 允许新开仓: {summary['allow_new_positions']}",
        f"- 目标仓位: {summary['target_exposure']}",
        f"- 运行态: {summary['runtime_status']}",
        f"- 执行提交/成交/拒绝: {summary['submitted_orders']}/{summary['filled_orders']}/{summary['rejected_orders']}",
        f"- 对账清洁: {summary['reconciliation_clean']}",
        f"- 对账偏差 over/under/unexpected: {summary['reconciliation_over']}/{summary['reconciliation_under']}/{summary['reconciliation_unexpected']}",
    ]
    latest_md.write_text("\n".join(lines), encoding="utf-8")

    print(recap_csv)
    print(latest_json)
    print(latest_md)


if __name__ == "__main__":
    main()

