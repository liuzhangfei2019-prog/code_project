"""T8：UniverseProvider 接口层。

把"如何选可投股票池"抽象出来，方便：
- 当下：复用 tushare_data.select_universe_symbols_dynamic（动态月度并集）。
- 未来：实现真正的 point-in-time UniverseProvider（T1 方案 B 的 TODO 落地），
  按调仓日 as_of 过滤可交易股票，彻底消除幸存者偏差。

接口稳定，调用方（pipeline / advice / guard）只依赖 Protocol。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Protocol


class UniverseProvider(Protocol):
    """Universe 选取最小接口。"""

    def select(self, *, as_of: date | str | None = None) -> list[str]: ...


@dataclass(slots=True)
class DynamicWindowUniverseProvider:
    """动态月度并集股票池（T1 方案 A 默认）。

    委托 tushare_data.select_universe_symbols_dynamic 完成实际选股；
    这里只把入口稳定下来，避免脚本到处直接引用底层函数。
    """

    token: str
    start_date: str
    end_date: str
    snapshot_size: int = 70
    max_symbols: int = 110

    def select(self, *, as_of: date | str | None = None) -> list[str]:
        # 当前实现忽略 as_of：动态月度并集是窗口级而非 PIT；保留参数为 PIT 升级铺路。
        from .tushare_data import select_universe_symbols_dynamic  # 避免循环导入

        return select_universe_symbols_dynamic(
            token=self.token,
            start_date=self.start_date,
            end_date=self.end_date,
            snapshot_size=self.snapshot_size,
            max_symbols=self.max_symbols,
        )


@dataclass(slots=True)
class FixedListUniverseProvider:
    """固定股票池：常用于 --symbols-file 或测试场景。"""

    symbols: list[str]

    def select(self, *, as_of: date | str | None = None) -> list[str]:
        return list(self.symbols)
