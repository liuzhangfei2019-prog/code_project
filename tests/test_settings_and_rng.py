"""T9: PaperBroker RNG 注入 + Settings 集中配置。"""

from __future__ import annotations

import os
import random
from datetime import date

import pytest

from quant_mvp.broker import MarketSnapshot, PaperBroker, PaperBrokerConfig
from quant_mvp.order_state import Order, OrderSide, OrderStatus
from quant_mvp.settings import (
    DataSettings,
    RiskSettings,
    Settings,
    StateStoreSettings,
    UniverseSettings,
)


# ── PaperBroker RNG 注入 ───────────────────────────────────────────────────────


def _make_buy_order(symbol: str = "000001.SZ", quantity: int = 100) -> Order:
    return Order(
        symbol=symbol,
        side=OrderSide.BUY,
        quantity=quantity,
        price=10.0,
        order_id=f"o-{symbol}-{quantity}",
    )


def test_paper_broker_rng_injection_reproducible_rejects() -> None:
    """T9: 注入相同 seed 的 RNG，两次跑出的拒单序列应完全一致。"""

    def _run_once(seed: int) -> list[bool]:
        cfg = PaperBrokerConfig(initial_cash=1_000_000.0, reject_probability=0.5)
        broker = PaperBroker(cfg, rng=random.Random(seed))
        broker.set_date(date(2026, 5, 20))
        broker.update_market([MarketSnapshot(symbol="000001.SZ", current_price=10.0)])
        results: list[bool] = []
        for i in range(10):
            order = Order(
                symbol="000001.SZ",
                side=OrderSide.BUY,
                quantity=100,
                price=10.0,
                order_id=f"o-{i}",
            )
            broker.submit_order(order)
            results.append(order.status == OrderStatus.REJECTED)
        return results

    a = _run_once(seed=42)
    b = _run_once(seed=42)
    assert a == b
    # 至少有一次拒单与一次未拒单，才能体现 RNG 的存在。
    assert any(a) and not all(a)


def test_paper_broker_rng_different_seeds_diverge() -> None:
    """T9: 不同 seed 的 RNG 行为应可观测地不同。"""

    def _run_once(seed: int) -> list[bool]:
        cfg = PaperBrokerConfig(initial_cash=1_000_000.0, reject_probability=0.5)
        broker = PaperBroker(cfg, rng=random.Random(seed))
        broker.set_date(date(2026, 5, 20))
        broker.update_market([MarketSnapshot(symbol="000001.SZ", current_price=10.0)])
        results: list[bool] = []
        for i in range(50):
            order = Order(
                symbol="000001.SZ",
                side=OrderSide.BUY,
                quantity=100,
                price=10.0,
                order_id=f"o-{i}",
            )
            broker.submit_order(order)
            results.append(order.status == OrderStatus.REJECTED)
        return results

    a = _run_once(seed=1)
    b = _run_once(seed=999)
    assert a != b


def test_paper_broker_default_uses_internal_rng() -> None:
    """T9: 不传 rng 时使用实例自有 RNG，不再走全局 random（不会污染外部 random 状态）。"""

    cfg = PaperBrokerConfig(initial_cash=1_000_000.0, reject_probability=0.0)
    random.seed(1234)
    snapshot_before = random.getstate()
    broker = PaperBroker(cfg)
    assert hasattr(broker, "_rng")
    # 仅触发一次 RNG 使用：reject_probability=0 时不会调用，所以全局 random 状态不应变化。
    snapshot_after = random.getstate()
    assert snapshot_before == snapshot_after


# ── Settings ──────────────────────────────────────────────────────────────────


def test_settings_default_values() -> None:
    s = Settings()
    assert s.universe.lookback_months == 0  # T1 默认
    assert s.universe.min_amount_yuan == 1.3e8  # T2 显式元口径
    assert s.state_store.strict is False
    assert s.risk.warn_sharpe == 0.20


def test_settings_from_env_reads_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUANT_UNIVERSE_LOOKBACK_MONTHS", "6")
    monkeypatch.setenv("QUANT_UNIVERSE_MIN_AMOUNT_YUAN", "2.5e8")
    monkeypatch.setenv("QUANT_WARN_SHARPE", "0.4")
    monkeypatch.setenv("STATE_STORE_STRICT", "1")
    s = Settings.from_env()
    assert s.universe.lookback_months == 6
    assert s.universe.min_amount_yuan == 2.5e8
    assert s.risk.warn_sharpe == 0.4
    assert s.state_store.strict is True


def test_settings_from_env_falls_back_to_defaults_on_garbage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("QUANT_UNIVERSE_LOOKBACK_MONTHS", "not-a-number")
    monkeypatch.setenv("STATE_STORE_STRICT", "maybe")
    s = Settings.from_env()
    assert s.universe.lookback_months == 0
    assert s.state_store.strict is False


def test_settings_to_argparse_defaults_covers_key_flags() -> None:
    defaults = Settings().to_argparse_defaults()
    for key in (
        "data_dir",
        "report_dir",
        "universe_lookback_months",
        "min_amount",
        "warn_sharpe",
        "stop_drawdown",
    ):
        assert key in defaults
    # T2 明确要求 min_amount 以元为单位
    assert defaults["min_amount"] == 1.3e8


def test_data_settings_cache_dir_optional() -> None:
    d = DataSettings()
    assert d.cache_dir is None
    d2 = DataSettings(cache_dir=None)
    assert d2.cache_dir is None
