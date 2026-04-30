"""建议输出分层策略模块测试。"""

import json

from quant_mvp.advice_policy import (
    ApprovalRecord,
    build_external_report,
    build_internal_report,
    require_approval,
    sanitize_text,
    save_layered_reports,
    scan_forbidden_phrases,
)


class TestForbiddenPhrases:
    def test_detects_forbidden(self):
        found = scan_forbidden_phrases("这个策略保证收益，稳赚不赔")
        assert "保证收益" in found
        assert "稳赚不赔" in found

    def test_clean_text(self):
        found = scan_forbidden_phrases("本策略仅供参考")
        assert found == []

    def test_case_insensitive(self):
        found = scan_forbidden_phrases("This is a Risk-Free investment")
        assert "risk-free" in found

    def test_sanitize_replaces(self):
        result = sanitize_text("这个策略保证收益的概率")
        assert not result.passed
        assert "保证收益" in result.violations
        assert "【已删除】" in result.sanitized_text
        assert "保证收益" not in result.sanitized_text

    def test_sanitize_clean(self):
        result = sanitize_text("量化模型研究参考")
        assert result.passed
        assert result.violations == []


class TestReportLayers:
    def _sample_payload(self):
        return {
            "risk_state": "NORMAL",
            "recommendation": "中性置信",
            "allow_new_positions": True,
            "params": {"lookback_days": 20, "top_n": 8},
            "engine_config": {"initial_cash": 1000000},
            "strategy_metrics": {
                "total_return": 0.15,
                "annual_return": 0.12,
                "sharpe": 1.2,
                "max_drawdown": -0.08,
            },
            "daily_action_list": [
                {"symbol": "000001.SZ", "action": "buy", "scope": "watchlist", "note": "建仓"},
            ],
        }

    def test_internal_preserves_all(self):
        payload = self._sample_payload()
        result = build_internal_report(payload)
        assert result["output_level"] == "internal"
        assert "params" in result
        assert "engine_config" in result
        assert result["params"]["lookback_days"] == 20

    def test_external_strips_params(self):
        payload = self._sample_payload()
        result = build_external_report(payload, risk_level="medium")
        assert result["output_level"] == "external"
        assert "params" not in result
        assert "engine_config" not in result
        assert result["risk_level"] == "medium"
        assert result["disclaimer"]

    def test_external_has_action_summary(self):
        payload = self._sample_payload()
        result = build_external_report(payload)
        assert "action_summary" in result
        assert result["action_summary"][0]["symbol"] == "000001.SZ"

    def test_external_performance_summary(self):
        payload = self._sample_payload()
        result = build_external_report(payload)
        assert result["performance_summary"]["direction"] == "positive"

    def test_external_pending_approval(self):
        payload = self._sample_payload()
        result = build_external_report(payload)
        assert result["approval"]["status"] == "pending"

    def test_external_with_approval(self):
        payload = self._sample_payload()
        approval = ApprovalRecord(
            approved_by="审批人",
            approved_at="2026-03-27T10:00:00",
            status="approved",
        )
        result = build_external_report(payload, approval=approval)
        assert result["approval"]["status"] == "approved"
        assert result["approval"]["approved_by"] == "审批人"


class TestRequireApproval:
    def test_approve(self):
        report = {"output_level": "external", "approval": {"status": "pending"}}
        updated = require_approval(report, approved_by="管理员", notes="已审核")
        assert updated["approval"]["status"] == "approved"
        assert updated["approval"]["approved_by"] == "管理员"


class TestSaveLayered:
    def test_save_both(self, tmp_path):
        payload = {
            "risk_state": "NORMAL",
            "params": {"a": 1},
        }
        internal_path, external_path = save_layered_reports(
            payload, tmp_path, risk_level="low", prefix="test"
        )
        assert internal_path.exists()
        assert external_path.exists()

        internal_data = json.loads(internal_path.read_text(encoding="utf-8"))
        external_data = json.loads(external_path.read_text(encoding="utf-8"))

        assert internal_data["output_level"] == "internal"
        assert external_data["output_level"] == "external"
        assert "params" in internal_data
        assert "params" not in external_data
