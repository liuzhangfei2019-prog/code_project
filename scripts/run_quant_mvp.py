"""使用本地样例 CSV 数据运行量化 MVP。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.archive import save_formatted_run
from quant_mvp.backtest import run_backtest
from quant_mvp.config import BacktestConfig
from quant_mvp.data import load_daily_bars
from quant_mvp.interpretation import explain_backtest
from quant_mvp.sample_data import ensure_sample_data


def main() -> None:
    """生成样例数据并执行回测。"""

    data_dir = Path("data/quant_mvp/daily")
    ensure_sample_data(data_dir)

    bars_by_symbol = load_daily_bars(data_dir)
    config = BacktestConfig()
    result = run_backtest(bars_by_symbol, config)

    rep = result.report
    interpretation = explain_backtest(rep)

    print("=== A-share Quant MVP Backtest ===")
    print(f"Period      : {rep.start} -> {rep.end}")
    print(f"Total Return: {rep.total_return:.2%}")
    print(f"Annual Ret  : {rep.annual_return:.2%}")
    print(f"Max DD      : {rep.max_drawdown:.2%}")
    print(f"Sharpe      : {rep.sharpe:.2f}")
    print(f"Sortino     : {rep.sortino:.2f}")
    print(f"Calmar      : {rep.calmar:.2f}")
    print(f"MaxLossStreak: {rep.max_consecutive_loss_days}天")
    print(f"Turnover    : {rep.turnover:.2f}x")
    print(f"Final Equity: {result.equity_curve[-1]:,.2f}")
    if result.capacity_estimate is not None:
        print(f"容量估算    : {result.capacity_estimate:,.0f} 元")
    print("=== 结果解读 ===")
    for line in interpretation:
        print(f"- {line}")

    paths = save_formatted_run(
        report_dir="reports/quant_mvp",
        run_prefix="sample_backtest",
        title="A股量化样例回测",
        summary={
            "period_start": rep.start.isoformat(),
            "period_end": rep.end.isoformat(),
            "total_return": rep.total_return,
            "annual_return": rep.annual_return,
            "max_drawdown": rep.max_drawdown,
            "sharpe": rep.sharpe,
            "sortino": rep.sortino,
            "calmar": rep.calmar,
            "max_consecutive_loss_days": rep.max_consecutive_loss_days,
            "turnover": rep.turnover,
            "final_equity": result.equity_curve[-1],
            "capacity_estimate": result.capacity_estimate,
        },
        interpretation=interpretation,
        details={"symbols_count": len(bars_by_symbol)},
        attachments={"sample_data_dir": str(data_dir)},
    )
    print(f"Archive MD  : {paths['md']}")
    print(f"Archive JSON: {paths['json']}")


if __name__ == "__main__":
    main()
