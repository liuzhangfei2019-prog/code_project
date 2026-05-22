"""信号缓存层单元测试。"""

from datetime import date, timedelta

import pytest

from quant_mvp.config import BacktestConfig
from quant_mvp.models import Bar
from quant_mvp.signal_cache import SignalCache, SignalCacheKey, SignalCacheManager
from quant_mvp.strategy import compute_momentum, precompute_momentum, precompute_volatility


def _make_bar(dt: date, close: float, **kwargs: object) -> Bar:
    """构造单日 Bar，open/high/low 默认等于 close。"""
    defaults = dict(
        open=close,
        high=close,
        low=close,
        close=close,
        volume_shares=1_000_000.0,
        is_st=False,
        suspended=False,
        limit_up=False,
        limit_down=False,
    )
    defaults.update(kwargs)
    return Bar(dt=dt, **defaults)  # type: ignore[arg-type]


def _bars_up(trend: bool, n: int = 100) -> list[Bar]:
    """构造 n 天行情：趋势上涨时 MA60 以下价格从 10 涨到 20，站上均线。"""
    bars: list[Bar] = []
    for i in range(n):
        dt = date(2024, 1, 1) + timedelta(days=i)
        if trend:
            price = 10.0 + i * 0.15
        else:
            price = 20.0 - i * 0.15
        bars.append(_make_bar(dt, price))
    return bars


class TestSignalCacheKey:
    def test_to_key_str(self) -> None:
        key = SignalCacheKey(
            lookback_days=20,
            enable_trend_filter=False,
            trend_ma_days=60,
            signal_mode="momentum",
            signal_vol_lookback_days=20,
            signal_vol_penalty=0.0,
        )
        s = key.to_key_str()
        assert "20" in s
        assert "momentum" in s

    def test_from_config(self) -> None:
        cfg = BacktestConfig(lookback_days=20, signal_mode="mom_vol", signal_vol_penalty=0.5)
        key = SignalCacheKey.from_config(cfg)
        assert key.lookback_days == 20
        assert key.signal_mode == "mom_vol"
        assert key.signal_vol_penalty == 0.5

    def test_different_params_produce_different_keys(self) -> None:
        key1 = SignalCacheKey(20, False, 60, "momentum", 20, 0.0)
        key2 = SignalCacheKey(40, False, 60, "momentum", 20, 0.0)
        assert key1.to_key_str() != key2.to_key_str()


class TestSignalCachePrecompute:
    def _cfg(self, **overrides: object) -> BacktestConfig:
        defaults = dict(
            lookback_days=20,
            enable_trend_filter=False,
            trend_ma_days=60,
            signal_mode="momentum",
            signal_vol_lookback_days=20,
            signal_vol_penalty=0.0,
        )
        defaults.update(overrides)  # type: ignore[arg-type]
        return BacktestConfig(**defaults)  # type: ignore[arg-type]

    def test_precompute_momentum_none_when_insufficient_history(self) -> None:
        bars = _bars_up(trend=True, n=5)
        result = precompute_momentum(bars, idx=3, lookback=20)
        assert result is None

    def test_precompute_momentum_positive_for_uptrend(self) -> None:
        bars = _bars_up(trend=True, n=100)
        result = precompute_momentum(bars, idx=50, lookback=20)
        assert result is not None
        assert result > 0

    def test_precompute_momentum_negative_for_downtrend(self) -> None:
        bars = _bars_up(trend=False, n=100)
        result = precompute_momentum(bars, idx=50, lookback=20)
        assert result is not None
        assert result < 0

    def test_precompute_volatility_none_when_insufficient_history(self) -> None:
        bars = _bars_up(trend=True, n=3)
        result = precompute_volatility(bars, idx=2, vol_lookback=20)
        assert result is None

    def test_precompute_volatility_nonnegative(self) -> None:
        bars = _bars_up(trend=True, n=100)
        result = precompute_volatility(bars, idx=50, vol_lookback=20)
        assert result is not None
        assert result >= 0

    def test_cache_precompute_all_populates_mom(self) -> None:
        bars = _bars_up(trend=True, n=100)
        cfg = self._cfg(lookback_days=20)
        cache = SignalCache()
        cache.precompute_all({"TEST": bars}, cfg)

        assert cache.get_momentum("TEST", 50) is not None
        val = cache.get_momentum("TEST", 50)
        assert val is not None and val > 0

    def test_cache_miss_returns_none(self) -> None:
        cache = SignalCache()
        assert cache.get_momentum("UNKNOWN", 10) is None
        assert cache.get_volatility("UNKNOWN", 10) is None

    def test_cache_stats(self) -> None:
        bars = _bars_up(trend=True, n=100)
        cfg = self._cfg(lookback_days=20, signal_mode="mom_vol")
        cache = SignalCache()
        cache.precompute_all({"S1": bars, "S2": bars}, cfg)

        stats = cache.stats()
        assert stats["mom_entries"] > 0
        assert stats["vol_entries"] > 0
        assert stats["trend_entries"] == 0  # 未启用 trend_filter


