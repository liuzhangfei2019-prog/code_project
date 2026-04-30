"""量化模块共享的核心数据模型。"""

from dataclasses import dataclass
from datetime import date


@dataclass(slots=True)
class Bar:
    """单日 OHLCV 行情及可交易性标记。"""

    dt: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    is_st: bool
    suspended: bool
    limit_up: bool
    limit_down: bool
    turnover: float = 0.0
