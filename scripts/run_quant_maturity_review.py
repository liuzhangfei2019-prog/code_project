"""量化方案成熟度评估脚本。"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.archive import save_formatted_run
from quant_mvp.maturity import build_maturity_review

FACTOR_AB_HISTORY_FIELDS = [
    "run_id",
    "generated_at",
    "period_start",
    "period_end",
    "symbols_count",
    "snapshot_frequency",
    "winner_by_annual_return",
    "winner_by_composite",
    "delta_annual_return",
    "delta_sharpe",
    "delta_max_drawdown",
    "delta_composite_score",
]


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="评估当前量化方案所处成熟阶段")
    parser.add_argument("--report-dir", default="reports/quant_mvp")
    parser.add_argument("--tests-passed", type=int, default=47, help="当前通过的测试数量")
    parser.add_argument("--single-log", default="reports/quant_mvp/daily_pipeline_20260324_173017/initial_single.log")
    parser.add_argument("--daily-guard-json", default="reports/quant_mvp/daily_guard_latest.json")
    parser.add_argument("--stock-advice-json", default="reports/quant_mvp/stock_advice_latest.json")
    parser.add_argument("--daily-plan-json", default="reports/quant_mvp/daily_execution_plan_latest.json")
    parser.add_argument("--auto-tune-json", default="reports/quant_mvp/auto_tune_run_20260324_170011.json")
    parser.add_argument("--factor-ab-history", default="reports/quant_mvp/factor_ab_history.csv")
    parser.add_argument("--walkforward-log", default="reports/quant_mvp/daily_pipeline_20260324_173017/initial_walkforward.log")
    return parser.parse_args()


def _load_json(path: Path) -> dict[str, object]:
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_allow_new_positions(stock_advice: dict[str, object], daily_plan: dict[str, object]) -> bool:
    if "allow_new_positions" in stock_advice:
        return bool(stock_advice.get("allow_new_positions"))
    if isinstance(stock_advice.get("summary"), dict) and "allow_new_positions" in stock_advice["summary"]:
        return bool(stock_advice["summary"].get("allow_new_positions"))
    return bool(daily_plan.get("allow_new_positions", False))


def _extract_metric_from_log(text: str, label: str) -> float:
    for line in text.splitlines():
        if line.strip().startswith(label):
            raw = line.split(":", 1)[1].strip()
            if raw.endswith("%"):
                return float(raw[:-1]) / 100.0
            if raw.endswith("x"):
                return float(raw[:-1])
            return float(raw)
    raise ValueError(f"metric not found: {label}")


def _read_factor_ab_stats(path: Path) -> tuple[int, int]:
    if not path.exists():
        return 0, 0
    rows = list(csv.DictReader(path.open("r", encoding="utf-8-sig")))
    total = len(rows)
    positive = 0
    for row in rows:
        try:
            if float(row.get("delta_composite_score", "0") or 0) > 0:
                positive += 1
        except ValueError:
            continue
    return positive, total


def _ensure_factor_ab_history(path: Path) -> None:
    if path.exists():
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FACTOR_AB_HISTORY_FIELDS)
        writer.writeheader()
    print(f"[maturity] factor_ab_history missing, created empty file: {path}")


def _append_maturity_history(report_dir: Path, row: dict[str, object]) -> Path:
    history_path = report_dir / "maturity_review_history.csv"
    fieldnames = [
        "run_id", "generated_at", "stage", "overall_score", "max_score",
        "research_score", "performance_score", "risk_score", "engineering_score", "production_score",
        "tests_passed", "single_annual_return", "single_excess_return", "single_sharpe", "single_max_drawdown",
        "daily_guard_risk_state", "daily_guard_recommendation", "stock_advice_allow_new_positions",
        "auto_tune_best_final_score", "auto_tune_best_oos_window_count",
        "factor_ab_positive_count", "factor_ab_total_count", "pipeline_walkforward_ok",
    ]
    exists = history_path.exists()
    if exists:
        with history_path.open("r", encoding="utf-8", newline="") as f:
            rows = list(csv.reader(f))
        header = rows[0] if rows else []
        if header != fieldnames:
            migrated: list[dict[str, object]] = []
            for r in rows[1:]:
                rec: dict[str, object] = {k: "" for k in fieldnames}
                for i, col in enumerate(header):
                    if i < len(r) and col in rec:
                        rec[col] = r[i]
                migrated.append(rec)
            with history_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                for rec in migrated:
                    writer.writerow(rec)
    with history_path.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not exists:
            writer.writeheader()
        writer.writerow({k: row.get(k, "") for k in fieldnames})
    return history_path


def main() -> None:
    args = _parse_args()
    report_dir = Path(args.report_dir)

    single_log_text = Path(args.single_log).read_text(encoding="utf-8")
    daily_guard = _load_json(Path(args.daily_guard_json))
    stock_advice = _load_json(Path(args.stock_advice_json))
    daily_plan = _load_json(Path(args.daily_plan_json))
    auto_tune = _load_json(Path(args.auto_tune_json))
    walkforward_log_text = Path(args.walkforward_log).read_text(encoding="utf-8")
    factor_ab_history = Path(args.factor_ab_history)
    _ensure_factor_ab_history(factor_ab_history)
    factor_ab_positive, factor_ab_total = _read_factor_ab_stats(factor_ab_history)

    single_annual_return = _extract_metric_from_log(single_log_text, "Annual Ret")
    single_sharpe = _extract_metric_from_log(single_log_text, "Sharpe")
    single_max_drawdown = _extract_metric_from_log(single_log_text, "Max DD")
    single_excess_return = _extract_metric_from_log(single_log_text, "Excess Ret")

    daily_summary = daily_guard.get("summary") if isinstance(daily_guard.get("summary"), dict) else {}
    auto_summary = auto_tune.get("summary") if isinstance(auto_tune.get("summary"), dict) else {}

    pipeline_walkforward_ok = "no valid walk-forward windows" not in walkforward_log_text
    allow_new_positions = _resolve_allow_new_positions(stock_advice, daily_plan)
    review = build_maturity_review(
        tests_passed=int(args.tests_passed),
        single_annual_return=single_annual_return,
        single_excess_return=single_excess_return,
        single_sharpe=single_sharpe,
        single_max_drawdown=single_max_drawdown,
        risk_state=str(daily_summary.get("risk_state", "UNKNOWN")),
        allow_new_positions=allow_new_positions,
        auto_tune_oos_window_count=int(auto_summary.get("best_oos_window_count", 0) or 0),
        auto_tune_best_final_score=float(auto_summary.get("best_final_score", 0.0) or 0.0),
        factor_ab_positive_count=factor_ab_positive,
        factor_ab_total_count=factor_ab_total,
        pipeline_walkforward_ok=pipeline_walkforward_ok,
    )

    summary = {
        "stage": review.stage,
        "overall_score": review.overall_score,
        "max_score": review.max_score,
        "verdict": review.verdict,
    }
    interpretation = [
        f"当前成熟阶段：{review.stage}。",
        f"综合得分：{review.overall_score}/{review.max_score}。",
        review.verdict,
    ]
    interpretation.extend([f"优势：{item}" for item in review.strengths])
    interpretation.extend([f"短板：{item}" for item in review.gaps])
    interpretation.extend([f"建议：{item}" for item in review.next_steps])

    details = {
        "dimensions": [
            {
                "name": item.name,
                "score": item.score,
                "max_score": item.max_score,
                "status": item.status,
                "rationale": item.rationale,
            }
            for item in review.dimensions
        ],
        "tests_passed": args.tests_passed,
        "single_annual_return": single_annual_return,
        "single_excess_return": single_excess_return,
        "single_sharpe": single_sharpe,
        "single_max_drawdown": single_max_drawdown,
        "daily_guard_risk_state": daily_summary.get("risk_state"),
        "daily_guard_recommendation": daily_summary.get("recommendation"),
        "stock_advice_allow_new_positions": allow_new_positions,
        "auto_tune_best_final_score": auto_summary.get("best_final_score"),
        "auto_tune_best_oos_window_count": auto_summary.get("best_oos_window_count"),
        "factor_ab_positive_count": factor_ab_positive,
        "factor_ab_total_count": factor_ab_total,
        "pipeline_walkforward_ok": pipeline_walkforward_ok,
    }
    attachments = {
        "single_log": str(Path(args.single_log)),
        "daily_guard_json": str(Path(args.daily_guard_json)),
        "stock_advice_json": str(Path(args.stock_advice_json)),
        "daily_plan_json": str(Path(args.daily_plan_json)),
        "auto_tune_json": str(Path(args.auto_tune_json)),
        "factor_ab_history": str(Path(args.factor_ab_history)),
        "walkforward_log": str(Path(args.walkforward_log)),
    }

    paths = save_formatted_run(
        report_dir=report_dir,
        run_prefix="maturity_review",
        title="A股量化成熟度评估",
        summary=summary,
        interpretation=interpretation,
        details=details,
        attachments=attachments,
    )

    run_id = paths["json"].stem.replace("maturity_review_", "", 1)
    dimension_map = {item.name: item.score for item in review.dimensions}
    history_path = _append_maturity_history(
        report_dir,
        {
            "run_id": run_id,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "stage": review.stage,
            "overall_score": review.overall_score,
            "max_score": review.max_score,
            "research_score": dimension_map.get("研究有效性", ""),
            "performance_score": dimension_map.get("收益有效性", ""),
            "risk_score": dimension_map.get("风控有效性", ""),
            "engineering_score": dimension_map.get("工程稳定性", ""),
            "production_score": dimension_map.get("生产就绪度", ""),
            "tests_passed": args.tests_passed,
            "single_annual_return": single_annual_return,
            "single_excess_return": single_excess_return,
            "single_sharpe": single_sharpe,
            "single_max_drawdown": single_max_drawdown,
            "daily_guard_risk_state": daily_summary.get("risk_state"),
            "daily_guard_recommendation": daily_summary.get("recommendation"),
            "stock_advice_allow_new_positions": allow_new_positions,
            "auto_tune_best_final_score": auto_summary.get("best_final_score"),
            "auto_tune_best_oos_window_count": auto_summary.get("best_oos_window_count"),
            "factor_ab_positive_count": factor_ab_positive,
            "factor_ab_total_count": factor_ab_total,
            "pipeline_walkforward_ok": pipeline_walkforward_ok,
        },
    )

    latest_md = report_dir / "maturity_review_latest.md"
    latest_json = report_dir / "maturity_review_latest.json"
    latest_md.write_text(paths["md"].read_text(encoding="utf-8"), encoding="utf-8")
    latest_json.write_text(paths["json"].read_text(encoding="utf-8"), encoding="utf-8")

    print("=== Quant Maturity Review ===")
    print(f"Stage       : {review.stage}")
    print(f"Score       : {review.overall_score}/{review.max_score}")
    print(f"Verdict     : {review.verdict}")
    print(f"Report MD   : {paths['md']}")
    print(f"Report JSON : {paths['json']}")
    print(f"History CSV : {history_path}")


if __name__ == "__main__":
    main()