class TestSignalCacheManager:
    def _cfg(self, **overrides: object) -> BacktestConfig:
        defaults = dict(
            lookback_days=20,
            enable_trend_filter=False,
            trend_ma_days=60,
            signal_mode="momentum",
            signal_vol_lookback_days=20,
            signal_vol_penalty=0.0,
        )
        defaults.update(overrides)  # type: ignore[arg-type]
        return BacktestConfig(**defaults)  # type: ignore[arg-type]

    def test_same_config_returns_same_cache_instance(self) -> None:
        bars = {"TEST": _bars_up(trend=True, n=100)}
        manager = SignalCacheManager(bars)
        cfg = self._cfg(lookback_days=20)
        c1 = manager.get_cache(cfg)
        c2 = manager.get_cache(cfg)
        assert c1 is c2

    def test_different_lookback_creates_different_cache(self) -> None:
        bars = {"TEST": _bars_up(trend=True, n=100)}
        manager = SignalCacheManager(bars)
        c1 = manager.get_cache(self._cfg(lookback_days=20))
        c2 = manager.get_cache(self._cfg(lookback_days=40))
        assert c1 is not c2

    def test_manager_len(self) -> None:
        bars = {"TEST": _bars_up(trend=True, n=100)}
        manager = SignalCacheManager(bars)
        assert len(manager) == 0
        manager.get_cache(self._cfg(lookback_days=20))
        assert len(manager) == 1
        manager.get_cache(self._cfg(lookback_days=40))
        assert len(manager) == 2
        # 同配置不增加
        manager.get_cache(self._cfg(lookback_days=20))
        assert len(manager) == 2

    def test_cache_key_str_deterministic(self) -> None:
        bars = {"TEST": _bars_up(trend=True, n=100)}
        manager = SignalCacheManager(bars)
        key1 = manager.get_key_str(self._cfg(lookback_days=20))
        key2 = manager.get_key_str(self._cfg(lookback_days=20))
        assert key1 == key2

    def test_cache_stats(self) -> None:
        bars = {"S1": _bars_up(trend=True, n=100), "S2": _bars_up(trend=False, n=100)}
        manager = SignalCacheManager(bars)
        manager.get_cache(self._cfg(lookback_days=20, signal_mode="mom_vol"))
        stats = manager.cache_stats()
        assert len(stats) == 1
        first = next(iter(stats.values()))
        assert first["mom_entries"] > 0
        assert first["vol_entries"] > 0


class TestSignalCacheCorrectness:
    """验证缓存路径与原始路径结果一致。"""

    def _cfg(self, **overrides: object) -> BacktestConfig:
        defaults = dict(
            lookback_days=20,
            enable_trend_filter=False,
            trend_ma_days=60,
            signal_mode="momentum",
            signal_vol_lookback_days=20,
            signal_vol_penalty=0.0,
        )
        defaults.update(overrides)  # type: ignore[arg-type]
        return BacktestConfig(**defaults)  # type: ignore[arg-type]

    def test_cached_momentum_matches_direct_computation(self) -> None:
        bars = _bars_up(trend=True, n=100)
        bars_by_symbol = {"TEST": bars}
        cfg = self._cfg(lookback_days=20)

        # 原始路径
        from quant_mvp.strategy import compute_momentum

        raw_scores = compute_momentum(bars_by_symbol, idx=50, config=cfg)

        # 缓存路径
        cache = SignalCache()
        cache.precompute_all(bars_by_symbol, cfg)
        key_str = SignalCacheKey.from_config(cfg).to_key_str()

        from quant_mvp.strategy import compute_momentum_from_cache

        cached_scores = compute_momentum_from_cache(
            bars_by_symbol, idx=50, config=cfg, signal_cache=cache, key_str=key_str
        )

        # 结果排序后应完全一致
        raw_sorted = sorted(raw_scores, key=lambda x: x[0])
        cached_sorted = sorted(cached_scores, key=lambda x: x[0])
        assert len(raw_sorted) == len(cached_sorted)
        for (sym, raw_score), (sym2, cached_score) in zip(raw_sorted, cached_sorted):
            assert sym == sym2
            assert abs(raw_score - cached_score) < 1e-9
