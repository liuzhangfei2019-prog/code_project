"""量化模块共享的核心数据模型。"""

from dataclasses import dataclass
from datetime import date


@dataclass(slots=True)
class Bar:
    """单日 OHLCV 行情及可交易性标记。

    T2（单位口径修复）：
    - volume_shares: 成交量，单位为「股」。来源于 Tushare `vol`（手）× 100。
    - amount_yuan:   成交额，单位为「元」。来源于 Tushare `amount`（千元）× 1000。

    历史代码使用过 `volume`（手）/ `turnover`（千元）的字段名，且回测里把它们直接当
    yuan 用，存在 10^5 量级的口径偏差。为彻底消除该偏差，这里把字段名一并改成显式带
    单位的形式，CSV / 数据加载链路同步迁移；旧字段不再保留属性别名，避免单位含义二义。
    """

    dt: date
    open: float
    high: float
    low: float
    close: float
    volume_shares: float
    is_st: bool
    suspended: bool
    limit_up: bool
    limit_down: bool
    amount_yuan: float = 0.0
