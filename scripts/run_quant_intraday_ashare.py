"""A股分钟级量化分析脚本（Ashare 数据源）。

说明：
1) 使用 Ashare.get_price 获取分钟线（1m/5m/15m/30m/60m）。
2) 在现有日线选股池基础上做短周期信号评分与排序。
3) 输出结构化 JSON/Markdown，并更新 latest 文件用于下游流程读取。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import os
import statistics
import subprocess
import sys
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.archive import build_run_id, save_formatted_run

ASHARE_RAW_URL = "https://raw.githubusercontent.com/mpquant/Ashare/main/Ashare.py"


def _refresh_copilot_report(trigger: str) -> None:
    script = ROOT / "scripts" / "run_copilot_analysis.sh"
    if os.environ.get("COPILOT_ANALYSIS_SKIP_AUTO_REFRESH") == "1":
        return
    try:
        subprocess.run(["bash", str(script), "--trigger", trigger], check=True, cwd=ROOT)
    except Exception as exc:
        print(f"[WARN] copilot_analysis refresh failed ({trigger}): {exc}")


def _parse_args() -> argparse.Namespace:
    """解析命令行参数。"""

    parser = argparse.ArgumentParser(description="A股分钟级量化分析（Ashare）")
    parser.add_argument("--symbols", default="", help="逗号分隔股票列表，留空时读取 stock_advice_latest.json")
    parser.add_argument("--symbols-file", default="", help="每行一个股票代码")
    parser.add_argument("--watchlist-size", type=int, default=20, help="从 latest 里最多读取多少只")
    parser.add_argument("--frequency", default="15m", choices=["1m", "5m", "15m", "30m", "60m"])
    parser.add_argument("--count", type=int, default=240, help="每只票拉取的分钟K数量")
    parser.add_argument("--momentum-bars", type=int, default=8, help="动量回看bar数")
    parser.add_argument("--vol-bars", type=int, default=20, help="波动回看bar数")
    parser.add_argument("--breakout-bars", type=int, default=20, help="突破回看bar数")
    parser.add_argument("--top-k", type=int, default=10, help="输出前N只")
    parser.add_argument("--objective", default="return_first", choices=["return_first", "balanced"])
    parser.add_argument("--report-dir", default="reports/quant_mvp")
    parser.add_argument("--stock-advice-file", default="reports/quant_mvp/stock_advice_latest.json")
    parser.add_argument("--daily-plan-file", default="reports/quant_mvp/daily_execution_plan_latest.json")
    parser.add_argument(
        "--pipeline-file",
        default="",
        help="主流程汇总 JSON；留空时自动选择 T-1 稳定日线管线，避免盘中当日数据覆盖 latest",
    )
    parser.add_argument("--ashare-path", default="", help="本地 Ashare.py 路径")
    parser.add_argument("--bootstrap-ashare", action="store_true", help="本地缺失时自动下载 Ashare.py")
    return parser.parse_args()


def _ensure_ashare_module(ashare_path: str, bootstrap: bool) -> ModuleType:
    """加载 Ashare 模块；必要时自动下载到缓存目录。"""

    candidates: list[Path] = []
    if ashare_path.strip():
        candidates.append(Path(ashare_path.strip()))
    candidates.append(ROOT / "third_party" / "Ashare.py")
    candidates.append(ROOT / ".cache" / "Ashare.py")

    for path in candidates:
        if path.exists():
            spec = importlib.util.spec_from_file_location("Ashare", path)
            if spec is None or spec.loader is None:
                continue
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module

    # 尝试直接导入（用户可能已自行安装）。
    try:
        import Ashare as module  # type: ignore

        return module
    except ImportError:
        pass

    if not bootstrap:
        raise ImportError("未找到 Ashare.py，请提供 --ashare-path 或使用 --bootstrap-ashare")

    cache_path = ROOT / ".cache" / "Ashare.py"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(ASHARE_RAW_URL, timeout=20) as resp:
        content = resp.read()
    cache_path.write_bytes(content)

    spec = importlib.util.spec_from_file_location("Ashare", cache_path)
    if spec is None or spec.loader is None:
        raise ImportError("下载 Ashare.py 后加载失败")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _to_ashare_symbol(symbol: str) -> str:
    """将 ts_code 格式转换为 Ashare 可识别格式。"""

    s = symbol.strip()
    if not s:
        return s
    if "." in s:
        code, suffix = s.split(".", 1)
        suffix_u = suffix.upper()
        if suffix_u in {"SH", "XSHG"}:
            return f"{code}.XSHG"
        if suffix_u in {"SZ", "XSHE"}:
            return f"{code}.XSHE"
        return s
    if s.startswith(("sh", "sz")):
        return s
    # 默认按沪市兜底，避免空值。
    return f"{s}.XSHG"


def _load_symbols(args: argparse.Namespace) -> list[str]:
    """加载待分析股票列表。"""

    if args.symbols.strip():
        return [x.strip() for x in args.symbols.split(",") if x.strip()]

    if args.symbols_file.strip():
        text = Path(args.symbols_file).read_text(encoding="utf-8")
        merged = text.replace("\r", "\n")
        out = [x.strip() for x in merged.split("\n") if x.strip()]
        if out:
            return out

    latest = Path(args.stock_advice_file)
    if latest.exists():
        payload = json.loads(latest.read_text(encoding="utf-8"))
        watch = payload.get("watchlist_top") or payload.get("watchlist_top15") or []
        symbols: list[str] = []
        for row in watch[: max(1, int(args.watchlist_size))]:
            if isinstance(row, dict):
                sym = str(row.get("symbol", "")).strip()
                if sym:
                    symbols.append(sym)
        if symbols:
            return symbols

    raise ValueError("未解析到股票列表，请传 --symbols 或 --symbols-file")


def _load_daily_plan(plan_file: Path) -> dict[str, Any]:
    """读取每日执行计划。"""

    if not plan_file.exists():
        return {}
    payload = json.loads(plan_file.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        return {}
    return payload


def _load_json(path: Path) -> dict[str, Any]:
    """读取 JSON dict，失败时返回空 dict。"""

    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _parse_iso_date(value: Any) -> date | None:
    """解析 YYYY-MM-DD 日期。"""

    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _pipeline_window_end(payload: dict[str, Any]) -> date | None:
    eval_universe = payload.get("eval_universe")
    if isinstance(eval_universe, dict):
        return _parse_iso_date(eval_universe.get("window_end"))
    return None


def _resolve_pipeline_context(report_dir: Path, pipeline_file: str, today: date | None = None) -> dict[str, Any]:
    """选择盘中使用的主流程上下文。

    盘中默认使用截至 T-1 的稳定日线主流程，避免当日未完整日线运行覆盖 latest 后
    把战略层结论误判为 FAIL。
    """

    if pipeline_file.strip():
        path = Path(pipeline_file.strip())
        payload = _load_json(path)
        return {
            "source_path": str(path),
            "run_id": payload.get("run_id"),
            "decision": str(payload.get("decision", "UNKNOWN")),
            "final_eval_tag": payload.get("final_eval_tag"),
            "window_end": str((payload.get("eval_universe") or {}).get("window_end", "")) if isinstance(payload.get("eval_universe"), dict) else "",
            "is_stable_for_intraday": True,
            "source_policy": "explicit",
        }

    stable_cutoff = (today or datetime.now().date()) - timedelta(days=1)
    candidates: list[tuple[date, float, Path, dict[str, Any]]] = []
    for path in report_dir.glob("daily_pipeline_*/pipeline_summary.json"):
        if path.parent.name == "daily_pipeline_latest":
            continue
        payload = _load_json(path)
        end_dt = _pipeline_window_end(payload)
        if end_dt is None or end_dt > stable_cutoff:
            continue
        candidates.append((end_dt, path.stat().st_mtime, path, payload))

    if candidates:
        _, _, path, payload = sorted(candidates, key=lambda x: (x[0], x[1]), reverse=True)[0]
        end_dt = _pipeline_window_end(payload)
        return {
            "source_path": str(path),
            "run_id": payload.get("run_id"),
            "decision": str(payload.get("decision", "UNKNOWN")),
            "final_eval_tag": payload.get("final_eval_tag"),
            "window_end": end_dt.isoformat() if end_dt else "",
            "is_stable_for_intraday": True,
            "source_policy": "stable_t_minus_1",
        }

    fallback = report_dir / "daily_pipeline_latest" / "pipeline_summary.json"
    payload = _load_json(fallback)
    end_dt = _pipeline_window_end(payload)
    return {
        "source_path": str(fallback),
        "run_id": payload.get("run_id"),
        "decision": str(payload.get("decision", "UNKNOWN")),
        "final_eval_tag": payload.get("final_eval_tag"),
        "window_end": end_dt.isoformat() if end_dt else "",
        "is_stable_for_intraday": bool(end_dt and end_dt <= stable_cutoff),
        "source_policy": "latest_fallback",
    }


def _reuse_latest_intraday_rows(report_dir: Path, today: date | None = None) -> tuple[list[dict[str, Any]], int, str]:
    """实时分钟源不可用时，复用同日 latest 信号。"""

    latest = _load_json(report_dir / "intraday_advice_latest.json")
    generated_dt = _parse_iso_date(latest.get("generated_at"))
    if generated_dt != (today or datetime.now().date()):
        return [], 0, ""
    rows = latest.get("all_signals")
    if not isinstance(rows, list):
        return [], 0, ""
    clean_rows = [row for row in rows if isinstance(row, dict) and row.get("symbol")]
    if not clean_rows:
        return [], 0, ""
    return clean_rows, int(latest.get("data_ok_count", len(clean_rows)) or len(clean_rows)), str(latest.get("run_id", ""))


def _safe_float(value: Any, default: float = 0.0) -> float:
    """安全转 float。"""

    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _repair_text(text: str) -> str:
    """修复常见中文乱码（UTF-8 被误按 GBK 解码）。"""

    if not text:
        return text
    hints = ("锛", "銆", "鏆", "鍏", "涓", "浜", "鏈", "鐢")
    if not any(h in text for h in hints):
        return text
    for enc in ("gb18030", "gbk"):
        try:
            fixed = text.encode(enc, errors="ignore").decode("utf-8", errors="ignore")
        except (UnicodeDecodeError, UnicodeEncodeError):
            continue
        if fixed and fixed != text:
            return fixed
    return text


def _pct_returns(closes: list[float]) -> list[float]:
    """计算简单收益率序列。"""

    out: list[float] = []
    for i in range(1, len(closes)):
        prev = closes[i - 1]
        cur = closes[i]
        if prev <= 0 or cur <= 0:
            continue
        out.append(cur / prev - 1.0)
    return out


def _zscore(last_value: float, series: list[float]) -> float:
    """计算末值相对历史序列的 z-score。"""

    clean = [x for x in series if math.isfinite(x)]
    if len(clean) < 5:
        return 0.0
    mean = statistics.mean(clean)
    std = statistics.pstdev(clean)
    if std <= 1e-12:
        return 0.0
    z = (last_value - mean) / std
    return max(-3.0, min(3.0, z))


def _score_row(
    *,
    close: list[float],
    high: list[float],
    volume: list[float],
    momentum_bars: int,
    vol_bars: int,
    breakout_bars: int,
    objective: str,
) -> dict[str, float]:
    """计算分钟级信号与总分。"""

    last_close = close[-1]
    mom_idx = max(0, len(close) - 1 - max(1, momentum_bars))
    mom = 0.0 if close[mom_idx] <= 0 else (last_close / close[mom_idx] - 1.0)

    returns = _pct_returns(close)
    vol_window = returns[-max(5, vol_bars) :]
    vol = statistics.pstdev(vol_window) if len(vol_window) >= 2 else 0.0

    bk = max(2, breakout_bars)
    recent_high = max(high[-bk:])
    breakout = 0.0 if recent_high <= 0 else (last_close / recent_high - 1.0)

    vol_hist = volume[-max(20, breakout_bars) :]
    vol_z = _zscore(volume[-1], vol_hist)

    if objective == "return_first":
        total = 0.65 * mom + 0.20 * breakout + 0.15 * vol_z - 0.20 * vol
    else:
        total = 0.45 * mom + 0.15 * breakout + 0.10 * vol_z - 0.35 * vol

    return {
        "momentum": mom,
        "intraday_vol": vol,
        "breakout": breakout,
        "volume_z": vol_z,
        "score": total,
    }


def _signal_level(score: float, momentum: float) -> str:
    """根据分数与动量输出离散信号。"""

    if score >= 0.12 and momentum > 0:
        return "strong_buy"
    if score >= 0.04 and momentum > -0.005:
        return "buy"
    if score <= -0.04:
        return "avoid"
    return "hold"


def _build_intraday_decision(
    *,
    pipeline_decision: str,
    risk_state: str,
    allow_new_positions: bool,
    target_exposure: float,
    top_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """合成主流程、日内风控与分钟信号，输出盘中执行动作。"""

    strategic = pipeline_decision.upper()
    risk = risk_state.upper()
    signals = [str(row.get("signal", "unknown")) for row in top_rows]
    buy_count = sum(1 for s in signals if s in {"strong_buy", "buy"})
    hold_count = sum(1 for s in signals if s == "hold")

    if strategic == "FAIL":
        return {
            "status": "BLOCKED",
            "action": "no_new_positions",
            "new_position_permission": "forbidden",
            "position_scale": 0.0,
            "reason": "主流程为 FAIL，盘中信号只用于观察和已有仓位管理。",
        }
    if risk == "STOP" or not allow_new_positions:
        return {
            "status": "RISK_OFF",
            "action": "risk_reduce_only",
            "new_position_permission": "forbidden",
            "position_scale": 0.0,
            "reason": "日内风控禁止新开仓，只允许减仓、止损或风险处理。",
        }
    if strategic == "WARN":
        if risk == "NORMAL" and buy_count > 0:
            return {
                "status": "WAIT",
                "action": "small_probe",
                "new_position_permission": "reduced",
                "position_scale": min(0.25, max(0.0, target_exposure)),
                "reason": "主流程 WARN，只允许小仓试探，且必须满足分钟买入确认。",
            }
        return {
            "status": "WAIT",
            "action": "manage_existing",
            "new_position_permission": "watch_only",
            "position_scale": 0.0,
            "reason": "主流程 WARN 且分钟确认不足，盘中以观察和已有仓位管理为主。",
        }
    if strategic != "PASS":
        return {
            "status": "WAIT",
            "action": "wait_for_pipeline",
            "new_position_permission": "watch_only",
            "position_scale": 0.0,
            "reason": "主流程状态未知，等待稳定日线管线确认。",
        }
    if risk == "WARN":
        return {
            "status": "WAIT",
            "action": "low_absorb_only",
            "new_position_permission": "reduced",
            "position_scale": min(0.35, max(0.0, target_exposure)),
            "reason": "主流程 PASS 但日内风控 WARN，只允许低吸或分批小仓，不追高。",
        }
    if buy_count > 0:
        return {
            "status": "EXECUTE",
            "action": "normal_execute",
            "new_position_permission": "allowed",
            "position_scale": min(1.0, max(0.0, target_exposure)),
            "reason": "主流程 PASS、风控 NORMAL，且分钟级出现买入确认，可按计划分批执行。",
        }
    if hold_count > 0:
        return {
            "status": "WAIT",
            "action": "wait_for_better_entry",
            "new_position_permission": "watch_only",
            "position_scale": 0.0,
            "reason": "主流程 PASS、风控 NORMAL，但分钟级仅为 hold，等待更好的入场窗口。",
        }
    return {
        "status": "WAIT",
        "action": "avoid_chasing",
        "new_position_permission": "watch_only",
        "position_scale": 0.0,
        "reason": "主流程 PASS、风控 NORMAL，但分钟级信号偏弱，避免追高。",
    }


def _symbol_execution_action(global_decision: dict[str, Any], signal: str) -> str:
    """把全局盘中决策映射到单票执行动作。"""

    action = str(global_decision.get("action", "wait"))
    if action in {"no_new_positions", "risk_reduce_only", "wait_for_pipeline", "manage_existing"}:
        return action
    if signal in {"strong_buy", "buy"} and action in {"normal_execute", "small_probe", "low_absorb_only"}:
        return action
    if signal == "hold":
        return "wait_for_better_entry"
    return "avoid_chasing"


def main() -> None:
    """主流程。"""

    args = _parse_args()
    symbols = _load_symbols(args)
    ashare = _ensure_ashare_module(args.ashare_path, args.bootstrap_ashare)
    get_price = getattr(ashare, "get_price", None)
    if get_price is None:
        raise AttributeError("Ashare 模块缺少 get_price 函数")

    report_dir = Path(args.report_dir)
    rows: list[dict[str, Any]] = []
    ok_count = 0
    data_reused_from_latest = False
    reused_latest_run_id = ""
    for sym in symbols:
        ashare_sym = _to_ashare_symbol(sym)
        try:
            df = get_price(ashare_sym, frequency=args.frequency, count=args.count)
        except (ValueError, TypeError, OSError, RuntimeError):
            continue
        if df is None or len(df) < max(30, args.breakout_bars + 5):
            continue

        # 统一字段读取，兼容 DataFrame 列名大小写差异。
        cols = {str(c).lower(): c for c in df.columns}
        c_close = cols.get("close")
        c_high = cols.get("high")
        c_vol = cols.get("volume")
        if c_close is None or c_high is None or c_vol is None:
            continue

        close = [float(x) for x in df[c_close].tolist()]
        high = [float(x) for x in df[c_high].tolist()]
        volume = [float(x) for x in df[c_vol].tolist()]
        if not close or not high or not volume:
            continue

        metrics = _score_row(
            close=close,
            high=high,
            volume=volume,
            momentum_bars=args.momentum_bars,
            vol_bars=args.vol_bars,
            breakout_bars=args.breakout_bars,
            objective=args.objective,
        )
        level = _signal_level(metrics["score"], metrics["momentum"])
        rows.append(
            {
                "symbol": sym,
                "ashare_symbol": ashare_sym,
                "last_close": close[-1],
                "momentum": metrics["momentum"],
                "intraday_vol": metrics["intraday_vol"],
                "breakout": metrics["breakout"],
                "volume_z": metrics["volume_z"],
                "score": metrics["score"],
                "signal": level,
            }
        )
        ok_count += 1

    if not rows:
        rows, ok_count, reused_latest_run_id = _reuse_latest_intraday_rows(report_dir)
        data_reused_from_latest = bool(rows)
    if not rows:
        raise ValueError("分钟级分析无可用数据，请检查 Ashare 数据源或股票列表")

    rows.sort(key=lambda x: (float(x["score"]), float(x["momentum"])), reverse=True)
    top_k = max(1, min(int(args.top_k), len(rows)))
    top_rows = rows[:top_k]

    plan = _load_daily_plan(Path(args.daily_plan_file))
    risk_state = str(plan.get("risk_state", "UNKNOWN"))
    recommendation = _repair_text(str(plan.get("recommendation", "仅供研究参考")))
    allow_new_positions = bool(plan.get("allow_new_positions", True))
    target_exposure = _safe_float(plan.get("target_exposure", 1.0), 1.0)
    pipeline_context = _resolve_pipeline_context(report_dir, args.pipeline_file)
    intraday_decision = _build_intraday_decision(
        pipeline_decision=str(pipeline_context.get("decision", "UNKNOWN")),
        risk_state=risk_state,
        allow_new_positions=allow_new_positions,
        target_exposure=target_exposure,
        top_rows=top_rows,
    )
    for row in rows:
        row["execution_action"] = _symbol_execution_action(intraday_decision, str(row.get("signal", "unknown")))

    if risk_state == "STOP":
        action_hint = "风控为 STOP，分钟级结果仅用于观察，不应开新仓。"
    elif risk_state == "WARN":
        action_hint = "风控为 WARN，分钟级信号仅可小仓位试探。"
    else:
        action_hint = "风控为 NORMAL，可结合分钟级信号做节奏优化。"

    run_id = build_run_id()
    report_dir.mkdir(parents=True, exist_ok=True)

    payload = {
        "run_id": run_id,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "objective": args.objective,
        "frequency": args.frequency,
        "count": int(args.count),
        "symbols_input": symbols,
        "data_ok_count": ok_count,
        "data_reused_from_latest": data_reused_from_latest,
        "reused_latest_run_id": reused_latest_run_id,
        "risk_state": risk_state,
        "recommendation": recommendation,
        "allow_new_positions": allow_new_positions,
        "target_exposure": target_exposure,
        "pipeline_context": pipeline_context,
        "intraday_decision": intraday_decision,
        "action_hint": action_hint,
        "top_signals": top_rows,
        "all_signals": rows,
    }

    json_path = report_dir / f"intraday_advice_{run_id}.json"
    md_path = report_dir / f"intraday_advice_{run_id}.md"
    latest_json = report_dir / "intraday_advice_latest.json"
    latest_md = report_dir / "intraday_advice_latest.md"

    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        "# 分钟级量化分析",
        "",
        f"- run_id: {run_id}",
        f"- objective: {args.objective}",
        f"- frequency: {args.frequency}",
        f"- count: {args.count}",
        f"- symbols_input: {len(symbols)}",
        f"- data_ok_count: {ok_count}",
        f"- data_reused_from_latest: {data_reused_from_latest}",
        f"- risk_state: {risk_state}",
        f"- recommendation: {recommendation}",
        f"- allow_new_positions: {allow_new_positions}",
        f"- target_exposure: {target_exposure:.2%}",
        f"- pipeline_decision: {pipeline_context.get('decision')}",
        f"- pipeline_source: {pipeline_context.get('source_path')}",
        f"- intraday_status: {intraday_decision['status']}",
        f"- intraday_action: {intraday_decision['action']}",
        f"- position_scale: {float(intraday_decision['position_scale']):.2%}",
        "",
        "## 执行提示",
        f"- {action_hint}",
        f"- {intraday_decision['reason']}",
        "",
        f"## Top{len(top_rows)} 信号",
    ]
    for i, row in enumerate(top_rows, start=1):
        md_lines.append(
            f"- {i}. {row['symbol']}: signal={row['signal']}, score={float(row['score']):.6f}, "
            f"execution={row['execution_action']}, "
            f"mom={float(row['momentum']):.4%}, breakout={float(row['breakout']):.4%}, "
            f"vol_z={float(row['volume_z']):.3f}, intraday_vol={float(row['intraday_vol']):.4%}"
        )
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    latest_json.write_text(json_path.read_text(encoding="utf-8"), encoding="utf-8")
    latest_md.write_text(md_path.read_text(encoding="utf-8"), encoding="utf-8")

    interpretation = [
        f"分钟级目标模式：{args.objective}。",
        f"风险状态：{risk_state}，建议：{recommendation}。",
        action_hint,
    ]
    archive_paths = save_formatted_run(
        report_dir=report_dir,
        run_prefix="intraday_advice_run",
        title="A股分钟级量化分析归档",
        run_id=run_id,
        summary={
            "objective": args.objective,
            "frequency": args.frequency,
            "symbols_input": len(symbols),
            "data_ok_count": ok_count,
            "data_reused_from_latest": data_reused_from_latest,
            "risk_state": risk_state,
            "recommendation": recommendation,
            "intraday_status": intraday_decision["status"],
            "intraday_action": intraday_decision["action"],
        },
        interpretation=interpretation,
        details={
            "allow_new_positions": allow_new_positions,
            "target_exposure": target_exposure,
            "top_k": top_k,
            "pipeline_context": pipeline_context,
            "intraday_decision": intraday_decision,
        },
        attachments={
            "intraday_json": str(json_path),
            "intraday_md": str(md_path),
            "latest_json": str(latest_json),
            "latest_md": str(latest_md),
        },
    )

    print("=== Intraday Advice ===")
    print(f"Frequency      : {args.frequency}")
    print(f"Objective      : {args.objective}")
    print(f"Symbols Input  : {len(symbols)}")
    print(f"Data OK Count  : {ok_count}")
    print(f"Risk State     : {risk_state}")
    print(f"Recommendation : {recommendation}")
    print(f"Advice JSON    : {json_path}")
    print(f"Advice MD      : {md_path}")
    print(f"Latest JSON    : {latest_json}")
    print(f"Latest MD      : {latest_md}")
    print(f"Archive MD     : {archive_paths['md']}")
    print(f"Archive JSON   : {archive_paths['json']}")
    _refresh_copilot_report("intraday")


if __name__ == "__main__":
    main()
