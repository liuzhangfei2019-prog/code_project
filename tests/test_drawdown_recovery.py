"""回撤恢复与参数稳定性测试。"""

from datetime import date, timedelta

from quant_mvp.backtest import _compute_drawdown_exposure, run_backtest
from quant_mvp.config import BacktestConfig
from quant_mvp.models import Bar


def _make_bars(closes: list[float], **kwargs) -> list[Bar]:
    """根据收盘价序列构造日线。"""
    base = date(2024, 1, 1)
    return [
        Bar(
            dt=base + timedelta(days=i),
            open=c,
            high=c * 1.01,
            low=c * 0.99,
            close=c,
            volume_shares=1_000_000,
            is_st=kwargs.get("is_st", False),
            suspended=kwargs.get("suspended", False),
            limit_up=kwargs.get("limit_up", False),
            limit_down=kwargs.get("limit_down", False),
        )
        for i, c in enumerate(closes)
    ]


class TestDrawdownRecovery:
    """回撤恢复滞后机制测试。"""

    def test_no_drawdown_full_exposure(self) -> None:
        """无回撤时应返回满仓。"""
        cfg = BacktestConfig()
        exp = _compute_drawdown_exposure(100.0, 100.0, cfg, prev_dd_exposure=1.0)
        assert exp == 1.0

    def test_soft_threshold_reduces_exposure(self) -> None:
        """触碰软阈值应降仓。"""
        cfg = BacktestConfig(
            drawdown_soft_threshold=-0.10,
            drawdown_soft_exposure=0.7,
        )
        # 净值 90，峰值 100 → -10%
        exp = _compute_drawdown_exposure(90.0, 100.0, cfg, prev_dd_exposure=1.0)
        assert exp == cfg.drawdown_soft_exposure

    def test_hard_threshold_reduces_more(self) -> None:
        """触碰硬阈值应进一步降仓。"""
        cfg = BacktestConfig(
            drawdown_hard_threshold=-0.20,
            drawdown_hard_exposure=0.4,
        )
        exp = _compute_drawdown_exposure(80.0, 100.0, cfg, prev_dd_exposure=0.7)
        assert exp == cfg.drawdown_hard_exposure

    def test_recovery_requires_buffer(self) -> None:
        """从硬止损恢复需要超过 buffer 才升档。"""
        cfg = BacktestConfig(
            drawdown_soft_threshold=-0.10,
            drawdown_soft_exposure=0.7,
            drawdown_hard_threshold=-0.20,
            drawdown_hard_exposure=0.4,
            drawdown_recovery_buffer=0.03,
        )
        # 当前在硬止损（prev=0.4），回撤仅恢复到 -18%
        exp = _compute_drawdown_exposure(82.0, 100.0, cfg, prev_dd_exposure=0.4)
        # -18% 距离硬阈值(-20%) + buffer(3%) = -17%，-18% <= -17%，仍在硬止损
        assert exp == cfg.drawdown_hard_exposure

    def test_recovery_past_buffer_upgrades(self) -> None:
        """回撤恢复超过 buffer 时应升档。"""
        cfg = BacktestConfig(
            drawdown_soft_threshold=-0.10,
            drawdown_soft_exposure=0.7,
            drawdown_hard_threshold=-0.20,
            drawdown_hard_exposure=0.4,
            drawdown_recovery_buffer=0.03,
        )
        # 当前在硬止损（prev=0.4），回撤恢复到 -15%
        exp = _compute_drawdown_exposure(85.0, 100.0, cfg, prev_dd_exposure=0.4)
        # -15% 大于 (-20%+3%) = -17%，应上升到 soft 档位
        assert exp == cfg.drawdown_soft_exposure

    def test_full_recovery_from_soft(self) -> None:
        """从软止损完全恢复应回到满仓。"""
        cfg = BacktestConfig(
            drawdown_soft_threshold=-0.10,
            drawdown_soft_exposure=0.7,
            drawdown_recovery_buffer=0.03,
        )
        # 当前在软止损（prev=0.7），回撤恢复到 -5%
        exp = _compute_drawdown_exposure(95.0, 100.0, cfg, prev_dd_exposure=0.7)
        # -5% 大于 (-10%+3%) = -7%，应恢复到满仓
        assert exp == 1.0

    def test_drawdown_recovery_no_whipsaw(self) -> None:
        """模拟回撤在阈值附近震荡时，滞后机制应防止频繁切换。"""
        cfg = BacktestConfig(
            drawdown_soft_threshold=-0.10,
            drawdown_soft_exposure=0.7,
            drawdown_recovery_buffer=0.03,
        )
        prev = 1.0

        # 第一次触及 -10%，降到 0.7
        exp = _compute_drawdown_exposure(90.0, 100.0, cfg, prev_dd_exposure=prev)
        assert exp == 0.7
        prev = exp

        # 小幅回升到 -9%，因 buffer，仍在 0.7
        exp = _compute_drawdown_exposure(91.0, 100.0, cfg, prev_dd_exposure=prev)
        assert exp == 0.7

        # 回升到 -6%，超过 buffer，回到 1.0
        exp = _compute_drawdown_exposure(94.0, 100.0, cfg, prev_dd_exposure=prev)
        assert exp == 1.0

    def test_backtest_with_recovery_buffer(self) -> None:
        """带 buffer 的回测应正常运行不崩溃。"""
        # 先涨后跌再涨的价格序列
        closes = [10 + i * 0.3 for i in range(15)]  # 涨
        closes += [closes[-1] - i * 0.5 for i in range(1, 10)]  # 跌
        closes += [closes[-1] + i * 0.2 for i in range(1, 10)]  # 恢复

        bars = {"A.SZ": _make_bars(closes)}
        cfg = BacktestConfig(
            lookback_days=5,
            top_n=1,
            max_weight_per_stock=1.0,
            drawdown_recovery_buffer=0.03,
        )
        result = run_backtest(bars, cfg)
        assert len(result.equity_curve) == len(closes)
        assert result.equity_curve[-1] > 0
