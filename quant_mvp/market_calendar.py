"""T8：MarketCalendar 接口层。

把散落在 tushare_data.py 里的"日历/日期"工具收敛到一个对象上，方便：
- 测试时 mock 一个固定的交易日历，而不是 monkeypatch 整个 tushare_data 模块。
- 后续真正实现 point-in-time 股票池时（T1 方案 B），UniverseProvider 可以注入它。

本次只做接口与最小委托；具体实现仍在 tushare_data.py，不影响现有行为。
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Protocol


class MarketCalendarProtocol(Protocol):
    """市场日历最小接口。"""

    def as_iso(self, value: str | date) -> str: ...

    def as_yyyymmdd(self, value: str | date) -> str: ...

    def is_trading_day(self, value: str | date) -> bool: ...


class MarketCalendar:
    """通用 A 股市场日历的轻量实现。

    暂不接入 Tushare trade_cal；is_trading_day 仅基于周内日去判断，
    供本地测试与 UniverseProvider 注入使用。未来可派生 TushareMarketCalendar
    覆盖 is_trading_day 完整实现。
    """

    def as_iso(self, value: str | date) -> str:
        if isinstance(value, date):
            return value.isoformat()
        text = str(value).strip()
        if len(text) == 8 and text.isdigit():
            return f"{text[0:4]}-{text[4:6]}-{text[6:8]}"
        return text

    def as_yyyymmdd(self, value: str | date) -> str:
        if isinstance(value, date):
            return value.strftime("%Y%m%d")
        text = str(value).strip().replace("-", "")
        return text

    def is_trading_day(self, value: str | date) -> bool:
        dt = value if isinstance(value, date) else date.fromisoformat(self.as_iso(value))
        return dt.weekday() < 5

    def shift_days(self, value: str | date, days: int) -> date:
        dt = value if isinstance(value, date) else date.fromisoformat(self.as_iso(value))
        return dt + timedelta(days=days)


default_calendar: MarketCalendar = MarketCalendar()
