"""回测结果解释模块。

提供统一的结果评价函数，供各运行脚本在结束时输出中文解读。
"""

from __future__ import annotations

from typing import Any

from .report import BenchmarkComparison, BacktestReport


def _grade_sharpe(sharpe: float) -> str:
    """根据夏普比率给出定性评价。"""

    if sharpe >= 1.2:
        return "优秀"
    if sharpe >= 0.8:
        return "良好"
    if sharpe >= 0.4:
        return "一般"
    return "偏弱"


def _grade_drawdown(max_drawdown: float) -> str:
    """根据最大回撤给出风险等级。"""

    if max_drawdown >= -0.10:
        return "回撤可控"
    if max_drawdown >= -0.20:
        return "回撤中等"
    if max_drawdown >= -0.30:
        return "回撤偏大"
    return "回撤过大"


def explain_backtest(
    rep: BacktestReport,
    benchmark: BenchmarkComparison | None = None,
) -> list[str]:
    """对单次回测结果生成可读解释。"""

    lines: list[str] = []
    lines.append(f"收益评价：总收益 {rep.total_return:.2%}，年化 {rep.annual_return:.2%}。")
    lines.append(f"风险评价：最大回撤 {rep.max_drawdown:.2%}（{_grade_drawdown(rep.max_drawdown)}）。")
    lines.append(f"效率评价：夏普 {rep.sharpe:.2f}（{_grade_sharpe(rep.sharpe)}）。")

    if rep.turnover >= 12:
        lines.append(f"交易评价：换手 {rep.turnover:.2f}x，交易频率偏高，实盘成本敏感。")
    elif rep.turnover >= 6:
        lines.append(f"交易评价：换手 {rep.turnover:.2f}x，交易活跃，需关注冲击成本。")
    else:
        lines.append(f"交易评价：换手 {rep.turnover:.2f}x，交易节奏相对温和。")

    if benchmark is not None:
        if benchmark.excess_total_return > 0:
            lines.append(f"相对表现：对基准超额 {benchmark.excess_total_return:.2%}，策略具备超额能力。")
        else:
            lines.append(f"相对表现：对基准超额 {benchmark.excess_total_return:.2%}，当前阶段跑输基准。")

    return lines


def explain_grid_best(best: dict[str, Any]) -> list[str]:
    """对网格搜索最佳参数给出简要评价。"""

    sharpe = float(best.get("sharpe", 0.0) or 0.0)
    annual = float(best.get("annual_return", 0.0) or 0.0)
    max_dd = float(best.get("max_drawdown", 0.0) or 0.0)
    lines = [
        f"最优组合评价：年化 {annual:.2%}，夏普 {sharpe:.2f}（{_grade_sharpe(sharpe)}），最大回撤 {max_dd:.2%}。",
        "建议：不要只看第一名参数，优先选择邻近参数也稳定的“参数平台区”。",
    ]
    return lines


def explain_walkforward(rows: list[dict[str, Any]]) -> list[str]:
    """对 Walk-forward 输出做样本外稳定性评价。"""

    if not rows:
        return ["样本外评价：无有效窗口，无法判断稳定性。"]

    wins = sum(1 for row in rows if float(row.get("oos_total_return", 0.0) or 0.0) > 0)
    win_rate = wins / len(rows)
    oos_cum = float(rows[-1].get("oos_cum_return", 0.0) or 0.0)
    lines = [f"样本外评价：累计收益 {oos_cum:.2%}，窗口胜率 {win_rate:.2%}。"]
    if win_rate >= 0.6:
        lines.append("稳定性判断：样本外表现较稳定。")
    elif win_rate >= 0.45:
        lines.append("稳定性判断：样本外稳定性一般，建议继续扩展样本验证。")
    else:
        lines.append("稳定性判断：样本外稳定性偏弱，建议回到参数与风控层重构。")
    return lines


def explain_stress_best(best: dict[str, Any]) -> list[str]:
    """对压力测试最优稳健组合做解释。"""

    score = float(best.get("robust_score", 0.0) or 0.0)
    std_sharpe = float(best.get("std_sharpe", 0.0) or 0.0)
    worst_dd = float(best.get("worst_drawdown", 0.0) or 0.0)
    lines = [
        f"稳健性评价：robust_score={score:.4f}，夏普波动={std_sharpe:.3f}，最差回撤={worst_dd:.2%}。",
    ]
    if std_sharpe <= 0.2 and worst_dd >= -0.20:
        lines.append("结论：在多成本场景下鲁棒性较好。")
    elif std_sharpe <= 0.35 and worst_dd >= -0.30:
        lines.append("结论：鲁棒性中等，建议小规模模拟盘先验证。")
    else:
        lines.append("结论：对成本或流动性冲击较敏感，暂不建议直接放量。")
    return lines
