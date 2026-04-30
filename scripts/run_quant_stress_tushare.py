"""基于多成本场景的策略压力测试脚本。"""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.archive import save_formatted_run
from quant_mvp.backtest import run_backtest
from quant_mvp.config import BacktestConfig
from quant_mvp.data import filter_bars_by_date, load_daily_bars
from quant_mvp.interpretation import explain_stress_best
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
    return [int(x.strip()) for x in text.split(",") if x.strip()]


def _parse_float_list(text: str) -> list[float]:
    return [float(x.strip()) for x in text.split(",") if x.strip()]


def _parse_str_list(text: str) -> list[str]:
    return [x.strip() for x in text.split(",") if x.strip()]


def _align_len(values: list[float], n: int) -> list[float]:
    if not values:
        raise ValueError("empty list")
    if len(values) == n:
        return values
    if len(values) == 1:
        return values * n
    raise ValueError(f"list length {len(values)} not compatible with target {n}")


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="在多成本场景下对量化策略做压力测试")
    p.add_argument("--start", default="2025-01-01")
    p.add_argument("--end", default="2026-03-19")
    p.add_argument("--token", default="")
    p.add_argument("--symbols", default="")
    p.add_argument("--symbols-file", default="", help="股票代码文件路径（每行一个 ts_code）")
    p.add_argument("--dynamic-universe", action="store_true")
    p.add_argument("--universe-size", type=int, default=20)
    p.add_argument("--dynamic-max-symbols", type=int, default=40)
    p.add_argument("--universe-date", default="")
    p.add_argument("--data-dir", default="data/quant_mvp/tushare_daily")
    p.add_argument("--price-adjustment", default="qfq", choices=["qfq", "hfq", "none"])
    p.add_argument("--benchmark", default="399300.SZ")

    p.add_argument("--lookbacks", default="10,20")
    p.add_argument("--top-n-list", default="6,8")
    p.add_argument("--max-weight-list", default="0.10,0.15")
    p.add_argument("--max-industry-weight-list", default="1.0,0.30")
    p.add_argument("--industry-dev-cap-list", default="1.0,0.10")
    p.add_argument("--rebalance-freq-list", default="weekly,monthly")

    p.add_argument("--fee-rates", default="0.0003,0.0005,0.0008")
    p.add_argument("--slippage-rates", default="0.0005,0.0010,0.0015")
    p.add_argument("--stamp-duties", default="0.0005,0.0005,0.0005")
    p.add_argument("--impact-coeffs", default="0.0,0.0005,0.0010")
    p.add_argument("--impact-power", type=float, default=1.2)
    p.add_argument("--impact-adv-lookback-days", type=int, default=20)
    p.add_argument("--impact-adv-exponent", type=float, default=0.5)
    p.add_argument("--impact-adv-scale", type=float, default=1.0)
    p.add_argument("--impact-max-multiplier", type=float, default=5.0)
    p.add_argument("--max-adv-participation", type=float, default=1.0)

    p.add_argument("--lot-size", type=int, default=100)
    p.add_argument("--max-turnover-per-rebalance", type=float, default=0.5)
    p.add_argument("--target-vol-annual", type=float, default=0.25)
    p.add_argument("--vol-lookback-days", type=int, default=20)
    p.add_argument("--min-exposure", type=float, default=0.2)
    p.add_argument("--max-exposure", type=float, default=1.0)
    p.add_argument("--drawdown-soft-threshold", type=float, default=-0.10)
    p.add_argument("--drawdown-soft-exposure", type=float, default=0.7)
    p.add_argument("--drawdown-hard-threshold", type=float, default=-0.20)
    p.add_argument("--drawdown-hard-exposure", type=float, default=0.4)
    p.add_argument("--enable-trend-filter", action="store_true")
    p.add_argument("--trend-ma-days", type=int, default=60)
    p.add_argument("--signal-mode", default="momentum", choices=["momentum", "mom_vol"])
    p.add_argument("--signal-vol-lookback-days", type=int, default=20)
    p.add_argument("--signal-vol-penalty", type=float, default=0.0)
    p.add_argument(
        "--objective",
        default="return_first",
        choices=["return_first", "balanced"],
        help="组合排序目标：return_first=收益优先，balanced=收益风险平衡",
    )
    p.add_argument("--enable-multifactor", action="store_true")
    p.add_argument("--skip-existing", action="store_true", help="跳过已有本地 CSV 的标的")
    p.add_argument("--signal-weight-momentum", type=float, default=1.0)
    p.add_argument("--factor-weight-fundamental", type=float, default=0.4)
    p.add_argument("--factor-weight-event", type=float, default=0.2)
    p.add_argument("--factor-weight-alternative", type=float, default=0.4)
    p.add_argument("--factor-weight-institutional", type=float, default=0.3)
    p.add_argument("--factor-weight-chip", type=float, default=0.2)
    p.add_argument("--multifactor-cache-dir", default="reports/quant_mvp/_mf_cache", help="多因子分数缓存目录")

    p.add_argument("--detail-out", default="reports/quant_mvp/stress_detail.csv")
    p.add_argument("--summary-out", default="reports/quant_mvp/stress_summary.csv")
    return p.parse_args()


