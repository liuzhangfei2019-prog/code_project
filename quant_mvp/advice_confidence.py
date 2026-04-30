"""投资建议置信度分级与历史追踪模块。

为选股建议提供 High/Medium/Low 置信度标签，
并追踪历史建议的实际表现，形成策略追踪闭环。
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AdviceConfidence:
    """单条选股建议的置信度评估。"""

    symbol: str
    score: float
    confidence: str  # "HIGH" | "MEDIUM" | "LOW"
    factors: dict[str, float]
    reasoning: list[str]


@dataclass(slots=True)
class AdviceTracking:
    """单条建议的历史追踪记录。"""

    symbol: str
    advice_date: str
    confidence: str
    signal_score: float
    price_at_advice: float
    # 后续填充
    price_5d: float | None = None
    price_10d: float | None = None
    price_20d: float | None = None
    return_5d: float | None = None
    return_10d: float | None = None
    return_20d: float | None = None
    outcome: str = "pending"  # "pending" | "win" | "loss" | "neutral"


@dataclass(slots=True)
class TrackingSummary:
    """建议追踪汇总统计。"""

    total_advices: int
    tracked_advices: int
    win_count: int
    loss_count: int
    neutral_count: int
    pending_count: int
    win_rate: float
    avg_return_5d: float
    avg_return_10d: float
    avg_return_20d: float
    by_confidence: dict[str, dict[str, float]]


def grade_confidence(
    *,
    signal_score: float,
    oos_cum_return: float = 0.0,
    stress_robust_score: float = 0.0,
    factor_ic: float = 0.0,
    param_stability_score: float = 0.0,
    gate_pass_ratio: float = 0.0,
    risk_state: str = "NORMAL",
) -> tuple[str, float, list[str]]:
    """基于多维信息综合评估建议置信度。

    评分维度：
    1. 信号强度（signal_score 排名得分）
    2. 样本外表现（OOS 累计收益）
    3. 压力测试鲁棒性
    4. 因子 IC 有效性
    5. 参数稳定性
    6. Gate 通过率
    7. 当前风险状态

    Returns:
        (confidence_level, composite_score, reasoning_list)
    """
    composite = 0.0
    reasons: list[str] = []

    # 信号强度 (0-20分)
    sig_score = min(20.0, max(0.0, signal_score * 100))
    composite += sig_score
    if sig_score >= 15:
        reasons.append(f"信号强度较高 ({sig_score:.0f}/20)")

    # OOS 表现 (0-20分)
    oos_score = min(20.0, max(0.0, oos_cum_return * 100))
    composite += oos_score
    if oos_cum_return > 0.15:
        reasons.append(f"样本外收益良好 ({oos_cum_return:.1%})")
    elif oos_cum_return <= 0:
        reasons.append("样本外收益为负")

    # 压力测试鲁棒性 (0-15分)
    stress_score = min(15.0, max(0.0, stress_robust_score * 5))
    composite += stress_score
    if stress_robust_score > 2.0:
        reasons.append(f"压力测试表现稳健 ({stress_robust_score:.2f})")

    # 因子 IC 有效性 (0-15分)
    ic_score = min(15.0, max(0.0, abs(factor_ic) * 150))
    composite += ic_score
    if abs(factor_ic) > 0.05:
        reasons.append(f"因子预测力较强 (IC={factor_ic:.3f})")

    # 参数稳定性 (0-15分)
    stab_score = min(15.0, param_stability_score * 15)
    composite += stab_score
    if param_stability_score >= 0.6:
        reasons.append(f"参数区域稳定 ({param_stability_score:.2f})")
    elif param_stability_score < 0.4:
        reasons.append("参数稳定性不足")

    # Gate 通过率 (0-10分)
    gate_score = gate_pass_ratio * 10
    composite += gate_score
    if gate_pass_ratio >= 0.8:
        reasons.append(f"Gate 通过率高 ({gate_pass_ratio:.0%})")

    # 风险状态 (0-5分 / 扣分)
    if risk_state == "NORMAL":
        composite += 5
        reasons.append("风险状态正常")
    elif risk_state == "WARN":
        composite += 2
        reasons.append("风险状态警告")
    else:
        composite -= 10
        reasons.append("风险状态异常，建议暂停")

    # 归一化到 0-100
    composite = max(0.0, min(100.0, composite))

    if composite >= 70:
        confidence = "HIGH"
    elif composite >= 40:
        confidence = "MEDIUM"
    else:
        confidence = "LOW"

    return confidence, composite, reasons


def build_advice_with_confidence(
    ranked_symbols: list[tuple[str, float]],
    *,
    oos_cum_return: float = 0.0,
    stress_robust_score: float = 0.0,
    factor_ic: float = 0.0,
    param_stability_score: float = 0.0,
    gate_pass_ratio: float = 0.0,
    risk_state: str = "NORMAL",
    max_advice: int = 10,
) -> list[AdviceConfidence]:
    """为排名后的股票生成带置信度的建议列表。"""

    advices: list[AdviceConfidence] = []

    for i, (symbol, score) in enumerate(ranked_symbols[:max_advice]):
        confidence, composite, reasons = grade_confidence(
            signal_score=score,
            oos_cum_return=oos_cum_return,
            stress_robust_score=stress_robust_score,
            factor_ic=factor_ic,
            param_stability_score=param_stability_score,
            gate_pass_ratio=gate_pass_ratio,
            risk_state=risk_state,
        )
        advices.append(AdviceConfidence(
            symbol=symbol,
            score=composite,
            confidence=confidence,
            factors={
                "signal_score": score,
                "oos_cum": oos_cum_return,
                "stress_robust": stress_robust_score,
                "factor_ic": factor_ic,
                "param_stability": param_stability_score,
                "gate_pass": gate_pass_ratio,
            },
            reasoning=reasons,
        ))

    return advices


# ─── 建议历史追踪 ──────────────────────────────────────────────────────────────


def _atomic_write_json(path: Path, data: Any) -> None:
    """原子写入 JSON 文件（write-to-temp + rename）。"""
    tmp_path = path.with_suffix(".tmp")
    tmp_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )
    tmp_path.replace(path)


def save_advice_record(
    advice_file: str | Path,
    advices: list[AdviceConfidence],
    prices: dict[str, float],
    advice_date: str | None = None,
) -> None:
    """保存当日建议记录用于后续追踪。"""
    path = Path(advice_file)
    path.parent.mkdir(parents=True, exist_ok=True)

    dt = advice_date or datetime.now().strftime("%Y-%m-%d")

    # 加载已有记录
    existing: list[dict[str, Any]] = []
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(existing, list):
                existing = []
        except (json.JSONDecodeError, OSError):
            existing = []

    # 添加新记录
    for adv in advices:
        record = {
            "symbol": adv.symbol,
            "advice_date": dt,
            "confidence": adv.confidence,
            "signal_score": adv.score,
            "price_at_advice": prices.get(adv.symbol, 0.0),
            "reasoning": adv.reasoning,
            "return_5d": None,
            "return_10d": None,
            "return_20d": None,
            "outcome": "pending",
        }
        existing.append(record)

    # 保留最近 500 条
    existing = existing[-500:]
    _atomic_write_json(path, existing)


def update_tracking_returns(
    advice_file: str | Path,
    current_prices: dict[str, float],
    current_date: str,
) -> None:
    """更新历史建议的实际回报。"""
    path = Path(advice_file)
    if not path.exists():
        return

    try:
        records = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            return
    except (json.JSONDecodeError, OSError):
        return

    from datetime import datetime as _dt
    cur_dt = _dt.strptime(current_date, "%Y-%m-%d").date()

    for rec in records:
        if rec.get("outcome") != "pending":
            continue
        adv_dt = _dt.strptime(rec["advice_date"], "%Y-%m-%d").date()
        days_elapsed = (cur_dt - adv_dt).days

        symbol = rec["symbol"]
        if symbol not in current_prices:
            continue
        cur_price = current_prices[symbol]
        entry_price = rec.get("price_at_advice", 0.0)
        if entry_price <= 0:
            continue

        ret = cur_price / entry_price - 1.0

        if days_elapsed >= 5 and rec.get("return_5d") is None:
            rec["return_5d"] = ret
        if days_elapsed >= 10 and rec.get("return_10d") is None:
            rec["return_10d"] = ret
        if days_elapsed >= 20 and rec.get("return_20d") is None:
            rec["return_20d"] = ret
            # 20日后确定结果
            if ret > 0.02:
                rec["outcome"] = "win"
            elif ret < -0.02:
                rec["outcome"] = "loss"
            else:
                rec["outcome"] = "neutral"

    _atomic_write_json(path, records)


def compute_tracking_summary(advice_file: str | Path) -> TrackingSummary:
    """计算建议追踪汇总统计。"""
    path = Path(advice_file)
    records: list[dict[str, Any]] = []
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, list):
                records = data
        except (json.JSONDecodeError, OSError):
            pass

    total = len(records)
    tracked = sum(1 for r in records if r.get("outcome") != "pending")
    wins = sum(1 for r in records if r.get("outcome") == "win")
    losses = sum(1 for r in records if r.get("outcome") == "loss")
    neutrals = sum(1 for r in records if r.get("outcome") == "neutral")
    pending = total - tracked

    win_rate = wins / tracked if tracked > 0 else 0.0

    def _avg_ret(key: str) -> float:
        vals = [float(r[key]) for r in records if r.get(key) is not None]
        return sum(vals) / len(vals) if vals else 0.0

    avg_5d = _avg_ret("return_5d")
    avg_10d = _avg_ret("return_10d")
    avg_20d = _avg_ret("return_20d")

    # 按置信度分组统计
    by_conf: dict[str, dict[str, float]] = {}
    for conf_level in ["HIGH", "MEDIUM", "LOW"]:
        group = [r for r in records if r.get("confidence") == conf_level and r.get("outcome") != "pending"]
        if group:
            g_wins = sum(1 for r in group if r.get("outcome") == "win")
            g_rets = [float(r.get("return_20d", 0.0)) for r in group if r.get("return_20d") is not None]
            by_conf[conf_level] = {
                "count": len(group),
                "win_rate": g_wins / len(group),
                "avg_return_20d": sum(g_rets) / len(g_rets) if g_rets else 0.0,
            }

    return TrackingSummary(
        total_advices=total,
        tracked_advices=tracked,
        win_count=wins,
        loss_count=losses,
        neutral_count=neutrals,
        pending_count=pending,
        win_rate=win_rate,
        avg_return_5d=avg_5d,
        avg_return_10d=avg_10d,
        avg_return_20d=avg_20d,
        by_confidence=by_conf,
    )


def format_tracking_summary(summary: TrackingSummary) -> str:
    """格式化追踪汇总为可读文本。"""
    lines = [
        "=" * 60,
        "建议追踪汇总报告",
        "=" * 60,
        "",
        f"建议总数: {summary.total_advices}",
        f"已追踪: {summary.tracked_advices}, 待追踪: {summary.pending_count}",
        f"胜/负/平: {summary.win_count}/{summary.loss_count}/{summary.neutral_count}",
        f"胜率: {summary.win_rate:.1%}",
        "",
        f"平均收益 (5日): {summary.avg_return_5d:.2%}",
        f"平均收益 (10日): {summary.avg_return_10d:.2%}",
        f"平均收益 (20日): {summary.avg_return_20d:.2%}",
    ]

    if summary.by_confidence:
        lines.extend(["", "按置信度分组:"])
        for level in ["HIGH", "MEDIUM", "LOW"]:
            if level in summary.by_confidence:
                g = summary.by_confidence[level]
                lines.append(
                    f"  {level}: {int(g['count'])} 条, "
                    f"胜率={g['win_rate']:.1%}, "
                    f"20日均收益={g['avg_return_20d']:.2%}"
                )

    return "\n".join(lines)
