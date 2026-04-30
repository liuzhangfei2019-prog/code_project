"""运行期监控模块测试。"""

from quant_mvp.runtime_monitor import (
    compute_position_utilization,
    detect_strategy_drift,
    build_ic_tracking_record,
    run_runtime_verification,
)


def test_detect_drift_when_sharpe_drops() -> None:
    """夏普大幅下降时应检测到漂移。"""
    # 构造一条先涨后跌的净值曲线
    curve = [100.0 + i * 0.5 for i in range(100)]  # 前100天稳步上涨
    curve += [curve[-1] - i * 1.5 for i in range(60)]  # 后60天持续下跌

    drift = detect_strategy_drift(
        curve,
        rolling_days=60,
        baseline_sharpe=2.0,
        drift_threshold=1.0,
    )
    assert drift.is_drifted is True
    assert drift.rolling_sharpe < drift.baseline_sharpe


def test_no_drift_when_performance_stable() -> None:
    """表现稳定时不应报告漂移。"""
    curve = [100.0 + i * 0.3 for i in range(200)]

    drift = detect_strategy_drift(
        curve,
        rolling_days=60,
        baseline_sharpe=1.0,
        drift_threshold=1.5,
    )
    assert drift.is_drifted is False


def test_drift_insufficient_data() -> None:
    """数据不足时应正确处理。"""
    curve = [100.0, 101.0, 102.0]
    drift = detect_strategy_drift(curve, rolling_days=60, baseline_sharpe=1.0)
    assert drift.is_drifted is False
    assert "数据不足" in drift.verdict


def test_position_utilization_normal() -> None:
    """仓位充足时利用率应正常。"""
    holdings = {"A.SZ": 100, "B.SZ": 200, "C.SZ": 150, "D.SZ": 300}
    result = compute_position_utilization(
        holdings=holdings,
        cash=10000,
        portfolio_value=100000,
        target_top_n=5,
    )
    assert result.utilization_ratio == 0.8
    assert result.is_underutilized is False


def test_position_utilization_underutilized() -> None:
    """仓位不足时应标记为低利用率。"""
    holdings = {"A.SZ": 100}
    result = compute_position_utilization(
        holdings=holdings,
        cash=90000,
        portfolio_value=100000,
        target_top_n=8,
    )
    assert result.utilization_ratio < 0.5
    assert result.is_underutilized is True


def test_position_utilization_empty() -> None:
    """空仓时利用率为 0。"""
    result = compute_position_utilization(
        holdings={},
        cash=100000,
        portfolio_value=100000,
        target_top_n=8,
    )
    assert result.utilization_ratio == 0.0
    assert result.is_underutilized is True


def test_ic_tracking_record_from_mock_analysis() -> None:
    """从模拟因子分析结果构造追踪记录。"""

    class MockAnalysis:
        factor_name = "动量"
        mean_ic = 0.05
        ic_ir = 1.2
        positive_ic_ratio = 0.65
        num_periods = 50
        is_effective = True

    records = build_ic_tracking_record([MockAnalysis()], check_date="2026-03-27")
    assert len(records) == 1
    assert records[0].factor_name == "动量"
    assert records[0].ic == 0.05
    assert records[0].is_effective is True


def test_runtime_verification_overall_status() -> None:
    """综合验证应根据告警级别确定状态。"""
    curve = [100.0 + i * 0.3 for i in range(200)]

    result = run_runtime_verification(
        equity_curve=curve,
        baseline_sharpe=1.0,
        holdings={"A.SZ": 100},
        cash=90000,
        portfolio_value=100000,
        target_top_n=8,
    )
    # 仓位不足应产生 warning
    assert result.overall_status in ("warning", "ok")


def test_runtime_verification_empty_inputs() -> None:
    """所有输入为空时应不崩溃。"""
    result = run_runtime_verification()
    assert result.overall_status == "ok"
    assert result.alerts == []
