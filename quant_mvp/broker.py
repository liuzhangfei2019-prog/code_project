"""券商适配层抽象。

定义统一的 BrokerAdapter 接口，及开箱即用的 PaperBroker 模拟实现。

PaperBroker 行为：
- 买单：按限价成交（若无限价则按当前价成交），扣除手续费
- 卖单：按限价成交（若无限价则按当前价成交），扣除手续费+印花税
- 支持 A 股涨跌停规则：涨停不可买入，跌停不可卖出
- 支持 A 股 T+1 规则：当日买入的股票不可当日卖出
- 风控 STOP 状态阻断买入委托
"""

from __future__ import annotations

import abc
import logging
import math
import random
from dataclasses import dataclass, field
from datetime import date, datetime

from .order_state import Fill, InvalidTransitionError, Order, OrderSide, OrderStatus

logger = logging.getLogger(__name__)


# T9: PaperBroker 默认 RNG 直接来自顶层 `random`，导致回放/重测不可复现。
# 这里给 PaperBroker 显式注入一个 random.Random 实例；调用方可传入带 seed 的
# Random 以获得可复现的拒单序列，默认仍委托给全局 random（行为不变）。


class BrokerAdapter(abc.ABC):
    """券商适配层抽象基类。"""

    @abc.abstractmethod
    def submit_order(self, order: Order) -> Order:
        """提交订单。"""

    @abc.abstractmethod
    def cancel_order(self, order_id: str) -> Order | None:
        """撤销订单，返回更新后的订单。"""

    @abc.abstractmethod
    def query_order(self, order_id: str) -> Order | None:
        """查询订单状态。"""

    @abc.abstractmethod
    def get_open_orders(self) -> list[Order]:
        """获取所有未完结订单。"""

    @abc.abstractmethod
    def get_positions(self) -> dict[str, int]:
        """获取当前持仓 {symbol: shares}。"""

    @abc.abstractmethod
    def get_cash(self) -> float:
        """获取可用现金。"""


@dataclass
class MarketSnapshot:
    """单标的市场快照，供 PaperBroker 撮合使用。"""

    symbol: str = ""
    current_price: float = 0.0
    limit_up: bool = False
    limit_down: bool = False
    suspended: bool = False
    is_st: bool = False
    volume: float = 0.0


@dataclass
class PaperBrokerConfig:
    """模拟券商配置。"""

    initial_cash: float = 1_000_000.0
    fee_rate: float = 0.0003
    stamp_duty_rate: float = 0.0005  # 仅卖出侧
    slippage_rate: float = 0.0005
    lot_size: int = 100
    fill_ratio: float = 1.0  # 模拟成交比例（0~1），< 1 模拟部分成交
    reject_probability: float = 0.0  # 模拟拒单概率
    risk_state: str = "NORMAL"  # 当前风险状态


