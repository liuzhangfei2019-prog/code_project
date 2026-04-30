"""滚动样本外预热与子区间统计测试。"""

from datetime import date

from quant_mvp.models import Bar
from scripts.run_quant_auto_tune_tushare import _extract_subperiod_report as extract_auto_oos
from scripts.run_quant_walkforward_tushare import (
    _extract_subperiod_report as extract_wf_oos,
    _slice_bars_with_warmup,
)


def test_slice_bars_with_warmup_includes_history() -> None:
    bars = {
        "A.SZ": [
            Bar(date(2024, 1, 1), 1, 1, 1, 1, 1, False, False, False, False),
            Bar(date(2024, 1, 2), 1, 1, 1, 1, 1, False, False, False, False),
            Bar(date(2024, 1, 3), 1, 1, 1, 1, 1, False, False, False, False),
            Bar(date(2024, 1, 4), 1, 1, 1, 1, 1, False, False, False, False),
        ]
    }
    sliced = _slice_bars_with_warmup(
        bars_by_symbol=bars,
        start_dt=date(2024, 1, 4),
        end_dt=date(2024, 1, 4),
        warmup_days=2,
    )
    got = [b.dt for b in sliced["A.SZ"]]
    assert got == [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)]


def test_extract_oos_report_skips_warmup_prefix() -> None:
    dates = [date(2024, 1, 1), date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4)]
    equity = [100.0, 110.0, 100.0, 120.0]
    start = date(2024, 1, 3)

    wf_rep = extract_wf_oos(dates, equity, start)
    auto_rep = extract_auto_oos(dates, equity, start)

    assert wf_rep is not None
    assert auto_rep is not None
    # 样本外区间仅包含 1月3日->1月4日：100 -> 120。
    assert abs(wf_rep.total_return - 0.2) < 1e-9
    assert abs(auto_rep.total_return - 0.2) < 1e-9
