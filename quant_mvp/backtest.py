"""A股回测引擎，包含交易规则与风险暴露控制。"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
import math
from typing import Any

from .config import BacktestConfig
from .models import Bar
from .report import BacktestReport, build_report
from .signal_cache import SignalCache, SignalCacheKey
from .strategy import compute_market_regime, compute_momentum, compute_momentum_from_cache

logger = logging.getLogger(__name__)
_SEEN_BACKTEST_WARNINGS: set[str] = set()


def _warn_once(key: str, message: str, *args: object) -> None:
    """同类回测告警只打印一次，避免长回测刷屏。"""

    if key in _SEEN_BACKTEST_WARNINGS:
        return
    _SEEN_BACKTEST_WARNINGS.add(key)
    logger.warning(message, *args)


def _bar_for_idx(bars_by_symbol: dict[str, list[Bar]], symbol: str, idx: int) -> Bar:
    """安全读取指定索引的 bar，异常时退回最后一个可用 bar。"""

    bars = bars_by_symbol[symbol]
    if not bars:
        raise ValueError(f"empty bars for symbol: {symbol}")
    if idx < len(bars):
        return bars[idx]
    _warn_once(
        f"short_bar_sequence:{symbol}",
        "bar sequence shorter than expected: symbol=%s idx=%d len=%d, fallback to last available bar",
        symbol,
        idx,
        len(bars),
    )
    return bars[-1]


@dataclass(slots=True)
class BacktestResult:
    """回测结果对象，包含净值曲线、持仓快照与汇总报告。"""

    dates: list[date]
    equity_curve: list[float]
    holdings_snapshots: list[dict[str, int]]
    report: BacktestReport
    capacity_estimate: float | None = None


def _align_bars_by_union_dates(bars_by_symbol: dict[str, list[Bar]]) -> tuple[list[date], dict[str, list[Bar]]]:
    """按并集交易日对齐全部标的；缺失日按停牌处理。"""

    symbols = list(bars_by_symbol)
    all_dates = sorted({bar.dt for symbol in symbols for bar in bars_by_symbol[symbol]})
    if not all_dates:
        raise ValueError("no dates in bars_by_symbol")

    aligned: dict[str, list[Bar]] = {}
    for symbol in symbols:
        dt_to_bar = {bar.dt: bar for bar in bars_by_symbol[symbol]}
        filled: list[Bar] = []
        last_close: float | None = None
        for dt in all_dates:
            bar = dt_to_bar.get(dt)
            if bar is not None:
                filled.append(bar)
                last_close = bar.close
                continue
            if last_close is None:
                filled.append(
                Bar(
                    dt=dt,
                    open=0.0,
                    high=0.0,
                    low=0.0,
                        close=0.0,
                        volume_shares=0.0,
                    is_st=True,
                    suspended=True,
                    limit_up=False,
                    limit_down=False,
                    amount_yuan=0.0,
                )
            )
            continue
        filled.append(
            Bar(
                    dt=dt,
                    open=last_close,
                    high=last_close,
                    low=last_close,
                    close=last_close,
                    volume_shares=0.0,
                is_st=False,
                suspended=True,
                limit_up=False,
                limit_down=False,
                amount_yuan=0.0,
            )
        )
        aligned[symbol] = filled

    # 防御性归一化：理论上上面的填充后每个标的长度都应等于 all_dates。
    # 若后续有异常输入触发少一根的边界情况，这里统一补成停牌 bar，避免估值阶段越界。
    target_len = len(all_dates)
    for symbol, bars in aligned.items():
        if len(bars) >= target_len:
            continue
        _warn_once(
            f"align_short_sequence:{symbol}",
            "aligned sequence shorter than union dates: symbol=%s len=%d target=%d, pad trailing suspended bars",
            symbol,
            len(bars),
            target_len,
        )
        last_bar = bars[-1] if bars else None
        start_idx = len(bars)
        for dt in all_dates[start_idx:]:
            if last_bar is None:
                bars.append(
                    Bar(
                        dt=dt,
                        open=0.0,
                        high=0.0,
                        low=0.0,
                        close=0.0,
                        volume_shares=0.0,
                        is_st=True,
                        suspended=True,
                        limit_up=False,
                        limit_down=False,
                        amount_yuan=0.0,
                    )
                )
            else:
                bars.append(
                    Bar(
                        dt=dt,
                        open=last_bar.close,
                        high=last_bar.close,
                        low=last_bar.close,
                        close=last_bar.close,
                        volume_shares=0.0,
                        is_st=last_bar.is_st,
                        suspended=True,
                        limit_up=False,
                        limit_down=False,
                        amount_yuan=0.0,
                    )
                )
    return all_dates, aligned


def _portfolio_value(cash: float, holdings: dict[str, int], bars_by_symbol: dict[str, list[Bar]], idx: int) -> float:
    """按 `idx` 时点收盘价计算组合市值。"""

    total = cash
    for symbol, shares in holdings.items():
        total += shares * _bar_for_idx(bars_by_symbol, symbol, idx).close
    return total


def _can_sell(symbol: str, idx: int, last_buy_idx: dict[str, int], bars_by_symbol: dict[str, list[Bar]]) -> bool:
    """判断是否可卖出（含T+1与可交易约束）。"""

    bar = _bar_for_idx(bars_by_symbol, symbol, idx)
    buy_idx = last_buy_idx.get(symbol, -999999)
    # A股 T+1：当日买入不可当日卖出。
    return (idx - buy_idx) >= 1 and (not bar.suspended) and (not bar.limit_down)


def _can_buy(symbol: str, idx: int, bars_by_symbol: dict[str, list[Bar]]) -> bool:
    """判断是否可买入（过滤 ST、停牌、涨停）。"""

    bar = _bar_for_idx(bars_by_symbol, symbol, idx)
    return (not bar.suspended) and (not bar.limit_up) and (not bar.is_st)


def _round_buy_shares(shares: int, lot_size: int) -> int:
    """买入股数按手数向下取整。"""

    if shares <= 0:
        return 0
    if lot_size <= 1:
        return shares
    return shares - shares % lot_size


def _round_sell_shares(target_shares: int, current_shares: int, lot_size: int) -> int:
    """卖出股数按规则取整，并支持一次性清仓。"""

    if target_shares <= 0:
        return 0
    if target_shares >= current_shares:
        return current_shares
    if lot_size <= 1:
        return target_shares
    rounded = target_shares - target_shares % lot_size
    return rounded if rounded > 0 else 0


def _is_rebalance_day(dates: list[date], idx: int, config: BacktestConfig) -> bool:
    """判断当前是否为调仓日。"""

    if idx < config.lookback_days:
        return False
    freq = (config.rebalance_frequency or "weekly").lower()
    if freq == "weekly":
        return dates[idx].weekday() == config.rebalance_weekday
    if freq == "monthly":
        if idx == 0:
            return True
        return dates[idx].month != dates[idx - 1].month
    raise ValueError(f"unsupported rebalance_frequency: {config.rebalance_frequency}")


def _safe_std(values: list[float]) -> float:
    """带边界保护地计算样本标准差。"""

    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    var = sum((x - mean) ** 2 for x in values) / (len(values) - 1)
    return math.sqrt(max(0.0, var))


def _compute_vol_exposure(equity_curve: list[float], config: BacktestConfig) -> float:
    """根据目标波动率计算仓位暴露系数。"""

    if config.target_vol_annual <= 0:
        return 1.0
    lb = max(2, config.vol_lookback_days)
    if len(equity_curve) < lb + 1:
        return 1.0
    daily_returns: list[float] = []
    start = len(equity_curve) - lb
    for i in range(start, len(equity_curve)):
        prev = equity_curve[i - 1]
        cur = equity_curve[i]
        if prev <= 0:
            continue
        daily_returns.append(cur / prev - 1.0)
    vol_daily = _safe_std(daily_returns)
    vol_ann = vol_daily * math.sqrt(252)
    if vol_ann <= 0:
        return config.max_exposure
    raw = config.target_vol_annual / vol_ann
    return min(config.max_exposure, max(config.min_exposure, raw))


def _compute_drawdown_exposure(
    equity: float,
    peak_equity: float,
    config: BacktestConfig,
    prev_dd_exposure: float = 1.0,
) -> float:
    """将当前回撤映射为对应的仓位暴露档位，支持滞后恢复防止频繁切换。

    恢复逻辑：从低档位恢复到高档位需要回撤回升超过 recovery_buffer。
    例如：回撤触及 -20% 后降到 0.4 仓位，需要回撤恢复到 -17% 以上才恢复到 0.7 仓位。
    """

    if peak_equity <= 0:
        return 1.0
    dd = round(equity / peak_equity - 1.0, 10)
    buf = config.drawdown_recovery_buffer

    # 当前回撤所处的"原始"档位
    if dd <= config.drawdown_hard_threshold:
        raw_exposure = config.drawdown_hard_exposure
    elif dd <= config.drawdown_soft_threshold:
        raw_exposure = config.drawdown_soft_exposure
    else:
        raw_exposure = 1.0

    # 滞后恢复：只有当回撤改善超过 buffer 时才允许档位上移
    if prev_dd_exposure <= config.drawdown_hard_exposure:
        # 当前在硬止损档位，需要回撤恢复到 soft 阈值 + buffer 以上才升档
        if dd > config.drawdown_soft_threshold + buf:
            return 1.0
        elif dd > config.drawdown_hard_threshold + buf:
            return config.drawdown_soft_exposure
        return config.drawdown_hard_exposure
    elif prev_dd_exposure <= config.drawdown_soft_exposure:
        # 当前在软止损档位，需要回撤恢复到 0 + buffer 以上才升档
        if dd > config.drawdown_soft_threshold + buf:
            return 1.0
        elif dd <= config.drawdown_hard_threshold:
            return config.drawdown_hard_exposure
        return config.drawdown_soft_exposure

    return raw_exposure


def _impact_fee(notional: float, account_value: float, config: BacktestConfig) -> float:
    """按成交额占净值比例计算基础非线性冲击成本。"""

    if config.impact_coeff <= 0 or notional <= 0 or account_value <= 0:
        return 0.0
    ratio = max(0.0, notional / account_value)
    base = notional * config.impact_coeff * (ratio**max(0.0, config.impact_power))
    return base


def _estimate_adv_value(bars: list[Bar], idx: int, lookback: int) -> float:
    """估算回看窗口内的 ADV 成交额（单位：元）。

    T2 修复后 `Bar.amount_yuan` 已统一为元，`Bar.volume_shares` 已统一为股。
    优先使用原始成交额字段；缺失时回退到 close × volume_shares（同样以元为单位）。
    """

    if not bars:
        return 0.0
    if idx >= len(bars):
        _warn_once(
            "adv_idx_out_of_range",
            "adv lookback index out of range: idx=%d len=%d, clamp to last bar",
            idx,
            len(bars),
        )
        idx = len(bars) - 1
    lb = max(1, lookback)
    start = max(0, idx - lb + 1)
    vals: list[float] = []
    for i in range(start, idx + 1):
        bar = bars[i]
        v = bar.amount_yuan if bar.amount_yuan > 0 else bar.close * bar.volume_shares
        if v > 0:
            vals.append(v)
    if not vals:
        return 0.0
    return sum(vals) / len(vals)


def _adv_notional_cap(
    bars_by_symbol: dict[str, list[Bar]],
    symbol: str,
    idx: int,
    config: BacktestConfig,
) -> float:
    """根据 ADV 参与率上限计算单笔可成交金额上限。"""

    if config.max_adv_participation >= 1.0:
        return float("inf")
    if config.max_adv_participation <= 0:
        return 0.0
    bars = bars_by_symbol.get(symbol, [])
    if not bars:
        return 0.0
    adv = _estimate_adv_value(bars, idx, config.impact_adv_lookback_days)
    if adv <= 0:
        return 0.0
    return adv * config.max_adv_participation


def _impact_fee_with_liquidity(
    notional: float,
    account_value: float,
    config: BacktestConfig,
    bars_by_symbol: dict[str, list[Bar]],
    symbol: str,
    idx: int,
) -> float:
    """考虑流动性的冲击成本：随成交额/ADV 比例放大。"""

    base = _impact_fee(notional, account_value, config)
    if base <= 0:
        return 0.0
    if config.impact_adv_scale <= 0 or config.impact_adv_exponent <= 0:
        return base
    bars = bars_by_symbol.get(symbol, [])
    if not bars:
        return base
    adv = _estimate_adv_value(bars, idx, config.impact_adv_lookback_days)
    if adv <= 0:
        return base * min(config.impact_max_multiplier, 2.0)
    ratio_adv = max(0.0, notional / adv)
    mult = 1.0 + config.impact_adv_scale * (ratio_adv**config.impact_adv_exponent)
    mult = min(max(1.0, mult), max(1.0, config.impact_max_multiplier))
    return base * mult


def _filter_selected_by_industry_limit(
    ranked_symbols: list[str],
    top_n: int,
    per_stock_weight: float,
    max_industry_weight: float,
    industry_by_symbol: dict[str, str] | None,
    benchmark_industry_weights: dict[str, float] | None,
    industry_dev_cap: float,
) -> list[str]:
    """在排序结果上叠加行业权重与相对基准超配约束。"""

    if not ranked_symbols or top_n <= 0:
        return []
    if (max_industry_weight >= 1.0 and industry_dev_cap >= 1.0) or per_stock_weight <= 0:
        return ranked_symbols[:top_n]

    industry_map = industry_by_symbol or {}
    max_count = int(max_industry_weight / per_stock_weight)
    max_count = max(1, max_count)
    counts: dict[str, int] = {}
    selected: list[str] = []
    bm_ind = benchmark_industry_weights or {}
    dev_cap = max(0.0, industry_dev_cap)

    for symbol in ranked_symbols:
        industry = industry_map.get(symbol, "UNKNOWN") or "UNKNOWN"
        next_count = counts.get(industry, 0) + 1
        if next_count > max_count:
            continue
        projected_weight = next_count * per_stock_weight
        if dev_cap < 1.0:
            bm_weight = bm_ind.get(industry, 0.0)
            if projected_weight > bm_weight + dev_cap:
                continue
        if counts.get(industry, 0) >= max_count:
            continue
        selected.append(symbol)
        counts[industry] = counts.get(industry, 0) + 1
        if len(selected) >= top_n:
            break
    return selected


def _resolve_factor_scores_for_idx(
    factor_scores_by_symbol: dict[str, Any] | None,
    dates: list[date],
    idx: int,
) -> dict[str, dict[str, float]] | None:
    """解析当前调仓日可用的因子分数，支持静态/时间线两种模式。"""

    if not factor_scores_by_symbol:
        return None
    if "__timeline__" not in factor_scores_by_symbol:
        return factor_scores_by_symbol  # type: ignore[return-value]

    raw_timeline = factor_scores_by_symbol.get("__timeline__")
    if not isinstance(raw_timeline, dict):
        return None
    current = dates[idx].isoformat()

    exact = raw_timeline.get(current)
    if isinstance(exact, dict):
        return exact  # type: ignore[return-value]

    # 找离当前最近且不晚于当前的快照；若不存在，则退化到最早快照。
    keys = sorted([k for k, v in raw_timeline.items() if isinstance(k, str) and isinstance(v, dict)])
    if not keys:
        return None
    prev_keys = [k for k in keys if k <= current]
    chosen = prev_keys[-1] if prev_keys else keys[0]
    chosen_scores = raw_timeline.get(chosen)
    if not isinstance(chosen_scores, dict):
        return None
    return chosen_scores  # type: ignore[return-value]


def run_backtest(
    bars_by_symbol: dict[str, list[Bar]],
    config: BacktestConfig,
    industry_by_symbol: dict[str, str] | None = None,
    benchmark_industry_weights: dict[str, float] | None = None,
    industry_dev_cap: float = 1.0,
    factor_scores_by_symbol: dict[str, Any] | None = None,
    signal_cache: SignalCache | None = None,
) -> BacktestResult:
    """执行完整回测流程，返回净值曲线与绩效报告。"""

    if not bars_by_symbol:
        raise ValueError("bars_by_symbol is empty")

    dates, aligned_bars_by_symbol = _align_bars_by_union_dates(bars_by_symbol)

    # ── 信号缓存初始化 ─────────────────────────────────────────────────────────
    # 若外部未传入缓存且启用了缓存开关，则自动创建并预计算
    if signal_cache is None and config.enable_signal_cache:
        signal_cache = SignalCache()
        signal_cache.precompute_all(aligned_bars_by_symbol, config)
        logger.info(
            "信号缓存已预计算，条目统计: %s",
            signal_cache.stats(),
        )
    # 构建缓存键字符串（供后续查询使用）
    cache_key_str = ""
    if signal_cache is not None:
        cache_key_str = SignalCacheKey.from_config(config).to_key_str()
    n = len(dates)
    if n <= config.lookback_days + 1:
        raise ValueError("not enough aligned bars for lookback window")

    cash = config.initial_cash
    holdings: dict[str, int] = {}
    last_buy_idx: dict[str, int] = {}
    equity_curve: list[float] = []
    snapshots: list[dict[str, int]] = []
    turnover_notional = 0.0
    peak_equity = config.initial_cash
    prev_dd_exposure = 1.0  # 追踪前一次回撤档位，用于滞后恢复

    for idx in range(n):
        if _is_rebalance_day(dates, idx, config):
            # 1) 交易前先计算风控暴露和换手预算。
            account_value_start = _portfolio_value(cash, holdings, aligned_bars_by_symbol, idx)
            peak_equity = max(peak_equity, account_value_start)
            vol_exposure = _compute_vol_exposure(equity_curve, config)
            dd_exposure = _compute_drawdown_exposure(account_value_start, peak_equity, config, prev_dd_exposure)
            prev_dd_exposure = dd_exposure  # 更新前一次回撤档位
            target_exposure = min(config.max_exposure, max(config.min_exposure, vol_exposure * dd_exposure))

            # 市场环境过滤：熊市/震荡市自动降低暴露
            if config.enable_regime_filter:
                regime = compute_market_regime(
                    aligned_bars_by_symbol, idx, config.regime_lookback_days,
                )
                if regime == "bear":
                    target_exposure = min(target_exposure, config.regime_bear_exposure)
                elif regime == "neutral":
                    target_exposure = min(target_exposure, config.regime_neutral_exposure)

            turnover_budget = account_value_start * max(0.0, config.max_turnover_per_rebalance)

            active_factor_scores = _resolve_factor_scores_for_idx(
                factor_scores_by_symbol=factor_scores_by_symbol,
                dates=dates,
                idx=idx,
            )
            # 优先使用缓存路径（O(1) 查询），无缓存时退化为原始遍历计算
            if signal_cache is not None and cache_key_str:
                scores = compute_momentum_from_cache(
                    aligned_bars_by_symbol,
                    idx,
                    config,
                    signal_cache,
                    cache_key_str,
                    factor_scores_by_symbol=active_factor_scores,
                )
            else:
                scores = compute_momentum(
                    aligned_bars_by_symbol,
                    idx,
                    config,
                    factor_scores_by_symbol=active_factor_scores,
                )
            min_signal_score = float(config.signal_score_min_threshold)
            ranked = [s for s, m in scores if m > min_signal_score]
            base_weight = min(1.0 / max(1, config.top_n), config.max_weight_per_stock)
            selected = _filter_selected_by_industry_limit(
                ranked_symbols=ranked,
                top_n=config.top_n,
                per_stock_weight=base_weight,
                max_industry_weight=config.max_industry_weight,
                industry_by_symbol=industry_by_symbol,
                benchmark_industry_weights=benchmark_industry_weights,
                industry_dev_cap=industry_dev_cap,
            )
            target_set = set(selected)

            # 步骤1：先卖出不在目标池中的持仓。
            for symbol in list(holdings):
                if symbol in target_set:
                    continue
                if not _can_sell(symbol, idx, last_buy_idx, aligned_bars_by_symbol):
                    continue
                shares = holdings[symbol]
                if shares <= 0:
                    continue
                if turnover_budget <= 0:
                    continue
                price = aligned_bars_by_symbol[symbol][idx].close * (1 - config.slippage_rate)
                notional = shares * price
                adv_cap = _adv_notional_cap(aligned_bars_by_symbol, symbol, idx, config)
                notional = min(notional, adv_cap)
                notional = min(notional, turnover_budget)
                sell_shares = int(notional / max(price, 0.01))
                sell_shares = _round_sell_shares(sell_shares, shares, config.lot_size)
                if sell_shares <= 0:
                    continue
                # A股可卖出零股，卖出不强制按整手取整。
                notional = sell_shares * price
                fee = notional * (config.fee_rate + config.stamp_duty_rate)
                fee += _impact_fee_with_liquidity(
                    notional,
                    account_value_start,
                    config,
                    aligned_bars_by_symbol,
                    symbol,
                    idx,
                )
                cash += notional - fee
                turnover_notional += notional
                turnover_budget -= notional
                remain = shares - sell_shares
                if remain > 0:
                    holdings[symbol] = remain
                else:
                    del holdings[symbol]

            # 步骤2：对目标池执行等权配置，并应用单票权重上限。
            if selected:
                account_value = _portfolio_value(cash, holdings, aligned_bars_by_symbol, idx)
                base_weight = min(1.0 / len(selected), config.max_weight_per_stock)
                target_value = account_value * base_weight * target_exposure

                # 先卖出超配部分。
                for symbol in selected:
                    current_shares = holdings.get(symbol, 0)
                    if current_shares <= 0:
                        continue
                    if not _can_sell(symbol, idx, last_buy_idx, aligned_bars_by_symbol):
                        continue
                    if turnover_budget <= 0:
                        continue
                    price = aligned_bars_by_symbol[symbol][idx].close * (1 - config.slippage_rate)
                    current_value = current_shares * aligned_bars_by_symbol[symbol][idx].close
                    if current_value <= target_value:
                        continue
                    delta_value = current_value - target_value
                    adv_cap = _adv_notional_cap(aligned_bars_by_symbol, symbol, idx, config)
                    delta_value = min(delta_value, adv_cap)
                    sell_shares = min(current_shares, int(delta_value / max(price, 0.01)))
                    if sell_shares <= 0:
                        continue
                    max_budget_shares = int(turnover_budget / max(price, 0.01))
                    sell_shares = min(sell_shares, max_budget_shares)
                    sell_shares = _round_sell_shares(sell_shares, current_shares, config.lot_size)
                    if sell_shares <= 0:
                        continue
                    notional = sell_shares * price
                    fee = notional * (config.fee_rate + config.stamp_duty_rate)
                    fee += _impact_fee_with_liquidity(
                        notional,
                        account_value_start,
                        config,
                        aligned_bars_by_symbol,
                        symbol,
                        idx,
                    )
                    cash += notional - fee
                    holdings[symbol] = current_shares - sell_shares
                    if holdings[symbol] == 0:
                        del holdings[symbol]
                    turnover_notional += notional
                    turnover_budget -= notional

                # 再买入低配部分。
                for symbol in selected:
                    if not _can_buy(symbol, idx, aligned_bars_by_symbol):
                        continue
                    if turnover_budget <= 0:
                        continue
                    price = aligned_bars_by_symbol[symbol][idx].close * (1 + config.slippage_rate)
                    current_shares = holdings.get(symbol, 0)
                    current_value = current_shares * aligned_bars_by_symbol[symbol][idx].close
                    if current_value >= target_value:
                        continue
                    delta_value = target_value - current_value
                    adv_cap = _adv_notional_cap(aligned_bars_by_symbol, symbol, idx, config)
                    delta_value = min(delta_value, adv_cap)
                    buy_shares = int(delta_value / max(price, 0.01))
                    buy_shares = _round_buy_shares(buy_shares, config.lot_size)
                    if buy_shares <= 0:
                        continue
                    max_affordable = int(cash / (price * (1 + config.fee_rate)))
                    max_affordable = _round_buy_shares(max_affordable, config.lot_size)
                    buy_shares = min(buy_shares, max_affordable)
                    max_budget_shares = int(turnover_budget / max(price, 0.01))
                    max_budget_shares = _round_buy_shares(max_budget_shares, config.lot_size)
                    buy_shares = min(buy_shares, max_budget_shares)
                    if buy_shares <= 0:
                        continue
                    notional = buy_shares * price
                    fee = notional * config.fee_rate
                    fee += _impact_fee_with_liquidity(
                        notional,
                        account_value_start,
                        config,
                        aligned_bars_by_symbol,
                        symbol,
                        idx,
                    )
                    cash -= notional + fee
                    if cash < 0:
                        # 冲击成本导致超支，回退本次买入。
                        cash += notional + fee
                        continue
                    holdings[symbol] = current_shares + buy_shares
                    last_buy_idx[symbol] = idx
                    turnover_notional += notional
                    turnover_budget -= notional

        equity = _portfolio_value(cash, holdings, aligned_bars_by_symbol, idx)
        peak_equity = max(peak_equity, equity)
        equity_curve.append(equity)
        if _is_rebalance_day(dates, idx, config) or idx == n - 1:
            snapshots.append(dict(holdings))

    report = build_report(dates, equity_curve, turnover_notional)

    # 策略容量估算：基于最后一期持仓的 ADV 约束。
    capacity_estimate: float | None = None
    if holdings and config.max_adv_participation < 1.0:
        last_idx = n - 1
        per_stock_caps: list[float] = []
        base_weight = 1.0 / max(1, len(holdings))
        for symbol in holdings:
            adv = _estimate_adv_value(aligned_bars_by_symbol[symbol], last_idx, config.impact_adv_lookback_days)
            if adv > 0 and base_weight > 0:
                cap = (adv * config.max_adv_participation) / base_weight
                per_stock_caps.append(cap)
        if per_stock_caps:
            capacity_estimate = min(per_stock_caps) * 0.6  # 安全折扣

    return BacktestResult(
        dates=dates,
        equity_curve=equity_curve,
        holdings_snapshots=snapshots,
        report=report,
        capacity_estimate=capacity_estimate,
    )
