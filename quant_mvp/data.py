"""回测所需的 CSV 数据加载工具。"""

from __future__ import annotations

import csv
import logging
import math
from datetime import datetime
from pathlib import Path

from .models import Bar
from .validation import validate_bars

logger = logging.getLogger(__name__)


def _as_bool(value: str) -> bool:
    """将多种真值字符串解析为布尔值。"""

    return value.strip() in {"1", "true", "True", "TRUE"}


def load_daily_bars(data_dir: str | Path) -> dict[str, list[Bar]]:
    """从目录中的 CSV 文件加载按标的组织的日线数据。

    每个 CSV 文件名视为标的代码，读取后按日期升序排序。
    """

    base = Path(data_dir)
    if not base.exists():
        raise FileNotFoundError(f"data directory not found: {base}")

    result: dict[str, list[Bar]] = {}
    for file in sorted(base.glob("*.csv")):
        symbol = file.stem
        bars: list[Bar] = []
        seen_dates: set[str] = set()
        with file.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            fieldnames = set(reader.fieldnames or [])
            # T2：兼容旧 CSV schema（列名 volume/turnover，单位为手/千元）。
            # 新 schema 使用 volume_shares（股）和 amount_yuan（元），读时统一换算。
            has_new_volume = "volume_shares" in fieldnames
            has_new_amount = "amount_yuan" in fieldnames
            for row in reader:
                date_str = row["date"]
                if date_str in seen_dates:
                    logger.warning("%s: 跳过重复日期 %s", symbol, date_str)
                    continue
                seen_dates.add(date_str)
                o, h, lo, c = float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"])
                if c <= 0 or h < lo:
                    logger.warning("%s %s: 价格异常 (O=%.2f H=%.2f L=%.2f C=%.2f)", symbol, date_str, o, h, lo, c)
                    continue
                if has_new_volume:
                    vol_shares = float(row.get("volume_shares") or 0.0)
                else:
                    vol_shares = float(row.get("volume") or 0.0) * 100.0
                if has_new_amount:
                    amount_yuan = float(row.get("amount_yuan") or 0.0)
                else:
                    amount_yuan = float(row.get("turnover") or 0.0) * 1000.0
                if any(math.isnan(v) or math.isinf(v) for v in (o, h, lo, c, vol_shares)):
                    logger.warning("%s %s: 包含 NaN/Inf 值", symbol, date_str)
                    continue
                if vol_shares < 0:
                    logger.warning("%s %s: 成交量为负 (%s 股)", symbol, date_str, vol_shares)
                    continue
                bars.append(
                    Bar(
                        dt=datetime.strptime(date_str, "%Y-%m-%d").date(),
                        open=o,
                        high=h,
                        low=lo,
                        close=c,
                        volume_shares=vol_shares,
                        is_st=_as_bool(row.get("is_st", "0")),
                        suspended=_as_bool(row.get("suspended", "0")),
                        limit_up=_as_bool(row.get("limit_up", "0")),
                        limit_down=_as_bool(row.get("limit_down", "0")),
                        amount_yuan=amount_yuan,
                    )
                )
        bars.sort(key=lambda x: x.dt)
        if bars:
            result[symbol] = bars

    if not result:
        raise ValueError(f"no csv files found under {base}")

    # 加载后执行数据质量校验
    report = validate_bars(result)
    if report.issues:
        for issue in report.issues:
            logger.warning("数据校验: [%s] %s - %s", issue.symbol, issue.category, issue.message)

    return result


def filter_bars_by_date(
    bars_by_symbol: dict[str, list[Bar]],
    *,
    start_date: str | None = None,
    end_date: str | None = None,
) -> dict[str, list[Bar]]:
    """按日期窗口过滤 bars（闭区间）。"""

    start_dt = datetime.strptime(start_date, "%Y-%m-%d").date() if start_date else None
    end_dt = datetime.strptime(end_date, "%Y-%m-%d").date() if end_date else None

    filtered: dict[str, list[Bar]] = {}
    for symbol, bars in bars_by_symbol.items():
        chunk = bars
        if start_dt is not None:
            chunk = [bar for bar in chunk if bar.dt >= start_dt]
        if end_dt is not None:
            chunk = [bar for bar in chunk if bar.dt <= end_dt]
        if chunk:
            filtered[symbol] = chunk
    return filtered
