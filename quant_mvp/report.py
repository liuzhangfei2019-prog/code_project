"""绩效指标与对比报告工具。"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from datetime import date

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class BacktestReport:
    """策略核心绩效指标。"""

    start: date
    end: date
    total_return: float
    annual_return: float
    max_drawdown: float
    sharpe: float
    sortino: float
    calmar: float
    max_consecutive_loss_days: int
    turnover: float


@dataclass(slots=True)
class BenchmarkComparison:
    """相对基准指数的对比指标。"""

    benchmark_code: str
    benchmark_total_return: float
    benchmark_annual_return: float
    excess_total_return: float
    excess_annual_return: float
    information_ratio: float


def _safe_mean(values: list[float]) -> float:
    """计算均值；空列表返回 0。"""

    return sum(values) / len(values) if values else 0.0


def _safe_std(values: list[float]) -> float:
    """计算样本标准差；样本过短返回 0。"""

    if len(values) < 2:
        return 0.0
    mean = _safe_mean(values)
    var = sum((v - mean) ** 2 for v in values) / (len(values) - 1)
    return math.sqrt(var)


def build_report(dates: list[date], equity_curve: list[float], turnover_notional: float) -> BacktestReport:
    """根据净值曲线与换手额构建策略报告。"""

    start = dates[0]
    end = dates[-1]
    total_return = equity_curve[-1] / equity_curve[0] - 1.0
    num_days = max(1, len(equity_curve) - 1)
    annual_return = (1 + total_return) ** (252 / num_days) - 1 if equity_curve[0] > 0 else 0.0

    max_equity = equity_curve[0]
    max_drawdown = 0.0
    for v in equity_curve:
        max_equity = max(max_equity, v)
        dd = v / max_equity - 1.0
        max_drawdown = min(max_drawdown, dd)

    daily_returns = []
    for i in range(1, len(equity_curve)):
        prev = equity_curve[i - 1]
        cur = equity_curve[i]
        if prev > 0:
            daily_returns.append(cur / prev - 1.0)

    mean_r = _safe_mean(daily_returns)
    std_r = _safe_std(daily_returns)
    sharpe = 0.0 if std_r == 0 else (mean_r / std_r) * math.sqrt(252)

    # Sortino: 仅用下行波动衡量风险。
    downside = [r for r in daily_returns if r < 0]
    downside_std = _safe_std(downside) if len(downside) >= 2 else 0.0
    sortino = 0.0 if downside_std == 0 else (mean_r / downside_std) * math.sqrt(252)

    # Calmar: 年化收益 / |最大回撤|。
    calmar = 0.0 if max_drawdown == 0 else annual_return / abs(max_drawdown)

    # 最大连续亏损天数。
    max_consecutive_loss_days = 0
    current_streak = 0
    for r in daily_returns:
        if r < 0:
            current_streak += 1
            max_consecutive_loss_days = max(max_consecutive_loss_days, current_streak)
        else:
            current_streak = 0

    turnover = turnover_notional / equity_curve[0] if equity_curve[0] > 0 else 0.0
    return BacktestReport(
        start=start,
        end=end,
        total_return=total_return,
        annual_return=annual_return,
        max_drawdown=max_drawdown,
        sharpe=sharpe,
        sortino=sortino,
        calmar=calmar,
        max_consecutive_loss_days=max_consecutive_loss_days,
        turnover=turnover,
    )


def build_benchmark_comparison(
    dates: list[date],
    equity_curve: list[float],
    benchmark_close_by_date: dict[date, float],
    benchmark_code: str,
) -> BenchmarkComparison:
    """将策略净值曲线与基准收盘序列做对比。"""

    if not dates or not equity_curve:
        raise ValueError("empty dates/equity_curve")

    aligned: list[tuple[date, float, float]] = []
    for i, dt in enumerate(dates):
        bm_close = benchmark_close_by_date.get(dt)
        if bm_close is None or bm_close <= 0:
            continue
        aligned.append((dt, equity_curve[i], bm_close))
    if len(aligned) < 2:
        raise ValueError("insufficient benchmark aligned points")

    eq_start = aligned[0][1]
    eq_end = aligned[-1][1]
    bm_start = aligned[0][2]
    bm_end = aligned[-1][2]

    portfolio_total = eq_end / eq_start - 1.0 if eq_start > 0 else 0.0
    benchmark_total = bm_end / bm_start - 1.0 if bm_start > 0 else 0.0

    num_days = max(1, len(aligned) - 1)
    portfolio_annual = (1 + portfolio_total) ** (252 / num_days) - 1
    benchmark_annual = (1 + benchmark_total) ** (252 / num_days) - 1

    # Information Ratio: 超额日收益均值 / 跟踪误差（年化）。
    excess_daily: list[float] = []
    for i in range(1, len(aligned)):
        p_ret = aligned[i][1] / aligned[i - 1][1] - 1.0 if aligned[i - 1][1] > 0 else 0.0
        b_ret = aligned[i][2] / aligned[i - 1][2] - 1.0 if aligned[i - 1][2] > 0 else 0.0
        excess_daily.append(p_ret - b_ret)
    tracking_error = _safe_std(excess_daily)
    information_ratio = 0.0
    if tracking_error > 0 and excess_daily:
        information_ratio = (_safe_mean(excess_daily) / tracking_error) * math.sqrt(252)

    return BenchmarkComparison(
        benchmark_code=benchmark_code,
        benchmark_total_return=benchmark_total,
        benchmark_annual_return=benchmark_annual,
        excess_total_return=portfolio_total - benchmark_total,
        excess_annual_return=portfolio_annual - benchmark_annual,
        information_ratio=information_ratio,
    )
