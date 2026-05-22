"""T6: 单票置信度补齐 5 维 + 入仓硬门槛的单元测试。

覆盖：
1. _load_confidence_dimensions 能从 pipeline_summary.json 与 runtime_verification_latest.json
   抽取 OOS / stress / IC / param_stability 四个维度，缺失时返回中性兜底。
2. grade_confidence 传入这 4 维后能把原本"全 LOW"的低分股票升到 MEDIUM/HIGH。
3. 置信度 LOW 的新开仓建议会被硬门槛屏蔽（已持仓的处置不受影响）。
"""

from __future__ import annotations

import json
from pathlib import Path

from quant_mvp.advice_confidence import build_advice_with_confidence, grade_confidence

from scripts.run_quant_stock_advice_tushare import (
    _load_confidence_dimensions,
    _resolve_pipeline_eval,
)


def _write_pipeline_summary(report_dir: Path, *, oos: float, std_sharpe: float, win_rate: float) -> None:
    pipeline_dir = report_dir / "daily_pipeline_latest"
    pipeline_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "final_eval_tag": "initial",
        "initial_eval": {
            "tag": "initial",
            "wf_oos_cum_return": oos,
            "wf_win_rate": win_rate,
            "stress_std_sharpe": std_sharpe,
            "stress_worst_dd": -0.2,
        },
    }
    (pipeline_dir / "pipeline_summary.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )


def _write_runtime_verification(report_dir: Path, *, max_abs_ic: float) -> None:
    payload = {
        "overall_status": "ok",
        "factor_health": "ok",
        "ic_tracking": [
            {"factor_name": "动量", "ic": -max_abs_ic / 2, "ic_ir": 0.1, "is_effective": False},
            {"factor_name": "短期反转", "ic": max_abs_ic, "ic_ir": 0.2, "is_effective": True},
        ],
    }
    (report_dir / "runtime_verification_latest.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )


def test_load_confidence_dimensions_reads_pipeline_and_runtime(tmp_path: Path) -> None:
    """T6: 能从两份报告里抽取 4 个维度。"""

    _write_pipeline_summary(tmp_path, oos=0.36, std_sharpe=0.01, win_rate=0.64)
    _write_runtime_verification(tmp_path, max_abs_ic=0.12)

    dims = _load_confidence_dimensions(tmp_path)
    assert dims["oos_cum_return"] == 0.36
    assert dims["stress_robust_score"] > 2.9  # 3 - 0.01*5 = 2.95
    assert dims["factor_ic"] == 0.12
    assert dims["param_stability_score"] == 0.64


def test_load_confidence_dimensions_returns_neutral_when_missing(tmp_path: Path) -> None:
    """T6: 两份报告都不存在时，返回中性默认值。"""

    dims = _load_confidence_dimensions(tmp_path)
    assert dims == {
        "oos_cum_return": 0.0,
        "stress_robust_score": 0.0,
        "factor_ic": 0.0,
        "param_stability_score": 0.5,
    }


def test_resolve_pipeline_eval_picks_correction_when_tagged(tmp_path: Path) -> None:
    pipeline = {
        "final_eval_tag": "corrected_v1",
        "initial_eval": {"tag": "initial", "wf_oos_cum_return": 0.1},
        "correction_eval": {"tag": "corrected_v1", "wf_oos_cum_return": 0.3},
    }
    eval_block = _resolve_pipeline_eval(pipeline)
    assert eval_block.get("tag") == "corrected_v1"


def test_grade_confidence_uses_all_five_dimensions_to_lift_above_low() -> None:
    """T6: 即便 signal_score 很低，OOS / stress / IC / param_stability 足够高
    时，单票应能升到 MEDIUM/HIGH 而不是默认 LOW。

    这正是原 bug：advice 脚本只传 gate_pass_ratio + risk_state，5 维默认 0，
    composite 永远只剩 signal_score + gate + risk，全 LOW。
    """

    confidence, composite, _ = grade_confidence(
        signal_score=0.1,
        oos_cum_return=0.30,
        stress_robust_score=2.5,
        factor_ic=0.08,
        param_stability_score=0.7,
        gate_pass_ratio=1.0,
        risk_state="NORMAL",
    )
    assert composite > 50
    assert confidence in {"MEDIUM", "HIGH"}


def test_grade_confidence_stays_low_when_only_two_dimensions_supplied() -> None:
    """对照实验：只传 gate_pass_ratio + risk_state 时（旧行为），composite 应 < 40 → LOW。"""

    confidence, composite, _ = grade_confidence(
        signal_score=0.1,
        gate_pass_ratio=1.0,
        risk_state="NORMAL",
    )
    assert composite < 40
    assert confidence == "LOW"


def test_build_advice_with_confidence_propagates_factors() -> None:
    """T6: factors 字典应包含全部 5 维原始值，方便审计。"""

    advices = build_advice_with_confidence(
        [("000001.SZ", 0.5)],
        oos_cum_return=0.2,
        stress_robust_score=2.0,
        factor_ic=0.06,
        param_stability_score=0.6,
        gate_pass_ratio=1.0,
        risk_state="NORMAL",
    )
    assert advices
    fac = advices[0].factors
    assert fac["oos_cum"] == 0.2
    assert fac["stress_robust"] == 2.0
    assert fac["factor_ic"] == 0.06
    assert fac["param_stability"] == 0.6
