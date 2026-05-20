import scripts.run_quant_webui as webui


def test_zh_keeps_normal_chinese_text() -> None:
    text = "\u0041\u80a1\u91cf\u5316\u63a7\u5236\u53f0"
    assert webui.zh(text) == text


def test_zh_decodes_escape_sequences_when_needed() -> None:
    escaped = r"\u6700\u65b0\u5feb\u7167"
    assert webui.zh(escaped) == "\u6700\u65b0\u5feb\u7167"


def test_cockpit_css_is_emitted_on_every_rerun(monkeypatch) -> None:
    class FakeStreamlit:
        def __init__(self) -> None:
            self.calls = []
            self.session_state = {"_cockpit_css_injected_v13": True}

        def markdown(self, body: str, unsafe_allow_html: bool = False) -> None:
            self.calls.append((body, unsafe_allow_html))

    fake_st = FakeStreamlit()
    monkeypatch.setattr(webui, "st", fake_st)

    webui._ensure_cockpit_css()
    webui._ensure_cockpit_css()

    assert len(fake_st.calls) == 2
    assert all(call[1] for call in fake_st.calls)


def test_candidate_layers_refresh_stale_avoid_with_latest_intraday() -> None:
    snapshot = {
        "today_trade_brief": {
            "final_execution_plan": [
                {"symbol": "000001.SZ", "action": "avoid_chasing", "effective_action": "avoid_chasing"},
                {"symbol": "000002.SZ", "action": "avoid_chasing", "effective_action": "avoid_chasing"},
                {"symbol": "000003.SZ", "action": "avoid_chasing", "effective_action": "avoid_chasing"},
            ]
        },
        "stock_advice": {
            "final_execution_plan": [
                {"symbol": "000001.SZ", "action": "staged_buy", "final_action": "avoid_chasing"},
                {"symbol": "000002.SZ", "action": "pilot_buy", "final_action": "avoid_chasing"},
                {"symbol": "000003.SZ", "action": "pilot_buy", "final_action": "avoid_chasing"},
            ]
        },
        "intraday": {
            "intraday_decision": {"action": "normal_execute"},
            "all_signals": [
                {"symbol": "000001.SZ", "signal": "buy", "execution_action": "normal_execute"},
                {"symbol": "000002.SZ", "signal": "hold", "execution_action": "wait_for_better_entry"},
                {"symbol": "000003.SZ", "signal": "avoid", "execution_action": "avoid_chasing"},
            ],
        },
    }

    layers = webui._classify_candidate_layers(snapshot)

    assert [row["symbol"] for row in layers["actionable"]] == ["000001.SZ"]
    assert [row["symbol"] for row in layers["monitor"]] == ["000002.SZ"]
    assert [row["symbol"] for row in layers["avoid"]] == ["000003.SZ"]
    assert layers["actionable"][0]["rank"] == 1


def test_candidate_layer_rows_include_rank_and_trade_points() -> None:
    rows = [
        {
            "rank": 1,
            "symbol": "000001.SZ",
            "action": "staged_buy",
            "effective_action": "normal_execute",
            "action_text": "分钟级确认",
            "signal": "buy",
            "score": 0.5,
            "entry_zone": {"low": 10.1, "high": 10.8, "style": "回踩买入"},
            "stop_loss": 9.5,
            "take_profit_1": 12.0,
            "take_profit_2": 13.0,
        }
    ]

    display = webui._candidate_layer_rows_zh(rows)

    assert display[0]["排名"] == 1
    assert display[0]["执行状态"] == "normal_execute"
    assert display[0]["门控原因"] == "分钟级确认"
    assert display[0]["分钟得分"] == 0.5
    assert display[0]["买入点位"] == "10.1～10.8 (回踩买入)"
    assert display[0]["止损"] == 9.5
    assert display[0]["卖出点位"] == "12.0 / 13.0"


def test_candidate_home_rows_are_compact() -> None:
    rows = [
        {
            "rank": 1,
            "symbol": "000001.SZ",
            "effective_action": "normal_execute",
            "score": 0.456,
            "entry_zone": {"low": 10.1, "high": 10.8},
            "stop_loss": 9.5,
            "take_profit_1": 12.0,
            "take_profit_2": 13.0,
            "action_text": "long text should not appear on home table",
            "signal": "buy",
        }
    ]

    compact = webui._candidate_home_rows_zh(rows)

    assert list(compact[0]) == ["排名", "标的", "状态/分", "点位"]
    assert compact[0]["状态/分"] == "normal_execute / 0.46"
    assert "买 10.1～10.8" in compact[0]["点位"]
    assert "long text" not in str(compact[0])


def test_navigate_to_page_syncs_radio_state(monkeypatch) -> None:
    class FakeStreamlit:
        def __init__(self) -> None:
            self.session_state = {}
            self.rerun_called = False

        def rerun(self) -> None:
            self.rerun_called = True

    fake_st = FakeStreamlit()
    monkeypatch.setattr(webui, "st", fake_st)

    webui._navigate_to_page("ai")

    assert fake_st.session_state["ui_pending_page"] == "ai"
    assert fake_st.rerun_called is True


