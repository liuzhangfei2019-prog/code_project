"""信号缓存层：将技术信号（动量/波动率/趋势）预计算并索引化。

适用场景：网格搜索、Walk-forward、自动调参等同一行情数据
需要用多种参数组合重复执行回测的场景。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .config import BacktestConfig
    from .models import Bar


@dataclass(slots=True)
class SignalCacheKey:
    """信号缓存键，标识一组信号参数配置。"""

    lookback_days: int
    enable_trend_filter: bool
    trend_ma_days: int
    signal_mode: str
    signal_vol_lookback_days: int
    signal_vol_penalty: float

    def to_key_str(self) -> str:
        """序列化为字符串，作为缓存字典的键。"""
        return (
            f"{self.lookback_days}"
            f"|{int(self.enable_trend_filter)}"
            f"|{self.trend_ma_days}"
            f"|{self.signal_mode}"
            f"|{self.signal_vol_lookback_days}"
            f"|{self.signal_vol_penalty}"
        )

    @classmethod
    def from_config(cls, config: BacktestConfig) -> SignalCacheKey:
        """从 BacktestConfig 直接构造缓存键。"""
        return cls(
            lookback_days=config.lookback_days,
            enable_trend_filter=config.enable_trend_filter,
            trend_ma_days=config.trend_ma_days,
            signal_mode=config.signal_mode,
            signal_vol_lookback_days=config.signal_vol_lookback_days,
            signal_vol_penalty=config.signal_vol_penalty,
        )


@dataclass
class SignalCache:
    """单组参数配置的信号缓存。

    内部用三层字典分别存储动量(mom)、波动率(vol)、趋势(trend)信号，
    键格式为 (symbol, idx) 元组，O(1) 查询。

    使用方式：
        cache = SignalCache()
        cache.precompute_all(bars_by_symbol, config)
        mom = cache.get_momentum("600036.SH", 100, key_str)
    """

    _mom: dict[tuple[str, int], float] = field(default_factory=dict)
    _vol: dict[tuple[str, int], float] = field(default_factory=dict)
    _trend: dict[tuple[str, int], bool] = field(default_factory=dict)

    def precompute_all(
        self,
        bars_by_symbol: dict[str, list[Bar]],
        config: BacktestConfig,
    ) -> None:
        """预计算所有标的在所有有效日期的原子信号。

        从 lookback_days 起始索引开始预计算（之前数据不足，无法计算动量）。
        如果启用了趋势过滤，从 trend_ma_days 起始索引开始预计算趋势。

        时间复杂度：O(S × D)，S=标的数，D=平均交易日数
        """
        from .strategy import precompute_momentum, precompute_volatility, precompute_trend

        lookback = config.lookback_days
        vol_lookback = config.signal_vol_lookback_days
        trend_ma_days = config.trend_ma_days

        # 趋势过滤启用时需要更长的预热期
        warmup = max(lookback, trend_ma_days) if config.enable_trend_filter else lookback

        for symbol, bars in bars_by_symbol.items():
            n = len(bars)
            for idx in range(warmup, n):
                # 动量：每标的需要有 lookback 天前的数据
                if idx >= lookback:
                    mom = precompute_momentum(bars, idx, lookback)
                    if mom is not None:
                        self._mom[(symbol, idx)] = mom

                # 波动率：仅 mom_vol 模式需要
                if config.signal_mode == "mom_vol" and idx >= vol_lookback:
                    vol = precompute_volatility(bars, idx, vol_lookback)
                    if vol is not None:
                        self._vol[(symbol, idx)] = vol

                # 趋势：仅 enable_trend_filter 时需要
                if config.enable_trend_filter and idx >= trend_ma_days:
                    trend = precompute_trend(bars, idx, trend_ma_days)
                    if trend is not None:
                        self._trend[(symbol, idx)] = trend

    def get_momentum(self, symbol: str, idx: int) -> float | None:
        """查询标的在指定日期的动量值，未命中返回 None。"""
        return self._mom.get((symbol, idx))

    def get_volatility(self, symbol: str, idx: int) -> float | None:
        """查询标的在指定日期的波动率值，未命中返回 None。"""
        return self._vol.get((symbol, idx))

    def get_trend(self, symbol: str, idx: int) -> bool | None:
        """查询标的在指定日期的趋势值，未命中返回 None。"""
        return self._trend.get((symbol, idx))

    def stats(self) -> dict[str, int]:
        """返回各层缓存的条目数量统计。"""
        return {
            "mom_entries": len(self._mom),
            "vol_entries": len(self._vol),
            "trend_entries": len(self._trend),
        }


@dataclass
class SignalCacheManager:
    """信号缓存管理器：按参数配置去重复用缓存。

    不同 lookback_days / signal_mode / trend_filter 组合只预计算一次，
    网格搜索场景下大量组合可共享缓存，节省计算时间。

    使用方式：
        manager = SignalCacheManager(bars_by_symbol)
        cache = manager.get_cache(config)
        result = run_backtest(..., signal_cache=cache)
    """

    bars_by_symbol: dict[str, list[Bar]] = field(repr=False)
    _caches: dict[str, SignalCache] = field(default_factory=dict)

    def get_cache(self, config: BacktestConfig) -> SignalCache:
        """根据 config 参数组合获取或创建缓存。

        同一参数组合多次调用返回同一缓存实例（复用）。
        """
        key = SignalCacheKey.from_config(config)
        key_str = key.to_key_str()
        if key_str not in self._caches:
            cache = SignalCache()
            cache.precompute_all(self.bars_by_symbol, config)
            self._caches[key_str] = cache
        return self._caches[key_str]

    def get_key_str(self, config: BacktestConfig) -> str:
        """获取 config 对应的缓存键字符串。"""
        return SignalCacheKey.from_config(config).to_key_str()

    def prewarm(self, configs: list[BacktestConfig]) -> None:
        """预热多个配置组合的缓存。"""
        for config in configs:
            self.get_cache(config)

    def cache_stats(self) -> dict[str, dict[str, int]]:
        """返回所有已创建缓存的统计信息。"""
        return {key_str: cache.stats() for key_str, cache in self._caches.items()}

    def __len__(self) -> int:
        """返回已缓存的配置组合数量。"""
        return len(self._caches)
