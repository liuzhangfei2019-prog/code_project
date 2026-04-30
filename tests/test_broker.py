"""券商适配层与纸上交易测试。"""

from datetime import date

import pytest

from quant_mvp.broker import MarketSnapshot, PaperBroker, PaperBrokerConfig
from quant_mvp.order_state import Order, OrderSide, OrderStatus


class TestPaperBrokerBasic:
    """基本买卖测试。"""

    def _make_broker(self, **kwargs) -> PaperBroker:
        config = PaperBrokerConfig(initial_cash=100_000.0, **kwargs)
        broker = PaperBroker(config)
        broker.set_date(date(2026, 3, 27))
        broker.update_market([
            MarketSnapshot(symbol="000001.SZ", current_price=10.0),
            MarketSnapshot(symbol="000002.SZ", current_price=20.0),
        ])
        return broker

    def test_buy_order_fills(self):
        broker = self._make_broker()
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100, price=10.0)
        broker.submit_order(order)
        assert order.status == OrderStatus.FILLED
        assert order.filled_quantity == 100
        assert broker.get_positions() == {"000001.SZ": 100}
        assert broker.get_cash() < 100_000.0

    def test_sell_order_fills(self):
        broker = self._make_broker()
        # 先买入
        buy = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100, price=10.0)
        broker.submit_order(buy)
        # 切换到下一天（T+1）
        broker.set_date(date(2026, 3, 28))
        # 卖出
        sell = Order(symbol="000001.SZ", side=OrderSide.SELL, quantity=100, price=10.0)
        broker.submit_order(sell)
        assert sell.status == OrderStatus.FILLED
        assert broker.get_positions() == {}

    def test_t_plus_1_blocks_same_day_sell(self):
        broker = self._make_broker()
        buy = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100, price=10.0)
        broker.submit_order(buy)
        # 同日卖出，应被拒
        sell = Order(symbol="000001.SZ", side=OrderSide.SELL, quantity=100, price=10.0)
        broker.submit_order(sell)
        assert sell.status == OrderStatus.REJECTED
        assert "T+1" in sell.reject_reason

    def test_insufficient_shares_rejected(self):
        broker = self._make_broker()
        sell = Order(symbol="000001.SZ", side=OrderSide.SELL, quantity=100, price=10.0)
        broker.submit_order(sell)
        assert sell.status == OrderStatus.REJECTED
        assert "持仓不足" in sell.reject_reason

    def test_insufficient_funds_rejected(self):
        broker = self._make_broker()
        # 尝试买超出资金的数量
        order = Order(symbol="000002.SZ", side=OrderSide.BUY, quantity=100000, price=20.0)
        broker.submit_order(order)
        assert order.status == OrderStatus.REJECTED
        assert "资金不足" in order.reject_reason


class TestPaperBrokerRiskControl:
    """风控拦截测试。"""

    def test_stop_blocks_buy(self):
        config = PaperBrokerConfig(initial_cash=100_000.0, risk_state="STOP")
        broker = PaperBroker(config)
        broker.update_market([MarketSnapshot(symbol="000001.SZ", current_price=10.0)])
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100, price=10.0)
        broker.submit_order(order)
        assert order.status == OrderStatus.REJECTED
        assert "STOP" in order.reject_reason

    def test_stop_allows_sell(self):
        config = PaperBrokerConfig(initial_cash=100_000.0, risk_state="NORMAL")
        broker = PaperBroker(config)
        broker.set_date(date(2026, 3, 27))
        broker.update_market([MarketSnapshot(symbol="000001.SZ", current_price=10.0)])
        buy = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100, price=10.0)
        broker.submit_order(buy)
        # 切换 STOP + 下一天
        broker.set_risk_state("STOP")
        broker.set_date(date(2026, 3, 28))
        sell = Order(symbol="000001.SZ", side=OrderSide.SELL, quantity=100, price=10.0)
        broker.submit_order(sell)
        assert sell.status == OrderStatus.FILLED

    def test_limit_up_blocks_buy(self):
        config = PaperBrokerConfig(initial_cash=100_000.0)
        broker = PaperBroker(config)
        broker.update_market([
            MarketSnapshot(symbol="000001.SZ", current_price=10.0, limit_up=True),
        ])
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100, price=10.0)
        broker.submit_order(order)
        assert order.status == OrderStatus.REJECTED
        assert "涨停" in order.reject_reason

    def test_limit_down_blocks_sell(self):
        config = PaperBrokerConfig(initial_cash=100_000.0)
        broker = PaperBroker(config)
        broker.set_date(date(2026, 3, 27))
        broker.update_market([MarketSnapshot(symbol="000001.SZ", current_price=10.0)])
        buy = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100, price=10.0)
        broker.submit_order(buy)
        broker.set_date(date(2026, 3, 28))
        broker.update_market([
            MarketSnapshot(symbol="000001.SZ", current_price=9.0, limit_down=True),
        ])
        sell = Order(symbol="000001.SZ", side=OrderSide.SELL, quantity=100, price=9.0)
        broker.submit_order(sell)
        assert sell.status == OrderStatus.REJECTED
        assert "跌停" in sell.reject_reason

    def test_suspended_rejected(self):
        config = PaperBrokerConfig(initial_cash=100_000.0)
        broker = PaperBroker(config)
        broker.update_market([
            MarketSnapshot(symbol="000001.SZ", current_price=10.0, suspended=True),
        ])
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100, price=10.0)
        broker.submit_order(order)
        assert order.status == OrderStatus.REJECTED
        assert "停牌" in order.reject_reason


class TestPaperBrokerPartialFill:
    """部分成交测试。"""

    def test_partial_fill(self):
        config = PaperBrokerConfig(initial_cash=100_000.0, fill_ratio=0.5, lot_size=100)
        broker = PaperBroker(config)
        broker.update_market([MarketSnapshot(symbol="000001.SZ", current_price=10.0)])
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=200, price=10.0)
        broker.submit_order(order)
        assert order.status == OrderStatus.PARTIAL_FILLED
        assert order.filled_quantity == 100
        assert broker.get_positions() == {"000001.SZ": 100}


class TestPaperBrokerPortfolio:
    """组合市值测试。"""

    def test_portfolio_value(self):
        config = PaperBrokerConfig(initial_cash=100_000.0)
        broker = PaperBroker(config)
        broker.update_market([MarketSnapshot(symbol="000001.SZ", current_price=10.0)])
        buy = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100, price=10.0)
        broker.submit_order(buy)
        pv = broker.portfolio_value()
        # 组合市值 = 现金 + 持仓市值
        # 买入后现金减少了 (cost = price*(1+slippage) * qty + fee)
        assert pv > 0
        assert pv < 100_000.0  # 有手续费损耗

    def test_cancel_order(self):
        config = PaperBrokerConfig(initial_cash=100_000.0)
        broker = PaperBroker(config)
        broker.update_market([MarketSnapshot(symbol="000001.SZ", current_price=10.0)])
        # 已成交的订单不能撤
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100, price=10.0)
        broker.submit_order(order)
        result = broker.cancel_order(order.order_id)
        assert result is not None
        assert result.status == OrderStatus.FILLED  # 已成交，撤单无效

    def test_query_nonexistent(self):
        broker = PaperBroker()
        assert broker.query_order("nonexistent") is None
