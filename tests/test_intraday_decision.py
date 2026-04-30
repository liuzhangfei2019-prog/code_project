"""盘中执行决策测试。"""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from scripts.run_quant_intraday_ashare import _build_intraday_decision, _resolve_pipeline_context


def _write_pipeline(path: Path, *, run_id: str, decision: str, window_end: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "run_id": run_id,
                "decision": decision,
                "final_eval_tag": "initial",
                "eval_universe": {"window_end": window_end},
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_resolve_pipeline_context_prefers_stable_t_minus_1(tmp_path: Path) -> None:
    report_dir = tmp_path
    _write_pipeline(
        report_dir / "daily_pipeline_20260427_014319" / "pipeline_summary.json",
        run_id="20260427_014319",
        decision="FAIL",
        window_end="2026-04-27",
    )
    _write_pipeline(
        report_dir / "daily_pipeline_20260427_083002" / "pipeline_summary.json",
        run_id="20260427_083002",
        decision="PASS",
        window_end="2026-04-26",
    )

    context = _resolve_pipeline_context(report_dir, "", today=date(2026, 4, 27))

    assert context["run_id"] == "20260427_083002"
    assert context["decision"] == "PASS"
    assert context["source_policy"] == "stable_t_minus_1"
    assert context["is_stable_for_intraday"] is True


def test_intraday_decision_blocks_when_pipeline_fails() -> None:
    decision = _build_intraday_decision(
        pipeline_decision="FAIL",
        risk_state="NORMAL",
        allow_new_positions=True,
        target_exposure=0.8,
        top_rows=[{"signal": "strong_buy"}],
    )

    assert decision["status"] == "BLOCKED"
    assert decision["new_position_permission"] == "forbidden"
    assert decision["position_scale"] == 0.0


def test_intraday_decision_executes_only_when_pipeline_and_signal_confirm() -> None:
    decision = _build_intraday_decision(
        pipeline_decision="PASS",
        risk_state="NORMAL",
        allow_new_positions=True,
        target_exposure=0.8,
        top_rows=[{"signal": "buy"}, {"signal": "hold"}],
    )

    assert decision["status"] == "EXECUTE"
    assert decision["action"] == "normal_execute"
    assert decision["position_scale"] == 0.8


def test_intraday_decision_waits_when_no_minute_confirmation() -> None:
    decision = _build_intraday_decision(
        pipeline_decision="PASS",
        risk_state="NORMAL",
        allow_new_positions=True,
        target_exposure=0.8,
        top_rows=[{"signal": "avoid"}],
    )

    assert decision["status"] == "WAIT"
    assert decision["action"] == "avoid_chasing"
    assert decision["position_scale"] == 0.0

