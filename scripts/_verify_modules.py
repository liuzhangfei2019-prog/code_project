"""验证所有新建和修改模块的导入和核心功能。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main() -> None:
    print("=== 模块导入验证 ===")

    # 1. 核心模块
    from quant_mvp.config import BacktestConfig
    from quant_mvp.data import load_daily_bars  # noqa: F401
    from quant_mvp.backtest import run_backtest, _compute_drawdown_exposure  # noqa: F401
    from quant_mvp.strategy import compute_momentum  # noqa: F401
    from quant_mvp.models import Bar
    print("[OK] 核心模块导入成功")

    # 2. 新建模块
    from quant_mvp.validation import validate_bars, clean_bars, check_data_freshness, check_csv_freshness  # noqa: F401
    print("[OK] validation 模块导入成功")

    from quant_mvp.factor_analysis import (
        analyze_factor, analyze_all_factors, compute_ic_decay, format_factor_report,  # noqa: F401
    )
    print("[OK] factor_analysis 模块导入成功")

    from quant_mvp.param_stability import analyze_param_stability, format_stability_report  # noqa: F401
    print("[OK] param_stability 模块导入成功")

    from quant_mvp.advice_confidence import (
        grade_confidence, build_advice_with_confidence, save_advice_record,  # noqa: F401
        update_tracking_returns, compute_tracking_summary,  # noqa: F401
    )
    print("[OK] advice_confidence 模块导入成功")

    from quant_mvp.safe_io import (
        atomic_write_text, atomic_write_json, send_alert,  # noqa: F401
        alert_risk_state, alert_data_stale, alert_gate_fail, alert_large_slippage,  # noqa: F401
    )
    print("[OK] safe_io 模块导入成功")

    # 3. 验证回撤恢复浮点修复
    cfg = BacktestConfig(drawdown_soft_threshold=-0.10, drawdown_soft_exposure=0.7)
    exp = _compute_drawdown_exposure(90.0, 100.0, cfg, prev_dd_exposure=1.0)
    assert exp == 0.7, f"Expected 0.7, got {exp}"
    print(f"[OK] 回撤恢复浮点修复验证: 90/100 -> exposure={exp}")

    # 4. 验证置信度评级
    conf_level, conf_score, conf_reasons = grade_confidence(signal_score=0.85, oos_cum_return=0.20, gate_pass_ratio=0.8)
    print(f"[OK] 置信度评级: grade={conf_level}, score={conf_score:.1f}")

    # 5. 验证数据校验
    bars_dict = {
        "TEST": [
            Bar(dt=date(2024, 1, 1), open=10, high=11, low=9, close=10.5, volume_shares=1000,
                is_st=False, suspended=False, limit_up=False, limit_down=False),
            Bar(dt=date(2024, 1, 2), open=10.5, high=12, low=10, close=11, volume_shares=1200,
                is_st=False, suspended=False, limit_up=False, limit_down=False),
        ]
    }
    report = validate_bars(bars_dict)
    print(f"[OK] 数据校验: {report.total_bars} bars, {len(report.issues)} issues")

    # 6. 验证原子写入
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "test.json")
        atomic_write_json(p, {"hello": "world"})
        data = json.loads(Path(p).read_text(encoding="utf-8"))
        assert data == {"hello": "world"}
    print("[OK] 原子写入验证通过")

    # 7. 验证因子分析
    from quant_mvp.factor_analysis import compute_momentum_factor_scores
    test_bars_dict: dict[str, list[Bar]] = {}
    for sym_idx in range(15):
        sym = f"S{sym_idx:03d}"
        test_bars_dict[sym] = [
            Bar(
                dt=date(2024, 1, i),
                open=10 + i * 0.1 + sym_idx * 0.01,
                high=11 + i * 0.1 + sym_idx * 0.01,
                low=9 + i * 0.1 + sym_idx * 0.01,
                close=10 + i * 0.2 + sym_idx * 0.02,
                volume_shares=1000 + i * 100,
                is_st=False, suspended=False, limit_up=False, limit_down=False,
            )
            for i in range(1, 31)
        ]
    scores = compute_momentum_factor_scores(test_bars_dict, date_idx=20, lookback=10)
    print(f"[OK] 因子分析: 计算了 {len(scores)} 个股票的动量因子值")

    # 8. 验证回测引擎（端到端）
    from quant_mvp.sample_data import ensure_sample_data
    data_dir = Path("data/quant_mvp/daily")
    ensure_sample_data(data_dir)
    bars_all = load_daily_bars(data_dir)
    bt_cfg = BacktestConfig()
    result = run_backtest(bars_by_symbol=bars_all, config=bt_cfg)
    print(
        f"[OK] 回测引擎端到端: annual_return={result.report.annual_return:.2%}, "
        f"sharpe={result.report.sharpe:.2f}, max_dd={result.report.max_drawdown:.2%}"
    )

    # 9. 验证告警系统
    with tempfile.TemporaryDirectory() as td:
        alert_gate_fail(["single_max_drawdown", "wf_win_rate"], alert_log_dir=Path(td))
        alert_files = list(Path(td).glob("alert_*.json"))
        assert len(alert_files) == 1
    print("[OK] 告警系统验证通过")

    print()
    print("=" * 50)
    print("=== 全部模块验证通过! ===")
    print("=" * 50)


if __name__ == "__main__":
    main()
