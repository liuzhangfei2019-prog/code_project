"""连续模拟盘验收汇总（20~60交易日）。"""

from __future__ import annotations

import argparse
import json
import re
from datetime import datetime
from pathlib import Path


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="连续模拟盘验收汇总")
    p.add_argument("--report-dir", default="reports/quant_mvp")
    p.add_argument("--min-days", type=int, default=20, help="最低连续交易日要求")
    p.add_argument("--target-days", type=int, default=60, help="目标连续交易日")
    p.add_argument("--max-reject-ratio", type=float, default=0.20, help="拒单率上限")
    p.add_argument("--min-clean-ratio", type=float, default=0.80, help="对账清洁率下限")
    return p.parse_args()


def _load_json(path: Path) -> dict[str, object]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _date_from_name(path: Path, prefix: str) -> str:
    stem = path.stem
    token = stem.replace(prefix, "", 1)
    return token


def _is_trade_date_token(token: str) -> bool:
    """仅接受 YYYY-MM-DD 日期后缀，避免 latest/acceptance 等文件误入统计。"""

    return re.fullmatch(r"\d{4}-\d{2}-\d{2}", token) is not None


def main() -> None:
    args = _parse_args()
    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)

    exec_files = sorted(report_dir.glob("paper_trade_*.json"))
    recon_files = sorted(report_dir.glob("reconciliation_*.json"))

    exec_by_day: dict[str, dict[str, object]] = {}
    for f in exec_files:
        if f.name == "paper_trade_latest.json":
            continue
        day = _date_from_name(f, "paper_trade_")
        if not _is_trade_date_token(day):
            continue
        exec_by_day[day] = _load_json(f)

    recon_by_day: dict[str, dict[str, object]] = {}
    for f in recon_files:
        if f.name == "reconciliation_latest.json":
            continue
        day = _date_from_name(f, "reconciliation_")
        if not _is_trade_date_token(day):
            continue
        recon_by_day[day] = _load_json(f)

    days = sorted(set(exec_by_day.keys()) | set(recon_by_day.keys()))
    rows: list[dict[str, object]] = []
    for day in days:
        ex = exec_by_day.get(day, {})
        rc = recon_by_day.get(day, {})
        e = ex.get("execution", {}) if isinstance(ex.get("execution"), dict) else {}
        submitted = int(e.get("submitted", 0) or 0)
        rejected = int(e.get("rejected", 0) or 0)
        reject_ratio = (rejected / submitted) if submitted > 0 else 0.0
        is_clean = bool(rc.get("is_clean", False))
        rows.append(
            {
                "date": day,
                "submitted": submitted,
                "filled": int(e.get("filled", 0) or 0),
                "partial": int(e.get("partial", 0) or 0),
                "rejected": rejected,
                "reject_ratio": reject_ratio,
                "recon_clean": is_clean,
                "has_execution": bool(ex),
                "has_reconciliation": bool(rc),
            }
        )

    consecutive_days = len(rows)
    has_chain = all(bool(r["has_execution"]) and bool(r["has_reconciliation"]) for r in rows) if rows else False
    avg_reject_ratio = (
        sum(float(r["reject_ratio"]) for r in rows) / len(rows)
        if rows
        else 0.0
    )
    clean_ratio = (
        sum(1 for r in rows if bool(r["recon_clean"])) / len(rows)
        if rows
        else 0.0
    )

    pass_days = consecutive_days >= int(args.min_days)
    pass_reject = avg_reject_ratio <= float(args.max_reject_ratio)
    pass_clean = clean_ratio >= float(args.min_clean_ratio)
    passed = pass_days and has_chain and pass_reject and pass_clean

    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "window": {
            "min_days": int(args.min_days),
            "target_days": int(args.target_days),
            "max_reject_ratio": float(args.max_reject_ratio),
            "min_clean_ratio": float(args.min_clean_ratio),
        },
        "summary": {
            "passed": passed,
            "consecutive_days": consecutive_days,
            "has_execution_reconciliation_chain": has_chain,
            "avg_reject_ratio": avg_reject_ratio,
            "reconciliation_clean_ratio": clean_ratio,
        },
        "checks": {
            "days": pass_days,
            "chain": has_chain,
            "reject_ratio": pass_reject,
            "reconciliation_clean_ratio": pass_clean,
        },
        "daily_rows": rows,
    }

    out_json = report_dir / "paper_trade_acceptance_latest.json"
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [
        "# 连续模拟盘验收报告",
        "",
        f"- 结论: {'PASS' if passed else 'FAIL'}",
        f"- 连续交易日: {consecutive_days}",
        f"- 执行+对账链路完整: {has_chain}",
        f"- 平均拒单率: {avg_reject_ratio:.2%}",
        f"- 对账清洁率: {clean_ratio:.2%}",
        "",
        "## 检查项",
        f"- days(>={args.min_days}): {pass_days}",
        f"- chain: {has_chain}",
        f"- reject_ratio(<={args.max_reject_ratio:.0%}): {pass_reject}",
        f"- clean_ratio(>={args.min_clean_ratio:.0%}): {pass_clean}",
        "",
    ]
    if rows:
        lines += [
            "## 每日明细",
            "",
            "| date | submitted | filled | partial | rejected | reject_ratio | recon_clean |",
            "|---|---:|---:|---:|---:|---:|---|",
        ]
        for r in rows:
            lines.append(
                f"| {r['date']} | {r['submitted']} | {r['filled']} | {r['partial']} | {r['rejected']} | "
                f"{float(r['reject_ratio']):.2%} | {r['recon_clean']} |"
            )

    out_md = report_dir / "paper_trade_acceptance_latest.md"
    out_md.write_text("\n".join(lines), encoding="utf-8")

    print(out_json)
    print(out_md)


if __name__ == "__main__":
    main()
