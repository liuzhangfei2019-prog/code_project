"""策略与因子效果自检脚本。

读取最新 pipeline / factor AB / daily guard / stock advice 结果，
输出统一的优秀度评级与待修复清单。
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path


@dataclass
class GradeResult:
    level: str
    score: int
    reason: str


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _latest_pipeline_summary(report_dir: Path) -> Path:
    latest = report_dir / "daily_pipeline_latest" / "pipeline_summary.json"
    if latest.exists():
        return latest

    raw_candidates = list(report_dir.glob("daily_pipeline_*/pipeline_summary.json"))
    candidates = []
    for p in raw_candidates:
        parent = p.parent.name
        suffix = parent[len("daily_pipeline_"):] if parent.startswith("daily_pipeline_") else ""
        if re.fullmatch(r"\d{8}_\d{6}", suffix):
            candidates.append(p)
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        raise FileNotFoundError("no daily_pipeline_*/pipeline_summary.json found")
    return candidates[0]


def _latest_factor_ab(report_dir: Path) -> Path:
    candidates = sorted(
        report_dir.glob("factor_ab_run_*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    if not candidates:
        raise FileNotFoundError("no factor_ab_run_*.json found")
    return candidates[0]


def _grade_pipeline(initial_eval: dict) -> GradeResult:
    single = initial_eval.get("single", {}) if isinstance(initial_eval, dict) else {}
    annual = float(single.get("annual_return", 0.0) or 0.0)
    sharpe = float(single.get("sharpe", 0.0) or 0.0)
    mdd = float(single.get("max_drawdown", 0.0) or 0.0)
    wf_sharpe = float(initial_eval.get("wf_avg_sharpe", 0.0) or 0.0)
    wf_win = float(initial_eval.get("wf_win_rate", 0.0) or 0.0)

    score = 0
    score += 25 if annual >= 0.20 else 18 if annual >= 0.12 else 12 if annual >= 0.08 else 8 if annual >= 0.04 else 4
    score += 25 if sharpe >= 1.00 else 18 if sharpe >= 0.70 else 12 if sharpe >= 0.50 else 8 if sharpe >= 0.35 else 4
    score += 20 if mdd >= -0.25 else 14 if mdd >= -0.30 else 8 if mdd >= -0.35 else 3
    score += 15 if wf_sharpe >= 0.20 else 9 if wf_sharpe >= 0.10 else 4
    score += 15 if wf_win >= 0.50 else 10 if wf_win >= 0.45 else 5

    if score >= 85:
        level = "excellent"
    elif score >= 70:
        level = "good"
    elif score >= 55:
        level = "pass"
    else:
        level = "weak"

    reason = (
        f"annual={annual:.2%}, sharpe={sharpe:.2f}, max_dd={mdd:.2%}, "
        f"wf_sharpe={wf_sharpe:.2f}, wf_win={wf_win:.2%}"
    )
    return GradeResult(level=level, score=score, reason=reason)


def _resolve_effective_eval(pipeline: dict) -> tuple[dict, str]:
    if not isinstance(pipeline, dict):
        return {}, "missing"

    final_tag = str(pipeline.get("final_eval_tag", "") or "").strip()
    eval_candidates: list[tuple[str, dict]] = []
    for name in ("initial_eval", "correction_eval", "fallback_eval"):
        raw = pipeline.get(name)
        if isinstance(raw, dict):
            eval_candidates.append((name, raw))

    if final_tag:
        for name, payload in eval_candidates:
            if str(payload.get("tag", "") or "").strip() == final_tag:
                return payload, name
        if final_tag.startswith("corrected"):
            for name, payload in eval_candidates:
                if name == "correction_eval":
                    return payload, name
        if final_tag.startswith("fallback"):
            for name, payload in eval_candidates:
                if name == "fallback_eval":
                    return payload, name

    for name, payload in eval_candidates:
        if name == "initial_eval":
            return payload, name
    if eval_candidates:
        return eval_candidates[0][1], eval_candidates[0][0]
    return {}, "missing"


def _grade_factor_ab(ab_summary: dict) -> GradeResult:
    d_ann = float(ab_summary.get("delta_annual_return", 0.0) or 0.0)
    d_sh = float(ab_summary.get("delta_sharpe", 0.0) or 0.0)
    d_dd = float(ab_summary.get("delta_max_drawdown", 0.0) or 0.0)
    diff_ratio = float(ab_summary.get("different_snapshot_ratio", 0.0) or 0.0)
    invalid = bool(ab_summary.get("invalid_ab_test", False))

    if invalid:
        return GradeResult(level="weak", score=0, reason="ab_test_invalid=true")

    score = 0
    score += 35 if d_ann >= 0.05 else 25 if d_ann >= 0.03 else 12 if d_ann >= 0.0 else 0
    score += 35 if d_sh >= 0.30 else 25 if d_sh >= 0.15 else 12 if d_sh >= 0.0 else 0
    score += 20 if d_dd >= 0.01 else 12 if d_dd >= 0.0 else 0
    score += 10 if diff_ratio >= 0.60 else 5 if diff_ratio >= 0.30 else 0

    if score >= 85:
        level = "excellent"
    elif score >= 70:
        level = "good"
    elif score >= 55:
        level = "pass"
    else:
        level = "weak"

    reason = (
        f"delta_ann={d_ann:.4f}, delta_sharpe={d_sh:.4f}, "
        f"delta_dd={d_dd:.4f}, diff_ratio={diff_ratio:.2%}"
    )
    return GradeResult(level=level, score=score, reason=reason)


def _trade_readiness(guard_summary: dict) -> GradeResult:
    state = str(guard_summary.get("risk_state", "UNKNOWN")).upper()
    recent_sh = float(guard_summary.get("recent_sharpe", 0.0) or 0.0)
    medium_sh = float(guard_summary.get("medium_sharpe", 0.0) or 0.0)
    rec_dd = float(guard_summary.get("recent_drawdown", 0.0) or 0.0)

    if state == "NORMAL":
        return GradeResult("ready", 85, f"risk_state=NORMAL, recent_sh={recent_sh:.2f}, medium_sh={medium_sh:.2f}, recent_dd={rec_dd:.2%}")
    if state == "WARN":
        return GradeResult("conditional", 55, f"risk_state=WARN, recent_sh={recent_sh:.2f}, medium_sh={medium_sh:.2f}, recent_dd={rec_dd:.2%}")
    if state == "STOP":
        return GradeResult("blocked", 10, f"risk_state=STOP, recent_sh={recent_sh:.2f}, medium_sh={medium_sh:.2f}, recent_dd={rec_dd:.2%}")
    return GradeResult("unknown", 30, f"risk_state={state}, recent_sh={recent_sh:.2f}, medium_sh={medium_sh:.2f}, recent_dd={rec_dd:.2%}")


def _estimate_eval_years(pipeline: dict, effective_eval: dict) -> float:
    """估算评估区间长度（年），优先使用基准点数，其次用总收益/年化收益反推。"""

    if isinstance(pipeline, dict):
        benchmark_rows = pipeline.get("benchmark_excess")
        if isinstance(benchmark_rows, list):
            for row in benchmark_rows:
                if not isinstance(row, dict):
                    continue
                pts = row.get("points")
                if isinstance(pts, (int, float)) and float(pts) > 1:
                    return max(0.25, float(pts) / 252.0)

    single = effective_eval.get("single", {}) if isinstance(effective_eval, dict) else {}
    total = float(single.get("total_return", 0.0) or 0.0)
    annual = float(single.get("annual_return", 0.0) or 0.0)
    if (1.0 + total) > 0.0 and (1.0 + annual) > 0.0 and abs(annual) > 1e-9:
        try:
            years = math.log1p(total) / math.log1p(annual)
            if years > 0:
                return max(0.25, float(years))
        except (ValueError, ZeroDivisionError):
            pass
    return 1.0


def main() -> None:
    report_dir = Path("reports/quant_mvp")
    report_dir.mkdir(parents=True, exist_ok=True)

    pipeline_path = _latest_pipeline_summary(report_dir)
    factor_ab_path = _latest_factor_ab(report_dir)
    guard_path = report_dir / "daily_guard_latest.json"
    advice_path = report_dir / "stock_advice_latest.json"

    pipeline = _load_json(pipeline_path)
    factor_ab = _load_json(factor_ab_path)
    guard = _load_json(guard_path) if guard_path.exists() else {}
    advice = _load_json(advice_path) if advice_path.exists() else {}

    effective_eval, eval_source = _resolve_effective_eval(pipeline)
    gate = effective_eval.get("gate", []) if isinstance(effective_eval, dict) else []
    gate_fail = [str(x.get("metric")) for x in gate if isinstance(x, dict) and not bool(x.get("pass", False))]

    pipeline_grade = _grade_pipeline(effective_eval if isinstance(effective_eval, dict) else {})
    ab_summary = factor_ab.get("summary", {}) if isinstance(factor_ab, dict) else {}
    factor_grade = _grade_factor_ab(ab_summary if isinstance(ab_summary, dict) else {})
    guard_summary = guard.get("summary", {}) if isinstance(guard.get("summary"), dict) else {}
    readiness = _trade_readiness(guard_summary)

    turnover = float((effective_eval.get("single", {}) if isinstance(effective_eval, dict) else {}).get("turnover", 0.0) or 0.0)
    eval_years = _estimate_eval_years(pipeline if isinstance(pipeline, dict) else {}, effective_eval if isinstance(effective_eval, dict) else {})
    annualized_turnover = turnover / max(0.25, eval_years)
    wf_win = float(effective_eval.get("wf_win_rate", 0.0) or 0.0) if isinstance(effective_eval, dict) else 0.0
    medium_sh = float(guard_summary.get("medium_sharpe", 0.0) or 0.0)

    todos: list[dict[str, str]] = []
    core_gate_metrics = {"single_annual_return", "single_sharpe", "single_max_drawdown", "stress_worst_dd"}
    core_gate_fail = [m for m in gate_fail if m in core_gate_metrics]
    if core_gate_fail:
        todos.append({"priority": "P0", "item": f"修复核心 gate_fail: {', '.join(core_gate_fail)}"})
    elif gate_fail:
        todos.append({"priority": "P1", "item": f"优化非核心 gate_fail: {', '.join(gate_fail)}"})
    if readiness.level == "conditional":
        todos.append({"priority": "P0", "item": "当前风控为 WARN，维持轻仓并暂停激进加仓"})
    if readiness.level in {"blocked", "unknown"}:
        todos.append({"priority": "P0", "item": "风控未就绪，停止新增仓位直到风险状态恢复"})
    if annualized_turnover >= 8.0:
        todos.append({"priority": "P1", "item": "年化换手偏高（>8x/年），下调调仓强度或提高换仓门槛"})
    if wf_win < 0.50:
        todos.append({"priority": "P1", "item": "walk-forward 胜率偏低，优化信号筛选以提升稳定性"})
    if medium_sh < 0.0:
        todos.append({"priority": "P1", "item": "中窗 Sharpe 为负，需优先处理近期退化"})
    if factor_grade.level in {"weak", "pass"}:
        todos.append({"priority": "P1", "item": "多因子增强优势不够强，需继续做因子稳健性筛选"})

    overall_score = round((pipeline_grade.score * 0.45) + (factor_grade.score * 0.30) + (readiness.score * 0.25))
    if overall_score >= 80 and readiness.level == "ready":
        overall_level = "excellent"
    elif overall_score >= 70 and readiness.level in {"ready", "conditional"}:
        overall_level = "good"
    elif overall_score >= 55:
        overall_level = "pass"
    else:
        overall_level = "weak"

    now = datetime.now().strftime("%Y%m%d_%H%M%S")
    payload = {
        "run_id": now,
        "overall": {
            "level": overall_level,
            "score": overall_score,
            "statement": "可用于指导交易" if readiness.level in {"ready", "conditional"} else "暂不建议直接指导交易",
        },
        "pipeline_quality": {
            "level": pipeline_grade.level,
            "score": pipeline_grade.score,
            "reason": pipeline_grade.reason,
            "decision": pipeline.get("decision", "UNKNOWN"),
            "final_eval_tag": pipeline.get("final_eval_tag", ""),
            "eval_source_tag": eval_source,
            "gate_fail": gate_fail,
            "turnover_total": turnover,
            "turnover_annualized": annualized_turnover,
            "eval_years_estimate": eval_years,
            "source": str(pipeline_path),
        },
        "factor_quality": {
            "level": factor_grade.level,
            "score": factor_grade.score,
            "reason": factor_grade.reason,
            "source": str(factor_ab_path),
        },
        "trade_readiness": {
            "level": readiness.level,
            "score": readiness.score,
            "reason": readiness.reason,
            "risk_state": guard_summary.get("risk_state", "UNKNOWN"),
            "recommendation": guard_summary.get("recommendation", ""),
            "stock_advice_risk_context_source": advice.get("risk_context_source", "unknown"),
            "source": str(guard_path) if guard_path.exists() else "missing",
        },
        "todos": todos,
    }

    out_json = report_dir / f"strategy_self_check_{now}.json"
    out_md = report_dir / f"strategy_self_check_{now}.md"
    latest_json = report_dir / "strategy_self_check_latest.json"
    latest_md = report_dir / "strategy_self_check_latest.md"

    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# 策略自检报告",
        "",
        f"- run_id: {now}",
        f"- overall: {overall_level} ({overall_score})",
        f"- statement: {payload['overall']['statement']}",
        "",
        "## Pipeline 质量",
        f"- level: {pipeline_grade.level} ({pipeline_grade.score})",
        f"- decision: {pipeline.get('decision', 'UNKNOWN')}",
        f"- final_eval_tag: {pipeline.get('final_eval_tag', '')}",
        f"- eval_source_tag: {eval_source}",
        f"- reason: {pipeline_grade.reason}",
        f"- turnover_total: {turnover:.2f}x",
        f"- turnover_annualized: {annualized_turnover:.2f}x/year",
        f"- eval_years_estimate: {eval_years:.2f}",
        f"- gate_fail: {', '.join(gate_fail) if gate_fail else 'none'}",
        "",
        "## 因子增强质量",
        f"- level: {factor_grade.level} ({factor_grade.score})",
        f"- reason: {factor_grade.reason}",
        "",
        "## 交易就绪度",
        f"- level: {readiness.level} ({readiness.score})",
        f"- reason: {readiness.reason}",
        f"- risk_state: {guard_summary.get('risk_state', 'UNKNOWN')}",
        f"- recommendation: {guard_summary.get('recommendation', '')}",
        f"- stock_advice risk context source: {advice.get('risk_context_source', 'unknown')}",
        "",
        "## 待办",
    ]
    if todos:
        for i, t in enumerate(todos, start=1):
            lines.append(f"- {i}. [{t['priority']}] {t['item']}")
    else:
        lines.append("- 无待办，当前状态稳定")

    out_md.write_text("\n".join(lines), encoding="utf-8")
    latest_json.write_text(out_json.read_text(encoding="utf-8"), encoding="utf-8")
    latest_md.write_text(out_md.read_text(encoding="utf-8"), encoding="utf-8")

    print("=== Strategy Self-Check ===")
    print(f"Overall       : {overall_level} ({overall_score})")
    print(f"Pipeline      : {pipeline_grade.level} ({pipeline_grade.score})")
    print(f"Factor AB     : {factor_grade.level} ({factor_grade.score})")
    print(f"Readiness     : {readiness.level} ({readiness.score})")
    print(f"Report JSON   : {out_json}")
    print(f"Report MD     : {out_md}")


if __name__ == "__main__":
    main()
