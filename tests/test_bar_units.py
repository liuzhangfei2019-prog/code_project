"""T2: Bar 单位口径与 CSV 迁移的回归测试。

确保：
1. 新 schema CSV（volume_shares / amount_yuan）按"股 / 元"语义读入。
2. 旧 schema CSV（volume / turnover）被自动识别并换算（×100 / ×1000）。
3. backtest._estimate_adv_value 在两种来源下结果一致（消除原 10^5 量级偏差）。
4. migrate_bar_units 脚本可以幂等、安全地重写旧 CSV。
"""

from __future__ import annotations

import csv
import subprocess
import sys
from datetime import date
from pathlib import Path

from quant_mvp.backtest import _estimate_adv_value
from quant_mvp.data import load_daily_bars
from quant_mvp.models import Bar


REPO_ROOT = Path(__file__).resolve().parents[1]
MIGRATION_SCRIPT = REPO_ROOT / "scripts" / "migrate_bar_units.py"


def _write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)


def test_load_daily_bars_new_schema_keeps_shares_and_yuan(tmp_path: Path) -> None:
    """新 schema CSV 应该按字面值（股 / 元）读入 Bar。"""

    path = tmp_path / "A.SZ.csv"
    _write_csv(
        path,
        ["date", "open", "high", "low", "close", "volume_shares", "amount_yuan",
         "is_st", "suspended", "limit_up", "limit_down"],
        [
            ["2024-01-02", "10.0", "10.5", "9.8", "10.2", "100000", "1020000",
             "0", "0", "0", "0"],
            ["2024-01-03", "10.2", "10.6", "10.0", "10.4", "120000", "1248000",
             "0", "0", "0", "0"],
        ],
    )

    bars = load_daily_bars(tmp_path)["A.SZ"]
    assert bars[0].volume_shares == 100_000.0  # 股
    assert bars[0].amount_yuan == 1_020_000.0  # 元
    assert bars[1].volume_shares == 120_000.0
    assert bars[1].amount_yuan == 1_248_000.0


def test_load_daily_bars_legacy_schema_converts_units(tmp_path: Path) -> None:
    """旧 schema CSV（volume 手 / turnover 千元）读入时换算到股 / 元。"""

    path = tmp_path / "B.SZ.csv"
    _write_csv(
        path,
        ["date", "open", "high", "low", "close", "volume", "turnover",
         "is_st", "suspended", "limit_up", "limit_down"],
        [
            ["2024-01-02", "10.0", "10.5", "9.8", "10.2", "1000", "1020",
             "0", "0", "0", "0"],
            ["2024-01-03", "10.2", "10.6", "10.0", "10.4", "1200", "1248",
             "0", "0", "0", "0"],
        ],
    )

    bars = load_daily_bars(tmp_path)["B.SZ"]
    assert bars[0].volume_shares == 1000 * 100  # 1000 手 → 100,000 股
    assert bars[0].amount_yuan == 1020 * 1000   # 1020 千元 → 1,020,000 元
    assert bars[1].volume_shares == 1200 * 100
    assert bars[1].amount_yuan == 1248 * 1000


def test_estimate_adv_value_uses_yuan_units() -> None:
    """T2 修复后 _estimate_adv_value 必须返回"元"口径数值，且优先用 amount_yuan。"""

    bars = [
        Bar(
            dt=date(2024, 1, i + 1),
            open=10.0,
            high=10.5,
            low=9.5,
            close=10.0,
            volume_shares=100_000.0,
            is_st=False,
            suspended=False,
            limit_up=False,
            limit_down=False,
            amount_yuan=1_000_000.0,
        )
        for i in range(5)
    ]
    # 直接读 amount_yuan：连续 5 天每天 100 万元 → 均值 100 万元。
    assert _estimate_adv_value(bars, idx=4, lookback=5) == 1_000_000.0


def test_estimate_adv_value_falls_back_to_close_times_shares() -> None:
    """缺失 amount_yuan 时回退到 close × volume_shares，单位仍是元。"""

    bars = [
        Bar(
            dt=date(2024, 1, i + 1),
            open=10.0,
            high=10.0,
            low=10.0,
            close=10.0,
            volume_shares=200_000.0,
            is_st=False,
            suspended=False,
            limit_up=False,
            limit_down=False,
            amount_yuan=0.0,
        )
        for i in range(5)
    ]
    # close=10 元/股 × volume_shares=200,000 股 = 2,000,000 元
    assert _estimate_adv_value(bars, idx=4, lookback=5) == 2_000_000.0


