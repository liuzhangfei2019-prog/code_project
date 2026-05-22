"""数据质量校验与新鲜度检查模块。

提供 Bar 级别的完整性校验、异常值检测和数据新鲜度评估，
确保进入策略和回测引擎的数据符合质量标准。
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from .models import Bar

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ValidationIssue:
    """单条数据质量问题记录。"""

    symbol: str
    date: date
    severity: str  # "error" | "warning"
    category: str
    message: str


@dataclass(slots=True)
class ValidationReport:
    """数据质量校验汇总报告。"""

    total_symbols: int
    total_bars: int
    issues: list[ValidationIssue]
    passed: bool
    error_count: int
    warning_count: int
    symbols_with_errors: list[str]

    def summary(self) -> str:
        lines = [
            f"数据质量校验: {self.total_symbols} 标的, {self.total_bars} 条记录",
            f"结果: {'通过' if self.passed else '未通过'}",
            f"错误: {self.error_count}, 警告: {self.warning_count}",
        ]
        if self.symbols_with_errors:
            lines.append(f"问题标的: {', '.join(self.symbols_with_errors[:10])}")
        return "\n".join(lines)


@dataclass(slots=True)
class FreshnessReport:
    """数据新鲜度检查报告。"""

    latest_date: date | None
    expected_date: date
    days_stale: int
    is_fresh: bool
    stale_symbols: list[str]
    message: str


def validate_bars(
    bars_by_symbol: dict[str, list[Bar]],
    *,
    max_price: float = 5000.0,
    max_daily_return: float = 0.22,
    min_bars_per_symbol: int = 20,
) -> ValidationReport:
    """对加载的 Bar 数据执行完整性校验。

    检查项：
    1. OHLC 合规性（0 < L <= C <= H, O > 0）
    2. 成交量非负
    3. 极端价格值（超过 max_price）
    4. 日收益率异常（超过 max_daily_return，含涨跌停 ~20%）
    5. 数据量不足（低于 min_bars_per_symbol）
    6. NaN/Inf 检测
    """
    issues: list[ValidationIssue] = []
    total_bars = 0
    symbols_with_errors: set[str] = set()

    for symbol, bars in bars_by_symbol.items():
        total_bars += len(bars)

        if len(bars) < min_bars_per_symbol:
            issues.append(ValidationIssue(
                symbol=symbol,
                date=bars[0].dt if bars else date.today(),
                severity="warning",
                category="insufficient_data",
                message=f"数据量不足: {len(bars)} 条 (最低 {min_bars_per_symbol})",
            ))

        for i, bar in enumerate(bars):
            # T2：volume 字段重命名为 volume_shares（单位：股），不影响校验逻辑本身。
            o, h, l, c, v = bar.open, bar.high, bar.low, bar.close, bar.volume_shares

            # NaN/Inf 批量检测（用 math.isfinite 代替逐字段 isnan+isinf）
            if not (math.isfinite(o) and math.isfinite(h) and math.isfinite(l)
                    and math.isfinite(c) and math.isfinite(v)):
                for field_name, val in [("open", o), ("high", h),
                                         ("low", l), ("close", c),
                                         ("volume_shares", v)]:
                    if not math.isfinite(val):
                        issues.append(ValidationIssue(
                            symbol=symbol, date=bar.dt, severity="error",
                            category="nan_inf",
                            message=f"{field_name}={val}",
                        ))
                        symbols_with_errors.add(symbol)

            # OHLC 合规性
            if c <= 0 or o <= 0:
                issues.append(ValidationIssue(
                    symbol=symbol, date=bar.dt, severity="error",
                    category="invalid_price",
                    message=f"O={o:.2f} C={c:.2f}",
                ))
                symbols_with_errors.add(symbol)

            if h < l and h > 0:
                issues.append(ValidationIssue(
                    symbol=symbol, date=bar.dt, severity="error",
                    category="hl_inversion",
                    message=f"H={h:.2f} < L={l:.2f}",
                ))
                symbols_with_errors.add(symbol)

            # 成交量非负（停牌可为 0）
            if v < 0:
                issues.append(ValidationIssue(
                    symbol=symbol, date=bar.dt, severity="error",
                    category="negative_volume",
                    message=f"volume_shares={v}",
                ))
                symbols_with_errors.add(symbol)

            # 极端价格
            if c > max_price:
                issues.append(ValidationIssue(
                    symbol=symbol, date=bar.dt, severity="warning",
                    category="extreme_price",
                    message=f"close={c:.2f} > {max_price}",
                ))

            # 日收益率异常（跳过第一根 bar 和停牌区间）
            if i > 0 and not bar.suspended and bars[i - 1].close > 0:
                ret = abs(c / bars[i - 1].close - 1.0)
                if ret > max_daily_return:
                    issues.append(ValidationIssue(
                        symbol=symbol, date=bar.dt, severity="warning",
                        category="extreme_return",
                        message=f"日收益率={ret:.2%} > {max_daily_return:.0%}",
                    ))

    error_count = sum(1 for i in issues if i.severity == "error")
    warning_count = sum(1 for i in issues if i.severity == "warning")

    return ValidationReport(
        total_symbols=len(bars_by_symbol),
        total_bars=total_bars,
        issues=issues,
        passed=error_count == 0,
        error_count=error_count,
        warning_count=warning_count,
        symbols_with_errors=sorted(symbols_with_errors),
    )


def clean_bars(
    bars_by_symbol: dict[str, list[Bar]],
    *,
    min_bars: int = 20,
) -> dict[str, list[Bar]]:
    """清洗数据：移除价格异常/NaN/Inf 的 bar，过滤数据量不足的标的。"""

    cleaned: dict[str, list[Bar]] = {}
    removed_count = 0

    for symbol, bars in bars_by_symbol.items():
        valid_bars: list[Bar] = []
        for bar in bars:
            # 检查 NaN/Inf
            if any(math.isnan(v) or math.isinf(v) for v in
                   [bar.open, bar.high, bar.low, bar.close, bar.volume_shares]):
                removed_count += 1
                continue
            # 检查基本价格合规
            if bar.close <= 0 or bar.open <= 0:
                removed_count += 1
                continue
            if bar.high < bar.low and bar.high > 0:
                removed_count += 1
                continue
            if bar.volume_shares < 0:
                removed_count += 1
                continue
            valid_bars.append(bar)

        if len(valid_bars) >= min_bars:
            cleaned[symbol] = valid_bars

    if removed_count > 0:
        logger.info("数据清洗: 移除 %d 条异常记录", removed_count)

    dropped = len(bars_by_symbol) - len(cleaned)
    if dropped > 0:
        logger.info("数据清洗: 过滤 %d 个数据量不足的标的", dropped)

    return cleaned


def check_data_freshness(
    bars_by_symbol: dict[str, list[Bar]],
    *,
    reference_date: date | None = None,
    max_stale_days: int = 3,
) -> FreshnessReport:
    """检查数据新鲜度，识别过期标的。

    Args:
        bars_by_symbol: 按标的组织的日线数据
        reference_date: 参考日期（默认今天）
        max_stale_days: 最大允许过期天数（含非交易日缓冲）
    """
    ref = reference_date or date.today()
    stale_symbols: list[str] = []
    latest_overall: date | None = None

    for symbol, bars in bars_by_symbol.items():
        if not bars:
            stale_symbols.append(symbol)
            continue
        sym_latest = bars[-1].dt
        if latest_overall is None or sym_latest > latest_overall:
            latest_overall = sym_latest
        delta = (ref - sym_latest).days
        if delta > max_stale_days:
            stale_symbols.append(symbol)

    if latest_overall is None:
        return FreshnessReport(
            latest_date=None,
            expected_date=ref,
            days_stale=999,
            is_fresh=False,
            stale_symbols=stale_symbols,
            message="无有效数据",
        )

    days_stale = (ref - latest_overall).days
    is_fresh = days_stale <= max_stale_days

    if is_fresh:
        msg = f"数据新鲜: 最新日期 {latest_overall}, 延迟 {days_stale} 天"
    else:
        msg = f"数据过期: 最新日期 {latest_overall}, 延迟 {days_stale} 天 (阈值 {max_stale_days} 天)"

    return FreshnessReport(
        latest_date=latest_overall,
        expected_date=ref,
        days_stale=days_stale,
        is_fresh=is_fresh,
        stale_symbols=sorted(stale_symbols),
        message=msg,
    )


def check_csv_freshness(
    data_dir: str | Path,
    *,
    reference_date: date | None = None,
    max_stale_days: int = 3,
) -> FreshnessReport:
    """直接从 CSV 目录检查数据新鲜度（不加载全部数据）。"""

    base = Path(data_dir)
    ref = reference_date or date.today()
    stale_symbols: list[str] = []
    latest_overall: date | None = None

    csv_files = list(base.glob("*.csv"))
    if not csv_files:
        return FreshnessReport(
            latest_date=None,
            expected_date=ref,
            days_stale=999,
            is_fresh=False,
            stale_symbols=[],
            message=f"目录 {base} 中无 CSV 文件",
        )

    for csv_file in csv_files:
        symbol = csv_file.stem
        try:
            # 只读最后几行获取最新日期
            lines = csv_file.read_text(encoding="utf-8").strip().split("\n")
            if len(lines) < 2:
                stale_symbols.append(symbol)
                continue
            last_line = lines[-1]
            date_str = last_line.split(",")[0].strip()
            from datetime import datetime
            dt = datetime.strptime(date_str, "%Y-%m-%d").date()
            if latest_overall is None or dt > latest_overall:
                latest_overall = dt
            if (ref - dt).days > max_stale_days:
                stale_symbols.append(symbol)
        except (ValueError, IndexError, OSError):
            stale_symbols.append(symbol)

    if latest_overall is None:
        return FreshnessReport(
            latest_date=None, expected_date=ref, days_stale=999,
            is_fresh=False, stale_symbols=stale_symbols,
            message="无法解析任何 CSV 日期",
        )

    days_stale = (ref - latest_overall).days
    is_fresh = days_stale <= max_stale_days
    msg = f"CSV 数据{'新鲜' if is_fresh else '过期'}: 最新 {latest_overall}, 延迟 {days_stale} 天"

    return FreshnessReport(
        latest_date=latest_overall, expected_date=ref,
        days_stale=days_stale, is_fresh=is_fresh,
        stale_symbols=sorted(stale_symbols), message=msg,
    )
