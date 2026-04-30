"""基于 Tushare 数据执行参数网格搜索。"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.archive import save_formatted_run
from quant_mvp.backtest import run_backtest
from quant_mvp.config import BacktestConfig
from quant_mvp.data import load_daily_bars
from quant_mvp.interpretation import explain_grid_best
from quant_mvp.signal_cache import SignalCacheManager
from quant_mvp.tushare_data import (
    build_multifactor_timeline,
    build_multifactor_scores,
    fetch_benchmark_industry_weights,
    fetch_industry_map,
    fetch_tushare_daily_to_csv,
    get_tushare_token_from_env,
    select_universe_symbols,
    select_universe_symbols_dynamic,
)


def _parse_int_list(text: str) -> list[int]:
    values = [int(x.strip()) for x in text.split(",") if x.strip()]
    if not values:
        raise ValueError("empty int list")
    return values


def _parse_float_list(text: str) -> list[float]:
    values = [float(x.strip()) for x in text.split(",") if x.strip()]
    if not values:
        raise ValueError("empty float list")
    return values


def _parse_str_list(text: str) -> list[str]:
    values = [x.strip() for x in text.split(",") if x.strip()]
    if not values:
        raise ValueError("empty str list")
    return values


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="在 Tushare 数据上执行量化参数网格搜索")
    parser.add_argument("--start", default="2023-01-01")
    parser.add_argument("--end", default="2026-03-19")
    parser.add_argument("--token", default="")
    parser.add_argument("--symbols", default="")
    parser.add_argument("--universe-size", type=int, default=40)
    parser.add_argument("--universe-date", default="", help="股票池快照日，默认使用 --start")
    parser.add_argument("--dynamic-universe", action="store_true")
    parser.add_argument("--dynamic-max-symbols", type=int, default=80)
    parser.add_argument("--lookbacks", default="10,20,40")
    parser.add_argument("--top-n-list", default="6,8,12")
    parser.add_argument("--max-weight-list", default="0.10,0.15")
    parser.add_argument("--rebalance-freq-list", default="weekly")
    parser.add_argument("--max-industry-weight-list", default="1.0")
    parser.add_argument("--industry-dev-cap-list", default="1.0")
    parser.add_argument("--benchmark", default="399300.SZ")
    parser.add_argument("--lot-size", type=int, default=100)
    parser.add_argument("--stamp-duty", type=float, default=0.0005)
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
    parser.add_argument("--enable-trend-filter", action="store_true")
    parser.add_argument("--trend-ma-days", type=int, default=60)
    parser.add_argument("--signal-mode", default="momentum", choices=["momentum", "mom_vol"])
    parser.add_argument("--signal-vol-lookback-days", type=int, default=20)
    parser.add_argument("--signal-vol-penalty", type=float, default=0.0)
    parser.add_argument(
        "--objective",
        default="return_first",
        choices=["return_first", "balanced"],
        help="排序目标：return_first=收益优先，balanced=收益风险平衡",
    )
    parser.add_argument("--enable-multifactor", action="store_true")
    parser.add_argument("--signal-weight-momentum", type=float, default=1.0)
    parser.add_argument("--factor-weight-fundamental", type=float, default=0.4)
    parser.add_argument("--factor-weight-event", type=float, default=0.2)
    parser.add_argument("--factor-weight-alternative", type=float, default=0.4)
    parser.add_argument("--data-dir", default="data/quant_mvp/tushare_daily")
    parser.add_argument("--price-adjustment", default="qfq", choices=["qfq", "hfq", "none"])
    parser.add_argument("--out", default="reports/quant_mvp/grid_results.csv")
    return parser.parse_args()


def _grid_sort_key(row: dict[str, float | int | str], objective: str) -> tuple[float, float]:
    """网格结果排序键。收益优先时先按年化收益，再按夏普。"""

    annual = float(row["annual_return"])
    sharpe = float(row["sharpe"])
    if objective == "return_first":
        return (annual, sharpe)
    return (sharpe, annual)


def main() -> None:
    args = _parse_args()
    token = args.token.strip() or get_tushare_token_from_env()
    if not token:
        raise ValueError("missing token. pass --token or set env TUSHARE_TOKEN")

    if args.symbols.strip():
        symbols = [x.strip() for x in args.symbols.split(",") if x.strip()]
    else:
        if args.dynamic_universe:
            symbols = select_universe_symbols_dynamic(
                token=token,
                start_date=args.start,
                end_date=args.end,
                snapshot_size=args.universe_size,
                max_symbols=args.dynamic_max_symbols,
            )
        else:
            universe_date = args.universe_date.strip() or args.start
            symbols = select_universe_symbols(token=token, trade_date=universe_date, max_symbols=args.universe_size)
    if not symbols:
        raise ValueError("empty symbols; provide --symbols or relax auto-universe filters")

    fetch_tushare_daily_to_csv(
        token=token,
        symbols=symbols,
        start_date=args.start,
        end_date=args.end,
        data_dir=args.data_dir,
        price_adjustment=args.price_adjustment,
    )
    bars_by_symbol = load_daily_bars(args.data_dir)

    # ── 信号缓存管理器：按 lookback/signal_mode/trend_filter 去重复用 ──────────
    # 同一行情数据 + 同一信号参数组合只预计算一次，节省网格搜索时间
    cache_manager = SignalCacheManager(bars_by_symbol)

    lookbacks = _parse_int_list(args.lookbacks)
    top_n_list = _parse_int_list(args.top_n_list)
    max_weight_list = _parse_float_list(args.max_weight_list)
    rebalance_freq_list = _parse_str_list(args.rebalance_freq_list)
    max_industry_weight_list = _parse_float_list(args.max_industry_weight_list)
    industry_by_symbol = fetch_industry_map(token, symbols)
    industry_dev_cap_list = _parse_float_list(args.industry_dev_cap_list)
    benchmark_industry_weights = fetch_benchmark_industry_weights(
        token=token,
        index_code=args.benchmark,
        snapshot_date=args.universe_date.strip() or args.start,
    )
    factor_scores_by_symbol: dict[str, dict[str, float]] | None = None
    if args.enable_multifactor:
        factor_scores_by_symbol = build_multifactor_timeline(
            token=token,
            symbols=symbols,
            bars_by_symbol=bars_by_symbol,
            start_date=args.start,
            end_date=args.end,
            snapshot_frequency="monthly",
        )

    rows = []
    for lookback in lookbacks:
        for top_n in top_n_list:
            for max_weight in max_weight_list:
                for rebalance_freq in rebalance_freq_list:
                    for max_industry_weight in max_industry_weight_list:
                        for industry_dev_cap in industry_dev_cap_list:
                            cfg = BacktestConfig(
                                lookback_days=lookback,
                                top_n=top_n,
                                max_weight_per_stock=max_weight,
                                max_industry_weight=max_industry_weight,
                                rebalance_frequency=rebalance_freq,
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
                            )
                            # 从缓存管理器获取该参数组合的缓存（已预热则复用）
                            cache = cache_manager.get_cache(cfg)
                            result = run_backtest(
                                bars_by_symbol,
                                cfg,
                                industry_by_symbol=industry_by_symbol,
                                benchmark_industry_weights=benchmark_industry_weights,
                                industry_dev_cap=industry_dev_cap,
                                factor_scores_by_symbol=factor_scores_by_symbol,
                                signal_cache=cache,
                            )
                            rep = result.report
                            rows.append(
                                {
                                    "lookback": lookback,
                                    "top_n": top_n,
                                    "max_weight": max_weight,
                                    "max_industry_weight": max_industry_weight,
                                    "industry_dev_cap": industry_dev_cap,
                                    "rebalance_freq": rebalance_freq,
                                    "total_return": rep.total_return,
                                    "annual_return": rep.annual_return,
                                    "max_drawdown": rep.max_drawdown,
                                    "sharpe": rep.sharpe,
                                    "turnover": rep.turnover,
                                    "lot_size": args.lot_size,
                                    "stamp_duty": args.stamp_duty,
                                    "impact_coeff": args.impact_coeff,
                                    "impact_power": args.impact_power,
                                    "impact_adv_lookback_days": args.impact_adv_lookback_days,
                                    "impact_adv_exponent": args.impact_adv_exponent,
                                    "impact_adv_scale": args.impact_adv_scale,
                                    "impact_max_multiplier": args.impact_max_multiplier,
                                    "max_adv_participation": args.max_adv_participation,
                                    "max_turnover_per_rebalance": args.max_turnover_per_rebalance,
                                    "target_vol_annual": args.target_vol_annual,
                                    "vol_lookback_days": args.vol_lookback_days,
                                    "min_exposure": args.min_exposure,
                                    "max_exposure": args.max_exposure,
                                    "drawdown_soft_threshold": args.drawdown_soft_threshold,
                                    "drawdown_soft_exposure": args.drawdown_soft_exposure,
                                    "drawdown_hard_threshold": args.drawdown_hard_threshold,
                                    "drawdown_hard_exposure": args.drawdown_hard_exposure,
                                    "enable_trend_filter": args.enable_trend_filter,
                                    "trend_ma_days": args.trend_ma_days,
                                    "signal_mode": args.signal_mode,
                                    "signal_vol_lookback_days": args.signal_vol_lookback_days,
                                    "signal_vol_penalty": args.signal_vol_penalty,
                                    "enable_multifactor": args.enable_multifactor,
                                    "signal_weight_momentum": args.signal_weight_momentum,
                                    "factor_weight_fundamental": args.factor_weight_fundamental,
                                    "factor_weight_event": args.factor_weight_event,
                                    "factor_weight_alternative": args.factor_weight_alternative,
                                }
                            )

    rows.sort(key=lambda x: _grid_sort_key(x, args.objective), reverse=True)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    best = rows[0]
    interpretation = explain_grid_best(best)

    print("=== Quant MVP Grid Search ===")
    print(f"Objective   : {args.objective}")
    print(f"Symbols     : {len(symbols)}")
    print(f"Combos      : {len(rows)}")
    print(f"Output      : {out_path}")
    print("Best Params :")
    print(
        "  "
        f"lookback={best['lookback']}, top_n={best['top_n']}, max_weight={best['max_weight']}, "
        f"max_industry_weight={best['max_industry_weight']}, industry_dev_cap={best['industry_dev_cap']}, "
        f"rebalance_freq={best['rebalance_freq']}"
    )
    print(f"  sharpe={best['sharpe']:.3f}, annual_return={best['annual_return']:.2%}, max_dd={best['max_drawdown']:.2%}")
    print("=== 结果解读 ===")
    for line in interpretation:
        print(f"- {line}")

    archive_paths = save_formatted_run(
        report_dir=out_path.parent,
        run_prefix="grid_run",
        title="A股量化网格搜索归档",
        summary={
            "symbols_count": len(symbols),
            "combos": len(rows),
            "best_sharpe": float(best["sharpe"]),
            "best_annual_return": float(best["annual_return"]),
            "best_max_drawdown": float(best["max_drawdown"]),
        },
        interpretation=interpretation,
        details={
            "objective": args.objective,
            "best_lookback": best["lookback"],
            "best_top_n": best["top_n"],
            "best_max_weight": best["max_weight"],
            "best_max_industry_weight": best["max_industry_weight"],
            "best_industry_dev_cap": best["industry_dev_cap"],
            "best_rebalance_freq": best["rebalance_freq"],
            "signal_mode": args.signal_mode,
            "signal_vol_lookback_days": args.signal_vol_lookback_days,
            "signal_vol_penalty": args.signal_vol_penalty,
            "enable_multifactor": args.enable_multifactor,
            "signal_weight_momentum": args.signal_weight_momentum,
            "factor_weight_fundamental": args.factor_weight_fundamental,
            "factor_weight_event": args.factor_weight_event,
            "factor_weight_alternative": args.factor_weight_alternative,
        },
        attachments={"grid_csv": str(out_path)},
    )
    print(f"Archive MD  : {archive_paths['md']}")
    print(f"Archive JSON: {archive_paths['json']}")


if __name__ == "__main__":
    main()
