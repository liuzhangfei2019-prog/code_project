"""量化方案成熟度评估工具。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class MaturityDimension:
    """单个成熟度维度的评分结果。"""

    name: str
    score: int
    max_score: int
    status: str
    rationale: str


@dataclass(slots=True)
class MaturityReview:
    """整套量化方案的成熟度评估结果。"""

    stage: str
    overall_score: int
    max_score: int
    verdict: str
    dimensions: list[MaturityDimension]
    strengths: list[str]
    gaps: list[str]
    next_steps: list[str]


def _clamp_score(value: int, *, lower: int = 0, upper: int = 10) -> int:
    """将分值限制在合法区间。"""

    return max(lower, min(upper, int(value)))


def _status_from_ratio(score: int, max_score: int) -> str:
    """按分数占比给出成熟度状态。"""

    ratio = score / max_score if max_score > 0 else 0.0
    if ratio >= 0.8:
        return "强"
    if ratio >= 0.6:
        return "中"
    return "弱"


def _stage_from_overall_ratio(ratio: float) -> str:
    """根据综合得分占比判断所处阶段。"""

    if ratio >= 0.85:
        return "实盘可用"
    if ratio >= 0.70:
        return "仿真有效"
    if ratio >= 0.55:
        return "稳健有效"
    return "研究有效"


def build_maturity_review(
    *,
    tests_passed: int,
    single_annual_return: float,
    single_excess_return: float,
    single_sharpe: float,
    single_max_drawdown: float,
    risk_state: str,
    allow_new_positions: bool,
    auto_tune_oos_window_count: int,
    auto_tune_best_final_score: float,
    factor_ab_positive_count: int,
    factor_ab_total_count: int,
    pipeline_walkforward_ok: bool,
) -> MaturityReview:
    """依据当前实测证据构建成熟度评估。"""

    dimensions: list[MaturityDimension] = []

    research_score = 4
    if auto_tune_oos_window_count >= 4:
        research_score += 3
    elif auto_tune_oos_window_count >= 2:
        research_score += 2
    elif auto_tune_oos_window_count >= 1:
        research_score += 1
    if auto_tune_best_final_score > 0:
        research_score += 2
    if factor_ab_total_count > 0 and factor_ab_positive_count / factor_ab_total_count >= 0.6:
        research_score += 1
    research_score = _clamp_score(research_score)
    dimensions.append(
        MaturityDimension(
            name="研究有效性",
            score=research_score,
            max_score=10,
            status=_status_from_ratio(research_score, 10),
            rationale=(
                f"OOS 窗口数={auto_tune_oos_window_count}，"
                f"best_final_score={auto_tune_best_final_score:.4f}，"
                f"AB 正向次数={factor_ab_positive_count}/{factor_ab_total_count}。"
            ),
        )
    )

    performance_score = 2
    if single_annual_return > 0:
        performance_score += 3
    if single_excess_return > 0:
        performance_score += 3
    if single_sharpe >= 0.8:
        performance_score += 1
    elif single_sharpe >= 0.3:
        performance_score += 0
    else:
        performance_score -= 1
    if single_max_drawdown >= -0.2:
        performance_score += 1
    performance_score = _clamp_score(performance_score)
    dimensions.append(
        MaturityDimension(
            name="收益有效性",
            score=performance_score,
            max_score=10,
            status=_status_from_ratio(performance_score, 10),
            rationale=(
                f"年化收益={single_annual_return:.4f}，"
                f"超额收益={single_excess_return:.4f}，"
                f"夏普={single_sharpe:.4f}，"
                f"最大回撤={single_max_drawdown:.4f}。"
            ),
        )
    )

    risk_score = 5
    if risk_state == "NORMAL":
        risk_score += 3
    elif risk_state == "WARN":
        risk_score += 1
    else:
        risk_score -= 1
    if not allow_new_positions and risk_state == "STOP":
        risk_score += 2
    risk_score = _clamp_score(risk_score)
    dimensions.append(
        MaturityDimension(
            name="风控有效性",
            score=risk_score,
            max_score=10,
            status=_status_from_ratio(risk_score, 10),
            rationale=f"risk_state={risk_state}，allow_new_positions={allow_new_positions}。",
        )
    )

    engineering_score = 4
    if tests_passed >= 40:
        engineering_score += 3
    elif tests_passed >= 20:
        engineering_score += 2
    if pipeline_walkforward_ok:
        engineering_score += 3
    else:
        engineering_score -= 1
    engineering_score = _clamp_score(engineering_score)
    dimensions.append(
        MaturityDimension(
            name="工程稳定性",
            score=engineering_score,
            max_score=10,
            status=_status_from_ratio(engineering_score, 10),
            rationale=f"tests_passed={tests_passed}，pipeline_walkforward_ok={pipeline_walkforward_ok}。",
        )
    )

    production_score = (
        int(round((research_score + performance_score + risk_score + engineering_score) / 4))
    )
    if auto_tune_oos_window_count < 3:
        production_score -= 2
    if single_excess_return <= 0:
        production_score -= 2
    if risk_state == "STOP":
        production_score -= 1
    production_score = _clamp_score(production_score)
    dimensions.append(
        MaturityDimension(
            name="生产就绪度",
            score=production_score,
            max_score=10,
            status=_status_from_ratio(production_score, 10),
            rationale="综合研究、收益、风控、工程四项结果，并对 OOS 不足和负超额做额外扣分。",
        )
    )

    overall_score = sum(item.score for item in dimensions)
    max_score = sum(item.max_score for item in dimensions)
    ratio = overall_score / max_score if max_score > 0 else 0.0
    stage = _stage_from_overall_ratio(ratio)

    strengths: list[str] = []
    if tests_passed >= 40:
        strengths.append("单元测试覆盖基础较完整，工程基础稳定。")
    if risk_state == "STOP" and not allow_new_positions:
        strengths.append("风控与建议链路一致，弱势阶段能阻止继续开仓。")
    if factor_ab_positive_count > 0:
        strengths.append("增强因子在部分窗口中展现出正向改进潜力。")

    gaps: list[str] = []
    if single_excess_return <= 0:
        gaps.append("最新实测超额收益为负，收益层缺乏说服力。")
    if auto_tune_oos_window_count < 3:
        gaps.append("样本外窗口数量不足，统计置信度偏弱。")
    if not pipeline_walkforward_ok:
        gaps.append("日常流水线在短样本下无法稳定完成 walk-forward。")

    next_steps: list[str] = [
        "扩展时间区间与股票池，增加样本外窗口数量。",
        "修复 daily_pipeline 的短样本降级逻辑，避免 walk-forward 无窗口时报错。",
        "将成熟度评估纳入日常流水线，持续追踪阶段变化。",
    ]

    verdict = (
        "当前系统已具备研究型量化平台雏形，但尚未达到可稳定指导投资的成熟度。"
        if stage in {"研究有效", "稳健有效"}
        else "当前系统已具备较高成熟度，可进入更严格的仿真或小规模验证阶段。"
    )

    return MaturityReview(
        stage=stage,
        overall_score=overall_score,
        max_score=max_score,
        verdict=verdict,
        dimensions=dimensions,
        strengths=strengths,
        gaps=gaps,
        next_steps=next_steps,
    )
