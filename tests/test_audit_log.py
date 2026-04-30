"""审计日志模块测试。"""

from quant_mvp.audit_log import (
    AuditEntry,
    append_audit_log,
    build_audit_entry,
    load_audit_log,
    query_audit_by_symbol,
)


class TestBuildAuditEntry:
    def test_basic(self):
        entry = build_audit_entry(
            advice_type="stock_advice",
            symbols=["000001.SZ", "000002.SZ"],
            data_asof="2026-03-27",
            risk_state="NORMAL",
        )
        assert entry.advice_type == "stock_advice"
        assert entry.risk_state == "NORMAL"
        assert len(entry.symbols) == 2
        assert entry.entry_id  # 非空
        assert entry.timestamp  # 非空

    def test_with_params_hash(self):
        entry = build_audit_entry(
            advice_type="daily_guard",
            params={"lookback_days": 20, "top_n": 8},
            params_source="auto_tune_best_params_latest.json",
        )
        assert entry.params_hash  # 16 char hex
        assert len(entry.params_hash) == 16
        assert entry.params_source == "auto_tune_best_params_latest.json"

    def test_universe_hash(self):
        entry = build_audit_entry(
            advice_type="stock_advice",
            universe_symbols=["000001.SZ", "000002.SZ", "000003.SZ"],
        )
        assert entry.universe_size == 3
        assert entry.universe_hash
        assert len(entry.universe_hash) == 16

    def test_deterministic_hash(self):
        params = {"a": 1, "b": 2}
        e1 = build_audit_entry(advice_type="test", params=params)
        e2 = build_audit_entry(advice_type="test", params=params)
        assert e1.params_hash == e2.params_hash

    def test_to_dict(self):
        entry = build_audit_entry(advice_type="test", risk_state="STOP")
        d = entry.to_dict()
        assert d["advice_type"] == "test"
        assert d["risk_state"] == "STOP"


class TestAppendAndLoad:
    def test_append_and_load(self, tmp_path):
        e1 = build_audit_entry(advice_type="a", symbols=["000001.SZ"], risk_state="NORMAL")
        e2 = build_audit_entry(advice_type="b", symbols=["000002.SZ"], risk_state="STOP")

        append_audit_log(e1, tmp_path)
        append_audit_log(e2, tmp_path)

        entries = load_audit_log(tmp_path, limit=10)
        assert len(entries) == 2
        # 最新在前
        assert entries[0].advice_type == "b"
        assert entries[1].advice_type == "a"

    def test_filter_by_type(self, tmp_path):
        e1 = build_audit_entry(advice_type="stock_advice")
        e2 = build_audit_entry(advice_type="daily_guard")
        append_audit_log(e1, tmp_path)
        append_audit_log(e2, tmp_path)

        entries = load_audit_log(tmp_path, advice_type="stock_advice")
        assert len(entries) == 1
        assert entries[0].advice_type == "stock_advice"

    def test_truncation(self, tmp_path):
        for i in range(5):
            entry = build_audit_entry(advice_type=f"type_{i}")
            append_audit_log(entry, tmp_path, max_entries=3)

        entries = load_audit_log(tmp_path, limit=100)
        assert len(entries) == 3

    def test_query_by_symbol(self, tmp_path):
        e1 = build_audit_entry(advice_type="a", symbols=["000001.SZ", "000002.SZ"])
        e2 = build_audit_entry(advice_type="b", symbols=["000003.SZ"])
        append_audit_log(e1, tmp_path)
        append_audit_log(e2, tmp_path)

        matched = query_audit_by_symbol(tmp_path, "000001.SZ")
        assert len(matched) == 1
        assert "000001.SZ" in matched[0].symbols

    def test_empty_log(self, tmp_path):
        entries = load_audit_log(tmp_path)
        assert entries == []
