"""日常流水线门槛判定测试。"""

from argparse import Namespace
import json
import subprocess
import time
from pathlib import Path

import pytest

import scripts.run_quant_daily_pipeline_tushare as daily_pipeline
from scripts.run_quant_daily_pipeline_tushare import (
    _build_auto_tune_search_space,
    _build_auto_tune_universe,
    _build_intraday_cmd,
    _build_correction_profiles,
    _choose_best_correction,
    _decision,
    _decision_with_context,
    _gate_thresholds,
    _gate_rows,
    _load_ops_readiness,
    _load_walkforward_metrics,
    _parse_args,
    _pick_newer_file,
    _resolve_latest_auto_tune_run,
    _resolve_universe_window,
    _should_run_drawdown_correction,
)


def test_gate_rows_all_pass() -> None:
    rows = _gate_rows(
        single={"annual_return": 0.12, "max_drawdown": -0.1, "sharpe": 1.0},
        wf_cum=0.2,
        wf_win=0.6,
        wf_avg_sharpe=0.5,
        stress_std_sharpe=0.1,
        stress_worst_dd=-0.15,
        oos_window_count=9,
    )
    assert all(bool(r["pass"]) for r in rows)


def test_gate_rows_detect_fail() -> None:
    rows = _gate_rows(
        single={"annual_return": 0.02, "max_drawdown": -0.3, "sharpe": 0.2},
        wf_cum=-0.1,
        wf_win=0.2,
        wf_avg_sharpe=-0.3,
        stress_std_sharpe=0.4,
        stress_worst_dd=-0.25,
        oos_window_count=1,
    )
    assert any(not bool(r["pass"]) for r in rows)


