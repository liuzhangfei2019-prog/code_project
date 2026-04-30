"""用于本地快速验证回测流程的样例数据生成器。"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path


def _trade_days(start: date, count: int) -> list[date]:
    """生成仅含工作日的样例日期序列。"""

    days: list[date] = []
    dt = start
    while len(days) < count:
        if dt.weekday() < 5:
            days.append(dt)
        dt += timedelta(days=1)
    return days


def _write_symbol(path: Path, symbol: str, base_price: float, seed: int) -> None:
    """使用伪随机游走生成单个标的的 CSV 数据。"""

    rng = random.Random(seed)
    dates = _trade_days(date(2024, 1, 2), 320)
    close = base_price

    with path.joinpath(f"{symbol}.csv").open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(
            [
                "date",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "is_st",
                "suspended",
                "limit_up",
                "limit_down",
            ]
        )
        for i, dt in enumerate(dates):
            drift = 0.0004 + (seed % 7) * 0.00005
            shock = rng.uniform(-0.03, 0.03)
            ret = drift + shock
            new_close = max(1.5, close * (1.0 + ret))
            is_limit_up = ret > 0.095
            is_limit_down = ret < -0.095
            suspended = 1 if i % 89 == 0 and i > 0 else 0

            high = max(close, new_close) * (1 + rng.uniform(0.0, 0.01))
            low = min(close, new_close) * (1 - rng.uniform(0.0, 0.01))
            volume = int(rng.uniform(1.0, 8.0) * 1_000_000)

            writer.writerow(
                [
                    dt.isoformat(),
                    round(close, 3),
                    round(high, 3),
                    round(low, 3),
                    round(new_close, 3),
                    volume,
                    0,
                    suspended,
                    int(is_limit_up),
                    int(is_limit_down),
                ]
            )
            close = new_close


def ensure_sample_data(data_dir: str | Path) -> Path:
    """确保样例 CSV 存在；若缺失则自动生成。"""

    path = Path(data_dir)
    path.mkdir(parents=True, exist_ok=True)
    if list(path.glob("*.csv")):
        return path

    symbols = [
        ("000001.SZ", 11.0, 11),
        ("000333.SZ", 40.0, 13),
        ("000651.SZ", 33.0, 17),
        ("600036.SH", 29.0, 19),
        ("600519.SH", 780.0, 23),
        ("601318.SH", 47.0, 29),
        ("601888.SH", 91.0, 31),
        ("688981.SH", 45.0, 37),
        ("300750.SZ", 160.0, 41),
        ("002475.SZ", 28.0, 43),
    ]
    for symbol, base_price, seed in symbols:
        _write_symbol(path, symbol, base_price, seed)

    return path
