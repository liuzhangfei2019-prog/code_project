"""策略信号层测试。"""

from datetime import date, timedelta

from quant_mvp.config import BacktestConfig
from quant_mvp.models import Bar
from quant_mvp.strategy import compute_market_regime, compute_momentum


def _make_bars(closes: list[float]) -> list[Bar]:
    """根据收盘价序列构造简化日线数据。"""

    base = date(2024, 1, 1)
    bars: list[Bar] = []
    for i, close in enumerate(closes):
        dt = base + timedelta(days=i)
        bars.append(
            Bar(
                dt=dt,
                open=close,
                high=close,
                low=close,
                close=close,
                volume_shares=1_000_000,
                is_st=False,
                suspended=False,
                limit_up=False,
                limit_down=False,
            )
        )
    return bars


def test_mom_vol_penalizes_high_volatility_symbol() -> None:
    """在动量近似时，mom_vol 应优先低波动标的。"""

    bars_by_symbol = {
        "LOW.SZ": _make_bars([10, 10.3, 10.6, 10.9, 11.2, 11.5]),
        "HIGH.SZ": _make_bars([10, 12.0, 9.5, 12.5, 10.5, 11.6]),
    }

    cfg = BacktestConfig(
        lookback_days=5,
        signal_mode="mom_vol",
        signal_vol_lookback_days=5,
        signal_vol_penalty=3.0,
    )
    ranked = compute_momentum(bars_by_symbol, idx=5, config=cfg)

    assert ranked
    assert ranked[0][0] == "LOW.SZ"


def test_momentum_mode_keeps_original_behavior() -> None:
    """默认 momentum 模式下按纯动量排序。"""

    bars_by_symbol = {
        "A.SZ": _make_bars([10, 10.1, 10.2, 10.3, 10.4, 10.5]),
        "B.SZ": _make_bars([10, 10.2, 10.4, 10.6, 10.8, 11.2]),
    }

    cfg = BacktestConfig(lookback_days=5, signal_mode="momentum")
    ranked = compute_momentum(bars_by_symbol, idx=5, config=cfg)

    assert ranked[0][0] == "B.SZ"


def test_trend_filter_blocks_symbol_below_ma() -> None:
    """开启趋势过滤后，跌破均线的标的不应入选。"""

    bars_by_symbol = {
        "UP.SZ": _make_bars([10, 10.2, 10.4, 10.6, 10.8, 11.0]),
        "DOWN.SZ": _make_bars([10, 10.2, 10.4, 10.1, 9.9, 9.8]),
    }

    cfg = BacktestConfig(
        lookback_days=5,
        enable_trend_filter=True,
        trend_ma_days=3,
    )
    ranked = compute_momentum(bars_by_symbol, idx=5, config=cfg)
    names = {name for name, _ in ranked}

    assert "UP.SZ" in names
    assert "DOWN.SZ" not in names


def test_multifactor_score_can_override_tech_rank() -> None:
    """启用多因子后，可通过外部因子权重改变排序。"""

    bars_by_symbol = {
        "A.SZ": _make_bars([10, 10.2, 10.4, 10.6, 10.8, 11.0]),
        "B.SZ": _make_bars([10, 10.3, 10.6, 10.9, 11.2, 11.5]),
    }
    factor_scores = {
        "A.SZ": {"fundamental": 2.0, "event": 1.0, "alternative": 1.0, "institutional": 0.5, "chip": 0.5},
        "B.SZ": {"fundamental": -2.0, "event": -1.0, "alternative": -1.0, "institutional": -0.5, "chip": -0.5},
    }
    cfg = BacktestConfig(
        lookback_days=5,
        enable_multifactor=True,
        signal_weight_momentum=0.1,
        factor_weight_fundamental=0.6,
        factor_weight_event=0.2,
        factor_weight_alternative=0.2,
    )
    ranked = compute_momentum(bars_by_symbol, idx=5, config=cfg, factor_scores_by_symbol=factor_scores)
    assert ranked[0][0] == "A.SZ"


# ===================== 新功能测试 =====================


def test_mean_reversion_favors_oversold() -> None:
    """启用反转因子后，近期超跌的标的应获得更高综合得分。"""

    # A: 近5日持续上涨（动量高，反转低）
    # B: 近5日大跌后反弹（动量低，反转高）
    bars_a = _make_bars([10, 10.5, 11.0, 11.5, 12.0, 12.5, 13.0, 13.5, 14.0, 14.5, 15.0])
    bars_b = _make_bars([10, 10.5, 11.0, 11.5, 12.0, 10.0, 9.5, 9.2, 9.0, 8.8, 9.0])

    bars_by_symbol = {"STRONG.SZ": bars_a, "WEAK.SZ": bars_b}

    # 纯动量模式：STRONG胜
    cfg_mom = BacktestConfig(lookback_days=10, signal_mode="momentum")
    ranked_mom = compute_momentum(bars_by_symbol, idx=10, config=cfg_mom)
    assert ranked_mom[0][0] == "STRONG.SZ"

    # 启用反转后（高权重）：WEAK应逆袭，因为近5日暴跌→反转得分高
    cfg_rev = BacktestConfig(
        lookback_days=10,
        signal_mode="momentum",
        enable_mean_reversion=True,
        mean_reversion_lookback=5,
        mean_reversion_weight=0.8,
    )
    ranked_rev = compute_momentum(bars_by_symbol, idx=10, config=cfg_rev)
    assert ranked_rev[0][0] == "WEAK.SZ"