def _resolve_symbols(token: str, args: argparse.Namespace) -> list[str]:
    if args.symbols.strip():
        return [x.strip() for x in args.symbols.split(",") if x.strip()]
    if args.symbols_file.strip():
        text = Path(args.symbols_file.strip()).read_text(encoding="utf-8")
        merged = text.replace("\n", ",").replace("\r", ",").replace("\t", ",")
        return [x.strip() for x in merged.split(",") if x.strip()]
    if args.dynamic_universe:
        return select_universe_symbols_dynamic(
            token=token,
            start_date=args.start,
            end_date=args.end,
            snapshot_size=args.universe_size,
            max_symbols=args.dynamic_max_symbols,
        )
    universe_date = args.universe_date.strip() or args.start
    return select_universe_symbols(token=token, trade_date=universe_date, max_symbols=args.universe_size)


def _robust_score(
    mean_sharpe: float,
    std_sharpe: float,
    mean_annual: float,
    min_annual: float,
    worst_dd: float,
    annual_spread: float,
    objective: str,
) -> float:
    if objective == "return_first":
        # 收益优先：强化平均年化收益，弱化稳健性惩罚。
        return (
            1.2 * mean_annual
            + 0.4 * mean_sharpe
            - 0.3 * std_sharpe
            + 0.2 * min_annual
            + 0.1 * worst_dd
            - 0.2 * annual_spread
        )
    return mean_sharpe - 0.7 * std_sharpe + 0.2 * min_annual + 0.1 * worst_dd - 0.3 * annual_spread


