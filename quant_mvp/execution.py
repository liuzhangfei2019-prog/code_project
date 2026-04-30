"""纸上交易执行引擎。

将策略信号转化为下单指令，通过 BrokerAdapter 执行，
并记录完整的执行日志与异常告警。

核心流程：
1. 读取目标持仓（来自策略信号）
2. 计算与当前持仓的差异
3. 生成委托订单（先卖后买）
4. 提交并记录结果
5. 异常重试与告警
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from .broker import BrokerAdapter, MarketSnapshot, PaperBroker, PaperBrokerConfig
from .order_state import Order, OrderSide, OrderStatus

logger = logging.getLogger(__name__)


@dataclass
class TradeAction:
    """单笔交易动作。"""

    symbol: str
    side: str  # "BUY" or "SELL"
    quantity: int
    price: float
    reason: str = ""


@dataclass
class ExecutionResult:
    """单日执行结果。"""

    trade_date: date = field(default_factory=date.today)
    submitted: int = 0
    filled: int = 0
    partial: int = 0
    rejected: int = 0
    cancelled: int = 0
    total_buy_amount: float = 0.0
    total_sell_amount: float = 0.0
    total_fee: float = 0.0
    orders: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cash_after: float = 0.0
    portfolio_value_after: float = 0.0

    def to_dict(self) -> dict:
        return {
            "trade_date": self.trade_date.isoformat(),
            "submitted": self.submitted,
            "filled": self.filled,
            "partial": self.partial,
            "rejected": self.rejected,
            "cancelled": self.cancelled,
            "total_buy_amount": round(self.total_buy_amount, 2),
            "total_sell_amount": round(self.total_sell_amount, 2),
            "total_fee": round(self.total_fee, 2),
            "cash_after": round(self.cash_after, 2),
            "portfolio_value_after": round(self.portfolio_value_after, 2),
            "orders": self.orders,
            "errors": self.errors,
        }


@dataclass
class ExecutionLog:
    """执行日志条目。"""

    timestamp: str = ""
    level: str = "INFO"
    message: str = ""


class PaperTradingEngine:
    """纸上交易执行引擎。

    职责：
    - 将目标持仓转换为买卖指令
    - 通过 broker 执行
    - 记录执行结果
    - 异常重试
    - 人工中止开关
    """

    def __init__(
        self,
        broker: BrokerAdapter,
        lot_size: int = 100,
        max_retries: int = 2,
        order_timeout_seconds: float = 30.0,
    ) -> None:
        self.broker = broker
        self.lot_size = lot_size
        self.max_retries = max_retries
        self.order_timeout_seconds = order_timeout_seconds
        self._halted = False
        self._logs: list[ExecutionLog] = []

    def halt(self) -> None:
        """人工中止开关：停止所有后续交易。"""
        self._halted = True
        self._log("WARN", "执行引擎已被人工中止")

    def resume(self) -> None:
        """恢复执行。"""
        self._halted = False
        self._log("INFO", "执行引擎已恢复")

    @property
    def is_halted(self) -> bool:
        return self._halted

    def compute_target_orders(
        self,
        target_holdings: dict[str, int],
        market: dict[str, MarketSnapshot],
    ) -> list[TradeAction]:
        """根据目标持仓与当前持仓差异计算交易动作。

        策略：先卖后买，确保资金充足。
        """
        current = self.broker.get_positions()
        actions: list[TradeAction] = []

        # 1. 需要卖出的（持有但不在目标，或需减仓）
        all_symbols = set(current) | set(target_holdings)
        for symbol in sorted(all_symbols):
            cur_qty = current.get(symbol, 0)
            tgt_qty = target_holdings.get(symbol, 0)
            diff = tgt_qty - cur_qty

            if diff < 0:
                # 卖出
                sell_qty = abs(diff)
                sell_qty = (sell_qty // self.lot_size) * self.lot_size
                if sell_qty > 0:
                    snap = market.get(symbol)
                    price = snap.current_price if snap else 0.0
                    actions.append(TradeAction(
                        symbol=symbol,
                        side="SELL",
                        quantity=sell_qty,
                        price=price,
                        reason="减仓至目标" if tgt_qty > 0 else "清仓",
                    ))
            elif diff > 0:
                # 买入
                buy_qty = (diff // self.lot_size) * self.lot_size
                if buy_qty > 0:
                    snap = market.get(symbol)
                    price = snap.current_price if snap else 0.0
                    actions.append(TradeAction(
                        symbol=symbol,
                        side="BUY",
                        quantity=buy_qty,
                        price=price,
                        reason="加仓至目标" if cur_qty > 0 else "建仓",
                    ))

        # 排序：卖出在前，买入在后
        actions.sort(key=lambda a: (0 if a.side == "SELL" else 1, a.symbol))
        return actions

    def execute_actions(self, actions: list[TradeAction], trade_date: date | None = None) -> ExecutionResult:
        """执行一批交易动作，返回执行结果。"""
        result = ExecutionResult(trade_date=trade_date or date.today())

        if self._halted:
            result.errors.append("执行引擎已中止，跳过所有交易")
            self._log("WARN", "执行引擎已中止，跳过所有交易")
            return result

        for action in actions:
            if self._halted:
                result.errors.append(f"引擎中止，跳过 {action.symbol}")
                break

            order = Order(
                symbol=action.symbol,
                side=OrderSide.BUY if action.side == "BUY" else OrderSide.SELL,
                quantity=action.quantity,
                price=action.price,
            )

            # 重试逻辑（含超时）
            submitted = False
            t_start = time.monotonic()
            for attempt in range(1 + self.max_retries):
                elapsed = time.monotonic() - t_start
                if elapsed > self.order_timeout_seconds:
                    msg = f"{action.symbol} 超时 ({elapsed:.1f}s > {self.order_timeout_seconds}s)"
                    self._log("ERROR", msg)
                    result.errors.append(msg)
                    break
                try:
                    self.broker.submit_order(order)
                    submitted = True
                    break
                except Exception as exc:
                    self._log("ERROR", f"订单提交异常 ({action.symbol}): {exc}")
                    if attempt < self.max_retries:
                        self._log("INFO", f"重试第 {attempt + 1} 次...")
                        # 创建新订单重试
                        order = Order(
                            symbol=action.symbol,
                            side=OrderSide.BUY if action.side == "BUY" else OrderSide.SELL,
                            quantity=action.quantity,
                            price=action.price,
                        )
                    else:
                        result.errors.append(f"{action.symbol} 提交失败: {exc}")

            if not submitted:
                continue

            result.submitted += 1

            # 统计结果
            if order.status == OrderStatus.FILLED:
                result.filled += 1
                self._record_fill_amounts(result, order)
            elif order.status == OrderStatus.PARTIAL_FILLED:
                result.partial += 1
                self._record_fill_amounts(result, order)
            elif order.status == OrderStatus.REJECTED:
                result.rejected += 1
                self._log("WARN", f"订单被拒: {action.symbol} - {order.reject_reason}")
                result.errors.append(f"{action.symbol} 被拒: {order.reject_reason}")
            elif order.status == OrderStatus.CANCELLED:
                result.cancelled += 1

            result.orders.append(order.to_dict())

        result.cash_after = self.broker.get_cash()
        if isinstance(self.broker, PaperBroker):
            result.portfolio_value_after = self.broker.portfolio_value()

        return result

    def execute_rebalance(
        self,
        target_holdings: dict[str, int],
        market: dict[str, MarketSnapshot],
        trade_date: date | None = None,
    ) -> ExecutionResult:
        """一键调仓：计算差异 + 执行。"""
        actions = self.compute_target_orders(target_holdings, market)
        self._log("INFO", f"调仓计划: {len(actions)} 笔交易")
        return self.execute_actions(actions, trade_date=trade_date)

    def get_logs(self) -> list[dict]:
        """获取执行日志。"""
        return [{"timestamp": l.timestamp, "level": l.level, "message": l.message} for l in self._logs]

    def _log(self, level: str, message: str) -> None:
        self._logs.append(ExecutionLog(
            timestamp=datetime.now().isoformat(),
            level=level,
            message=message,
        ))
        if level == "ERROR":
            logger.error(message)
        elif level == "WARN":
            logger.warning(message)
        else:
            logger.info(message)

    @staticmethod
    def _record_fill_amounts(result: ExecutionResult, order: Order) -> None:
        amount = order.avg_fill_price * order.filled_quantity
        if order.side == OrderSide.BUY:
            result.total_buy_amount += amount
        else:
            result.total_sell_amount += amount
        result.total_fee += order.total_fee

    def save_result(self, result: ExecutionResult, output_dir: str | Path) -> Path:
        """保存执行结果到 JSON 文件。"""
        output_dir = Path(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        filename = f"paper_trade_{result.trade_date.isoformat()}.json"
        path = output_dir / filename
        payload = {
            "execution": result.to_dict(),
            "logs": self.get_logs(),
        }
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        # 同时写 latest
        latest_path = output_dir / "paper_trade_latest.json"
        latest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        return path
