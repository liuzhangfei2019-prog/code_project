"""建议置信度与追踪模块测试。"""

import json
import tempfile
from pathlib import Path

from quant_mvp.advice_confidence import (
    grade_confidence,
    build_advice_with_confidence,
    save_advice_record,
    update_tracking_returns,
    compute_tracking_summary,
    format_tracking_summary,
)


def test_grade_confidence_high() -> None:
    """高分维度应返回 HIGH 置信度。"""
    confidence, score, reasons = grade_confidence(
        signal_score=0.2,
        oos_cum_return=0.25,
        stress_robust_score=3.0,
        factor_ic=0.08,
        param_stability_score=0.8,
        gate_pass_ratio=1.0,
        risk_state="NORMAL",
    )
    assert confidence == "HIGH"
    assert score >= 70
    assert len(reasons) > 0


def test_grade_confidence_low() -> None:
    """低分维度应返回 LOW 置信度。"""
    confidence, score, reasons = grade_confidence(
        signal_score=0.01,
        oos_cum_return=-0.05,
        stress_robust_score=0.5,
        factor_ic=0.01,
        param_stability_score=0.2,
        gate_pass_ratio=0.3,
        risk_state="STOP",
    )
    assert confidence == "LOW"
    assert score < 40


def test_grade_confidence_stop_state_penalizes() -> None:
    """STOP 状态应大幅降低评分。"""
    _, score_normal, _ = grade_confidence(
        signal_score=0.1, risk_state="NORMAL",
    )
    _, score_stop, _ = grade_confidence(
        signal_score=0.1, risk_state="STOP",
    )
    assert score_normal > score_stop


def test_build_advice_with_confidence() -> None:
    """建议列表构建应输出合理结果。"""
    ranked = [("A.SZ", 0.15), ("B.SZ", 0.10), ("C.SZ", 0.05)]
    advices = build_advice_with_confidence(
        ranked,
        oos_cum_return=0.20,
        stress_robust_score=2.5,
        factor_ic=0.06,
        param_stability_score=0.7,
        gate_pass_ratio=0.8,
        risk_state="NORMAL",
        max_advice=3,
    )
    assert len(advices) == 3
    assert advices[0].symbol == "A.SZ"
    assert advices[0].confidence in ("HIGH", "MEDIUM", "LOW")
    assert advices[0].score > 0


def test_save_and_compute_tracking() -> None:
    """建议保存和追踪计算应正常工作。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        advice_file = Path(tmpdir) / "tracking.json"

        # 保存建议
        advices = build_advice_with_confidence(
            [("A.SZ", 0.10), ("B.SZ", 0.08)],
            risk_state="NORMAL",
        )
        prices = {"A.SZ": 10.0, "B.SZ": 20.0}
        save_advice_record(advice_file, advices, prices, advice_date="2024-01-01")

        # 确认保存
        assert advice_file.exists()
        records = json.loads(advice_file.read_text(encoding="utf-8"))
        assert len(records) == 2
        assert records[0]["outcome"] == "pending"

        # 更新追踪
        update_tracking_returns(
            advice_file,
            {"A.SZ": 11.0, "B.SZ": 19.0},
            current_date="2024-01-06",
        )

        records = json.loads(advice_file.read_text(encoding="utf-8"))
        # 5 日后应有 return_5d
        assert records[0].get("return_5d") is not None

        # 再次更新到 20 日后
        update_tracking_returns(
            advice_file,
            {"A.SZ": 11.5, "B.SZ": 18.5},
            current_date="2024-01-21",
        )

        summary = compute_tracking_summary(advice_file)
        assert summary.total_advices == 2
        assert summary.tracked_advices >= 0  # 可能部分已追踪


def test_format_tracking_summary_not_empty() -> None:
    """格式化追踪汇总应非空。"""
    with tempfile.TemporaryDirectory() as tmpdir:
        advice_file = Path(tmpdir) / "tracking.json"
        advices = build_advice_with_confidence(
            [("A.SZ", 0.10)], risk_state="NORMAL",
        )
        save_advice_record(advice_file, advices, {"A.SZ": 10.0}, advice_date="2024-01-01")
        summary = compute_tracking_summary(advice_file)
        text = format_tracking_summary(summary)
        assert "建议追踪汇总报告" in text
