"""每日守护脚本核心逻辑测试。"""

import json
from pathlib import Path

from scripts.run_quant_daily_guard_tushare import (
    _build_execution_plan,
    _build_config_from_params,
    _load_latest_params,
    _recommendation_level,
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
