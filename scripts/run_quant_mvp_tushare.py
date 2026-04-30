"""运行基于 Tushare 的单次回测，并导出报告文件。"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.archive import save_formatted_run
from quant_mvp.backtest import run_backtest
from quant_mvp.config import BacktestConfig
from quant_mvp.data import filter_bars_by_date, load_daily_bars
from quant_mvp.interpretation import explain_backtest
from quant_mvp.report import build_benchmark_comparison
from quant_mvp.signal_cache import SignalCacheManager
from quant_mvp.tushare_data import (
    build_multifactor_timeline,
    build_multifactor_scores,
    fetch_benchmark_industry_weights,
    fetch_industry_map,
    fetch_index_close_by_date,
    fetch_tushare_daily_to_csv,
    get_tushare_token_from_env,
    select_exchange_symbols,
    select_universe_symbols,
    select_universe_symbols_dynamic,
)


def _parse_args() -> argparse.Namespace:
    """解析单次回测命令行参数。"""

    parser = argparse.ArgumentParser(description="使用 Tushare 日线数据运行量化 MVP")
    parser.add_argument("--symbols", default="", help="逗号分隔的 ts_code 列表；为空时自动选股")
    parser.add_argument("--symbols-file", default="", help="股票代码文件路径（每行一个 ts_code，或逗号分隔）")
    parser.add_argument("--all-sz", action="store_true", help="直接使用全部深交所在市股票（.SZ）")
    parser.add_argument("--start", default="2023-01-01", help="开始日期，格式 YYYY-MM-DD")
    parser.add_argument("--end", default="2026-03-19", help="结束日期，格式 YYYY-MM-DD")
    parser.add_argument("--token", default="", help="Tushare token（也可用环境变量 TUSHARE_TOKEN）")
    parser.add_argument("--data-dir", default="data/quant_mvp/tushare_daily", help="CSV 输出目录")
    parser.add_argument("--price-adjustment", default="qfq", choices=["qfq", "hfq", "none"], help="价格口径：qfq=前复权，hfq=后复权，none=不复权")
    parser.add_argument("--universe-size", type=int, default=40, help="自动选股数量")
    parser.add_argument("--universe-date", default="", help="自动选股快照日，默认使用 --start")
    parser.add_argument("--min-list-days", type=int, default=180, help="自动选股最短上市天数")
    parser.add_argument("--min-amount", type=float, default=80000.0, help="自动选股最小成交额")
    parser.add_argument("--min-turnover", type=float, default=0.5, help="自动选股最小换手率")
    parser.add_argument("--benchmark", default="399300.SZ", help="基准指数 ts_code")
    parser.add_argument("--report-dir", default="reports/quant_mvp", help="Markdown/JSON 报告目录")

    parser.add_argument("--batch-size", type=int, default=0, help="分批运行每批股票数，0 表示不分批")
    parser.add_argument("--batch-index", type=int, default=0, help="分批索引（从 0 开始）")
    parser.add_argument("--skip-existing", action="store_true", help="下载时跳过已存在 CSV，用于断点续跑")
    parser.add_argument("--download-retries", type=int, default=3, help="单接口下载失败重试次数")
    parser.add_argument("--retry-sleep", type=float, default=0.8, help="重试间隔秒数")

    parser.add_argument("--lookback", type=int, default=20, help="动量回看天数")
    parser.add_argument("--top-n", type=int, default=8, help="组合持仓数量上限")
    parser.add_argument("--max-weight", type=float, default=0.15, help="单票最大权重")
    parser.add_argument("--max-industry-weight", type=float, default=1.0, help="行业最大权重")
    parser.add_argument("--industry-dev-cap", type=float, default=1.0, help="相对基准行业最大超配")
    parser.add_argument("--rebalance-freq", default="weekly", choices=["weekly", "monthly"], help="调仓频率")
    parser.add_argument("--lot-size", type=int, default=100, help="买入最小手数")
    parser.add_argument("--stamp-duty", type=float, default=0.0005, help="卖出印花税")
    parser.add_argument("--impact-coeff", type=float, default=0.0)
    parser.add_argument("--impact-power", type=float, default=1.2)
    parser.add_argument("--impact-adv-lookback-days", type=int, default=20)
    parser.add_argument("--impact-adv-exponent", type=float, default=0.5)
    parser.add_argument("--impact-adv-scale", type=float, default=1.0)
    parser.add_argument("--impact-max-multiplier", type=float, default=5.0)
    parser.add_argument("--max-adv-participation", type=float, default=1.0)
    parser.add_argument("--max-turnover-per-rebalance", type=float, default=1.0)
    parser.add_argument("--target-vol-annual", type=float, default=0.0)
    parser.add_argument("--vol-lookback-days", type=int, default=20)
    parser.add_argument("--min-exposure", type=float, default=0.2)
    parser.add_argument("--max-exposure", type=float, default=1.0)
    parser.add_argument("--drawdown-soft-threshold", type=float, default=-0.10)
    parser.add_argument("--drawdown-soft-exposure", type=float, default=0.7)
    parser.add_argument("--drawdown-hard-threshold", type=float, default=-0.20)
    parser.add_argument("--drawdown-hard-exposure", type=float, default=0.4)
    parser.add_argument("--enable-trend-filter", action="store_true", help="启用趋势过滤（价格需站上均线）")
    parser.add_argument("--trend-ma-days", type=int, default=60, help="趋势均线窗口天数")
    parser.add_argument(
        "--signal-mode",
        default="momentum",
        choices=["momentum", "mom_vol"],
        help="信号模式：momentum=纯动量，mom_vol=动量-波动惩罚",
    )
    parser.add_argument("--signal-vol-lookback-days", type=int, default=20, help="信号波动率回看天数")
    parser.add_argument("--signal-vol-penalty", type=float, default=0.0, help="信号波动惩罚系数")
    parser.add_argument("--enable-multifactor", action="store_true", help="启用多因子（基本面/事件/另类）")
    parser.add_argument("--signal-weight-momentum", type=float, default=1.0, help="技术信号权重")
    parser.add_argument("--factor-weight-fundamental", type=float, default=0.4, help="基本面因子权重")
    parser.add_argument("--factor-weight-event", type=float, default=0.2, help="事件因子权重")
    parser.add_argument("--factor-weight-alternative", type=float, default=0.4, help="另类因子权重")
    parser.add_argument("--factor-weight-institutional", type=float, default=0.3, help="机构行为因子权重")
    parser.add_argument("--factor-weight-chip", type=float, default=0.2, help="筹码分布因子权重")
    parser.add_argument("--multifactor-cache-dir", default="reports/quant_mvp/_mf_cache", help="多因子分数缓存目录")

    parser.add_argument("--dynamic-universe", action="store_true", help="按月快照构建动态股票池")
    parser.add_argument("--dynamic-max-symbols", type=int, default=80, help="动态股票池聚合后的最大规模")
    return parser.parse_args()


def _slice_batch(symbols: list[str], batch_size: int, batch_index: int) -> list[str]:
    """按批次切片股票列表。"""

    if batch_size <= 0:
        return symbols
    if batch_index < 0:
        raise ValueError("batch_index must be >= 0")
    start = batch_index * batch_size
    end = start + batch_size
    if start >= len(symbols):
        return []
    return symbols[start:end]


def _resolve_symbols(token: str, args: argparse.Namespace) -> list[str]:
    """按手工输入或自动选股规则解析标的列表。"""

    if args.symbols.strip():
        symbols = [x.strip() for x in args.symbols.split(",") if x.strip()]
        return _slice_batch(symbols, args.batch_size, args.batch_index)

    if args.symbols_file.strip():
        text = Path(args.symbols_file.strip()).read_text(encoding="utf-8")
        merged = text.replace("\n", ",").replace("\r", ",").replace("\t", ",")
        symbols = [x.strip() for x in merged.split(",") if x.strip()]
        return _slice_batch(symbols, args.batch_size, args.batch_index)

    if args.all_sz:
        symbols = select_exchange_symbols(token=token, suffix=".SZ", list_status="L")
        return _slice_batch(symbols, args.batch_size, args.batch_index)

    if args.dynamic_universe:
        symbols = select_universe_symbols_dynamic(
            token=token,
            start_date=args.start,
            end_date=args.end,
            snapshot_size=args.universe_size,
            max_symbols=args.dynamic_max_symbols,
            min_list_days=args.min_list_days,
            min_amount=args.min_amount,
            min_turnover_rate=args.min_turnover,
        )
        if symbols:
            return _slice_batch(symbols, args.batch_size, args.batch_index)

    universe_date = args.universe_date.strip() or args.start
    symbols = select_universe_symbols(
        token=token,
        trade_date=universe_date,
        max_symbols=args.universe_size,
        min_list_days=args.min_list_days,
        min_amount=args.min_amount,
        min_turnover_rate=args.min_turnover,
    )
    if not symbols:
        raise ValueError("auto universe returned empty symbols; relax thresholds or provide --symbols")
    return _slice_batch(symbols, args.batch_size, args.batch_index)


def _save_report(
    report_dir: Path,
    symbols: list[str],
    rep: object,
    benchmark: object | None,
    config: BacktestConfig,
    start: str,
    end: str,
    universe_date: str,
    industry_dev_cap: float,
    capacity_estimate: float | None = None,
    price_adjustment: str = "qfq",
) -> None:
    """将运行结果持久化为 Markdown 与 JSON 报告。"""

    report_dir.mkdir(parents=True, exist_ok=True)
    run_date = datetime.now().strftime("%Y%m%d_%H%M%S")

    md_path = report_dir / f"tushare_run_{run_date}.md"
    lines = [
        "# Quant MVP Tushare Run",
        "",
        f"- Date: {run_date}",
        f"- Period: {start} -> {end}",
        f"- Universe Snapshot: {universe_date}",
        f"- Price Adjustment: {price_adjustment}",
        f"- Symbols: {len(symbols)}",
        f"- Lookback: {config.lookback_days}",
        f"- Top N: {config.top_n}",
        f"- Max Weight: {config.max_weight_per_stock:.2f}",
        f"- Max Industry Weight: {config.max_industry_weight:.2f}",
        f"- Industry Dev Cap: {industry_dev_cap:.2f}",
        f"- Rebalance Freq: {config.rebalance_frequency}",
        f"- Lot Size: {config.lot_size}",
        f"- Stamp Duty: {config.stamp_duty_rate:.4%}",
        f"- Impact Coeff: {config.impact_coeff:.6f}",
        f"- Impact Power: {config.impact_power:.2f}",
        f"- Impact ADV Lookback: {config.impact_adv_lookback_days}",
        f"- Impact ADV Exponent: {config.impact_adv_exponent:.2f}",
        f"- Impact ADV Scale: {config.impact_adv_scale:.2f}",
        f"- Impact Max Multiplier: {config.impact_max_multiplier:.2f}",
        f"- Max ADV Participation: {config.max_adv_participation:.2f}",
        f"- Max Turnover/Rebalance: {config.max_turnover_per_rebalance:.2f}",
        f"- Target Vol Annual: {config.target_vol_annual:.2f}",
        f"- Vol Lookback Days: {config.vol_lookback_days}",
        f"- Exposure Range: [{config.min_exposure:.2f}, {config.max_exposure:.2f}]",
        f"- Drawdown Soft: {config.drawdown_soft_threshold:.2%} -> {config.drawdown_soft_exposure:.2f}",
        f"- Drawdown Hard: {config.drawdown_hard_threshold:.2%} -> {config.drawdown_hard_exposure:.2f}",
        f"- Trend Filter: {config.enable_trend_filter}",
        f"- Trend MA Days: {config.trend_ma_days}",
        f"- Signal Mode: {config.signal_mode}",
        f"- Signal Vol Lookback Days: {config.signal_vol_lookback_days}",
        f"- Signal Vol Penalty: {config.signal_vol_penalty:.4f}",
        f"- Enable Multifactor: {config.enable_multifactor}",
        f"- Signal Weight Momentum: {config.signal_weight_momentum:.2f}",
        f"- Factor Weight Fundamental: {config.factor_weight_fundamental:.2f}",
        f"- Factor Weight Event: {config.factor_weight_event:.2f}",
        f"- Factor Weight Alternative: {config.factor_weight_alternative:.2f}",
        f"- Factor Weight Institutional: {config.factor_weight_institutional:.2f}",
        f"- Factor Weight Chip: {config.factor_weight_chip:.2f}",
        "",
        "## Strategy Metrics",
        f"- Total Return: {rep.total_return:.2%}",
        f"- Annual Return: {rep.annual_return:.2%}",
        f"- Max Drawdown: {rep.max_drawdown:.2%}",
        f"- Sharpe: {rep.sharpe:.2f}",
        f"- Sortino: {rep.sortino:.2f}",
        f"- Calmar: {rep.calmar:.2f}",
        f"- Max Consecutive Loss Days: {rep.max_consecutive_loss_days}",
        f"- Turnover: {rep.turnover:.2f}x",
        f"- Capacity Estimate: {capacity_estimate:,.0f} 元" if capacity_estimate is not None else "- Capacity Estimate: N/A",
    ]
    if benchmark is not None:
        lines.extend(
            [
                "",
                f"## Benchmark ({benchmark.benchmark_code})",
                f"- Benchmark Total Return: {benchmark.benchmark_total_return:.2%}",
                f"- Benchmark Annual Return: {benchmark.benchmark_annual_return:.2%}",
                f"- Excess Total Return: {benchmark.excess_total_return:.2%}",
                f"- Excess Annual Return: {benchmark.excess_annual_return:.2%}",
                f"- Information Ratio: {benchmark.information_ratio:.2f}",
            ]
        )
    lines.extend(["", "## 结果解读"])
    for line in explain_backtest(rep, benchmark):
        lines.append(f"- {line}")
    lines.extend(["", "## Symbols", ", ".join(symbols)])
    md_path.write_text("\n".join(lines), encoding="utf-8")

    json_path = report_dir / f"tushare_run_{run_date}.json"
    payload = {
        "date": run_date,
        "period": {"start": start, "end": end},
        "universe_date": universe_date,
        "symbols": symbols,
        "config": {
            "lookback_days": config.lookback_days,
            "top_n": config.top_n,
            "max_weight_per_stock": config.max_weight_per_stock,
            "max_industry_weight": config.max_industry_weight,
            "industry_dev_cap": industry_dev_cap,
            "rebalance_frequency": config.rebalance_frequency,
            "lot_size": config.lot_size,
            "stamp_duty_rate": config.stamp_duty_rate,
            "impact_coeff": config.impact_coeff,
            "impact_power": config.impact_power,
            "impact_adv_lookback_days": config.impact_adv_lookback_days,
            "impact_adv_exponent": config.impact_adv_exponent,
            "impact_adv_scale": config.impact_adv_scale,
            "impact_max_multiplier": config.impact_max_multiplier,
            "max_adv_participation": config.max_adv_participation,
            "max_turnover_per_rebalance": config.max_turnover_per_rebalance,
            "target_vol_annual": config.target_vol_annual,
            "vol_lookback_days": config.vol_lookback_days,
            "min_exposure": config.min_exposure,
            "max_exposure": config.max_exposure,
            "drawdown_soft_threshold": config.drawdown_soft_threshold,
            "drawdown_soft_exposure": config.drawdown_soft_exposure,
            "drawdown_hard_threshold": config.drawdown_hard_threshold,
            "drawdown_hard_exposure": config.drawdown_hard_exposure,
            "enable_trend_filter": config.enable_trend_filter,
            "trend_ma_days": config.trend_ma_days,
            "signal_mode": config.signal_mode,
            "signal_vol_lookback_days": config.signal_vol_lookback_days,
            "signal_vol_penalty": config.signal_vol_penalty,
            "enable_multifactor": config.enable_multifactor,
            "signal_weight_momentum": config.signal_weight_momentum,
            "factor_weight_fundamental": config.factor_weight_fundamental,
            "factor_weight_event": config.factor_weight_event,
            "factor_weight_alternative": config.factor_weight_alternative,
            "factor_weight_institutional": config.factor_weight_institutional,
            "factor_weight_chip": config.factor_weight_chip,
            "price_adjustment": price_adjustment,
        },
        "strategy": {
            "total_return": rep.total_return,
            "annual_return": rep.annual_return,
            "max_drawdown": rep.max_drawdown,
            "sharpe": rep.sharpe,
            "sortino": rep.sortino,
            "calmar": rep.calmar,
            "max_consecutive_loss_days": rep.max_consecutive_loss_days,
            "turnover": rep.turnover,
            "capacity_estimate": capacity_estimate,
        },
        "benchmark": None
        if benchmark is None
        else {
            "benchmark_code": benchmark.benchmark_code,
            "benchmark_total_return": benchmark.benchmark_total_return,
            "benchmark_annual_return": benchmark.benchmark_annual_return,
            "excess_total_return": benchmark.excess_total_return,
            "excess_annual_return": benchmark.excess_annual_return,
            "information_ratio": benchmark.information_ratio,
        },
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    interpretation = explain_backtest(rep, benchmark)
    save_formatted_run(
        report_dir=report_dir,
        run_prefix="tushare_run_archive",
        title="A股量化 Tushare 单次回测归档",
        run_id=run_date,
        summary={
            "period_start": start,
            "period_end": end,
            "symbols_count": len(symbols),
            "total_return": rep.total_return,
            "annual_return": rep.annual_return,
            "max_drawdown": rep.max_drawdown,
            "sharpe": rep.sharpe,
            "sortino": rep.sortino,
            "calmar": rep.calmar,
            "max_consecutive_loss_days": rep.max_consecutive_loss_days,
            "turnover": rep.turnover,
            "capacity_estimate": capacity_estimate,
            "information_ratio": None if benchmark is None else benchmark.information_ratio,
        },
        interpretation=interpretation,
        details={
            "benchmark": "" if benchmark is None else benchmark.benchmark_code,
            "industry_dev_cap": industry_dev_cap,
            "lookback_days": config.lookback_days,
            "top_n": config.top_n,
            "rebalance_frequency": config.rebalance_frequency,
            "signal_mode": config.signal_mode,
            "signal_vol_lookback_days": config.signal_vol_lookback_days,
            "signal_vol_penalty": config.signal_vol_penalty,
            "enable_multifactor": config.enable_multifactor,
            "signal_weight_momentum": config.signal_weight_momentum,
            "factor_weight_fundamental": config.factor_weight_fundamental,
            "factor_weight_event": config.factor_weight_event,
            "factor_weight_alternative": config.factor_weight_alternative,
            "factor_weight_institutional": config.factor_weight_institutional,
            "factor_weight_chip": config.factor_weight_chip,
        },
        attachments={
            "md_report": str(md_path),
            "json_report": str(json_path),
        },
    )


def main() -> None:
    """Tushare 单次回测脚本入口。"""

    args = _parse_args()
    token = args.token.strip() or get_tushare_token_from_env()
    if not token:
        raise ValueError("missing token. pass --token or set env TUSHARE_TOKEN")

    symbols = _resolve_symbols(token, args)
    if not symbols:
        raise ValueError("resolved symbol list is empty for current batch")

    universe_date = args.universe_date.strip() or args.start
    out_dir = fetch_tushare_daily_to_csv(
        token=token,
        symbols=symbols,
        start_date=args.start,
        end_date=args.end,
        data_dir=args.data_dir,
        skip_existing=args.skip_existing,
        price_adjustment=args.price_adjustment,
        retries=args.download_retries,
        retry_sleep_seconds=args.retry_sleep,
    )

    bars_by_symbol = load_daily_bars(out_dir)
    selected = set(symbols)
    bars_by_symbol = {k: v for k, v in bars_by_symbol.items() if k in selected}
    bars_by_symbol = filter_bars_by_date(bars_by_symbol, start_date=args.start, end_date=args.end)
    if not bars_by_symbol:
        raise ValueError("no bars loaded for selected symbols")

    cache_manager = SignalCacheManager(bars_by_symbol)

    industry_by_symbol = fetch_industry_map(token, symbols)
    benchmark_industry_weights: dict[str, float] | None = None
    if args.benchmark:
        benchmark_industry_weights = fetch_benchmark_industry_weights(
            token=token,
            index_code=args.benchmark,
            snapshot_date=universe_date,
        )

    config = BacktestConfig(
        lookback_days=args.lookback,
        top_n=args.top_n,
        max_weight_per_stock=args.max_weight,
        max_industry_weight=args.max_industry_weight,
        rebalance_frequency=args.rebalance_freq,
        lot_size=args.lot_size,
        stamp_duty_rate=args.stamp_duty,
        impact_coeff=args.impact_coeff,
        impact_power=args.impact_power,
        impact_adv_lookback_days=args.impact_adv_lookback_days,
        impact_adv_exponent=args.impact_adv_exponent,
        impact_adv_scale=args.impact_adv_scale,
        impact_max_multiplier=args.impact_max_multiplier,
        max_adv_participation=args.max_adv_participation,
        max_turnover_per_rebalance=args.max_turnover_per_rebalance,
        target_vol_annual=args.target_vol_annual,
        vol_lookback_days=args.vol_lookback_days,
        min_exposure=args.min_exposure,
        max_exposure=args.max_exposure,
        drawdown_soft_threshold=args.drawdown_soft_threshold,
        drawdown_soft_exposure=args.drawdown_soft_exposure,
        drawdown_hard_threshold=args.drawdown_hard_threshold,
        drawdown_hard_exposure=args.drawdown_hard_exposure,
        enable_trend_filter=args.enable_trend_filter,
        trend_ma_days=args.trend_ma_days,
        signal_mode=args.signal_mode,
        signal_vol_lookback_days=args.signal_vol_lookback_days,
        signal_vol_penalty=args.signal_vol_penalty,
        enable_multifactor=args.enable_multifactor,
        signal_weight_momentum=args.signal_weight_momentum,
        factor_weight_fundamental=args.factor_weight_fundamental,
        factor_weight_event=args.factor_weight_event,
        factor_weight_alternative=args.factor_weight_alternative,
        factor_weight_institutional=args.factor_weight_institutional,
        factor_weight_chip=args.factor_weight_chip,
    )
    factor_scores_by_symbol = None
    if args.enable_multifactor:
        factor_scores_by_symbol = build_multifactor_timeline(
            token=token,
            symbols=symbols,
            bars_by_symbol=bars_by_symbol,
            start_date=args.start,
            end_date=args.end,
            snapshot_frequency="monthly",
            retries=args.download_retries,
            retry_sleep_seconds=args.retry_sleep,
            cache_dir=args.multifactor_cache_dir.strip() or None,
        )
        timeline = factor_scores_by_symbol.get("__timeline__", {}) if isinstance(factor_scores_by_symbol, dict) else {}
        if isinstance(timeline, dict):
            print(f"Multifactor snapshots: {len(timeline)}")

    result = run_backtest(
        bars_by_symbol,
        config,
        industry_by_symbol=industry_by_symbol,
        benchmark_industry_weights=benchmark_industry_weights,
        industry_dev_cap=args.industry_dev_cap,
        factor_scores_by_symbol=factor_scores_by_symbol,
        signal_cache=cache_manager.get_cache(config),
    )
    rep = result.report

    benchmark_report = None
    if args.benchmark:
        close_by_date = fetch_index_close_by_date(
            token=token,
            index_code=args.benchmark,
            start_date=str(rep.start),
            end_date=str(rep.end),
        )
        if close_by_date:
            benchmark_report = build_benchmark_comparison(
                dates=result.dates,
                equity_curve=result.equity_curve,
                benchmark_close_by_date=close_by_date,
                benchmark_code=args.benchmark,
            )

    print("=== A-share Quant MVP (Tushare) ===")
    print(f"Symbols     : {len(symbols)}")
    if args.batch_size > 0:
        print(f"Batch       : index={args.batch_index}, size={args.batch_size}")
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
    if benchmark_report is not None:
        print(f"Benchmark   : {benchmark_report.benchmark_code}")
        print(f"BM Return   : {benchmark_report.benchmark_total_return:.2%}")
        print(f"Excess Ret  : {benchmark_report.excess_total_return:.2%}")
        print(f"Info Ratio  : {benchmark_report.information_ratio:.2f}")
    print("=== 结果解读 ===")
    for line in explain_backtest(rep, benchmark_report):
        print(f"- {line}")

    _save_report(
        report_dir=Path(args.report_dir),
        symbols=symbols,
        rep=rep,
        benchmark=benchmark_report,
        config=config,
        start=args.start,
        end=args.end,
        universe_date=universe_date,
        industry_dev_cap=args.industry_dev_cap,
        capacity_estimate=result.capacity_estimate,
        price_adjustment=args.price_adjustment,
    )


if __name__ == "__main__":
    main()
