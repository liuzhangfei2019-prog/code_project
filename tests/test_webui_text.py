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


def test_ai_analysis_tab_is_registered() -> None:
    source = webui.main.__code__.co_names
    assert webui.TAB_AI == "AI分析"
    assert "_render_ai_panel" in source
