"""投资者适当性模块。

定义投资者画像（资金规模、回撤承受力、持有周期），
并根据画像过滤和调整建议，防止将统一模型输出包装成个性化投顾。

核心逻辑：
- 定义标准投资者画像模板
- 根据画像匹配模型输出的适用边界
- 不符合适当性条件时明确标注 "不适配"
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)


@dataclass
class InvestorProfile:
    """投资者画像。"""

    profile_id: str = "default"
    risk_tolerance: str = "moderate"  # conservative / moderate / aggressive
    capital_scale: float = 1_000_000.0  # 可投资金规模（元）
    max_acceptable_drawdown: float = -0.15  # 可接受最大回撤
    min_holding_period_days: int = 30  # 最短持有周期（天）
    preferred_frequency: str = "weekly"  # 偏好调仓频率
    experience_years: int = 3  # 投资经验年限
    notes: str = ""


# 预定义的投资者画像模板
PROFILE_TEMPLATES: dict[str, InvestorProfile] = {
    "conservative": InvestorProfile(
        profile_id="conservative",
        risk_tolerance="conservative",
        capital_scale=500_000.0,
        max_acceptable_drawdown=-0.08,
        min_holding_period_days=60,
        preferred_frequency="monthly",
        experience_years=1,
    ),
    "moderate": InvestorProfile(
        profile_id="moderate",
        risk_tolerance="moderate",
        capital_scale=1_000_000.0,
        max_acceptable_drawdown=-0.15,
        min_holding_period_days=30,
        preferred_frequency="weekly",
        experience_years=3,
    ),
    "self_use_30dd": InvestorProfile(
        profile_id="self_use_30dd",
        risk_tolerance="aggressive",
        capital_scale=1_000_000.0,
        max_acceptable_drawdown=-0.30,
        min_holding_period_days=30,
        preferred_frequency="weekly",
        experience_years=3,
    ),
    "aggressive": InvestorProfile(
        profile_id="aggressive",
        risk_tolerance="aggressive",
        capital_scale=3_000_000.0,
        max_acceptable_drawdown=-0.25,
        min_holding_period_days=7,
        preferred_frequency="weekly",
        experience_years=5,
    ),
}


@dataclass
class SuitabilityResult:
    """适当性检查结果。"""

    is_suitable: bool = True
    risk_level: str = "medium"  # low / medium / high / very_high
    warnings: list[str] = field(default_factory=list)
    adjustments: list[str] = field(default_factory=list)
    disclaimer: str = ""

    def to_dict(self) -> dict:
        return {
            "is_suitable": self.is_suitable,
            "risk_level": self.risk_level,
            "warnings": self.warnings,
            "adjustments": self.adjustments,
            "disclaimer": self.disclaimer,
        }


# 标准免责声明
STANDARD_DISCLAIMER = (
    "本建议由量化模型自动生成，仅供研究参考，不构成个人化投资建议。"
    "模型基于历史数据回测，过往表现不代表未来收益。"
    "投资者应根据自身风险承受能力独立做出投资决策，"
    "并承担相应的投资风险。"
)


def classify_risk_level(
    *,
    max_drawdown: float,
    sharpe: float,
    risk_state: str,
) -> str:
    """根据策略表现和风险状态确定风险等级标签。

    参数:
        max_drawdown: 策略最大回撤
        sharpe: 策略夏普比率
        risk_state: 当前风险状态

    返回:
        "low" / "medium" / "high" / "very_high"
    """
    if risk_state == "STOP":
        return "very_high"

    if max_drawdown <= -0.20 or sharpe <= 0.0:
        return "very_high"
    if max_drawdown <= -0.12 or sharpe <= 0.5:
        return "high"
    if max_drawdown <= -0.08 or sharpe <= 1.0:
        return "medium"
    return "low"


def check_suitability(
    profile: InvestorProfile,
    *,
    strategy_max_drawdown: float = 0.0,
    strategy_sharpe: float = 0.0,
    strategy_turnover: float = 0.0,
    rebalance_frequency: str = "weekly",
    risk_state: str = "NORMAL",
    capacity_estimate: float = 0.0,
) -> SuitabilityResult:
    """执行适当性检查。

    将投资者画像与策略特性进行匹配，
    输出适当性结论、调整建议和警告。

    参数:
        profile: 投资者画像
        strategy_max_drawdown: 策略历史最大回撤
        strategy_sharpe: 策略夏普比率
        strategy_turnover: 策略换手率
        rebalance_frequency: 策略调仓频率
        risk_state: 当前风险状态
        capacity_estimate: 策略容量估算

    返回:
        SuitabilityResult
    """
    result = SuitabilityResult(disclaimer=STANDARD_DISCLAIMER)

    # 1. 风险等级
    result.risk_level = classify_risk_level(
        max_drawdown=strategy_max_drawdown,
        sharpe=strategy_sharpe,
        risk_state=risk_state,
    )

    warnings = result.warnings
    adjustments = result.adjustments

    # 2. 回撤承受力检查
    if strategy_max_drawdown < profile.max_acceptable_drawdown:
        warnings.append(
            f"策略最大回撤 {strategy_max_drawdown:.1%} 超过您的承受上限 "
            f"{profile.max_acceptable_drawdown:.1%}"
        )
        result.is_suitable = False

    # 3. 资金规模检查
    if capacity_estimate > 0 and profile.capital_scale > capacity_estimate:
        warnings.append(
            f"您的资金规模 {profile.capital_scale:,.0f} 元超过策略容量估算 "
            f"{capacity_estimate:,.0f} 元，可能产生较大冲击成本"
        )
        adjustments.append("建议降低配置比例或分散至多策略")

    # 4. 调仓频率匹配
    freq_order = {"daily": 0, "weekly": 1, "biweekly": 2, "monthly": 3}
    strategy_freq = freq_order.get(rebalance_frequency, 1)
    profile_freq = freq_order.get(profile.preferred_frequency, 1)
    if strategy_freq < profile_freq:
        warnings.append(
            f"策略调仓频率 ({rebalance_frequency}) 高于您的偏好 ({profile.preferred_frequency})"
        )
        adjustments.append("建议调整为更低频率的调仓模式")

    # 5. 风险等级 vs 风险承受力
    tolerance_map = {
        "conservative": {"low", "medium"},
        "moderate": {"low", "medium", "high"},
        "aggressive": {"low", "medium", "high", "very_high"},
    }
    acceptable = tolerance_map.get(profile.risk_tolerance, {"low", "medium"})
    if result.risk_level not in acceptable:
        warnings.append(
            f"当前风险等级 ({result.risk_level}) 超出 "
            f"{profile.risk_tolerance} 类型投资者的适配范围"
        )
        result.is_suitable = False

    # 6. 风控状态特殊处理
    if risk_state == "STOP":
        warnings.append("当前风控状态为 STOP，所有新仓建议已暂停")
        adjustments.append("等待风控状态恢复后再决策")
    elif risk_state == "WARN":
        adjustments.append("当前风控状态为 WARN，建议降低仓位")

    # 7. 经验匹配
    if profile.experience_years < 2 and result.risk_level in ("high", "very_high"):
        warnings.append("投资经验不足 2 年，不建议参与高风险策略")
        result.is_suitable = False

    return result


def format_suitability_report(
    profile: InvestorProfile,
    result: SuitabilityResult,
) -> str:
    """格式化适当性报告为 Markdown。"""
    lines: list[str] = []
    lines.append("# 适当性检查报告")
    lines.append("")

    status = "✅ 适配" if result.is_suitable else "⚠️ 不适配"
    lines.append(f"**结论**: {status}")
    lines.append(f"**风险等级**: {result.risk_level}")
    lines.append("")

    lines.append("## 投资者画像")
    lines.append("")
    lines.append(f"- 类型: {profile.risk_tolerance}")
    lines.append(f"- 资金规模: {profile.capital_scale:,.0f} 元")
    lines.append(f"- 可接受回撤: {profile.max_acceptable_drawdown:.0%}")
    lines.append(f"- 最短持有期: {profile.min_holding_period_days} 天")
    lines.append(f"- 投资经验: {profile.experience_years} 年")
    lines.append("")

    if result.warnings:
        lines.append("## 警告")
        lines.append("")
        for w in result.warnings:
            lines.append(f"- ⚠️ {w}")
        lines.append("")

    if result.adjustments:
        lines.append("## 调整建议")
        lines.append("")
        for a in result.adjustments:
            lines.append(f"- {a}")
        lines.append("")

    lines.append("## 免责声明")
    lines.append("")
    lines.append(result.disclaimer)
    lines.append("")

    return "\n".join(lines)
