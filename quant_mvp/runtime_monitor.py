"""运行期监控模块：策略漂移、仓位利用率、IC/IR 连续追踪。

提供运行期再验证能力，判断"当前策略是否仍在有效区间内"。
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from pathlib import Path

from .config import BacktestConfig
from .models import Bar

logger = logging.getLogger(__name__)


# ── 策略漂移监控 ────────────────────────────────────────────────────────────


@dataclass(slots=True)
class DriftReport:
    """策略漂移检测结果。"""

    check_date: str
    rolling_sharpe: float  # 近 N 日滚动夏普
    rolling_return: float  # 近 N 日累计收益
    rolling_max_dd: float  # 近 N 日最大回撤
    baseline_sharpe: float  # 基线夏普（完整期间）
    sharpe_drift_ratio: float  # (baseline - rolling) / |baseline|
    is_drifted: bool
    verdict: str


def detect_strategy_drift(
    equity_curve: list[float],
    *,
    rolling_days: int = 60,
    baseline_sharpe: float = 0.0,
    drift_threshold: float = 1.5,
) -> DriftReport:
    """检测策略是否已偏离基线表现。

    通过比较近 rolling_days 日的滚动夏普与基线夏普来判断。
    当 sharpe_drift_ratio > drift_threshold 时判定为漂移。

    Args:
        equity_curve: 净值序列
        rolling_days: 滚动窗口天数
        baseline_sharpe: 基线夏普（来自完整回测）
        drift_threshold: 漂移阈值（倍数）
    """
    today = datetime.now().strftime("%Y-%m-%d")

    if len(equity_curve) < rolling_days + 1:
        return DriftReport(
            check_date=today,
            rolling_sharpe=0.0,
            rolling_return=0.0,
            rolling_max_dd=0.0,
            baseline_sharpe=baseline_sharpe,
            sharpe_drift_ratio=0.0,
            is_drifted=False,
            verdict="数据不足，无法判断漂移",
        )

    recent = equity_curve[-rolling_days:]
    rets = [(recent[i] / recent[i - 1] - 1.0) for i in range(1, len(recent)) if recent[i - 1] > 0]

    if not rets:
        return DriftReport(
            check_date=today, rolling_sharpe=0.0, rolling_return=0.0, rolling_max_dd=0.0,
            baseline_sharpe=baseline_sharpe, sharpe_drift_ratio=0.0, is_drifted=False,
            verdict="无有效收益数据",
        )

    mean_ret = sum(rets) / len(rets)
    if len(rets) >= 2:
        var = sum((r - mean_ret) ** 2 for r in rets) / (len(rets) - 1)
        std_ret = math.sqrt(max(0.0, var))
    else:
        std_ret = 0.0

    rolling_sharpe = (mean_ret / std_ret * math.sqrt(252)) if std_ret > 0 else 0.0
    rolling_return = recent[-1] / recent[0] - 1.0 if recent[0] > 0 else 0.0

    # 近期最大回撤
    peak = recent[0]
    max_dd = 0.0
    for v in recent:
        peak = max(peak, v)
        dd = v / peak - 1.0 if peak > 0 else 0.0
        max_dd = min(max_dd, dd)

    if abs(baseline_sharpe) > 0.01:
        drift_ratio = (baseline_sharpe - rolling_sharpe) / abs(baseline_sharpe)
    else:
        drift_ratio = abs(rolling_sharpe)

    is_drifted = drift_ratio > drift_threshold

    if is_drifted:
        verdict = (f"策略漂移警告: 近{rolling_days}日夏普={rolling_sharpe:.2f} "
                   f"vs 基线={baseline_sharpe:.2f}, 偏离率={drift_ratio:.1%}")
    elif drift_ratio > drift_threshold * 0.6:
        verdict = (f"策略表现偏弱: 近{rolling_days}日夏普={rolling_sharpe:.2f} "
                   f"vs 基线={baseline_sharpe:.2f}, 偏离率={drift_ratio:.1%}")
    else:
        verdict = f"策略运行正常: 近{rolling_days}日夏普={rolling_sharpe:.2f}"

    return DriftReport(
        check_date=today,
        rolling_sharpe=round(rolling_sharpe, 4),
        rolling_return=round(rolling_return, 6),
        rolling_max_dd=round(max_dd, 6),
        baseline_sharpe=baseline_sharpe,
        sharpe_drift_ratio=round(drift_ratio, 4),
        is_drifted=is_drifted,
        verdict=verdict,
    )


# ── 仓位利用率监控 ────────────────────────────────────────────────────────────


@dataclass(slots=True)
class PositionUtilReport:
    """仓位利用率分析结果。"""

    check_date: str
    current_position_count: int
    target_position_count: int
    utilization_ratio: float  # 实际持仓数 / 目标 top_n
    cash_ratio: float  # 现金占总资产比
    avg_holding_days: float  # 平均持仓天数
    is_underutilized: bool
    verdict: str


def compute_position_utilization(
    holdings: dict[str, int],
    cash: float,
    portfolio_value: float,
    target_top_n: int,
    *,
    holding_start_indices: dict[str, int] | None = None,
    current_idx: int = 0,
    min_utilization: float = 0.5,
) -> PositionUtilReport:
    """计算仓位利用率。

    Args:
        holdings: 当前持仓 {symbol: shares}
        cash: 当前现金
        portfolio_value: 总资产
        target_top_n: 目标持仓数
        holding_start_indices: {symbol: 建仓日索引} 用于计算持仓天数
        current_idx: 当前日期索引
        min_utilization: 最低利用率阈值
    """
    today = datetime.now().strftime("%Y-%m-%d")
    actual = sum(1 for s in holdings.values() if s > 0)
    target = max(1, target_top_n)
    ratio = actual / target

    cash_ratio = cash / portfolio_value if portfolio_value > 0 else 1.0

    avg_days = 0.0
    if holding_start_indices and actual > 0:
        days_list = [current_idx - holding_start_indices.get(s, current_idx)
                     for s in holdings if holdings[s] > 0]
        avg_days = sum(days_list) / len(days_list) if days_list else 0.0

    is_underutilized = ratio < min_utilization

    if is_underutilized:
        verdict = f"仓位不足: {actual}/{target} (利用率={ratio:.0%}, 现金占比={cash_ratio:.0%})"
    elif cash_ratio > 0.5:
        verdict = f"现金占比过高: {cash_ratio:.0%}，持仓{actual}/{target}"
    else:
        verdict = f"仓位正常: {actual}/{target} (利用率={ratio:.0%})"

    return PositionUtilReport(
        check_date=today,
        current_position_count=actual,
        target_position_count=target,
        utilization_ratio=round(ratio, 4),
        cash_ratio=round(cash_ratio, 4),
        avg_holding_days=round(avg_days, 1),
        is_underutilized=is_underutilized,
        verdict=verdict,
    )


# ── IC/IR 连续追踪 ────────────────────────────────────────────────────────────


@dataclass(slots=True)
class ICTrackingRecord:
    """单次 IC 追踪记录。"""

    date: str
    factor_name: str
    ic: float
    ic_ir: float
    positive_ic_ratio: float
    num_periods: int
    is_effective: bool


@dataclass(slots=True)
class ICTrackingReport:
    """IC/IR 连续追踪报告。"""

    records: list[ICTrackingRecord]
    summary: dict[str, object]


def build_ic_tracking_record(
    factor_analyses: list,  # list[FactorAnalysis] 避免循环导入
    check_date: str | None = None,
) -> list[ICTrackingRecord]:
    """将因子分析结果转换为追踪记录。"""
    today = check_date or datetime.now().strftime("%Y-%m-%d")
    records = []
    for analysis in factor_analyses:
        records.append(ICTrackingRecord(
            date=today,
            factor_name=getattr(analysis, "factor_name", "unknown"),
            ic=round(getattr(analysis, "mean_ic", 0.0), 6),
            ic_ir=round(getattr(analysis, "ic_ir", 0.0), 4),
            positive_ic_ratio=round(getattr(analysis, "positive_ic_ratio", 0.0), 4),
            num_periods=getattr(analysis, "num_periods", 0),
            is_effective=getattr(analysis, "is_effective", False),
        ))
    return records


def append_ic_tracking_history(
    records: list[ICTrackingRecord],
    history_file: str | Path,
) -> Path:
    """将 IC 追踪记录追加到历史 CSV 文件。"""
    import csv

    path = Path(history_file)
    path.parent.mkdir(parents=True, exist_ok=True)
    exists = path.exists()

    fieldnames = ["date", "factor_name", "ic", "ic_ir", "positive_ic_ratio", "num_periods", "is_effective"]

    with path.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not exists:
            writer.writeheader()
        for r in records:
            writer.writerow(asdict(r))

    logger.info("IC 追踪记录已追加到 %s (%d 条)", path, len(records))
    return path


# ── 运行期综合验证 ────────────────────────────────────────────────────────────


@dataclass(slots=True)
class RuntimeVerification:
    """运行期综合验证结果。"""

    check_date: str
    drift: DriftReport | None
    position_util: PositionUtilReport | None
    ic_records: list[ICTrackingRecord]
    alerts: list[str]
    overall_status: str  # "ok" | "warning" | "critical"
    drift_status: str  # "ok" | "warning" | "critical" | "unknown"
    factor_health: str  # "healthy" | "degraded" | "invalid" | "unknown"


def run_runtime_verification(
    *,
    equity_curve: list[float] | None = None,
    baseline_sharpe: float = 0.0,
    holdings: dict[str, int] | None = None,
    cash: float = 0.0,
    portfolio_value: float = 0.0,
    target_top_n: int = 8,
    factor_analyses: list | None = None,
    rolling_days: int = 60,
    drift_threshold: float = 1.5,
) -> RuntimeVerification:
    """执行运行期综合验证。"""
    today = datetime.now().strftime("%Y-%m-%d")
    alerts: list[str] = []
    drift_status = "unknown"
    factor_health = "unknown"

    # 策略漂移
    drift = None
    if equity_curve and len(equity_curve) > 10:
        drift = detect_strategy_drift(
            equity_curve,
            rolling_days=rolling_days,
            baseline_sharpe=baseline_sharpe,
            drift_threshold=drift_threshold,
        )
        if drift.is_drifted:
            severe_drift = (
                drift.rolling_return <= -0.10
                or drift.rolling_max_dd <= -0.15
                or drift.rolling_sharpe <= -2.0
            )
            if severe_drift:
                drift_status = "critical"
                alerts.append(f"[CRITICAL] {drift.verdict}")
            else:
                drift_status = "warning"
                alerts.append(f"[WARNING] {drift.verdict}")
        elif drift.sharpe_drift_ratio > drift_threshold * 0.6:
            drift_status = "warning"
            alerts.append(f"[WARNING] {drift.verdict}")
        else:
            drift_status = "ok"

    # 仓位利用率
    position_util = None
    if holdings is not None:
        position_util = compute_position_utilization(
            holdings, cash, portfolio_value, target_top_n,
        )
        if position_util.is_underutilized:
            alerts.append(f"[WARNING] {position_util.verdict}")

    # IC 追踪
    ic_records: list[ICTrackingRecord] = []
    if factor_analyses:
        ic_records = build_ic_tracking_record(factor_analyses, today)
        ineffective = [r for r in ic_records if not r.is_effective]
        if len(ineffective) == len(ic_records) and ic_records:
            max_abs_ic = max(abs(float(r.ic)) for r in ic_records)
            max_abs_ic_ir = max(abs(float(r.ic_ir)) for r in ic_records)
            if max_abs_ic < 0.02 and max_abs_ic_ir < 0.15:
                factor_health = "invalid"
                alerts.append("[CRITICAL] 所有因子均无效，策略可能已失效")
            else:
                factor_health = "degraded"
                alerts.append("[WARNING] 所有因子当前不稳定，建议降低仓位并继续观察")
        elif ineffective:
            factor_health = "degraded"
            names = ", ".join(r.factor_name for r in ineffective)
            alerts.append(f"[WARNING] 以下因子无效: {names}")
        else:
            factor_health = "healthy"
    elif factor_analyses is not None:
        factor_health = "unknown"

    # 综合状态
    critical = sum(1 for a in alerts if "[CRITICAL]" in a)
    warnings = sum(1 for a in alerts if "[WARNING]" in a)
    if critical > 0:
        overall_status = "critical"
    elif warnings > 0:
        overall_status = "warning"
    else:
        overall_status = "ok"

    return RuntimeVerification(
        check_date=today,
        drift=drift,
        position_util=position_util,
        ic_records=ic_records,
        alerts=alerts,
        overall_status=overall_status,
        drift_status=drift_status,
        factor_health=factor_health,
    )


def save_runtime_verification(
    verification: RuntimeVerification,
    output_dir: str | Path,
) -> dict[str, str]:
    """保存运行期验证结果到 JSON 和 MD 文件。"""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    # JSON
    payload: dict[str, object] = {
        "check_date": verification.check_date,
        "overall_status": verification.overall_status,
        "drift_status": verification.drift_status,
        "factor_health": verification.factor_health,
        "alerts": verification.alerts,
    }
    if verification.drift:
        payload["strategy_drift"] = asdict(verification.drift)
    if verification.position_util:
        payload["position_utilization"] = asdict(verification.position_util)
    if verification.ic_records:
        payload["ic_tracking"] = [asdict(r) for r in verification.ic_records]

    json_path = out / "runtime_verification_latest.json"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # Markdown
    md_lines = [
        "# 运行期验证报告",
        "",
        f"- 检查日期: {verification.check_date}",
        f"- 综合状态: **{verification.overall_status.upper()}**",
        "",
    ]

    if verification.alerts:
        md_lines.append("## 告警")
        for alert in verification.alerts:
            md_lines.append(f"- {alert}")
        md_lines.append("")

    if verification.drift:
        d = verification.drift
        md_lines.extend([
            "## 策略漂移",
            f"- 滚动夏普: {d.rolling_sharpe}",
            f"- 基线夏普: {d.baseline_sharpe}",
            f"- 偏离率: {d.sharpe_drift_ratio:.1%}",
            f"- 是否漂移: {'是' if d.is_drifted else '否'}",
            f"- 判定: {d.verdict}",
            "",
        ])

    if verification.position_util:
        p = verification.position_util
        md_lines.extend([
            "## 仓位利用率",
            f"- 持仓数: {p.current_position_count}/{p.target_position_count}",
            f"- 利用率: {p.utilization_ratio:.0%}",
            f"- 现金占比: {p.cash_ratio:.0%}",
            f"- 判定: {p.verdict}",
            "",
        ])

    if verification.ic_records:
        md_lines.extend(["## 因子 IC/IR 追踪", ""])
        md_lines.append("| 因子 | IC | IC_IR | 正IC占比 | 有效 |")
        md_lines.append("|---|---:|---:|---:|---|")
        for r in verification.ic_records:
            md_lines.append(
                f"| {r.factor_name} | {r.ic:.4f} | {r.ic_ir:.2f} | {r.positive_ic_ratio:.0%} | {'✓' if r.is_effective else '✗'} |"
            )
        md_lines.append("")

    md_path = out / "runtime_verification_latest.md"
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    return {"json": str(json_path), "md": str(md_path)}