def test_ai_analysis_tab_is_registered() -> None:
    source = webui.main.__code__.co_names
    assert webui.TAB_TODAY == "今日操盘"
    assert webui.TAB_POSITIONS == "持仓跟踪"
    assert webui.TAB_REBALANCE == "调仓计划"
    assert webui.TAB_AI == "AI分析"
    assert webui.TAB_OPS == "运维"
    assert "_render_ai_panel" in source
    assert "_render_rebalance_plan_page" in source


def test_rebalance_plan_generates_lot_rounded_buy_and_sell() -> None:
    snapshot = {
        "stock_advice": {
            "risk_state": "NORMAL",
            "allow_new_positions": True,
            "target_exposure": 0.8,
            "portfolio_holdings": [
                {"symbol": "000001.SZ", "weight": 0.5, "last_close": 10.0},
                {"symbol": "000002.SZ", "weight": 0.5, "last_close": 20.0},
            ],
        },
        "today_trade_brief": {
            "summary": {
                "risk_state": "NORMAL",
                "allow_new_positions": True,
                "target_exposure": 0.8,
                "intraday_action": "normal_execute",
            },
            "final_execution_plan": [
                {"symbol": "000001.SZ", "action": "normal_execute", "effective_action": "normal_execute"},
                {"symbol": "000002.SZ", "action": "normal_execute", "effective_action": "normal_execute"},
            ],
        },
        "real_positions": {
            "total_market_value": 5000.0,
            "tracked_positions": [
                {"symbol": "000003.SZ", "shares": 100, "current_price": 30.0, "market_value": 3000.0}
            ],
        },
    }

    plan = webui._build_rebalance_plan(
        current_rows=[{"symbol": "000003.SZ", "shares": 100, "cost_price": 25.0}],
        snapshot=snapshot,
        account_total=100000.0,
        available_cash=100000.0,
        min_trade_value=1000.0,
    )
    rows = {row["标的"]: row for row in plan["rows"]}

    assert rows["000001.SZ"]["建议动作"] == "买入"
    assert rows["000001.SZ"]["差额股数"] == 4000
    assert rows["000002.SZ"]["建议动作"] == "买入"
    assert rows["000002.SZ"]["差额股数"] == 2000
    assert rows["000003.SZ"]["建议动作"] == "清仓"
    assert rows["000003.SZ"]["差额股数"] == -100


def test_rebalance_plan_blocks_new_buys_when_risk_disallows() -> None:
    snapshot = {
        "stock_advice": {
            "risk_state": "WARN",
            "allow_new_positions": False,
            "target_exposure": 0.8,
            "portfolio_holdings": [{"symbol": "000001.SZ", "weight": 1.0, "last_close": 10.0}],
        },
        "today_trade_brief": {
            "summary": {
                "risk_state": "WARN",
                "allow_new_positions": False,
                "target_exposure": 0.8,
                "intraday_action": "risk_reduce_only",
            }
        },
        "real_positions": {"total_market_value": 0.0, "tracked_positions": []},
    }

    plan = webui._build_rebalance_plan(
        current_rows=[],
        snapshot=snapshot,
        account_total=100000.0,
        available_cash=100000.0,
    )

    assert plan["summary"]["block_new_positions"] is True
    assert plan["rows"][0]["建议动作"] == "观察"
    assert plan["rows"][0]["差额股数"] == 0


def test_rebalance_plan_observes_non_executable_candidate() -> None:
    snapshot = {
        "stock_advice": {
            "risk_state": "NORMAL",
            "allow_new_positions": True,
            "target_exposure": 0.8,
            "portfolio_holdings": [{"symbol": "000001.SZ", "weight": 1.0, "last_close": 10.0}],
            "final_execution_plan": [
                {"symbol": "000001.SZ", "action": "staged_buy", "final_action": "avoid_chasing"}
            ],
        },
        "today_trade_brief": {
            "summary": {
                "risk_state": "NORMAL",
                "allow_new_positions": True,
                "target_exposure": 0.8,
                "intraday_action": "normal_execute",
            },
            "final_execution_plan": [
                {"symbol": "000001.SZ", "action": "avoid_chasing", "effective_action": "avoid_chasing"}
            ],
        },
        "intraday": {
            "intraday_decision": {"action": "normal_execute"},
            "all_signals": [
                {"symbol": "000001.SZ", "signal": "avoid", "execution_action": "avoid_chasing"}
            ],
        },
        "real_positions": {"total_market_value": 0.0, "tracked_positions": []},
    }

    plan = webui._build_rebalance_plan(
        current_rows=[],
        snapshot=snapshot,
        account_total=100000.0,
        available_cash=100000.0,
    )

    assert plan["rows"][0]["建议动作"] == "观察"
    assert plan["rows"][0]["差额股数"] == 0
    assert "尚未允许" in plan["rows"][0]["风险提示"]
