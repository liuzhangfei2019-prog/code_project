"""订单状态机测试。"""

from datetime import datetime

import pytest

from quant_mvp.order_state import (
    Fill,
    InvalidTransitionError,
    Order,
    OrderSide,
    OrderStatus,
)


class TestOrderTransitions:
    """状态转换规则测试。"""

    def test_new_to_submitted(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100)
        order.submit()
        assert order.status == OrderStatus.SUBMITTED

    def test_new_to_rejected(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100)
        order.reject("资金不足")
        assert order.status == OrderStatus.REJECTED
        assert order.reject_reason == "资金不足"

    def test_submitted_to_filled(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100)
        order.submit()
        fill = Fill(price=10.0, quantity=100, fee=0.3)
        order.apply_fill(fill)
        assert order.status == OrderStatus.FILLED
        assert order.filled_quantity == 100

    def test_submitted_to_partial(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=200)
        order.submit()
        fill = Fill(price=10.0, quantity=100, fee=0.3)
        order.apply_fill(fill)
        assert order.status == OrderStatus.PARTIAL_FILLED
        assert order.filled_quantity == 100
        assert order.unfilled_quantity == 100

    def test_partial_to_filled(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=200)
        order.submit()
        order.apply_fill(Fill(price=10.0, quantity=100, fee=0.3))
        assert order.status == OrderStatus.PARTIAL_FILLED
        order.apply_fill(Fill(price=10.1, quantity=100, fee=0.3))
        assert order.status == OrderStatus.FILLED
        assert order.filled_quantity == 200
        # 加权均价
        expected_avg = (10.0 * 100 + 10.1 * 100) / 200
        assert abs(order.avg_fill_price - expected_avg) < 1e-6

    def test_submitted_to_cancelled(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100)
        order.submit()
        order.cancel("用户撤单")
        assert order.status == OrderStatus.CANCELLED
        assert order.cancel_reason == "用户撤单"

    def test_partial_to_cancelled(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=200)
        order.submit()
        order.apply_fill(Fill(price=10.0, quantity=100, fee=0.3))
        order.cancel("超时撤单")
        assert order.status == OrderStatus.CANCELLED
        assert order.filled_quantity == 100

    def test_illegal_filled_to_cancelled(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100)
        order.submit()
        order.apply_fill(Fill(price=10.0, quantity=100, fee=0.3))
        assert order.status == OrderStatus.FILLED
        with pytest.raises(InvalidTransitionError):
            order.cancel()

    def test_illegal_new_to_filled(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100)
        with pytest.raises(InvalidTransitionError):
            order.transition(OrderStatus.FILLED)

    def test_illegal_rejected_to_submitted(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100)
        order.reject("test")
        with pytest.raises(InvalidTransitionError):
            order.submit()


class TestOrderFills:
    """成交回报测试。"""

    def test_fill_exceeds_quantity(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100)
        order.submit()
        with pytest.raises(ValueError, match="超过委托数量"):
            order.apply_fill(Fill(price=10.0, quantity=200, fee=0.3))

    def test_zero_quantity_fill(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100)
        order.submit()
        with pytest.raises(ValueError, match="必须为正"):
            order.apply_fill(Fill(price=10.0, quantity=0, fee=0.0))

    def test_fill_on_new_order(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100)
        with pytest.raises(InvalidTransitionError):
            order.apply_fill(Fill(price=10.0, quantity=100, fee=0.3))

    def test_total_fee_accumulates(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=300)
        order.submit()
        order.apply_fill(Fill(price=10.0, quantity=100, fee=0.3))
        order.apply_fill(Fill(price=10.0, quantity=100, fee=0.3))
        order.apply_fill(Fill(price=10.0, quantity=100, fee=0.3))
        assert abs(order.total_fee - 0.9) < 1e-6
        assert order.status == OrderStatus.FILLED


class TestOrderProperties:
    """订单属性测试。"""

    def test_is_terminal(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100)
        assert not order.is_terminal
        order.submit()
        assert not order.is_terminal
        order.apply_fill(Fill(price=10.0, quantity=100, fee=0.3))
        assert order.is_terminal

    def test_to_dict(self):
        order = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100, price=10.0)
        d = order.to_dict()
        assert d["symbol"] == "000001.SZ"
        assert d["side"] == "BUY"
        assert d["quantity"] == 100
        assert d["status"] == "NEW"
