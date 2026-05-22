"""自用直投验收清单测试。"""

from __future__ import annotations

import json
from pathlib import Path

import scripts.run_self_acceptance_check as self_acceptance


def _write_json(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _item(payload: dict[str, object], name: str) -> dict[str, object]:
    items = payload.get("items", [])
    assert isinstance(items, list)
    for row in items:
        if isinstance(row, dict) and row.get("name") == name:
            return row
    raise AssertionError(f"missing item: {name}")


def test_core_gate_readiness_uses_gate_rows_not_pipeline_decision(
    tmp_path: Path,
    monkeypatch,
) -> None:
    """顶层 decision 被运营门禁阻断时，核心回测门控应按有效 gate 行判断。"""

    monkeypatch.chdir(tmp_path)
    report_dir = tmp_path / "reports" / "quant_mvp"
    gate = [
        {"metric": "single_annual_return", "value": 0.16, "threshold": 0.10, "pass": True},
        {"metric": "single_max_drawdown", "value": -0.20, "threshold": -0.32, "pass": True},
        {"metric": "single_sharpe", "value": 1.17, "threshold": 0.35, "pass": True},
        {"metric": "wf_oos_cum_return", "value": 0.43, "threshold": 0.15, "pass": True},
        {"metric": "wf_win_rate", "value": 0.58, "threshold": 0.45, "pass": True},
        {"metric": "wf_avg_sharpe", "value": 0.70, "threshold": 0.20, "pass": True},
        {"metric": "stress_std_sharpe", "value": 0.03, "threshold": 0.40, "pass": True},
        {"metric": "stress_worst_dd", "value": -0.21, "threshold": -0.40, "pass": True},
        {"metric": "oos_window_count", "value": 17, "threshold": 4, "pass": True},
    ]
    _write_json(
        report_dir / "daily_pipeline_latest" / "pipeline_summary.json",
        {
            "decision": "FAIL",
            "final_eval_tag": "initial",
            "initial_eval": {"tag": "initial", "gate": gate, "top_n_used": 8},
            "param_consistency": {"is_consistent": True},
        },
    )
    _write_json(
        report_dir / "daily_guard_internal_latest.json",
        {"risk_state": "WARN", "allow_new_positions": True},
    )
    _write_json(
        report_dir / "daily_guard_latest.json",
        {"details": {"effective_params": {"top_n": 8}}},
    )
    _write_json(
        report_dir / "stock_advice_latest.json",
        {"params": {"top_n": 8}, "allow_new_positions": True},
    )
    _write_json(
        report_dir / "runtime_verification_latest.json",
        {
            "overall_status": "warning",
            "strategy_drift": {"verdict": "ok"},
            "position_utilization": {"is_underutilized": False},
            "factor_health": "degraded",
            "ic_tracking": [{"factor_name": "低波动", "is_effective": True}],
        },
    )
    _write_json(report_dir / "param_freeze_state.json", {"frozen_params": {"top_n": 8}, "freeze_until": "2026-06-20"})
    _write_json(
        report_dir / "account_risk_state.json",
        {
            "config": {
                "daily_loss_limit_pct": 0.03,
                "max_drawdown_limit_pct": 0.10,
                "max_consecutive_loss_days": 3,
            },
            "state": {"hard_stop": False},
        },
    )
    _write_json(
        report_dir / "paper_trade_acceptance_latest.json",
        {"summary": {"passed": True, "consecutive_days": 36}},
    )
    _write_json(report_dir / "daily_recap_latest.json", {"asof": "2026-05-20"})
    (report_dir / "daily_recap.csv").write_text("date\n2026-05-20\n", encoding="utf-8")
    (report_dir / "test_latest.log").write_text("47 passed in 1.0s\n", encoding="utf-8")
    (report_dir / "audit_log.jsonl").write_text("{}\n", encoding="utf-8")
    _write_json(report_dir / "daily_guard_external_latest.json", {})

    for rel in (
        "quant_mvp/broker.py",
        "quant_mvp/execution.py",
        "quant_mvp/reconciliation.py",
        "quant_mvp/advice_policy.py",
        "quant_mvp/validation.py",
        "quant_mvp/safe_io.py",
        "scripts/run_quant_paper_trade.py",
    ):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("# fixture\n", encoding="utf-8")

    self_acceptance.main()

    payload = json.loads((report_dir / "self_acceptance_check_latest.json").read_text(encoding="utf-8"))
    core_item = _item(payload, "核心门控指标整体通过（收益、回撤、夏普、压力）")
    assert core_item["status"] == "已完成"
    assert "gate_passed=True" in str(core_item["evidence"])
    assert payload["summary"]["ops_readiness_passed"] is True
