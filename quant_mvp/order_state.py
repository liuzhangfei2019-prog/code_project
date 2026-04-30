"""订单状态机模块。

定义 A 股订单的完整生命周期：
NEW → SUBMITTED → PARTIAL_FILLED → FILLED
                                  → CANCELLED
                                  → REJECTED

状态转换规则严格受限，不允许非法跳转。
"""

from __future__ import annotations

import enum
import uuid
from dataclasses import dataclass, field
from datetime import datetime


class OrderSide(enum.Enum):
    """订单方向。"""

    BUY = "BUY"
    SELL = "SELL"


class OrderStatus(enum.Enum):
    """订单状态。"""

    NEW = "NEW"
    SUBMITTED = "SUBMITTED"
    PARTIAL_FILLED = "PARTIAL_FILLED"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"


# 合法状态转换表
_VALID_TRANSITIONS: dict[OrderStatus, set[OrderStatus]] = {
    OrderStatus.NEW: {OrderStatus.SUBMITTED, OrderStatus.REJECTED},
    OrderStatus.SUBMITTED: {
        OrderStatus.PARTIAL_FILLED,
        OrderStatus.FILLED,
        OrderStatus.CANCELLED,
        OrderStatus.REJECTED,
    },
    OrderStatus.PARTIAL_FILLED: {
        OrderStatus.PARTIAL_FILLED,  # 多次部分成交
        OrderStatus.FILLED,
        OrderStatus.CANCELLED,
    },
    OrderStatus.FILLED: set(),
    OrderStatus.CANCELLED: set(),
    OrderStatus.REJECTED: set(),
}


class InvalidTransitionError(Exception):
    """非法状态转换异常。"""


@dataclass
class Fill:
    """单笔成交回报。"""

    fill_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    price: float = 0.0
    quantity: int = 0
    fee: float = 0.0
    timestamp: datetime = field(default_factory=datetime.now)


@dataclass
class Order:
    """订单对象，封装完整生命周期。"""

    order_id: str = field(default_factory=lambda: uuid.uuid4().hex[:16])
    symbol: str = ""
    side: OrderSide = OrderSide.BUY
    quantity: int = 0
    price: float = 0.0  # 限价，0 表示市价
    status: OrderStatus = OrderStatus.NEW

    filled_quantity: int = 0
    avg_fill_price: float = 0.0
    total_fee: float = 0.0
    fills: list[Fill] = field(default_factory=list)

    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)
    reject_reason: str = ""
    cancel_reason: str = ""

    def transition(self, new_status: OrderStatus) -> None:
        """执行状态转换，非法转换抛出 InvalidTransitionError。"""
        valid = _VALID_TRANSITIONS.get(self.status, set())
        if new_status not in valid:
            raise InvalidTransitionError(
                f"订单 {self.order_id}: 不允许从 {self.status.value} 转换到 {new_status.value}"
            )
        self.status = new_status
        self.updated_at = datetime.now()

    def apply_fill(self, fill: Fill) -> None:
        """应用成交回报，自动更新状态和累计量。"""
        if self.status not in (OrderStatus.SUBMITTED, OrderStatus.PARTIAL_FILLED):
            raise InvalidTransitionError(
                f"订单 {self.order_id}: 状态 {self.status.value} 不允许接收成交"
            )
        if fill.quantity <= 0:
            raise ValueError("成交数量必须为正")
        new_filled = self.filled_quantity + fill.quantity
        if new_filled > self.quantity:
            raise ValueError(
                f"累计成交 {new_filled} 超过委托数量 {self.quantity}"
            )

        # 更新加权均价
        total_cost = self.avg_fill_price * self.filled_quantity + fill.price * fill.quantity
        self.filled_quantity = new_filled
        self.avg_fill_price = total_cost / new_filled
        self.total_fee += fill.fee
        self.fills.append(fill)

        if self.filled_quantity >= self.quantity:
            self.transition(OrderStatus.FILLED)
        else:
            self.transition(OrderStatus.PARTIAL_FILLED)

    def submit(self) -> None:
        """提交订单。"""
        self.transition(OrderStatus.SUBMITTED)

    def reject(self, reason: str = "") -> None:
        """拒绝订单。"""
        self.reject_reason = reason
        self.transition(OrderStatus.REJECTED)

    def cancel(self, reason: str = "") -> None:
        """撤销订单。"""
        self.cancel_reason = reason
        self.transition(OrderStatus.CANCELLED)

    @property
    def unfilled_quantity(self) -> int:
        """未成交数量。"""
        return self.quantity - self.filled_quantity

    @property
    def is_terminal(self) -> bool:
        """是否处于终态。"""
        return self.status in (OrderStatus.FILLED, OrderStatus.CANCELLED, OrderStatus.REJECTED)

    def to_dict(self) -> dict:
        """序列化为字典。"""
        return {
            "order_id": self.order_id,
            "symbol": self.symbol,
            "side": self.side.value,
            "quantity": self.quantity,
            "price": self.price,
            "status": self.status.value,
            "filled_quantity": self.filled_quantity,
            "avg_fill_price": round(self.avg_fill_price, 4),
            "total_fee": round(self.total_fee, 4),
            "fills_count": len(self.fills),
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "reject_reason": self.reject_reason,
            "cancel_reason": self.cancel_reason,
        }
