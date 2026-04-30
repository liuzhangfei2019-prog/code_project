"""执行引擎与对账模块测试。"""

from datetime import date

import pytest

from quant_mvp.broker import MarketSnapshot, PaperBroker, PaperBrokerConfig
from quant_mvp.execution import PaperTradingEngine, TradeAction
from quant_mvp.order_state import Order, OrderSide, OrderStatus
from quant_mvp.reconciliation import (
    ReconciliationReport,
    format_reconciliation_md,
    reconcile_positions,
)


class TestPaperTradingEngine:
    """执行引擎测试。"""

    def _make_engine(self, risk_state: str = "NORMAL") -> tuple[PaperTradingEngine, PaperBroker]:
        config = PaperBrokerConfig(initial_cash=100_000.0, risk_state=risk_state)
        broker = PaperBroker(config)
        broker.set_date(date(2026, 3, 27))
        broker.update_market([
            MarketSnapshot(symbol="000001.SZ", current_price=10.0),
            MarketSnapshot(symbol="000002.SZ", current_price=20.0),
            MarketSnapshot(symbol="000003.SZ", current_price=5.0),
        ])
        engine = PaperTradingEngine(broker=broker, lot_size=100)
        return engine, broker

    def test_compute_target_orders_buy(self):
        engine, broker = self._make_engine()
        market = {
            "000001.SZ": MarketSnapshot(symbol="000001.SZ", current_price=10.0),
        }
        target = {"000001.SZ": 200}
        actions = engine.compute_target_orders(target, market)
        assert len(actions) == 1
        assert actions[0].side == "BUY"
        assert actions[0].quantity == 200

    def test_compute_target_orders_sell_then_buy(self):
        engine, broker = self._make_engine()
        # 预设持仓
        broker._positions["000001.SZ"] = 300
        market = {
            "000001.SZ": MarketSnapshot(symbol="000001.SZ", current_price=10.0),
            "000002.SZ": MarketSnapshot(symbol="000002.SZ", current_price=20.0),
        }
        target = {"000001.SZ": 100, "000002.SZ": 200}
        actions = engine.compute_target_orders(target, market)
        # 应该先卖000001（减仓），再买000002
        assert actions[0].side == "SELL"
        assert actions[0].symbol == "000001.SZ"
        assert actions[0].quantity == 200
        assert actions[1].side == "BUY"
        assert actions[1].symbol == "000002.SZ"

    def test_execute_rebalance(self):
        engine, broker = self._make_engine()
        market = {
            "000001.SZ": MarketSnapshot(symbol="000001.SZ", current_price=10.0),
        }
        target = {"000001.SZ": 100}
        result = engine.execute_rebalance(target, market)
        assert result.filled == 1
        assert result.submitted == 1
        assert result.rejected == 0
        assert broker.get_positions() == {"000001.SZ": 100}

    def test_halt_blocks_execution(self):
        engine, broker = self._make_engine()
        engine.halt()
        assert engine.is_halted
        actions = [TradeAction(symbol="000001.SZ", side="BUY", quantity=100, price=10.0)]
        result = engine.execute_actions(actions)
        assert result.submitted == 0
        assert len(result.errors) > 0

    def test_resume_after_halt(self):
        engine, broker = self._make_engine()
        engine.halt()
        engine.resume()
        assert not engine.is_halted

    def test_stop_blocks_buy_via_engine(self):
        engine, broker = self._make_engine(risk_state="STOP")
        market = {
            "000001.SZ": MarketSnapshot(symbol="000001.SZ", current_price=10.0),
        }
        target = {"000001.SZ": 100}
        result = engine.execute_rebalance(target, market)
        assert result.rejected == 1
        assert broker.get_positions() == {}

    def test_lot_size_rounding(self):
        engine, broker = self._make_engine()
        market = {
            "000001.SZ": MarketSnapshot(symbol="000001.SZ", current_price=10.0),
        }
        # 目标 150 股 → 向下取整到 100
        target = {"000001.SZ": 150}
        actions = engine.compute_target_orders(target, market)
        assert actions[0].quantity == 100  # 150 向下取整到 lot_size=100

    def test_execution_logs(self):
        engine, broker = self._make_engine()
        market = {"000001.SZ": MarketSnapshot(symbol="000001.SZ", current_price=10.0)}
        engine.execute_rebalance({"000001.SZ": 100}, market)
        logs = engine.get_logs()
        assert len(logs) > 0
        assert any("调仓" in l["message"] for l in logs)

    def test_save_result(self, tmp_path):
        engine, broker = self._make_engine()
        market = {"000001.SZ": MarketSnapshot(symbol="000001.SZ", current_price=10.0)}
        result = engine.execute_rebalance({"000001.SZ": 100}, market)
        path = engine.save_result(result, tmp_path)
        assert path.exists()
        latest = tmp_path / "paper_trade_latest.json"
        assert latest.exists()

    def test_order_timeout_parameter(self):
        """order_timeout_seconds 参数可传入并使用。"""
        config = PaperBrokerConfig(initial_cash=100_000.0)
        broker = PaperBroker(config)
        engine = PaperTradingEngine(broker=broker, order_timeout_seconds=5.0)
        assert engine.order_timeout_seconds == 5.0

    def test_default_timeout(self):
        """默认超时为 30 秒。"""
        config = PaperBrokerConfig(initial_cash=100_000.0)
        broker = PaperBroker(config)
        engine = PaperTradingEngine(broker=broker)
        assert engine.order_timeout_seconds == 30.0


