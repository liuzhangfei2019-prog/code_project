"""A股收益优先选股建议脚本（Tushare 版）。

功能说明：
1) 读取最新自动调参参数（支持多因子）。
2) 基于最新交易日计算信号分数并生成可解释选股清单。
3) 结合 daily_execution_plan 风险状态给出执行建议。
4) 将结果格式化保存为 json/md，便于后续对比。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import subprocess
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.archive import build_run_id, save_formatted_run
from quant_mvp.backtest import run_backtest
from quant_mvp.config import BacktestConfig
from quant_mvp.data import load_daily_bars
from quant_mvp.models import Bar
from quant_mvp.signal_cache import SignalCacheManager
from quant_mvp.strategy import compute_momentum
from quant_mvp.advice_confidence import build_advice_with_confidence, save_advice_record
from quant_mvp.audit_log import append_audit_log, build_audit_entry
from quant_mvp.advice_policy import save_layered_reports
from quant_mvp.suitability import PROFILE_TEMPLATES, check_suitability, classify_risk_level
from quant_mvp.tushare_data import (
    build_multifactor_scores,
    fetch_benchmark_industry_weights,
    fetch_industry_map,
    fetch_tushare_daily_to_csv,
    get_tushare_token_from_env,
    select_exchange_symbols,
    select_universe_symbols,
    select_universe_symbols_dynamic_with_meta,
    select_universe_symbols_with_meta,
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


def _cjk_count(text: str) -> int:
    """统计 CJK 字符数量。"""

    return sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")


def _mojibake_count(text: str) -> int:
    """统计典型乱码特征字符数量。"""

    hints = ("锛", "銆", "鏆", "鍏", "鍖", "涓", "浜", "闃", "鏈", "鐢", "姹", "閾")
    return sum(text.count(h) for h in hints)


def _repair_text(text: str) -> str:
    """尝试修复常见中文乱码（UTF-8 被按 GBK 误解码后产生的乱码）。"""

    if not text:
        return text
    if _mojibake_count(text) == 0:
        return text
    src_moj = _mojibake_count(text)
    src_cjk = _cjk_count(text)
    for enc in ("gb18030", "gbk"):
        try:
            fixed = text.encode(enc, errors="ignore").decode("utf-8", errors="ignore")
        except (UnicodeDecodeError, UnicodeEncodeError):
            continue
        if not fixed:
            continue
        fixed_moj = _mojibake_count(fixed)
        fixed_cjk = _cjk_count(fixed)
        if fixed_moj < src_moj and fixed_cjk >= max(1, src_cjk // 2):
            return fixed
    return text


def _parse_args() -> argparse.Namespace:
    """解析命令行参数。"""

    parser = argparse.ArgumentParser(description="生成收益优先的A股选股建议")
    parser.add_argument("--token", default="")
    parser.add_argument("--start", default="2024-01-01")
    parser.add_argument("--end", default="2026-03-23")
    parser.add_argument("--params-file", default="reports/quant_mvp/auto_tune_best_params_latest.json")
    parser.add_argument("--daily-plan-file", default="reports/quant_mvp/daily_execution_plan_latest.json")
    parser.add_argument("--intraday-file", default="reports/quant_mvp/intraday_advice_latest.json")
    parser.add_argument("--report-dir", default="reports/quant_mvp")
    parser.add_argument("--data-dir", default="data/quant_mvp/tushare_daily")
    parser.add_argument("--price-adjustment", default="qfq", choices=["qfq", "hfq", "none"])
    parser.add_argument("--multifactor-cache-dir", default="reports/quant_mvp/_mf_cache")
    parser.add_argument("--watchlist-size", type=int, default=15)
    parser.add_argument("--objective", default="return_first")
    parser.add_argument("--symbols", default="")
    parser.add_argument("--all-sz", action="store_true")
    parser.add_argument("--dynamic-universe", action="store_true")
    parser.add_argument("--universe-size", type=int, default=70)
    parser.add_argument("--dynamic-max-symbols", type=int, default=110)
    parser.add_argument("--universe-date", default="")
    parser.add_argument("--min-list-days", type=int, default=180)
    parser.add_argument("--min-price", type=float, default=3.0)
    parser.add_argument("--min-amount", type=float, default=80_000.0)
    parser.add_argument("--min-turnover", type=float, default=0.5)
    parser.add_argument("--benchmark", default="399300.SZ")
    parser.add_argument("--skip-existing", action="store_true")
    parser.add_argument("--download-retries", type=int, default=3)
    parser.add_argument("--retry-sleep", type=float, default=0.8)
    return parser.parse_args()


def _load_params(params_file: Path) -> tuple[dict[str, object], dict[str, object]]:
    """读取参数文件，返回 best_params 与 engine_config。"""

    payload = json.loads(params_file.read_text(encoding="utf-8"))
    best = payload.get("best_params", {})
    engine = payload.get("engine_config", {})
    if not isinstance(best, dict) or not best:
        raise ValueError("params file missing best_params")
    if not isinstance(engine, dict):
        engine = {}
    return best, engine


def _load_daily_plan(daily_plan_file: Path) -> dict[str, object]:
    """读取每日执行计划，不存在时返回空字典。"""

    if not daily_plan_file.exists():
        return {}
    payload = json.loads(daily_plan_file.read_text(encoding="utf-8"))
    if isinstance(payload, dict):
        return payload
    return {}


# ── T6: 收集单票置信度评分的 4 个额外维度（OOS / stress / IC / param_stability） ──


def _resolve_pipeline_eval(pipeline: dict[str, object]) -> dict[str, object]:
    """从 pipeline_summary.json 里挑出对应 final_eval_tag 的 eval 块。"""

    final_tag = str(pipeline.get("final_eval_tag", "") or "").strip()
    candidates: list[tuple[str, dict[str, object]]] = []
    for key in ("initial_eval", "correction_eval", "fallback_eval"):
        raw = pipeline.get(key)
        if isinstance(raw, dict):
            candidates.append((key, raw))
    if final_tag:
        for key, payload in candidates:
            if str(payload.get("tag", "") or "").strip() == final_tag:
                return payload
        if final_tag.startswith("corrected"):
            for key, payload in candidates:
                if key == "correction_eval":
                    return payload
        if final_tag.startswith("fallback"):
            for key, payload in candidates:
                if key == "fallback_eval":
                    return payload
    for key, payload in candidates:
        if key == "initial_eval":
            return payload
    return candidates[0][1] if candidates else {}


def _load_confidence_dimensions(report_dir: Path) -> dict[str, float]:
    """T6: 聚合 OOS / stress / IC / param_stability 四个维度，供 grade_confidence 使用。

    数据源：
      - oos_cum_return:        pipeline_summary.json 中 final_eval_tag 对应 eval.wf_oos_cum_return
      - stress_robust_score:   由 stress_std_sharpe 反推：std 越小越鲁棒
                               score = max(0, 3 - stress_std_sharpe * 5)，对应满分 15
      - factor_ic:             runtime_verification_latest.json ic_tracking 中 abs(ic) 的最大值
      - param_stability_score: 暂无单独产物，先用 gate_pass_ratio 与 wf_win_rate 的折中做兜底，
                               缺失时回退到 0.5（中等稳定）。
    任一来源缺失都不报错，返回中性默认值，确保新链路不会破坏旧调用。
    """

    out = {
        "oos_cum_return": 0.0,
        "stress_robust_score": 0.0,
        "factor_ic": 0.0,
        "param_stability_score": 0.5,
    }

    pipeline_path = report_dir / "daily_pipeline_latest" / "pipeline_summary.json"
    if pipeline_path.exists():
        try:
            pipeline = json.loads(pipeline_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            pipeline = {}
        if isinstance(pipeline, dict):
            eval_block = _resolve_pipeline_eval(pipeline)
            if isinstance(eval_block, dict):
                try:
                    out["oos_cum_return"] = float(eval_block.get("wf_oos_cum_return") or 0.0)
                except (TypeError, ValueError):
                    pass
                try:
                    std_sharpe = float(eval_block.get("stress_std_sharpe") or 0.0)
                    out["stress_robust_score"] = max(0.0, 3.0 - std_sharpe * 5.0)
                except (TypeError, ValueError):
                    pass
                # param_stability 兜底：用 wf_win_rate 近似稳定性（0..1）
                try:
                    win = float(eval_block.get("wf_win_rate") or 0.5)
                    out["param_stability_score"] = max(0.0, min(1.0, win))
                except (TypeError, ValueError):
                    pass

    runtime_path = report_dir / "runtime_verification_latest.json"
    if runtime_path.exists():
        try:
            runtime = json.loads(runtime_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            runtime = {}
        if isinstance(runtime, dict):
            rows = runtime.get("ic_tracking") or []
            best_abs_ic = 0.0
            if isinstance(rows, list):
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    try:
                        val = abs(float(row.get("ic") or 0.0))
                    except (TypeError, ValueError):
                        continue
                    if val > best_abs_ic:
                        best_abs_ic = val
            out["factor_ic"] = best_abs_ic

    return out


def _safe_bool(value: object, default: bool) -> bool:
    """容错解析布尔值。"""

    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"1", "true", "yes", "y", "on"}:
            return True
        if text in {"0", "false", "no", "n", "off"}:
            return False
    return default


def _safe_float(value: object, default: float) -> float:
    """容错解析浮点值。"""

    try:
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def _resolve_risk_context(
    *,
    plan: dict[str, object],
    report_dir: Path,
) -> tuple[str, str, bool, float, str]:
    """解析风险上下文，避免 risk_state 退化为 UNKNOWN。"""

    valid_states = {"NORMAL", "WARN", "STOP"}

    def _default_exposure(state: str) -> float:
        if state == "STOP":
            return 0.0
        if state == "WARN":
            return 0.3
        return 0.8

    def _extract(payload: dict[str, object]) -> tuple[str, str, bool, float]:
        state = str(payload.get("risk_state", "")).strip().upper()
        recommendation = str(payload.get("recommendation", "")).strip()
        allow_new = _safe_bool(payload.get("allow_new_positions"), state != "STOP")
        target = _safe_float(payload.get("target_exposure"), _default_exposure(state))
        return state, recommendation, allow_new, target

    state, recommendation, allow_new, target = _extract(plan)
    if state in valid_states:
        return (
            state,
            recommendation or "仅供研究参考",
            allow_new if state != "STOP" else False,
            max(0.0, min(1.0, target)),
            "daily_plan",
        )

    guard_path = report_dir / "daily_guard_latest.json"
    if guard_path.exists():
        try:
            guard_payload = json.loads(guard_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            guard_payload = {}
        if isinstance(guard_payload, dict):
            guard_source = guard_payload
            if isinstance(guard_payload.get("summary"), dict):
                guard_source = guard_payload.get("summary", {})  # type: ignore[assignment]
            state, recommendation, allow_new, target = _extract(guard_source)
            if state in valid_states:
                return (
                    state,
                    recommendation or "仅供研究参考",
                    allow_new if state != "STOP" else False,
                    max(0.0, min(1.0, target)),
                    "daily_guard_latest",
                )

    # 最后保守兜底，避免 UNKNOWN 进入交易建议链路。
    return "WARN", "轻仓观察", True, 0.3, "default_fallback"


def _load_intraday_payload(intraday_file: Path) -> dict[str, object]:
    """读取分钟级建议，不存在时返回空字典。"""

    if not intraday_file.exists():
        return {}
    payload = json.loads(intraday_file.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def _resolve_symbols(token: str, args: argparse.Namespace) -> tuple[list[str], dict[str, object]]:
    """Resolve universe symbols and return audit metadata."""

    if args.symbols.strip():
        symbols = [x.strip() for x in args.symbols.split(",") if x.strip()]
        return symbols, {
            "mode": "manual_symbols",
            "resolved_count": len(symbols),
            "filters": {},
        }
    if args.all_sz:
        symbols = select_exchange_symbols(token=token, suffix=".SZ", list_status="L")
        return symbols, {
            "mode": "all_sz",
            "resolved_count": len(symbols),
            "filters": {
                "suffix": ".SZ",
                "list_status": "L",
            },
        }
    if args.dynamic_universe:
        symbols, meta = select_universe_symbols_dynamic_with_meta(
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
        return symbols, {
            "mode": "dynamic_universe",
            "resolved_count": len(symbols),
            "filters": {
                "start": args.start,
                "end": args.end,
                "snapshot_size": int(args.universe_size),
                "max_symbols": int(args.dynamic_max_symbols),
                "min_list_days": int(args.min_list_days),
                "min_price": float(args.min_price),
                "min_amount": float(args.min_amount),
                "min_turnover_rate": float(args.min_turnover),
            },
            "funnel": meta,
        }
    symbols, meta = select_universe_symbols_with_meta(
        token=token,
        trade_date=args.universe_date.strip() or args.start,
        max_symbols=args.universe_size,
        min_list_days=args.min_list_days,
        min_price=args.min_price,
        min_amount=args.min_amount,
        min_turnover_rate=args.min_turnover,
    )
    return symbols, {
        "mode": "single_snapshot",
        "resolved_count": len(symbols),
        "filters": {
            "trade_date": args.universe_date.strip() or args.start,
            "max_symbols": int(args.universe_size),
            "min_list_days": int(args.min_list_days),
            "min_price": float(args.min_price),
            "min_amount": float(args.min_amount),
            "min_turnover_rate": float(args.min_turnover),
        },
        "funnel": meta,
    }


def _resolve_params_file(params_file: Path) -> Path:
    """选择选股建议实际使用的参数文件。"""

    if params_file.exists():
        experiment = params_file.with_name("auto_tune_best_params_latest_experiment.json")
        if params_file.name == "auto_tune_best_params_latest.json" and experiment.exists():
            if experiment.stat().st_mtime > params_file.stat().st_mtime:
                return experiment
        return params_file
    experiment = params_file.with_name("auto_tune_best_params_latest_experiment.json")
    if experiment.exists():
        return experiment
    raise FileNotFoundError(f"params file not found: {params_file}")


def _as_float(data: dict[str, object], key: str, default: float) -> float:
    """安全读取浮点参数。"""

    try:
        return float(data.get(key, default))
    except (TypeError, ValueError):
        return float(default)


def _as_int(data: dict[str, object], key: str, default: int) -> int:
    """安全读取整型参数。"""

    try:
        return int(data.get(key, default))
    except (TypeError, ValueError):
        return int(default)


def _as_bool(data: dict[str, object], key: str, default: bool) -> bool:
    """安全读取布尔参数。"""

    raw = data.get(key, default)
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, str):
        return raw.strip().lower() in {"1", "true", "yes", "y", "on"}
    return bool(raw)


def _build_config(best: dict[str, object], engine: dict[str, object]) -> BacktestConfig:
    """将参数文件转换为回测配置对象。"""

    return BacktestConfig(
        lookback_days=_as_int(best, "lookback", 20),
        top_n=_as_int(best, "top_n", 8),
        max_weight_per_stock=_as_float(best, "max_weight", 0.1),
        max_industry_weight=_as_float(best, "max_industry_weight", 0.35),
        rebalance_frequency=str(best.get("rebalance_freq", "weekly")),
        signal_mode=str(best.get("signal_mode", "momentum")),
        signal_vol_lookback_days=_as_int(best, "signal_vol_lookback_days", 20),
        signal_vol_penalty=_as_float(best, "signal_vol_penalty", 0.0),
        enable_multifactor=_as_bool(best, "enable_multifactor", False),
        signal_weight_momentum=_as_float(best, "signal_weight_momentum", 1.0),
        factor_weight_fundamental=_as_float(best, "factor_weight_fundamental", 0.0),
        factor_weight_event=_as_float(best, "factor_weight_event", 0.0),
        factor_weight_alternative=_as_float(best, "factor_weight_alternative", 0.0),
        factor_weight_institutional=_as_float(best, "factor_weight_institutional", 0.0),
        factor_weight_chip=_as_float(best, "factor_weight_chip", 0.0),
        lot_size=_as_int(engine, "lot_size", 100),
        fee_rate=_as_float(engine, "fee_rate", 0.0003),
        stamp_duty_rate=_as_float(engine, "stamp_duty_rate", 0.0005),
        slippage_rate=_as_float(engine, "slippage_rate", 0.0005),
        impact_coeff=_as_float(engine, "impact_coeff", 0.0005),
        impact_power=_as_float(engine, "impact_power", 1.2),
        impact_adv_lookback_days=_as_int(engine, "impact_adv_lookback_days", 20),
        impact_adv_exponent=_as_float(engine, "impact_adv_exponent", 0.5),
        impact_adv_scale=_as_float(engine, "impact_adv_scale", 1.0),
        impact_max_multiplier=_as_float(engine, "impact_max_multiplier", 5.0),
        max_adv_participation=_as_float(engine, "max_adv_participation", 0.2),
        max_turnover_per_rebalance=_as_float(engine, "max_turnover_per_rebalance", 0.5),
        target_vol_annual=_as_float(engine, "target_vol_annual", 0.0),
        vol_lookback_days=_as_int(engine, "vol_lookback_days", 20),
        min_exposure=_as_float(engine, "min_exposure", 0.2),
        max_exposure=_as_float(engine, "max_exposure", 1.0),
        drawdown_soft_threshold=_as_float(engine, "drawdown_soft_threshold", -0.10),
        drawdown_soft_exposure=_as_float(engine, "drawdown_soft_exposure", 0.7),
        drawdown_hard_threshold=_as_float(engine, "drawdown_hard_threshold", -0.20),
        drawdown_hard_exposure=_as_float(engine, "drawdown_hard_exposure", 0.4),
        enable_trend_filter=_as_bool(engine, "enable_trend_filter", False),
        trend_ma_days=_as_int(engine, "trend_ma_days", 60),
    )


def _signal_volatility(bars: list[Bar], idx: int, lookback: int) -> float:
    """估算短期收益波动率（样本标准差）。"""

    lb = max(5, lookback)
    start = idx - lb + 1
    if start <= 0:
        return 0.0
    rets: list[float] = []
    for i in range(start, idx + 1):
        prev = bars[i - 1].close
        cur = bars[i].close
        if prev <= 0 or cur <= 0:
            continue
        rets.append(cur / prev - 1.0)
    if len(rets) < 2:
        return 0.0
    mean = sum(rets) / len(rets)
    var = sum((x - mean) ** 2 for x in rets) / (len(rets) - 1)
    return math.sqrt(max(0.0, var))


def _compute_components(
    symbol: str,
    bars: list[Bar],
    idx: int,
    cfg: BacktestConfig,
    factor_scores: dict[str, dict[str, float]],
) -> dict[str, float] | None:
    """计算单票可解释信号分解。"""

    if idx >= len(bars):
        return None
    prev_idx = idx - cfg.lookback_days
    if prev_idx < 0:
        return None
    prev_close = bars[prev_idx].close
    cur_close = bars[idx].close
    if prev_close <= 0 or cur_close <= 0:
        return None
    mom = cur_close / prev_close - 1.0
    vol = 0.0
    tech = mom
    if cfg.signal_mode == "mom_vol":
        vol = _signal_volatility(bars, idx, cfg.signal_vol_lookback_days)
        tech = mom - cfg.signal_vol_penalty * vol
    fs = factor_scores.get(symbol, {})
    f_fund = float(fs.get("fundamental", 0.0))
    f_event = float(fs.get("event", 0.0))
    f_alt = float(fs.get("alternative", 0.0))
    f_inst = float(fs.get("institutional", 0.0))
    f_chip = float(fs.get("chip", 0.0))
    total = tech
    if cfg.enable_multifactor:
        total = (
            cfg.signal_weight_momentum * tech
            + cfg.factor_weight_fundamental * f_fund
            + cfg.factor_weight_event * f_event
            + cfg.factor_weight_alternative * f_alt
            + cfg.factor_weight_institutional * f_inst
            + cfg.factor_weight_chip * f_chip
        )
    return {
        "momentum_raw": mom,
        "signal_volatility": vol,
        "tech_score": tech,
        "fundamental_score": f_fund,
        "event_score": f_event,
        "alternative_score": f_alt,
        "institutional_score": f_inst,
        "chip_score": f_chip,
        "total_score": total,
    }


def _build_interpretation(
    *,
    recommendation: str,
    risk_state: str,
    allow_new_positions: bool,
    top5: list[str],
    objective: str,
) -> list[str]:
    """构建结果解读。"""

    lines = [
        f"目标模式：{objective}（收益优先）。",
        f"风险状态：{_repair_text(risk_state)}，执行建议：{_repair_text(recommendation)}。",
    ]
    if allow_new_positions:
        lines.append("允许开新仓，可按目标暴露逐步建仓。")
    else:
        lines.append("当前不建议开新仓，选股清单仅用于跟踪观察。")
    if top5:
        lines.append(f"重点观察前5：{', '.join(top5)}。")
    return lines


def _estimate_adv_amount(bars: list[Bar], lookback: int = 20) -> float:
    """估算近窗平均成交额（单位：元）。

    T2 修复后 `Bar.amount_yuan` 已统一为元，`Bar.volume_shares` 已统一为股。
    优先使用 amount_yuan；缺失时回退到 close × volume_shares。
    """

    if not bars:
        return 0.0
    lb = max(1, lookback)
    tail = bars[-lb:]
    vals: list[float] = []
    for b in tail:
        if b.close <= 0 or b.volume_shares <= 0:
            continue
        v = float(b.amount_yuan) if b.amount_yuan > 0 else float(b.close) * float(b.volume_shares)
        if v > 0:
            vals.append(v)
    if not vals:
        return 0.0
    return float(sum(vals) / len(vals))


def _quantile(values: list[float], q: float) -> float:
    """计算分位数（线性插值）。"""

    if not values:
        return 0.0
    x = sorted(values)
    if len(x) == 1:
        return float(x[0])
    q_clamped = min(1.0, max(0.0, q))
    idx = (len(x) - 1) * q_clamped
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return float(x[lo])
    w = idx - lo
    return float(x[lo] * (1.0 - w) + x[hi] * w)


def _build_capacity_estimate(
    *,
    watchlist: list[dict[str, object]],
    bars_by_symbol: dict[str, list[Bar]],
    cfg: BacktestConfig,
    target_exposure: float,
    adv_lookback_days: int = 20,
    safety_factor: float = 0.6,
) -> dict[str, object]:
    """基于 ADV 参与率估算策略容量，并输出分位统计。"""

    top_n = max(1, int(cfg.top_n))
    symbols = [str(row.get("symbol", "")) for row in watchlist[:top_n] if row.get("symbol")]
    weight = min(1.0 / top_n, float(cfg.max_weight_per_stock))
    # 容量估算使用名义暴露（1.0），而非当前风控暴露（可能为0/STOP状态）
    nominal_exposure = max(target_exposure, 1.0)
    target_weight = min(1.0, nominal_exposure) * weight
    if target_weight <= 0 or not symbols:
        return {
            "method": "capacity = min(adv * participation / target_weight) * safety_factor",
            "status": "unavailable",
            "reason": "no_symbols_or_zero_target_weight",
            "symbols_used": symbols,
        }

    cap_by_symbol: list[dict[str, object]] = []
    raw_caps: list[float] = []
    for sym in symbols:
        bars = bars_by_symbol.get(sym, [])
        adv = _estimate_adv_amount(bars, lookback=adv_lookback_days)
        notional_cap = adv * float(cfg.max_adv_participation)
        alloc_cap = notional_cap / target_weight if target_weight > 0 else 0.0
        if alloc_cap > 0:
            raw_caps.append(alloc_cap)
        cap_by_symbol.append(
            {
                "symbol": sym,
                "adv_amount": adv,
                "notional_cap": notional_cap,
                "alloc_cap": alloc_cap,
            }
        )

    if not raw_caps:
        return {
            "method": "capacity = min(adv * participation / target_weight) * safety_factor",
            "status": "unavailable",
            "reason": "no_positive_capacity",
            "symbols_used": symbols,
            "per_symbol": cap_by_symbol,
        }

    cap_min = min(raw_caps)
    cap_safe = cap_min * max(0.0, min(1.0, safety_factor))
    return {
        "method": "capacity = min(adv * participation / target_weight) * safety_factor",
        "status": "ok",
        "assumptions": {
            "adv_lookback_days": int(adv_lookback_days),
            "max_adv_participation": float(cfg.max_adv_participation),
            "target_weight_per_stock": target_weight,
            "safety_factor": safety_factor,
        },
        "symbols_used": symbols,
        "capacity_estimate": {
            "min_raw": cap_min,
            "safe_capacity": cap_safe,
            "p25": _quantile(raw_caps, 0.25),
            "p50": _quantile(raw_caps, 0.50),
            "p75": _quantile(raw_caps, 0.75),
            "mean": float(statistics.mean(raw_caps)),
        },
        "per_symbol": cap_by_symbol,
    }


def _clamp(value: float, low: float, high: float) -> float:
    """将数值限制在给定区间。"""

    return max(low, min(high, value))


def _build_execution_guidance(
    *,
    symbol: str,
    bars: list[Bar],
    idx: int,
    score: float,
    cfg: BacktestConfig,
    risk_state: str,
    allow_new_positions: bool,
    target_exposure: float,
    components: dict[str, float],
) -> dict[str, object]:
    """为单只候选股生成买卖价格区间与执行模板。"""

    bar = bars[min(idx, len(bars) - 1)]
    last_close = float(bar.close)
    vol = float(components.get("signal_volatility", 0.0))
    momentum_raw = float(components.get("momentum_raw", 0.0))
    total_score = float(components.get("total_score", score))

    pullback_pct = _clamp(max(0.008, vol * 1.2), 0.008, 0.05)
    chase_pct = _clamp(max(0.004, vol * 0.35), 0.004, 0.02)
    stop_pct = _clamp(max(0.03, vol * 3.2), 0.03, 0.12)
    tp1_pct = _clamp(max(0.05, vol * 4.5), 0.05, 0.18)
    tp2_pct = _clamp(max(0.08, vol * 7.0), 0.08, 0.30)

    entry_low = round(last_close * (1.0 - pullback_pct), 2)
    entry_high = round(last_close * (1.0 + chase_pct), 2)
    stop_loss = round(last_close * (1.0 - stop_pct), 2)
    take_profit_1 = round(last_close * (1.0 + tp1_pct), 2)
    take_profit_2 = round(last_close * (1.0 + tp2_pct), 2)

    if risk_state == "STOP" or not allow_new_positions:
        action = "watch_only"
        action_text = "仅观察，不开新仓"
        position_text = "0%"
    elif total_score >= 0.8:
        action = "staged_buy"
        action_text = "分两到三笔试建仓"
        position_text = f"{target_exposure * 0.35:.0%}~{target_exposure * 0.60:.0%}"
    elif total_score >= 0.2:
        action = "pilot_buy"
        action_text = "轻仓试探，确认后再加仓"
        position_text = f"{target_exposure * 0.15:.0%}~{target_exposure * 0.30:.0%}"
    else:
        action = "wait"
        action_text = "等待更优入场位置"
        position_text = "0%~10%"

    if momentum_raw >= 0.03:
        entry_style = "回踩买入优先，避免追高"
    elif momentum_raw >= 0:
        entry_style = "区间内可分批跟进"
    else:
        entry_style = "仅在回落到买入区间下沿附近考虑试仓"

    confidence = "high" if total_score >= 0.8 else ("medium" if total_score >= 0.2 else "low")
    risk_reward_1 = (take_profit_1 - last_close) / max(0.01, last_close - stop_loss)
    risk_reward_2 = (take_profit_2 - last_close) / max(0.01, last_close - stop_loss)

    return {
        "symbol": symbol,
        "last_close": last_close,
        "entry_zone": {
            "low": entry_low,
            "high": entry_high,
            "style": entry_style,
        },
        "stop_loss": stop_loss,
        "take_profit_1": take_profit_1,
        "take_profit_2": take_profit_2,
        "action": action,
        "action_text": action_text,
        "position_hint": position_text,
        "confidence": confidence,
        "risk_reward": {
            "tp1": round(risk_reward_1, 2),
            "tp2": round(risk_reward_2, 2),
        },
        "notes": [
            f"若跌破 {stop_loss:.2f}，视为本轮逻辑失效，优先止损。",
            f"若升至 {take_profit_1:.2f} 附近，可考虑先兑现部分利润。",
            f"若升至 {take_profit_2:.2f} 附近，可考虑继续减仓或移动止盈。",
        ],
    }


def _build_tranche_plan(guidance: dict[str, object]) -> list[dict[str, object]]:
    """为单票生成分批建仓模板。"""

    if str(guidance.get("action")) == "watch_only":
        return [
            {
                "step": 1,
                "trigger": "仅观察，不执行买入",
                "allocation": "0%",
                "condition": "等待风控恢复或信号增强后再评估",
            }
        ]

    zone = dict(guidance.get("entry_zone", {}))
    low = float(zone.get("low", 0.0))
    high = float(zone.get("high", 0.0))
    mid = round((low + high) / 2.0, 2) if low > 0 and high > 0 else 0.0
    position_hint = str(guidance.get("position_hint", "0%"))
    return [
        {
            "step": 1,
            "trigger": f"价格回落到 {low:.2f}~{mid:.2f}",
            "allocation": "40%",
            "condition": "仅首笔试仓，观察量价是否稳定",
        },
        {
            "step": 2,
            "trigger": f"价格重新站稳 {mid:.2f} 上方",
            "allocation": "30%",
            "condition": "分钟级信号不弱于 hold，且未跌破止损",
        },
        {
            "step": 3,
            "trigger": f"价格靠近 {high:.2f} 且信号继续增强",
            "allocation": f"剩余仓位（总目标 {position_hint}）",
            "condition": "仅在趋势延续时补足，避免一次性追高",
        },
    ]


def _build_trailing_plan(guidance: dict[str, object]) -> dict[str, object]:
    """为单票生成移动止盈规则。"""

    tp1 = float(guidance.get("take_profit_1", 0.0))
    tp2 = float(guidance.get("take_profit_2", 0.0))
    stop_loss = float(guidance.get("stop_loss", 0.0))
    return {
        "initial_stop": stop_loss,
        "after_tp1": {
            "trigger": f"触及 {tp1:.2f}",
            "action": "减仓 30%~50%，并将止损抬到成本价附近",
        },
        "after_tp2": {
            "trigger": f"触及 {tp2:.2f}",
            "action": "继续减仓，并将止损抬到 tp1 附近，采用移动止盈",
        },
        "failure_rule": f"任意阶段跌破 {stop_loss:.2f}，优先退出，不做摊平。",
    }


def _intraday_signal_map(intraday_payload: dict[str, object]) -> dict[str, dict[str, object]]:
    """构建分钟级信号索引。"""

    rows = intraday_payload.get("all_signals", [])
    out: dict[str, dict[str, object]] = {}
    if not isinstance(rows, list):
        return out
    for row in rows:
        if not isinstance(row, dict):
            continue
        sym = str(row.get("symbol", "")).strip()
        if sym:
            out[sym] = row
    return out


def _merge_execution_with_intraday(
    guidance: dict[str, object],
    intraday_row: dict[str, object] | None,
    risk_state: str,
) -> dict[str, object]:
    """将日线执行模板与分钟级信号合并为最终执行建议。"""

    merged = dict(guidance)
    intraday_signal = str((intraday_row or {}).get("signal", "unknown"))
    intraday_score = float((intraday_row or {}).get("score", 0.0) or 0.0)
    if risk_state == "STOP":
        final_action = "watch_only"
        final_text = "风控 STOP，分钟级结果仅供观察"
    elif intraday_signal == "strong_buy":
        final_action = str(guidance.get("action"))
        final_text = "日线和分钟级共振，可按分批模板执行"
    elif intraday_signal == "buy":
        final_action = str(guidance.get("action"))
        final_text = "可按买入区间轻仓试探，确认后再补仓"
    elif intraday_signal == "hold":
        final_action = "wait"
        final_text = "日线可跟踪，但分钟级未确认，优先等回踩"
    else:
        final_action = "avoid_chasing"
        final_text = "分钟级偏弱，避免追高或延后执行"

    merged["intraday_confirmation"] = {
        "signal": intraday_signal,
        "score": intraday_score,
    }
    merged["final_action"] = final_action
    merged["final_action_text"] = final_text
    merged["tranche_plan"] = _build_tranche_plan(guidance)
    merged["trailing_plan"] = _build_trailing_plan(guidance)
    return merged


def _build_holding_management_plan(
    *,
    holding: dict[str, object],
    guidance: dict[str, object] | None,
    intraday_row: dict[str, object] | None,
    risk_state: str,
) -> dict[str, object]:
    """为当前持仓生成管理动作建议。"""

    symbol = str(holding.get("symbol", ""))
    last_close = float(holding.get("last_close", 0.0) or 0.0)
    intraday_signal = str((intraday_row or {}).get("signal", "unknown"))
    intraday_score = float((intraday_row or {}).get("score", 0.0) or 0.0)

    if guidance is None:
        return {
            "symbol": symbol,
            "action": "hold_review",
            "action_text": "缺少价格模板，先人工复核后处理",
            "intraday_confirmation": {"signal": intraday_signal, "score": intraday_score},
        }

    stop_loss = float(guidance.get("stop_loss", 0.0) or 0.0)
    tp1 = float(guidance.get("take_profit_1", 0.0) or 0.0)
    tp2 = float(guidance.get("take_profit_2", 0.0) or 0.0)

    if stop_loss > 0 and last_close <= stop_loss:
        action = "stop_loss_exit"
        action_text = f"跌破止损 {stop_loss:.2f}，优先退出"
    elif tp2 > 0 and last_close >= tp2:
        action = "take_profit_reduce_more"
        action_text = f"触及第二止盈 {tp2:.2f}，继续减仓并上移止损"
    elif tp1 > 0 and last_close >= tp1:
        action = "take_profit_partial"
        action_text = f"触及第一止盈 {tp1:.2f}，先兑现部分利润"
    elif risk_state == "STOP":
        if intraday_signal in {"avoid", "hold", "unknown"}:
            action = "reduce_on_strength"
            action_text = "总风控 STOP，持仓以反弹减仓和防守为主"
        else:
            action = "hold_no_add"
            action_text = "总风控 STOP，允许观察持仓但不加仓"
    elif intraday_signal == "avoid":
        action = "tighten_stop"
        action_text = "分钟级转弱，收紧止损并降低仓位"
    else:
        action = "hold_manage"
        action_text = "持有观察，按移动止盈规则管理"

    return {
        "symbol": symbol,
        "last_close": last_close,
        "stop_loss": stop_loss,
        "take_profit_1": tp1,
        "take_profit_2": tp2,
        "action": action,
        "action_text": action_text,
        "intraday_confirmation": {"signal": intraday_signal, "score": intraday_score},
    }


def _build_daily_action_list(
    *,
    holdings_plan: list[dict[str, object]],
    entry_plan: list[dict[str, object]],
) -> list[dict[str, object]]:
    """汇总今日操作清单。"""

    actions: list[dict[str, object]] = []
    for row in holdings_plan:
        actions.append(
            {
                "symbol": row["symbol"],
                "scope": "holding",
                "action": row["action"],
                "note": row["action_text"],
            }
        )
    for row in entry_plan:
        actions.append(
            {
                "symbol": row["symbol"],
                "scope": "watchlist",
                "action": row["final_action"],
                "note": row["final_action_text"],
            }
        )
    return actions


def main() -> None:
    """主流程。"""

    args = _parse_args()
    token = args.token.strip() or get_tushare_token_from_env()
    if not token:
        raise ValueError("missing token. pass --token or set env TUSHARE_TOKEN")

    params_file = _resolve_params_file(Path(args.params_file))
    best, engine = _load_params(params_file)
    cfg = _build_config(best, engine)
    multifactor_cache_dir = Path(str(args.multifactor_cache_dir)).expanduser()
    multifactor_cache_dir.mkdir(parents=True, exist_ok=True)

    symbols, universe_meta = _resolve_symbols(token, args)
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
    bars_all = load_daily_bars(args.data_dir)
    bars_all = _clip_bars_to_end(bars_all, args.end)
    selected = set(symbols)
    bars_by_symbol = {k: v for k, v in bars_all.items() if k in selected and v}
    if not bars_by_symbol:
        raise ValueError("no bars loaded for selected symbols")

    cache_manager = SignalCacheManager(bars_by_symbol)

    # 以全市场可用的最新索引计算分数，缺少历史的个股自动跳过。
    score_idx = max(len(v) for v in bars_by_symbol.values()) - 1
    asof = max(v[min(score_idx, len(v) - 1)].dt for v in bars_by_symbol.values())

    factor_scores: dict[str, dict[str, float]] = {}
    if cfg.enable_multifactor:
        factor_scores = build_multifactor_scores(
            token=token,
            symbols=list(bars_by_symbol.keys()),
            bars_by_symbol=bars_by_symbol,
            asof_date=asof.isoformat(),
            cache_dir=str(multifactor_cache_dir),
            retries=args.download_retries,
            retry_sleep_seconds=args.retry_sleep,
        )

    ranked = compute_momentum(
        bars_by_symbol=bars_by_symbol,
        idx=score_idx,
        config=cfg,
        factor_scores_by_symbol=factor_scores if cfg.enable_multifactor else None,
    )
    watch_n = max(1, int(args.watchlist_size))
    watchlist: list[dict[str, object]] = []
    execution_guidance: list[dict[str, object]] = []
    for symbol, score in ranked[:watch_n]:
        bars = bars_by_symbol.get(symbol, [])
        if not bars:
            continue
        bar = bars[min(score_idx, len(bars) - 1)]
        comps = _compute_components(symbol, bars, min(score_idx, len(bars) - 1), cfg, factor_scores) or {}
        watchlist.append(
            {
                "symbol": symbol,
                "score": float(score),
                "last_close": float(bar.close),
                "industry": "UNKNOWN",
                "components": comps,
            }
        )

    # 拉取行业映射并补全到清单中，便于解释行业集中度。
    industry_map = fetch_industry_map(token, list(bars_by_symbol.keys()))
    industry_map = {k: _repair_text(str(v)) for k, v in industry_map.items()}
    for row in watchlist:
        row["industry"] = str(industry_map.get(str(row["symbol"]), "UNKNOWN"))

    # 运行一次回测，提取最新持仓快照用于“当前组合”展示。
    benchmark_weights = fetch_benchmark_industry_weights(
        token=token,
        index_code=args.benchmark,
        snapshot_date=args.universe_date.strip() or args.start,
    )
    result = run_backtest(
        bars_by_symbol=bars_by_symbol,
        config=cfg,
        industry_by_symbol=industry_map,
        benchmark_industry_weights=benchmark_weights,
        industry_dev_cap=_as_float(best, "industry_dev_cap", 1.0),
        factor_scores_by_symbol=factor_scores if cfg.enable_multifactor else None,
        signal_cache=cache_manager.get_cache(cfg),
    )
    last_holdings = result.holdings_snapshots[-1] if result.holdings_snapshots else {}
    market_values: dict[str, float] = {}
    for symbol, shares in last_holdings.items():
        bars = bars_by_symbol.get(symbol, [])
        if not bars:
            continue
        px = bars[min(score_idx, len(bars) - 1)].close
        market_values[symbol] = float(px * shares)
    total_mv = sum(market_values.values())
    holdings = []
    for symbol, shares in sorted(last_holdings.items(), key=lambda x: market_values.get(x[0], 0.0), reverse=True):
        px = bars_by_symbol[symbol][min(score_idx, len(bars_by_symbol[symbol]) - 1)].close
        mv = market_values.get(symbol, 0.0)
        holdings.append(
            {
                "symbol": symbol,
                "shares": int(shares),
                "last_close": float(px),
                "market_value": float(mv),
                "weight": float(mv / total_mv) if total_mv > 0 else 0.0,
                "industry": str(industry_map.get(symbol, "UNKNOWN")),
            }
        )

    report_dir = Path(args.report_dir)
    plan = _load_daily_plan(Path(args.daily_plan_file))
    intraday_payload = _load_intraday_payload(Path(args.intraday_file))
    intraday_map = _intraday_signal_map(intraday_payload)
    risk_state_raw, recommendation_raw, allow_new_positions, target_exposure, risk_context_source = _resolve_risk_context(
        plan=plan,
        report_dir=report_dir,
    )
    risk_state = _repair_text(risk_state_raw)
    recommendation = _repair_text(recommendation_raw)
    final_execution_plan: list[dict[str, object]] = []
    guidance_by_symbol: dict[str, dict[str, object]] = {}
    for row in watchlist:
        sym = str(row["symbol"])
        bars = bars_by_symbol.get(sym, [])
        if not bars:
            continue
        guidance = _build_execution_guidance(
                symbol=sym,
                bars=bars,
                idx=min(score_idx, len(bars) - 1),
                score=float(row["score"]),
                cfg=cfg,
                risk_state=risk_state,
                allow_new_positions=allow_new_positions,
                target_exposure=target_exposure,
                components=dict(row.get("components", {})),
            )
        execution_guidance.append(guidance)
        guidance_by_symbol[sym] = guidance
        final_execution_plan.append(
            _merge_execution_with_intraday(
                guidance,
                intraday_map.get(sym),
                risk_state,
            )
        )

    holding_management_plan: list[dict[str, object]] = []
    for holding in holdings:
        sym = str(holding["symbol"])
        guidance = guidance_by_symbol.get(sym)
        if guidance is None:
            bars = bars_by_symbol.get(sym, [])
            comps = _compute_components(sym, bars, min(score_idx, len(bars) - 1), cfg, factor_scores) or {}
            if bars:
                guidance = _build_execution_guidance(
                    symbol=sym,
                    bars=bars,
                    idx=min(score_idx, len(bars) - 1),
                    score=float(comps.get("total_score", 0.0)),
                    cfg=cfg,
                    risk_state=risk_state,
                    allow_new_positions=allow_new_positions,
                    target_exposure=target_exposure,
                    components=comps,
                )
        holding_management_plan.append(
            _build_holding_management_plan(
                holding=holding,
                guidance=guidance,
                intraday_row=intraday_map.get(sym),
                risk_state=risk_state,
            )
        )

    daily_action_list = _build_daily_action_list(
        holdings_plan=holding_management_plan,
        entry_plan=final_execution_plan,
    )

    capacity_estimate = _build_capacity_estimate(
        watchlist=watchlist,
        bars_by_symbol=bars_by_symbol,
        cfg=cfg,
        target_exposure=target_exposure,
        adv_lookback_days=int(cfg.impact_adv_lookback_days),
        safety_factor=0.6,
    )

    top5 = [str(x["symbol"]) for x in watchlist[:5]]
    interpretation = _build_interpretation(
        recommendation=recommendation,
        risk_state=risk_state,
        allow_new_positions=allow_new_positions,
        top5=top5,
        objective=args.objective,
    )

    run_id = build_run_id()
    report_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "run_id": run_id,
        "asof": asof.isoformat(),
        "objective": args.objective,
        "risk_state": risk_state,
        "recommendation": recommendation,
        "allow_new_positions": allow_new_positions,
        "target_exposure": target_exposure,
        "risk_context_source": risk_context_source,
        "params_file": str(params_file),
        "params": best,
        "engine_config": asdict(cfg),
        "universe_size": len(symbols),
        "universe_build": {
            **universe_meta,
            "resolved_preview": symbols[:30],
        },
        "strategy_metrics": {
            "total_return": result.report.total_return,
            "annual_return": result.report.annual_return,
            "max_drawdown": result.report.max_drawdown,
            "sharpe": result.report.sharpe,
            "turnover": result.report.turnover,
        },
        "capacity_estimate": capacity_estimate,
        "portfolio_holdings": holdings,
        "watchlist_top": watchlist,
        "execution_guidance": execution_guidance,
        "final_execution_plan": final_execution_plan,
        "holding_management_plan": holding_management_plan,
        "daily_action_list": daily_action_list,
        "interpretation": interpretation,
    }

    # 置信度评级 —— T6：补齐 OOS / stress / IC / param_stability 4 个维度
    ranked_for_confidence = [(str(w["symbol"]), float(w["score"])) for w in watchlist]
    gate_rows = plan.get("gate", [])
    gate_pass_ratio = (
        sum(1 for r in gate_rows if bool(r.get("pass", False))) / len(gate_rows)
        if gate_rows else 1.0
    )
    confidence_dims = _load_confidence_dimensions(report_dir)
    confidence_advices = build_advice_with_confidence(
        ranked_for_confidence,
        oos_cum_return=confidence_dims["oos_cum_return"],
        stress_robust_score=confidence_dims["stress_robust_score"],
        factor_ic=confidence_dims["factor_ic"],
        param_stability_score=confidence_dims["param_stability_score"],
        gate_pass_ratio=gate_pass_ratio,
        risk_state=risk_state,
    )
    payload["confidence"] = [
        {"symbol": a.symbol, "confidence": a.confidence, "score": a.score, "reasoning": a.reasoning}
        for a in confidence_advices
    ]
    payload["confidence_dimensions"] = confidence_dims

    # T6：单票置信度作为入仓硬门槛 —— LOW 拒绝新开仓。
    # 已持仓的处置（卖出/减仓）不受影响，避免阻碍风控退出；只屏蔽 pilot_buy / staged_buy 等新增仓动作。
    held_symbols = {str(h.get("symbol", "")).strip() for h in holdings if isinstance(h, dict)}
    confidence_by_symbol = {a.symbol: a.confidence for a in confidence_advices}
    new_position_actions = {"staged_buy", "pilot_buy", "buy", "add_position"}
    low_confidence_blocked: list[str] = []
    for guidance in final_execution_plan:
        if not isinstance(guidance, dict):
            continue
        sym = str(guidance.get("symbol") or "").strip()
        if not sym or sym in held_symbols:
            continue
        action = str(guidance.get("action") or "").strip()
        if action not in new_position_actions:
            continue
        if confidence_by_symbol.get(sym) == "LOW":
            guidance["action"] = "hold_off_low_confidence"
            guidance["final_action"] = "hold_off_low_confidence"
            guidance["confidence_gate_blocked"] = True
            existing_notes = guidance.get("action_notes") or []
            if not isinstance(existing_notes, list):
                existing_notes = [str(existing_notes)]
            existing_notes.append("单票置信度 LOW，拒绝新开仓（T6 硬门槛）")
            guidance["action_notes"] = existing_notes
            low_confidence_blocked.append(sym)
    if low_confidence_blocked:
        payload["confidence_gate_blocked_new_positions"] = low_confidence_blocked
        print(
            f"[T6] 因置信度 LOW 拒绝 {len(low_confidence_blocked)} 个新开仓建议: "
            + ", ".join(low_confidence_blocked)
        )
    if confidence_advices:
        advice_prices = {
            str(w["symbol"]): float(w["last_close"]) for w in watchlist
        }
        save_advice_record(
            advice_file=report_dir / "advice_tracking" / "advice_records.json",
            advices=confidence_advices,
            prices=advice_prices,
        )

    json_path = report_dir / f"stock_advice_{run_id}.json"
    md_path = report_dir / f"stock_advice_{run_id}.md"
    latest_json = report_dir / "stock_advice_latest.json"
    latest_md = report_dir / "stock_advice_latest.md"
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        "# \u6536\u76ca\u4f18\u5148\u9009\u80a1\u5efa\u8bae",
        "",
        f"- run_id: {run_id}",
        f"- asof: {asof.isoformat()}",
        f"- objective: {args.objective}",
        f"- risk_state: {risk_state}",
        f"- recommendation: {recommendation}",
        f"- allow_new_positions: {allow_new_positions}",
        f"- target_exposure: {target_exposure:.2%}",
        f"- universe_size: {len(symbols)}",
        "",
        "## \u7b56\u7565\u6307\u6807",
        f"- annual_return: {result.report.annual_return:.2%}",
        f"- max_drawdown: {result.report.max_drawdown:.2%}",
        f"- sharpe: {result.report.sharpe:.2f}",
        f"- turnover: {result.report.turnover:.2f}",
        "",
        "## \u5bb9\u91cf\u4f30\u7b97",
    ]
    cap = capacity_estimate.get("capacity_estimate", {}) if isinstance(capacity_estimate, dict) else {}
    if capacity_estimate.get("status") == "ok":
        md_lines.extend(
            [
                f"- safe_capacity: {float(cap.get('safe_capacity', 0.0)):.2f}",
                f"- p50_capacity: {float(cap.get('p50', 0.0)):.2f}",
                f"- p75_capacity: {float(cap.get('p75', 0.0)):.2f}",
            ]
        )
    else:
        md_lines.append(f"- status: {capacity_estimate.get('status', 'unavailable')}")

    md_lines.extend(
        [
            "",
        "## \u5f53\u524d\u6301\u4ed3",
        ]
    )
    if holdings:
        for i, h in enumerate(holdings, start=1):
            md_lines.append(
                f"- {i}. {h['symbol']} ({h['industry']}): weight={h['weight']:.2%}, shares={h['shares']}, close={h['last_close']:.2f}"
            )
    else:
        md_lines.append("- \u5f53\u524d\u65e0\u6301\u4ed3")

    md_lines.extend(["", f"## \u89c2\u5bdf\u6e05\u5355 Top{len(watchlist)}"])
    for i, w in enumerate(watchlist, start=1):
        c = w["components"]
        md_lines.append(
            f"- {i}. {w['symbol']} ({w['industry']}): score={w['score']:.6f}, close={w['last_close']:.2f}, "
            f"tech={float(c.get('tech_score', 0.0)):.4f}, fund={float(c.get('fundamental_score', 0.0)):.4f}, "
            f"event={float(c.get('event_score', 0.0)):.4f}, alt={float(c.get('alternative_score', 0.0)):.4f}, "
            f"inst={float(c.get('institutional_score', 0.0)):.4f}, chip={float(c.get('chip_score', 0.0)):.4f}"
        )

    md_lines.extend(["", "## 执行模板"])
    for i, g in enumerate(execution_guidance, start=1):
        zone = g["entry_zone"]
        rr = g["risk_reward"]
        md_lines.append(
            f"- {i}. {g['symbol']}: entry={zone['low']:.2f}~{zone['high']:.2f}, "
            f"stop={g['stop_loss']:.2f}, tp1={g['take_profit_1']:.2f}, tp2={g['take_profit_2']:.2f}, "
            f"action={g['action_text']}, position_hint={g['position_hint']}, "
            f"rr1={rr['tp1']:.2f}, rr2={rr['tp2']:.2f}, style={zone['style']}"
        )

    md_lines.extend(["", "## 最终执行建议"])
    for i, g in enumerate(final_execution_plan, start=1):
        intraday = g.get("intraday_confirmation", {})
        md_lines.append(
            f"- {i}. {g['symbol']}: final_action={g['final_action']}, intraday_signal={intraday.get('signal')}, "
            f"intraday_score={float(intraday.get('score', 0.0)):.4f}, note={g['final_action_text']}"
        )
        tranche = g.get("tranche_plan", [])
        for step in tranche:
            md_lines.append(
                f"  - step{step['step']}: trigger={step['trigger']}, allocation={step['allocation']}, condition={step['condition']}"
            )
        trailing = g.get("trailing_plan", {})
        md_lines.append(
            f"  - trailing: initial_stop={trailing.get('initial_stop')}, "
            f"after_tp1={trailing.get('after_tp1', {}).get('action')}, "
            f"after_tp2={trailing.get('after_tp2', {}).get('action')}"
        )

    md_lines.extend(["", "## 持仓管理"])
    for i, row in enumerate(holding_management_plan, start=1):
        intraday = row.get("intraday_confirmation", {})
        md_lines.append(
            f"- {i}. {row['symbol']}: action={row['action']}, last_close={float(row.get('last_close', 0.0)):.2f}, "
            f"stop={float(row.get('stop_loss', 0.0)):.2f}, tp1={float(row.get('take_profit_1', 0.0)):.2f}, "
            f"tp2={float(row.get('take_profit_2', 0.0)):.2f}, intraday_signal={intraday.get('signal')}, "
            f"note={row['action_text']}"
        )

    md_lines.extend(["", "## 今日操作清单"])
    for i, row in enumerate(daily_action_list, start=1):
        md_lines.append(
            f"- {i}. {row['symbol']} [{row['scope']}]: action={row['action']}, note={row['note']}"
        )

    md_lines.extend(["", "## \u7ed3\u679c\u89e3\u8bfb"])
    for line in interpretation:
        md_lines.append(f"- {line}")
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    latest_json.write_text(json_path.read_text(encoding="utf-8"), encoding="utf-8")
    latest_md.write_text(md_path.read_text(encoding="utf-8"), encoding="utf-8")

    archive_paths = save_formatted_run(
        report_dir=report_dir,
        run_prefix="stock_advice_run",
        title="A\u80a1\u6536\u76ca\u4f18\u5148\u9009\u80a1\u5efa\u8bae\u5f52\u6863",
        run_id=run_id,
        summary={
            "asof": asof.isoformat(),
            "objective": args.objective,
            "risk_state": risk_state,
            "recommendation": recommendation,
            "allow_new_positions": allow_new_positions,
            "target_exposure": target_exposure,
            "universe_size": len(symbols),
            "watchlist_size": len(watchlist),
            "capacity_safe": float(cap.get("safe_capacity", 0.0)) if cap else 0.0,
            "capacity_p50": float(cap.get("p50", 0.0)) if cap else 0.0,
        },
        interpretation=interpretation,
        details={
            "annual_return": result.report.annual_return,
            "max_drawdown": result.report.max_drawdown,
            "sharpe": result.report.sharpe,
            "turnover": result.report.turnover,
            "execution_guidance_count": len(execution_guidance),
            "final_execution_plan_count": len(final_execution_plan),
            "holding_management_plan_count": len(holding_management_plan),
            "daily_action_list_count": len(daily_action_list),
        },
        attachments={
            "stock_advice_json": str(json_path),
            "stock_advice_md": str(md_path),
            "stock_advice_latest_json": str(latest_json),
            "stock_advice_latest_md": str(latest_md),
        },
    )

    print("=== Stock Advice ===")
    print(f"As of          : {asof.isoformat()}")
    print(f"Risk State     : {risk_state}")
    print(f"Recommendation : {recommendation}")
    print(f"Allow New Pos  : {allow_new_positions}")
    print(f"Target Exposure: {target_exposure:.2%}")
    print(f"Watchlist Size : {len(watchlist)}")
    print(f"Advice JSON    : {json_path}")
    print(f"Advice MD      : {md_path}")
    print(f"Latest JSON    : {latest_json}")
    print(f"Latest MD      : {latest_md}")
    print(f"Archive MD     : {archive_paths['md']}")
    print(f"Archive JSON   : {archive_paths['json']}")

    # ── 审计日志 ────────────────────────────────────────────────────────
    try:
        advice_symbols = [str(w["symbol"]) for w in watchlist]
        audit_entry = build_audit_entry(
            advice_type="stock_advice",
            symbols=advice_symbols,
            data_asof=asof.isoformat(),
            universe_symbols=symbols,
            params=best,
            params_source=str(params_file),
            risk_state=risk_state,
            allow_new_positions=allow_new_positions,
            action_summary=f"watchlist={len(watchlist)}, guidance={len(execution_guidance)}",
        )
        append_audit_log(audit_entry, report_dir)
        print(f"Audit Entry    : {audit_entry.entry_id}")
    except Exception as exc:
        print(f"[WARN] 审计日志写入失败: {exc}")

    # ── 建议输出分层 ────────────────────────────────────────────────────
    try:
        risk_level = classify_risk_level(
            max_drawdown=result.report.max_drawdown,
            sharpe=result.report.sharpe,
            risk_state=risk_state,
        )
        # 适当性检查 —— 使用自用画像（可接受最大回撤 30%）
        suit_result = check_suitability(
            PROFILE_TEMPLATES["self_use_30dd"],
            strategy_max_drawdown=result.report.max_drawdown,
            strategy_sharpe=result.report.sharpe,
            rebalance_frequency="weekly",
            risk_state=risk_state,
        )
        payload["suitability"] = suit_result.to_dict()
        if not suit_result.is_suitable:
            print(f"Suitability    : NOT suitable - {'; '.join(suit_result.warnings)}")
        else:
            print(f"Suitability    : suitable (risk_level={suit_result.risk_level})")
        save_layered_reports(
            payload,
            report_dir,
            risk_level=risk_level,
            prefix="stock_advice",
        )
        print(f"Output Layer   : internal + external (risk_level={risk_level})")
    except Exception as exc:
        print(f"[WARN] 输出分层失败: {exc}")
    _refresh_copilot_report("stock_advice")


if __name__ == "__main__":
    main()
