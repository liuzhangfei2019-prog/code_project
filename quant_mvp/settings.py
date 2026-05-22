"""T9：集中化的运行时配置（Settings）。

把目前散落在多个脚本 argparse 里的 40+ 参数收敛到几个 dataclass：

- :class:`DataSettings`：数据目录、缓存目录、价格调整方式等。
- :class:`UniverseSettings`：股票池窗口与上限（T1 默认 lookback_months=0）。
- :class:`RiskSettings`：日常守护阈值（夏普 / 回撤 / 仓位）。
- :class:`StateStoreSettings`：SQLite 状态层（T7 STATE_STORE_STRICT）。
- :class:`Settings`：聚合上述四类，提供 from_env / merge / to_argparse_defaults 的辅助。

本次只引入 Settings 容器，**不强制脚本切换**，避免一次性把 4 个 main() 全改完。
新脚本可直接 `Settings.from_env()` 起步；旧脚本继续走 argparse，渐进迁移。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _parse_int(value: str | None, default: int) -> int:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except ValueError:
        return default


def _parse_float(value: str | None, default: float) -> float:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _parse_bool(value: str | None, default: bool) -> bool:
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


@dataclass(slots=True)
class DataSettings:
    """数据缓存与价格调整方式。"""

    data_dir: Path = Path("data/quant_mvp/tushare_daily")
    report_dir: Path = Path("reports/quant_mvp")
    price_adjustment: str = "qfq"
    cache_dir: Path | None = None

    @classmethod
    def from_env(cls) -> "DataSettings":
        return cls(
            data_dir=Path(os.environ.get("QUANT_DATA_DIR", "data/quant_mvp/tushare_daily")),
            report_dir=Path(os.environ.get("QUANT_REPORT_DIR", "reports/quant_mvp")),
            price_adjustment=os.environ.get("QUANT_PRICE_ADJUSTMENT", "qfq"),
            cache_dir=(
                Path(os.environ["QUANT_CACHE_DIR"]) if os.environ.get("QUANT_CACHE_DIR") else None
            ),
        )


@dataclass(slots=True)
class UniverseSettings:
    """股票池构建参数（T1 默认 lookback_months=0）。"""

    lookback_months: int = 0
    snapshot_size: int = 70
    max_symbols: int = 110
    min_list_days: int = 360
    min_price: float = 4.5
    min_amount_yuan: float = 1.3e8  # T2: 显式为元口径
    min_turnover_ratio: float = 0.9

    @classmethod
    def from_env(cls) -> "UniverseSettings":
        return cls(
            lookback_months=_parse_int(os.environ.get("QUANT_UNIVERSE_LOOKBACK_MONTHS"), 0),
            snapshot_size=_parse_int(os.environ.get("QUANT_UNIVERSE_SNAPSHOT_SIZE"), 70),
            max_symbols=_parse_int(os.environ.get("QUANT_UNIVERSE_MAX_SYMBOLS"), 110),
            min_list_days=_parse_int(os.environ.get("QUANT_UNIVERSE_MIN_LIST_DAYS"), 360),
            min_price=_parse_float(os.environ.get("QUANT_UNIVERSE_MIN_PRICE"), 4.5),
            min_amount_yuan=_parse_float(os.environ.get("QUANT_UNIVERSE_MIN_AMOUNT_YUAN"), 1.3e8),
            min_turnover_ratio=_parse_float(os.environ.get("QUANT_UNIVERSE_MIN_TURNOVER"), 0.9),
        )


@dataclass(slots=True)
class RiskSettings:
    """风险状态机阈值（T4 引入了 runtime_status/factor_health/position_underutilized）。"""

    warn_sharpe: float = 0.20
    stop_sharpe: float = 0.00
    warn_drawdown: float = -0.10
    stop_drawdown: float = -0.15
    risk_window_days: int = 20
    risk_medium_window_days: int = 60

    @classmethod
    def from_env(cls) -> "RiskSettings":
        return cls(
            warn_sharpe=_parse_float(os.environ.get("QUANT_WARN_SHARPE"), 0.20),
            stop_sharpe=_parse_float(os.environ.get("QUANT_STOP_SHARPE"), 0.00),
            warn_drawdown=_parse_float(os.environ.get("QUANT_WARN_DRAWDOWN"), -0.10),
            stop_drawdown=_parse_float(os.environ.get("QUANT_STOP_DRAWDOWN"), -0.15),
            risk_window_days=_parse_int(os.environ.get("QUANT_RISK_WINDOW_DAYS"), 20),
            risk_medium_window_days=_parse_int(os.environ.get("QUANT_RISK_MEDIUM_WINDOW_DAYS"), 60),
        )


@dataclass(slots=True)
class StateStoreSettings:
    """SQLite 状态层（T7 STATE_STORE_STRICT）。"""

    strict: bool = False

    @classmethod
    def from_env(cls) -> "StateStoreSettings":
        return cls(strict=_parse_bool(os.environ.get("STATE_STORE_STRICT"), False))


@dataclass(slots=True)
class Settings:
    """统一的运行时配置入口。"""

    data: DataSettings = field(default_factory=DataSettings)
    universe: UniverseSettings = field(default_factory=UniverseSettings)
    risk: RiskSettings = field(default_factory=RiskSettings)
    state_store: StateStoreSettings = field(default_factory=StateStoreSettings)

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            data=DataSettings.from_env(),
            universe=UniverseSettings.from_env(),
            risk=RiskSettings.from_env(),
            state_store=StateStoreSettings.from_env(),
        )

    def to_argparse_defaults(self) -> dict[str, object]:
        """渐进迁移辅助：argparse.set_defaults(**settings.to_argparse_defaults())。"""

        return {
            "data_dir": str(self.data.data_dir),
            "report_dir": str(self.data.report_dir),
            "price_adjustment": self.data.price_adjustment,
            "universe_lookback_months": self.universe.lookback_months,
            "universe_size": self.universe.snapshot_size,
            "dynamic_max_symbols": self.universe.max_symbols,
            "min_list_days": self.universe.min_list_days,
            "min_price": self.universe.min_price,
            "min_amount": self.universe.min_amount_yuan,
            "min_turnover": self.universe.min_turnover_ratio,
            "warn_sharpe": self.risk.warn_sharpe,
            "stop_sharpe": self.risk.stop_sharpe,
            "warn_drawdown": self.risk.warn_drawdown,
            "stop_drawdown": self.risk.stop_drawdown,
            "risk_window_days": self.risk.risk_window_days,
            "risk_medium_window_days": self.risk.risk_medium_window_days,
        }


__all__ = [
    "DataSettings",
    "UniverseSettings",
    "RiskSettings",
    "StateStoreSettings",
    "Settings",
]
