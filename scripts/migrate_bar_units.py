"""T2: 一次性迁移本地日线 CSV 缓存到新单位口径。

旧 schema（已废弃）：
    volume   单位：手（1 手 = 100 股，来自 Tushare `vol` 直读）
    turnover 单位：千元（来自 Tushare `amount` 直读）

新 schema（quant_mvp.models.Bar 与 quant_mvp.tushare_data._CSV_HEADERS）：
    volume_shares 单位：股       = volume   × 100
    amount_yuan   单位：元       = turnover × 1000

本脚本就地（in-place）重写 `--data-dir` 下所有 CSV：
    - 检测旧列名 `volume` / `turnover`，存在即视为旧 schema。
    - 计算新列并改写表头，其它列保持不变。
    - 原文件先备份为 `<name>.csv.legacy_units.bak`，确认无误后再删除。
    - 已是新 schema 的文件直接跳过，幂等可重复运行。

用法:
    python3 scripts/migrate_bar_units.py --data-dir data/quant_mvp/tushare_daily
    python3 scripts/migrate_bar_units.py --data-dir <dir> --dry-run     # 只打印将变更的文件
    python3 scripts/migrate_bar_units.py --data-dir <dir> --keep-backup # 保留 .bak 文件
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


LEGACY_VOLUME_COL = "volume"
LEGACY_AMOUNT_COL = "turnover"
NEW_VOLUME_COL = "volume_shares"
NEW_AMOUNT_COL = "amount_yuan"

VOLUME_SCALE = 100.0   # 手 -> 股
AMOUNT_SCALE = 1000.0  # 千元 -> 元


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="T2 Bar 单位口径迁移工具")
    parser.add_argument(
        "--data-dir",
        default="data/quant_mvp/tushare_daily",
        help="日线 CSV 缓存目录（按 ts_code.csv 组织）",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只打印将被改写的文件清单，不实际写盘",
    )
    parser.add_argument(
        "--keep-backup",
        action="store_true",
        help="保留旧 CSV 的 .legacy_units.bak 备份；默认完成后删除",
    )
    return parser.parse_args()


def _migrate_one(path: Path, *, dry_run: bool, keep_backup: bool) -> str:
    """处理单个 CSV 文件，返回处理状态字符串。"""

    with path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)

    if not fieldnames:
        return "skip_empty"

    has_new_vol = NEW_VOLUME_COL in fieldnames
    has_new_amt = NEW_AMOUNT_COL in fieldnames
    has_legacy_vol = LEGACY_VOLUME_COL in fieldnames
    has_legacy_amt = LEGACY_AMOUNT_COL in fieldnames

    if has_new_vol and has_new_amt and not has_legacy_vol and not has_legacy_amt:
        return "skip_already_new"

    # 构造新表头：用 new 列替换 legacy 列；如果新列已存在则保持。
    new_fieldnames: list[str] = []
    for name in fieldnames:
        if name == LEGACY_VOLUME_COL:
            new_fieldnames.append(NEW_VOLUME_COL)
        elif name == LEGACY_AMOUNT_COL:
            new_fieldnames.append(NEW_AMOUNT_COL)
        else:
            new_fieldnames.append(name)
    # 兜底：保证新列必出现。
    if NEW_VOLUME_COL not in new_fieldnames:
        new_fieldnames.append(NEW_VOLUME_COL)
    if NEW_AMOUNT_COL not in new_fieldnames:
        new_fieldnames.append(NEW_AMOUNT_COL)

    new_rows: list[dict[str, str]] = []
    for row in rows:
        new_row: dict[str, str] = {}
        for name in fieldnames:
            new_name = NEW_VOLUME_COL if name == LEGACY_VOLUME_COL else (
                NEW_AMOUNT_COL if name == LEGACY_AMOUNT_COL else name
            )
            value = row.get(name, "") or ""
            if new_name == NEW_VOLUME_COL:
                try:
                    value = f"{float(value or 0.0) * VOLUME_SCALE:.4f}"
                except ValueError:
                    value = ""
            elif new_name == NEW_AMOUNT_COL:
                try:
                    value = f"{float(value or 0.0) * AMOUNT_SCALE:.4f}"
                except ValueError:
                    value = ""
            new_row[new_name] = value
        if NEW_VOLUME_COL not in new_row:
            new_row[NEW_VOLUME_COL] = "0"
        if NEW_AMOUNT_COL not in new_row:
            new_row[NEW_AMOUNT_COL] = "0"
        new_rows.append(new_row)

    if dry_run:
        return "would_migrate"

    backup = path.with_suffix(path.suffix + ".legacy_units.bak")
    path.replace(backup)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=new_fieldnames)
        writer.writeheader()
        writer.writerows(new_rows)
    if not keep_backup:
        backup.unlink(missing_ok=True)
    return "migrated"


def main() -> None:
    args = _parse_args()
    data_dir = Path(args.data_dir)
    if not data_dir.exists():
        raise SystemExit(f"[FATAL] data dir not found: {data_dir}")

    csv_files = sorted(data_dir.glob("*.csv"))
    print(f"扫描目录 {data_dir}，发现 {len(csv_files)} 个 CSV。")

    stats = {"migrated": 0, "would_migrate": 0, "skip_already_new": 0, "skip_empty": 0}
    for path in csv_files:
        status = _migrate_one(path, dry_run=args.dry_run, keep_backup=args.keep_backup)
        stats[status] = stats.get(status, 0) + 1
        if status in {"migrated", "would_migrate"}:
            print(f"  [{status}] {path.name}")
    print(
        "汇总: "
        + ", ".join(f"{k}={v}" for k, v in stats.items())
        + (f"  (dry-run={args.dry_run})" if args.dry_run else "")
    )


if __name__ == "__main__":
    main()
