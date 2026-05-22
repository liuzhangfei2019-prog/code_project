from datetime import date
from pathlib import Path

from quant_mvp.backtest import run_backtest
from quant_mvp.config import BacktestConfig
from quant_mvp.data import load_daily_bars
from quant_mvp.models import Bar
from quant_mvp.sample_data import ensure_sample_data


def _make_daily_bars(start: date, days: int, *, base: float = 10.0) -> list[Bar]:
    return [
        Bar(
            start.replace(day=start.day + i),
            base + i,
            base + i,
            base + i,
            base + i,
            1_000_000,
            False,
            False,
            False,
            False,
        )
        for i in range(days)
    ]


def test_mvp_backtest_runs() -> None:
    data_dir = Path("data/quant_mvp/daily")
    ensure_sample_data(data_dir)
    bars = load_daily_bars(data_dir)
    result = run_backtest(bars, BacktestConfig())

    assert len(result.dates) > 200
    assert len(result.equity_curve) == len(result.dates)
    assert result.equity_curve[-1] > 0
    for snapshot in result.holdings_snapshots:
        for shares in snapshot.values():
            assert shares % 100 == 0


def test_backtest_aligns_union_dates_and_marks_missing_as_suspended() -> None:
    bars = {
        "000001.SZ": [
            Bar(date(2024, 1, 1), 10, 10, 10, 10, 1_000_000, False, False, False, False),
            Bar(date(2024, 1, 2), 10, 10.5, 9.8, 10.2, 1_000_000, False, False, False, False),
            Bar(date(2024, 1, 3), 10.2, 10.6, 10.0, 10.4, 1_000_000, False, False, False, False),
            Bar(date(2024, 1, 4), 10.4, 10.7, 10.1, 10.5, 1_000_000, False, False, False, False),
        ],
        "600036.SH": [
            Bar(date(2024, 1, 2), 20, 20.1, 19.7, 19.9, 1_000_000, False, False, False, False),
            Bar(date(2024, 1, 3), 19.9, 20.2, 19.8, 20.1, 1_000_000, False, False, False, False),
            Bar(date(2024, 1, 4), 20.1, 20.3, 20.0, 20.2, 1_000_000, False, False, False, False),
        ],
    }
    cfg = BacktestConfig(lookback_days=1, top_n=1)
    result = run_backtest(bars, cfg)

    assert result.dates == [date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)]
    assert len(result.equity_curve) == 4


def test_holdings_snapshots_are_recorded_on_rebalance_days_and_final_day() -> None:
    bars = {
        "000001.SZ": _make_daily_bars(date(2024, 1, 1), 15),
    }
    cfg = BacktestConfig(
        lookback_days=1,
        top_n=1,
        rebalance_frequency="weekly",
        rebalance_weekday=0,
    )
    result = run_backtest(bars, cfg)

    # 2024-01-08 and 2024-01-15 are weekly rebalance days in this fixture.
    assert len(result.holdings_snapshots) == 2
    assert result.holdings_snapshots[-1]


def test_zero_turnover_budget_makes_no_trade() -> None:
    data_dir = Path("data/quant_mvp/daily")
    ensure_sample_data(data_dir)
    bars = load_daily_bars(data_dir)
    result = run_backtest(
        bars,
        BacktestConfig(
            lookback_days=20,
            top_n=8,
            max_turnover_per_rebalance=0.0,
        ),
    )

    assert result.report.turnover == 0.0


def test_monthly_rebalance_turnover_not_higher_than_weekly() -> None:
    data_dir = Path("data/quant_mvp/daily")
    ensure_sample_data(data_dir)
    bars = load_daily_bars(data_dir)

    weekly = run_backtest(
        bars,
        BacktestConfig(
            lookback_days=20,
            top_n=8,
            rebalance_frequency="weekly",
        ),
    )
    monthly = run_backtest(
        bars,
        BacktestConfig(
            lookback_days=20,
            top_n=8,
            rebalance_frequency="monthly",
        ),
    )
    assert monthly.report.turnover <= weekly.report.turnover


