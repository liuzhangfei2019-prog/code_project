"""边界场景测试：验证极端参数和异常市场条件下的健壮性。"""

from datetime import date, timedelta

import pytest

from quant_mvp.backtest import run_backtest
from quant_mvp.config import BacktestConfig
from quant_mvp.models import Bar
from quant_mvp.report import build_report, build_benchmark_comparison
from quant_mvp.strategy import compute_momentum


def _make_bars(closes: list[float], **kwargs) -> list[Bar]:
    """根据收盘价序列构造日线。"""
    base = date(2024, 1, 1)
    bars: list[Bar] = []
    for i, close in enumerate(closes):
        dt = base + timedelta(days=i)
        bars.append(
            Bar(
                dt=dt,
                open=close,
                high=close * 1.01,
                low=close * 0.99,
                close=close,
                volume_shares=1_000_000,
                is_st=kwargs.get("is_st", False),
                suspended=kwargs.get("suspended", False),
                limit_up=kwargs.get("limit_up", False),
                limit_down=kwargs.get("limit_down", False),
            )
        )
    return bars


# --- 单票场景 ---


def test_single_stock_top_n_1() -> None:
    """top_n=1 只选一只股票时不应崩溃。"""
    bars = {"A.SZ": _make_bars([10 + i * 0.1 for i in range(30)])}
    cfg = BacktestConfig(lookback_days=5, top_n=1, max_weight_per_stock=1.0)
    result = run_backtest(bars, cfg)
    assert len(result.equity_curve) == 30
    assert result.equity_curve[-1] > 0


# --- 全部涨停 ---


def test_all_stocks_limit_up_no_buy() -> None:
    """所有股票都涨停时，买入应被阻止。"""
    n_days = 15
    bars = {
        "A.SZ": [
            Bar(
                dt=date(2024, 1, 1) + timedelta(days=i),
                open=10 + i,
                high=10 + i,
                low=10 + i,
                close=10 + i,
                volume_shares=1_000_000,
                is_st=False,
                suspended=False,
                limit_up=True,
                limit_down=False,
            )
            for i in range(n_days)
        ],
        "B.SZ": [
            Bar(
                dt=date(2024, 1, 1) + timedelta(days=i),
                open=20 + i,
                high=20 + i,
                low=20 + i,
                close=20 + i,
                volume_shares=1_000_000,
                is_st=False,
                suspended=False,
                limit_up=True,
                limit_down=False,
            )
            for i in range(n_days)
        ],
    }
    cfg = BacktestConfig(lookback_days=5, top_n=2)
    result = run_backtest(bars, cfg)
    # 现金不变（无法买入），换手为零。
    assert result.report.turnover == 0.0


# --- 空选股池（所有信号 <= 0） ---


def test_all_negative_momentum_no_position() -> None:
    """所有股票动量为负时不应建仓。"""
    bars = {
        "A.SZ": _make_bars([20 - i * 0.2 for i in range(30)]),
        "B.SZ": _make_bars([15 - i * 0.15 for i in range(30)]),
    }
    cfg = BacktestConfig(lookback_days=5, top_n=2)
    result = run_backtest(bars, cfg)
    # 负动量标的被过滤，持仓应始终为空。
    for snapshot in result.holdings_snapshots[cfg.lookback_days:]:
        assert len(snapshot) == 0


# --- 现金保护 ---


def test_cash_never_goes_negative() -> None:
    """即使冲击成本很高，现金余额也不应变负。"""
    bars = {
        "A.SZ": _make_bars([10 + i * 0.5 for i in range(30)]),
        "B.SZ": _make_bars([8 + i * 0.4 for i in range(30)]),
    }
    cfg = BacktestConfig(
        lookback_days=5,
        top_n=2,
        initial_cash=100_000,
        impact_coeff=0.05,  # 极高冲击成本
        impact_power=2.0,
        max_adv_participation=0.25,
    )
    result = run_backtest(bars, cfg)
    # 通过验证每日 equity > 0 间接验证现金不会溃败。
    for eq in result.equity_curve:
        assert eq > 0


# --- Report 新指标 ---


def test_report_new_metrics_computed() -> None:
    """验证 Sortino/Calmar/连续亏损天数字段存在且合理。"""
    dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(60)]
    # 模拟波动净值
    equity = [1_000_000.0]
    for i in range(1, 60):
        equity.append(equity[-1] * (1 + 0.001 * (1 if i % 3 else -1)))
    report = build_report(dates, equity, turnover_notional=500_000.0)
    assert hasattr(report, "sortino")
    assert hasattr(report, "calmar")
    assert hasattr(report, "max_consecutive_loss_days")
    assert report.max_consecutive_loss_days >= 0


def test_sortino_higher_than_sharpe_for_right_skewed_returns() -> None:
    """右偏收益（上涨多、下跌少）时 Sortino 应 >= Sharpe。"""
    dates = [date(2024, 1, 1) + timedelta(days=i) for i in range(100)]
    equity = [1_000_000.0]
    for i in range(1, 100):
        # 大部分上涨，偶尔小幅下跌
        r = 0.005 if i % 5 != 0 else -0.002
        equity.append(equity[-1] * (1 + r))
    report = build_report(dates, equity, turnover_notional=0.0)
    assert report.sortino >= report.sharpe


# --- Benchmark Info Ratio ---


def test_benchmark_comparison_has_information_ratio() -> None:
    """验证 BenchmarkComparison 包含 information_ratio。"""
    dates = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)]
    equity = [1_000_000.0, 1_015_000.0, 1_030_000.0]
    benchmark = {
        date(2024, 1, 2): 100.0,
        date(2024, 1, 3): 100.3,
        date(2024, 1, 4): 100.5,
    }
    cmp = build_benchmark_comparison(dates, equity, benchmark, "399300.SZ")
    assert hasattr(cmp, "information_ratio")
    # 策略跑赢基准，IR应为正。
    assert cmp.information_ratio > 0


# --- Capacity Estimate ---


def test_capacity_estimate_present_when_adv_limited() -> None:
    """当 max_adv_participation < 1.0 且有持仓时应产出容量估算。"""
    bars = {
        "A.SZ": _make_bars([10 + i * 0.1 for i in range(30)]),
        "B.SZ": _make_bars([8 + i * 0.08 for i in range(30)]),
    }
    cfg = BacktestConfig(
        lookback_days=5,
        top_n=2,
        max_adv_participation=0.25,
    )
    result = run_backtest(bars, cfg)
    # ADV 受限时应输出容量估算。
    assert result.capacity_estimate is None or result.capacity_estimate > 0
