"""A股量化日常流水线脚本。"""

from __future__ import annotations

import argparse
import ast
import csv
import json
import os
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.safe_io import alert_gate_fail, alert_data_stale
from quant_mvp.validation import check_csv_freshness
from quant_mvp.tushare_data import select_universe_symbols_dynamic


def _refresh_copilot_report(trigger: str) -> None:
    script = ROOT / "scripts" / "run_copilot_analysis.sh"
    if os.environ.get("COPILOT_ANALYSIS_SKIP_AUTO_REFRESH") == "1":
        return
    try:
        subprocess.run(["bash", str(script), "--trigger", trigger], check=True, cwd=ROOT)
    except Exception as exc:
        print(f"[WARN] copilot_analysis refresh failed ({trigger}): {exc}")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="A股量化日常自动流水线")
    parser.add_argument("--token", default="")
    parser.add_argument("--start", default="2020-01-01")
    parser.add_argument("--end", default="2026-03-27")
    parser.add_argument("--report-dir", default="reports/quant_mvp")
    parser.add_argument("--symbols-file", default="", help="固定股票池文件（每行一个 ts_code），可跳过动态股票池拉取")
    parser.add_argument(
        "--universe-lookback-months",
        type=int,
        default=0,
        help=(
            "动态股票池仅回看截至 end 的最近月份数；"
            "默认 0 表示用 start..end 整段历史月度并集，缓解早期回测的幸存者偏差。"
            "TODO: 后续引入真正的 point-in-time UniverseProvider，按调仓日 as_of 选股。"
        ),
    )
    parser.add_argument("--auto-tune-max-symbols", type=int, default=110, help="auto_tune 使用的股票池上限（建议与评估池一致）")
    parser.add_argument(
        "--force-enable-multifactor",
        action="store_true",
        help="覆盖 best_params 强制开启多因子（用于逐步验证因子效果）",
    )
    parser.add_argument("--run-auto-tune", action="store_true", help="先执行自动调参")
    parser.add_argument("--run-daily-guard", action="store_true", help="执行每日守护与次日清单")
    parser.add_argument("--run-intraday-ashare", action="store_true", help="执行分钟级量化分析（Ashare）")
    parser.add_argument("--intraday-frequency", default="15m", choices=["1m", "5m", "15m", "30m", "60m"])
    parser.add_argument("--intraday-count", type=int, default=240)
    parser.add_argument("--intraday-top-k", type=int, default=10)
    parser.add_argument("--intraday-bootstrap-ashare", action="store_true", help="缺失 Ashare.py 时自动下载")
    parser.add_argument("--disable-auto-correct-drawdown", action="store_true", help="关闭回撤自动纠偏重跑")
    parser.add_argument("--correction-max-profiles", type=int, default=2, help="纠偏方案最多执行数量")
    parser.add_argument("--wf-train-months", type=int, default=12, help="Walk-forward 训练窗口月数")
    parser.add_argument("--wf-test-months", type=int, default=3, help="Walk-forward 测试窗口月数")
    parser.add_argument(
        "--objective",
        default="return_first",
        choices=["return_first", "balanced"],
        help="评估目标：return_first=收益优先，balanced=收益风险平衡",
    )
    parser.add_argument("--retries", type=int, default=2)
    parser.add_argument("--retry-sleep", type=float, default=2.0)
    parser.add_argument("--cmd-timeout-seconds", type=int, default=1800, help="子命令超时时间（秒）")
    parser.add_argument("--run-real-positions", action="store_true", help="??????????")
    parser.add_argument("--positions-file", default="reports/quant_mvp/real_positions.json")
    parser.add_argument(
        "--benchmark-codes",
        default="399300.SZ,000905.SH",
        help="逗号分隔的基准指数代码，用于在汇总中输出超额指标",
    )
    parser.add_argument(
        "--strict-param-consistency",
        action="store_true",
        help="若 pipeline/daily_guard/stock_advice 关键参数不一致则直接失败",
    )
    return parser.parse_args()


def _redacted_command(cmd: list[str]) -> list[str]:
    redacted = list(cmd)
    secret_flags = {"--token", "--tushare-token"}
    for idx, item in enumerate(redacted[:-1]):
        if item in secret_flags:
            redacted[idx + 1] = "<redacted>"
    return redacted


def _redact_command_text(text: str, cmd: list[str]) -> str:
    out = text
    for idx, item in enumerate(cmd[:-1]):
        if item in {"--token", "--tushare-token"}:
            secret = cmd[idx + 1]
            if secret:
                out = out.replace(secret, "<redacted>")
    return out


def _run_cmd(
    cmd: list[str],
    *,
    retries: int,
    retry_sleep: float,
    log_path: Path,
    timeout_seconds: int,
) -> None:
    """执行命令并自动重试。"""

    log_path.parent.mkdir(parents=True, exist_ok=True)
    safe_cmd = _redacted_command(cmd)
    safe_cmd_text = " ".join(safe_cmd)
    for i in range(max(1, retries)):
        with log_path.open("a", encoding="utf-8") as f:
            f.write(f"\n\n===== attempt {i+1} / {retries} =====\n")
            f.write(safe_cmd_text + "\n")
        try:
            proc = subprocess.run(
                cmd,
                cwd=ROOT,
                capture_output=True,
                text=True,
                timeout=max(1, int(timeout_seconds)),
                env={**os.environ, "COPILOT_ANALYSIS_SKIP_AUTO_REFRESH": "1"},
            )
        except subprocess.TimeoutExpired as exc:
            with log_path.open("a", encoding="utf-8") as f:
                f.write("\n[timeout]\n")
                f.write(f"command timed out after {timeout_seconds}s: {safe_cmd_text}\n")
                if exc.stdout:
                    text = exc.stdout if isinstance(exc.stdout, str) else exc.stdout.decode("utf-8", errors="ignore")
                    f.write(_redact_command_text(text, cmd))
                if exc.stderr:
                    f.write("\n[stderr]\n")
                    text = exc.stderr if isinstance(exc.stderr, str) else exc.stderr.decode("utf-8", errors="ignore")
                    f.write(_redact_command_text(text, cmd))
            if i >= retries - 1:
                raise RuntimeError(f"command timeout after retries: {safe_cmd_text}")
            time.sleep(max(0.1, retry_sleep))
            continue
        with log_path.open("a", encoding="utf-8") as f:
            f.write(_redact_command_text(proc.stdout, cmd))
            if proc.stderr:
                f.write("\n[stderr]\n")
                f.write(_redact_command_text(proc.stderr, cmd))
        if proc.returncode == 0:
            return
        if i >= retries - 1:
            raise RuntimeError(f"command failed after retries: {safe_cmd_text}")
        time.sleep(max(0.1, retry_sleep))


def _log_contains_no_valid_walkforward(log_path: Path) -> bool:
    """判断 walk-forward 日志是否属于“无有效窗口”的可降级场景。"""

    if not log_path.exists():
        return False
    text = log_path.read_text(encoding="utf-8")
    return "no valid walk-forward windows" in text


def _load_walkforward_metrics(wf_csv: Path, wf_log: Path) -> tuple[float, float, float, bool, str, int]:
    """读取 walk-forward 指标；若为降级场景则返回 WARN 状态而非 FAIL。

    Returns:
        (wf_cum, wf_win, wf_avg_sharpe, wf_available, wf_status, oos_window_count)
    """

    if wf_csv.exists():
        wf_rows = list(csv.DictReader(wf_csv.open("r", encoding="utf-8")))
        if wf_rows:
            # 检测 insufficient_data 降级标记
            if len(wf_rows) == 1 and wf_rows[0].get("status") == "insufficient_data":
                return 0.0, 0.0, 0.0, False, "insufficient_data", 0
            wf_cum = float(wf_rows[-1]["oos_cum_return"])
            wf_win = sum(1 for r in wf_rows if float(r["oos_total_return"]) > 0) / len(wf_rows)
            wf_avg_sharpe = sum(float(r["oos_sharpe"]) for r in wf_rows) / len(wf_rows)
            return wf_cum, wf_win, wf_avg_sharpe, True, "ok", len(wf_rows)
    if _log_contains_no_valid_walkforward(wf_log):
        return 0.0, 0.0, 0.0, False, "no_valid_windows", 0
    raise ValueError(f"walk-forward result missing: {wf_csv}")


def _parse_str_list(text: str) -> list[str]:
    """将逗号分隔字符串解析为字符串列表。"""

    return [x.strip() for x in (text or "").split(",") if x.strip()]


