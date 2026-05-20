from pathlib import Path

from quant_mvp.webui_data import (
    build_focus_compare_table,
    build_trend_insights,
    HistoryEntry,
    build_compare_table,
    build_latest_snapshot,
    create_task_record,
    delete_run_template,
    get_latest_snapshot_refresh_time,
    list_history_entries,
    list_pipeline_batches,
    list_task_records,
    load_chart_bundle,
    load_json_safe,
    load_text_safe,
    load_pipeline_history,
    load_run_templates,
    load_positions,
    load_signal_overrides,
    load_trade_records,
    prune_history,
    save_positions,
    save_signal_overrides,
    save_trade_records,
    upsert_run_template,
)


def test_load_json_safe_returns_empty_on_missing(tmp_path: Path) -> None:
    assert load_json_safe(tmp_path / "missing.json") == {}


def test_load_text_safe_fallback_for_non_utf8(tmp_path: Path) -> None:
    target = tmp_path / "legacy.log"
    target.write_bytes("中文日志".encode("gbk"))
    text = load_text_safe(target)
    assert "中文" in text


def test_save_positions_roundtrip(tmp_path: Path) -> None:
    target = tmp_path / "real_positions.json"
    rows = [{"symbol": "000001.SZ", "shares": 100, "cost_price": 10.5}]
    save_positions(target, rows)
    loaded = load_positions(target)
    assert loaded["positions"][0]["symbol"] == "000001.SZ"
    assert not target.exists()


def test_signal_overrides_roundtrip(tmp_path: Path) -> None:
    target = tmp_path / "manual_signal_overrides.json"
    rows = [{"symbol": "000001.SZ", "enabled": True, "override_action": "人工改为分批买入"}]
    save_signal_overrides(target, rows)
    loaded = load_signal_overrides(target)
    assert loaded[0]["symbol"] == "000001.SZ"
    assert loaded[0]["enabled"] is True


def test_trade_records_roundtrip(tmp_path: Path) -> None:
    target = tmp_path / "trade_records.json"
    rows = [{"trade_date": "2026-04-08", "symbol": "000001.SZ", "side": "BUY", "shares": 100, "price": 10.5, "fee": 1.2}]
    save_trade_records(target, rows)
    loaded = load_trade_records(target)
    assert loaded[0]["symbol"] == "000001.SZ"
    assert loaded[0]["side"] == "BUY"


def test_build_latest_snapshot_reads_known_files(tmp_path: Path) -> None:
    report_dir = tmp_path / "reports"
    report_dir.mkdir(parents=True)
    (report_dir / "stock_advice_latest.json").write_text('{"risk_state": "NORMAL"}', encoding="utf-8")
    daily_dir = report_dir / "daily_pipeline_latest"
    daily_dir.mkdir()
    (daily_dir / "pipeline_summary.json").write_text('{"decision": "PASS"}', encoding="utf-8")
    snapshot = build_latest_snapshot(report_dir)
    assert snapshot["stock_advice"]["risk_state"] == "NORMAL"
    assert snapshot["pipeline"]["decision"] == "PASS"


def test_get_latest_snapshot_refresh_time_returns_latest_file_time(tmp_path: Path) -> None:
    report_dir = tmp_path / "reports"
    report_dir.mkdir(parents=True)
    daily_dir = report_dir / "daily_pipeline_latest"
    daily_dir.mkdir()
    pipeline_path = daily_dir / "pipeline_summary.json"
    stock_path = report_dir / "stock_advice_latest.json"
    pipeline_path.write_text('{"decision": "PASS"}', encoding="utf-8")
    stock_path.write_text('{"risk_state": "NORMAL"}', encoding="utf-8")
    pipeline_ts = 1_700_000_000
    stock_ts = 1_700_000_100
    pipeline_path.touch()
    stock_path.touch()
    import os
    os.utime(pipeline_path, (pipeline_ts, pipeline_ts))
    os.utime(stock_path, (stock_ts, stock_ts))

    assert get_latest_snapshot_refresh_time(report_dir) == "2023-11-15 06:15:00"


def test_list_history_entries_and_prune(tmp_path: Path) -> None:
    report_dir = tmp_path / "reports"
    report_dir.mkdir(parents=True)
    old_path = report_dir / "stock_advice_20260101_000000.json"
    new_path = report_dir / "stock_advice_20260102_000000.json"
    old_path.write_text("{}", encoding="utf-8")
    new_path.write_text("{}", encoding="utf-8")
    entries = list_history_entries(report_dir, limit=10)
    assert entries
    assert all(isinstance(entry, HistoryEntry) for entry in entries)
    deleted = prune_history(report_dir, "stock_advice", keep=1)
    assert len(deleted) == 1
    assert new_path.exists()


def test_build_compare_table_reads_nested_metrics(tmp_path: Path) -> None:
    left = tmp_path / "left.json"
    right = tmp_path / "right.json"
    left.write_text('{"decision": "PASS", "summary": {"stage": "stage_a"}}', encoding="utf-8")
    right.write_text('{"decision": "FAIL", "summary": {"stage": "stage_b"}}', encoding="utf-8")
    rows = build_compare_table(left, right)
    metric_map = {row["metric"]: row for row in rows}
    assert metric_map["decision"]["left"] == "PASS"
    assert metric_map["decision"]["right"] == "FAIL"
    assert metric_map["summary.stage"]["left"] == "stage_a"


