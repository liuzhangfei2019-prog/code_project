"""A股量化每日守护脚本。

目标：
1) 参数冻结：避免过于频繁改参导致过拟合。
2) 风险开关：基于近期夏普/回撤输出 NORMAL/WARN/STOP。
3) 每日评估：将结果与建议格式化落盘，供次日对比。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import subprocess
import sys
import time
from dataclasses import asdict
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.archive import save_formatted_run
from quant_mvp.backtest import run_backtest
from quant_mvp.config import BacktestConfig
from quant_mvp.data import load_daily_bars
from quant_mvp.models import Bar
from quant_mvp.factor_analysis import analyze_all_factors
from quant_mvp.interpretation import explain_backtest
from quant_mvp.audit_log import append_audit_log, build_audit_entry
from quant_mvp.advice_policy import save_layered_reports
from quant_mvp.runtime_monitor import (
    append_ic_tracking_history,
    build_ic_tracking_record,
    run_runtime_verification,
    save_runtime_verification,
)
from quant_mvp.suitability import PROFILE_TEMPLATES, check_suitability, classify_risk_level
from quant_mvp.signal_cache import SignalCacheManager
from quant_mvp.tushare_data import (
    fetch_benchmark_industry_weights,
    fetch_industry_map,
    fetch_tushare_daily_to_csv,
    get_tushare_token_from_env,
    select_universe_symbols_dynamic,
)


def _refresh_copilot_report(trigger: str) -> None:
    script = ROOT / "scripts" / "run_copilot_analysis.sh"
    if os.environ.get("COPILOT_ANALYSIS_SKIP_AUTO_REFRESH") == "1":
        return
    try:
        subprocess.run(["bash", str(script), "--trigger", trigger], check=True, cwd=ROOT)
    except Exception as exc:
        print(f"[WARN] copilot_analysis refresh failed ({trigger}): {exc}")


def _clip_bars_to_end(
    bars_by_symbol: dict[str, list[Bar]],
    end_date: str,
) -> dict[str, list[Bar]]:
    """将缓存行情按 end_date 截断，避免 skip-existing 场景引入未来数据。"""

    end_dt = date.fromisoformat(end_date)
    clipped: dict[str, list[Bar]] = {}
    for symbol, bars in bars_by_symbol.items():
        rows = [bar for bar in bars if bar.dt <= end_dt]
        if rows:
            clipped[symbol] = rows
    return clipped


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="参数冻结 + 风险开关 + 每日评估")
    parser.add_argument("--token", default="")
    parser.add_argument("--start", default="2023-01-01")
    parser.add_argument("--end", default=date.today().isoformat())
    parser.add_argument("--data-dir", default="data/quant_mvp/tushare_daily")
    parser.add_argument("--price-adjustment", default="qfq", choices=["qfq", "hfq", "none"])
    parser.add_argument("--report-dir", default="reports/quant_mvp")

    parser.add_argument("--params-file", default="reports/quant_mvp/auto_tune_best_params_latest.json")
    parser.add_argument("--freeze-file", default="reports/quant_mvp/param_freeze_state.json")
    parser.add_argument("--freeze-days", type=int, default=30)
    parser.add_argument("--force-refresh-freeze", action="store_true", help="忽略冻结期，立即更新冻结参数")

    parser.add_argument("--universe-size", type=int, default=70)
    parser.add_argument("--dynamic-max-symbols", type=int, default=110)
    parser.add_argument("--min-list-days", type=int, default=360)
    parser.add_argument("--min-price", type=float, default=4.5)
    parser.add_argument("--min-amount", type=float, default=130000.0)
    parser.add_argument("--min-turnover", type=float, default=0.9)
    parser.add_argument("--benchmark", default="399300.SZ")

    parser.add_argument("--risk-window-days", type=int, default=20)
    parser.add_argument("--risk-medium-window-days", type=int, default=60)
    parser.add_argument("--warn-sharpe", type=float, default=0.20)
    parser.add_argument("--stop-sharpe", type=float, default=0.00)
    parser.add_argument("--warn-drawdown", type=float, default=-0.10)
    parser.add_argument("--stop-drawdown", type=float, default=-0.15)

    parser.add_argument("--skip-existing", action="store_true")
    parser.add_argument("--symbols-file", default="", help="股票代码文件路径（每行一个 ts_code）")
    parser.add_argument("--download-retries", type=int, default=3)
    parser.add_argument("--retry-sleep", type=float, default=0.8)
    return parser.parse_args()


def _annualized_sharpe_from_equity(equity_curve: list[float], window_days: int) -> float:
    """按近期净值序列估算年化夏普。"""

    if len(equity_curve) < 3:
        return 0.0
    lb = max(2, window_days)
    start = max(1, len(equity_curve) - lb)
    rets: list[float] = []
    for i in range(start, len(equity_curve)):
        prev = equity_curve[i - 1]
        cur = equity_curve[i]
        if prev <= 0:
            continue
        rets.append(cur / prev - 1.0)
    if len(rets) < 2:
        return 0.0
    mean_r = statistics.mean(rets)
    std_r = statistics.pstdev(rets)
    if std_r <= 1e-12:
        return 0.0
    return (mean_r / std_r) * math.sqrt(252)


def _window_drawdown(equity_curve: list[float], window_days: int) -> float:
    """计算近期窗口最大回撤。"""

    if not equity_curve:
        return 0.0
    lb = max(2, window_days)
    sub = equity_curve[-lb:]
    peak = sub[0]
    worst = 0.0
    for v in sub:
        peak = max(peak, v)
        dd = v / peak - 1.0 if peak > 0 else 0.0
        worst = min(worst, dd)
    return worst


def _risk_state(
    *,
    recent_sharpe: float,
    recent_drawdown: float,
    warn_sharpe: float,
    stop_sharpe: float,
    warn_drawdown: float,
    stop_drawdown: float,
    medium_sharpe: float | None = None,
) -> str:
    """根据阈值输出风险状态。"""

    if medium_sharpe is None:
        medium_sharpe = recent_sharpe

    # STOP 仅由硬回撤阈值触发；夏普恶化先降级到 WARN，减少短窗噪声造成的频繁停机。
    if recent_drawdown <= stop_drawdown:
        return "STOP"
    # 短窗夏普容易噪声化：需要中窗同时走弱才触发夏普类 WARN。
    if recent_sharpe <= stop_sharpe and medium_sharpe <= warn_sharpe:
        return "WARN"
    if recent_drawdown <= warn_drawdown:
        return "WARN"
    if recent_sharpe <= warn_sharpe and medium_sharpe <= warn_sharpe:
        return "WARN"
    return "NORMAL"


def _recommendation_level(risk_state: str, annual_return: float, sharpe: float) -> str:
    """将状态映射为可执行建议等级。"""

    if risk_state == "STOP":
        return "暂停交易"
    if risk_state == "WARN":
        return "轻仓观察"
    if annual_return >= 0.10 and sharpe >= 1.0:
        return "中高置信"
    return "中性置信"


def _target_exposure_by_state(risk_state: str) -> float:
    """按风险状态映射次日目标总仓位。"""

    if risk_state == "STOP":
        return 0.0
    if risk_state == "WARN":
        return 0.3
    return 0.8


def _build_execution_plan(
    *,
    risk_state: str,
    recommendation: str,
    freeze_until: str,
    annual_return: float,
    sharpe: float,
    recent_sharpe: float,
    recent_drawdown: float,
) -> dict[str, object]:
    """构建次日执行清单。"""

    allow_new_positions = risk_state != "STOP"
    target_exposure = _target_exposure_by_state(risk_state)
    hard_stop = risk_state == "STOP"
    notes: list[str] = []
    if hard_stop:
        notes.append("暂停新开仓；优先减仓至防守仓位。")
        notes.append("仅允许风险降低型交易（卖出/对冲），不允许加仓。")
    elif risk_state == "WARN":
        notes.append("仅保留高置信信号，新增仓位需二次确认。")
        notes.append("组合目标仓位降至 30%，严格控制换手。")
    else:
        notes.append("允许按模型信号执行，维持常规风控阈值。")
        notes.append("若盘中触发额外回撤阈值，按风控规则自动降仓。")

    return {
        "risk_state": risk_state,
        "recommendation": recommendation,
        "allow_new_positions": allow_new_positions,
        "hard_stop": hard_stop,
        "target_exposure": target_exposure,
        "freeze_until": freeze_until,
        "metrics_snapshot": {
            "annual_return": annual_return,
            "sharpe": sharpe,
            "recent_sharpe": recent_sharpe,
            "recent_drawdown": recent_drawdown,
        },
        "action_notes": notes,
    }


def _call_with_retry(fn, *, retries: int, sleep_seconds: float):
    """执行接口调用并在失败时重试。"""

    last_exc: Exception | None = None
    for i in range(max(1, retries)):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if i >= retries - 1:
                break
            time.sleep(max(0.1, sleep_seconds))
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("retry call failed unexpectedly")


def _load_latest_params(path: Path) -> dict[str, object]:
    """读取最新调参结果，并还原完整引擎参数。"""

    payload = json.loads(path.read_text(encoding="utf-8"))
    best = payload.get("best_params")
    engine = payload.get("engine_config")
    if not isinstance(best, dict):
        raise ValueError("best_params missing in params file")
    if not isinstance(engine, dict):
        engine = {}

    merged: dict[str, object] = {
        "lookback": best.get("lookback"),
        "top_n": best.get("top_n"),
        "max_weight": best.get("max_weight"),
        "max_industry_weight": best.get("max_industry_weight"),
        "industry_dev_cap": best.get("industry_dev_cap"),
        "rebalance_freq": best.get("rebalance_freq"),
        "signal_mode": best.get("signal_mode", engine.get("signal_mode", "momentum")),
        "signal_vol_lookback_days": best.get("signal_vol_lookback_days", engine.get("signal_vol_lookback_days", 20)),
        "signal_vol_penalty": best.get("signal_vol_penalty", engine.get("signal_vol_penalty", 0.0)),
    }
    for key in (
        "fee_rate",
        "stamp_duty_rate",
        "slippage_rate",
        "impact_coeff",
        "impact_power",
        "impact_adv_lookback_days",
        "impact_adv_exponent",
        "impact_adv_scale",
        "impact_max_multiplier",
        "max_adv_participation",
        "lot_size",
        "max_turnover_per_rebalance",
        "target_vol_annual",
        "vol_lookback_days",
        "min_exposure",
        "max_exposure",
        "drawdown_soft_threshold",
        "drawdown_soft_exposure",
        "drawdown_hard_threshold",
        "drawdown_hard_exposure",
        "enable_trend_filter",
        "trend_ma_days",
    ):
        if key in engine:
            merged[key] = engine[key]
    return merged


def _resolve_frozen_params(
    *,
    latest_params: dict[str, object],
    freeze_file: Path,
    freeze_days: int,
    force_refresh: bool,
) -> tuple[dict[str, object], dict[str, object]]:
    """处理参数冻结状态，并返回“生效参数 + 冻结元数据”。"""

    today = date.today()
    freeze_file.parent.mkdir(parents=True, exist_ok=True)

    if freeze_file.exists():
        state = json.loads(freeze_file.read_text(encoding="utf-8"))
    else:
        state = {}

    frozen_params = state.get("frozen_params")
    until_text = str(state.get("freeze_until", ""))
    freeze_until = datetime.strptime(until_text, "%Y-%m-%d").date() if until_text else None
    should_refresh = force_refresh or (freeze_until is None) or (today > freeze_until) or (not frozen_params)

    if should_refresh:
        frozen_params = latest_params
        freeze_until = today + timedelta(days=max(1, freeze_days))

    next_state = {
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "freeze_until": freeze_until.isoformat(),
        "frozen_params": frozen_params,
        "latest_params_snapshot": latest_params,
    }
    freeze_file.write_text(json.dumps(next_state, ensure_ascii=False, indent=2), encoding="utf-8")
    return dict(frozen_params), next_state


def _build_config_from_params(params: dict[str, object]) -> BacktestConfig:
    """将参数字典转换为回测配置。"""

    return BacktestConfig(
        lookback_days=int(params["lookback"]),
        top_n=int(params["top_n"]),
        max_weight_per_stock=float(params["max_weight"]),
        max_industry_weight=float(params["max_industry_weight"]),
        rebalance_frequency=str(params["rebalance_freq"]),
        signal_mode=str(params.get("signal_mode", "momentum")),
        signal_vol_lookback_days=int(params.get("signal_vol_lookback_days", 20)),
        signal_vol_penalty=float(params.get("signal_vol_penalty", 0.0)),
        fee_rate=float(params.get("fee_rate", 0.0003)),
        stamp_duty_rate=float(params.get("stamp_duty_rate", 0.0005)),
        slippage_rate=float(params.get("slippage_rate", 0.0005)),
        impact_coeff=float(params.get("impact_coeff", 0.0)),
        impact_power=float(params.get("impact_power", 1.2)),
        impact_adv_lookback_days=int(params.get("impact_adv_lookback_days", 20)),
        impact_adv_exponent=float(params.get("impact_adv_exponent", 0.5)),
        impact_adv_scale=float(params.get("impact_adv_scale", 1.0)),
        impact_max_multiplier=float(params.get("impact_max_multiplier", 5.0)),
        max_adv_participation=float(params.get("max_adv_participation", 1.0)),
        lot_size=int(params.get("lot_size", 100)),
        max_turnover_per_rebalance=float(params.get("max_turnover_per_rebalance", 1.0)),
        target_vol_annual=float(params.get("target_vol_annual", 0.0)),
        vol_lookback_days=int(params.get("vol_lookback_days", 20)),
        min_exposure=float(params.get("min_exposure", 0.2)),
        max_exposure=float(params.get("max_exposure", 1.0)),
        drawdown_soft_threshold=float(params.get("drawdown_soft_threshold", -0.10)),
        drawdown_soft_exposure=float(params.get("drawdown_soft_exposure", 0.7)),
        drawdown_hard_threshold=float(params.get("drawdown_hard_threshold", -0.20)),
        drawdown_hard_exposure=float(params.get("drawdown_hard_exposure", 0.4)),
        enable_trend_filter=bool(params.get("enable_trend_filter", False)),
        trend_ma_days=int(params.get("trend_ma_days", 60)),
    )


def main() -> None:
    args = _parse_args()
    token = args.token.strip() or get_tushare_token_from_env()
    if not token:
        raise ValueError("missing token. pass --token or set env TUSHARE_TOKEN")

    latest_params = _load_latest_params(Path(args.params_file))
    effective_params, freeze_state = _resolve_frozen_params(
        latest_params=latest_params,
        freeze_file=Path(args.freeze_file),
        freeze_days=args.freeze_days,
        force_refresh=args.force_refresh_freeze,
    )
    cfg = _build_config_from_params(effective_params)

    if args.symbols_file.strip():
        text = Path(args.symbols_file.strip()).read_text(encoding="utf-8")
        merged = text.replace("\n", ",").replace("\r", ",").replace("\t", ",")
        symbols = [x.strip() for x in merged.split(",") if x.strip()]
    else:
        symbols = _call_with_retry(
            lambda: select_universe_symbols_dynamic(
                token=token,
                start_date=args.start,
                end_date=args.end,
                snapshot_size=args.universe_size,
                max_symbols=args.dynamic_max_symbols,
                min_list_days=args.min_list_days,
                min_price=args.min_price,
                min_amount=args.min_amount,
                min_turnover_rate=args.min_turnover,
            ),
            retries=args.download_retries,
            sleep_seconds=args.retry_sleep,
        )
    if not symbols:
        raise ValueError("empty symbols from dynamic universe")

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
    bars_by_symbol = _clip_bars_to_end(bars_by_symbol, args.end)
    bars_by_symbol = {k: v for k, v in bars_by_symbol.items() if k in set(symbols)}
    if not bars_by_symbol:
        raise ValueError("no bars loaded for selected symbols")

    cache_manager = SignalCacheManager(bars_by_symbol)

    industry_by_symbol = _call_with_retry(
        lambda: fetch_industry_map(token, symbols),
        retries=args.download_retries,
        sleep_seconds=args.retry_sleep,
    )
    benchmark_industry_weights = _call_with_retry(
        lambda: fetch_benchmark_industry_weights(
            token=token,
            index_code=args.benchmark,
            snapshot_date=args.start,
        ),
        retries=args.download_retries,
        sleep_seconds=args.retry_sleep,
    )

    result = run_backtest(
        bars_by_symbol,
        cfg,
        industry_by_symbol=industry_by_symbol,
        benchmark_industry_weights=benchmark_industry_weights,
        industry_dev_cap=float(effective_params["industry_dev_cap"]),
        signal_cache=cache_manager.get_cache(cfg),
    )
    rep = result.report
    interpretation = explain_backtest(rep)

    # ── 运行期验证：策略漂移 + 仓位利用率 + IC/IR 追踪 ────────────────────
    report_dir_path = Path(args.report_dir)
    try:
        factor_analyses = analyze_all_factors(bars_by_symbol, cfg)
        ic_records = build_ic_tracking_record(factor_analyses)
        append_ic_tracking_history(ic_records, report_dir_path / "ic_tracking_history.csv")
    except Exception as exc:
        print(f"[WARN] IC/IR 追踪失败: {exc}")
        factor_analyses = []

    try:
        runtime_check = run_runtime_verification(
            equity_curve=result.equity_curve,
            baseline_sharpe=rep.sharpe,
            holdings=result.holdings_snapshots[-1] if result.holdings_snapshots else None,
            cash=result.equity_curve[-1] - sum(
                result.holdings_snapshots[-1].get(s, 0) * bars_by_symbol[s][-1].close
                for s in result.holdings_snapshots[-1]
            ) if result.holdings_snapshots and result.holdings_snapshots[-1] else result.equity_curve[-1],
            portfolio_value=result.equity_curve[-1] if result.equity_curve else 0.0,
            target_top_n=cfg.top_n,
            factor_analyses=factor_analyses,
        )
        save_runtime_verification(runtime_check, report_dir_path)
        for alert in runtime_check.alerts:
            print(f"  {alert}")
        print(f"Runtime Status  : {runtime_check.overall_status}")
    except Exception as exc:
        print(f"[WARN] 运行期验证失败: {exc}")

    recent_sharpe = _annualized_sharpe_from_equity(result.equity_curve, args.risk_window_days)
    medium_sharpe = _annualized_sharpe_from_equity(result.equity_curve, args.risk_medium_window_days)
    recent_dd = _window_drawdown(result.equity_curve, args.risk_window_days)
    state = _risk_state(
        recent_sharpe=recent_sharpe,
        medium_sharpe=medium_sharpe,
        recent_drawdown=recent_dd,
        warn_sharpe=args.warn_sharpe,
        stop_sharpe=args.stop_sharpe,
        warn_drawdown=args.warn_drawdown,
        stop_drawdown=args.stop_drawdown,
    )
    level = _recommendation_level(state, rep.annual_return, rep.sharpe)
    execution_plan = _build_execution_plan(
        risk_state=state,
        recommendation=level,
        freeze_until=str(freeze_state["freeze_until"]),
        annual_return=rep.annual_return,
        sharpe=rep.sharpe,
        recent_sharpe=recent_sharpe,
        recent_drawdown=recent_dd,
    )

    daily_note = [
        f"风险状态：{state}（短窗夏普 {recent_sharpe:.2f}，中窗夏普 {medium_sharpe:.2f}，近期回撤 {recent_dd:.2%}）。",
        f"建议等级：{level}。",
        f"参数冻结到：{freeze_state['freeze_until']}。",
    ]

    archive_paths = save_formatted_run(
        report_dir=Path(args.report_dir),
        run_prefix="daily_guard",
        title="A股量化每日守护报告",
        summary={
            "period_start": args.start,
            "period_end": args.end,
            "symbols_count": len(symbols),
            "annual_return": rep.annual_return,
            "max_drawdown": rep.max_drawdown,
            "sharpe": rep.sharpe,
            "recent_sharpe": recent_sharpe,
            "medium_sharpe": medium_sharpe,
            "recent_drawdown": recent_dd,
            "risk_state": state,
            "recommendation": level,
        },
        interpretation=interpretation + daily_note,
        details={
            "freeze_file": str(Path(args.freeze_file)),
            "freeze_until": freeze_state["freeze_until"],
            "effective_params": json.dumps(effective_params, ensure_ascii=False),
            "latest_params_snapshot": json.dumps(latest_params, ensure_ascii=False),
        },
        attachments={"params_file": str(Path(args.params_file))},
    )

    latest_json = Path(args.report_dir) / "daily_guard_latest.json"
    latest_md = Path(args.report_dir) / "daily_guard_latest.md"
    latest_json.write_text(archive_paths["json"].read_text(encoding="utf-8"), encoding="utf-8")
    latest_md.write_text(archive_paths["md"].read_text(encoding="utf-8"), encoding="utf-8")

    run_id = archive_paths["json"].stem.replace("daily_guard_", "")
    plan_json = Path(args.report_dir) / f"daily_execution_plan_{run_id}.json"
    plan_md = Path(args.report_dir) / f"daily_execution_plan_{run_id}.md"
    plan_json.write_text(json.dumps(execution_plan, ensure_ascii=False, indent=2), encoding="utf-8")
    md_lines = [
        "# 次日执行清单",
        "",
        f"- 风险状态: {execution_plan['risk_state']}",
        f"- 建议等级: {execution_plan['recommendation']}",
        f"- 允许新开仓: {execution_plan['allow_new_positions']}",
        f"- 强制停机: {execution_plan['hard_stop']}",
        f"- 目标总仓位: {execution_plan['target_exposure']:.0%}",
        f"- 参数冻结到: {execution_plan['freeze_until']}",
        "",
        "## 操作说明",
    ]
    for note in execution_plan["action_notes"]:
        md_lines.append(f"- {note}")
    plan_md.write_text("\n".join(md_lines), encoding="utf-8")

    latest_plan_json = Path(args.report_dir) / "daily_execution_plan_latest.json"
    latest_plan_md = Path(args.report_dir) / "daily_execution_plan_latest.md"
    latest_plan_json.write_text(plan_json.read_text(encoding="utf-8"), encoding="utf-8")
    latest_plan_md.write_text(plan_md.read_text(encoding="utf-8"), encoding="utf-8")

    print("=== Daily Guard ===")
    print(f"Risk State      : {state}")
    print(f"Recommendation  : {level}")
    print(f"Freeze Until    : {freeze_state['freeze_until']}")
    print(f"Annual Return   : {rep.annual_return:.2%}")
    print(f"Max Drawdown    : {rep.max_drawdown:.2%}")
    print(f"Sharpe          : {rep.sharpe:.2f}")
    print(f"Recent Sharpe   : {recent_sharpe:.2f}")
    print(f"Medium Sharpe   : {medium_sharpe:.2f}")
    print(f"Recent Drawdown : {recent_dd:.2%}")
    print(f"Archive MD      : {archive_paths['md']}")
    print(f"Archive JSON    : {archive_paths['json']}")
    print(f"Plan MD         : {plan_md}")
    print(f"Plan JSON       : {plan_json}")
    _refresh_copilot_report("daily_guard")

    # ── 审计日志 ────────────────────────────────────────────────────────
    try:
        audit_entry = build_audit_entry(
            advice_type="daily_guard",
            symbols=list(bars_by_symbol.keys())[:30],
            data_asof=args.end,
            universe_symbols=symbols,
            params=effective_params,
            params_source=str(Path(args.params_file)),
            risk_state=state,
            allow_new_positions=execution_plan["allow_new_positions"],
            action_summary=f"sharpe={rep.sharpe:.2f}, dd={rep.max_drawdown:.2%}, state={state}",
        )
        append_audit_log(audit_entry, report_dir_path)
        print(f"Audit Entry     : {audit_entry.entry_id}")
    except Exception as exc:
        print(f"[WARN] 审计日志写入失败: {exc}")

    # ── 建议输出分层 ────────────────────────────────────────────────────
    try:
        guard_payload = {
            "risk_state": state,
            "recommendation": level,
            "allow_new_positions": execution_plan["allow_new_positions"],
            "strategy_metrics": {
                "total_return": rep.total_return,
                "annual_return": rep.annual_return,
                "max_drawdown": rep.max_drawdown,
                "sharpe": rep.sharpe,
            },
            "params": effective_params,
            "engine_config": {
                "lookback_days": cfg.lookback_days,
                "top_n": cfg.top_n,
                "rebalance_frequency": cfg.rebalance_frequency,
            },
        }
        risk_level = classify_risk_level(
            max_drawdown=rep.max_drawdown,
            sharpe=rep.sharpe,
            risk_state=state,
        )
        # 适当性检查 —— 使用自用画像（可接受最大回撤 30%）
        suit_result = check_suitability(
            PROFILE_TEMPLATES["self_use_30dd"],
            strategy_max_drawdown=rep.max_drawdown,
            strategy_sharpe=rep.sharpe,
            rebalance_frequency=cfg.rebalance_frequency,
            risk_state=state,
        )
        guard_payload["suitability"] = suit_result.to_dict()
        if not suit_result.is_suitable:
            print(f"Suitability     : NOT suitable - {'; '.join(suit_result.warnings)}")
        else:
            print(f"Suitability     : suitable (risk_level={suit_result.risk_level})")
        save_layered_reports(
            guard_payload,
            report_dir_path,
            risk_level=risk_level,
            prefix="daily_guard",
        )
        print(f"Output Layer    : internal + external (risk_level={risk_level})")
    except Exception as exc:
        print(f"[WARN] 输出分层失败: {exc}")


if __name__ == "__main__":
    main()
