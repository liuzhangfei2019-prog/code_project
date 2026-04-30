from scripts.run_quant_real_positions_tushare import _build_position_action


def test_build_position_action_marks_near_stop() -> None:
    row = _build_position_action(
        symbol="000001.SZ",
        shares=1000,
        cost_price=10.0,
        current_price=10.5,
        risk_state="NORMAL",
        holding_row={"stop_loss": 10.4, "take_profit_1": 10.7, "take_profit_2": 11.2},
        final_row=None,
        intraday_row={"signal": "hold", "score": 0.1},
    )
    assert row["risk_alert"] == "接近止损"
    assert row["action"] == "hold_manage"
    assert float(row["distance_to_stop_pct"]) > -0.01


def test_build_position_action_stop_loss_exit() -> None:
    row = _build_position_action(
        symbol="300750.SZ",
        shares=100,
        cost_price=400.0,
        current_price=365.0,
        risk_state="NORMAL",
        holding_row={"stop_loss": 366.0, "take_profit_1": 420.0, "take_profit_2": 440.0},
        final_row=None,
        intraday_row={"signal": "avoid", "score": -0.5},
    )
    assert row["risk_alert"] == "已触发止损"
    assert row["action"] == "stop_loss_exit"
    assert row["distance_to_take_profit_1_pct"] > 0