def test_load_chart_bundle_reads_csv_files(tmp_path: Path) -> None:
    report_dir = tmp_path / "reports"
    report_dir.mkdir(parents=True)
    (report_dir / "maturity_review_history.csv").write_text(
        "run_id,generated_at,overall_score\n1,2026-03-25T10:00:00,31\n", encoding="utf-8"
    )
    (report_dir / "auto_tune_eval_history.csv").write_text(
        "run_id,generated_at,best_final_score\n1,2026-03-25T10:00:00,0.5\n", encoding="utf-8"
    )
    (report_dir / "factor_ab_history.csv").write_text(
        "run_id,generated_at,delta_annual_return\n1,2026-03-25T10:00:00,0.1\n", encoding="utf-8"
    )
    bundle = load_chart_bundle(report_dir)
    assert bundle["maturity"][0]["overall_score"] == "31"
    assert bundle["auto_tune"][0]["best_final_score"] == "0.5"
    assert bundle["factor_ab"][0]["delta_annual_return"] == "0.1"


def test_load_pipeline_history_reads_summary_json(tmp_path: Path) -> None:
    report_dir = tmp_path / "reports"
    pipe_dir = report_dir / "daily_pipeline_20260325_100000"
    pipe_dir.mkdir(parents=True)
    (pipe_dir / "pipeline_summary.json").write_text(
        (
            '{"run_id":"20260325_100000","decision":"FAIL",'
            '"initial_eval":{"single":{"annual_return":0.12,"max_drawdown":-0.08,"sharpe":1.1}}}'
        ),
        encoding="utf-8",
    )
    rows = load_pipeline_history(report_dir)
    assert len(rows) == 1
    assert rows[0]["run_id"] == "20260325_100000"
    assert rows[0]["decision"] == "FAIL"


def test_run_templates_roundtrip(tmp_path: Path) -> None:
    target = tmp_path / "webui_run_templates.json"
    upsert_run_template(
        target,
        {
            "name": "default",
            "token": "abc",
            "start": "2026-01-01",
            "end": "2026-03-25",
            "objective": "return_first",
        },
    )
    rows = load_run_templates(target)
    assert len(rows) == 1
    assert rows[0]["name"] == "default"
    deleted = delete_run_template(target, "default")
    assert deleted is True
    assert load_run_templates(target) == []


def test_create_and_list_task_records(tmp_path: Path) -> None:
    task = create_task_record(
        tmp_path / "tasks",
        title="daily pipeline",
        category="pipeline",
        command=["python", "demo.py"],
        workdir=tmp_path,
    )
    rows = list_task_records(tmp_path / "tasks")
    assert len(rows) == 1
    assert rows[0].task_id == task["task_id"]
    assert rows[0].status == "pending"


def test_list_pipeline_batches_reads_related_outputs(tmp_path: Path) -> None:
    report_dir = tmp_path / "reports"
    batch_dir = report_dir / "daily_pipeline_20260325_100000"
    batch_dir.mkdir(parents=True)
    (batch_dir / "pipeline_summary.json").write_text(
        '{"run_id":"20260325_100000","decision":"PASS"}',
        encoding="utf-8",
    )
    (report_dir / "stock_advice_20260325_100000.json").write_text("{}", encoding="utf-8")
    rows = list_pipeline_batches(report_dir)
    assert len(rows) == 1
    assert rows[0]["run_id"] == "20260325_100000"
    assert rows[0]["decision"] == "PASS"
    assert rows[0]["stock_advice_path"].endswith("stock_advice_20260325_100000.json")


def test_build_focus_compare_table_has_business_rows(tmp_path: Path) -> None:
    left = tmp_path / "left.json"
    right = tmp_path / "right.json"
    left.write_text(
        (
            '{"decision":"FAIL","risk_state":"STOP","allow_new_positions":false,'
            '"initial_eval":{"single":{"annual_return":0.1,"sharpe":0.7,"max_drawdown":-0.2}}}'
        ),
        encoding="utf-8",
    )
    right.write_text(
        (
            '{"decision":"PASS","risk_state":"NORMAL","allow_new_positions":true,'
            '"initial_eval":{"single":{"annual_return":0.2,"sharpe":1.0,"max_drawdown":-0.15}}}'
        ),
        encoding="utf-8",
    )
    rows = build_focus_compare_table(left, right)
    metric_map = {row["指标"]: row for row in rows}
    assert metric_map["主流程决策"]["判读"] == "右侧更优"
    assert metric_map["年化收益"]["判读"] == "右侧更优"


def test_build_trend_insights_returns_readable_lines() -> None:
    bundle = {
        "maturity": [{"overall_score": "20"}, {"overall_score": "24"}],
        "auto_tune": [{"best_final_score": "0.1"}, {"best_final_score": "0.2"}],
        "factor_ab": [{"delta_annual_return": "0.03"}, {"delta_annual_return": "-0.01"}],
    }
    pipeline_rows = [
        {"annual_return": 0.1, "sharpe": 0.8, "max_drawdown": -0.2},
        {"annual_return": 0.2, "sharpe": 1.0, "max_drawdown": -0.15},
    ]
    rows = build_trend_insights(bundle, pipeline_rows)
    assert rows
    assert any("年化收益" in row for row in rows)
    assert any("成熟度" in row for row in rows)