def main() -> None:
    args = _parse_args()
    token = args.token.strip() or get_tushare_token_from_env()
    if not token:
        raise ValueError("missing token. pass --token or set env TUSHARE_TOKEN")

    symbols = _resolve_symbols(token, args)
    if not symbols:
        raise ValueError("empty symbols")

    fetch_tushare_daily_to_csv(
        token=token,
        symbols=symbols,
        start_date=args.start,
        end_date=args.end,
        data_dir=args.data_dir,
        skip_existing=args.skip_existing,
        price_adjustment=args.price_adjustment,
    )
    bars = load_daily_bars(args.data_dir)
    bars = {k: v for k, v in bars.items() if k in set(symbols)}
    bars = filter_bars_by_date(bars, start_date=args.start, end_date=args.end)
    if not bars:
        raise ValueError("no bars loaded for selected symbols")

    # 信号缓存管理器：同一 lookback/signal_mode/trend_filter 组合只预计算一次
    cache_manager = SignalCacheManager(bars)

    industry_by_symbol = fetch_industry_map(token, symbols)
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
            bars_by_symbol=bars,
            start_date=args.start,
            end_date=args.end,
            snapshot_frequency="monthly",
            cache_dir=args.multifactor_cache_dir.strip() or None,
        )

    lookbacks = _parse_int_list(args.lookbacks)
    top_n_list = _parse_int_list(args.top_n_list)
    max_weight_list = _parse_float_list(args.max_weight_list)
    max_industry_weight_list = _parse_float_list(args.max_industry_weight_list)
    industry_dev_cap_list = _parse_float_list(args.industry_dev_cap_list)
    rebalance_freq_list = _parse_str_list(args.rebalance_freq_list)

    fee_rates = _parse_float_list(args.fee_rates)
    slippage_rates = _parse_float_list(args.slippage_rates)
    stamp_duties = _parse_float_list(args.stamp_duties)
    impact_coeffs = _parse_float_list(args.impact_coeffs)
    n_scenarios = max(len(fee_rates), len(slippage_rates), len(stamp_duties), len(impact_coeffs))
    fee_rates = _align_len(fee_rates, n_scenarios)
    slippage_rates = _align_len(slippage_rates, n_scenarios)
    stamp_duties = _align_len(stamp_duties, n_scenarios)
    impact_coeffs = _align_len(impact_coeffs, n_scenarios)

    detail_rows: list[dict[str, object]] = []
    combo_summary: dict[str, dict[str, object]] = {}

    for lookback in lookbacks:
        for top_n in top_n_list:
            for max_weight in max_weight_list:
                for max_industry_weight in max_industry_weight_list:
                    for industry_dev_cap in industry_dev_cap_list:
                        for rebalance_freq in rebalance_freq_list:
                            combo_key = (
                                f"lb={lookback}|topn={top_n}|mw={max_weight}|miw={max_industry_weight}|"
                                f"idc={industry_dev_cap}|rf={rebalance_freq}"
                            )
                            annuals: list[float] = []
                            sharpes: list[float] = []
                            dds: list[float] = []

                            for s_idx in range(n_scenarios):
                                cfg = BacktestConfig(
                                    lookback_days=lookback,
                                    top_n=top_n,
                                    max_weight_per_stock=max_weight,
                                    max_industry_weight=max_industry_weight,
                                    fee_rate=fee_rates[s_idx],
                                    slippage_rate=slippage_rates[s_idx],
                                    stamp_duty_rate=stamp_duties[s_idx],
                                    impact_coeff=impact_coeffs[s_idx],
                                    impact_power=args.impact_power,
                                    impact_adv_lookback_days=args.impact_adv_lookback_days,
                                    impact_adv_exponent=args.impact_adv_exponent,
                                    impact_adv_scale=args.impact_adv_scale,
                                    impact_max_multiplier=args.impact_max_multiplier,
                                    max_adv_participation=args.max_adv_participation,
                                    rebalance_frequency=rebalance_freq,
                                    lot_size=args.lot_size,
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
                                cache = cache_manager.get_cache(cfg)
                                res = run_backtest(
                                    bars,
                                    cfg,
                                    industry_by_symbol=industry_by_symbol,
                                    benchmark_industry_weights=benchmark_industry_weights,
                                    industry_dev_cap=industry_dev_cap,
                                    factor_scores_by_symbol=factor_scores_by_symbol,
                                    signal_cache=cache,
                                )
                                rep = res.report
                                annuals.append(rep.annual_return)
                                sharpes.append(rep.sharpe)
                                dds.append(rep.max_drawdown)
                                detail_rows.append(
                                    {
                                        "combo": combo_key,
                                        "scenario": s_idx + 1,
                                        "fee_rate": fee_rates[s_idx],
                                        "slippage_rate": slippage_rates[s_idx],
                                        "stamp_duty": stamp_duties[s_idx],
                                        "impact_coeff": impact_coeffs[s_idx],
                                        "impact_power": args.impact_power,
                                        "impact_adv_lookback_days": args.impact_adv_lookback_days,
                                        "impact_adv_exponent": args.impact_adv_exponent,
                                        "impact_adv_scale": args.impact_adv_scale,
                                        "impact_max_multiplier": args.impact_max_multiplier,
                                        "max_adv_participation": args.max_adv_participation,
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
                                        "factor_weight_institutional": args.factor_weight_institutional,
                                        "factor_weight_chip": args.factor_weight_chip,
                                        "lookback": lookback,
                                        "top_n": top_n,
                                        "max_weight": max_weight,
                                        "max_industry_weight": max_industry_weight,
                                        "industry_dev_cap": industry_dev_cap,
                                        "rebalance_freq": rebalance_freq,
                                        "annual_return": rep.annual_return,
                                        "max_drawdown": rep.max_drawdown,
                                        "sharpe": rep.sharpe,
                                        "turnover": rep.turnover,
                                    }
                                )

                            mean_annual = statistics.mean(annuals)
                            min_annual = min(annuals)
                            annual_spread = max(annuals) - min_annual
                            mean_sharpe = statistics.mean(sharpes)
                            std_sharpe = statistics.pstdev(sharpes) if len(sharpes) > 1 else 0.0
                            worst_dd = min(dds)
                            score = _robust_score(
                                mean_sharpe=mean_sharpe,
                                std_sharpe=std_sharpe,
                                mean_annual=mean_annual,
                                min_annual=min_annual,
                                worst_dd=worst_dd,
                                annual_spread=annual_spread,
                                objective=args.objective,
                            )

                            combo_summary[combo_key] = {
                                "combo": combo_key,
                                "lookback": lookback,
                                "top_n": top_n,
                                "max_weight": max_weight,
                                "max_industry_weight": max_industry_weight,
                                "industry_dev_cap": industry_dev_cap,
                                "rebalance_freq": rebalance_freq,
                                "signal_mode": args.signal_mode,
                                "signal_vol_lookback_days": args.signal_vol_lookback_days,
                                "signal_vol_penalty": args.signal_vol_penalty,
                                "enable_multifactor": args.enable_multifactor,
                                "signal_weight_momentum": args.signal_weight_momentum,
                                "factor_weight_fundamental": args.factor_weight_fundamental,
                                "factor_weight_event": args.factor_weight_event,
                                "factor_weight_alternative": args.factor_weight_alternative,
                                "factor_weight_institutional": args.factor_weight_institutional,
                                "factor_weight_chip": args.factor_weight_chip,
                                "scenarios": n_scenarios,
                                "mean_annual_return": mean_annual,
                                "min_annual_return": min_annual,
                                "annual_spread": annual_spread,
                                "mean_sharpe": mean_sharpe,
                                "std_sharpe": std_sharpe,
                                "worst_drawdown": worst_dd,
                                "robust_score": score,
                            }

    summary_rows = sorted(combo_summary.values(), key=lambda x: x["robust_score"], reverse=True)

    detail_out = Path(args.detail_out)
    detail_out.parent.mkdir(parents=True, exist_ok=True)
    with detail_out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(detail_rows[0].keys()))
        writer.writeheader()
        writer.writerows(detail_rows)

    summary_out = Path(args.summary_out)
    summary_out.parent.mkdir(parents=True, exist_ok=True)
    with summary_out.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(summary_rows[0].keys()))
        writer.writeheader()
        writer.writerows(summary_rows)

    best = summary_rows[0]
    interpretation = explain_stress_best(best)

    print("=== Quant Stress Test ===")
    print(f"Objective    : {args.objective}")
    print(f"Symbols      : {len(symbols)}")
    print(f"Scenarios    : {n_scenarios}")
    print(f"Param Combos : {len(summary_rows)}")
    print(f"Detail Out   : {detail_out}")
    print(f"Summary Out  : {summary_out}")
    print("Best Robust Combo:")
    print(
        f"  lookback={best['lookback']}, top_n={best['top_n']}, max_weight={best['max_weight']}, "
        f"max_industry_weight={best['max_industry_weight']}, industry_dev_cap={best['industry_dev_cap']}, "
        f"rebalance_freq={best['rebalance_freq']}"
    )
    print(
        f"  robust_score={best['robust_score']:.4f}, mean_sharpe={best['mean_sharpe']:.3f}, "
        f"std_sharpe={best['std_sharpe']:.3f}, min_annual={best['min_annual_return']:.2%}, "
        f"annual_spread={best['annual_spread']:.2%}, "
        f"worst_dd={best['worst_drawdown']:.2%}"
    )
    print("=== 结果解读 ===")
    for line in interpretation:
        print(f"- {line}")

    archive_paths = save_formatted_run(
        report_dir=summary_out.parent,
        run_prefix="stress_run",
        title="A股量化压力测试归档",
        summary={
            "symbols_count": len(symbols),
            "scenarios": n_scenarios,
            "param_combos": len(summary_rows),
            "best_robust_score": float(best["robust_score"]),
            "best_mean_sharpe": float(best["mean_sharpe"]),
            "best_worst_drawdown": float(best["worst_drawdown"]),
        },
        interpretation=interpretation,
        details={
            "objective": args.objective,
            "lookbacks": args.lookbacks,
            "top_n_list": args.top_n_list,
            "max_weight_list": args.max_weight_list,
            "max_industry_weight_list": args.max_industry_weight_list,
            "industry_dev_cap_list": args.industry_dev_cap_list,
            "rebalance_freq_list": args.rebalance_freq_list,
            "signal_mode": args.signal_mode,
            "signal_vol_lookback_days": args.signal_vol_lookback_days,
            "signal_vol_penalty": args.signal_vol_penalty,
            "enable_multifactor": args.enable_multifactor,
            "signal_weight_momentum": args.signal_weight_momentum,
            "factor_weight_fundamental": args.factor_weight_fundamental,
            "factor_weight_event": args.factor_weight_event,
            "factor_weight_alternative": args.factor_weight_alternative,
            "factor_weight_institutional": args.factor_weight_institutional,
            "factor_weight_chip": args.factor_weight_chip,
        },
        attachments={
            "stress_detail_csv": str(detail_out),
            "stress_summary_csv": str(summary_out),
        },
    )
    print(f"Archive MD  : {archive_paths['md']}")
    print(f"Archive JSON: {archive_paths['json']}")


if __name__ == "__main__":
    main()