class TestReconciliation:
    """对账模块测试。"""

    def test_clean_reconciliation(self):
        target = {"000001.SZ": 100, "000002.SZ": 200}
        actual = {"000001.SZ": 100, "000002.SZ": 200}
        report = reconcile_positions(target, actual)
        assert report.is_clean
        assert report.total_matched == 2

    def test_under_holding(self):
        target = {"000001.SZ": 200}
        actual = {"000001.SZ": 100}
        report = reconcile_positions(target, actual)
        assert not report.is_clean
        assert report.total_under == 1
        assert report.items[0].diff == -100

    def test_over_holding(self):
        target = {"000001.SZ": 100}
        actual = {"000001.SZ": 200}
        report = reconcile_positions(target, actual)
        assert not report.is_clean
        assert report.total_over == 1

    def test_unexpected_holding(self):
        target = {}
        actual = {"000001.SZ": 100}
        report = reconcile_positions(target, actual)
        assert not report.is_clean
        assert report.total_unexpected == 1

    def test_empty_both(self):
        report = reconcile_positions({}, {})
        assert report.is_clean
        assert len(report.items) == 0

    def test_order_summary(self):
        order1 = Order(symbol="000001.SZ", side=OrderSide.BUY, quantity=100)
        order1.submit()
        order1.apply_fill(
            __import__("quant_mvp.order_state", fromlist=["Fill"]).Fill(
                price=10.0, quantity=100, fee=0.3
            )
        )
        report = reconcile_positions(
            {"000001.SZ": 100},
            {"000001.SZ": 100},
            orders=[order1],
        )
        assert report.order_summary["filled"] == 1

    def test_format_md_clean(self):
        report = reconcile_positions({"000001.SZ": 100}, {"000001.SZ": 100})
        md = format_reconciliation_md(report)
        assert "清洁" in md
        assert "000001.SZ" in md

    def test_format_md_with_diff(self):
        report = reconcile_positions({"000001.SZ": 200}, {"000001.SZ": 100})
        md = format_reconciliation_md(report)
        assert "差异" in md

    def test_save_report(self, tmp_path):
        from quant_mvp.reconciliation import save_reconciliation_report
        report = reconcile_positions({"000001.SZ": 100}, {"000001.SZ": 100})
        path = save_reconciliation_report(report, tmp_path)
        assert path.exists()
        latest = tmp_path / "reconciliation_latest.json"
        assert latest.exists()
