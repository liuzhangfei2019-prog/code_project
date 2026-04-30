#!/usr/bin/env python3
"""交易日判断工具。

用法：
  python3 scripts/check_trade_day.py              # 判断今天
  python3 scripts/check_trade_day.py 2026-05-01   # 判断指定日期

退出码：
  0  = 是交易日
  1  = 非交易日（周末或节假日）

配置文件（可选，每年更新一次）：
  $ROOT/.config/cn_holidays.txt  — 每行一个 YYYY-MM-DD，为额外休市日
  $ROOT/.config/cn_extra_trade.txt — 每行一个 YYYY-MM-DD，为补班交易日（原本周末）
"""
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Set

ROOT = Path(__file__).resolve().parents[1]

# ── 已知 A 股休市日（请每年补充一次）─────────────────────────
_KNOWN_HOLIDAYS = {
    # 2026 元旦
    "2026-01-01", "2026-01-02",
    # 2026 春节（暂定，以官方公告为准）
    "2026-01-26", "2026-01-27", "2026-01-28", "2026-01-29",
    "2026-01-30", "2026-02-02", "2026-02-03",
    # 2026 清明
    "2026-04-06",
    # 2026 劳动节
    "2026-05-01", "2026-05-04", "2026-05-05",
    # 2026 端午（暂定）
    "2026-06-19",
    # 2026 国庆 + 中秋
    "2026-10-01", "2026-10-02", "2026-10-05",
    "2026-10-06", "2026-10-07", "2026-10-08",
    # 2027 元旦
    "2027-01-01",
}

# ── 补班交易日（本为周末但需上班，A 股开市）───────────────────
_KNOWN_EXTRA_TRADE = {
    # 2026 春节调休补班
    "2026-01-24", "2026-02-07",
    # 2026 劳动节调休补班
    "2026-05-09",
}


def _load_config_set(path: Path) -> Set[str]:
    if not path.exists():
        return set()
    lines = path.read_text(encoding="utf-8").splitlines()
    return {ln.strip() for ln in lines if ln.strip() and not ln.startswith("#")}


def is_trade_day(d: date) -> bool:
    iso = d.isoformat()
    holidays = _KNOWN_HOLIDAYS | _load_config_set(ROOT / ".config" / "cn_holidays.txt")
    extra_trade = _KNOWN_EXTRA_TRADE | _load_config_set(ROOT / ".config" / "cn_extra_trade.txt")

    if iso in extra_trade:
        return True
    if iso in holidays:
        return False
    # 周一至周五
    return d.weekday() < 5


def main() -> None:
    if len(sys.argv) >= 2:
        try:
            target = datetime.strptime(sys.argv[1], "%Y-%m-%d").date()
        except ValueError:
            print(f"[check_trade_day] invalid date: {sys.argv[1]}", file=sys.stderr)
            sys.exit(2)
    else:
        target = date.today()

    if is_trade_day(target):
        print(f"[check_trade_day] {target} is a trading day")
        sys.exit(0)
    else:
        print(f"[check_trade_day] {target} is NOT a trading day (skip)")
        sys.exit(1)


if __name__ == "__main__":
    main()
