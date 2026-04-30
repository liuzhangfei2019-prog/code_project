"""基于 Tushare 数据执行 Walk-Forward 滚动验证。"""

from __future__ import annotations

import argparse
import csv
from datetime import date, datetime, timedelta
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.archive import save_formatted_run
from quant_mvp.backtest import run_backtest
from quant_mvp.config import BacktestConfig
from quant_mvp.data import filter_bars_by_date, load_daily_bars
from quant_mvp.interpretation import explain_walkforward
from quant_mvp.report import BacktestReport, build_report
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


def _parse_date(text: str) -> date:
    return datetime.strptime(text, "%Y-%m-%d").date()


def _add_months(d: date, months: int) -> date:
    year = d.year + (d.month - 1 + months) // 12
    month = (d.month - 1 + months) % 12 + 1
    return date(year, month, 1)


def _slice_bars(bars_by_symbol: dict[str, list], start_dt: date, end_dt: date) -> dict[str, list]:
    sliced: dict[str, list] = {}
    for symbol, bars in bars_by_symbol.items():
        chunk = [bar for bar in bars if start_dt <= bar.dt <= end_dt]
        if chunk:
            sliced[symbol] = chunk
    return sliced


def _slice_bars_with_warmup(
    bars_by_symbol: dict[str, list],
    start_dt: date,
    end_dt: date,
    warmup_days: int,
) -> dict[str, list]:
    """切片测试窗口，并向前补足信号预热期。"""

    warm_start = start_dt - timedelta(days=max(0, warmup_days))
    return _slice_bars(bars_by_symbol, warm_start, end_dt)


def _extract_subperiod_report(
    dates: list[date],
    equity_curve: list[float],
    start_dt: date,
) -> BacktestReport | None:
    """从含预热段的净值曲线中提取真实样本外区间报告。"""

    sub_dates: list[date] = []
    sub_equity: list[float] = []
    for i, dt in enumerate(dates):
        if dt >= start_dt:
            sub_dates.append(dt)
            sub_equity.append(equity_curve[i])
    if len(sub_dates) < 2:
        return None
    # 子区间无法精确还原成交额，这里只聚焦收益/回撤/夏普。
    return build_report(sub_dates, sub_equity, turnover_notional=0.0)


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="在 Tushare 数据上执行 Walk-Forward 回测")
    p.add_argument("--start", default="2021-01-01")
    p.add_argument("--end", default="2026-03-19")
    p.add_argument("--token", default="")
    p.add_argument("--symbols", default="")
    p.add_argument("--symbols-file", default="", help="股票代码文件路径（每行一个 ts_code）")
    p.add_argument("--dynamic-universe", action="store_true")
    p.add_argument("--universe-size", type=int, default=40)
    p.add_argument("--dynamic-max-symbols", type=int, default=80)
    p.add_argument("--universe-date", default="")
    p.add_argument("--data-dir", default="data/quant_mvp/tushare_daily")
    p.add_argument("--price-adjustment", default="qfq", choices=["qfq", "hfq", "none"])
    p.add_argument("--lookbacks", default="10,20,40")
    p.add_argument("--top-n-list", default="6,8,12")
    p.add_argument("--max-weight-list", default="0.10,0.15")
    p.add_argument("--max-industry-weight-list", default="1.0")
    p.add_argument("--industry-dev-cap-list", default="1.0")
    p.add_argument("--rebalance-freq-list", default="weekly,monthly")
    p.add_argument("--benchmark", default="399300.SZ")
    p.add_argument("--train-months", type=int, default=18)
    p.add_argument("--test-months", type=int, default=3)
    p.add_argument("--lot-size", type=int, default=100)
    p.add_argument("--stamp-duty", type=float, default=0.0005)
    p.add_argument("--impact-coeff", type=float, default=0.0)
    p.add_argument("--impact-power", type=float, default=1.2)
    p.add_argument("--impact-adv-lookback-days", type=int, default=20)
    p.add_argument("--impact-adv-exponent", type=float, default=0.5)
    p.add_argument("--impact-adv-scale", type=float, default=1.0)
    p.add_argument("--impact-max-multiplier", type=float, default=5.0)
    p.add_argument("--max-adv-participation", type=float, default=1.0)
    p.add_argument("--max-turnover-per-rebalance", type=float, default=0.5)
    p.add_argument("--target-vol-annual", type=float, default=0.0)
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
        help="训练窗选参目标：return_first=收益优先，balanced=收益风险平衡",
    )
    p.add_argument("--enable-multifactor", action="store_true")
    p.add_argument("--signal-weight-momentum", type=float, default=1.0)
    p.add_argument("--factor-weight-fundamental", type=float, default=0.4)
    p.add_argument("--factor-weight-event", type=float, default=0.2)
    p.add_argument("--factor-weight-alternative", type=float, default=0.4)
    p.add_argument("--factor-weight-institutional", type=float, default=0.3)
    p.add_argument("--factor-weight-chip", type=float, default=0.2)
    p.add_argument("--multifactor-cache-dir", default="reports/quant_mvp/_mf_cache", help="多因子分数缓存目录")
    p.add_argument("--skip-existing", action="store_true", help="跳过已有本地 CSV 的标的")
    p.add_argument("--out", default="reports/quant_mvp/walkforward_results.csv")
    p.add_argument(
        "--insufficient-data-ok",
        action="store_true",
        help="当无有效窗口时写入标记行而非抛出异常，便于流水线降级处理",
    )
    return p.parse_args()


