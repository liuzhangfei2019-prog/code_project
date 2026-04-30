"""因子分析模块：IC/IR 计算与因子有效性评估。

提供横截面 IC（信息系数）、IC_IR（信息比率）、IC 衰减曲线等分析工具，
用于评估单因子预测能力和因子组合有效性。
"""

from __future__ import annotations

import math
import logging
from dataclasses import dataclass, field
from datetime import date

from .models import Bar
from .config import BacktestConfig

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class FactorICResult:
    """单期横截面 IC 计算结果。"""

    date: date
    ic: float
    num_stocks: int


@dataclass(slots=True)
class FactorAnalysis:
    """因子 IC/IR 完整分析报告。"""

    factor_name: str
    ic_series: list[FactorICResult]
    mean_ic: float
    std_ic: float
    ic_ir: float
    positive_ic_ratio: float
    num_periods: int
    is_effective: bool
    verdict: str


def _rank_values(values: list[float]) -> list[float]:
    """将数值列表转换为排名（0-based）。"""
    indexed = sorted(enumerate(values), key=lambda x: x[1])
    ranks = [0.0] * len(values)
    for rank, (orig_idx, _) in enumerate(indexed):
        ranks[orig_idx] = float(rank)
    return ranks


def _spearman_rank_correlation(x: list[float], y: list[float]) -> float:
    """计算 Spearman 秩相关系数。"""
    if len(x) != len(y) or len(x) < 3:
        return 0.0

    rx = _rank_values(x)
    ry = _rank_values(y)

    n = len(x)
    mean_rx = sum(rx) / n
    mean_ry = sum(ry) / n

    # 单次遍历同时计算协方差和标准差
    cov = 0.0
    ss_x = 0.0
    ss_y = 0.0
    for i in range(n):
        dx = rx[i] - mean_rx
        dy = ry[i] - mean_ry
        cov += dx * dy
        ss_x += dx * dx
        ss_y += dy * dy

    std_x = math.sqrt(max(0.0, ss_x))
    std_y = math.sqrt(max(0.0, ss_y))

    if std_x == 0 or std_y == 0:
        return 0.0
    return cov / (std_x * std_y)


def compute_factor_ic(
    bars_by_symbol: dict[str, list[Bar]],
    factor_scores: dict[str, float],
    date_idx: int,
    forward_days: int = 5,
) -> FactorICResult | None:
    """计算单期横截面 IC：因子值与未来 N 日收益的 Spearman 秩相关。

    Args:
        bars_by_symbol: 对齐后的日线数据
        factor_scores: {symbol: score} 当期因子值
        date_idx: 当前日期索引
        forward_days: 前瞻收益天数
    """
    factor_vals: list[float] = []
    forward_rets: list[float] = []

    for symbol, bars in bars_by_symbol.items():
        if symbol not in factor_scores:
            continue
        if date_idx + forward_days >= len(bars):
            continue
        current_close = bars[date_idx].close
        future_close = bars[date_idx + forward_days].close
        if current_close <= 0 or future_close <= 0:
            continue
        if bars[date_idx].suspended or bars[date_idx + forward_days].suspended:
            continue

        factor_vals.append(factor_scores[symbol])
        forward_rets.append(future_close / current_close - 1.0)

    if len(factor_vals) < 10:
        return None

    ic = _spearman_rank_correlation(factor_vals, forward_rets)

    dt = bars_by_symbol[next(iter(bars_by_symbol))][date_idx].dt
    return FactorICResult(date=dt, ic=ic, num_stocks=len(factor_vals))


def compute_momentum_factor_scores(
    bars_by_symbol: dict[str, list[Bar]],
    date_idx: int,
    lookback: int,
) -> dict[str, float]:
    """计算动量因子值：过去 lookback 天的收益率。"""
    scores: dict[str, float] = {}
    for symbol, bars in bars_by_symbol.items():
        if date_idx < lookback or date_idx >= len(bars):
            continue
        prev_close = bars[date_idx - lookback].close
        cur_close = bars[date_idx].close
        if prev_close <= 0 or cur_close <= 0:
            continue
        if bars[date_idx].suspended or bars[date_idx].is_st:
            continue
        scores[symbol] = cur_close / prev_close - 1.0
    return scores


def compute_volatility_factor_scores(
    bars_by_symbol: dict[str, list[Bar]],
    date_idx: int,
    lookback: int,
) -> dict[str, float]:
    """计算波动率因子值：过去 lookback 天的日收益标准差（取负值，低波为优）。"""
    scores: dict[str, float] = {}
    lb = max(5, lookback)
    for symbol, bars in bars_by_symbol.items():
        start = date_idx - lb + 1
        if start <= 0 or date_idx >= len(bars):
            continue
        rets: list[float] = []
        for i in range(start, date_idx + 1):
            if bars[i - 1].close > 0 and bars[i].close > 0:
                rets.append(bars[i].close / bars[i - 1].close - 1.0)
        if len(rets) < 2:
            continue
        mean = sum(rets) / len(rets)
        var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
        vol = math.sqrt(max(0.0, var))
        scores[symbol] = -vol  # 低波动为正向
    return scores


