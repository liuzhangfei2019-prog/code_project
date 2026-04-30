"""策略层信号生成逻辑。"""

from __future__ import annotations

import math

from .config import BacktestConfig
from .models import Bar


def _above_trend_ma(bars: list[Bar], idx: int, ma_days: int) -> bool:
    """判断当前收盘价是否站上趋势均线。"""

    window = max(2, ma_days)
    start = idx - window + 1
    if start < 0:
        return False
    closes = [bars[i].close for i in range(start, idx + 1) if bars[i].close > 0]
    if len(closes) < window:
        return False
    ma = sum(closes) / len(closes)
    return bars[idx].close >= ma


def _signal_volatility(bars: list[Bar], idx: int, lookback: int) -> float:
    """估算短期收益波动率（样本标准差）。"""

    lb = max(5, lookback)
    start = idx - lb + 1
    if start <= 0:
        return 0.0
    # 单次遍历同时计算均值和方差（Welford 在线算法）
    n = 0
    mean = 0.0
    m2 = 0.0
    for i in range(start, idx + 1):
        prev = bars[i - 1].close
        cur = bars[i].close
        if prev <= 0 or cur <= 0:
            continue
        x = cur / prev - 1.0
        n += 1
        delta = x - mean
        mean += delta / n
        m2 += delta * (x - mean)
    if n < 2:
        return 0.0
    return math.sqrt(max(0.0, m2 / (n - 1)))


# =============================================================================
# 原子信号预计算函数（供 SignalCache 调用）
# =============================================================================


def precompute_momentum(bars: list[Bar], idx: int, lookback: int) -> float | None:
    """计算单标的在指定日期的动量值。

    仅当日收盘价和 lookback 前的收盘价均有效时返回有意义的动量值，
    否则返回 None（便于 SignalCache 区分"未预计算"和"计算结果为0"）。
    """
    if idx < lookback:
        return None
    prev_close = bars[idx - lookback].close
    if prev_close <= 0:
        return None
    mom = bars[idx].close / prev_close - 1.0
    return mom


def precompute_volatility(bars: list[Bar], idx: int, vol_lookback: int) -> float | None:
    """计算单标的在指定日期的波动率（样本标准差）。"""
    lb = max(5, vol_lookback)
    start = idx - lb + 1
    if start <= 0:
        return None
    rets: list[float] = []
    for i in range(start, idx + 1):
        prev = bars[i - 1].close
        cur = bars[i].close
        if prev <= 0 or cur <= 0:
            continue
        rets.append(cur / prev - 1.0)
    if len(rets) < 2:
        return None
    mean = sum(rets) / len(rets)
    var = sum((x - mean) ** 2 for x in rets) / (len(rets) - 1)
    return math.sqrt(max(0.0, var))


def precompute_trend(bars: list[Bar], idx: int, ma_days: int) -> bool | None:
    """判断单标的在指定日期是否站上趋势均线。"""
    if idx < ma_days:
        return None
    return _above_trend_ma(bars, idx, ma_days)


def _compute_mean_reversion_score(bars: list[Bar], idx: int, lookback: int) -> float:
    """短期反转因子：近 N 日涨幅取反，超跌股得高分。"""
    if idx < lookback:
        return 0.0
    prev_close = bars[idx - lookback].close
    if prev_close <= 0:
        return 0.0
    short_ret = bars[idx].close / prev_close - 1.0
    return -short_ret  # 取反：近期跌幅越大得分越高


def compute_market_regime(
    bars_by_symbol: dict[str, list[Bar]],
    idx: int,
    lookback: int = 60,
) -> str:
    """基于横截面广度判断市场环境。

    统计 lookback 期内各股票涨跌比例：
    - 上涨占比 >= 60% → "bull"
    - 上涨占比 <= 35% → "bear"
    - 其余 → "neutral"
    """
    up_count = 0
    total = 0
    for bars in bars_by_symbol.values():
        if idx >= len(bars) or idx < lookback:
            continue
        cur = bars[idx].close
        prev = bars[idx - lookback].close
        if cur <= 0 or prev <= 0:
            continue
        total += 1
        if cur > prev:
            up_count += 1
    if total == 0:
        return "neutral"
    ratio = up_count / total
    if ratio >= 0.60:
        return "bull"
    if ratio <= 0.35:
        return "bear"
    return "neutral"


