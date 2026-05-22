"""数据质量校验模块测试。"""

import math
from datetime import date, timedelta

from quant_mvp.models import Bar
from quant_mvp.validation import (
    validate_bars,
    clean_bars,
    check_data_freshness,
    ValidationReport,
    FreshnessReport,
)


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


def test_validate_clean_data_passes() -> None:
    """正常数据应通过校验。"""
    bars_by_symbol = {
        "A.SZ": _make_bars([10 + i * 0.1 for i in range(30)]),
        "B.SZ": _make_bars([20 + i * 0.2 for i in range(30)]),
    }
    report = validate_bars(bars_by_symbol)
    assert report.passed is True
    assert report.error_count == 0
    assert report.total_symbols == 2
    assert report.total_bars == 60


def test_validate_detects_negative_price() -> None:
    """负价格应被检测为错误。"""
    bars = _make_bars([10, 11, -5, 12, 13])
    # 手动修正第三根 bar 的 close
    bars[2] = Bar(
        dt=bars[2].dt, open=-5, high=1, low=-5, close=-5,
        volume_shares=100, is_st=False, suspended=False, limit_up=False, limit_down=False,
    )
    report = validate_bars({"BAD.SZ": bars})
    assert report.passed is False
    assert report.error_count > 0
    assert "BAD.SZ" in report.symbols_with_errors


def test_validate_detects_nan_value() -> None:
    """NaN 值应被检测。"""
    bars = _make_bars([10, 11, 12])
    bars[1] = Bar(
        dt=bars[1].dt, open=11, high=11.1, low=float("nan"), close=11,
        volume_shares=100, is_st=False, suspended=False, limit_up=False, limit_down=False,
    )
    report = validate_bars({"NAN.SZ": bars})
    assert report.passed is False
    assert any(i.category == "nan_inf" for i in report.issues)


def test_validate_detects_hl_inversion() -> None:
    """H < L 应被检测。"""
    bars = _make_bars([10, 11, 12])
    bars[1] = Bar(
        dt=bars[1].dt, open=11, high=10, low=12, close=11,
        volume_shares=100, is_st=False, suspended=False, limit_up=False, limit_down=False,
    )
    report = validate_bars({"INV.SZ": bars})
    assert report.error_count > 0
    assert any(i.category == "hl_inversion" for i in report.issues)


def test_validate_warns_insufficient_data() -> None:
    """数据不足应触发警告。"""
    bars = _make_bars([10, 11, 12])
    report = validate_bars({"SHORT.SZ": bars}, min_bars_per_symbol=10)
    assert report.warning_count > 0
    assert any(i.category == "insufficient_data" for i in report.issues)


def test_validate_warns_extreme_return() -> None:
    """极端日收益率应触发警告。"""
    # 从 10 跳到 15 (50% 涨幅)
    bars = _make_bars([10, 15, 14, 13, 12, 11, 10.5, 10.2, 10.1, 10, 9.9, 9.8,
                        9.7, 9.6, 9.5, 9.4, 9.3, 9.2, 9.1, 9.0])
    report = validate_bars({"JUMP.SZ": bars})
    assert any(i.category == "extreme_return" for i in report.issues)


def test_clean_bars_removes_bad_data() -> None:
    """clean_bars 应移除异常数据。"""
    good_bars = _make_bars([10 + i * 0.1 for i in range(25)])
    bad_bars = _make_bars([10, 11, 12])
    # 注入 NaN
    bad_bars[1] = Bar(
        dt=bad_bars[1].dt, open=float("nan"), high=11, low=10, close=11,
        volume_shares=100, is_st=False, suspended=False, limit_up=False, limit_down=False,
    )

    input_data = {"GOOD.SZ": good_bars, "BAD.SZ": bad_bars}
    cleaned = clean_bars(input_data, min_bars=5)

    assert "GOOD.SZ" in cleaned
    assert len(cleaned["GOOD.SZ"]) == 25  # 原始数据完好
    # BAD.SZ 可能因为清洗后数据不足而被过滤
    if "BAD.SZ" in cleaned:
        # 至少移除了 NaN 那条
        assert len(cleaned["BAD.SZ"]) < 3


def test_check_freshness_fresh_data() -> None:
    """近期数据应判定为新鲜。"""
    ref = date(2024, 1, 30)
    bars = {"A.SZ": _make_bars([10 + i * 0.1 for i in range(30)])}
    # 最后一根 bar 的日期应接近 ref
    report = check_data_freshness(bars, reference_date=ref, max_stale_days=3)
    # 最后一根 bar 日期是 2024-01-30
    assert report.is_fresh is True


def test_check_freshness_stale_data() -> None:
    """过期数据应被识别。"""
    ref = date(2024, 6, 1)
    bars = {"A.SZ": _make_bars([10 + i * 0.1 for i in range(30)])}
    # 最后一根 bar 日期是 2024-01-30，对比 2024-06-01 远超过期阈值
    report = check_data_freshness(bars, reference_date=ref, max_stale_days=3)
    assert report.is_fresh is False
    assert report.days_stale > 3


def test_validate_negative_volume() -> None:
    """负成交量应被检测。"""
    bars = _make_bars([10] * 25)
    bars[5] = Bar(
        dt=bars[5].dt, open=10, high=10.1, low=9.9, close=10,
        volume_shares=-1000, is_st=False, suspended=False, limit_up=False, limit_down=False,
    )
    report = validate_bars({"NEG.SZ": bars})
    assert report.error_count > 0
    assert any(i.category == "negative_volume" for i in report.issues)
