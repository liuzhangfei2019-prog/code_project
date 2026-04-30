"""参数稳定性分析模块。

评估最优参数周边区域的绩效稳定性，识别"尖峰"型解 vs "平台"型解，
为投资决策提供参数鲁棒性依据。
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

from .config import BacktestConfig
from .models import Bar

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class NeighborResult:
    """单个邻域参数组合的回测结果。"""

    params: dict[str, object]
    sharpe: float
    annual_return: float
    max_drawdown: float
    total_return: float


@dataclass(slots=True)
class StabilityReport:
    """参数稳定性分析报告。"""

    center_params: dict[str, object]
    center_sharpe: float
    neighbors: list[NeighborResult]
    mean_sharpe: float
    std_sharpe: float
    min_sharpe: float
    max_sharpe: float
    sharpe_drop_ratio: float  # (center - min) / center
    stability_score: float  # 0~1，越高越稳定
    is_stable: bool
    verdict: str


def _generate_neighbor_configs(
    center: dict[str, object],
    *,
    perturbation: float = 0.2,
) -> list[dict[str, object]]:
    """生成最优参数 ±perturbation 范围内的邻域参数组合。"""

    neighbors: list[dict[str, object]] = []

    # 可扰动的关键参数
    param_specs: list[tuple[str, str, list]] = [
        # (param_name, type, candidate_values_or_deltas)
        ("lookback", "int_list", [10, 15, 20, 30, 40, 60]),
        ("top_n", "int_list", [4, 5, 6, 8, 10, 12]),
        ("max_weight", "float_pct", [-0.03, -0.02, 0.0, 0.02, 0.03]),
        ("max_industry_weight", "float_pct", [-0.10, -0.05, 0.0, 0.05, 0.10]),
    ]

    center_lookback = int(center.get("lookback", 20))
    center_top_n = int(center.get("top_n", 8))
    center_max_weight = float(center.get("max_weight", 0.12))
    center_max_industry_weight = float(center.get("max_industry_weight", 0.40))

    # 扰动 lookback
    for lb in [10, 15, 20, 30, 40, 60]:
        if lb != center_lookback:
            p = dict(center)
            p["lookback"] = lb
            neighbors.append(p)

    # 扰动 top_n
    for tn in [4, 5, 6, 8, 10, 12]:
        if tn != center_top_n:
            p = dict(center)
            p["top_n"] = tn
            neighbors.append(p)

    # 扰动 max_weight
    for delta in [-0.03, -0.02, 0.02, 0.03]:
        new_val = max(0.05, center_max_weight + delta)
        p = dict(center)
        p["max_weight"] = round(new_val, 3)
        neighbors.append(p)

    # 扰动 max_industry_weight
    for delta in [-0.10, -0.05, 0.05, 0.10]:
        new_val = max(0.15, min(1.0, center_max_industry_weight + delta))
        p = dict(center)
        p["max_industry_weight"] = round(new_val, 3)
        neighbors.append(p)

    return neighbors


def _params_to_config(params: dict[str, object]) -> BacktestConfig:
    """将参数字典映射到 BacktestConfig。"""
    cfg = BacktestConfig()
    if "lookback" in params:
        cfg.lookback_days = int(params["lookback"])
    if "top_n" in params:
        cfg.top_n = int(params["top_n"])
    if "max_weight" in params:
        cfg.max_weight_per_stock = float(params["max_weight"])
    if "max_industry_weight" in params:
        cfg.max_industry_weight = float(params["max_industry_weight"])
    if "rebalance_freq" in params:
        cfg.rebalance_frequency = str(params["rebalance_freq"])
    if "signal_mode" in params:
        cfg.signal_mode = str(params["signal_mode"])
    if "signal_vol_lookback_days" in params:
        cfg.signal_vol_lookback_days = int(params["signal_vol_lookback_days"])
    if "signal_vol_penalty" in params:
        cfg.signal_vol_penalty = float(params["signal_vol_penalty"])
    if "industry_dev_cap" in params:
        pass  # 需在 run_backtest 调用时传入
    if "enable_multifactor" in params:
        cfg.enable_multifactor = bool(params["enable_multifactor"])
    if "signal_weight_momentum" in params:
        cfg.signal_weight_momentum = float(params["signal_weight_momentum"])
    if "factor_weight_fundamental" in params:
        cfg.factor_weight_fundamental = float(params["factor_weight_fundamental"])
    if "factor_weight_event" in params:
        cfg.factor_weight_event = float(params["factor_weight_event"])
    if "factor_weight_alternative" in params:
        cfg.factor_weight_alternative = float(params["factor_weight_alternative"])
    if "factor_weight_institutional" in params:
        cfg.factor_weight_institutional = float(params["factor_weight_institutional"])
    if "factor_weight_chip" in params:
        cfg.factor_weight_chip = float(params["factor_weight_chip"])
    # 风控参数
    if "drawdown_soft_threshold" in params:
        cfg.drawdown_soft_threshold = float(params["drawdown_soft_threshold"])
    if "drawdown_hard_threshold" in params:
        cfg.drawdown_hard_threshold = float(params["drawdown_hard_threshold"])
    if "drawdown_soft_exposure" in params:
        cfg.drawdown_soft_exposure = float(params["drawdown_soft_exposure"])
    if "drawdown_hard_exposure" in params:
        cfg.drawdown_hard_exposure = float(params["drawdown_hard_exposure"])
    if "target_vol_annual" in params:
        cfg.target_vol_annual = float(params["target_vol_annual"])
    return cfg


def analyze_param_stability(
    bars_by_symbol: dict[str, list[Bar]],
    center_params: dict[str, object],
    center_sharpe: float,
    *,
    industry_by_symbol: dict[str, str] | None = None,
    industry_dev_cap: float = 1.0,
    factor_scores_by_symbol=None,
    min_stability_score: float = 0.6,
) -> StabilityReport:
    """分析最优参数周边区域的绩效稳定性。

    对最优参数的每个关键维度做 ±扰动回测，计算邻域夏普的均值/标准差/最小值。
    """
    from .backtest import run_backtest

    neighbors_params = _generate_neighbor_configs(center_params)
    neighbor_results: list[NeighborResult] = []

    for n_params in neighbors_params:
        try:
            cfg = _params_to_config(n_params)
            dev_cap = float(n_params.get("industry_dev_cap", industry_dev_cap))
            result = run_backtest(
                bars_by_symbol,
                cfg,
                industry_by_symbol=industry_by_symbol,
                industry_dev_cap=dev_cap,
                factor_scores_by_symbol=factor_scores_by_symbol,
            )
            neighbor_results.append(NeighborResult(
                params=n_params,
                sharpe=result.report.sharpe,
                annual_return=result.report.annual_return,
                max_drawdown=result.report.max_drawdown,
                total_return=result.report.total_return,
            ))
        except (ValueError, ZeroDivisionError) as exc:
            logger.debug("邻域参数回测失败: %s - %s", n_params, exc)
            continue

    if not neighbor_results:
        return StabilityReport(
            center_params=center_params,
            center_sharpe=center_sharpe,
            neighbors=[],
            mean_sharpe=center_sharpe,
            std_sharpe=0.0,
            min_sharpe=center_sharpe,
            max_sharpe=center_sharpe,
            sharpe_drop_ratio=0.0,
            stability_score=0.0,
            is_stable=False,
            verdict="无有效邻域结果，无法评估参数稳定性",
        )

    sharpes = [r.sharpe for r in neighbor_results]
    all_sharpes = [center_sharpe] + sharpes

    mean_s = sum(all_sharpes) / len(all_sharpes)
    if len(all_sharpes) >= 2:
        var_s = sum((s - mean_s) ** 2 for s in all_sharpes) / (len(all_sharpes) - 1)
        std_s = math.sqrt(max(0.0, var_s))
    else:
        std_s = 0.0
    min_s = min(all_sharpes)
    max_s = max(all_sharpes)

    drop_ratio = (center_sharpe - min_s) / abs(center_sharpe) if center_sharpe != 0 else 0.0

    # 稳定性评分：综合考虑夏普变异系数和最大跌幅
    cv = std_s / abs(mean_s) if mean_s != 0 else 999.0
    stability_score = max(0.0, min(1.0, 1.0 - cv)) * max(0.0, min(1.0, 1.0 - drop_ratio * 0.5))

    is_stable = stability_score >= min_stability_score

    if is_stable:
        verdict = (f"参数稳定(平台区): 邻域夏普均值={mean_s:.2f}, "
                   f"标准差={std_s:.2f}, 最小值={min_s:.2f}, "
                   f"稳定性评分={stability_score:.2f}")
    elif stability_score >= 0.4:
        verdict = (f"参数中等稳定: 邻域夏普均值={mean_s:.2f}, "
                   f"标准差={std_s:.2f}, 部分邻域表现下降明显")
    else:
        verdict = (f"参数不稳定(尖峰解): 邻域夏普均值={mean_s:.2f}, "
                   f"标准差={std_s:.2f}, 最低下降至={min_s:.2f}, "
                   f"建议选择更鲁棒的参数区域")

    return StabilityReport(
        center_params=center_params,
        center_sharpe=center_sharpe,
        neighbors=neighbor_results,
        mean_sharpe=mean_s,
        std_sharpe=std_s,
        min_sharpe=min_s,
        max_sharpe=max_s,
        sharpe_drop_ratio=drop_ratio,
        stability_score=stability_score,
        is_stable=is_stable,
        verdict=verdict,
    )


def format_stability_report(report: StabilityReport) -> str:
    """格式化参数稳定性分析报告为可读文本。"""
    lines = [
        "=" * 60,
        "参数稳定性分析报告",
        "=" * 60,
        "",
        f"中心参数: lookback={report.center_params.get('lookback')}, "
        f"top_n={report.center_params.get('top_n')}, "
        f"max_weight={report.center_params.get('max_weight')}",
        f"中心夏普: {report.center_sharpe:.2f}",
        "",
        f"邻域统计 ({len(report.neighbors)} 个组合):",
        f"  夏普均值: {report.mean_sharpe:.2f}",
        f"  夏普标准差: {report.std_sharpe:.2f}",
        f"  夏普范围: [{report.min_sharpe:.2f}, {report.max_sharpe:.2f}]",
        f"  最大跌幅比: {report.sharpe_drop_ratio:.1%}",
        "",
        f"稳定性评分: {report.stability_score:.2f} ({'稳定' if report.is_stable else '不稳定'})",
        f"结论: {report.verdict}",
    ]
    return "\n".join(lines)