def _load_symbols_file(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    symbols = [x.strip() for x in text.replace(",", "\n").splitlines() if x.strip()]
    if not symbols:
        raise ValueError(f"symbols file is empty: {path}")
    return symbols


def _parse_iso_or_yyyymmdd(value: str) -> date:
    text = (value or "").strip().replace("-", "")
    if len(text) != 8 or not text.isdigit():
        raise ValueError(f"invalid date: {value}")
    return datetime.strptime(text, "%Y%m%d").date()


def _month_floor(dt: date) -> date:
    return dt.replace(day=1)


def _month_shift(dt: date, months: int) -> date:
    idx = dt.year * 12 + (dt.month - 1) + months
    year = idx // 12
    month = (idx % 12) + 1
    return date(year, month, 1)


def _resolve_universe_window(start: str, end: str, lookback_months: int) -> tuple[str, str]:
    start_dt = _parse_iso_or_yyyymmdd(start)
    end_dt = _parse_iso_or_yyyymmdd(end)
    end_month = _month_floor(end_dt)
    if lookback_months <= 0:
        return start_dt.isoformat(), end_dt.isoformat()
    lookback_start = _month_shift(end_month, -(lookback_months - 1))
    final_start = max(start_dt, lookback_start)
    return final_start.isoformat(), end_dt.isoformat()


def _build_auto_tune_search_space(objective: str) -> dict[str, str]:
    """按目标函数返回 auto-tune 搜索空间。

    `return_first` 使用更聚焦的月频邻域，覆盖已验证有效的参数带，
    同时控制候选总量避免无谓膨胀。
    """

    base = {
        "lookbacks": "20,40",
        "top_n_list": "6,8",
        "max_weight_list": "0.08,0.10,0.12",
        "max_industry_weight_list": "0.35,0.45",
        "industry_dev_cap_list": "0.05,0.10",
        "rebalance_freq_list": "weekly,monthly",
        "signal_mode_list": "mom_vol",
        "signal_vol_lookback_list": "20,40",
        "signal_vol_penalty_list": "1.0,1.5",
        "top_k": "12",
        "target_vol_annual": "0.28",
    }
    if objective != "return_first":
        return base
    return {
        "lookbacks": "20,40,60",
        "top_n_list": "5,7,8",
        "max_weight_list": "0.10,0.11,0.12",
        "max_industry_weight_list": "0.30,0.35",
        "industry_dev_cap_list": "0.10",
        "rebalance_freq_list": "monthly",
        "signal_mode_list": "mom_vol",
        "signal_vol_lookback_list": "20",
        "signal_vol_penalty_list": "1.0,1.5",
        "top_k": "10",
        "target_vol_annual": "0.30",
    }


def _build_auto_tune_universe(eval_universe: list[str], auto_tune_max_symbols: int) -> list[str]:
    """基于评估股票池生成 auto-tune 股票池，避免 A/B 池错配。"""

    limit = max(1, min(len(eval_universe), int(auto_tune_max_symbols)))
    return list(eval_universe[:limit])


def _pick_newer_file(primary: Path, secondary: Path) -> Path:
    """在两个候选文件中选择存在且较新的那一个。"""

    primary_exists = primary.exists()
    secondary_exists = secondary.exists()
    if primary_exists and secondary_exists:
        return primary if primary.stat().st_mtime >= secondary.stat().st_mtime else secondary
    if primary_exists:
        return primary
    if secondary_exists:
        return secondary
    raise FileNotFoundError(f"missing both files: {primary} | {secondary}")


def _resolve_best_params_file(report_dir: Path) -> Path:
    """解析当前应使用的最新参数文件。"""

    return _pick_newer_file(
        report_dir / "auto_tune_best_params_latest.json",
        report_dir / "auto_tune_best_params_latest_experiment.json",
    )


def _resolve_latest_auto_tune_run(report_dir: Path) -> Path:
    """解析当前最新的自动调参归档文件。"""

    candidates = sorted(
        report_dir.glob("auto_tune_run_*.json"),
        key=lambda p: (p.stat().st_mtime, p.name),
        reverse=True,
    )
    if not candidates:
        raise FileNotFoundError(f"no auto_tune_run_*.json found in {report_dir}")
    return candidates[0]


def _load_previous_pass_best_params(
    report_dir: Path,
    *,
    current_pipe_dir: Path,
    objective: str,
) -> dict[str, object] | None:
    """读取历史最近一次 PASS 的 best_params（排除当前运行目录）。"""

    candidates = sorted(
        report_dir.glob("daily_pipeline_*/pipeline_summary.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    current_name = current_pipe_dir.name
    for path in candidates:
        if path.parent.name == current_name:
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict):
            continue
        if str(payload.get("decision", "")).upper() != "PASS":
            continue
        if str(payload.get("objective", "")) != objective:
            continue
        best_params = payload.get("best_params")
        if isinstance(best_params, dict) and best_params:
            return dict(best_params)
    return None


def _parse_maybe_json_mapping(raw: object) -> dict[str, object]:
    """将 JSON 字符串/字典安全解析为字典。"""

    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
        try:
            parsed = ast.literal_eval(text)
            if isinstance(parsed, dict):
                return parsed
        except (ValueError, SyntaxError):
            return {}
    return {}


def _prepare_stock_advice_params_file(
    *,
    report_dir: Path,
    pipe_dir: Path,
    fallback_best: dict[str, object],
) -> Path:
    """构造选股建议参数文件，优先使用 daily_guard 的生效参数。"""

    best_params = dict(fallback_best)
    engine_config: dict[str, object] = {}
    guard_path = report_dir / "daily_guard_latest.json"
    if guard_path.exists():
        try:
            guard = json.loads(guard_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            guard = {}
        details = guard.get("details", {}) if isinstance(guard, dict) else {}
        effective = _parse_maybe_json_mapping(details.get("effective_params"))
        latest = _parse_maybe_json_mapping(details.get("latest_params_snapshot"))
        merged = latest or {}
        merged.update(effective)
        if merged:
            best_params.update(merged)
            engine_config.update(merged)

    payload = {
        "best_params": best_params,
        "engine_config": engine_config,
        "source": "daily_pipeline_effective_params",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }
    out_path = pipe_dir / "stock_advice_params_effective.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


def _prepare_pipeline_params_file(
    *,
    report_dir: Path,
    pipe_dir: Path,
    best_params: dict[str, object],
) -> Path:
    """按本次 pipeline 最终参数生成统一 params 文件，供 guard/advice 共用。"""

    base_payload = json.loads(_resolve_best_params_file(report_dir).read_text(encoding="utf-8"))
    merged_best = dict(base_payload.get("best_params", {})) if isinstance(base_payload.get("best_params"), dict) else {}
    merged_best.update(best_params)
    payload = dict(base_payload)
    payload["best_params"] = merged_best
    payload["source"] = "daily_pipeline_final_eval"
    payload["generated_at"] = datetime.now().isoformat(timespec="seconds")
    out_path = pipe_dir / "pipeline_params_effective.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


def _collect_param_consistency(
    *,
    final_eval: dict[str, object],
    report_dir: Path,
) -> dict[str, object]:
    """对齐检查 pipeline / daily_guard / stock_advice 的关键参数。"""

    pipeline_src = final_eval.get("best_params", {}) if isinstance(final_eval.get("best_params"), dict) else {}
    guard_src: dict[str, object] = {}
    advice_src: dict[str, object] = {}

    guard_path = report_dir / "daily_guard_latest.json"
    if guard_path.exists():
        try:
            guard = json.loads(guard_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            guard = {}
        details = guard.get("details", {}) if isinstance(guard, dict) else {}
        guard_src = _parse_maybe_json_mapping(details.get("effective_params"))

    advice_path = report_dir / "stock_advice_latest.json"
    if advice_path.exists():
        try:
            advice = json.loads(advice_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            advice = {}
        if isinstance(advice, dict):
            advice_src = advice.get("params", {}) if isinstance(advice.get("params"), dict) else {}

    checks = [
        ("top_n", "top_n", "top_n"),
        ("lookback", "lookback", "lookback"),
        ("rebalance_freq", "rebalance_freq", "rebalance_freq"),
        ("signal_mode", "signal_mode", "signal_mode"),
    ]
    items: list[dict[str, object]] = []
    all_ok = True
    for name, p_key, g_key in checks:
        p_val = pipeline_src.get(p_key)
        g_val = guard_src.get(g_key)
        a_val = advice_src.get(g_key)
        ok = (p_val is not None) and (g_val is not None) and (a_val is not None) and str(p_val) == str(g_val) == str(a_val)
        if not ok:
            all_ok = False
        items.append(
            {
                "name": name,
                "pipeline": p_val,
                "daily_guard": g_val,
                "stock_advice": a_val,
                "consistent": ok,
            }
        )
    return {"is_consistent": all_ok, "items": items}


def _build_benchmark_excess(
    *,
    token: str,
    start_date: str,
    end_date: str,
    strategy_total_return: float,
    strategy_annual_return: float,
    benchmark_codes: list[str],
) -> list[dict[str, object]]:
    """计算多个基准的总收益/年化收益以及策略超额。"""

    if not benchmark_codes:
        return []

    from quant_mvp.tushare_data import fetch_index_close_by_date

    rows: list[dict[str, object]] = []
    for code in benchmark_codes:
        try:
            close_by_date = fetch_index_close_by_date(
                token=token,
                index_code=code,
                start_date=start_date,
                end_date=end_date,
            )
            if len(close_by_date) < 2:
                rows.append(
                    {
                        "benchmark_code": code,
                        "error": "insufficient_points",
                    }
                )
                continue
            points = sorted(close_by_date.items(), key=lambda x: x[0])
            bm_start = float(points[0][1])
            bm_end = float(points[-1][1])
            bm_total = bm_end / bm_start - 1.0 if bm_start > 0 else 0.0
            bm_days = max(1, len(points) - 1)
            bm_annual = (1.0 + bm_total) ** (252.0 / bm_days) - 1.0
            rows.append(
                {
                    "benchmark_code": code,
                    "benchmark_total_return": bm_total,
                    "benchmark_annual_return": bm_annual,
                    "excess_total_return": strategy_total_return - bm_total,
                    "excess_annual_return": strategy_annual_return - bm_annual,
                    "points": len(points),
                }
            )
        except Exception as exc:  # noqa: BLE001
            rows.append(
                {
                    "benchmark_code": code,
                    "error": str(exc),
                }
            )
    return rows


def _load_best_params(report_dir: Path) -> dict[str, object]:
    payload = json.loads(_resolve_best_params_file(report_dir).read_text(encoding="utf-8"))
    best = payload.get("best_params")
    if not isinstance(best, dict):
        raise ValueError("best_params missing")
    return best


def _safe_load_json(path: Path) -> dict[str, object]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return payload if isinstance(payload, dict) else {}


BUY_INTENT_ACTIONS = {
    "buy",
    "strong_buy",
    "staged_buy",
    "pilot_buy",
    "small_probe",
    "normal_execute",
    "low_absorb_only",
}
INTRADAY_BLOCK_ACTIONS = {"no_new_positions", "risk_reduce_only", "wait_for_pipeline", "manage_existing"}
INTRADAY_TIMING_ACTIONS = {
    "normal_execute",
    "small_probe",
    "low_absorb_only",
    "wait_for_better_entry",
    "avoid_chasing",
}


def _resolve_effective_execution_action(
    *,
    base_action: str,
    previous_action: str,
    global_intraday_action: str,
    symbol_intraday_action: str,
) -> str:
    """Combine daily intent with the freshest intraday action."""

    base = str(base_action or "").strip().lower()
    previous = str(previous_action or "").strip().lower()
    global_action = str(global_intraday_action or "").strip().lower()
    symbol_action = str(symbol_intraday_action or "").strip().lower()

    if global_action in INTRADAY_BLOCK_ACTIONS:
        return global_action
    if base in BUY_INTENT_ACTIONS:
        if global_action in {"wait_for_better_entry", "avoid_chasing"}:
            return global_action
        if symbol_action in INTRADAY_TIMING_ACTIONS:
            return symbol_action
    return previous or base


def _effective_action_text(effective_action: str, fallback: object) -> str:
    action = str(effective_action or "").strip().lower()
    mapping = {
        "normal_execute": "分钟级确认，可按计划分批执行",
        "small_probe": "分钟级允许小仓试探，确认后再补仓",
        "low_absorb_only": "仅低吸，不追高",
        "wait_for_better_entry": "分钟级未确认，继续观察等待更好入场",
        "avoid_chasing": "分钟级偏弱，避免追高或延后执行",
        "no_new_positions": "全局限制新开仓，仅观察",
        "risk_reduce_only": "全局风险收缩，仅减仓或管理已有持仓",
        "wait_for_pipeline": "等待主流程确认后再执行",
        "manage_existing": "仅管理已有持仓",
    }
    return mapping.get(action, str(fallback or ""))


def _build_today_trade_brief(report_dir: Path, pipe_dir: Path, run_id: str) -> dict[str, object]:
    """生成今日交易建议摘要（可执行清单），并写入 report_dir 与 pipe_dir。"""

    daily_plan = _safe_load_json(report_dir / "daily_execution_plan_latest.json")
    stock_advice = _safe_load_json(report_dir / "stock_advice_latest.json")
    guard = _safe_load_json(report_dir / "daily_guard_latest.json")
    intraday = _safe_load_json(report_dir / "intraday_advice_latest.json")
    intraday_decision = intraday.get("intraday_decision") if isinstance(intraday.get("intraday_decision"), dict) else {}
    pipeline_context = intraday.get("pipeline_context") if isinstance(intraday.get("pipeline_context"), dict) else {}
    intraday_signal_rows = intraday.get("all_signals") if isinstance(intraday.get("all_signals"), list) else []
    intraday_action_by_symbol = {
        str(row.get("symbol")): str(row.get("execution_action", ""))
        for row in intraday_signal_rows
        if isinstance(row, dict) and row.get("symbol")
    }

    summary = {
        "run_id": run_id,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "risk_state": str(stock_advice.get("risk_state") or daily_plan.get("risk_state") or "UNKNOWN"),
        "recommendation": str(stock_advice.get("recommendation") or daily_plan.get("recommendation") or ""),
        "allow_new_positions": bool(
            stock_advice.get("allow_new_positions")
            if "allow_new_positions" in stock_advice
            else daily_plan.get("allow_new_positions", False)
        ),
        "target_exposure": float(
            stock_advice.get("target_exposure")
            if isinstance(stock_advice.get("target_exposure"), (int, float))
            else daily_plan.get("target_exposure", 0.0)
        ),
        "hard_stop": bool(daily_plan.get("hard_stop", False)),
        "freeze_until": str(daily_plan.get("freeze_until", "")),
        "intraday_status": str(intraday_decision.get("status", "")),
        "intraday_action": str(intraday_decision.get("action", "")),
        "intraday_position_scale": float(intraday_decision.get("position_scale", 0.0) or 0.0),
        "intraday_reason": str(intraday_decision.get("reason", "")),
    }

    final_plan = stock_advice.get("final_execution_plan")
    final_plan_list = final_plan if isinstance(final_plan, list) else []
    actionable_plan: list[dict[str, object]] = []
    global_intraday_action = str(intraday_decision.get("action", ""))
    for row in final_plan_list:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol", ""))
        raw_action = str(row.get("action", row.get("final_action", "")))
        previous_action = str(row.get("final_action", raw_action))
        symbol_intraday_action = intraday_action_by_symbol.get(symbol, "")
        effective_action = _resolve_effective_execution_action(
            base_action=raw_action,
            previous_action=previous_action,
            global_intraday_action=global_intraday_action,
            symbol_intraday_action=symbol_intraday_action,
        )
        actionable_plan.append(
            {
                "symbol": symbol,
                "action": raw_action,
                "previous_action": previous_action,
                "effective_action": effective_action,
                "action_text": _effective_action_text(
                    effective_action,
                    row.get("final_action_text", row.get("action_text", "")),
                ),
                "entry_zone": row.get("entry_zone", ""),
                "stop_loss": row.get("stop_loss", None),
                "take_profit_1": row.get("take_profit_1", None),
                "take_profit_2": row.get("take_profit_2", None),
                "position_hint": row.get("position_hint", ""),
                "confidence": row.get("confidence", ""),
            }
        )

    daily_actions = stock_advice.get("daily_action_list")
    daily_action_list = daily_actions if isinstance(daily_actions, list) else []
    quick_actions: list[dict[str, object]] = []
    for row in daily_action_list:
        if not isinstance(row, dict):
            continue
        quick_actions.append(
            {
                "symbol": row.get("symbol", ""),
                "scope": row.get("scope", ""),
                "action": row.get("action", ""),
                "note": row.get("note", ""),
            }
        )

    top_watchlist_raw = stock_advice.get("watchlist_top")
    top_watchlist = top_watchlist_raw if isinstance(top_watchlist_raw, list) else []
    top_symbols = [str(r.get("symbol", "")) for r in top_watchlist if isinstance(r, dict) and r.get("symbol")][:10]

    metrics_snapshot = daily_plan.get("metrics_snapshot")
    guard_summary = guard.get("summary") if isinstance(guard.get("summary"), dict) else {}

    payload = {
        "summary": summary,
        "metrics_snapshot": metrics_snapshot if isinstance(metrics_snapshot, dict) else {},
        "guard_snapshot": {
            "recent_sharpe": guard_summary.get("recent_sharpe"),
            "medium_sharpe": guard_summary.get("medium_sharpe"),
            "recent_drawdown": guard_summary.get("recent_drawdown"),
        },
        "top_watchlist_symbols": top_symbols,
        "intraday_decision": intraday_decision,
        "intraday_pipeline_context": pipeline_context,
        "final_execution_plan": actionable_plan,
        "daily_action_list": quick_actions,
    }

    out_json = pipe_dir / "today_trade_brief.json"
    out_md = pipe_dir / "today_trade_brief.md"
    latest_json = report_dir / "today_trade_brief_latest.json"
    latest_md = report_dir / "today_trade_brief_latest.md"
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        "# 今日交易建议摘要（可执行清单）",
        "",
        f"- run_id: {run_id}",
        f"- risk_state: {summary['risk_state']}",
        f"- recommendation: {summary['recommendation']}",
        f"- allow_new_positions: {summary['allow_new_positions']}",
        f"- hard_stop: {summary['hard_stop']}",
        f"- target_exposure: {summary['target_exposure']:.2f}",
        f"- intraday_status: {summary['intraday_status'] or '-'}",
        f"- intraday_action: {summary['intraday_action'] or '-'}",
        f"- intraday_position_scale: {summary['intraday_position_scale']:.2f}",
    ]
    if summary["freeze_until"]:
        md_lines.append(f"- freeze_until: {summary['freeze_until']}")
    if top_symbols:
        md_lines.append(f"- watchlist_top10: {', '.join(top_symbols)}")
    if summary["intraday_reason"]:
        md_lines.extend(["", "## 盘中执行决策", f"- {summary['intraday_reason']}"])
        if pipeline_context:
            md_lines.append(
                f"- pipeline_source: {pipeline_context.get('source_policy')} | "
                f"decision={pipeline_context.get('decision')} | run_id={pipeline_context.get('run_id')}"
            )

    md_lines.extend(["", "## 可执行清单（Final Plan）"])
    if actionable_plan:
        for i, row in enumerate(actionable_plan[:20], start=1):
            md_lines.append(
                f"- {i}. {row['symbol']} | effective={row['effective_action']} | raw={row['action']} | {row['action_text']} | "
                f"entry={row['entry_zone']} | stop={row['stop_loss']} | tp1={row['take_profit_1']} | tp2={row['take_profit_2']}"
            )
    else:
        md_lines.append("- 无 final_execution_plan，请检查 stock_advice 输出。")

    md_lines.extend(["", "## 快速动作（Daily Action List）"])
    if quick_actions:
        for i, row in enumerate(quick_actions[:30], start=1):
            md_lines.append(f"- {i}. {row['symbol']} | {row['scope']} | {row['action']} | {row['note']}")
    else:
        md_lines.append("- 无 daily_action_list。")

    out_md.write_text("\n".join(md_lines), encoding="utf-8")
    latest_json.write_text(out_json.read_text(encoding="utf-8"), encoding="utf-8")
    latest_md.write_text(out_md.read_text(encoding="utf-8"), encoding="utf-8")

    return {
        "today_trade_brief_json": str(out_json),
        "today_trade_brief_md": str(out_md),
        "today_trade_brief_latest_json": str(latest_json),
        "today_trade_brief_latest_md": str(latest_md),
    }


def _build_intraday_cmd(
    token: str,
    args: argparse.Namespace,
    report_dir: Path,
    pipeline_file: Path | None = None,
) -> list[str]:
    """构建分钟级分析命令。"""

    cmd = [
        sys.executable,
        "scripts/run_quant_intraday_ashare.py",
        "--objective",
        args.objective,
        "--frequency",
        args.intraday_frequency,
        "--count",
        str(args.intraday_count),
        "--top-k",
        str(args.intraday_top_k),
        "--report-dir",
        str(report_dir),
        "--daily-plan-file",
        str(report_dir / "daily_execution_plan_latest.json"),
        "--stock-advice-file",
        str(report_dir / "stock_advice_latest.json"),
    ]
    if pipeline_file is not None:
        cmd += ["--pipeline-file", str(pipeline_file)]
    if args.intraday_bootstrap_ashare:
        cmd.append("--bootstrap-ashare")
    # 预留 token 入参，后续若分钟脚本需要可直接兼容。
    if token.strip():
        pass
    return cmd


def _gate_thresholds(objective: str) -> list[tuple[str, float]]:
    """按目标模式返回 Gate 阈值。"""

    if objective == "return_first":
        return [
            # 收益优先：收益门槛更高，但允许更深回撤。
            ("single_annual_return", 0.10),
            ("single_max_drawdown", -0.32),
            ("single_sharpe", 0.35),
            ("wf_oos_cum_return", 0.15),
            ("wf_win_rate", 0.45),
            ("wf_avg_sharpe", 0.20),
            ("stress_std_sharpe", 0.40),
            ("stress_worst_dd", -0.40),
            ("oos_window_count", 4),
        ]
    return [
        ("single_annual_return", 0.08),
        ("single_max_drawdown", -0.20),
        ("single_sharpe", 0.80),
        ("wf_oos_cum_return", 0.10),
        ("wf_win_rate", 0.50),
        ("wf_avg_sharpe", 0.30),
        ("stress_std_sharpe", 0.30),
        ("stress_worst_dd", -0.25),
        ("oos_window_count", 4),
    ]


def _gate_rows(
    *,
    single: dict[str, float],
    wf_cum: float,
    wf_win: float,
    wf_avg_sharpe: float,
    stress_std_sharpe: float,
    stress_worst_dd: float,
    oos_window_count: int = 0,
    objective: str = "return_first",
) -> list[dict[str, object]]:
    metric_value = {
        "single_annual_return": single["annual_return"],
        "single_max_drawdown": single["max_drawdown"],
        "single_sharpe": single["sharpe"],
        "wf_oos_cum_return": wf_cum,
        "wf_win_rate": wf_win,
        "wf_avg_sharpe": wf_avg_sharpe,
        "stress_std_sharpe": stress_std_sharpe,
        "stress_worst_dd": stress_worst_dd,
        "oos_window_count": float(oos_window_count),
    }
    metrics = [(name, metric_value[name], threshold) for name, threshold in _gate_thresholds(objective)]
    rows: list[dict[str, object]] = []
    for name, value, threshold in metrics:
        if "drawdown" in name:
            ok = value >= threshold
        elif "std_sharpe" in name:
            ok = value <= threshold
        else:
            ok = value >= threshold
        rows.append({"metric": name, "value": value, "threshold": threshold, "pass": ok})
    return rows


def _decision(rows: list[dict[str, object]], objective: str = "return_first") -> str:
    return _decision_with_context(rows, objective=objective, wf_status="ok")


# T3: ops_readiness 容忍窗口（天）；超过则把 PASS 降级为 WARN，避免"过期通过"被当成现成的实盘绿灯。
OPS_READINESS_STALE_DAYS = 7


def _load_ops_readiness(report_dir: Path | None) -> dict[str, object]:
    """读取 self_acceptance_summary.json（T3）。

    返回结构：{"ops_readiness_passed": bool|None, "stale": bool, "missing": bool, ...}
    - missing=True 表示该文件不存在或不可解析（首次运行场景）。
    - stale=True 表示文件存在但 generated_at 已超过容忍窗口。
    """

    if report_dir is None:
        return {"missing": True}
    path = Path(report_dir) / "self_acceptance_summary.json"
    if not path.exists():
        return {"missing": True}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            return {"missing": True, "parse_error": True}
    except (json.JSONDecodeError, OSError):
        return {"missing": True, "parse_error": True}

    generated_at = str(payload.get("generated_at") or "")
    stale = False
    if generated_at:
        try:
            gen_dt = datetime.fromisoformat(generated_at)
            stale = (datetime.now() - gen_dt).days > OPS_READINESS_STALE_DAYS
        except ValueError:
            stale = True
    else:
        stale = True

    return {
        "missing": False,
        "stale": stale,
        "ops_readiness_passed": bool(payload.get("ops_readiness_passed", False)),
        "failed_item_names": list(payload.get("failed_item_names") or []),
        "passed_items": int(payload.get("passed_items") or 0),
        "total_items": int(payload.get("total_items") or 0),
        "generated_at": generated_at,
    }


def _decision_with_context(
    rows: list[dict[str, object]],
    *,
    objective: str = "return_first",
    wf_status: str = "ok",
    ops_readiness: dict[str, object] | None = None,
) -> str:
    """在 Gate 结果基础上增加上下文判断。

    - insufficient_data / no_valid_windows 时降级为 WARN 而非 FAIL。
    - T3：ops_readiness（self_acceptance 聚合）作为 hard requirement。
        * ops_readiness_passed=False  → FAIL（绝不允许 pipeline PASS 与运营硬门槛 FAIL 并存）
        * missing 或 stale            → 把 PASS 降级为 WARN（首次运行 / 报告过期）
        * ops_readiness_passed=True   → 不改变原本由 Gate 指标决定的结果
    """

    if wf_status == "insufficient_data":
        return "WARN"
    if wf_status == "no_valid_windows":
        return "WARN"
    if objective == "return_first":
        pass_map = {str(r["metric"]): bool(r["pass"]) for r in rows}
        core_ok = (
            pass_map.get("single_annual_return", False)
            and pass_map.get("single_sharpe", False)
            and pass_map.get("single_max_drawdown", False)
            and pass_map.get("stress_worst_dd", False)
        )
        pass_count = sum(1 for r in rows if bool(r["pass"]))
        base = "PASS" if core_ok and pass_count >= 5 else "FAIL"
    else:
        base = "PASS" if all(bool(r["pass"]) for r in rows) else "FAIL"

    if ops_readiness is None:
        return base

    if ops_readiness.get("ops_readiness_passed") is False and not ops_readiness.get("missing", False):
        # 运营硬门槛明确 FAIL：阻断 PASS。
        return "FAIL"

    if base == "PASS" and (ops_readiness.get("missing") or ops_readiness.get("stale")):
        return "WARN"

    return base


def _failed_metric_names(rows: list[dict[str, object]]) -> list[str]:
    return [str(r["metric"]) for r in rows if not bool(r["pass"])]


def _should_run_drawdown_correction(rows: list[dict[str, object]]) -> bool:
    """当核心收益/风险门控失败且失败项可控时触发自动纠偏。"""

    failed = _failed_metric_names(rows)
    trigger_metrics = {
        "single_max_drawdown",
        "single_annual_return",
        "single_sharpe",
        "wf_oos_cum_return",
        "wf_avg_sharpe",
        "wf_win_rate",
    }
    return (len(failed) <= 3) and any(name in trigger_metrics for name in failed)


def _fail_count(rows: list[dict[str, object]]) -> int:
    return sum(1 for r in rows if not bool(r["pass"]))


def _choose_best_correction(
    corrections: list[dict[str, object]],
    objective: str = "return_first",
) -> dict[str, object] | None:
    """从纠偏候选中选最优结果。优先 PASS，其次失败项更少。"""

    if not corrections:
        return None

    def rank_key(item: dict[str, object]) -> tuple[float, float, float, float]:
        gate = item["gate"]
        decision_score = 1.0 if item["decision"] == "PASS" else 0.0
        fail_score = -_fail_count(gate)
        # 作为同分时的次排序：收益优先模式更看重年化，其次夏普与回撤。
        single = item["single"]
        annual_score = float(single.get("annual_return", 0.0))
        dd_score = float(single.get("max_drawdown", -1.0))
        sharpe_score = float(single.get("sharpe", 0.0))
        if objective == "return_first":
            return (decision_score, annual_score, sharpe_score, dd_score)
        return (decision_score, fail_score, dd_score, sharpe_score)

    return sorted(corrections, key=rank_key, reverse=True)[0]


def _build_correction_profiles(
    best: dict[str, object],
    objective: str = "return_first",
) -> list[dict[str, object]]:
    """构建回撤纠偏候选参数，包含仓位约束与多因子权重扰动。"""

    top_n_base = int(best["top_n"])
    use_multifactor = bool(best.get("enable_multifactor", False))
    base_sig = float(best.get("signal_weight_momentum", 1.0))
    base_fund = float(best.get("factor_weight_fundamental", 0.0))
    base_event = float(best.get("factor_weight_event", 0.0))
    base_alt = float(best.get("factor_weight_alternative", 0.0))
    base_inst = float(best.get("factor_weight_institutional", 0.0))
    base_chip = float(best.get("factor_weight_chip", 0.0))
    if objective == "return_first":
        # 收益优先：保持 3 档纠偏（由稳健到进攻），避免过多候选导致选择噪声上升。
        return [
            {
                "tag": "corrected_a",
                "weight_scale": 0.95,
                "industry_scale": 0.95,
                "top_n": top_n_base,
                "rebalance": str(best["rebalance_freq"]),
                "signal_weight_momentum": base_sig * (1.05 if use_multifactor else 1.0),
                "factor_weight_fundamental": base_fund * (1.10 if use_multifactor else 1.0),
                "factor_weight_event": base_event * (0.90 if use_multifactor else 1.0),
                "factor_weight_alternative": base_alt * (0.90 if use_multifactor else 1.0),
                "factor_weight_institutional": base_inst * (1.05 if use_multifactor else 1.0),
                "factor_weight_chip": base_chip * (1.05 if use_multifactor else 1.0),
            },
            {
                "tag": "corrected_b",
                # 保持进攻属性但避免过度降仓，减少“差一点通过 single_annual_return”的情况。
                "weight_scale": 0.95,
                "industry_scale": 0.95,
                "top_n": top_n_base,
                "rebalance": "weekly",
                "signal_weight_momentum": base_sig * (1.00 if use_multifactor else 1.0),
                "factor_weight_fundamental": base_fund * (1.20 if use_multifactor else 1.0),
                "factor_weight_event": base_event * (0.85 if use_multifactor else 1.0),
                "factor_weight_alternative": base_alt * (0.85 if use_multifactor else 1.0),
                "factor_weight_institutional": base_inst * (1.10 if use_multifactor else 1.0),
                "factor_weight_chip": base_chip * (1.10 if use_multifactor else 1.0),
            },
            {
                "tag": "corrected_c",
                "weight_scale": 0.85,
                "industry_scale": 0.85,
                "top_n": max(4, top_n_base - 2),
                "rebalance": "monthly",
                "signal_weight_momentum": base_sig * (0.95 if use_multifactor else 1.0),
                "factor_weight_fundamental": base_fund * (1.30 if use_multifactor else 1.0),
                "factor_weight_event": base_event * (0.80 if use_multifactor else 1.0),
                "factor_weight_alternative": base_alt * (0.80 if use_multifactor else 1.0),
                "factor_weight_institutional": base_inst * (1.15 if use_multifactor else 1.0),
                "factor_weight_chip": base_chip * (1.15 if use_multifactor else 1.0),
            },
        ]
    return [
        {
            "tag": "corrected_a",
            "weight_scale": 0.90,
            "industry_scale": 0.90,
            "top_n": top_n_base,
            "rebalance": str(best["rebalance_freq"]),
            "signal_weight_momentum": base_sig,
            "factor_weight_fundamental": base_fund,
            "factor_weight_event": base_event,
            "factor_weight_alternative": base_alt,
            "factor_weight_institutional": base_inst,
            "factor_weight_chip": base_chip,
        },
        {
            "tag": "corrected_b",
            "weight_scale": 0.85,
            "industry_scale": 0.85,
            "top_n": max(4, top_n_base - 2),
            "rebalance": "monthly",
            "signal_weight_momentum": base_sig * (0.90 if use_multifactor else 1.0),
            "factor_weight_fundamental": base_fund * (1.20 if use_multifactor else 1.0),
            "factor_weight_event": base_event * (0.85 if use_multifactor else 1.0),
            "factor_weight_alternative": base_alt * (0.80 if use_multifactor else 1.0),
            "factor_weight_institutional": base_inst * (1.10 if use_multifactor else 1.0),
            "factor_weight_chip": base_chip * (1.10 if use_multifactor else 1.0),
        },
        {
            "tag": "corrected_c",
            "weight_scale": 0.80,
            "industry_scale": 0.80,
            "top_n": max(4, top_n_base - 2),
            "rebalance": "weekly",
            "signal_weight_momentum": base_sig * (0.80 if use_multifactor else 1.0),
            "factor_weight_fundamental": base_fund * (1.35 if use_multifactor else 1.0),
            "factor_weight_event": base_event * (0.75 if use_multifactor else 1.0),
            "factor_weight_alternative": base_alt * (0.70 if use_multifactor else 1.0),
            "factor_weight_institutional": base_inst * (1.20 if use_multifactor else 1.0),
            "factor_weight_chip": base_chip * (1.20 if use_multifactor else 1.0),
        },
    ]


def _run_eval_bundle(
    *,
    token: str,
    args: argparse.Namespace,
    report_dir: Path,
    pipe_dir: Path,
    best: dict[str, object],
    tag: str,
    weight_scale: float = 1.0,
    industry_scale: float = 1.0,
    top_n_override: int | None = None,
    rebalance_override: str | None = None,
    signal_weight_momentum_override: float | None = None,
    factor_weight_fundamental_override: float | None = None,
    factor_weight_event_override: float | None = None,
    factor_weight_alternative_override: float | None = None,
    factor_weight_institutional_override: float | None = None,
    factor_weight_chip_override: float | None = None,
    max_turnover_per_rebalance_override: float | None = None,
    symbols_file: Path | None = None,
    multifactor_cache_dir: Path | None = None,
) -> dict[str, object]:
    """执行单次/滚动/压力三件套并返回指标。"""

    max_weight = max(0.05, float(best["max_weight"]) * weight_scale)
    max_industry_weight = max(0.20, float(best["max_industry_weight"]) * industry_scale)
    top_n = int(top_n_override if top_n_override is not None else int(best["top_n"]))
    rebalance_freq = str(rebalance_override if rebalance_override is not None else str(best["rebalance_freq"]))

    enable_multifactor = bool(best.get("enable_multifactor", False))
    # 默认使用 best 参数中的多因子权重；纠偏时可按 profile 覆盖。
    signal_weight_momentum = float(
        signal_weight_momentum_override
        if signal_weight_momentum_override is not None
        else best.get("signal_weight_momentum", 1.0)
    )
    factor_weight_fundamental = float(
        factor_weight_fundamental_override
        if factor_weight_fundamental_override is not None
        else best.get("factor_weight_fundamental", 0.0)
    )
    factor_weight_event = float(
        factor_weight_event_override
        if factor_weight_event_override is not None
        else best.get("factor_weight_event", 0.0)
    )
    factor_weight_alternative = float(
        factor_weight_alternative_override
        if factor_weight_alternative_override is not None
        else best.get("factor_weight_alternative", 0.0)
    )
    factor_weight_institutional = float(
        factor_weight_institutional_override
        if factor_weight_institutional_override is not None
        else best.get("factor_weight_institutional", 0.0)
    )
    factor_weight_chip = float(
        factor_weight_chip_override
        if factor_weight_chip_override is not None
        else best.get("factor_weight_chip", 0.0)
    )
    # 风控参数统一透传到 single / walk-forward / stress，避免脚本默认值不一致导致口径漂移。
    has_max_turnover_per_rebalance = (max_turnover_per_rebalance_override is not None) or ("max_turnover_per_rebalance" in best)
    max_turnover_per_rebalance = float(
        max_turnover_per_rebalance_override
        if max_turnover_per_rebalance_override is not None
        else best.get("max_turnover_per_rebalance", 0.5)
    )
    has_target_vol_annual = "target_vol_annual" in best
    target_vol_annual = float(best.get("target_vol_annual", 0.0))
    has_vol_lookback_days = "vol_lookback_days" in best
    vol_lookback_days = int(best.get("vol_lookback_days", 20))
    has_min_exposure = "min_exposure" in best
    min_exposure = float(best.get("min_exposure", 0.2))
    has_max_exposure = "max_exposure" in best
    max_exposure = float(best.get("max_exposure", 1.0))
    has_drawdown_soft_threshold = "drawdown_soft_threshold" in best
    drawdown_soft_threshold = float(best.get("drawdown_soft_threshold", -0.10))
    has_drawdown_soft_exposure = "drawdown_soft_exposure" in best
    drawdown_soft_exposure = float(best.get("drawdown_soft_exposure", 0.70))
    has_drawdown_hard_threshold = "drawdown_hard_threshold" in best
    drawdown_hard_threshold = float(best.get("drawdown_hard_threshold", -0.20))
    has_drawdown_hard_exposure = "drawdown_hard_exposure" in best
    drawdown_hard_exposure = float(best.get("drawdown_hard_exposure", 0.40))

    multifactor_args: list[str] = []
    if enable_multifactor:
        multifactor_args = [
            "--enable-multifactor",
            "--signal-weight-momentum",
            str(signal_weight_momentum),
            "--factor-weight-fundamental",
            str(factor_weight_fundamental),
            "--factor-weight-event",
            str(factor_weight_event),
            "--factor-weight-alternative",
            str(factor_weight_alternative),
            "--factor-weight-institutional",
            str(factor_weight_institutional),
            "--factor-weight-chip",
            str(factor_weight_chip),
        ]

    single_cmd = [
        sys.executable,
        "scripts/run_quant_mvp_tushare.py",
        "--token",
        token,
        "--start",
        args.start,
        "--end",
        args.end,
    ]
    if symbols_file is not None:
        single_cmd += ["--symbols-file", str(symbols_file)]
    else:
        single_cmd += ["--dynamic-universe", "--universe-size", "70", "--dynamic-max-symbols", "110"]
    single_cmd += [
        "--lookback",
        str(best["lookback"]),
        "--top-n",
        str(top_n),
        "--max-weight",
        str(max_weight),
        "--max-industry-weight",
        str(max_industry_weight),
        "--industry-dev-cap",
        str(best["industry_dev_cap"]),
        "--rebalance-freq",
        rebalance_freq,
        "--signal-mode",
        str(best.get("signal_mode", "momentum")),
        "--signal-vol-lookback-days",
        str(best.get("signal_vol_lookback_days", 20)),
        "--signal-vol-penalty",
        str(best.get("signal_vol_penalty", 0.0)),
        "--skip-existing",
    ]
    if has_max_turnover_per_rebalance:
        single_cmd += ["--max-turnover-per-rebalance", str(max_turnover_per_rebalance)]
    if has_target_vol_annual:
        single_cmd += ["--target-vol-annual", str(target_vol_annual)]
    if has_vol_lookback_days:
        single_cmd += ["--vol-lookback-days", str(vol_lookback_days)]
    if has_min_exposure:
        single_cmd += ["--min-exposure", str(min_exposure)]
    if has_max_exposure:
        single_cmd += ["--max-exposure", str(max_exposure)]
    if has_drawdown_soft_threshold:
        single_cmd += ["--drawdown-soft-threshold", str(drawdown_soft_threshold)]
    if has_drawdown_soft_exposure:
        single_cmd += ["--drawdown-soft-exposure", str(drawdown_soft_exposure)]
    if has_drawdown_hard_threshold:
        single_cmd += ["--drawdown-hard-threshold", str(drawdown_hard_threshold)]
    if has_drawdown_hard_exposure:
        single_cmd += ["--drawdown-hard-exposure", str(drawdown_hard_exposure)]
    if multifactor_cache_dir is not None:
        single_cmd += ["--multifactor-cache-dir", str(multifactor_cache_dir)]
    single_cmd += multifactor_args
    _run_cmd(
        single_cmd,
        retries=args.retries,
        retry_sleep=args.retry_sleep,
        log_path=pipe_dir / f"{tag}_single.log",
        timeout_seconds=args.cmd_timeout_seconds,
    )

    wf_csv = pipe_dir / f"{tag}_walkforward.csv"
    wf_cmd = [
        sys.executable,
        "scripts/run_quant_walkforward_tushare.py",
        "--token",
        token,
        "--start",
        args.start,
        "--end",
        args.end,
    ]
    if symbols_file is not None:
        wf_cmd += ["--symbols-file", str(symbols_file)]
    else:
        wf_cmd += ["--dynamic-universe", "--universe-size", "70", "--dynamic-max-symbols", "110"]
    wf_cmd += [
        "--lookbacks",
        str(best["lookback"]),
        "--top-n-list",
        str(top_n),
        "--max-weight-list",
        str(max_weight),
        "--max-industry-weight-list",
        str(max_industry_weight),
        "--industry-dev-cap-list",
        str(best["industry_dev_cap"]),
        "--rebalance-freq-list",
        rebalance_freq,
        "--signal-mode",
        str(best.get("signal_mode", "momentum")),
        "--signal-vol-lookback-days",
        str(best.get("signal_vol_lookback_days", 20)),
        "--signal-vol-penalty",
        str(best.get("signal_vol_penalty", 0.0)),
        "--objective",
        args.objective,
        "--train-months",
        str(args.wf_train_months),
        "--test-months",
        str(args.wf_test_months),
        "--out",
        str(wf_csv),
        "--skip-existing",
        "--insufficient-data-ok",
    ]
    if has_max_turnover_per_rebalance:
        wf_cmd += ["--max-turnover-per-rebalance", str(max_turnover_per_rebalance)]
    if has_target_vol_annual:
        wf_cmd += ["--target-vol-annual", str(target_vol_annual)]
    if has_vol_lookback_days:
        wf_cmd += ["--vol-lookback-days", str(vol_lookback_days)]
    if has_min_exposure:
        wf_cmd += ["--min-exposure", str(min_exposure)]
    if has_max_exposure:
        wf_cmd += ["--max-exposure", str(max_exposure)]
    if has_drawdown_soft_threshold:
        wf_cmd += ["--drawdown-soft-threshold", str(drawdown_soft_threshold)]
    if has_drawdown_soft_exposure:
        wf_cmd += ["--drawdown-soft-exposure", str(drawdown_soft_exposure)]
    if has_drawdown_hard_threshold:
        wf_cmd += ["--drawdown-hard-threshold", str(drawdown_hard_threshold)]
    if has_drawdown_hard_exposure:
        wf_cmd += ["--drawdown-hard-exposure", str(drawdown_hard_exposure)]
    if multifactor_cache_dir is not None:
        wf_cmd += ["--multifactor-cache-dir", str(multifactor_cache_dir)]
    wf_cmd += multifactor_args
    wf_log = pipe_dir / f"{tag}_walkforward.log"
    try:
        _run_cmd(
            wf_cmd,
            retries=args.retries,
            retry_sleep=args.retry_sleep,
            log_path=wf_log,
            timeout_seconds=args.cmd_timeout_seconds,
        )
    except RuntimeError:
        if not _log_contains_no_valid_walkforward(wf_log):
            raise

    stress_summary = pipe_dir / f"{tag}_stress_summary.csv"
    stress_cmd = [
        sys.executable,
        "scripts/run_quant_stress_tushare.py",
        "--token",
        token,
        "--start",
        args.start,
        "--end",
        args.end,
    ]
    if symbols_file is not None:
        stress_cmd += ["--symbols-file", str(symbols_file)]
    else:
        stress_cmd += ["--dynamic-universe", "--universe-size", "70", "--dynamic-max-symbols", "110"]
    stress_cmd += [
        "--lookbacks",
        str(best["lookback"]),
        "--top-n-list",
        str(top_n),
        "--max-weight-list",
        str(max_weight),
        "--max-industry-weight-list",
        str(max_industry_weight),
        "--industry-dev-cap-list",
        str(best["industry_dev_cap"]),
        "--rebalance-freq-list",
        rebalance_freq,
        "--signal-mode",
        str(best.get("signal_mode", "momentum")),
        "--signal-vol-lookback-days",
        str(best.get("signal_vol_lookback_days", 20)),
        "--signal-vol-penalty",
        str(best.get("signal_vol_penalty", 0.0)),
        "--objective",
        args.objective,
        "--summary-out",
        str(stress_summary),
        "--detail-out",
        str(pipe_dir / f"{tag}_stress_detail.csv"),
        "--skip-existing",
    ]
    if has_max_turnover_per_rebalance:
        stress_cmd += ["--max-turnover-per-rebalance", str(max_turnover_per_rebalance)]
    if has_target_vol_annual:
        stress_cmd += ["--target-vol-annual", str(target_vol_annual)]
    if has_vol_lookback_days:
        stress_cmd += ["--vol-lookback-days", str(vol_lookback_days)]
    if has_min_exposure:
        stress_cmd += ["--min-exposure", str(min_exposure)]
    if has_max_exposure:
        stress_cmd += ["--max-exposure", str(max_exposure)]
    if has_drawdown_soft_threshold:
        stress_cmd += ["--drawdown-soft-threshold", str(drawdown_soft_threshold)]
    if has_drawdown_soft_exposure:
        stress_cmd += ["--drawdown-soft-exposure", str(drawdown_soft_exposure)]
    if has_drawdown_hard_threshold:
        stress_cmd += ["--drawdown-hard-threshold", str(drawdown_hard_threshold)]
    if has_drawdown_hard_exposure:
        stress_cmd += ["--drawdown-hard-exposure", str(drawdown_hard_exposure)]
    if multifactor_cache_dir is not None:
        stress_cmd += ["--multifactor-cache-dir", str(multifactor_cache_dir)]
    stress_cmd += multifactor_args
    _run_cmd(
        stress_cmd,
        retries=args.retries,
        retry_sleep=args.retry_sleep,
        log_path=pipe_dir / f"{tag}_stress.log",
        timeout_seconds=args.cmd_timeout_seconds,
    )

    single_json = sorted(report_dir.glob("tushare_run_20*.json"))[-1]
    single_payload = json.loads(single_json.read_text(encoding="utf-8"))
    single = single_payload["strategy"]

    wf_cum, wf_win, wf_avg_sharpe, wf_available, wf_status, oos_window_count = _load_walkforward_metrics(wf_csv, wf_log)

    stress_rows = list(csv.DictReader(stress_summary.open("r", encoding="utf-8")))
    best_stress = stress_rows[0]
    stress_std_sharpe = float(best_stress["std_sharpe"])
    stress_worst_dd = float(best_stress["worst_drawdown"])

    evaluated_params = {
        "lookback": int(best["lookback"]),
        "top_n": int(top_n),
        "max_weight": float(max_weight),
        "max_industry_weight": float(max_industry_weight),
        "industry_dev_cap": float(best["industry_dev_cap"]),
        "rebalance_freq": str(rebalance_freq),
        "signal_mode": str(best.get("signal_mode", "momentum")),
        "signal_vol_lookback_days": int(best.get("signal_vol_lookback_days", 20)),
        "signal_vol_penalty": float(best.get("signal_vol_penalty", 0.0)),
        "enable_multifactor": bool(enable_multifactor),
        "signal_weight_momentum": float(signal_weight_momentum),
        "factor_weight_fundamental": float(factor_weight_fundamental),
        "factor_weight_event": float(factor_weight_event),
        "factor_weight_alternative": float(factor_weight_alternative),
        "factor_weight_institutional": float(factor_weight_institutional),
        "factor_weight_chip": float(factor_weight_chip),
    }
    if has_max_turnover_per_rebalance:
        evaluated_params["max_turnover_per_rebalance"] = float(max_turnover_per_rebalance)
    if has_target_vol_annual:
        evaluated_params["target_vol_annual"] = float(target_vol_annual)
    if has_vol_lookback_days:
        evaluated_params["vol_lookback_days"] = int(vol_lookback_days)
    if has_min_exposure:
        evaluated_params["min_exposure"] = float(min_exposure)
    if has_max_exposure:
        evaluated_params["max_exposure"] = float(max_exposure)
    if has_drawdown_soft_threshold:
        evaluated_params["drawdown_soft_threshold"] = float(drawdown_soft_threshold)
    if has_drawdown_soft_exposure:
        evaluated_params["drawdown_soft_exposure"] = float(drawdown_soft_exposure)
    if has_drawdown_hard_threshold:
        evaluated_params["drawdown_hard_threshold"] = float(drawdown_hard_threshold)
    if has_drawdown_hard_exposure:
        evaluated_params["drawdown_hard_exposure"] = float(drawdown_hard_exposure)

    gate = _gate_rows(
        single={
            "annual_return": float(single["annual_return"]),
            "max_drawdown": float(single["max_drawdown"]),
            "sharpe": float(single["sharpe"]),
        },
        wf_cum=wf_cum,
        wf_win=wf_win,
        wf_avg_sharpe=wf_avg_sharpe,
        stress_std_sharpe=stress_std_sharpe,
        stress_worst_dd=stress_worst_dd,
        oos_window_count=oos_window_count,
        objective=args.objective,
    )
    # T3：读取 self_acceptance 聚合后的 ops_readiness，把它作为 PASS 的 hard requirement。
    ops_readiness = _load_ops_readiness(report_dir)
    return {
        "tag": tag,
        "best_params": evaluated_params,
        "single": single,
        "wf_oos_cum_return": wf_cum,
        "wf_win_rate": wf_win,
        "wf_avg_sharpe": wf_avg_sharpe,
        "wf_available": wf_available,
        "wf_status": wf_status,
        "stress_std_sharpe": stress_std_sharpe,
        "stress_worst_dd": stress_worst_dd,
        "gate": gate,
        "ops_readiness": ops_readiness,
        "decision": _decision_with_context(
            gate,
            objective=args.objective,
            wf_status=wf_status,
            ops_readiness=ops_readiness,
        ),
        "max_weight_used": max_weight,
        "max_industry_weight_used": max_industry_weight,
        "top_n_used": top_n,
        "rebalance_freq_used": rebalance_freq,
        "enable_multifactor_used": enable_multifactor,
        "signal_weight_momentum_used": signal_weight_momentum,
        "factor_weight_fundamental_used": factor_weight_fundamental,
        "factor_weight_event_used": factor_weight_event,
        "factor_weight_alternative_used": factor_weight_alternative,
        "factor_weight_institutional_used": factor_weight_institutional,
        "factor_weight_chip_used": factor_weight_chip,
        "objective_used": args.objective,
    }


def main() -> None:
    args = _parse_args()
    token = args.token.strip()
    if not token:
        raise ValueError("missing token")

    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    pipe_dir = report_dir / f"daily_pipeline_{run_id}"
    pipe_dir.mkdir(parents=True, exist_ok=True)

    # ── 预先解析 eval bundle 股票池，全流程复用 ──
    if args.symbols_file.strip():
        eval_universe = _load_symbols_file(Path(args.symbols_file.strip()))
        universe_window_start = args.start
        universe_window_end = args.end
    else:
        universe_window_start, universe_window_end = _resolve_universe_window(
            start=args.start,
            end=args.end,
            lookback_months=int(args.universe_lookback_months),
        )
        eval_universe = select_universe_symbols_dynamic(
            token=token,
            start_date=universe_window_start,
            end_date=universe_window_end,
            snapshot_size=70,
            max_symbols=110,
        )
    eval_symbols_file = pipe_dir / "eval_universe.txt"
    eval_symbols_file.write_text("\n".join(eval_universe), encoding="utf-8")
    universe_meta_file = pipe_dir / "eval_universe_meta.json"
    if args.symbols_file.strip():
        universe_source = "symbols_file"
    elif int(args.universe_lookback_months) <= 0:
        universe_source = "dynamic_full_window_union"
    else:
        universe_source = "dynamic_recent_window"
    universe_meta_file.write_text(
        json.dumps(
            {
                "source": universe_source,
                "window_start": universe_window_start,
                "window_end": universe_window_end,
                "lookback_months": int(args.universe_lookback_months),
                "count": int(len(eval_universe)),
                "survivor_bias_note": (
                    "Monthly snapshots union over the entire [start, end] window. "
                    "This mitigates the prior 'last 12 months drive the entire 2021+ backtest' bias, "
                    "but still includes a survivor-bias residual: stocks that exited the market mid-window "
                    "are present in earlier monthly snapshots but absent in later ones. "
                    "True point-in-time selection requires a UniverseProvider that filters per rebalance day. (TODO)"
                ),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    # 多因子缓存目录（跨 run 复用，避免每次冷启动拉取）
    mf_cache_dir = report_dir / "_mf_cache"
    mf_cache_dir.mkdir(parents=True, exist_ok=True)

    if args.run_auto_tune:
        # auto_tune 直接复用评估股票池，避免选参池与评估池错配导致参数漂移。
        auto_universe = _build_auto_tune_universe(eval_universe, args.auto_tune_max_symbols)
        auto_symbols_file = pipe_dir / "auto_tune_universe.txt"
        auto_symbols_file.write_text("\n".join(auto_universe), encoding="utf-8")
        search_space = _build_auto_tune_search_space(args.objective)
        auto_cmd = [
            sys.executable,
            "scripts/run_quant_auto_tune_tushare.py",
            "--token",
            token,
            "--start",
            args.start,
            "--end",
            args.end,
            "--symbols-file",
            str(auto_symbols_file),
            "--lookbacks",
            search_space["lookbacks"],
            "--top-n-list",
            search_space["top_n_list"],
            "--max-weight-list",
            search_space["max_weight_list"],
            "--max-industry-weight-list",
            search_space["max_industry_weight_list"],
            "--industry-dev-cap-list",
            search_space["industry_dev_cap_list"],
            "--rebalance-freq-list",
            search_space["rebalance_freq_list"],
            "--signal-mode-list",
            search_space["signal_mode_list"],
            "--signal-vol-lookback-list",
            search_space["signal_vol_lookback_list"],
            "--signal-vol-penalty-list",
            search_space["signal_vol_penalty_list"],
            "--top-k",
            search_space["top_k"],
            "--objective",
            args.objective,
            "--enable-multifactor",
            "--signal-weight-momentum",
            "0.8",
            "--factor-weight-fundamental",
            "0.5",
            "--factor-weight-event",
            "0.2",
            "--factor-weight-alternative",
            "0.3",
            "--skip-existing",
            "--train-months",
            str(args.wf_train_months),
            "--test-months",
            str(args.wf_test_months),
            "--multifactor-cache-dir",
            str(mf_cache_dir),
            "--turnover-target",
            "12.0",
            "--turnover-penalty",
            "0.05",
            "--max-acceptable-turnover",
            "18.0",
            "--min-oos-win-rate",
            "0.50",
            "--min-in-sample-annual",
            "0.10",
            "--min-in-sample-sharpe",
            "0.70",
            "--win-rate-target",
            "0.52",
            "--win-rate-penalty",
            "0.60",
            "--max-turnover-per-rebalance",
            "0.35",
        ]
        if args.objective == "return_first":
            auto_cmd += [
                "--drawdown-soft-threshold",
                "-0.12",
                "--drawdown-soft-exposure",
                "0.75",
                "--drawdown-hard-threshold",
                "-0.22",
                "--drawdown-hard-exposure",
                "0.45",
                "--target-vol-annual",
                search_space["target_vol_annual"],
            ]
        _run_cmd(
            auto_cmd,
            retries=args.retries,
            retry_sleep=args.retry_sleep,
            log_path=pipe_dir / "step1_auto_tune.log",
            timeout_seconds=args.cmd_timeout_seconds,
        )

    best = _load_best_params(report_dir)
    if args.force_enable_multifactor:
        best["enable_multifactor"] = True
        factor_weight_sum = sum(
            float(best.get(k, 0.0) or 0.0)
            for k in (
                "factor_weight_fundamental",
                "factor_weight_event",
                "factor_weight_alternative",
                "factor_weight_institutional",
                "factor_weight_chip",
            )
        )
        if factor_weight_sum <= 1e-12:
            best["signal_weight_momentum"] = 0.7
            best["factor_weight_alternative"] = 0.3

    # 数据新鲜度检查
    data_dir = Path("data/quant_mvp/tushare_daily")
    if data_dir.exists():
        freshness = check_csv_freshness(data_dir)
        if not freshness.is_fresh:
            alert_data_stale(
                freshness.days_stale,
                str(freshness.latest_date or "N/A"),
                alert_log_dir=pipe_dir,
            )

    initial_eval = _run_eval_bundle(
        token=token,
        args=args,
        report_dir=report_dir,
        pipe_dir=pipe_dir,
        best=best,
        tag="initial",
        weight_scale=1.0,
        industry_scale=1.0,
        symbols_file=eval_symbols_file,
        multifactor_cache_dir=mf_cache_dir,
    )
    final_eval = initial_eval
    correction_eval: dict[str, object] | None = None
    correction_trials: list[dict[str, object]] = []
    fallback_eval: dict[str, object] | None = None

    if (
        (not args.disable_auto_correct_drawdown)
        and initial_eval["decision"] == "FAIL"
        and _should_run_drawdown_correction(initial_eval["gate"])
    ):
        correction_profiles = _build_correction_profiles(best, objective=args.objective)
        limit = max(1, int(args.correction_max_profiles))
        for profile in correction_profiles[:limit]:
            trial = _run_eval_bundle(
                token=token,
                args=args,
                report_dir=report_dir,
                pipe_dir=pipe_dir,
                best=best,
                tag=str(profile["tag"]),
                weight_scale=float(profile["weight_scale"]),
                industry_scale=float(profile["industry_scale"]),
                top_n_override=int(profile["top_n"]),
                rebalance_override=str(profile["rebalance"]),
                signal_weight_momentum_override=float(profile["signal_weight_momentum"]),
                factor_weight_fundamental_override=float(profile["factor_weight_fundamental"]),
                factor_weight_event_override=float(profile["factor_weight_event"]),
                factor_weight_alternative_override=float(profile["factor_weight_alternative"]),
                factor_weight_institutional_override=float(profile["factor_weight_institutional"]),
                factor_weight_chip_override=float(profile["factor_weight_chip"]),
                max_turnover_per_rebalance_override=(
                    float(profile["max_turnover_per_rebalance"])
                    if "max_turnover_per_rebalance" in profile
                    else None
                ),
                symbols_file=eval_symbols_file,
                multifactor_cache_dir=mf_cache_dir,
            )
            correction_trials.append(trial)

        correction_eval = _choose_best_correction(correction_trials, objective=args.objective)
        if correction_eval is not None and correction_eval["decision"] == "PASS":
            final_eval = correction_eval

    if final_eval["decision"] == "FAIL":
        prev_pass_best = _load_previous_pass_best_params(
            report_dir,
            current_pipe_dir=pipe_dir,
            objective=args.objective,
        )
        if isinstance(prev_pass_best, dict) and prev_pass_best:
            fallback_eval = _run_eval_bundle(
                token=token,
                args=args,
                report_dir=report_dir,
                pipe_dir=pipe_dir,
                best=prev_pass_best,
                tag="fallback_prev_pass",
                weight_scale=1.0,
                industry_scale=1.0,
                symbols_file=eval_symbols_file,
                multifactor_cache_dir=mf_cache_dir,
            )
            if fallback_eval["decision"] == "PASS":
                final_eval = fallback_eval

    # Gate 失败告警
    if final_eval["decision"] == "FAIL":
        failed = _failed_metric_names(final_eval["gate"])
        alert_gate_fail(failed, alert_log_dir=pipe_dir)

    with (pipe_dir / "investment_gate.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["metric", "value", "threshold", "pass"])
        w.writeheader()
        w.writerows(final_eval["gate"])
    (pipe_dir / "investment_gate_summary.json").write_text(
        json.dumps({"decision": final_eval["decision"], "metrics": final_eval["gate"]}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    daily_guard_paths: dict[str, str] = {}
    stock_advice_paths: dict[str, str] = {}
    if args.run_daily_guard:
        pipeline_params_file = _prepare_pipeline_params_file(
            report_dir=report_dir,
            pipe_dir=pipe_dir,
            best_params=final_eval.get("best_params", best) if isinstance(final_eval, dict) else best,
        )
        guard_cmd = [
            sys.executable,
            "scripts/run_quant_daily_guard_tushare.py",
            "--token",
            token,
            "--start",
            args.start,
            "--end",
            args.end,
            "--params-file",
            str(pipeline_params_file),
            "--force-refresh-freeze",
            "--skip-existing",
            "--symbols-file",
            str(eval_symbols_file),
        ]
        _run_cmd(
            guard_cmd,
            retries=args.retries,
            retry_sleep=args.retry_sleep,
            log_path=pipe_dir / "step3_daily_guard.log",
            timeout_seconds=args.cmd_timeout_seconds,
        )
        daily_guard_paths = {
            "daily_guard_latest_json": str(report_dir / "daily_guard_latest.json"),
            "daily_guard_latest_md": str(report_dir / "daily_guard_latest.md"),
            "daily_execution_plan_latest_json": str(report_dir / "daily_execution_plan_latest.json"),
            "daily_execution_plan_latest_md": str(report_dir / "daily_execution_plan_latest.md"),
            "pipeline_params_file": str(pipeline_params_file),
        }
        stock_advice_params_file = _prepare_stock_advice_params_file(
            report_dir=report_dir,
            pipe_dir=pipe_dir,
            fallback_best=best,
        )
        stock_cmd = [
            sys.executable,
            "scripts/run_quant_stock_advice_tushare.py",
            "--token",
            token,
            "--start",
            args.start,
            "--end",
            args.end,
            "--params-file",
            str(stock_advice_params_file),
            "--daily-plan-file",
            str(report_dir / "daily_execution_plan_latest.json"),
            "--report-dir",
            str(report_dir),
            "--objective",
            args.objective,
            "--symbols",
            ",".join(eval_universe),
            "--skip-existing",
        ]
        _run_cmd(
            stock_cmd,
            retries=args.retries,
            retry_sleep=args.retry_sleep,
            log_path=pipe_dir / "step3b_stock_advice.log",
            timeout_seconds=args.cmd_timeout_seconds,
        )
        stock_advice_paths = {
            "stock_advice_latest_json": str(report_dir / "stock_advice_latest.json"),
            "stock_advice_latest_md": str(report_dir / "stock_advice_latest.md"),
            "stock_advice_params_file": str(stock_advice_params_file),
        }

    intraday_paths: dict[str, str] = {}
    intraday_snapshot: dict[str, object] | None = None
    if args.run_intraday_ashare:
        intraday_pipeline_context_file = pipe_dir / "intraday_pipeline_context.json"
        intraday_pipeline_context_file.write_text(
            json.dumps(
                {
                    "run_id": run_id,
                    "objective": args.objective,
                    "decision": final_eval["decision"],
                    "final_eval_tag": final_eval["tag"],
                    "eval_universe": {
                        "window_start": universe_window_start,
                        "window_end": universe_window_end,
                        "lookback_months": int(args.universe_lookback_months),
                        "count": int(len(eval_universe)),
                    },
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        intraday_cmd = _build_intraday_cmd(
            token=token,
            args=args,
            report_dir=report_dir,
            pipeline_file=intraday_pipeline_context_file,
        )
        _run_cmd(
            intraday_cmd,
            retries=args.retries,
            retry_sleep=args.retry_sleep,
            log_path=pipe_dir / "step4_intraday_ashare.log",
            timeout_seconds=args.cmd_timeout_seconds,
        )
        latest_intraday_json = report_dir / "intraday_advice_latest.json"
        latest_intraday_md = report_dir / "intraday_advice_latest.md"
        intraday_paths = {
            "intraday_advice_latest_json": str(latest_intraday_json),
            "intraday_advice_latest_md": str(latest_intraday_md),
        }
        if latest_intraday_json.exists():
            payload = json.loads(latest_intraday_json.read_text(encoding="utf-8"))
            top = payload.get("top_signals") or []
            if isinstance(top, list):
                top3 = [str(x.get("symbol", "")) for x in top[:3] if isinstance(x, dict) and x.get("symbol")]
            else:
                top3 = []
            intraday_snapshot = {
                "frequency": payload.get("frequency"),
                "risk_state": payload.get("risk_state"),
                "recommendation": payload.get("recommendation"),
                "top3_symbols": top3,
            }

    benchmark_excess = _build_benchmark_excess(
        token=token,
        start_date=args.start,
        end_date=args.end,
        strategy_total_return=float(final_eval["single"]["total_return"]),
        strategy_annual_return=float(final_eval["single"]["annual_return"]),
        benchmark_codes=_parse_str_list(args.benchmark_codes),
    )

    summary = {
        "run_id": run_id,
        "objective": args.objective,
        "decision": final_eval["decision"],
        "eval_universe": {
            "file": str(eval_symbols_file),
            "meta_file": str(universe_meta_file),
            "window_start": universe_window_start,
            "window_end": universe_window_end,
            "lookback_months": int(args.universe_lookback_months),
            "count": int(len(eval_universe)),
        },
        "best_params": best,
        "initial_eval": initial_eval,
        "correction_eval": correction_eval,
        "correction_trials": correction_trials,
        "fallback_eval": fallback_eval,
        "final_eval_tag": final_eval["tag"],
        "daily_guard": daily_guard_paths,
        "stock_advice": stock_advice_paths,
        "intraday": intraday_paths,
        "intraday_snapshot": intraday_snapshot,
        "benchmark_excess": benchmark_excess,
    }
    today_trade_brief_paths: dict[str, str] = {}
    try:
        today_trade_brief_paths = _build_today_trade_brief(report_dir=report_dir, pipe_dir=pipe_dir, run_id=run_id)
    except Exception as exc:  # noqa: BLE001
        today_trade_brief_paths = {"error": str(exc)}
    summary["today_trade_brief"] = today_trade_brief_paths
    param_consistency = _collect_param_consistency(final_eval=final_eval, report_dir=report_dir)
    summary["param_consistency"] = param_consistency
    if args.strict_param_consistency and not bool(param_consistency.get("is_consistent")):
        raise RuntimeError("param consistency check failed under --strict-param-consistency")
    maturity_paths: dict[str, str] = {}
    daily_plan_latest_json = report_dir / "daily_execution_plan_latest.json"
    maturity_cmd = [
        sys.executable,
        "scripts/run_quant_maturity_review.py",
        "--report-dir",
        str(report_dir),
        "--single-log",
        str(pipe_dir / f"{final_eval['tag']}_single.log"),
        "--walkforward-log",
        str(pipe_dir / f"{final_eval['tag']}_walkforward.log"),
        "--daily-guard-json",
        str(report_dir / "daily_guard_latest.json"),
        "--stock-advice-json",
        str(report_dir / "stock_advice_latest.json"),
        "--daily-plan-json",
        str(daily_plan_latest_json),
        "--auto-tune-json",
        str(_resolve_latest_auto_tune_run(report_dir)),
        "--factor-ab-history",
        str(report_dir / "factor_ab_history.csv"),
    ]
    try:
        _run_cmd(
            maturity_cmd,
            retries=1,
            retry_sleep=0.1,
            log_path=pipe_dir / "step5_maturity_review.log",
            timeout_seconds=args.cmd_timeout_seconds,
        )
        maturity_paths = {
            "maturity_review_latest_json": str(report_dir / "maturity_review_latest.json"),
            "maturity_review_latest_md": str(report_dir / "maturity_review_latest.md"),
        }
    except Exception:
        maturity_paths = {}

    summary["maturity"] = maturity_paths

    real_positions_paths: dict[str, str] = {}
    positions_file = Path(args.positions_file)
    positions_db = report_dir / "quant_state.sqlite"
    if args.run_real_positions and (positions_db.exists() or positions_file.exists()):
        real_positions_cmd = [
            sys.executable,
            "scripts/run_quant_real_positions_tushare.py",
            "--token",
            token,
            "--positions-file",
            str(positions_file),
            "--stock-advice-file",
            str(report_dir / "stock_advice_latest.json"),
            "--intraday-file",
            str(report_dir / "intraday_advice_latest.json"),
            "--report-dir",
            str(report_dir),
            "--skip-existing",
        ]
        _run_cmd(
            real_positions_cmd,
            retries=1,
            retry_sleep=0.1,
            log_path=pipe_dir / "step6_real_positions.log",
            timeout_seconds=args.cmd_timeout_seconds,
        )
        real_positions_paths = {
            "real_positions_track_latest_json": str(report_dir / "real_positions_track_latest.json"),
            "real_positions_track_latest_md": str(report_dir / "real_positions_track_latest.md"),
        }
    summary["real_positions"] = real_positions_paths
    (pipe_dir / "pipeline_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        "# 日常流水线汇总",
        "",
        f"- run_id: {run_id}",
        f"- objective: {args.objective}",
        f"- decision: {final_eval['decision']}",
        f"- final_eval_tag: {final_eval['tag']}",
        f"- eval_universe_count: {len(eval_universe)}",
        f"- eval_universe_window: {universe_window_start} -> {universe_window_end}",
        f"- eval_universe_lookback_months: {int(args.universe_lookback_months)}",
        f"- max_weight_used: {float(final_eval['max_weight_used']):.4f}",
        f"- max_industry_weight_used: {float(final_eval['max_industry_weight_used']):.4f}",
        f"- enable_multifactor_used: {final_eval['enable_multifactor_used']}",
        f"- signal_weight_momentum_used: {float(final_eval['signal_weight_momentum_used']):.4f}",
        f"- factor_weight_fundamental_used: {float(final_eval['factor_weight_fundamental_used']):.4f}",
        f"- factor_weight_event_used: {float(final_eval['factor_weight_event_used']):.4f}",
        f"- factor_weight_alternative_used: {float(final_eval['factor_weight_alternative_used']):.4f}",
        f"- factor_weight_institutional_used: {float(final_eval['factor_weight_institutional_used']):.4f}",
        f"- factor_weight_chip_used: {float(final_eval['factor_weight_chip_used']):.4f}",
        "",
        "## Gate 明细",
    ]
    for r in final_eval["gate"]:
        md_lines.append(
            f"- {r['metric']}: value={float(r['value']):.6f}, threshold={float(r['threshold']):.6f}, pass={r['pass']}"
        )
    if correction_eval is not None:
        md_lines.extend(["", f"- correction_decision: {correction_eval['decision']}"])
    if daily_guard_paths:
        md_lines.extend(["", "## Daily Guard", f"- daily_guard_latest_json: {daily_guard_paths['daily_guard_latest_json']}"])
    if stock_advice_paths:
        md_lines.extend(["", "## Stock Advice"])
        md_lines.append(f"- stock_advice_latest_json: {stock_advice_paths['stock_advice_latest_json']}")
        md_lines.append(f"- stock_advice_params_file: {stock_advice_paths['stock_advice_params_file']}")
    if today_trade_brief_paths:
        md_lines.extend(["", "## Today Trade Brief"])
        for k in ("today_trade_brief_latest_json", "today_trade_brief_latest_md"):
            if k in today_trade_brief_paths:
                md_lines.append(f"- {k}: {today_trade_brief_paths[k]}")
        if "error" in today_trade_brief_paths:
            md_lines.append(f"- error: {today_trade_brief_paths['error']}")
    md_lines.extend(["", "## Param Consistency", f"- is_consistent: {param_consistency.get('is_consistent')}"])
    for item in param_consistency.get("items", []):
        if not isinstance(item, dict):
            continue
        md_lines.append(
            f"- {item.get('name')}: pipeline={item.get('pipeline')}, daily_guard={item.get('daily_guard')}, "
            f"stock_advice={item.get('stock_advice')}, consistent={item.get('consistent')}"
        )
    if intraday_paths:
        md_lines.extend(["", "## Intraday"])
        md_lines.append(f"- intraday_advice_latest_json: {intraday_paths['intraday_advice_latest_json']}")
        if intraday_snapshot:
            md_lines.append(f"- intraday_frequency: {intraday_snapshot.get('frequency')}")
            md_lines.append(f"- intraday_risk_state: {intraday_snapshot.get('risk_state')}")
            md_lines.append(f"- intraday_recommendation: {intraday_snapshot.get('recommendation')}")
            md_lines.append(f"- intraday_top3: {', '.join(intraday_snapshot.get('top3_symbols', []))}")
    if benchmark_excess:
        md_lines.extend(["", "## Benchmark Excess"])
        for row in benchmark_excess:
            code = str(row.get("benchmark_code", ""))
            if row.get("error"):
                md_lines.append(f"- {code}: error={row.get('error')}")
                continue
            md_lines.append(
                f"- {code}: bm_total={float(row['benchmark_total_return']):.4f}, "
                f"bm_annual={float(row['benchmark_annual_return']):.4f}, "
                f"excess_total={float(row['excess_total_return']):.4f}, "
                f"excess_annual={float(row['excess_annual_return']):.4f}"
            )
    md_lines.extend(["", "## Walkforward Status"])
    md_lines.append(f"- wf_available: {final_eval['wf_available']}")
    md_lines.append(f"- wf_status: {final_eval['wf_status']}")
    if maturity_paths:
        md_lines.extend(["", "## Maturity Review"])
        md_lines.append(f"- maturity_review_latest_json: {maturity_paths['maturity_review_latest_json']}")
        md_lines.append(f"- maturity_review_latest_md: {maturity_paths['maturity_review_latest_md']}")
    if real_positions_paths:
        md_lines.extend(["", "## Real Positions"])
        md_lines.append(f"- real_positions_track_latest_json: {real_positions_paths['real_positions_track_latest_json']}")
        md_lines.append(f"- real_positions_track_latest_md: {real_positions_paths['real_positions_track_latest_md']}")
    (pipe_dir / "pipeline_summary.md").write_text("\n".join(md_lines), encoding="utf-8")

    latest_dir = report_dir / "daily_pipeline_latest"
    latest_dir.mkdir(parents=True, exist_ok=True)
    (latest_dir / "pipeline_summary.json").write_text((pipe_dir / "pipeline_summary.json").read_text(encoding="utf-8"), encoding="utf-8")
    (latest_dir / "pipeline_summary.md").write_text((pipe_dir / "pipeline_summary.md").read_text(encoding="utf-8"), encoding="utf-8")
    _refresh_copilot_report("daily_pipeline")

    print("=== Daily Pipeline ===")
    print(f"Objective   : {args.objective}")
    print(f"Pipeline Dir: {pipe_dir}")
    print(f"Decision    : {final_eval['decision']}")
    print(f"Final Tag   : {final_eval['tag']}")
    print(f"Summary MD  : {pipe_dir / 'pipeline_summary.md'}")
    print(f"Summary JSON: {pipe_dir / 'pipeline_summary.json'}")
    if today_trade_brief_paths:
        print("=== 今日交易建议摘要 ===")
        if "today_trade_brief_latest_md" in today_trade_brief_paths:
            print(f"Brief MD    : {today_trade_brief_paths['today_trade_brief_latest_md']}")
        if "today_trade_brief_latest_json" in today_trade_brief_paths:
            print(f"Brief JSON  : {today_trade_brief_paths['today_trade_brief_latest_json']}")
        if "error" in today_trade_brief_paths:
            print(f"Brief Error : {today_trade_brief_paths['error']}")


if __name__ == "__main__":
    main()
