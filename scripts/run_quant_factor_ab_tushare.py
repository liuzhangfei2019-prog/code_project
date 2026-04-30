"""多因子 AB 对比脚本（Tushare 版）。

用途：
1) 使用同一组参数和数据，比较增强版另类因子 vs 旧版另类因子；
2) 输出结构化 JSON/MD/CSV，便于横向复核。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import time
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.archive import build_run_id, save_formatted_run
from quant_mvp.backtest import run_backtest
from quant_mvp.config import BacktestConfig
from quant_mvp.data import load_daily_bars
from quant_mvp.signal_cache import SignalCacheManager
from quant_mvp.tushare_data import (
    build_multifactor_scores,
    fetch_benchmark_industry_weights,
    fetch_industry_map,
    fetch_tushare_daily_to_csv,
    get_tushare_token_from_env,
)


def _parse_date(text: str) -> date:
    return datetime.strptime(text, "%Y-%m-%d").date()


def _snapshot_dates_from_bars(
    bars_by_symbol: dict[str, list],
    start_dt: date,
    end_dt: date,
    frequency: str,
) -> list[date]:
    """根据频率提取快照日期。"""

    freq = frequency.strip().lower()
    if freq not in {"monthly", "quarterly"}:
        raise ValueError("snapshot frequency must be monthly or quarterly")
    all_dates = sorted({bar.dt for bars in bars_by_symbol.values() for bar in bars if start_dt <= bar.dt <= end_dt})
    seen: set[tuple[int, int]] = set()
    out: list[date] = []
    for dt in all_dates:
        if freq == "monthly":
            key = (dt.year, dt.month)
        else:
            key = (dt.year, (dt.month - 1) // 3 + 1)
        if key in seen:
            continue
        seen.add(key)
        out.append(dt)
    return out


def _build_timeline(
    *,
    token: str,
    symbols: list[str],
    bars_by_symbol: dict[str, list],
    start_dt: date,
    end_dt: date,
    snapshot_frequency: str,
    retries: int,
    retry_sleep_seconds: float,
    use_enhanced_alternative: bool,
    checkpoint_file: Path | None = None,
    factor_cache_dir: Path | None = None,
    snapshot_cache_dir: Path | None = None,
    snapshot_cache_prefix: str = "",
    wait_next_hour_on_limit: bool = True,
) -> dict[str, object]:
    """构建时间线多因子，供回测按调仓日读取。"""

    dates = _snapshot_dates_from_bars(bars_by_symbol, start_dt, end_dt, snapshot_frequency)
    timeline: dict[str, dict[str, dict[str, float]]] = {}
    if checkpoint_file is not None and checkpoint_file.exists():
        try:
            payload = json.loads(checkpoint_file.read_text(encoding="utf-8"))
            if isinstance(payload, dict):
                loaded = payload.get("timeline", payload)
                if isinstance(loaded, dict):
                    timeline = {str(k): v for k, v in loaded.items() if isinstance(v, dict)}
                    print(f"[factor_ab] resume from checkpoint: {checkpoint_file} ({len(timeline)}/{len(dates)})")
        except Exception:  # noqa: BLE001
            pass

    for idx, dt in enumerate(dates, start=1):
        asof = dt.isoformat()
        if asof in timeline:
            continue
        snapshot_file: Path | None = None
        if snapshot_cache_dir is not None:
            snapshot_cache_dir.mkdir(parents=True, exist_ok=True)
            snapshot_file = snapshot_cache_dir / f"{snapshot_cache_prefix}_{asof}.json"
            if snapshot_file.exists():
                try:
                    cached = json.loads(snapshot_file.read_text(encoding="utf-8"))
                    if isinstance(cached, dict):
                        timeline[asof] = cached
                        print(f"[factor_ab] skip cached snapshot {snapshot_cache_prefix} {asof}")
                        continue
                except Exception:  # noqa: BLE001
                    pass
        while True:
            try:
                print(f"[factor_ab] build timeline {'enhanced' if use_enhanced_alternative else 'legacy'} {idx}/{len(dates)} {asof}")
                timeline[asof] = build_multifactor_scores(
                    token=token,
                    symbols=symbols,
                    bars_by_symbol=bars_by_symbol,
                    asof_date=asof,
                    retries=retries,
                    retry_sleep_seconds=retry_sleep_seconds,
                    use_enhanced_alternative=use_enhanced_alternative,
                    cache_dir=factor_cache_dir,
                )
                if checkpoint_file is not None:
                    checkpoint_file.parent.mkdir(parents=True, exist_ok=True)
                    checkpoint_payload = {
                        "updated_at": datetime.now().isoformat(timespec="seconds"),
                        "timeline": timeline,
                    }
                    checkpoint_file.write_text(json.dumps(checkpoint_payload, ensure_ascii=False), encoding="utf-8")
                if snapshot_file is not None:
                    snapshot_file.write_text(json.dumps(timeline[asof], ensure_ascii=False), encoding="utf-8")
                break
            except Exception as exc:  # noqa: BLE001
                msg = str(exc)
                if wait_next_hour_on_limit and ("每小时最多访问该接口" in msg or "每分钟最多访问该接口" in msg):
                    now = datetime.now()
                    next_hour = now.replace(minute=0, second=0, microsecond=0)
                    if next_hour <= now:
                        from datetime import timedelta
                        next_hour = next_hour + timedelta(hours=1)
                    wait_seconds = max(30, int((next_hour - now).total_seconds()) + 5)
                    print(
                        f"[factor_ab] hit rate-limit at {asof}, sleep {wait_seconds}s until next hour then resume"
                    )
                    time.sleep(wait_seconds)
                    continue
                raise
    return {"__timeline__": timeline}


def _as_metrics(report: object) -> dict[str, float]:
    """提取便于对比的核心指标。"""

    return {
        "total_return": float(getattr(report, "total_return")),
        "annual_return": float(getattr(report, "annual_return")),
        "max_drawdown": float(getattr(report, "max_drawdown")),
        "sharpe": float(getattr(report, "sharpe")),
        "sortino": float(getattr(report, "sortino")),
        "calmar": float(getattr(report, "calmar")),
        "turnover": float(getattr(report, "turnover")),
    }


def _flatten_factor_scores(scores: dict[str, dict[str, float]]) -> dict[str, float]:
    """将单期因子分数扁平化，便于增强/旧版逐键对比。"""

    out: dict[str, float] = {}
    for sym, fac in sorted(scores.items()):
        if not isinstance(fac, dict):
            continue
        for name, val in sorted(fac.items()):
            try:
                out[f"{sym}|{name}"] = float(val)
            except (TypeError, ValueError):
                out[f"{sym}|{name}"] = 0.0
    return out


def _timeline_diff_stats(
    enhanced_timeline: dict[str, object],
    legacy_timeline: dict[str, object],
) -> tuple[int, int, float]:
    """计算增强/旧版在快照层面的差异比例。"""

    e_map = enhanced_timeline.get("__timeline__", {})
    l_map = legacy_timeline.get("__timeline__", {})
    if not isinstance(e_map, dict) or not isinstance(l_map, dict):
        return 0, 0, 0.0
    common_dates = sorted(set(e_map.keys()) & set(l_map.keys()))
    if not common_dates:
        return 0, 0, 0.0
    diff_count = 0
    for d in common_dates:
        e_flat = _flatten_factor_scores(e_map.get(d, {}))
        l_flat = _flatten_factor_scores(l_map.get(d, {}))
        keys = set(e_flat.keys()) | set(l_flat.keys())
        if not keys:
            continue
        is_same = True
        for k in keys:
            if abs(float(e_flat.get(k, 0.0)) - float(l_flat.get(k, 0.0))) > 1e-12:
                is_same = False
                break
        if not is_same:
            diff_count += 1
    total = len(common_dates)
    ratio = diff_count / total if total > 0 else 0.0
    return diff_count, total, ratio


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="增强因子 AB 对比（增强版 vs 旧版）")
    p.add_argument("--token", default="")
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument(
        "--symbols",
        default="000001.SZ,000333.SZ,002415.SZ,300750.SZ,300059.SZ,002594.SZ,002230.SZ,000651.SZ,002142.SZ,000063.SZ",
    )
    p.add_argument("--benchmark", default="399300.SZ")
    p.add_argument("--snapshot-frequency", default="monthly", choices=["monthly", "quarterly"])
    p.add_argument("--params-json", default="reports/quant_mvp/auto_tune_best_params_latest.json")
    p.add_argument("--data-dir", default="data/quant_mvp/tushare_daily")
    p.add_argument("--price-adjustment", default="qfq", choices=["qfq", "hfq", "none"])
    p.add_argument("--report-dir", default="reports/quant_mvp")
    p.add_argument("--checkpoint-dir", default="reports/quant_mvp/_factor_ab_checkpoint")
    p.add_argument("--factor-cache-dir", default="reports/quant_mvp/_mf_factor_cache")
    p.add_argument("--download-retries", type=int, default=3)
    p.add_argument("--retry-sleep", type=float, default=0.8)
    p.add_argument("--wait-next-hour-on-limit", action=argparse.BooleanOptionalAction, default=True)
    p.add_argument(
        "--force-enable-multifactor",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="AB 对比时强制开启多因子，避免参数文件关闭因子导致 AB 退化为无效对比",
    )
    p.add_argument("--skip-existing", action="store_true")
    return p.parse_args()


def main() -> None:
    args = _parse_args()
    token = args.token.strip() or get_tushare_token_from_env()
    if not token:
        raise ValueError("missing token. pass --token or set env TUSHARE_TOKEN")

    params_path = Path(args.params_json)
    if not params_path.exists():
        raise FileNotFoundError(f"params json not found: {params_path}")
    payload = json.loads(params_path.read_text(encoding="utf-8"))
    engine_cfg = payload.get("engine_config", {})
    if not isinstance(engine_cfg, dict):
        raise ValueError("invalid engine_config in params json")

    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    if not symbols:
        raise ValueError("symbols is empty")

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
    bars_by_symbol = {k: v for k, v in bars_by_symbol.items() if k in set(symbols)}
    if not bars_by_symbol:
        raise ValueError("no bars loaded for selected symbols")

    cache_manager = SignalCacheManager(bars_by_symbol)

    cfg = BacktestConfig(**engine_cfg)
    if bool(args.force_enable_multifactor):
        cfg.enable_multifactor = True
        weight_sum = (
            float(cfg.factor_weight_fundamental)
            + float(cfg.factor_weight_event)
            + float(cfg.factor_weight_alternative)
            + float(cfg.factor_weight_institutional)
            + float(cfg.factor_weight_chip)
        )
        if weight_sum <= 1e-12:
            # 若参数未给任何因子权重，则提供保守默认值，确保 AB 真正作用于策略打分。
            cfg.signal_weight_momentum = 0.7
            cfg.factor_weight_alternative = 0.3
    industry_by_symbol = fetch_industry_map(token, symbols)
    benchmark_industry_weights = fetch_benchmark_industry_weights(
        token=token,
        index_code=args.benchmark,
        snapshot_date=args.start,
    )
    start_dt = _parse_date(args.start)
    end_dt = _parse_date(args.end)
    run_key_src = "|".join(
        [
            args.start,
            args.end,
            args.snapshot_frequency,
            ",".join(sorted(symbols)),
            args.benchmark,
            str(bool(args.skip_existing)),
        ]
    )
    run_key = hashlib.sha256(run_key_src.encode("utf-8")).hexdigest()[:16]
    checkpoint_dir = Path(args.checkpoint_dir)
    factor_cache_dir = Path(args.factor_cache_dir)
    snapshot_cache_dir = checkpoint_dir / f"factor_ab_snapshots_{run_key}"
    enhanced_ckpt = checkpoint_dir / f"factor_ab_enhanced_{run_key}.json"
    legacy_ckpt = checkpoint_dir / f"factor_ab_legacy_{run_key}.json"

    enhanced_timeline = _build_timeline(
        token=token,
        symbols=symbols,
        bars_by_symbol=bars_by_symbol,
        start_dt=start_dt,
        end_dt=end_dt,
        snapshot_frequency=args.snapshot_frequency,
        retries=args.download_retries,
        retry_sleep_seconds=args.retry_sleep,
        use_enhanced_alternative=True,
        checkpoint_file=enhanced_ckpt,
        factor_cache_dir=factor_cache_dir,
        snapshot_cache_dir=snapshot_cache_dir,
        snapshot_cache_prefix=f"enhanced_{run_key}",
        wait_next_hour_on_limit=bool(args.wait_next_hour_on_limit),
    )
    legacy_timeline = _build_timeline(
        token=token,
        symbols=symbols,
        bars_by_symbol=bars_by_symbol,
        start_dt=start_dt,
        end_dt=end_dt,
        snapshot_frequency=args.snapshot_frequency,
        retries=args.download_retries,
        retry_sleep_seconds=args.retry_sleep,
        use_enhanced_alternative=False,
        checkpoint_file=legacy_ckpt,
        factor_cache_dir=factor_cache_dir,
        snapshot_cache_dir=snapshot_cache_dir,
        snapshot_cache_prefix=f"legacy_{run_key}",
        wait_next_hour_on_limit=bool(args.wait_next_hour_on_limit),
    )

    industry_dev_cap = float(payload.get("best_params", {}).get("industry_dev_cap", 1.0))
    enhanced_res = run_backtest(
        bars_by_symbol,
        cfg,
        industry_by_symbol=industry_by_symbol,
        benchmark_industry_weights=benchmark_industry_weights,
        industry_dev_cap=industry_dev_cap,
        factor_scores_by_symbol=enhanced_timeline,
        signal_cache=cache_manager.get_cache(cfg),
    )
    legacy_res = run_backtest(
        bars_by_symbol,
        cfg,
        industry_by_symbol=industry_by_symbol,
        benchmark_industry_weights=benchmark_industry_weights,
        industry_dev_cap=industry_dev_cap,
        factor_scores_by_symbol=legacy_timeline,
        signal_cache=cache_manager.get_cache(cfg),
    )

    enhanced_metrics = _as_metrics(enhanced_res.report)
    legacy_metrics = _as_metrics(legacy_res.report)
    delta_metrics = {k: enhanced_metrics[k] - legacy_metrics[k] for k in enhanced_metrics}

    run_id = build_run_id()
    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)

    compare_csv = report_dir / f"factor_ab_compare_{run_id}.csv"
    with compare_csv.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["metric", "enhanced", "legacy", "delta"])
        writer.writeheader()
        for k in enhanced_metrics:
            writer.writerow({"metric": k, "enhanced": enhanced_metrics[k], "legacy": legacy_metrics[k], "delta": delta_metrics[k]})

    annual_delta = delta_metrics["annual_return"]
    sharpe_delta = delta_metrics["sharpe"]
    drawdown_delta = delta_metrics["max_drawdown"]
    composite_delta = 1.0 * annual_delta + 0.35 * sharpe_delta + 0.25 * drawdown_delta
    winner_by_annual = "enhanced" if annual_delta >= 0 else "legacy"
    winner_by_composite = "enhanced" if composite_delta >= 0 else "legacy"
    diff_count, common_count, diff_ratio = _timeline_diff_stats(enhanced_timeline, legacy_timeline)
    # AB 有效性判定：
    # 1) 快照差异过低，说明两组输入几乎相同；
    # 2) 关键输出几乎零差异，说明实验无法提供可行动证据。
    weak_input_diff = diff_ratio < 0.05
    weak_output_delta = (
        abs(annual_delta) < 1e-6
        and abs(sharpe_delta) < 1e-6
        and abs(drawdown_delta) < 1e-6
    )
    invalid_ab_test = weak_input_diff or weak_output_delta

    summary = {
        "period_start": args.start,
        "period_end": args.end,
        "symbols_count": len(symbols),
        "snapshot_frequency": args.snapshot_frequency,
        "winner_by_annual_return": winner_by_annual,
        "winner_by_composite": winner_by_composite,
        "delta_annual_return": annual_delta,
        "delta_sharpe": sharpe_delta,
        "delta_max_drawdown": drawdown_delta,
        "delta_composite_score": composite_delta,
        "different_snapshot_count": diff_count,
        "common_snapshot_count": common_count,
        "different_snapshot_ratio": diff_ratio,
        "weak_input_diff": weak_input_diff,
        "weak_output_delta": weak_output_delta,
        "invalid_ab_test": invalid_ab_test,
    }
    interpretation = [
        f"增强版年化相对旧版变化：{annual_delta:.4f}",
        f"增强版夏普相对旧版变化：{sharpe_delta:.4f}",
        f"增强版最大回撤相对旧版变化：{drawdown_delta:.4f}（越大越好，负值代表回撤更深）",
        f"综合评分变化（年化 + 0.35*夏普 + 0.25*回撤改善）：{composite_delta:.4f}",
        f"快照差异：{diff_count}/{common_count}（差异比例 {diff_ratio:.2%}）。",
        f"按综合评分判定，本轮优胜方案：{winner_by_composite}",
    ]
    if invalid_ab_test:
        reasons: list[str] = []
        if weak_input_diff:
            reasons.append("快照差异比例 < 5%")
        if weak_output_delta:
            reasons.append("关键输出增益近似为 0")
        interpretation.append(f"警告：本次 AB 实验判定为无效（{'；'.join(reasons)}）。")
    details = {
        "enhanced_metrics": json.dumps(enhanced_metrics, ensure_ascii=False),
        "legacy_metrics": json.dumps(legacy_metrics, ensure_ascii=False),
        "delta_metrics": json.dumps(delta_metrics, ensure_ascii=False),
        "engine_config": json.dumps(asdict(cfg), ensure_ascii=False),
        "different_snapshot_count": diff_count,
        "common_snapshot_count": common_count,
        "different_snapshot_ratio": diff_ratio,
        "weak_input_diff": weak_input_diff,
        "weak_output_delta": weak_output_delta,
        "invalid_ab_test": invalid_ab_test,
    }
    archives = save_formatted_run(
        report_dir=report_dir,
        run_prefix="factor_ab_run",
        title="A股多因子AB对比（增强版 vs 旧版）",
        run_id=run_id,
        summary=summary,
        interpretation=interpretation,
        details=details,
        attachments={"compare_csv": str(compare_csv), "params_json": str(params_path)},
    )

    history = report_dir / "factor_ab_history.csv"
    history_fields = [
        "run_id",
        "generated_at",
        "period_start",
        "period_end",
        "symbols_count",
        "snapshot_frequency",
        "winner_by_annual_return",
        "winner_by_composite",
        "delta_annual_return",
        "delta_sharpe",
        "delta_max_drawdown",
        "delta_composite_score",
        "different_snapshot_count",
        "common_snapshot_count",
        "different_snapshot_ratio",
        "weak_input_diff",
        "weak_output_delta",
        "invalid_ab_test",
    ]
    history_exists = history.exists()
    if history_exists:
        with history.open("r", encoding="utf-8", newline="") as f:
            reader = csv.reader(f)
            rows = list(reader)
        header = rows[0] if rows else []
        if header != history_fields:
            migrated: list[dict[str, object]] = []
            for r in rows[1:]:
                if not r or r[0] == "run_id":
                    continue
                if len(r) == len(history_fields) + 1 and r[9] in {"enhanced", "legacy"}:
                    # 兼容旧错误行：多写入了一个 winner 列，移除后再映射。
                    r = r[:9] + r[10:]
                rec: dict[str, object] = {k: "" for k in history_fields}
                for i, col in enumerate(header):
                    if i < len(r) and col in rec:
                        rec[col] = r[i]
                if not rec["winner_by_composite"]:
                    rec["winner_by_composite"] = rec["winner_by_annual_return"]
                if not rec["delta_composite_score"]:
                    try:
                        a = float(rec["delta_annual_return"] or 0.0)
                        s = float(rec["delta_sharpe"] or 0.0)
                        d = float(rec["delta_max_drawdown"] or 0.0)
                        rec["delta_composite_score"] = 1.0 * a + 0.35 * s + 0.25 * d
                    except ValueError:
                        rec["delta_composite_score"] = ""
                if "different_snapshot_count" not in rec:
                    rec["different_snapshot_count"] = ""
                if "common_snapshot_count" not in rec:
                    rec["common_snapshot_count"] = ""
                if "different_snapshot_ratio" not in rec:
                    rec["different_snapshot_ratio"] = ""
                if "weak_input_diff" not in rec:
                    rec["weak_input_diff"] = ""
                if "weak_output_delta" not in rec:
                    rec["weak_output_delta"] = ""
                if "invalid_ab_test" not in rec:
                    rec["invalid_ab_test"] = ""
                migrated.append(rec)
            with history.open("w", encoding="utf-8", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=history_fields)
                writer.writeheader()
                for rec in migrated:
                    writer.writerow(rec)
    with history.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=history_fields)
        if not history_exists:
            writer.writeheader()
        writer.writerow(
            {
                "run_id": run_id,
                "generated_at": datetime.now().isoformat(timespec="seconds"),
                "period_start": args.start,
                "period_end": args.end,
                "symbols_count": len(symbols),
                "snapshot_frequency": args.snapshot_frequency,
                "winner_by_annual_return": winner_by_annual,
                "winner_by_composite": winner_by_composite,
                "delta_annual_return": annual_delta,
                "delta_sharpe": sharpe_delta,
                "delta_max_drawdown": drawdown_delta,
                "delta_composite_score": composite_delta,
                "different_snapshot_count": diff_count,
                "common_snapshot_count": common_count,
                "different_snapshot_ratio": diff_ratio,
                "weak_input_diff": weak_input_diff,
                "weak_output_delta": weak_output_delta,
                "invalid_ab_test": invalid_ab_test,
            }
        )

    print("=== Factor AB Compare 完成 ===")
    print(f"winner_by_annual_return : {winner_by_annual}")
    print(f"winner_by_composite     : {winner_by_composite}")
    print(f"delta_annual_return     : {annual_delta:.6f}")
    print(f"delta_sharpe            : {sharpe_delta:.6f}")
    print(f"delta_max_drawdown      : {drawdown_delta:.6f}")
    print(f"delta_composite_score   : {composite_delta:.6f}")
    print(f"different_snapshot_ratio: {diff_ratio:.2%} ({diff_count}/{common_count})")
    print(f"invalid_ab_test         : {invalid_ab_test}")
    print(f"compare_csv             : {compare_csv}")
    print(f"history_csv             : {history}")
    print(f"archive_md              : {archives['md']}")
    print(f"archive_json            : {archives['json']}")


if __name__ == "__main__":
    main()