def compute_reversal_factor_scores(
    bars_by_symbol: dict[str, list[Bar]],
    date_idx: int,
    lookback: int = 5,
) -> dict[str, float]:
    """计算短期反转因子值：过去 lookback 天收益率取负（短期跌多的反弹概率高）。"""
    scores: dict[str, float] = {}
    for symbol, bars in bars_by_symbol.items():
        if date_idx < lookback or date_idx >= len(bars):
            continue
        prev_close = bars[date_idx - lookback].close
        cur_close = bars[date_idx].close
        if prev_close <= 0 or cur_close <= 0:
            continue
        if bars[date_idx].suspended or bars[date_idx].is_st:
            continue
        scores[symbol] = -(cur_close / prev_close - 1.0)  # 反转
    return scores


def analyze_factor(
    bars_by_symbol: dict[str, list[Bar]],
    factor_name: str,
    factor_score_fn,
    *,
    start_idx: int = 60,
    step: int = 5,
    forward_days: int = 5,
    min_ic_ir: float = 0.15,
) -> FactorAnalysis:
    """对指定因子执行完整 IC/IR 分析。

    Args:
        bars_by_symbol: 对齐后的日线数据
        factor_name: 因子名称
        factor_score_fn: 调用签名 fn(bars_by_symbol, date_idx) -> dict[str, float]
        start_idx: 开始计算的日期索引
        step: 每隔 step 个交易日计算一次 IC
        forward_days: 前瞻收益天数
        min_ic_ir: IC_IR 有效性阈值
    """
    if not bars_by_symbol:
        return FactorAnalysis(
            factor_name=factor_name, ic_series=[], mean_ic=0.0, std_ic=0.0,
            ic_ir=0.0, positive_ic_ratio=0.0, num_periods=0,
            is_effective=False, verdict="无数据",
        )

    n = min(len(bars) for bars in bars_by_symbol.values())
    ic_results: list[FactorICResult] = []

    for idx in range(start_idx, n - forward_days, step):
        scores = factor_score_fn(bars_by_symbol, idx)
        result = compute_factor_ic(bars_by_symbol, scores, idx, forward_days)
        if result is not None:
            ic_results.append(result)

    if not ic_results:
        return FactorAnalysis(
            factor_name=factor_name, ic_series=[], mean_ic=0.0, std_ic=0.0,
            ic_ir=0.0, positive_ic_ratio=0.0, num_periods=0,
            is_effective=False, verdict="IC 计算结果为空",
        )

    ics = [r.ic for r in ic_results]
    mean_ic = sum(ics) / len(ics)
    if len(ics) >= 2:
        var = sum((ic - mean_ic) ** 2 for ic in ics) / (len(ics) - 1)
        std_ic = math.sqrt(max(0.0, var))
    else:
        std_ic = 0.0

    ic_ir = mean_ic / std_ic if std_ic > 0 else 0.0
    positive_ratio = sum(1 for ic in ics if ic > 0) / len(ics)

    is_effective = abs(ic_ir) >= min_ic_ir and abs(mean_ic) >= 0.02

    if is_effective:
        direction = "正向" if mean_ic > 0 else "反向"
        verdict = f"因子有效({direction}): IC均值={mean_ic:.4f}, IC_IR={ic_ir:.2f}, 正IC占比={positive_ratio:.0%}"
    elif abs(mean_ic) >= 0.02:
        verdict = f"因子信号存在但不稳定: IC均值={mean_ic:.4f}, IC_IR={ic_ir:.2f}"
    else:
        verdict = f"因子无效: IC均值={mean_ic:.4f}, IC_IR={ic_ir:.2f}"

    return FactorAnalysis(
        factor_name=factor_name,
        ic_series=ic_results,
        mean_ic=mean_ic,
        std_ic=std_ic,
        ic_ir=ic_ir,
        positive_ic_ratio=positive_ratio,
        num_periods=len(ic_results),
        is_effective=is_effective,
        verdict=verdict,
    )


