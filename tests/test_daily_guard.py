"""每日守护脚本核心逻辑测试。"""

import json
import sys
from pathlib import Path

from scripts.run_quant_daily_guard_tushare import (
    _build_execution_plan,
    _build_config_from_params,
    _extract_runtime_signals,
    _load_latest_params,
    _parse_args,
    _recommendation_level,
    _resolve_guard_backtest_start,
    _resolve_frozen_params,
    _target_exposure_by_state,
    _risk_state,
)


def test_risk_state_sharpe_breach_warn() -> None:
    state = _risk_state(
        recent_sharpe=-0.1,
        recent_drawdown=-0.02,
        warn_sharpe=0.2,
        stop_sharpe=0.0,
        warn_drawdown=-0.06,
        stop_drawdown=-0.10,
    )
    assert state == "WARN"


def test_resolve_guard_backtest_start_uses_rolling_window() -> None:
    start = _resolve_guard_backtest_start(
        requested_start="2021-01-01",
        requested_end="2026-05-20",
        lookback_days=40,
        risk_window_days=20,
        risk_medium_window_days=60,
        guard_history_days=420,
    )
    assert start == "2025-03-26"


def test_resolve_guard_backtest_start_preserves_short_requested_window() -> None:
    start = _resolve_guard_backtest_start(
        requested_start="2026-01-01",
        requested_end="2026-05-20",
        lookback_days=40,
        risk_window_days=20,
        risk_medium_window_days=60,
        guard_history_days=420,
    )
    assert start == "2026-01-01"


def test_daily_guard_uses_logger_for_cli_output() -> None:
    source = Path("scripts/run_quant_daily_guard_tushare.py").read_text(encoding="utf-8")
    assert "print(" not in source


def test_daily_guard_parse_args_uses_settings_defaults(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["run_quant_daily_guard_tushare.py"])
    monkeypatch.setenv("QUANT_UNIVERSE_MIN_AMOUNT_YUAN", "250000000")
    monkeypatch.setenv("QUANT_WARN_SHARPE", "0.35")

    args = _parse_args()

    assert args.min_amount == 250000000
    assert args.warn_sharpe == 0.35


def test_risk_state_drawdown_breach_stop() -> None:
    state = _risk_state(
        recent_sharpe=0.3,
        recent_drawdown=-0.12,
        warn_sharpe=0.2,
        stop_sharpe=0.0,
        warn_drawdown=-0.06,
        stop_drawdown=-0.10,
    )
    assert state == "STOP"


def _normal_base_kwargs() -> dict:
    """金融指标全部健康时的基础入参，用于聚焦验证运行期通道。"""

    return {
        "recent_sharpe": 1.2,
        "medium_sharpe": 1.1,
        "recent_drawdown": -0.02,
        "warn_sharpe": 0.2,
        "stop_sharpe": 0.0,
        "warn_drawdown": -0.06,
        "stop_drawdown": -0.10,
    }


def test_risk_state_runtime_status_degraded_forces_warn() -> None:
    """T4: runtime overall_status=degraded 时强制 WARN，禁止 NORMAL+80% 仓位与 runtime warning 共存。"""

    state = _risk_state(**_normal_base_kwargs(), runtime_status="degraded")
    assert state == "WARN"


def test_risk_state_factor_health_degraded_forces_warn() -> None:
    """T4: factor_health=degraded 时强制 WARN。"""

    state = _risk_state(**_normal_base_kwargs(), factor_health="degraded")
    assert state == "WARN"


def test_risk_state_position_underutilized_forces_warn() -> None:
    """T4: 仓位严重利用不足时强制 WARN。"""

    state = _risk_state(**_normal_base_kwargs(), position_underutilized=True)
    assert state == "WARN"


def test_risk_state_runtime_ok_keeps_normal() -> None:
    """T4: runtime 全部健康时不应人为降档。"""

    state = _risk_state(
        **_normal_base_kwargs(),
        runtime_status="ok",
        factor_health="ok",
        position_underutilized=False,
    )
    assert state == "NORMAL"


def test_risk_state_stop_priority_over_runtime() -> None:
    """T4: 即便 runtime 同时异常，硬回撤导致的 STOP 优先级仍最高。"""

    state = _risk_state(
        recent_sharpe=0.3,
        recent_drawdown=-0.12,
        warn_sharpe=0.2,
        stop_sharpe=0.0,
        warn_drawdown=-0.06,
        stop_drawdown=-0.10,
        runtime_status="degraded",
        factor_health="degraded",
        position_underutilized=True,
    )
    assert state == "STOP"


