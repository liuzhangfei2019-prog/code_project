"""A股量化自动调参流程（Tushare 版）。

流程：
1) 生成候选参数（全样本回测筛选）
2) 对候选做样本外滚动评估
3) 做多成本压力评估
4) 产出最优参数文件 + 归档报告
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.archive import build_run_id, save_formatted_run
from quant_mvp.backtest import run_backtest
from quant_mvp.config import BacktestConfig
from quant_mvp.data import filter_bars_by_date, load_daily_bars
from quant_mvp.interpretation import explain_backtest
from quant_mvp.param_stability import analyze_param_stability
from quant_mvp.report import BacktestReport, build_report
from quant_mvp.signal_cache import SignalCacheManager
from quant_mvp.tushare_data import (
    build_multifactor_scores,
    fetch_benchmark_industry_weights,
    fetch_industry_map,
    fetch_tushare_daily_to_csv,
    get_tushare_token_from_env,
    select_exchange_symbols,
    select_universe_symbols,
    select_universe_symbols_dynamic,
)


@dataclass(slots=True)
class Candidate:
    """候选参数与评估结果。"""

    lookback: int
    top_n: int
    max_weight: float
    max_industry_weight: float
    industry_dev_cap: float
    rebalance_freq: str
    signal_mode: str
    signal_vol_lookback_days: int
    signal_vol_penalty: float
    in_sample_sharpe: float
    in_sample_annual: float
    in_sample_max_dd: float
    oos_cum_return: float
    oos_window_count: int
    oos_win_rate: float
    oos_avg_sharpe: float
    oos_worst_dd: float
    oos_avg_turnover: float
    stress_mean_sharpe: float
    stress_std_sharpe: float
    stress_worst_dd: float
    stress_avg_turnover: float
    final_score: float


def _append_auto_tune_history(report_dir: Path, row: dict[str, object]) -> Path:
    """追加落盘自动调参历史，便于跨批次对比。"""

    history_path = report_dir / "auto_tune_eval_history.csv"
    exists = history_path.exists()
    fieldnames = [
        "run_id",
        "generated_at",
        "objective",
        "multifactor_enabled",
        "selected_snapshot_frequency",
        "publish_mode",
        "period_start",
        "period_end",
        "symbols_count",
        "candidate_total",
        "candidate_eval_count",
        "best_final_score",
        "best_oos_cum_return",
        "best_oos_window_count",
        "best_oos_win_rate",
        "best_oos_avg_sharpe",
        "best_oos_worst_dd",
        "best_stress_mean_sharpe",
        "best_stress_std_sharpe",
        "best_stress_worst_dd",
    ]
    if exists:
        with history_path.open("r", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            rows = list(reader)
        header = rows[0] if rows else []
        if header != fieldnames:
            migrated: list[dict[str, object]] = []
            for r in rows[1:]:
                rec: dict[str, object] = {k: "" for k in fieldnames}
                for i, col in enumerate(header):
                    if i < len(r) and col in rec:
                        rec[col] = r[i]
                migrated.append(rec)
            with history_path.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                for rec in migrated:
                    writer.writerow(rec)
    with history_path.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not exists:
            writer.writeheader()
        writer.writerow({k: row.get(k, "") for k in fieldnames})
    return history_path


def _parse_int_list(text: str) -> list[int]:
    vals = [int(x.strip()) for x in text.split(",") if x.strip()]
    if not vals:
        raise ValueError("empty int list")
    return vals


def _parse_float_list(text: str) -> list[float]:
    vals = [float(x.strip()) for x in text.split(",") if x.strip()]
    if not vals:
        raise ValueError("empty float list")
    return vals


def _parse_str_list(text: str) -> list[str]:
    vals = [x.strip() for x in text.split(",") if x.strip()]
    if not vals:
        raise ValueError("empty str list")
    return vals


def _align_scenario_values(values: list[float], target_len: int, name: str) -> list[float]:
    """将场景参数长度对齐，禁止隐式截断。"""

    if target_len <= 0:
        raise ValueError("target_len must be > 0")
    if len(values) == target_len:
        return values
    if len(values) == 1:
        return values * target_len
    raise ValueError(f"{name} length={len(values)} does not match scenario length={target_len}")


def _parse_date(text: str) -> date:
    return datetime.strptime(text, "%Y-%m-%d").date()


def _snapshot_dates_from_bars(
    bars_by_symbol: dict[str, list],
    start_dt: date,
    end_dt: date,
    frequency: str,
) -> list[date]:
    """从行情中提取区间内快照时点（每月或每季度首个交易日）。"""

    freq = frequency.strip().lower()
    if freq not in {"monthly", "quarterly"}:
        raise ValueError("snapshot frequency must be 'monthly' or 'quarterly'")
    all_dates = sorted({bar.dt for bars in bars_by_symbol.values() for bar in bars if start_dt <= bar.dt <= end_dt})
    out: list[date] = []
    seen: set[tuple[int, int]] = set()
    for dt in all_dates:
        if freq == "monthly":
            key = (dt.year, dt.month)
        else:
            quarter = (dt.month - 1) // 3 + 1
            key = (dt.year, quarter)
        if key in seen:
            continue
        seen.add(key)
        out.append(dt)
    return out


def _build_multifactor_timeline(
    *,
    token: str,
    symbols: list[str],
    bars_by_symbol: dict[str, list],
    start_dt: date,
    end_dt: date,
    snapshot_frequency: str,
    retries: int,
    retry_sleep_seconds: float,
    cache_dir: str | None = None,
) -> dict[str, object]:
    """构建多因子时间线，供回测在调仓日按日期取分。"""

    timeline: dict[str, dict[str, dict[str, float]]] = {}
    snap_dates = _snapshot_dates_from_bars(
        bars_by_symbol=bars_by_symbol,
        start_dt=start_dt,
        end_dt=end_dt,
        frequency=snapshot_frequency,
    )
    for dt in snap_dates:
        scores = build_multifactor_scores(
            token=token,
            symbols=symbols,
            bars_by_symbol=bars_by_symbol,
            asof_date=dt.isoformat(),
            retries=retries,
            retry_sleep_seconds=retry_sleep_seconds,
            cache_dir=cache_dir,
        )
        timeline[dt.isoformat()] = scores
    return {"__timeline__": timeline}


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
    """切片测试窗口并附带预热区，供均线/波动等信号使用。"""

    warm_start = start_dt - timedelta(days=max(0, warmup_days))
    return _slice_bars(bars_by_symbol, warm_start, end_dt)


def _extract_subperiod_report(
    dates: list[date],
    equity_curve: list[float],
    start_dt: date,
) -> BacktestReport | None:
    """从含预热净值曲线提取真正样本外区间报告。"""

    sub_dates: list[date] = []
    sub_equity: list[float] = []
    for i, dt in enumerate(dates):
        if dt >= start_dt:
            sub_dates.append(dt)
            sub_equity.append(equity_curve[i])
    if len(sub_dates) < 2:
        return None
    return build_report(sub_dates, sub_equity, turnover_notional=0.0)


def _make_config(args: argparse.Namespace, combo: dict[str, object]) -> BacktestConfig:
    # 统一由组合字典构建配置，避免各阶段参数漂移。
    return BacktestConfig(
        lookback_days=int(combo["lookback"]),
        top_n=int(combo["top_n"]),
        max_weight_per_stock=float(combo["max_weight"]),
        max_industry_weight=float(combo["max_industry_weight"]),
        rebalance_frequency=str(combo["rebalance_freq"]),
        signal_mode=str(combo["signal_mode"]),
        signal_vol_lookback_days=int(combo["signal_vol_lookback_days"]),
        signal_vol_penalty=float(combo["signal_vol_penalty"]),
        enable_multifactor=args.enable_multifactor,
        signal_weight_momentum=args.signal_weight_momentum,
        factor_weight_fundamental=args.factor_weight_fundamental,
        factor_weight_event=args.factor_weight_event,
        factor_weight_alternative=args.factor_weight_alternative,
        factor_weight_institutional=args.factor_weight_institutional,
        factor_weight_chip=args.factor_weight_chip,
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
    )


def _score_candidate(
    *,
    oos_cum_return: float,
    oos_avg_sharpe: float,
    oos_win_rate: float,
    oos_worst_dd: float,
    oos_avg_turnover: float,
    stress_mean_sharpe: float,
    stress_std_sharpe: float,
    stress_worst_dd: float,
    stress_avg_turnover: float,
    turnover_target: float,
    turnover_penalty: float,
    win_rate_target: float,
    win_rate_penalty: float,
    objective: str,
) -> float:
    """综合打分：高收益/高效率加分，回撤与不稳定性扣分。"""

    dd_penalty = abs(min(0.0, oos_worst_dd)) + abs(min(0.0, stress_worst_dd))
    oos_turnover_excess = max(0.0, oos_avg_turnover - turnover_target)
    stress_turnover_excess = max(0.0, stress_avg_turnover - turnover_target)
    turnover_cost = oos_turnover_excess + 0.5 * stress_turnover_excess
    win_rate_shortfall = max(0.0, win_rate_target - oos_win_rate)
    win_rate_edge = oos_win_rate - 0.5
    if objective == "return_first":
        # 收益优先：提升样本外累计收益权重，适度放松稳定性惩罚。
        return (
            1.8 * oos_cum_return
            + 0.20 * oos_avg_sharpe
            + 0.30 * win_rate_edge
            + 0.15 * stress_mean_sharpe
            - 0.25 * stress_std_sharpe
            - 0.35 * dd_penalty
            - turnover_penalty * turnover_cost
            - win_rate_penalty * win_rate_shortfall
        )
    # 平衡模式：沿用原有稳健权重。
    return (
        1.0 * oos_cum_return
        + 0.35 * oos_avg_sharpe
        + 0.45 * win_rate_edge
        + 0.25 * stress_mean_sharpe
        - 0.45 * stress_std_sharpe
        - 0.60 * dd_penalty
        - 1.25 * turnover_penalty * turnover_cost
        - 1.5 * win_rate_penalty * win_rate_shortfall
    )


def _seed_sort_key(row: dict[str, object], objective: str) -> tuple[float, float]:
    """阶段1候选排序键。收益优先时先看年化，再看夏普。"""

    annual = float(row["in_sample_annual"])
    sharpe = float(row["in_sample_sharpe"])
    if objective == "return_first":
        return (annual, sharpe)
    return (sharpe, annual)


def _evaluate_candidates(
    *,
    args: argparse.Namespace,
    bars_by_symbol: dict[str, list],
    cache_manager: SignalCacheManager,
    factor_scores_by_symbol: dict[str, object] | None,
    industry_by_symbol: dict[str, str],
    benchmark_industry_weights: dict[str, float],
) -> dict[str, object]:
    """执行阶段1+阶段2评估，并返回最优候选与回测结果。"""
    stage1_start = time.perf_counter()

    lookbacks = _parse_int_list(args.lookbacks)
    top_n_list = _parse_int_list(args.top_n_list)
    max_weight_list = _parse_float_list(args.max_weight_list)
    max_industry_weight_list = _parse_float_list(args.max_industry_weight_list)
    industry_dev_cap_list = _parse_float_list(args.industry_dev_cap_list)
    rebalance_freq_list = _parse_str_list(args.rebalance_freq_list)
    signal_mode_list = _parse_str_list(args.signal_mode_list)
    signal_vol_lookback_list = _parse_int_list(args.signal_vol_lookback_list)
    signal_vol_penalty_list = _parse_float_list(args.signal_vol_penalty_list)

    start_dt = _parse_date(args.start)
    end_dt = _parse_date(args.end)
    windows: list[tuple[date, date, date, date]] = []
    anchor = start_dt.replace(day=1)
    while True:
        train_start = anchor
        train_end = _add_months(train_start, args.train_months)
        test_start = train_end
        test_end = _add_months(test_start, args.test_months)
        if test_end > _add_months(end_dt.replace(day=1), 1):
            break
        windows.append((train_start, train_end, test_start, test_end))
        anchor = _add_months(anchor, args.test_months)

    if not windows:
        raise ValueError("no valid rolling windows under current start/end/train/test settings")

    calibration_start, calibration_end = windows[0][0], windows[0][1]
    calibration_bars = _slice_bars(bars_by_symbol, calibration_start, calibration_end)
    if not calibration_bars:
        raise ValueError("calibration window has no bars")

    print("=== Auto Tune: 阶段1 候选筛选（仅训练窗） ===")
    combos: list[dict[str, object]] = []
    for lb in lookbacks:
        for top_n in top_n_list:
            for mw in max_weight_list:
                for miw in max_industry_weight_list:
                    for idc in industry_dev_cap_list:
                        for rf in rebalance_freq_list:
                            for signal_mode in signal_mode_list:
                                for signal_lb in signal_vol_lookback_list:
                                    for signal_penalty in signal_vol_penalty_list:
                                        combo = {
                                            "lookback": lb,
                                            "top_n": top_n,
                                            "max_weight": mw,
                                            "max_industry_weight": miw,
                                            "industry_dev_cap": idc,
                                            "rebalance_freq": rf,
                                            "signal_mode": signal_mode,
                                            "signal_vol_lookback_days": signal_lb,
                                            "signal_vol_penalty": signal_penalty,
                                        }
                                        cfg = _make_config(args, combo)
                                        try:
                                            cal_cache = SignalCacheManager(calibration_bars).get_cache(cfg)
                                            res = run_backtest(
                                                calibration_bars,
                                                cfg,
                                                industry_by_symbol=industry_by_symbol,
                                                benchmark_industry_weights=benchmark_industry_weights,
                                                industry_dev_cap=idc,
                                                factor_scores_by_symbol=factor_scores_by_symbol,
                                                signal_cache=cal_cache,
                                            )
                                        except ValueError:
                                            continue
                                        combo["in_sample_sharpe"] = res.report.sharpe
                                        combo["in_sample_annual"] = res.report.annual_return
                                        combo["in_sample_max_dd"] = res.report.max_drawdown
                                        combos.append(combo)

    if not combos:
        raise ValueError("no valid candidate combos")

    combos.sort(key=lambda x: _seed_sort_key(x, args.objective), reverse=True)
    top_k = min(args.top_k, len(combos))
    candidates_seed = combos[:top_k]
    print(f"候选总数: {len(combos)}, 二阶段数量: {top_k}")
    stage1_elapsed = time.perf_counter() - stage1_start

    fee_rates = _parse_float_list(args.fee_rates)
    slippage_rates = _parse_float_list(args.slippage_rates)
    stamp_duties = _parse_float_list(args.stamp_duties)
    impact_coeffs = _parse_float_list(args.impact_coeffs)
    n_scenarios = max(len(fee_rates), len(slippage_rates), len(stamp_duties), len(impact_coeffs))
    fee_rates = _align_scenario_values(fee_rates, n_scenarios, "fee_rates")
    slippage_rates = _align_scenario_values(slippage_rates, n_scenarios, "slippage_rates")
    stamp_duties = _align_scenario_values(stamp_duties, n_scenarios, "stamp_duties")
    impact_coeffs = _align_scenario_values(impact_coeffs, n_scenarios, "impact_coeffs")

    print("=== Auto Tune: 阶段2 滚动样本外 + 压力评估 ===")
    stage2_start = time.perf_counter()
    # 缓存窗口切片和回测结果，减少多组合下的重复计算。
    window_slice_cache: dict[tuple[date, date, int], dict[str, list]] = {}
    oos_backtest_cache: dict[tuple[date, date, int, float, tuple[tuple[str, object], ...]], object] = {}
    stress_backtest_cache: dict[tuple[int, float, tuple[tuple[str, object], ...]], object] = {}
    oos_cache_hits = 0
    oos_cache_misses = 0
    stress_cache_hits = 0
    stress_cache_misses = 0
    evaluated: list[Candidate] = []
    for combo in candidates_seed:
        cfg = _make_config(args, combo)
        cfg_key = tuple(sorted(asdict(cfg).items()))

        oos_returns: list[float] = []
        oos_sharpes: list[float] = []
        oos_dds: list[float] = []
        oos_turnovers: list[float] = []
        oos_cum = 1.0
        for _, _, test_start, test_end in windows:
            warmup_days = max(
                cfg.lookback_days,
                cfg.trend_ma_days if cfg.enable_trend_filter else 0,
                cfg.signal_vol_lookback_days if cfg.signal_mode == "mom_vol" else 0,
            ) + 5
            slice_key = (test_start, test_end, warmup_days)
            test_bars = window_slice_cache.get(slice_key)
            if test_bars is None:
                test_bars = _slice_bars_with_warmup(
                    bars_by_symbol=bars_by_symbol,
                    start_dt=test_start,
                    end_dt=test_end,
                    warmup_days=warmup_days,
                )
                window_slice_cache[slice_key] = test_bars
            if not test_bars:
                continue
            try:
                idc = float(combo["industry_dev_cap"])
                oos_key = (test_start, test_end, warmup_days, idc, cfg_key)
                res = oos_backtest_cache.get(oos_key)
                if res is None:
                    oos_cache_misses += 1
                    oos_signal_cache = cache_manager.get_cache(cfg)
                    res = run_backtest(
                        test_bars,
                        cfg,
                        industry_by_symbol=industry_by_symbol,
                        benchmark_industry_weights=benchmark_industry_weights,
                        industry_dev_cap=idc,
                        factor_scores_by_symbol=factor_scores_by_symbol,
                        signal_cache=oos_signal_cache,
                    )
                    oos_backtest_cache[oos_key] = res
                else:
                    oos_cache_hits += 1
            except ValueError:
                continue
            sub_report = _extract_subperiod_report(res.dates, res.equity_curve, test_start)
            if sub_report is None:
                continue
            oos_returns.append(sub_report.total_return)
            oos_sharpes.append(sub_report.sharpe)
            oos_dds.append(sub_report.max_drawdown)
            oos_turnovers.append(res.report.turnover)
            oos_cum *= 1.0 + sub_report.total_return

        if not oos_returns:
            continue

        wins = sum(1 for x in oos_returns if x > 0)
        oos_win_rate = wins / len(oos_returns)
        oos_avg_sharpe = statistics.mean(oos_sharpes)
        oos_worst_dd = min(oos_dds)
        oos_avg_turnover = statistics.mean(oos_turnovers) if oos_turnovers else 0.0
        oos_cum_return = oos_cum - 1.0

        if oos_win_rate < float(args.min_oos_win_rate):
            continue
        if oos_avg_turnover > float(args.max_acceptable_turnover):
            continue
        if float(combo["in_sample_annual"]) < float(args.min_in_sample_annual):
            continue
        if float(combo["in_sample_sharpe"]) < float(args.min_in_sample_sharpe):
            continue

        if oos_win_rate >= 1.0 and len(oos_returns) >= 2:
            print(f"  [WARN] OOS胜率100%（{len(oos_returns)}窗口），结果可能不可靠")
        if oos_avg_sharpe > 2.5:
            print(f"  [WARN] OOS平均夏普{oos_avg_sharpe:.2f}异常高，请审查样本区间代表性")
        if len(oos_returns) < 3:
            print(f"  [WARN] OOS窗口仅{len(oos_returns)}个，统计置信度不足")

        stress_sharpes: list[float] = []
        stress_dds: list[float] = []
        stress_turnovers: list[float] = []
        for i in range(n_scenarios):
            stress_cfg = BacktestConfig(
                lookback_days=cfg.lookback_days,
                top_n=cfg.top_n,
                max_weight_per_stock=cfg.max_weight_per_stock,
                max_industry_weight=cfg.max_industry_weight,
                rebalance_frequency=cfg.rebalance_frequency,
                signal_mode=cfg.signal_mode,
                signal_vol_lookback_days=cfg.signal_vol_lookback_days,
                signal_vol_penalty=cfg.signal_vol_penalty,
                fee_rate=fee_rates[i],
                slippage_rate=slippage_rates[i],
                stamp_duty_rate=stamp_duties[i],
                impact_coeff=impact_coeffs[i],
                impact_power=cfg.impact_power,
                impact_adv_lookback_days=cfg.impact_adv_lookback_days,
                impact_adv_exponent=cfg.impact_adv_exponent,
                impact_adv_scale=cfg.impact_adv_scale,
                impact_max_multiplier=cfg.impact_max_multiplier,
                max_adv_participation=cfg.max_adv_participation,
                lot_size=cfg.lot_size,
                max_turnover_per_rebalance=cfg.max_turnover_per_rebalance,
                target_vol_annual=cfg.target_vol_annual,
                vol_lookback_days=cfg.vol_lookback_days,
                min_exposure=cfg.min_exposure,
                max_exposure=cfg.max_exposure,
                drawdown_soft_threshold=cfg.drawdown_soft_threshold,
                drawdown_soft_exposure=cfg.drawdown_soft_exposure,
                drawdown_hard_threshold=cfg.drawdown_hard_threshold,
                drawdown_hard_exposure=cfg.drawdown_hard_exposure,
                enable_trend_filter=cfg.enable_trend_filter,
                trend_ma_days=cfg.trend_ma_days,
                enable_multifactor=cfg.enable_multifactor,
                signal_weight_momentum=cfg.signal_weight_momentum,
                factor_weight_fundamental=cfg.factor_weight_fundamental,
                factor_weight_event=cfg.factor_weight_event,
                factor_weight_alternative=cfg.factor_weight_alternative,
            )
            try:
                idc = float(combo["industry_dev_cap"])
                stress_cfg_key = tuple(sorted(asdict(stress_cfg).items()))
                stress_key = (i, idc, stress_cfg_key)
                stress_res = stress_backtest_cache.get(stress_key)
                if stress_res is None:
                    stress_cache_misses += 1
                    stress_signal_cache = cache_manager.get_cache(stress_cfg)
                    stress_res = run_backtest(
                        bars_by_symbol,
                        stress_cfg,
                        industry_by_symbol=industry_by_symbol,
                        benchmark_industry_weights=benchmark_industry_weights,
                        industry_dev_cap=idc,
                        factor_scores_by_symbol=factor_scores_by_symbol,
                        signal_cache=stress_signal_cache,
                    )
                    stress_backtest_cache[stress_key] = stress_res
                else:
                    stress_cache_hits += 1
            except ValueError:
                continue
            stress_sharpes.append(stress_res.report.sharpe)
            stress_dds.append(stress_res.report.max_drawdown)
            stress_turnovers.append(stress_res.report.turnover)

        if not stress_sharpes:
            continue

        stress_mean_sharpe = statistics.mean(stress_sharpes)
        stress_std_sharpe = statistics.pstdev(stress_sharpes) if len(stress_sharpes) > 1 else 0.0
        stress_worst_dd = min(stress_dds)
        stress_avg_turnover = statistics.mean(stress_turnovers) if stress_turnovers else 0.0

        final_score = _score_candidate(
            oos_cum_return=oos_cum_return,
            oos_avg_sharpe=oos_avg_sharpe,
            oos_win_rate=oos_win_rate,
            oos_worst_dd=oos_worst_dd,
            oos_avg_turnover=oos_avg_turnover,
            stress_mean_sharpe=stress_mean_sharpe,
            stress_std_sharpe=stress_std_sharpe,
            stress_worst_dd=stress_worst_dd,
            stress_avg_turnover=stress_avg_turnover,
            turnover_target=float(args.turnover_target),
            turnover_penalty=float(args.turnover_penalty),
            win_rate_target=float(args.win_rate_target),
            win_rate_penalty=float(args.win_rate_penalty),
            objective=args.objective,
        )

        evaluated.append(
            Candidate(
                lookback=int(combo["lookback"]),
                top_n=int(combo["top_n"]),
                max_weight=float(combo["max_weight"]),
                max_industry_weight=float(combo["max_industry_weight"]),
                industry_dev_cap=float(combo["industry_dev_cap"]),
                rebalance_freq=str(combo["rebalance_freq"]),
                signal_mode=str(combo["signal_mode"]),
                signal_vol_lookback_days=int(combo["signal_vol_lookback_days"]),
                signal_vol_penalty=float(combo["signal_vol_penalty"]),
                in_sample_sharpe=float(combo["in_sample_sharpe"]),
                in_sample_annual=float(combo["in_sample_annual"]),
                in_sample_max_dd=float(combo["in_sample_max_dd"]),
                oos_cum_return=oos_cum_return,
                oos_window_count=len(oos_returns),
                oos_win_rate=oos_win_rate,
                oos_avg_sharpe=oos_avg_sharpe,
                oos_worst_dd=oos_worst_dd,
                oos_avg_turnover=oos_avg_turnover,
                stress_mean_sharpe=stress_mean_sharpe,
                stress_std_sharpe=stress_std_sharpe,
                stress_worst_dd=stress_worst_dd,
                stress_avg_turnover=stress_avg_turnover,
                final_score=final_score,
            )
        )

    if not evaluated:
        raise ValueError("no evaluated candidates")

    stage2_elapsed = time.perf_counter() - stage2_start
    print(
        f"性能统计: stage1={stage1_elapsed:.2f}s, stage2={stage2_elapsed:.2f}s, "
        f"oos_cache(hit/miss)={oos_cache_hits}/{oos_cache_misses}, "
        f"stress_cache(hit/miss)={stress_cache_hits}/{stress_cache_misses}"
    )

    evaluated.sort(key=lambda x: x.final_score, reverse=True)
    best = evaluated[0]
    best_cfg = BacktestConfig(
        lookback_days=best.lookback,
        top_n=best.top_n,
        max_weight_per_stock=best.max_weight,
        max_industry_weight=best.max_industry_weight,
        rebalance_frequency=best.rebalance_freq,
        signal_mode=best.signal_mode,
        signal_vol_lookback_days=best.signal_vol_lookback_days,
        signal_vol_penalty=best.signal_vol_penalty,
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
        enable_multifactor=args.enable_multifactor,
        signal_weight_momentum=args.signal_weight_momentum,
        factor_weight_fundamental=args.factor_weight_fundamental,
        factor_weight_event=args.factor_weight_event,
        factor_weight_alternative=args.factor_weight_alternative,
        factor_weight_institutional=args.factor_weight_institutional,
        factor_weight_chip=args.factor_weight_chip,
    )
    best_run = run_backtest(
        bars_by_symbol,
        best_cfg,
        industry_by_symbol=industry_by_symbol,
        benchmark_industry_weights=benchmark_industry_weights,
        industry_dev_cap=best.industry_dev_cap,
        factor_scores_by_symbol=factor_scores_by_symbol,
        signal_cache=cache_manager.get_cache(best_cfg),
    )
    interpretation = explain_backtest(best_run.report)

    return {
        "combos": combos,
        "evaluated": evaluated,
        "best": best,
        "best_cfg": best_cfg,
        "best_run": best_run,
        "interpretation": interpretation,
    }


def _resolve_symbols(token: str, args: argparse.Namespace) -> list[str]:
    if args.symbols.strip():
        return [x.strip() for x in args.symbols.split(",") if x.strip()]
    if args.symbols_file.strip():
        text = Path(args.symbols_file).read_text(encoding="utf-8")
        merged = text.replace("\n", ",").replace("\r", ",").replace("\t", ",")
        return [x.strip() for x in merged.split(",") if x.strip()]
    if args.all_sz:
        return select_exchange_symbols(token=token, suffix=".SZ", list_status="L")
    if args.dynamic_universe:
        return select_universe_symbols_dynamic(
            token=token,
            start_date=args.start,
            end_date=args.end,
            snapshot_size=args.universe_size,
            max_symbols=args.dynamic_max_symbols,
            min_list_days=args.min_list_days,
            min_price=args.min_price,
            min_amount=args.min_amount,
            min_turnover_rate=args.min_turnover,
        )
    return select_universe_symbols(
        token=token,
        trade_date=args.universe_date.strip() or args.start,
        max_symbols=args.universe_size,
        min_list_days=args.min_list_days,
        min_price=args.min_price,
        min_amount=args.min_amount,
        min_turnover_rate=args.min_turnover,
    )


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="自动调参：网格候选 + 样本外 + 压力评估")
    p.add_argument("--start", default="2020-01-01")
    p.add_argument("--end", default="2026-03-27")
    p.add_argument("--token", default="")
    p.add_argument("--symbols", default="")
    p.add_argument("--symbols-file", default="")
    p.add_argument("--all-sz", action="store_true")
    p.add_argument("--dynamic-universe", action="store_true")
    p.add_argument("--universe-size", type=int, default=40)
    p.add_argument("--dynamic-max-symbols", type=int, default=200)
    p.add_argument("--universe-date", default="")
    p.add_argument("--min-list-days", type=int, default=180)
    p.add_argument("--min-price", type=float, default=3.0)
    p.add_argument("--min-amount", type=float, default=80000.0)
    p.add_argument("--min-turnover", type=float, default=0.5)

    p.add_argument("--lookbacks", default="10,20,40")
    p.add_argument("--top-n-list", default="6,8,12")
    p.add_argument("--max-weight-list", default="0.10,0.15")
    p.add_argument("--max-industry-weight-list", default="1.0,0.30")
    p.add_argument("--industry-dev-cap-list", default="1.0,0.10")
    p.add_argument("--rebalance-freq-list", default="weekly,monthly")
    p.add_argument("--signal-mode-list", default="momentum,mom_vol")
    p.add_argument("--signal-vol-lookback-list", default="10,20")
    p.add_argument("--signal-vol-penalty-list", default="0.0,0.5,1.0")
    p.add_argument("--top-k", type=int, default=8, help="进入二阶段评估的候选数量")
    p.add_argument(
        "--objective",
        default="return_first",
        choices=["return_first", "balanced"],
        help="优化目标：return_first=收益优先，balanced=收益风险平衡",
    )

    p.add_argument("--benchmark", default="399300.SZ")
    p.add_argument("--train-months", type=int, default=12)
    p.add_argument("--test-months", type=int, default=3)

    p.add_argument("--fee-rates", default="0.0003,0.0005,0.0008")
    p.add_argument("--slippage-rates", default="0.0005,0.0010,0.0015")
    p.add_argument("--stamp-duties", default="0.0005,0.0005,0.0005")
    p.add_argument("--impact-coeffs", default="0.0,0.0005,0.0010")

    p.add_argument("--lot-size", type=int, default=100)
    p.add_argument("--stamp-duty", type=float, default=0.0005)
    p.add_argument("--impact-coeff", type=float, default=0.0005)
    p.add_argument("--impact-power", type=float, default=1.2)
    p.add_argument("--impact-adv-lookback-days", type=int, default=20)
    p.add_argument("--impact-adv-exponent", type=float, default=0.5)
    p.add_argument("--impact-adv-scale", type=float, default=1.0)
    p.add_argument("--impact-max-multiplier", type=float, default=5.0)
    p.add_argument("--max-adv-participation", type=float, default=0.2)
    p.add_argument("--max-turnover-per-rebalance", type=float, default=0.35)
    p.add_argument("--min-oos-win-rate", type=float, default=0.45, help="候选允许的最小样本外胜率")
    p.add_argument("--min-in-sample-annual", type=float, default=0.0, help="候选允许的最小样本内年化收益")
    p.add_argument("--min-in-sample-sharpe", type=float, default=0.0, help="候选允许的最小样本内夏普")
    p.add_argument("--win-rate-target", type=float, default=0.52, help="调参评分中的胜率目标")
    p.add_argument("--win-rate-penalty", type=float, default=0.60, help="胜率低于目标时的惩罚系数")
    p.add_argument("--turnover-target", type=float, default=12.0, help="调参评分的年化换手目标值")
    p.add_argument("--turnover-penalty", type=float, default=0.05, help="换手超标惩罚系数")
    p.add_argument("--max-acceptable-turnover", type=float, default=18.0, help="候选允许的最大平均样本外换手")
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
    p.add_argument("--enable-multifactor", action="store_true")
    p.add_argument(
        "--multifactor-snapshot-frequency",
        default="monthly",
        choices=["monthly", "quarterly", "auto"],
        help="多因子快照频率：monthly=每月首个交易日，quarterly=每季度首个交易日，auto=两者评估后自动选优",
    )
    p.add_argument("--signal-weight-momentum", type=float, default=1.0)
    p.add_argument("--factor-weight-fundamental", type=float, default=0.4)
    p.add_argument("--factor-weight-event", type=float, default=0.2)
    p.add_argument("--factor-weight-alternative", type=float, default=0.4)
    p.add_argument("--factor-weight-institutional", type=float, default=0.3)
    p.add_argument("--factor-weight-chip", type=float, default=0.2)
    p.add_argument("--multifactor-cache-dir", default="reports/quant_mvp/_mf_cache", help="多因子分数缓存目录")

    p.add_argument("--data-dir", default="data/quant_mvp/tushare_daily")
    p.add_argument("--price-adjustment", default="qfq", choices=["qfq", "hfq", "none"])
    p.add_argument("--report-dir", default="reports/quant_mvp")
    p.add_argument(
        "--latest-mode",
        default="auto",
        choices=["auto", "production", "experiment"],
        help="latest 参数发布模式：production 写入 latest；experiment 写入 latest_experiment；auto 按样本窗口自动判断",
    )
    p.add_argument("--skip-existing", action="store_true")
    p.add_argument("--download-retries", type=int, default=3)
    p.add_argument("--retry-sleep", type=float, default=0.8)
    return p.parse_args()


def main() -> None:
    args = _parse_args()
    token = args.token.strip() or get_tushare_token_from_env()
    if not token:
        raise ValueError("missing token. pass --token or set env TUSHARE_TOKEN")

    symbols = _resolve_symbols(token, args)
    if not symbols:
        raise ValueError("resolved symbols is empty")

    fetch_tushare_daily_to_csv(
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
    bars_by_symbol = load_daily_bars(args.data_dir)
    selected = set(symbols)
    bars_by_symbol = {k: v for k, v in bars_by_symbol.items() if k in selected}
    bars_by_symbol = filter_bars_by_date(bars_by_symbol, start_date=args.start, end_date=args.end)
    if not bars_by_symbol:
        raise ValueError("no bars loaded for selected symbols")

    # 信号缓存管理器：同一 lookback/signal_mode/trend_filter 组合只预计算一次
    cache_manager = SignalCacheManager(bars_by_symbol)

    industry_by_symbol = fetch_industry_map(token, symbols)
    benchmark_industry_weights = fetch_benchmark_industry_weights(
        token=token,
        index_code=args.benchmark,
        snapshot_date=args.universe_date.strip() or args.start,
    )
    selected_snapshot_frequency = "disabled"
    frequency_compare: dict[str, float] = {}
    if args.enable_multifactor and args.multifactor_snapshot_frequency == "auto":
        timeline_by_freq: dict[str, dict[str, object]] = {}
        for freq in ("monthly", "quarterly"):
            timeline_payload = _build_multifactor_timeline(
                token=token,
                symbols=symbols,
                bars_by_symbol=bars_by_symbol,
                start_dt=_parse_date(args.start),
                end_dt=_parse_date(args.end),
                snapshot_frequency=freq,
                retries=args.download_retries,
                retry_sleep_seconds=args.retry_sleep,
                cache_dir=args.multifactor_cache_dir.strip() or None,
            )
            timeline = timeline_payload.get("__timeline__", {})
            if isinstance(timeline, dict):
                print(f"{freq.capitalize()} factor snapshots: {len(timeline)}")
            timeline_by_freq[freq] = timeline_payload

        packs: dict[str, dict[str, object]] = {}
        for freq, scores in timeline_by_freq.items():
            print(f"=== Auto Snapshot 评估: {freq} ===")
            packs[freq] = _evaluate_candidates(
                args=args,
                bars_by_symbol=bars_by_symbol,
                cache_manager=cache_manager,
                factor_scores_by_symbol=scores,
                industry_by_symbol=industry_by_symbol,
                benchmark_industry_weights=benchmark_industry_weights,
            )
            best_obj = packs[freq]["best"]
            assert isinstance(best_obj, Candidate)
            frequency_compare[freq] = best_obj.final_score
            print(f"  {freq} best_final_score={best_obj.final_score:.4f}")

        selected_snapshot_frequency = max(frequency_compare, key=frequency_compare.get)
        print(f"Auto snapshot selected: {selected_snapshot_frequency}")
        selected_pack = packs[selected_snapshot_frequency]
        factor_scores_by_symbol = timeline_by_freq[selected_snapshot_frequency]
    else:
        factor_scores_by_symbol: dict[str, object] | None = None
        if args.enable_multifactor:
            selected_snapshot_frequency = args.multifactor_snapshot_frequency
            factor_scores_by_symbol = _build_multifactor_timeline(
                token=token,
                symbols=symbols,
                bars_by_symbol=bars_by_symbol,
                start_dt=_parse_date(args.start),
                end_dt=_parse_date(args.end),
                snapshot_frequency=selected_snapshot_frequency,
                retries=args.download_retries,
                retry_sleep_seconds=args.retry_sleep,
                cache_dir=args.multifactor_cache_dir.strip() or None,
            )
            timeline = factor_scores_by_symbol.get("__timeline__", {}) if isinstance(factor_scores_by_symbol, dict) else {}
            if isinstance(timeline, dict):
                print(f"{selected_snapshot_frequency.capitalize()} factor snapshots: {len(timeline)}")
        selected_pack = _evaluate_candidates(
            args=args,
            bars_by_symbol=bars_by_symbol,
            cache_manager=cache_manager,
            factor_scores_by_symbol=factor_scores_by_symbol,
            industry_by_symbol=industry_by_symbol,
            benchmark_industry_weights=benchmark_industry_weights,
        )

    combos = selected_pack["combos"]
    evaluated = selected_pack["evaluated"]
    best = selected_pack["best"]
    best_cfg = selected_pack["best_cfg"]
    best_run = selected_pack["best_run"]
    interpretation = selected_pack["interpretation"]
    assert isinstance(best, Candidate)
    assert isinstance(best_cfg, BacktestConfig)
    assert isinstance(best_run.report, BacktestReport)

    run_id = build_run_id()
    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)

    candidate_csv = report_dir / f"auto_tune_candidates_{run_id}.csv"
    with candidate_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(asdict(evaluated[0]).keys()))
        writer.writeheader()
        for row in evaluated:
            writer.writerow(asdict(row))

    params_payload = {
        "run_id": run_id,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "period": {"start": args.start, "end": args.end},
        "symbols_count": len(symbols),
        "objective": args.objective,
        "selected_snapshot_frequency": selected_snapshot_frequency,
        "snapshot_frequency_compare": frequency_compare,
        "best_params": {
            "lookback": best.lookback,
            "top_n": best.top_n,
            "max_weight": best.max_weight,
            "max_industry_weight": best.max_industry_weight,
            "industry_dev_cap": best.industry_dev_cap,
            "rebalance_freq": best.rebalance_freq,
            "signal_mode": best.signal_mode,
            "signal_vol_lookback_days": best.signal_vol_lookback_days,
            "signal_vol_penalty": best.signal_vol_penalty,
            "max_turnover_per_rebalance": best_cfg.max_turnover_per_rebalance,
            "target_vol_annual": best_cfg.target_vol_annual,
            "vol_lookback_days": best_cfg.vol_lookback_days,
            "min_exposure": best_cfg.min_exposure,
            "max_exposure": best_cfg.max_exposure,
            "drawdown_soft_threshold": best_cfg.drawdown_soft_threshold,
            "drawdown_soft_exposure": best_cfg.drawdown_soft_exposure,
            "drawdown_hard_threshold": best_cfg.drawdown_hard_threshold,
            "drawdown_hard_exposure": best_cfg.drawdown_hard_exposure,
            "enable_multifactor": best_cfg.enable_multifactor,
            "signal_weight_momentum": best_cfg.signal_weight_momentum,
            "factor_weight_fundamental": best_cfg.factor_weight_fundamental,
            "factor_weight_event": best_cfg.factor_weight_event,
            "factor_weight_alternative": best_cfg.factor_weight_alternative,
            "factor_weight_institutional": best_cfg.factor_weight_institutional,
            "factor_weight_chip": best_cfg.factor_weight_chip,
        },
        "best_score": best.final_score,
        "best_metrics": asdict(best),
        "engine_config": asdict(best_cfg),
    }

    # ── 参数稳定性分析 ───────────────────────────────────────────────────────
    stability_payload: dict[str, object] = {}
    try:
        center_params = {
            "lookback": best.lookback,
            "top_n": best.top_n,
            "max_weight": best.max_weight,
            "max_industry_weight": best.max_industry_weight,
            "rebalance_freq": best.rebalance_freq,
        }
        stability = analyze_param_stability(
            bars_by_symbol,
            center_params=center_params,
            center_sharpe=best_run.report.sharpe,
            industry_by_symbol=industry_by_symbol,
            industry_dev_cap=best.industry_dev_cap,
            factor_scores_by_symbol=factor_scores_by_symbol if args.enable_multifactor else None,
        )
        stability_payload = {
            "stability_score": stability.stability_score,
            "is_stable": stability.is_stable,
            "verdict": stability.verdict,
            "mean_sharpe": stability.mean_sharpe,
            "std_sharpe": stability.std_sharpe,
            "sharpe_drop_ratio": stability.sharpe_drop_ratio,
            "neighbor_count": len(stability.neighbors),
        }
        print(f"参数稳定性: score={stability.stability_score:.2f}, stable={stability.is_stable}, verdict={stability.verdict}")
    except Exception as exc:
        print(f"[WARN] 参数稳定性分析失败: {exc}")
        stability_payload = {"status": "error", "reason": str(exc)}
    params_payload["param_stability"] = stability_payload

    best_json = report_dir / f"auto_tune_best_params_{run_id}.json"
    best_json.write_text(json.dumps(params_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    period_days = (_parse_date(args.end) - _parse_date(args.start)).days + 1
    auto_experiment = period_days < 365 or best.oos_window_count < 3
    if args.latest_mode == "production":
        publish_mode = "production"
    elif args.latest_mode == "experiment":
        publish_mode = "experiment"
    else:
        publish_mode = "experiment" if auto_experiment else "production"
    params_payload["publish_mode"] = publish_mode
    params_payload["publish_reason"] = (
        "manual_production"
        if args.latest_mode == "production"
        else "manual_experiment"
        if args.latest_mode == "experiment"
        else "auto_experiment_short_period_or_low_oos_windows"
        if auto_experiment
        else "auto_production"
    )
    best_json.write_text(json.dumps(params_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_json = (
        report_dir / "auto_tune_best_params_latest.json"
        if publish_mode == "production"
        else report_dir / "auto_tune_best_params_latest_experiment.json"
    )
    latest_json.write_text(json.dumps(params_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    archive_paths = save_formatted_run(
        report_dir=report_dir,
        run_prefix="auto_tune_run",
        title="A股量化自动调参归档",
        run_id=run_id,
        summary={
            "period_start": args.start,
            "period_end": args.end,
            "objective": args.objective,
            "multifactor_enabled": args.enable_multifactor,
            "selected_snapshot_frequency": selected_snapshot_frequency,
            "publish_mode": publish_mode,
            "symbols_count": len(symbols),
            "candidate_total": len(combos),
            "candidate_eval_count": len(evaluated),
            "best_final_score": best.final_score,
            "best_oos_cum_return": best.oos_cum_return,
            "best_oos_window_count": best.oos_window_count,
            "best_stress_mean_sharpe": best.stress_mean_sharpe,
            "best_stress_worst_dd": best.stress_worst_dd,
        },
        interpretation=interpretation,
        details={
            "objective": args.objective,
            "selected_snapshot_frequency": selected_snapshot_frequency,
            "publish_mode": publish_mode,
            "publish_reason": str(params_payload.get("publish_reason", "")),
            "best_lookback": best.lookback,
            "best_top_n": best.top_n,
            "best_max_weight": best.max_weight,
            "best_max_industry_weight": best.max_industry_weight,
            "best_industry_dev_cap": best.industry_dev_cap,
            "best_rebalance_freq": best.rebalance_freq,
            "best_signal_mode": best.signal_mode,
            "best_signal_vol_lookback_days": best.signal_vol_lookback_days,
            "best_signal_vol_penalty": best.signal_vol_penalty,
            "snapshot_frequency_compare": json.dumps(frequency_compare, ensure_ascii=False),
        },
        attachments={
            "candidates_csv": str(candidate_csv),
            "best_params_json": str(best_json),
            "published_params_json": str(latest_json),
        },
    )

    history_path = _append_auto_tune_history(
        report_dir=report_dir,
        row={
            "run_id": run_id,
            "generated_at": params_payload["generated_at"],
            "objective": args.objective,
            "multifactor_enabled": int(bool(args.enable_multifactor)),
            "selected_snapshot_frequency": selected_snapshot_frequency,
            "publish_mode": publish_mode,
            "period_start": args.start,
            "period_end": args.end,
            "symbols_count": len(symbols),
            "candidate_total": len(combos),
            "candidate_eval_count": len(evaluated),
            "best_final_score": best.final_score,
            "best_oos_cum_return": best.oos_cum_return,
            "best_oos_window_count": best.oos_window_count,
            "best_oos_win_rate": best.oos_win_rate,
            "best_oos_avg_sharpe": best.oos_avg_sharpe,
            "best_oos_worst_dd": best.oos_worst_dd,
            "best_stress_mean_sharpe": best.stress_mean_sharpe,
            "best_stress_std_sharpe": best.stress_std_sharpe,
            "best_stress_worst_dd": best.stress_worst_dd,
        },
    )

    print("=== Auto Tune 完成 ===")
    print(f"优化目标      : {args.objective}")
    print(f"快照频率      : {selected_snapshot_frequency}")
    print(f"发布模式      : {publish_mode}")
    if frequency_compare:
        print(f"频率对比分数  : {frequency_compare}")
    print(f"候选总数      : {len(combos)}")
    print(f"评估候选数    : {len(evaluated)}")
    print(f"最优分数      : {best.final_score:.4f}")
    print(
        "最优参数      : "
        f"lookback={best.lookback}, top_n={best.top_n}, max_weight={best.max_weight}, "
        f"max_industry_weight={best.max_industry_weight}, industry_dev_cap={best.industry_dev_cap}, "
        f"rebalance_freq={best.rebalance_freq}, signal_mode={best.signal_mode}, "
        f"signal_vol_lb={best.signal_vol_lookback_days}, signal_vol_penalty={best.signal_vol_penalty}"
    )
    print(f"候选明细      : {candidate_csv}")
    print(f"参数文件      : {best_json}")
    print(f"发布参数文件  : {latest_json}")
    print(f"历史记录      : {history_path}")
    print(f"归档MD        : {archive_paths['md']}")
    print(f"归档JSON      : {archive_paths['json']}")


if __name__ == "__main__":
    main()