def analyze_all_factors(
    bars_by_symbol: dict[str, list[Bar]],
    config: BacktestConfig,
    *,
    forward_days: int = 5,
    external_factor_scores: dict[str, dict[str, float]] | None = None,
) -> list[FactorAnalysis]:
    """分析所有内置因子和外部因子的有效性。

    Returns:
        各因子的 IC/IR 分析结果列表
    """
    results: list[FactorAnalysis] = []

    # 动量因子
    lookback = config.lookback_days
    results.append(analyze_factor(
        bars_by_symbol, "动量",
        lambda b, idx: compute_momentum_factor_scores(b, idx, lookback),
        forward_days=forward_days,
    ))

    # 波动率因子
    vol_lb = config.signal_vol_lookback_days
    results.append(analyze_factor(
        bars_by_symbol, "低波动",
        lambda b, idx: compute_volatility_factor_scores(b, idx, vol_lb),
        forward_days=forward_days,
    ))

    # 短期反转因子
    results.append(analyze_factor(
        bars_by_symbol, "短期反转",
        lambda b, idx: compute_reversal_factor_scores(b, idx, 5),
        forward_days=forward_days,
    ))

    # 外部因子（基本面/事件/另类/机构/筹码）
    if external_factor_scores:
        def _resolve_external_snapshot(idx: int) -> dict[str, dict[str, float]]:
            payload = external_factor_scores or {}
            if "__timeline__" not in payload:
                return payload
            raw_timeline = payload.get("__timeline__", {})
            if not isinstance(raw_timeline, dict) or not bars_by_symbol:
                return {}
            ref_bars = next(iter(bars_by_symbol.values()))
            if idx >= len(ref_bars):
                return {}
            current = ref_bars[idx].dt.isoformat()
            exact = raw_timeline.get(current)
            if isinstance(exact, dict):
                return exact
            keys = sorted([k for k, v in raw_timeline.items() if isinstance(k, str) and isinstance(v, dict)])
            if not keys:
                return {}
            prev_keys = [k for k in keys if k <= current]
            chosen = prev_keys[-1] if prev_keys else keys[0]
            chosen_payload = raw_timeline.get(chosen)
            return chosen_payload if isinstance(chosen_payload, dict) else {}

        for factor_key in ["fundamental", "event", "alternative", "institutional", "chip"]:
            factor_name_map = {
                "fundamental": "基本面",
                "event": "事件",
                "alternative": "另类",
                "institutional": "机构持仓",
                "chip": "筹码",
            }

            def _make_fn(fkey: str):
                def fn(b: dict[str, list[Bar]], idx: int) -> dict[str, float]:
                    snapshot = _resolve_external_snapshot(idx)
                    return {
                        sym: scores.get(fkey, 0.0)
                        for sym, scores in snapshot.items()
                        if fkey in scores
                    }
                return fn

            results.append(analyze_factor(
                bars_by_symbol,
                factor_name_map.get(factor_key, factor_key),
                _make_fn(factor_key),
                forward_days=forward_days,
            ))

    return results


def compute_ic_decay(
    bars_by_symbol: dict[str, list[Bar]],
    factor_score_fn,
    *,
    horizons: list[int] | None = None,
    start_idx: int = 60,
    step: int = 5,
) -> list[tuple[int, float]]:
    """计算因子 IC 在不同前瞻期的衰减曲线。

    Returns:
        [(horizon_days, mean_ic), ...] 衰减序列
    """
    if horizons is None:
        horizons = [1, 3, 5, 10, 20]

    decay: list[tuple[int, float]] = []
    n = min(len(bars) for bars in bars_by_symbol.values()) if bars_by_symbol else 0

    for h in horizons:
        ics: list[float] = []
        for idx in range(start_idx, n - h, step):
            scores = factor_score_fn(bars_by_symbol, idx)
            result = compute_factor_ic(bars_by_symbol, scores, idx, h)
            if result is not None:
                ics.append(result.ic)
        mean_ic = sum(ics) / len(ics) if ics else 0.0
        decay.append((h, mean_ic))

    return decay


def format_factor_report(analyses: list[FactorAnalysis]) -> str:
    """将因子分析结果格式化为可读文本报告。"""
    lines = ["=" * 60, "因子有效性分析报告", "=" * 60, ""]

    effective = [a for a in analyses if a.is_effective]
    ineffective = [a for a in analyses if not a.is_effective]

    if effective:
        lines.append(f"有效因子 ({len(effective)} 个):")
        for a in effective:
            lines.append(f"  ✓ {a.factor_name}: IC={a.mean_ic:.4f}, IC_IR={a.ic_ir:.2f}, "
                         f"正IC占比={a.positive_ic_ratio:.0%}, 期数={a.num_periods}")
        lines.append("")

    if ineffective:
        lines.append(f"无效/不稳定因子 ({len(ineffective)} 个):")
        for a in ineffective:
            lines.append(f"  ✗ {a.factor_name}: IC={a.mean_ic:.4f}, IC_IR={a.ic_ir:.2f}, "
                         f"正IC占比={a.positive_ic_ratio:.0%}")
        lines.append("")

    lines.append("建议:")
    if effective:
        lines.append(f"  • 可用因子: {', '.join(a.factor_name for a in effective)}")
    if ineffective:
        lines.append(f"  • 建议剔除: {', '.join(a.factor_name for a in ineffective)}")
    if not effective:
        lines.append("  • 警告: 无有效因子，建议重新审视策略逻辑")

    return "\n".join(lines)