def test_mean_reversion_weight_zero_equals_pure_momentum() -> None:
    """反转权重为0时应退化为纯动量。"""
    bars_by_symbol = {
        "A.SZ": _make_bars([10, 10.1, 10.2, 10.3, 10.4, 10.5]),
        "B.SZ": _make_bars([10, 10.2, 10.4, 10.6, 10.8, 11.2]),
    }
    cfg_mom = BacktestConfig(lookback_days=5, signal_mode="momentum")
    cfg_rev0 = BacktestConfig(
        lookback_days=5,
        signal_mode="momentum",
        enable_mean_reversion=True,
        mean_reversion_weight=0.0,
    )
    r1 = compute_momentum(bars_by_symbol, idx=5, config=cfg_mom)
    r2 = compute_momentum(bars_by_symbol, idx=5, config=cfg_rev0)
    assert [s for s, _ in r1] == [s for s, _ in r2]


def test_market_regime_bull() -> None:
    """多数股票上涨时识别为牛市。"""
    base = date(2024, 1, 1)
    bars_by_symbol = {}
    for i in range(8):
        closes = [10 + j * 0.5 for j in range(65)]
        bars = [Bar(dt=base + timedelta(days=j), open=c, high=c, low=c, close=c,
                    volume_shares=1_000_000, is_st=False, suspended=False, limit_up=False, limit_down=False)
                for j, c in enumerate(closes)]
        bars_by_symbol[f"UP{i}.SZ"] = bars
    for i in range(2):
        closes = [10 - j * 0.05 for j in range(65)]
        bars = [Bar(dt=base + timedelta(days=j), open=c, high=c, low=c, close=c,
                    volume_shares=1_000_000, is_st=False, suspended=False, limit_up=False, limit_down=False)
                for j, c in enumerate(closes)]
        bars_by_symbol[f"DN{i}.SZ"] = bars

    regime = compute_market_regime(bars_by_symbol, idx=64, lookback=60)
    assert regime == "bull"


def test_market_regime_bear() -> None:
    """多数股票下跌时识别为熊市。"""
    base = date(2024, 1, 1)
    bars_by_symbol = {}
    for i in range(2):
        closes = [10 + j * 0.5 for j in range(65)]
        bars = [Bar(dt=base + timedelta(days=j), open=c, high=c, low=c, close=c,
                    volume_shares=1_000_000, is_st=False, suspended=False, limit_up=False, limit_down=False)
                for j, c in enumerate(closes)]
        bars_by_symbol[f"UP{i}.SZ"] = bars
    for i in range(8):
        closes = [10 - j * 0.05 for j in range(65)]
        bars = [Bar(dt=base + timedelta(days=j), open=c, high=c, low=c, close=c,
                    volume_shares=1_000_000, is_st=False, suspended=False, limit_up=False, limit_down=False)
                for j, c in enumerate(closes)]
        bars_by_symbol[f"DN{i}.SZ"] = bars

    regime = compute_market_regime(bars_by_symbol, idx=64, lookback=60)
    assert regime == "bear"


def test_market_regime_neutral() -> None:
    """涨跌比在中间区域时识别为震荡。"""
    base = date(2024, 1, 1)
    bars_by_symbol = {}
    for i in range(5):
        closes = [10 + j * 0.5 for j in range(65)]
        bars = [Bar(dt=base + timedelta(days=j), open=c, high=c, low=c, close=c,
                    volume_shares=1_000_000, is_st=False, suspended=False, limit_up=False, limit_down=False)
                for j, c in enumerate(closes)]
        bars_by_symbol[f"UP{i}.SZ"] = bars
    for i in range(5):
        closes = [10 - j * 0.05 for j in range(65)]
        bars = [Bar(dt=base + timedelta(days=j), open=c, high=c, low=c, close=c,
                    volume_shares=1_000_000, is_st=False, suspended=False, limit_up=False, limit_down=False)
                for j, c in enumerate(closes)]
        bars_by_symbol[f"DN{i}.SZ"] = bars

    regime = compute_market_regime(bars_by_symbol, idx=64, lookback=60)
    assert regime == "neutral"
