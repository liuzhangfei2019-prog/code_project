"""T7: SQLite 收口 + 静默回退治理。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from quant_mvp import sqlite_store, webui_data


@pytest.fixture(autouse=True)
def _restore_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """每个用例自带独立环境，避免 STATE_STORE_STRICT 泄漏。"""

    monkeypatch.delenv("STATE_STORE_STRICT", raising=False)


def test_verify_schema_detects_missing_table(tmp_path: Path) -> None:
    """T7: 删表后 verify_schema 应返回 ok=False 与缺失表清单。"""

    db_path = tmp_path / sqlite_store.DB_FILENAME
    with sqlite_store.state_connection(tmp_path) as conn:
        sqlite_store.ensure_schema(conn)
        conn.execute("DROP TABLE positions")
        conn.commit()
        result = sqlite_store.verify_schema(conn)
    assert result["ok"] is False
    assert "positions" in result["missing"]


def test_verify_state_store_schema_warns_without_strict(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """T7: 默认模式下缺表只打 warning，不抛错。"""

    # 创建一个 db 并删一张表。
    with sqlite_store.state_connection(tmp_path) as conn:
        conn.execute("DROP TABLE trade_records")
        conn.commit()

    caplog.set_level("WARNING", logger="quant_mvp.webui_data")
    result = webui_data.verify_state_store_schema(tmp_path)
    assert result["ok"] is False
    assert any("schema missing tables" in r.message for r in caplog.records)


def test_verify_state_store_schema_raises_in_strict(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """T7: STATE_STORE_STRICT=1 时缺表必须抛错。"""

    with sqlite_store.state_connection(tmp_path) as conn:
        conn.execute("DROP TABLE signal_overrides")
        conn.commit()

    monkeypatch.setenv("STATE_STORE_STRICT", "1")
    with pytest.raises(RuntimeError, match="schema missing tables"):
        webui_data.verify_state_store_schema(tmp_path)


def test_handle_state_store_error_strict_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """T7: STATE_STORE_STRICT=1 时统一错误处理必须抛 RuntimeError。"""

    monkeypatch.setenv("STATE_STORE_STRICT", "1")
    with pytest.raises(RuntimeError):
        webui_data._handle_state_store_error("test_op", sqlite3.OperationalError("boom"))


def test_handle_state_store_error_default_warns(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """T7: 默认模式下统一错误处理只打 warning，不抛。"""

    monkeypatch.delenv("STATE_STORE_STRICT", raising=False)
    caplog.set_level("WARNING", logger="quant_mvp.webui_data")
    webui_data._handle_state_store_error("test_op", sqlite3.OperationalError("boom"))
    assert any("test_op" in r.message for r in caplog.records)


def test_load_positions_falls_back_to_json_without_strict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T7: SQLite 完整时 load_positions 不依赖 JSON 兜底；
    在默认（非 STRICT）模式下兜底链路仍然存在，单元测试覆盖该路径。"""

    json_path = tmp_path / "positions.json"
    json_path.write_text(
        '{"positions": [{"symbol": "000001.SZ", "shares": 100}]}', encoding="utf-8"
    )
    result = webui_data.load_positions(json_path)
    assert result["positions"] == [{"symbol": "000001.SZ", "shares": 100}]


def test_strict_csv_float_warns_on_unparsable(caplog: pytest.LogCaptureFixture) -> None:
    """T7: CSV 解析坏值时不再静默归零，会发出 logger 警告。"""

    from quant_mvp.tushare_data import _strict_csv_float

    caplog.set_level("WARNING", logger="quant_mvp.tushare_data")
    row = {"close": "not-a-number"}
    val = _strict_csv_float(row, "close", default=0.0, symbol="000001.SZ")
    assert val == 0.0
    assert any("unparsable" in r.message for r in caplog.records)


def test_strict_csv_float_returns_default_for_missing() -> None:
    """T7: 完全缺失字段时返回 default 但不打警告（避免噪声）。"""

    from quant_mvp.tushare_data import _strict_csv_float

    val = _strict_csv_float({}, "close", default=1.0)
    assert val == 1.0