def _apply_signal_blend(
    mom: float,
    bars: list[Bar],
    idx: int,
    config: BacktestConfig,
) -> float:
    """将动量信号与可选的反转信号混合。"""
    tech_score = mom
    if config.signal_mode == "mom_vol":
        vol = _signal_volatility(bars, idx, config.signal_vol_lookback_days)
        tech_score = mom - config.signal_vol_penalty * vol

    if config.enable_mean_reversion:
        rev = _compute_mean_reversion_score(bars, idx, config.mean_reversion_lookback)
        tech_score = (1.0 - config.mean_reversion_weight) * tech_score + config.mean_reversion_weight * rev

    return tech_score


def compute_momentum(
    bars_by_symbol: dict[str, list[Bar]],
    idx: int,
    config: BacktestConfig,
    factor_scores_by_symbol: dict[str, dict[str, float]] | None = None,
) -> list[tuple[str, float]]:
    """按信号得分排序，返回已排序的 (symbol, score)。"""

    scores: list[tuple[str, float]] = []

    for symbol, bars in bars_by_symbol.items():
        if idx >= len(bars):
            continue
        bar = bars[idx]
        if bar.is_st or bar.suspended or bar.close < config.min_price:
            continue

        prev_idx = idx - config.lookback_days
        if prev_idx < 0:
            continue

        prev_close = bars[prev_idx].close
        if prev_close <= 0:
            continue

        if config.enable_trend_filter and not _above_trend_ma(bars, idx, config.trend_ma_days):
            continue

        mom = bar.close / prev_close - 1.0
        tech_score = _apply_signal_blend(mom, bars, idx, config)

        score = tech_score
        if config.enable_multifactor:
            factors = (factor_scores_by_symbol or {}).get(symbol, {})
            fundamental_score = float(factors.get("fundamental", 0.0))
            event_score = float(factors.get("event", 0.0))
            alternative_score = float(factors.get("alternative", 0.0))
            institutional_score = float(factors.get("institutional", 0.0))
            chip_score = float(factors.get("chip", 0.0))
            score = (
                config.signal_weight_momentum * tech_score
                + config.factor_weight_fundamental * fundamental_score
                + config.factor_weight_event * event_score
                + config.factor_weight_alternative * alternative_score
                + config.factor_weight_institutional * institutional_score
                + config.factor_weight_chip * chip_score
            )

        scores.append((symbol, score))

    scores.sort(key=lambda x: x[1], reverse=True)
    return scores


def compute_momentum_from_cache(
    bars_by_symbol: dict[str, list[Bar]],
    idx: int,
    config: BacktestConfig,
    signal_cache,  # type: ignore[type-arg]  # SignalCache 实例，避免循环导入
    key_str: str,
    factor_scores_by_symbol: dict[str, dict[str, float]] | None = None,
) -> list[tuple[str, float]]:
    """从预计算缓存中查询信号并组合得分。

    替代 compute_momentum 使用，查找速度为 O(1) 每标的，
    适用于网格搜索/Walk-forward 等重复调用的场景。
    """
    scores: list[tuple[str, float]] = []

    for symbol, bars in bars_by_symbol.items():
        if idx >= len(bars):
            continue
        bar = bars[idx]
        if bar.is_st or bar.suspended or bar.close < config.min_price:
            continue

        prev_idx = idx - config.lookback_days
        if prev_idx < 0:
            continue

        # 从缓存查动量（key_str 已嵌入缓存键，无需再传）
        mom = signal_cache.get_momentum(symbol, idx)
        if mom is None:
            prev_close = bars[prev_idx].close
            if prev_close <= 0:
                continue
            mom = bars[idx].close / prev_close - 1.0

        # 从缓存查趋势
        if config.enable_trend_filter:
            trend = signal_cache.get_trend(symbol, idx)
            if trend is None:
                trend = _above_trend_ma(bars, idx, config.trend_ma_days)
            if not trend:
                continue

        tech_score = _apply_signal_blend(mom, bars, idx, config)

        score = tech_score
        if config.enable_multifactor:
            factors = (factor_scores_by_symbol or {}).get(symbol, {})
            fundamental_score = float(factors.get("fundamental", 0.0))
            event_score = float(factors.get("event", 0.0))
            alternative_score = float(factors.get("alternative", 0.0))
            institutional_score = float(factors.get("institutional", 0.0))
            chip_score = float(factors.get("chip", 0.0))
            score = (
                config.signal_weight_momentum * tech_score
                + config.factor_weight_fundamental * fundamental_score
                + config.factor_weight_event * event_score
                + config.factor_weight_alternative * alternative_score
                + config.factor_weight_institutional * institutional_score
                + config.factor_weight_chip * chip_score
            )

        scores.append((symbol, score))

    scores.sort(key=lambda x: x[1], reverse=True)
    return scores
