"""交易对账模块。

对比目标持仓与实际持仓，生成对账报告。
检测未成交、部分成交、多余持仓等异常。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .order_state import Order, OrderStatus

logger = logging.getLogger(__name__)


@dataclass
class ReconciliationItem:
    """单标的对账条目。"""

    symbol: str = ""
    target_shares: int = 0
    actual_shares: int = 0
    diff: int = 0  # actual - target
    status: str = "match"  # match / over / under / unexpected


@dataclass
class ReconciliationReport:
    """对账报告。"""

    trade_date: date = field(default_factory=date.today)
    items: list[ReconciliationItem] = field(default_factory=list)
    total_matched: int = 0
    total_over: int = 0
    total_under: int = 0
    total_unexpected: int = 0
    order_summary: dict = field(default_factory=dict)
    is_clean: bool = True

    def to_dict(self) -> dict:
        return {
            "trade_date": self.trade_date.isoformat(),
            "is_clean": self.is_clean,
            "total_matched": self.total_matched,
            "total_over": self.total_over,
            "total_under": self.total_under,
            "total_unexpected": self.total_unexpected,
            "items": [
                {
                    "symbol": item.symbol,
                    "target_shares": item.target_shares,
                    "actual_shares": item.actual_shares,
                    "diff": item.diff,
                    "status": item.status,
                }
                for item in self.items
            ],
            "order_summary": self.order_summary,
        }


def reconcile_positions(
    target_holdings: dict[str, int],
    actual_holdings: dict[str, int],
    orders: list[Order] | None = None,
    trade_date: date | None = None,
) -> ReconciliationReport:
    """对比目标持仓与实际持仓，生成对账报告。

    参数:
        target_holdings: 目标持仓 {symbol: shares}
        actual_holdings: 实际持仓 {symbol: shares}
        orders: 当日订单列表（用于统计）
        trade_date: 交易日期

    返回:
        ReconciliationReport
    """
    report = ReconciliationReport(trade_date=trade_date or date.today())
    all_symbols = sorted(set(target_holdings) | set(actual_holdings))

    for symbol in all_symbols:
        target = target_holdings.get(symbol, 0)
        actual = actual_holdings.get(symbol, 0)
        diff = actual - target

        if diff == 0:
            status = "match"
            report.total_matched += 1
        elif target == 0 and actual > 0:
            status = "unexpected"
            report.total_unexpected += 1
        elif diff > 0:
            status = "over"
            report.total_over += 1
        else:
            status = "under"
            report.total_under += 1

        report.items.append(ReconciliationItem(
            symbol=symbol,
            target_shares=target,
            actual_shares=actual,
            diff=diff,
            status=status,
        ))

    report.is_clean = (report.total_over == 0 and report.total_under == 0 and report.total_unexpected == 0)

    # 订单汇总（单次遍历）
    if orders:
        counts = {"filled": 0, "partial": 0, "rejected": 0, "cancelled": 0}
        for o in orders:
            if o.status == OrderStatus.FILLED:
                counts["filled"] += 1
            elif o.status == OrderStatus.PARTIAL_FILLED:
                counts["partial"] += 1
            elif o.status == OrderStatus.REJECTED:
                counts["rejected"] += 1
            elif o.status == OrderStatus.CANCELLED:
                counts["cancelled"] += 1
        report.order_summary = {"total": len(orders), **counts}

    if not report.is_clean:
        logger.warning(
            "对账异常: over=%d, under=%d, unexpected=%d",
            report.total_over,
            report.total_under,
            report.total_unexpected,
        )

    return report


def save_reconciliation_report(
    report: ReconciliationReport,
    output_dir: str | Path,
) -> Path:
    """保存对账报告到 JSON 文件。"""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    filename = f"reconciliation_{report.trade_date.isoformat()}.json"
    path = output_dir / filename
    path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    latest_path = output_dir / "reconciliation_latest.json"
    latest_path.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return path


def format_reconciliation_md(report: ReconciliationReport) -> str:
    """将对账报告格式化为 Markdown。"""
    lines: list[str] = []
    lines.append(f"# 对账报告 {report.trade_date.isoformat()}")
    lines.append("")

    status_emoji = "✅" if report.is_clean else "⚠️"
    lines.append(f"状态: {status_emoji} {'清洁' if report.is_clean else '存在差异'}")
    lines.append("")

    lines.append(f"| 匹配 | 超持 | 欠持 | 意外持仓 |")
    lines.append(f"|------|------|------|----------|")
    lines.append(
        f"| {report.total_matched} | {report.total_over} | {report.total_under} | {report.total_unexpected} |"
    )
    lines.append("")

    if report.items:
        lines.append("## 明细")
        lines.append("")
        lines.append("| 标的 | 目标 | 实际 | 差异 | 状态 |")
        lines.append("|------|------|------|------|------|")
        for item in report.items:
            lines.append(
                f"| {item.symbol} | {item.target_shares} | {item.actual_shares} "
                f"| {item.diff:+d} | {item.status} |"
            )
        lines.append("")

    if report.order_summary:
        lines.append("## 订单汇总")
        lines.append("")
        for k, v in report.order_summary.items():
            lines.append(f"- {k}: {v}")
        lines.append("")

    return "\n".join(lines)
