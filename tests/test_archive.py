from pathlib import Path

from quant_mvp import sqlite_store
from quant_mvp.archive import save_formatted_run


def test_save_formatted_run_creates_md_and_json(tmp_path: Path) -> None:
    paths = save_formatted_run(
        report_dir=tmp_path,
        run_prefix="unit",
        title="单测归档",
        summary={"a": 1, "b": 2.0},
        interpretation=["解释1", "解释2"],
        details={"x": "y"},
        attachments={"file": "abc.csv"},
        run_id="20260320_120000",
    )

    assert paths["md"].exists()
    assert paths["json"].exists()
    text = paths["md"].read_text(encoding="utf-8")
    assert "单测归档" in text
    assert "解释1" in text
    assert not (tmp_path / "run_registry.csv").exists()
    with sqlite_store.state_connection(tmp_path) as conn:
        registry_rows = sqlite_store.load_run_registry(conn)
    assert registry_rows[0]["run_id"] == "20260320_120000"
