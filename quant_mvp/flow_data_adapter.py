"""T8：FlowDataAdapter 接口层。

收敛"基本面 / 资金流 / 公告 / 筹码"等扩展数据源的取数行为，
将它们与日线 Bar 拉取（CsvBarStore）分开。

当前 tushare_data.py 中的 build_multifactor_scores 等函数同时涵盖
基本面 + 公告 + 资金流 + 筹码 + 估值，体量大且不易测试。本模块先暴露
一个稳定入口，供新增的拆分工作与单元测试使用；底层实现继续在 tushare_data。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class FlowDataAdapterProtocol(Protocol):
    """资金流 / 公告 / 基本面取数最小接口。"""

    def fetch_multifactor_scores(
        self,
        *,
        symbols: list[str],
        asof_date: str,
        cache_dir: str | Path | None = None,
    ) -> dict[str, dict[str, float]]: ...


@dataclass(slots=True)
class TushareFlowDataAdapter:
    """委托 tushare_data.build_multifactor_scores 的轻量适配器。"""

    token: str

    def fetch_multifactor_scores(
        self,
        *,
        symbols: list[str],
        asof_date: str,
        cache_dir: str | Path | None = None,
    ) -> dict[str, dict[str, float]]:
        from .tushare_data import build_multifactor_scores  # 避免循环导入

        return build_multifactor_scores(
            token=self.token,
            symbols=symbols,
            bars_by_symbol={},
            asof_date=asof_date,
            cache_dir=str(cache_dir) if cache_dir is not None else None,
        )