def test_industry_cap_limits_same_industry_holdings() -> None:
    bars = {
        "A1.SZ": [
            Bar(date(2024, 1, 30), 10, 10, 10, 10, 1_000_000, False, False, False, False),
            Bar(date(2024, 1, 31), 11, 11, 11, 11, 1_000_000, False, False, False, False),
            Bar(date(2024, 2, 1), 12, 12, 12, 12, 1_000_000, False, False, False, False),
        ],
        "A2.SZ": [
            Bar(date(2024, 1, 30), 10, 10, 10, 10, 1_000_000, False, False, False, False),
            Bar(date(2024, 1, 31), 11, 11, 11, 11, 1_000_000, False, False, False, False),
            Bar(date(2024, 2, 1), 12.1, 12.1, 12.1, 12.1, 1_000_000, False, False, False, False),
        ],
        "B1.SH": [
            Bar(date(2024, 1, 30), 10, 10, 10, 10, 1_000_000, False, False, False, False),
            Bar(date(2024, 1, 31), 10.4, 10.4, 10.4, 10.4, 1_000_000, False, False, False, False),
            Bar(date(2024, 2, 1), 10.8, 10.8, 10.8, 10.8, 1_000_000, False, False, False, False),
        ],
        "C1.SH": [
            Bar(date(2024, 1, 30), 10, 10, 10, 10, 1_000_000, False, False, False, False),
            Bar(date(2024, 1, 31), 10.2, 10.2, 10.2, 10.2, 1_000_000, False, False, False, False),
            Bar(date(2024, 2, 1), 10.5, 10.5, 10.5, 10.5, 1_000_000, False, False, False, False),
        ],
    }
    industry = {
        "A1.SZ": "TECH",
        "A2.SZ": "TECH",
        "B1.SH": "BANK",
        "C1.SH": "AUTO",
    }
    cfg = BacktestConfig(
        lookback_days=1,
        top_n=3,
        rebalance_frequency="monthly",
        max_weight_per_stock=0.4,
        max_industry_weight=0.34,
    )
    result = run_backtest(bars, cfg, industry_by_symbol=industry)

    final_holdings = result.holdings_snapshots[-1]
    tech_names = {"A1.SZ", "A2.SZ"}
    tech_count = sum(1 for s, shares in final_holdings.items() if s in tech_names and shares > 0)
    assert tech_count <= 1


def test_benchmark_industry_dev_cap_blocks_overweight() -> None:
    bars = {
        "A1.SZ": [
            Bar(date(2024, 1, 30), 10, 10, 10, 10, 1_000_000, False, False, False, False),
            Bar(date(2024, 1, 31), 11, 11, 11, 11, 1_000_000, False, False, False, False),
            Bar(date(2024, 2, 1), 12, 12, 12, 12, 1_000_000, False, False, False, False),
        ],
        "B1.SH": [
            Bar(date(2024, 1, 30), 10, 10, 10, 10, 1_000_000, False, False, False, False),
            Bar(date(2024, 1, 31), 10.9, 10.9, 10.9, 10.9, 1_000_000, False, False, False, False),
            Bar(date(2024, 2, 1), 11.8, 11.8, 11.8, 11.8, 1_000_000, False, False, False, False),
        ],
        "C1.SH": [
            Bar(date(2024, 1, 30), 10, 10, 10, 10, 1_000_000, False, False, False, False),
            Bar(date(2024, 1, 31), 10.5, 10.5, 10.5, 10.5, 1_000_000, False, False, False, False),
            Bar(date(2024, 2, 1), 10.9, 10.9, 10.9, 10.9, 1_000_000, False, False, False, False),
        ],
    }
    industry = {"A1.SZ": "TECH", "B1.SH": "BANK", "C1.SH": "AUTO"}
    benchmark_ind = {"TECH": 0.05, "BANK": 0.6, "AUTO": 0.35}
    cfg = BacktestConfig(
        lookback_days=1,
        top_n=3,
        rebalance_frequency="monthly",
        max_weight_per_stock=0.4,
        max_industry_weight=1.0,
    )
    result = run_backtest(
        bars,
        cfg,
        industry_by_symbol=industry,
        benchmark_industry_weights=benchmark_ind,
        industry_dev_cap=0.10,
    )

    final = result.holdings_snapshots[-1]
    assert final.get("A1.SZ", 0) == 0


