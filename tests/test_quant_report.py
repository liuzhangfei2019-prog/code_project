from datetime import date

from quant_mvp.report import build_benchmark_comparison


def test_build_benchmark_comparison() -> None:
    dates = [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)]
    equity = [1_000_000.0, 1_010_000.0, 1_020_000.0]
    benchmark = {
        date(2024, 1, 2): 100.0,
        date(2024, 1, 3): 100.5,
        date(2024, 1, 4): 100.8,
    }

    cmp = build_benchmark_comparison(
        dates=dates,
        equity_curve=equity,
        benchmark_close_by_date=benchmark,
        benchmark_code="399300.SZ",
    )

    assert cmp.benchmark_code == "399300.SZ"
    assert cmp.benchmark_total_return > 0
    assert cmp.excess_total_return > 0
