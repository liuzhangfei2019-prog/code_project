"""账户级硬风控：独立于策略信号的停机守护。"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path


@dataclass(slots=True)
class AccountRiskConfig:
    """账户硬风控阈值。"""

    daily_loss_limit_pct: float = -0.03
    max_drawdown_limit_pct: float = -0.15
    max_consecutive_loss_days: int = 3
    auto_resume: bool = False


@dataclass(slots=True)
class AccountRiskState:
    """账户硬风控状态。"""

    halted: bool = False
    halt_reason: str = ""
    halt_since: str = ""
    last_date: str = ""
    peak_equity: float = 0.0
    last_equity: float = 0.0
    consecutive_loss_days: int = 0
    last_daily_return: float = 0.0
    last_drawdown: float = 0.0
    updated_at: str = ""


def load_account_risk_state(path: str | Path) -> AccountRiskState:
    """读取账户硬风控状态。"""

    p = Path(path)
    if not p.exists():
        return AccountRiskState()
    try:
        payload = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return AccountRiskState()
    if not isinstance(payload, dict):
        return AccountRiskState()
    state = AccountRiskState()
    for k in asdict(state).keys():
        if k in payload:
            setattr(state, k, payload[k])
    return state


def save_account_risk_state(path: str | Path, state: AccountRiskState, config: AccountRiskConfig) -> Path:
    """保存账户硬风控状态。"""

    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "config": asdict(config),
        "state": asdict(state),
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return p


def evaluate_account_risk(
    *,
    cfg: AccountRiskConfig,
    state: AccountRiskState,
    trade_date: str,
    equity_before: float,
    equity_after: float,
) -> AccountRiskState:
    """根据当日权益变化评估账户级硬风控。"""

    now = datetime.now().isoformat(timespec="seconds")
    s = AccountRiskState(**asdict(state))
    s.last_date = trade_date
    s.updated_at = now

    if equity_before > 0:
        daily_ret = equity_after / equity_before - 1.0
    else:
        daily_ret = 0.0
    s.last_daily_return = float(daily_ret)

    if s.peak_equity <= 0:
        s.peak_equity = float(max(equity_after, equity_before, 0.0))
    s.peak_equity = float(max(s.peak_equity, equity_after))

    if s.peak_equity > 0:
        drawdown = equity_after / s.peak_equity - 1.0
    else:
        drawdown = 0.0
    s.last_drawdown = float(drawdown)
    s.last_equity = float(equity_after)

    if daily_ret < 0:
        s.consecutive_loss_days += 1
    else:
        s.consecutive_loss_days = 0

    triggered: list[str] = []
    if daily_ret <= cfg.daily_loss_limit_pct:
        triggered.append(
            f"单日亏损 {daily_ret:.2%} <= 阈值 {cfg.daily_loss_limit_pct:.2%}"
        )
    if drawdown <= cfg.max_drawdown_limit_pct:
        triggered.append(
            f"账户回撤 {drawdown:.2%} <= 阈值 {cfg.max_drawdown_limit_pct:.2%}"
        )
    if s.consecutive_loss_days >= max(1, int(cfg.max_consecutive_loss_days)):
        triggered.append(
            f"连续亏损 {s.consecutive_loss_days} 天 >= 阈值 {int(cfg.max_consecutive_loss_days)} 天"
        )

    if triggered:
        s.halted = True
        s.halt_reason = "；".join(triggered)
        if not s.halt_since:
            s.halt_since = trade_date
        return s

    if cfg.auto_resume:
        s.halted = False
        s.halt_reason = ""
        s.halt_since = ""
    return s

