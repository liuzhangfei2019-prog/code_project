from scripts.build_copilot_analysis_context import _collect_context_warnings, _validate_context


def _base_payloads():
    pipeline = {
        "eval_universe": {
            "window_end": "2026-04-28",
        },
    }
    guard = {
        "summary": {
            "period_end": "2026-04-28",
            "risk_state": "NORMAL",
        },
    }
    advice = {
        "asof": "2026-04-28",
        "risk_state": "NORMAL",
    }
    intraday = {
        "generated_at": "2026-04-29T14:45:11",
        "risk_state": "NORMAL",
        "top_signals": [{"symbol": "601318.SH"}],
    }
    real_positions = {
        "asof": "2026-04-29",
        "tracked_positions": [],
    }
    today_brief = {
        "summary": {
            "generated_at": "2026-04-29T02:40:47",
            "risk_state": "NORMAL",
        },
    }
    return pipeline, guard, advice, intraday, real_positions, today_brief


def test_validate_context_allows_t_minus_one_daily_with_t_intraday_positions() -> None:
    errors = _validate_context(*_base_payloads())

    assert errors == []


def test_validate_context_rejects_stock_advice_later_than_pipeline() -> None:
    pipeline, guard, advice, intraday, real_positions, today_brief = _base_payloads()
    advice["asof"] = "2026-04-29"

    errors = _validate_context(pipeline, guard, advice, intraday, real_positions, today_brief)

    assert any("stock_advice_latest.json asof is later than pipeline window_end" in item for item in errors)


def test_collect_context_warnings_marks_stale_advice_and_positions() -> None:
    pipeline, _guard, advice, intraday, real_positions, today_brief = _base_payloads()
    pipeline["eval_universe"]["window_end"] = "2026-04-30"
    advice["asof"] = "2026-04-28"
    real_positions["asof"] = "2026-04-28"
    intraday["generated_at"] = "2026-05-01T09:30:00"
    today_brief["summary"]["generated_at"] = "2026-05-01T15:00:00"

    warnings = _collect_context_warnings(pipeline, advice, intraday, real_positions, today_brief)

    assert any("stock_advice_latest.json is stale versus pipeline window_end" in item for item in warnings)
    assert any("real_positions_track_latest.json is stale versus pipeline window_end" in item for item in warnings)
    assert any("intraday_advice_latest.json is newer than daily pipeline window_end" in item for item in warnings)
    assert any("today_trade_brief_latest.json is newer than daily pipeline window_end" in item for item in warnings)