def test_extract_runtime_signals_from_dict() -> None:
    """T4: 兼容 dict 形态的 runtime_verification 落盘结果。"""

    payload = {
        "overall_status": "warning",
        "factor_health": "degraded",
        "position_utilization": {"is_underutilized": True, "utilization_ratio": 0.38},
    }
    signals = _extract_runtime_signals(payload)
    assert signals == {
        "runtime_status": "warning",
        "factor_health": "degraded",
        "position_underutilized": True,
    }


def test_extract_runtime_signals_handles_none() -> None:
    """T4: runtime_verification 执行失败时返回空 dict，不应破坏 _risk_state 调用。"""

    assert _extract_runtime_signals(None) == {}


def test_recommendation_mapping() -> None:
    assert _recommendation_level("STOP", annual_return=0.2, sharpe=1.5) == "暂停交易"
    assert _recommendation_level("WARN", annual_return=0.2, sharpe=1.5) == "轻仓观察"
    assert _recommendation_level("NORMAL", annual_return=0.12, sharpe=1.1) == "中高置信"
    assert _recommendation_level("NORMAL", annual_return=0.05, sharpe=0.6) == "中性置信"


def test_freeze_file_keeps_params_before_expiry(tmp_path: Path) -> None:
    freeze_file = tmp_path / "freeze.json"

    p1 = {
        "lookback": 20,
        "top_n": 8,
        "max_weight": 0.1,
        "max_industry_weight": 0.4,
        "industry_dev_cap": 0.1,
        "rebalance_freq": "weekly",
    }
    p2 = {
        "lookback": 40,
        "top_n": 6,
        "max_weight": 0.08,
        "max_industry_weight": 0.35,
        "industry_dev_cap": 0.05,
        "rebalance_freq": "monthly",
    }

    # 首次写入，冻结参数应等于 p1。
    effective_1, state_1 = _resolve_frozen_params(
        latest_params=p1,
        freeze_file=freeze_file,
        freeze_days=30,
        force_refresh=False,
    )
    assert effective_1 == p1

    # 冻结期内再次调用，生效参数应保持 p1，而不是最新 p2。
    effective_2, state_2 = _resolve_frozen_params(
        latest_params=p2,
        freeze_file=freeze_file,
        freeze_days=30,
        force_refresh=False,
    )
    assert effective_2 == p1
    assert state_2["latest_params_snapshot"] == p2


def test_load_latest_params_merges_engine_config(tmp_path: Path) -> None:
    p = tmp_path / "params.json"
    payload = {
        "best_params": {
            "lookback": 20,
            "top_n": 8,
            "max_weight": 0.12,
            "max_industry_weight": 0.35,
            "industry_dev_cap": 0.1,
            "rebalance_freq": "weekly",
            "signal_mode": "mom_vol",
            "signal_vol_lookback_days": 40,
            "signal_vol_penalty": 1.0,
        },
        "engine_config": {
            "target_vol_annual": 0.18,
            "drawdown_soft_threshold": -0.06,
            "drawdown_hard_threshold": -0.12,
            "enable_trend_filter": True,
            "trend_ma_days": 100,
        },
    }
    p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    merged = _load_latest_params(p)
    cfg = _build_config_from_params(merged)

    assert cfg.target_vol_annual == 0.18
    assert cfg.drawdown_soft_threshold == -0.06
    assert cfg.drawdown_hard_threshold == -0.12
    assert cfg.enable_trend_filter is True
    assert cfg.trend_ma_days == 100


def test_target_exposure_mapping() -> None:
    assert _target_exposure_by_state("STOP") == 0.0
    assert _target_exposure_by_state("WARN") == 0.3
    assert _target_exposure_by_state("NORMAL") == 0.8


def test_execution_plan_for_stop_state() -> None:
    plan = _build_execution_plan(
        risk_state="STOP",
        recommendation="暂停交易",
        freeze_until="2026-04-20",
        annual_return=0.1,
        sharpe=0.8,
        recent_sharpe=-0.2,
        recent_drawdown=-0.03,
    )
    assert plan["allow_new_positions"] is False
    assert plan["hard_stop"] is True
    assert abs(float(plan["target_exposure"]) - 0.0) < 1e-12


def test_suitability_imports_and_integration() -> None:
    """验证适当性检查函数已在 daily_guard 脚本中正确导入并可用。"""
    from scripts.run_quant_daily_guard_tushare import (  # noqa: F811
        check_suitability,
        PROFILE_TEMPLATES,
    )
    profile = PROFILE_TEMPLATES["moderate"]
    result = check_suitability(
        profile,
        strategy_max_drawdown=-0.10,
        strategy_sharpe=1.2,
        risk_state="NORMAL",
    )
    assert result.is_suitable is True
    assert result.risk_level in ("low", "medium", "high", "very_high")
