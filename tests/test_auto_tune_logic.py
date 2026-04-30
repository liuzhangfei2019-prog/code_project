from pathlib import Path

from quant_mvp.tushare_data import _adjust_price, _csv_covers_period_with_adjustment
from scripts.run_quant_auto_tune_tushare import _align_scenario_values


def test_align_scenario_values_repeat_single() -> None:
    vals = _align_scenario_values([0.1], 3, "x")
    assert vals == [0.1, 0.1, 0.1]


def test_align_scenario_values_raise_on_mismatch() -> None:
    try:
        _align_scenario_values([0.1, 0.2], 3, "x")
    except ValueError as exc:
        assert "length" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_csv_covers_period_requires_matching_adjustment_schema(tmp_path: Path) -> None:
    p = tmp_path / "a.csv"
    p.write_text(
        "date,open,high,low,close,volume,is_st,suspended,limit_up,limit_down\n"
        "2026-01-02,1,1,1,1,1,0,0,0,0\n"
        "2026-03-19,1,1,1,1,1,0,0,0,0\n",
        encoding="utf-8",
    )
    assert _csv_covers_period_with_adjustment(p, "20260105", "20260319", price_adjustment="qfq") is False

    p.write_text(
        "date,open,high,low,close,volume,turnover,is_st,suspended,limit_up,limit_down,adj_factor,price_adjustment,raw_open,raw_high,raw_low,raw_close\n"
        "2026-01-02,1,1,1,1,1,100,0,0,0,0,1,qfq,1,1,1,1\n"
        "2026-03-19,1,1,1,1,1,100,0,0,0,0,1,qfq,1,1,1,1\n",
        encoding="utf-8",
    )
    assert _csv_covers_period_with_adjustment(p, "20260105", "20260319", price_adjustment="qfq") is True
    assert _csv_covers_period_with_adjustment(p, "20251231", "20260319", price_adjustment="qfq") is False
    assert _csv_covers_period_with_adjustment(p, "20260105", "20260319", price_adjustment="hfq") is False


def test_adjust_price_qfq_and_hfq() -> None:
    assert _adjust_price(300.0, 1.0, 3.0, "qfq") == 100.0
    assert _adjust_price(100.0, 3.0, 3.0, "qfq") == 100.0
    assert _adjust_price(100.0, 3.0, 1.0, "hfq") == 300.0
    assert _adjust_price(100.0, 3.0, 1.0, "none") == 100.0
