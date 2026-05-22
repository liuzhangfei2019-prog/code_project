"""因子分析模块测试。"""

from datetime import date, timedelta

from quant_mvp.models import Bar
from quant_mvp.config import BacktestConfig
from quant_mvp.factor_analysis import (
    _spearman_rank_correlation,
    compute_factor_ic,
    compute_momentum_factor_scores,
    compute_volatility_factor_scores,
    compute_reversal_factor_scores,
    analyze_factor,
    analyze_all_factors,
    format_factor_report,
)


def _make_trending_bars(base_price: float, trend: float, n: int) -> list[Bar]:
    """构造具有趋势特征的日线序列。"""
    bars: list[Bar] = []
    dt = date(2024, 1, 1)
    for i in range(n):
        p = base_price + trend * i
        bars.append(Bar(
            dt=dt + timedelta(days=i),
            open=p,
            high=p * 1.01,
            low=p * 0.99,
            close=p,
            volume_shares=1_000_000,
            is_st=False, suspended=False, limit_up=False, limit_down=False,
        ))
    return bars


def test_spearman_perfect_positive() -> None:
    """完美正相关应返回约 1.0。"""
    x = [1.0, 2.0, 3.0, 4.0, 5.0]
    y = [10.0, 20.0, 30.0, 40.0, 50.0]
    corr = _spearman_rank_correlation(x, y)
    assert abs(corr - 1.0) < 0.01


def test_spearman_perfect_negative() -> None:
    """完美负相关应返回约 -1.0。"""
    x = [1.0, 2.0, 3.0, 4.0, 5.0]
    y = [50.0, 40.0, 30.0, 20.0, 10.0]
    corr = _spearman_rank_correlation(x, y)
    assert abs(corr + 1.0) < 0.01


def test_spearman_too_short_returns_zero() -> None:
    """数据过短应返回 0。"""
    assert _spearman_rank_correlation([1.0], [2.0]) == 0.0


def test_momentum_factor_scores() -> None:
    """动量因子应区分上涨和下跌标的。"""
    bars = {
        "UP.SZ": _make_trending_bars(10, 0.2, 80),
        "DOWN.SZ": _make_trending_bars(20, -0.1, 80),
        "FLAT.SZ": _make_trending_bars(15, 0.0, 80),
    }
    scores = compute_momentum_factor_scores(bars, 60, lookback=20)
    assert "UP.SZ" in scores
    assert "DOWN.SZ" in scores
    # 上涨标的动量应高于下跌标的
    assert scores["UP.SZ"] > scores["DOWN.SZ"]


def test_volatility_factor_scores() -> None:
    """波动率因子应区分高波和低波标的。"""
    # 低波标的
    low_vol = _make_trending_bars(10, 0.01, 80)
    # 高波标的 - 每隔一天大幅波动
    high_vol: list[Bar] = []
    dt = date(2024, 1, 1)
    for i in range(80):
        p = 20 + (2 if i % 2 == 0 else -2)
        high_vol.append(Bar(
            dt=dt + timedelta(days=i),
            open=p, high=p * 1.05, low=p * 0.95, close=p,
            volume_shares=1_000_000,
            is_st=False, suspended=False, limit_up=False, limit_down=False,
        ))

    bars = {"LOWVOL.SZ": low_vol, "HIGHVOL.SZ": high_vol}
    scores = compute_volatility_factor_scores(bars, 60, lookback=20)

    # 低波标的得分应更高（波动率取负值）
    assert scores.get("LOWVOL.SZ", -999) > scores.get("HIGHVOL.SZ", -999)


def test_reversal_factor_scores() -> None:
    """反转因子应识别短期超跌标的。"""
    # 短期连跌
    drop_bars = _make_trending_bars(20, -0.3, 80)
    # 短期连涨
    rise_bars = _make_trending_bars(10, 0.3, 80)

    bars = {"DROP.SZ": drop_bars, "RISE.SZ": rise_bars}
    scores = compute_reversal_factor_scores(bars, 60, lookback=5)

    # 跌多的标的在反转因子中得分应更高
    assert scores.get("DROP.SZ", -999) > scores.get("RISE.SZ", -999)


def test_compute_factor_ic_returns_result() -> None:
    """IC 计算应返回有效结果。"""
    # 构造10个标的，动量越高未来收益越高
    bars: dict[str, list[Bar]] = {}
    for j in range(15):
        trend = 0.05 + j * 0.02
        symbol = f"S{j:02d}.SZ"
        bars[symbol] = _make_trending_bars(10 + j, trend, 100)

    scores = compute_momentum_factor_scores(bars, 60, lookback=20)
    result = compute_factor_ic(bars, scores, 60, forward_days=5)

    assert result is not None
    assert result.num_stocks >= 10
    # IC 值应在合理范围
    assert -1.0 <= result.ic <= 1.0


def test_analyze_factor_produces_report() -> None:
    """analyze_factor 应产生完整报告。"""
    bars: dict[str, list[Bar]] = {}
    for j in range(20):
        symbol = f"S{j:02d}.SZ"
        bars[symbol] = _make_trending_bars(10 + j, 0.02 + j * 0.005, 200)

    analysis = analyze_factor(
        bars, "动量",
        lambda b, idx: compute_momentum_factor_scores(b, idx, 20),
        start_idx=60, step=10, forward_days=5,
    )
    assert analysis.factor_name == "动量"
    assert analysis.num_periods > 0
    assert -1.0 <= analysis.mean_ic <= 1.0


def test_analyze_all_factors_produces_list() -> None:
    """analyze_all_factors 应返回多因子分析列表。"""
    bars: dict[str, list[Bar]] = {}
    for j in range(15):
        symbol = f"S{j:02d}.SZ"
        bars[symbol] = _make_trending_bars(10 + j, 0.01 + j * 0.003, 200)

    config = BacktestConfig(lookback_days=20, signal_vol_lookback_days=20)
    results = analyze_all_factors(bars, config, forward_days=5)

    assert len(results) >= 3  # 动量、低波动、短期反转
    for r in results:
        assert r.factor_name
        assert r.num_periods >= 0


def test_format_factor_report_not_empty() -> None:
    """格式化报告应非空。"""
    bars: dict[str, list[Bar]] = {}
    for j in range(15):
        symbol = f"S{j:02d}.SZ"
        bars[symbol] = _make_trending_bars(10 + j, 0.01 + j * 0.003, 200)

    config = BacktestConfig(lookback_days=20)
    results = analyze_all_factors(bars, config, forward_days=5)
    report_text = format_factor_report(results)

    assert "因子有效性分析报告" in report_text
    assert len(report_text) > 50
