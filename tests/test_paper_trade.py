"""纸上交易脚本（run_quant_paper_trade）单元测试。

聚焦 T5：SELL 兜底取价，保证"已持仓但不在新建议池"的标的不会因 advice/watchlist
缺失快照就被 broker 以"无有效价格"无差别拒单。
"""

from __future__ import annotations

import json
from pathlib import Path

from quant_mvp.broker import MarketSnapshot

from scripts.run_quant_paper_trade import (
    _augment_snapshots_for_held_positions,
    _load_market_snapshots,
    _resolve_csv_last_close,
    _save_account_state,
)


def _write_csv_bar(path: Path, rows: list[tuple[str, float]]) -> None:
    lines = ["date,open,high,low,close,volume,turnover,is_st,suspended,limit_up,limit_down"]
    for dt, close in rows:
        lines.append(f"{dt},{close},{close},{close},{close},1000,1000,0,0,0,0")
    path.write_text("\n".join(lines), encoding="utf-8")


def test_resolve_csv_last_close_returns_latest(tmp_path: Path) -> None:
    """从 CSV 中取最后一根非零收盘价。"""

    csv_path = tmp_path / "000001.SZ.csv"
    _write_csv_bar(csv_path, [("2026-05-15", 12.34), ("2026-05-16", 13.45)])
    assert _resolve_csv_last_close("000001.SZ", tmp_path) == 13.45


def test_resolve_csv_last_close_missing_returns_zero(tmp_path: Path) -> None:
    """缺失 CSV 时不抛错，返回 0 由调用方决定下一步。"""

    assert _resolve_csv_last_close("999999.SZ", tmp_path) == 0.0


def test_augment_uses_advice_snapshot_when_available(tmp_path: Path) -> None:
    """已有 advice 快照的标的不应被回填覆盖。"""

    base = {"000001.SZ": MarketSnapshot(symbol="000001.SZ", current_price=10.0)}
    out, unresolved = _augment_snapshots_for_held_positions(
        base,
        held_symbols=["000001.SZ"],
        prev_position_prices={"000001.SZ": 99.99},
        data_dir=tmp_path,
    )
    assert out["000001.SZ"].current_price == 10.0
    assert unresolved == []


def test_augment_falls_back_to_prev_position_price(tmp_path: Path) -> None:
    """T5: advice 缺失时优先使用上次保存的持仓价格。"""

    base: dict[str, MarketSnapshot] = {}
    out, unresolved = _augment_snapshots_for_held_positions(
        base,
        held_symbols=["600000.SH"],
        prev_position_prices={"600000.SH": 7.88},
        data_dir=tmp_path,
    )
    assert out["600000.SH"].current_price == 7.88
    assert unresolved == []


def test_augment_falls_back_to_csv_last_close(tmp_path: Path) -> None:
    """T5: advice 缺失 + 无上次持仓价时，从本地 CSV 兜底。"""

    _write_csv_bar(tmp_path / "002475.SZ.csv", [("2026-05-19", 72.4)])
    base: dict[str, MarketSnapshot] = {}
    out, unresolved = _augment_snapshots_for_held_positions(
        base,
        held_symbols=["002475.SZ"],
        prev_position_prices={},
        data_dir=tmp_path,
    )
    assert out["002475.SZ"].current_price == 72.4
    assert unresolved == []


def test_augment_marks_unresolved_when_all_fallbacks_fail(tmp_path: Path) -> None:
    """T5: 所有兜底通道都失败时，记入 unresolved 让 broker 走原拒单分支但责任清晰。"""

    base: dict[str, MarketSnapshot] = {}
    out, unresolved = _augment_snapshots_for_held_positions(
        base,
        held_symbols=["688888.SH"],
        prev_position_prices={},
        data_dir=tmp_path,
    )
    assert "688888.SH" not in out
    assert unresolved == ["688888.SH"]


def test_save_account_state_round_trips_position_prices(tmp_path: Path) -> None:
    """T5: position_prices 字段能被持久化与重读。"""

    state_path = tmp_path / "state.json"
    _save_account_state(
        state_path,
        cash=1000.0,
        positions={"000001.SZ": 200},
        trade_date="2026-05-20",
        position_prices={"000001.SZ": 13.45},
    )
    loaded = json.loads(state_path.read_text(encoding="utf-8"))
    assert loaded["position_prices"] == {"000001.SZ": 13.45}
    assert loaded["positions"] == {"000001.SZ": 200}


def test_save_account_state_skips_position_prices_when_empty(tmp_path: Path) -> None:
    """T5: 不传或传空 position_prices 时保持旧 schema 不变。"""

    state_path = tmp_path / "state.json"
    _save_account_state(
        state_path,
        cash=1000.0,
        positions={"000001.SZ": 200},
        trade_date="2026-05-20",
    )
    loaded = json.loads(state_path.read_text(encoding="utf-8"))
    assert "position_prices" not in loaded


def test_load_market_snapshots_still_reads_advice_payload(tmp_path: Path) -> None:
    """回归保护：原 advice 路径仍能拿到 last_close 快照。"""

    advice = {
        "execution_guidance": [
            {"symbol": "000001.SZ", "last_close": 12.5},
        ],
        "watchlist_top": [
            {"symbol": "600000.SH", "last_close": 8.1},
        ],
    }
    advice_path = tmp_path / "stock_advice.json"
    advice_path.write_text(json.dumps(advice), encoding="utf-8")
    result = _load_market_snapshots(advice_path)
    assert result["000001.SZ"].current_price == 12.5
    assert result["600000.SH"].current_price == 8.1