def _train_score(report: BacktestReport, objective: str) -> tuple[float, float]:
    """训练窗参数评分。收益优先时先看年化，再看夏普。"""

    if objective == "return_first":
        return (report.annual_return, report.sharpe)
    return (report.sharpe, report.annual_return)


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
    bars_all = load_daily_bars(args.data_dir)
    bars_all = {k: v for k, v in bars_all.items() if k in set(symbols)}
    bars_all = filter_bars_by_date(bars_all, start_date=args.start, end_date=args.end)

    # 信号缓存管理器（按 bars 对象隔离，每组切片独立预热）
    train_cache_manager: SignalCacheManager | None = None
    test_cache_manager: SignalCacheManager | None = None

    lookbacks = _parse_int_list(args.lookbacks)
    top_n_list = _parse_int_list(args.top_n_list)
    max_weight_list = _parse_float_list(args.max_weight_list)
    max_industry_weight_list = _parse_float_list(args.max_industry_weight_list)
    rebalance_freq_list = _parse_str_list(args.rebalance_freq_list)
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
            bars_by_symbol=bars_all,
            start_date=args.start,
            end_date=args.end,
            snapshot_frequency="monthly",
            retries=3,
            retry_sleep_seconds=0.8,
            cache_dir=args.multifactor_cache_dir.strip() or None,
        )
        timeline = factor_scores_by_symbol.get("__timeline__", {}) if isinstance(factor_scores_by_symbol, dict) else {}
        if isinstance(timeline, dict):
            print(f"Multifactor snapshots: {len(timeline)}")

    start_dt = _parse_date(args.start)
    end_dt = _parse_date(args.end)

    windows = []
    anchor = start_dt.replace(day=1)
    while True:
        train_start = anchor
        train_end = _add_months(train_start, args.train_months)
        test_end = _add_months(train_end, args.test_months)
        if test_end > _add_months(end_dt.replace(day=1), 1):
            break
        windows.append((train_start, train_end, test_end))
        anchor = _add_months(anchor, args.test_months)

    rows = []
    oos_cum = 1.0

    for w_idx, (train_start, train_end, test_end) in enumerate(windows, start=1):
        train_bars = _slice_bars(bars_all, train_start, train_end)
        if not train_bars:
            continue

        best = None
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
                                    factor_weight_institutional=args.factor_weight_institutional,
                                    factor_weight_chip=args.factor_weight_chip,
                                )
                                try:
                                    # 按当前训练切片创建缓存（不同窗口共享相同 lookback 的配置可复用）
                                    train_cache = SignalCacheManager(train_bars).get_cache(cfg)
                                    train_res = run_backtest(
                                        train_bars,
                                        cfg,
                                        industry_by_symbol=industry_by_symbol,
                                        benchmark_industry_weights=benchmark_industry_weights,
                                        industry_dev_cap=industry_dev_cap,
                                        factor_scores_by_symbol=factor_scores_by_symbol,
                                        signal_cache=train_cache,
                                    )
                                except ValueError:
                                    continue
                                score = _train_score(train_res.report, args.objective)
                                if best is None or score > best["score"]:
                                    best = {
                                        "cfg": cfg,
                                        "score": score,
                                        "train": train_res,
                                        "industry_dev_cap": industry_dev_cap,
                                    }

        if best is None:
            continue

        # 样本外起点必须严格晚于训练终点，避免边界日数据泄漏。
        test_start_actual = train_end + timedelta(days=1)
        warmup_days = max(
            best["cfg"].lookback_days,
            best["cfg"].trend_ma_days if best["cfg"].enable_trend_filter else 0,
            best["cfg"].signal_vol_lookback_days if best["cfg"].signal_mode == "mom_vol" else 0,
        ) + 5
        test_bars = _slice_bars_with_warmup(
            bars_by_symbol=bars_all,
            start_dt=test_start_actual,
            end_dt=test_end,
            warmup_days=warmup_days,
        )
        if not test_bars:
            continue
        try:
            test_cache = SignalCacheManager(test_bars).get_cache(best["cfg"])
            test_res = run_backtest(
                test_bars,
                best["cfg"],
                industry_by_symbol=industry_by_symbol,
                benchmark_industry_weights=benchmark_industry_weights,
                industry_dev_cap=best.get("industry_dev_cap", 1.0),
                factor_scores_by_symbol=factor_scores_by_symbol,
                signal_cache=test_cache,
            )
        except ValueError:
            continue

        sub_report = _extract_subperiod_report(test_res.dates, test_res.equity_curve, test_start_actual)
        if sub_report is None:
            continue
        oos_ret = sub_report.total_return
        oos_cum *= 1.0 + oos_ret
        rows.append(
            {
                "window": w_idx,
                "train_start": train_start.isoformat(),
                "train_end": train_end.isoformat(),
                "test_start": test_start_actual.isoformat(),
                "test_end": test_end.isoformat(),
                "lookback": best["cfg"].lookback_days,
                "top_n": best["cfg"].top_n,
                "max_weight": best["cfg"].max_weight_per_stock,
                "max_industry_weight": best["cfg"].max_industry_weight,
                "industry_dev_cap": best.get("industry_dev_cap", 1.0),
                "rebalance_freq": best["cfg"].rebalance_frequency,
                "train_sharpe": best["train"].report.sharpe,
                "train_annual_return": best["train"].report.annual_return,
                "oos_total_return": oos_ret,
                "oos_annual_return": sub_report.annual_return,
                "oos_max_drawdown": sub_report.max_drawdown,
                "oos_sharpe": sub_report.sharpe,
                "oos_cum_return": oos_cum - 1.0,
                "target_vol_annual": best["cfg"].target_vol_annual,
                "vol_lookback_days": best["cfg"].vol_lookback_days,
                "min_exposure": best["cfg"].min_exposure,
                "max_exposure": best["cfg"].max_exposure,
                "drawdown_soft_threshold": best["cfg"].drawdown_soft_threshold,
                "drawdown_soft_exposure": best["cfg"].drawdown_soft_exposure,
                "drawdown_hard_threshold": best["cfg"].drawdown_hard_threshold,
                "drawdown_hard_exposure": best["cfg"].drawdown_hard_exposure,
                "impact_coeff": best["cfg"].impact_coeff,
                "impact_power": best["cfg"].impact_power,
                "impact_adv_lookback_days": best["cfg"].impact_adv_lookback_days,
                "impact_adv_exponent": best["cfg"].impact_adv_exponent,
                "impact_adv_scale": best["cfg"].impact_adv_scale,
                "impact_max_multiplier": best["cfg"].impact_max_multiplier,
                "max_adv_participation": best["cfg"].max_adv_participation,
                "enable_trend_filter": best["cfg"].enable_trend_filter,
                "trend_ma_days": best["cfg"].trend_ma_days,
                "signal_mode": best["cfg"].signal_mode,
                "signal_vol_lookback_days": best["cfg"].signal_vol_lookback_days,
                "signal_vol_penalty": best["cfg"].signal_vol_penalty,
                "enable_multifactor": best["cfg"].enable_multifactor,
                "signal_weight_momentum": best["cfg"].signal_weight_momentum,
                "factor_weight_fundamental": best["cfg"].factor_weight_fundamental,
                "factor_weight_event": best["cfg"].factor_weight_event,
                "factor_weight_alternative": best["cfg"].factor_weight_alternative,
                "factor_weight_institutional": best["cfg"].factor_weight_institutional,
                "factor_weight_chip": best["cfg"].factor_weight_chip,
            }
        )

    if not rows:
        if args.insufficient_data_ok:
            # 短样本场景：写入标记行，流水线可降级处理
            out_path = Path(args.out)
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with out_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=["window", "status", "reason"])
                writer.writeheader()
                writer.writerow({"window": 0, "status": "insufficient_data", "reason": "no_valid_windows"})
            print("=== Quant MVP Walk-Forward ===")
            print("Status    : insufficient_data (no valid windows)")
            print(f"Output    : {out_path}")
            print("Note: Pipeline will treat this as WARN (degraded) rather than FAIL.")
            return
        raise ValueError("no valid walk-forward windows")

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)

    interpretation = explain_walkforward(rows)

    print("=== Quant MVP Walk-Forward ===")
    print(f"Objective   : {args.objective}")
    print(f"Symbols     : {len(symbols)}")
    print(f"Windows     : {len(rows)}")
    print(f"Output      : {out_path}")
    print(f"OOS Cum Ret : {rows[-1]['oos_cum_return']:.2%}")
    print("=== 结果解读 ===")
    for line in interpretation:
        print(f"- {line}")

    archive_paths = save_formatted_run(
        report_dir=out_path.parent,
        run_prefix="walkforward_run",
        title="A股量化 Walk-Forward 归档",
        summary={
            "symbols_count": len(symbols),
            "windows": len(rows),
            "oos_cum_return": float(rows[-1]["oos_cum_return"]),
            "avg_oos_return": sum(float(r["oos_total_return"]) for r in rows) / len(rows),
        },
        interpretation=interpretation,
        details={
            "objective": args.objective,
            "train_months": args.train_months,
            "test_months": args.test_months,
            "lookbacks": args.lookbacks,
            "top_n_list": args.top_n_list,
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
        attachments={"walkforward_csv": str(out_path)},
    )
    print(f"Archive MD  : {archive_paths['md']}")
    print(f"Archive JSON: {archive_paths['json']}")


if __name__ == "__main__":
    main()
