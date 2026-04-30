"""适当性模块测试。"""

from quant_mvp.suitability import (
    PROFILE_TEMPLATES,
    InvestorProfile,
    check_suitability,
    classify_risk_level,
    format_suitability_report,
)


class TestClassifyRiskLevel:
    def test_stop_is_very_high(self):
        assert classify_risk_level(max_drawdown=-0.05, sharpe=2.0, risk_state="STOP") == "very_high"

    def test_severe_drawdown(self):
        assert classify_risk_level(max_drawdown=-0.25, sharpe=1.5, risk_state="NORMAL") == "very_high"

    def test_negative_sharpe(self):
        assert classify_risk_level(max_drawdown=-0.05, sharpe=-0.5, risk_state="NORMAL") == "very_high"

    def test_medium(self):
        assert classify_risk_level(max_drawdown=-0.10, sharpe=0.8, risk_state="NORMAL") == "medium"

    def test_low(self):
        assert classify_risk_level(max_drawdown=-0.05, sharpe=1.5, risk_state="NORMAL") == "low"

    def test_high(self):
        assert classify_risk_level(max_drawdown=-0.15, sharpe=0.8, risk_state="NORMAL") == "high"


class TestCheckSuitability:
    def test_conservative_rejects_high_drawdown(self):
        profile = PROFILE_TEMPLATES["conservative"]
        result = check_suitability(
            profile,
            strategy_max_drawdown=-0.20,
            strategy_sharpe=1.0,
            risk_state="NORMAL",
        )
        assert not result.is_suitable
        assert any("回撤" in w for w in result.warnings)

    def test_moderate_accepts_moderate_risk(self):
        profile = PROFILE_TEMPLATES["moderate"]
        result = check_suitability(
            profile,
            strategy_max_drawdown=-0.10,
            strategy_sharpe=1.2,
            risk_state="NORMAL",
        )
        assert result.is_suitable

    def test_aggressive_accepts_high_risk(self):
        profile = PROFILE_TEMPLATES["aggressive"]
        result = check_suitability(
            profile,
            strategy_max_drawdown=-0.22,
            strategy_sharpe=0.3,
            risk_state="NORMAL",
        )
        assert result.is_suitable  # aggressive 接受 very_high

    def test_capacity_warning(self):
        profile = InvestorProfile(capital_scale=5_000_000.0, risk_tolerance="aggressive")
        result = check_suitability(
            profile,
            strategy_max_drawdown=-0.05,
            strategy_sharpe=1.5,
            capacity_estimate=2_000_000.0,
            risk_state="NORMAL",
        )
        assert any("容量" in w or "冲击" in w for w in result.warnings)

    def test_frequency_mismatch(self):
        profile = InvestorProfile(preferred_frequency="monthly", risk_tolerance="moderate")
        result = check_suitability(
            profile,
            strategy_max_drawdown=-0.05,
            strategy_sharpe=1.5,
            rebalance_frequency="weekly",
            risk_state="NORMAL",
        )
        assert any("频率" in w for w in result.warnings)

    def test_stop_adds_warning(self):
        profile = PROFILE_TEMPLATES["aggressive"]
        result = check_suitability(
            profile,
            strategy_max_drawdown=-0.05,
            strategy_sharpe=1.5,
            risk_state="STOP",
        )
        assert any("STOP" in w for w in result.warnings)

    def test_inexperienced_rejects_high_risk(self):
        profile = InvestorProfile(experience_years=1, risk_tolerance="moderate")
        result = check_suitability(
            profile,
            strategy_max_drawdown=-0.18,
            strategy_sharpe=0.3,
            risk_state="NORMAL",
        )
        assert not result.is_suitable
        assert any("经验" in w for w in result.warnings)

    def test_disclaimer_always_present(self):
        profile = PROFILE_TEMPLATES["moderate"]
        result = check_suitability(profile, risk_state="NORMAL")
        assert result.disclaimer
        assert "不构成" in result.disclaimer


class TestFormatReport:
    def test_basic_format(self):
        profile = PROFILE_TEMPLATES["moderate"]
        result = check_suitability(
            profile,
            strategy_max_drawdown=-0.10,
            strategy_sharpe=1.0,
            risk_state="NORMAL",
        )
        md = format_suitability_report(profile, result)
        assert "适当性" in md
        assert "moderate" in md
        assert "免责声明" in md
