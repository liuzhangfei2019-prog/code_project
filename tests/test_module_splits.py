"""T8: 大模块拆分后的接口可用性测试。

只验证新建的 module/类/Protocol 能被正常 import 与构造，避免下次重构破坏接口。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from quant_mvp import csv_bar_store, market_calendar, universe_provider
from quant_mvp.flow_data_adapter import (
    FlowDataAdapterProtocol,
    TushareFlowDataAdapter,
)
from quant_mvp.universe_provider import (
    DynamicWindowUniverseProvider,
    FixedListUniverseProvider,
)
from quant_mvp.webui import HistoryEntry, TaskEntry
from quant_mvp.webui_data import HistoryEntry as ReExportedHistoryEntry
from quant_mvp.webui_data import TaskEntry as ReExportedTaskEntry


# ── MarketCalendar ─────────────────────────────────────────────────────────────


def test_market_calendar_as_iso_handles_dash_yyyymmdd_and_date() -> None:
    cal = market_calendar.MarketCalendar()
    assert cal.as_iso("20260101") == "2026-01-01"
    assert cal.as_iso("2026-01-01") == "2026-01-01"
    assert cal.as_iso(date(2026, 1, 1)) == "2026-01-01"


def test_market_calendar_as_yyyymmdd_normalizes_dash() -> None:
    cal = market_calendar.MarketCalendar()
    assert cal.as_yyyymmdd("2026-01-01") == "20260101"
    assert cal.as_yyyymmdd(date(2026, 1, 1)) == "20260101"


def test_market_calendar_trading_day_weekend_excluded() -> None:
    cal = market_calendar.MarketCalendar()
    # 2026-05-16 是周六。
    assert cal.is_trading_day(date(2026, 5, 16)) is False
    # 2026-05-18 是周一。
    assert cal.is_trading_day(date(2026, 5, 18)) is True


# ── CsvBarStore ────────────────────────────────────────────────────────────────


def test_csv_bar_store_constructor_normalizes_path(tmp_path: Path) -> None:
    store = csv_bar_store.CsvBarStore.at(str(tmp_path))
    assert isinstance(store.data_dir, Path)
    assert store.data_dir == tmp_path


def test_csv_bar_store_load_returns_empty_for_empty_dir(tmp_path: Path) -> None:
    """空目录读取应该抛 ValueError（与 load_daily_bars 保持一致），便于上游显式处理。"""

    store = csv_bar_store.CsvBarStore.at(tmp_path)
    with pytest.raises(ValueError):
        store.load()


# ── UniverseProvider ───────────────────────────────────────────────────────────


def test_fixed_list_universe_provider_returns_copy() -> None:
    base = ["000001.SZ", "600000.SH"]
    provider = FixedListUniverseProvider(symbols=base)
    out = provider.select()
    assert out == base
    out.append("X")
    assert provider.select() == base


def test_dynamic_window_universe_provider_exposes_inputs() -> None:
    provider = DynamicWindowUniverseProvider(
        token="dummy",
        start_date="2024-01-01",
        end_date="2024-06-30",
        snapshot_size=70,
        max_symbols=110,
    )
    assert provider.token == "dummy"
    assert provider.start_date == "2024-01-01"
    assert provider.end_date == "2024-06-30"


# ── FlowDataAdapter ────────────────────────────────────────────────────────────


def test_tushare_flow_data_adapter_satisfies_protocol() -> None:
    """TushareFlowDataAdapter 应满足 FlowDataAdapterProtocol（结构化子类型检查）。"""

    adapter = TushareFlowDataAdapter(token="dummy")
    # mypy 不会跑 runtime；这里只确认必要方法存在。
    assert hasattr(adapter, "fetch_multifactor_scores")
    assert callable(adapter.fetch_multifactor_scores)
    assert isinstance(adapter, FlowDataAdapterProtocol)  # type: ignore[misc]


# ── webui DTO re-export ────────────────────────────────────────────────────────


def test_webui_data_reexports_dtos_from_webui_package() -> None:
    """老路径 quant_mvp.webui_data.{HistoryEntry,TaskEntry} 应仍可用。"""

    assert HistoryEntry is ReExportedHistoryEntry
    assert TaskEntry is ReExportedTaskEntry


def test_webui_dto_history_entry_constructs() -> None:
    entry = HistoryEntry(
        category="daily_pipeline",
        path="/tmp/a.json",
        name="a.json",
        modified_at=0.0,
        size_bytes=10,
    )
    assert entry.category == "daily_pipeline"


def test_webui_dto_task_entry_constructs() -> None:
    entry = TaskEntry(
        task_id="t1",
        title="hello",
        category="exec",
        status="running",
        created_at="2026-05-20T00:00:00",
        updated_at="2026-05-20T00:01:00",
        path="/tmp/t1.json",
        log_path="/tmp/t1.log",
        returncode=None,
        runner_pid=None,
        command_pid=None,
        started_at="2026-05-20T00:00:00",
        finished_at="",
    )
    assert entry.task_id == "t1"