def test_estimate_adv_value_legacy_vs_new_schema_match(tmp_path: Path) -> None:
    """同一只股票的旧/新 CSV 经各自 reader 加载后，ADV 估算结果应一致。

    这是 T2 核心目标：消除"千元 vs 元"造成的 10^3 量级偏差。
    """

    new_dir = tmp_path / "new"
    legacy_dir = tmp_path / "legacy"
    new_dir.mkdir()
    legacy_dir.mkdir()

    # 同一份业务数据，分别按新/旧 schema 落盘。
    _write_csv(
        new_dir / "X.SZ.csv",
        ["date", "open", "high", "low", "close", "volume_shares", "amount_yuan",
         "is_st", "suspended", "limit_up", "limit_down"],
        [
            ["2024-01-02", "10.0", "10.5", "9.8", "10.2", "100000", "1020000",
             "0", "0", "0", "0"],
            ["2024-01-03", "10.2", "10.6", "10.0", "10.4", "120000", "1248000",
             "0", "0", "0", "0"],
        ],
    )
    _write_csv(
        legacy_dir / "X.SZ.csv",
        ["date", "open", "high", "low", "close", "volume", "turnover",
         "is_st", "suspended", "limit_up", "limit_down"],
        [
            # 1000 手 = 100000 股；1020 千元 = 1020000 元
            ["2024-01-02", "10.0", "10.5", "9.8", "10.2", "1000", "1020",
             "0", "0", "0", "0"],
            ["2024-01-03", "10.2", "10.6", "10.0", "10.4", "1200", "1248",
             "0", "0", "0", "0"],
        ],
    )

    bars_new = load_daily_bars(new_dir)["X.SZ"]
    bars_legacy = load_daily_bars(legacy_dir)["X.SZ"]
    adv_new = _estimate_adv_value(bars_new, idx=1, lookback=2)
    adv_legacy = _estimate_adv_value(bars_legacy, idx=1, lookback=2)
    assert adv_new == adv_legacy
    # 业务上 adv = (1,020,000 + 1,248,000) / 2 = 1,134,000 元
    assert adv_new == 1_134_000.0


def test_migrate_bar_units_rewrites_legacy_csv(tmp_path: Path) -> None:
    """migrate_bar_units 脚本应把旧 schema CSV 改写为新 schema，并保持业务等价。"""

    data_dir = tmp_path / "tushare_daily"
    data_dir.mkdir()
    _write_csv(
        data_dir / "Y.SZ.csv",
        ["date", "open", "high", "low", "close", "volume", "turnover",
         "is_st", "suspended", "limit_up", "limit_down"],
        [
            ["2024-01-02", "10.0", "10.5", "9.8", "10.2", "1000", "1020",
             "0", "0", "0", "0"],
        ],
    )

    result = subprocess.run(
        [sys.executable, str(MIGRATION_SCRIPT), "--data-dir", str(data_dir)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "migrated=1" in result.stdout

    rewritten = (data_dir / "Y.SZ.csv").read_text(encoding="utf-8")
    assert "volume_shares" in rewritten and "amount_yuan" in rewritten
    assert "volume,turnover" not in rewritten.replace(" ", "")

    bars = load_daily_bars(data_dir)["Y.SZ"]
    assert bars[0].volume_shares == 100_000.0
    assert bars[0].amount_yuan == 1_020_000.0


def test_migrate_bar_units_idempotent(tmp_path: Path) -> None:
    """对已经是新 schema 的 CSV 再次执行迁移，不应破坏数据。"""

    data_dir = tmp_path / "tushare_daily"
    data_dir.mkdir()
    _write_csv(
        data_dir / "Z.SZ.csv",
        ["date", "open", "high", "low", "close", "volume_shares", "amount_yuan",
         "is_st", "suspended", "limit_up", "limit_down"],
        [
            ["2024-01-02", "10.0", "10.5", "9.8", "10.2", "100000", "1020000",
             "0", "0", "0", "0"],
        ],
    )

    before = (data_dir / "Z.SZ.csv").read_text(encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(MIGRATION_SCRIPT), "--data-dir", str(data_dir)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "skip_already_new=1" in result.stdout
    after = (data_dir / "Z.SZ.csv").read_text(encoding="utf-8")
    assert before == after


def test_migrate_bar_units_dry_run_does_not_write(tmp_path: Path) -> None:
    """--dry-run 模式只打印不改写。"""

    data_dir = tmp_path / "tushare_daily"
    data_dir.mkdir()
    csv_path = data_dir / "W.SZ.csv"
    _write_csv(
        csv_path,
        ["date", "open", "high", "low", "close", "volume", "turnover",
         "is_st", "suspended", "limit_up", "limit_down"],
        [
            ["2024-01-02", "10.0", "10.5", "9.8", "10.2", "1000", "1020",
             "0", "0", "0", "0"],
        ],
    )
    before = csv_path.read_text(encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(MIGRATION_SCRIPT), "--data-dir", str(data_dir), "--dry-run"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "would_migrate=1" in result.stdout
    assert csv_path.read_text(encoding="utf-8") == before