class PaperBroker(BrokerAdapter):
    """纸上交易模拟券商。

    特点：
    - 即时撮合（不模拟异步队列）
    - 支持涨跌停/停牌拒单
    - 支持 STOP 状态阻断买入
    - 支持模拟部分成交和随机拒单
    """

    def __init__(
        self,
        config: PaperBrokerConfig | None = None,
        *,
        rng: random.Random | None = None,
    ) -> None:
        self.config = config or PaperBrokerConfig()
        self._cash = self.config.initial_cash
        self._positions: dict[str, int] = {}
        self._orders: dict[str, Order] = {}
        self._market: dict[str, MarketSnapshot] = {}
        self._buy_dates: dict[str, date] = {}  # 记录最近买入日期（T+1）
        self._current_date: date = date.today()
        # T9：默认沿用全局 random（向后兼容）；传入 random.Random(seed) 即可获得可复现行为。
        self._rng: random.Random = rng if rng is not None else random.Random()

    def set_date(self, d: date) -> None:
        """设置当前交易日（影响 T+1 判断）。"""
        self._current_date = d

    def update_market(self, snapshots: list[MarketSnapshot]) -> None:
        """更新市场行情快照。"""
        for snap in snapshots:
            self._market[snap.symbol] = snap

    def set_risk_state(self, state: str) -> None:
        """更新风险状态。"""
        self.config.risk_state = state

    def submit_order(self, order: Order) -> Order:
        """提交并立即撮合订单。"""
        self._orders[order.order_id] = order

        # 风控拦截：STOP 状态禁止买入
        if order.side == OrderSide.BUY and self.config.risk_state == "STOP":
            order.reject("风控状态 STOP，禁止新增买入委托")
            logger.warning("订单 %s 被风控拦截: STOP 状态禁止买入", order.order_id)
            return order

        snap = self._market.get(order.symbol)

        # 停牌拒单
        if snap and snap.suspended:
            order.reject("标的停牌")
            return order

        # 涨停不可买入
        if order.side == OrderSide.BUY and snap and snap.limit_up:
            order.reject("涨停板，无法买入")
            return order

        # 跌停不可卖出
        if order.side == OrderSide.SELL and snap and snap.limit_down:
            order.reject("跌停板，无法卖出")
            return order

        # T+1 检查（卖出）
        if order.side == OrderSide.SELL:
            buy_date = self._buy_dates.get(order.symbol)
            if buy_date and buy_date >= self._current_date:
                order.reject("T+1 限制，当日买入不可当日卖出")
                return order
            # 持仓不足
            held = self._positions.get(order.symbol, 0)
            if held < order.quantity:
                order.reject(f"持仓不足: 持有 {held}，委托卖出 {order.quantity}")
                return order

        # 随机拒单模拟（T9：使用实例 RNG 保证可复现）
        if self.config.reject_probability > 0 and self._rng.random() < self.config.reject_probability:
            order.reject("模拟随机拒单")
            return order

        # 资金检查（买入）
        exec_price = order.price if order.price > 0 else (snap.current_price if snap else 0.0)
        if exec_price <= 0:
            order.reject("无有效价格")
            return order

        if order.side == OrderSide.BUY:
            cost = exec_price * order.quantity * (1 + self.config.fee_rate + self.config.slippage_rate)
            if cost > self._cash:
                order.reject(f"资金不足: 需要 {cost:.2f}，可用 {self._cash:.2f}")
                return order

        # 提交
        order.submit()

        # 撮合
        self._match_order(order, exec_price)
        return order

    def _match_order(self, order: Order, exec_price: float) -> None:
        """内部撮合逻辑。"""
        # 计算实际成交量
        fill_qty = int(order.quantity * self.config.fill_ratio)
        # 向下取整到 lot_size
        fill_qty = (fill_qty // self.config.lot_size) * self.config.lot_size
        if fill_qty <= 0:
            return

        # 应用滑点
        if order.side == OrderSide.BUY:
            fill_price = exec_price * (1 + self.config.slippage_rate)
        else:
            fill_price = exec_price * (1 - self.config.slippage_rate)
        fill_price = round(fill_price, 4)

        # 计算手续费
        fee = fill_price * fill_qty * self.config.fee_rate
        if order.side == OrderSide.SELL:
            fee += fill_price * fill_qty * self.config.stamp_duty_rate
        fee = round(fee, 4)

        fill = Fill(price=fill_price, quantity=fill_qty, fee=fee)
        order.apply_fill(fill)

        # 更新持仓和现金
        if order.side == OrderSide.BUY:
            self._cash -= fill_price * fill_qty + fee
            self._positions[order.symbol] = self._positions.get(order.symbol, 0) + fill_qty
            self._buy_dates[order.symbol] = self._current_date
        else:
            self._cash += fill_price * fill_qty - fee
            self._positions[order.symbol] = self._positions.get(order.symbol, 0) - fill_qty
            if self._positions[order.symbol] <= 0:
                del self._positions[order.symbol]

    def cancel_order(self, order_id: str) -> Order | None:
        """撤销订单。"""
        order = self._orders.get(order_id)
        if order is None:
            return None
        if order.is_terminal:
            return order
        try:
            order.cancel("用户撤单")
        except InvalidTransitionError:
            pass
        return order

    def query_order(self, order_id: str) -> Order | None:
        """查询订单。"""
        return self._orders.get(order_id)

    def get_open_orders(self) -> list[Order]:
        """获取未完结订单。"""
        return [o for o in self._orders.values() if not o.is_terminal]

    def get_positions(self) -> dict[str, int]:
        """获取当前持仓副本。"""
        return dict(self._positions)

    def get_cash(self) -> float:
        """获取可用现金。"""
        return self._cash

    def get_all_orders(self) -> list[Order]:
        """获取所有历史订单。"""
        return list(self._orders.values())

    def portfolio_value(self) -> float:
        """计算组合总市值（现金 + 持仓市值）。"""
        total = self._cash
        for symbol, shares in self._positions.items():
            snap = self._market.get(symbol)
            if snap:
                total += snap.current_price * shares
        return total
