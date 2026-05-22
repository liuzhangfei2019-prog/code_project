"""T8：CsvBarStore 接口层。

收敛 Bar CSV 读写规则到一个对象：
- CSV header / legacy schema 兼容（T2 单位修复在此体现）。
- 读 → `quant_mvp.data.load_daily_bars`。
- 写 → 由 tushare_data 落盘路径完成。

这一版只暴露读写两个稳定入口与 schema 常量，便于测试/UniverseProvider 注入。
具体落盘逻辑仍由 tushare_data 控制；后续可在不影响调用方的前提下迁过来。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .data import load_daily_bars
from .models import Bar


# CSV 列名 / 单位约定见 quant_mvp.tushare_data._CSV_HEADERS。
NEW_VOLUME_COL = "volume_shares"
NEW_AMOUNT_COL = "amount_yuan"
LEGACY_VOLUME_COL = "volume"     # 单位：手
LEGACY_AMOUNT_COL = "turnover"   # 单位：千元
VOLUME_UNIT_SCALE = 100.0        # 手 -> 股
AMOUNT_UNIT_SCALE = 1000.0       # 千元 -> 元


class BarStoreProtocol(Protocol):
    """Bar 存储最小接口（读优先；写入仍走 tushare_data）。"""

    def load(self, data_dir: str | Path) -> dict[str, list[Bar]]: ...


@dataclass(slots=True)
class CsvBarStore:
    """从 CSV 目录读取 Bar 的薄封装。"""

    data_dir: Path

    @classmethod
    def at(cls, data_dir: str | Path) -> "CsvBarStore":
        return cls(data_dir=Path(data_dir))

    def load(self) -> dict[str, list[Bar]]:
        """读取目录下全部 ts_code.csv，输出 symbol → bars。

        旧 schema 自动按 ×100 / ×1000 换算到股/元（T2）。
        """

        return load_daily_bars(self.data_dir)