def test_today_trade_brief_recomputes_effective_action_from_latest_intraday(tmp_path: Path) -> None:
    report_dir = tmp_path / "reports"
    pipe_dir = report_dir / "daily_pipeline_20260430_084051"
    pipe_dir.mkdir(parents=True)
    (report_dir / "daily_execution_plan_latest.json").write_text(
        '{"risk_state":"NORMAL","allow_new_positions":true,"target_exposure":0.8}',
        encoding="utf-8",
    )
    (report_dir / "daily_guard_latest.json").write_text('{"summary":{}}', encoding="utf-8")
    (report_dir / "stock_advice_latest.json").write_text(
        json.dumps(
            {
                "risk_state": "NORMAL",
                "allow_new_positions": True,
                "target_exposure": 0.8,
                "final_execution_plan": [
                    {
                        "symbol": "000001.SZ",
                        "action": "staged_buy",
                        "final_action": "avoid_chasing",
                        "final_action_text": "旧分钟级偏弱",
                    },
                    {
                        "symbol": "000002.SZ",
                        "action": "pilot_buy",
                        "final_action": "avoid_chasing",
                        "final_action_text": "旧分钟级偏弱",
                    },
                    {
                        "symbol": "000003.SZ",
                        "action": "pilot_buy",
                        "final_action": "avoid_chasing",
                        "final_action_text": "旧分钟级偏弱",
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (report_dir / "intraday_advice_latest.json").write_text(
        json.dumps(
            {
                "intraday_decision": {"action": "normal_execute"},
                "all_signals": [
                    {"symbol": "000001.SZ", "execution_action": "normal_execute"},
                    {"symbol": "000002.SZ", "execution_action": "wait_for_better_entry"},
                    {"symbol": "000003.SZ", "execution_action": "avoid_chasing"},
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    daily_pipeline._build_today_trade_brief(report_dir, pipe_dir, "20260430_084051")

    payload = json.loads((report_dir / "today_trade_brief_latest.json").read_text(encoding="utf-8"))
    rows = {row["symbol"]: row for row in payload["final_execution_plan"]}
    assert rows["000001.SZ"]["action"] == "staged_buy"
    assert rows["000001.SZ"]["previous_action"] == "avoid_chasing"
    assert rows["000001.SZ"]["effective_action"] == "normal_execute"
    assert rows["000002.SZ"]["effective_action"] == "wait_for_better_entry"
    assert rows["000003.SZ"]["effective_action"] == "avoid_chasing"


def test_run_cmd_redacts_token_in_logs_and_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(*args, **kwargs):
        return subprocess.CompletedProcess(args=args[0], returncode=1, stdout="", stderr="failed")

    monkeypatch.setattr(daily_pipeline.subprocess, "run", fake_run)
    log_path = tmp_path / "cmd.log"
    secret = "secret-token-value"

    with pytest.raises(RuntimeError) as exc:
        daily_pipeline._run_cmd(
            ["/usr/bin/python3", "script.py", "--token", secret, "--end", "2026-05-19"],
            retries=1,
            retry_sleep=0.0,
            log_path=log_path,
            timeout_seconds=1,
        )

    text = log_path.read_text(encoding="utf-8")
    assert secret not in text
    assert secret not in str(exc.value)
    assert "--token <redacted>" in text


def test_drawdown_correction_trigger_only_single_dd_fail() -> None:
    rows = [
        {"metric": "single_annual_return", "pass": True},
        {"metric": "single_max_drawdown", "pass": False},
        {"metric": "single_sharpe", "pass": True},
    ]
    assert _should_run_drawdown_correction(rows) is True

    rows2 = [
        {"metric": "single_max_drawdown", "pass": False},
        {"metric": "single_sharpe", "pass": False},
    ]
    assert _should_run_drawdown_correction(rows2) is True

    rows3 = [
        {"metric": "single_max_drawdown", "pass": False},
        {"metric": "single_sharpe", "pass": False},
        {"metric": "wf_win_rate", "pass": False},
    ]
    assert _should_run_drawdown_correction(rows3) is True

    rows4 = [
        {"metric": "single_max_drawdown", "pass": False},
        {"metric": "single_sharpe", "pass": False},
        {"metric": "wf_win_rate", "pass": False},
        {"metric": "stress_worst_dd", "pass": False},
    ]
    assert _should_run_drawdown_correction(rows4) is False


def test_choose_best_correction_prefers_pass() -> None:
    fail_eval = {
        "decision": "FAIL",
        "gate": [{"metric": "single_max_drawdown", "pass": False}],
        "single": {"max_drawdown": -0.21, "sharpe": 1.1},
    }
    pass_eval = {
        "decision": "PASS",
        "gate": [{"metric": "single_max_drawdown", "pass": True}],
        "single": {"max_drawdown": -0.19, "sharpe": 0.9},
    }
    best = _choose_best_correction([fail_eval, pass_eval])
    assert best is pass_eval


def test_build_correction_profiles_multifactor_enabled() -> None:
    best = {
        "top_n": 8,
        "rebalance_freq": "weekly",
        "enable_multifactor": True,
        "signal_weight_momentum": 0.8,
        "factor_weight_fundamental": 0.5,
        "factor_weight_event": 0.2,
        "factor_weight_alternative": 0.3,
        "factor_weight_institutional": 0.2,
        "factor_weight_chip": 0.1,
    }
    profiles = _build_correction_profiles(best)
    assert len(profiles) == 3
    assert profiles[1]["factor_weight_fundamental"] > profiles[0]["factor_weight_fundamental"]
    assert profiles[1]["factor_weight_event"] < profiles[0]["factor_weight_event"]
    assert profiles[2]["signal_weight_momentum"] < profiles[1]["signal_weight_momentum"]


def test_build_correction_profiles_multifactor_disabled() -> None:
    best = {
        "top_n": 6,
        "rebalance_freq": "weekly",
        "enable_multifactor": False,
        "signal_weight_momentum": 1.0,
        "factor_weight_fundamental": 0.0,
        "factor_weight_event": 0.0,
        "factor_weight_alternative": 0.0,
        "factor_weight_institutional": 0.0,
        "factor_weight_chip": 0.0,
    }
    profiles = _build_correction_profiles(best)
    assert profiles[1]["signal_weight_momentum"] == profiles[0]["signal_weight_momentum"]
    assert profiles[1]["factor_weight_fundamental"] == profiles[0]["factor_weight_fundamental"]


def test_gate_thresholds_return_first_relaxes_risk() -> None:
    ret = dict(_gate_thresholds("return_first"))
    bal = dict(_gate_thresholds("balanced"))
    assert ret["single_annual_return"] > bal["single_annual_return"]
    assert ret["single_max_drawdown"] < bal["single_max_drawdown"]


def test_gate_thresholds_return_first_drawdown_target() -> None:
    ret = dict(_gate_thresholds("return_first"))
    assert ret["single_max_drawdown"] == -0.32


def test_auto_tune_search_space_return_first_targets_validated_monthly_neighborhood() -> None:
    cfg = _build_auto_tune_search_space("return_first")
    assert cfg["lookbacks"] == "20,40,60"
    assert cfg["top_n_list"] == "5,7,8"
    assert cfg["max_weight_list"] == "0.10,0.11,0.12"
    assert cfg["max_industry_weight_list"] == "0.30,0.35"
    assert cfg["rebalance_freq_list"] == "monthly"
    assert cfg["signal_vol_lookback_list"] == "20"
    assert cfg["target_vol_annual"] == "0.30"


def test_auto_tune_search_space_balanced_keeps_broader_defaults() -> None:
    cfg = _build_auto_tune_search_space("balanced")
    assert cfg["lookbacks"] == "20,40"
    assert cfg["top_n_list"] == "6,8"
    assert cfg["max_weight_list"] == "0.08,0.10,0.12"
    assert cfg["rebalance_freq_list"] == "weekly,monthly"
    assert cfg["signal_vol_lookback_list"] == "20,40"
    assert cfg["top_k"] == "12"
    assert cfg["target_vol_annual"] == "0.28"


def test_build_auto_tune_universe_reuses_eval_universe_prefix() -> None:
    eval_universe = ["000001.SZ", "000002.SZ", "000003.SZ", "000004.SZ"]
    assert _build_auto_tune_universe(eval_universe, 2) == ["000001.SZ", "000002.SZ"]
    assert _build_auto_tune_universe(eval_universe, 10) == eval_universe


def test_main_reuses_eval_universe_for_auto_tune(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    class StopPipeline(RuntimeError):
        pass

    eval_universe = ["000001.SZ", "000002.SZ", "000003.SZ"]
    calls: list[tuple[str, str, int, int]] = []

    def fake_select_universe_symbols_dynamic(*, token: str, start_date: str, end_date: str, snapshot_size: int, max_symbols: int):
        calls.append((token, start_date, snapshot_size, max_symbols))
        return list(eval_universe)

    def fake_run_cmd(cmd: list[str], *, retries: int, retry_sleep: float, log_path: Path, timeout_seconds: int) -> None:
        assert "scripts/run_quant_auto_tune_tushare.py" in cmd
        symbols_file = Path(cmd[cmd.index("--symbols-file") + 1])
        actual = [x.strip() for x in symbols_file.read_text(encoding="utf-8").splitlines() if x.strip()]
        assert actual == eval_universe
        raise StopPipeline("stop after auto_tune cmd inspection")

    monkeypatch.setattr(daily_pipeline, "select_universe_symbols_dynamic", fake_select_universe_symbols_dynamic)
    monkeypatch.setattr(daily_pipeline, "_run_cmd", fake_run_cmd)
    monkeypatch.setattr(
        daily_pipeline,
        "_parse_args",
        lambda: Namespace(
            token="dummy",
            start="2021-01-01",
            end="2021-12-31",
            report_dir=str(tmp_path),
            symbols_file="",
            universe_lookback_months=12,
            auto_tune_max_symbols=110,
            force_enable_multifactor=False,
            run_auto_tune=True,
            run_daily_guard=False,
            run_intraday_ashare=False,
            intraday_frequency="15m",
            intraday_count=240,
            intraday_top_k=10,
            intraday_bootstrap_ashare=False,
            disable_auto_correct_drawdown=False,
            correction_max_profiles=2,
            wf_train_months=12,
            wf_test_months=3,
            objective="return_first",
            retries=1,
            retry_sleep=0.0,
            cmd_timeout_seconds=60,
            run_real_positions=False,
            positions_file=str(tmp_path / "positions.json"),
            benchmark_codes="399300.SZ,000905.SH",
            strict_param_consistency=False,
        ),
    )

    with pytest.raises(StopPipeline):
        daily_pipeline.main()

    assert len(calls) == 1


def test_decision_return_first_allows_partial_pass_when_core_ok() -> None:
    rows = [
        {"metric": "single_annual_return", "pass": True},
        {"metric": "single_max_drawdown", "pass": True},
        {"metric": "single_sharpe", "pass": True},
        {"metric": "wf_oos_cum_return", "pass": False},
        {"metric": "wf_win_rate", "pass": False},
        {"metric": "wf_avg_sharpe", "pass": True},
        {"metric": "stress_std_sharpe", "pass": True},
        {"metric": "stress_worst_dd", "pass": True},
        {"metric": "oos_window_count", "pass": True},
    ]
    assert _decision(rows, objective="return_first") == "PASS"
    assert _decision(rows, objective="balanced") == "FAIL"


def test_build_intraday_cmd_includes_core_args(tmp_path: Path) -> None:
    args = Namespace(
        objective="return_first",
        intraday_frequency="15m",
        intraday_count=200,
        intraday_top_k=8,
        intraday_bootstrap_ashare=True,
    )
    cmd = _build_intraday_cmd(token="dummy", args=args, report_dir=tmp_path)
    assert "scripts/run_quant_intraday_ashare.py" in cmd
    assert "--objective" in cmd and "return_first" in cmd
    assert "--frequency" in cmd and "15m" in cmd
    assert "--count" in cmd and "200" in cmd
    assert "--top-k" in cmd and "8" in cmd
    assert "--bootstrap-ashare" in cmd


def test_load_walkforward_metrics_falls_back_when_no_valid_windows(tmp_path: Path) -> None:
    wf_csv = tmp_path / "wf.csv"
    wf_log = tmp_path / "wf.log"
    wf_log.write_text("ValueError: no valid walk-forward windows", encoding="utf-8")
    wf_cum, wf_win, wf_avg_sharpe, wf_available, wf_status, oos_count = _load_walkforward_metrics(wf_csv, wf_log)
    assert wf_cum == 0.0
    assert wf_win == 0.0
    assert wf_avg_sharpe == 0.0
    assert wf_available is False
    assert wf_status == "no_valid_windows"


def test_decision_with_context_fails_when_walkforward_missing() -> None:
    rows = [
        {"metric": "single_annual_return", "pass": True},
        {"metric": "single_max_drawdown", "pass": True},
        {"metric": "single_sharpe", "pass": True},
        {"metric": "wf_oos_cum_return", "pass": False},
        {"metric": "wf_win_rate", "pass": False},
        {"metric": "wf_avg_sharpe", "pass": False},
        {"metric": "stress_std_sharpe", "pass": True},
        {"metric": "stress_worst_dd", "pass": True},
        {"metric": "oos_window_count", "pass": False},
    ]
    assert _decision_with_context(rows, objective="return_first", wf_status="insufficient_data") == "WARN"


def test_pick_newer_file_prefers_latest_mtime(tmp_path: Path) -> None:
    a = tmp_path / "a.json"
    b = tmp_path / "b.json"
    a.write_text("a", encoding="utf-8")
    time.sleep(0.02)
    b.write_text("b", encoding="utf-8")
    chosen = _pick_newer_file(a, b)
    assert chosen == b


def test_resolve_latest_auto_tune_run_returns_most_recent(tmp_path: Path) -> None:
    older = tmp_path / "auto_tune_run_20260101_000000.json"
    newer = tmp_path / "auto_tune_run_20260102_000000.json"
    older.write_text("{}", encoding="utf-8")
    time.sleep(0.02)
    newer.write_text("{}", encoding="utf-8")
    assert _resolve_latest_auto_tune_run(tmp_path) == newer


def test_universe_lookback_months_default_is_zero(monkeypatch: pytest.MonkeyPatch) -> None:
    """T1: 默认动态股票池应用 start..end 整段历史而非最近 12 个月，避免幸存者偏差。"""

    monkeypatch.setattr("sys.argv", ["run_quant_daily_pipeline_tushare.py", "--token", "dummy"])
    args = _parse_args()
    assert args.universe_lookback_months == 0


def test_resolve_universe_window_lookback_zero_uses_full_window() -> None:
    """T1: lookback_months <= 0 时返回 start..end 整段窗口。"""

    start_iso, end_iso = _resolve_universe_window(
        start="2021-01-01",
        end="2026-05-19",
        lookback_months=0,
    )
    assert start_iso == "2021-01-01"
    assert end_iso == "2026-05-19"


def test_resolve_universe_window_lookback_positive_trims_to_recent() -> None:
    """T1: lookback_months > 0 时仍按旧逻辑取最近 N 个月。"""

    start_iso, end_iso = _resolve_universe_window(
        start="2021-01-01",
        end="2026-05-19",
        lookback_months=12,
    )
    assert start_iso == "2025-06-01"
    assert end_iso == "2026-05-19"


def _build_passing_rows() -> list[dict[str, object]]:
    """构造 return_first objective 下"核心 + 5 项"全部 pass 的行。"""

    return [
        {"metric": "single_annual_return", "pass": True},
        {"metric": "single_max_drawdown", "pass": True},
        {"metric": "single_sharpe", "pass": True},
        {"metric": "wf_oos_cum_return", "pass": True},
        {"metric": "wf_win_rate", "pass": True},
        {"metric": "wf_avg_sharpe", "pass": True},
        {"metric": "stress_std_sharpe", "pass": True},
        {"metric": "stress_worst_dd", "pass": True},
        {"metric": "oos_window_count", "pass": True},
    ]


def test_decision_with_context_ops_readiness_fail_blocks_pass() -> None:
    """T3: ops_readiness 明确 FAIL 时，即便 Gate 全过也降级为 FAIL。"""

    rows = _build_passing_rows()
    ops = {
        "missing": False,
        "stale": False,
        "ops_readiness_passed": False,
        "failed_item_names": ["实盘前连续模拟盘验收（20~60 交易日）"],
        "passed_items": 17,
        "total_items": 18,
        "generated_at": "2026-05-20T00:00:00",
    }
    assert _decision_with_context(rows, objective="return_first", wf_status="ok", ops_readiness=ops) == "FAIL"


def test_decision_with_context_ops_readiness_missing_downgrades_to_warn() -> None:
    """T3: ops_readiness 文件缺失（首次运行）时 PASS 应降级为 WARN，不能默默放行。"""

    rows = _build_passing_rows()
    ops = {"missing": True}
    assert _decision_with_context(rows, objective="return_first", wf_status="ok", ops_readiness=ops) == "WARN"


def test_decision_with_context_ops_readiness_stale_downgrades_to_warn() -> None:
    """T3: ops_readiness 报告过期超过容忍窗口时降级为 WARN。"""

    rows = _build_passing_rows()
    ops = {"missing": False, "stale": True, "ops_readiness_passed": True}
    assert _decision_with_context(rows, objective="return_first", wf_status="ok", ops_readiness=ops) == "WARN"


def test_decision_with_context_ops_readiness_passed_keeps_pass() -> None:
    """T3: ops_readiness 通过且新鲜时，沿用 Gate 决策结果。"""

    rows = _build_passing_rows()
    ops = {
        "missing": False,
        "stale": False,
        "ops_readiness_passed": True,
        "failed_item_names": [],
        "passed_items": 18,
        "total_items": 18,
    }
    assert _decision_with_context(rows, objective="return_first", wf_status="ok", ops_readiness=ops) == "PASS"


def test_decision_with_context_backward_compat_without_ops_readiness() -> None:
    """T3: 不传 ops_readiness 时保持原有行为。"""

    rows = _build_passing_rows()
    assert _decision_with_context(rows, objective="return_first", wf_status="ok") == "PASS"


def test_load_ops_readiness_missing_file(tmp_path: Path) -> None:
    """T3: 文件不存在时返回 {missing: True}。"""

    result = _load_ops_readiness(tmp_path)
    assert result["missing"] is True


def test_load_ops_readiness_fresh_file(tmp_path: Path) -> None:
    """T3: 文件存在且时间新鲜时返回完整结构。"""

    from datetime import datetime as _dt
    payload = {
        "generated_at": _dt.now().isoformat(timespec="seconds"),
        "ops_readiness_passed": True,
        "passed_items": 18,
        "total_items": 18,
        "failed_item_names": [],
    }
    (tmp_path / "self_acceptance_summary.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    result = _load_ops_readiness(tmp_path)
    assert result["missing"] is False
    assert result["stale"] is False
    assert result["ops_readiness_passed"] is True


def test_load_ops_readiness_stale_file(tmp_path: Path) -> None:
    """T3: 文件存在但 generated_at 超过容忍窗口时标记 stale=True。"""

    payload = {
        "generated_at": "2020-01-01T00:00:00",
        "ops_readiness_passed": True,
        "passed_items": 18,
        "total_items": 18,
        "failed_item_names": [],
    }
    (tmp_path / "self_acceptance_summary.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    result = _load_ops_readiness(tmp_path)
    assert result["stale"] is True


# ── 符号文件解析 ──


def test_symbols_file_walkforward(tmp_path: Path) -> None:
    """walkforward 通过 --symbols-file 直接读取标的列表。"""
    from scripts.run_quant_walkforward_tushare import _resolve_symbols

    sf = tmp_path / "syms.txt"
    sf.write_text("000001.SZ\n000002.SZ\n600000.SH\n", encoding="utf-8")
    args = Namespace(symbols="", symbols_file=str(sf), dynamic_universe=False,
                     universe_date="", start="2023-01-01", end="2024-01-01",
                     universe_size=40, dynamic_max_symbols=80)
    result = _resolve_symbols("fake_token", args)
    assert result == ["000001.SZ", "000002.SZ", "600000.SH"]


def test_symbols_file_stress(tmp_path: Path) -> None:
    """stress 通过 --symbols-file 读取标的。"""
    from scripts.run_quant_stress_tushare import _resolve_symbols

    sf = tmp_path / "syms.txt"
    sf.write_text("000001.SZ,000002.SZ", encoding="utf-8")
    args = Namespace(symbols="", symbols_file=str(sf), dynamic_universe=False,
                     universe_date="", start="2023-01-01", end="2024-01-01",
                     universe_size=20, dynamic_max_symbols=40)
    result = _resolve_symbols("fake_token", args)
    assert result == ["000001.SZ", "000002.SZ"]


# ── 多因子缓存 ──


def test_multifactor_cache_roundtrip(tmp_path: Path) -> None:
    """build_multifactor_scores 的缓存回路：写入后命中，第二次不再调 API。"""
    import json as _json
    cache_dir = tmp_path / "mf_cache"
    cache_dir.mkdir()
    # 手动写入一个缓存文件
    from quant_mvp.tushare_data import _as_yyyymmdd
    import hashlib
    symbols = ["000001.SZ", "000002.SZ"]
    asof = "2024-01-02"
    key_str = ",".join(sorted(symbols)) + "|" + _as_yyyymmdd(asof) + "|True"
    digest = hashlib.sha256(key_str.encode()).hexdigest()[:16]
    expected = {
        "000001.SZ": {"fundamental": 0.1, "event": 0.2, "alternative": 0.3, "institutional": 0.0, "chip": 0.0},
        "000002.SZ": {"fundamental": -0.1, "event": 0.0, "alternative": 0.1, "institutional": 0.0, "chip": 0.0},
    }
    (cache_dir / f"mf_{digest}.json").write_text(_json.dumps(expected), encoding="utf-8")

    # 调用时应命中缓存 —— 不依赖 tushare
    from quant_mvp.tushare_data import build_multifactor_scores
    result = build_multifactor_scores(
        token="unused",
        symbols=symbols,
        bars_by_symbol={},
        asof_date=asof,
        cache_dir=str(cache_dir),
    )
    assert result == expected
