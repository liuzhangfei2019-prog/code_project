from datetime import date

from quant_mvp.interpretation import explain_backtest, explain_grid_best, explain_stress_best, explain_walkforward
from quant_mvp.report import BacktestReport, BenchmarkComparison


def test_explain_backtest_returns_lines() -> None:
    rep = BacktestReport(
        start=date(2024, 1, 1),
        end=date(2024, 12, 31),
        total_return=0.15,
        annual_return=0.16,
        max_drawdown=-0.12,
        sharpe=1.05,
        sortino=1.30,
        calmar=1.33,
        max_consecutive_loss_days=4,
        turnover=5.0,
    )
    bm = BenchmarkComparison(
        benchmark_code="399300.SZ",
        benchmark_total_return=0.08,
        benchmark_annual_return=0.08,
        excess_total_return=0.07,
        excess_annual_return=0.08,
        information_ratio=0.85,
    )
    lines = explain_backtest(rep, bm)
    assert len(lines) >= 4


def test_explain_walkforward_returns_lines() -> None:
    rows = [{"oos_total_return": 0.02, "oos_cum_return": 0.03}, {"oos_total_return": -0.01, "oos_cum_return": 0.02}]
    lines = explain_walkforward(rows)
    assert lines


def test_explain_grid_and_stress_returns_lines() -> None:
    grid_lines = explain_grid_best({"sharpe": 0.9, "annual_return": 0.12, "max_drawdown": -0.18})
    stress_lines = explain_stress_best({"robust_score": 0.32, "std_sharpe": 0.18, "worst_drawdown": -0.16})
    assert grid_lines
    assert stress_lines