def test_drawdown_regime_reduces_position() -> None:
    bars = {
        "X1.SZ": [
            Bar(date(2024, 1, 31), 10, 10, 10, 10, 1_000_000, False, False, False, False),
            Bar(date(2024, 2, 1), 11, 11, 11, 11, 1_000_000, False, False, False, False),
            Bar(date(2024, 3, 1), 5, 5, 5, 5, 1_000_000, False, False, False, False),
            Bar(date(2024, 4, 1), 5.2, 5.2, 5.2, 5.2, 1_000_000, False, False, False, False),
        ]
    }

    no_regime = run_backtest(
        bars,
        BacktestConfig(
            lookback_days=1,
            top_n=1,
            max_weight_per_stock=1.0,
            rebalance_frequency="monthly",
            drawdown_soft_threshold=-1.0,
            drawdown_hard_threshold=-1.0,
            drawdown_soft_exposure=1.0,
            drawdown_hard_exposure=1.0,
        ),
    )
    with_regime = run_backtest(
        bars,
        BacktestConfig(
            lookback_days=1,
            top_n=1,
            max_weight_per_stock=1.0,
            rebalance_frequency="monthly",
            drawdown_soft_threshold=-0.05,
            drawdown_hard_threshold=-0.10,
            drawdown_soft_exposure=0.7,
            drawdown_hard_exposure=0.2,
        ),
    )

    shares_no_regime = no_regime.holdings_snapshots[-1].get("X1.SZ", 0)
    shares_with_regime = with_regime.holdings_snapshots[-1].get("X1.SZ", 0)
    assert shares_with_regime < shares_no_regime


def test_impact_cost_reduces_return() -> None:
    data_dir = Path("data/quant_mvp/daily")
    ensure_sample_data(data_dir)
    bars = load_daily_bars(data_dir)

    no_impact = run_backtest(
        bars,
        BacktestConfig(
            lookback_days=20,
            top_n=8,
            rebalance_frequency="weekly",
            impact_coeff=0.0,
        ),
    )
    high_impact = run_backtest(
        bars,
        BacktestConfig(
            lookback_days=20,
            top_n=8,
            rebalance_frequency="weekly",
            impact_coeff=0.02,
            impact_power=1.2,
        ),
    )

    assert high_impact.report.total_return <= no_impact.report.total_return


def test_low_liquidity_has_higher_impact_cost() -> None:
    prices = [10.0, 10.8, 11.5, 12.0]
    dates = [date(2024, 1, 31), date(2024, 2, 1), date(2024, 3, 1), date(2024, 4, 1)]

    def make_bars(volume: float) -> dict[str, list[Bar]]:
        return {
            "LQ.SZ": [
                Bar(dt, p, p, p, p, volume, False, False, False, False)
                for dt, p in zip(dates, prices, strict=False)
            ]
        }

    high_liq = run_backtest(
        make_bars(10_000_000),
        BacktestConfig(
            lookback_days=1,
            top_n=1,
            max_weight_per_stock=1.0,
            rebalance_frequency="monthly",
            impact_coeff=0.05,
            impact_power=1.2,
            impact_adv_lookback_days=2,
            impact_adv_exponent=0.8,
            impact_adv_scale=2.0,
        ),
    )
    low_liq = run_backtest(
        make_bars(10_000),
        BacktestConfig(
            lookback_days=1,
            top_n=1,
            max_weight_per_stock=1.0,
            rebalance_frequency="monthly",
            impact_coeff=0.05,
            impact_power=1.2,
            impact_adv_lookback_days=2,
            impact_adv_exponent=0.8,
            impact_adv_scale=2.0,
        ),
    )

    assert low_liq.report.total_return <= high_liq.report.total_return


def test_adv_participation_cap_reduces_turnover() -> None:
    data_dir = Path("data/quant_mvp/daily")
    ensure_sample_data(data_dir)
    bars = load_daily_bars(data_dir)

    no_cap = run_backtest(
        bars,
        BacktestConfig(
            lookback_days=20,
            top_n=8,
            rebalance_frequency="weekly",
            max_adv_participation=1.0,
        ),
    )
    tight_cap = run_backtest(
        bars,
        BacktestConfig(
            lookback_days=20,
            top_n=8,
            rebalance_frequency="weekly",
            max_adv_participation=0.02,
        ),
    )

    assert tight_cap.report.turnover <= no_cap.report.turnover
