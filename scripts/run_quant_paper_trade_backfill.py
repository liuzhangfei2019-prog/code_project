"""按历史交易日回放 stock_advice + paper_trade，补齐连续模拟盘验收样本。"""

from __future__ import annotations

import argparse
import os
import subprocess
from datetime import datetime
from pathlib import Path


def _parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="历史回放纸上交易（支持断点续跑）")
    p.add_argument("--start", default="2021-01-01")
    p.add_argument("--end", default="2026-03-31")
    p.add_argument("--days", type=int, default=20, help="回放最近 N 个交易日")
    p.add_argument("--report-dir", default="reports/quant_mvp")
    p.add_argument("--data-dir", default="data/quant_mvp/tushare_daily")
    p.add_argument("--token", default="")
    p.add_argument("--params-file", default="")
    p.add_argument("--symbols-file", default="")
    p.add_argument("--state-file", default="reports/quant_mvp/paper_trade_state_backfill.json")
    p.add_argument("--account-risk-state-file", default="reports/quant_mvp/account_risk_state_backfill.json")
    p.add_argument("--skip-existing", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args()


def _resolve_latest_pipeline_assets(report_dir: Path) -> tuple[Path, Path]:
    dirs = sorted(
        [p for p in report_dir.glob("daily_pipeline_*") if p.is_dir()],
        key=lambda x: x.name,
        reverse=True,
    )
    for d in dirs:
        pf = d / "pipeline_params_effective.json"
        sf = d / "eval_universe.txt"
        if pf.exists() and sf.exists():
            return pf, sf
    raise FileNotFoundError("未找到 daily_pipeline_*/pipeline_params_effective.json + eval_universe.txt")


def _load_symbols(symbols_file: Path) -> list[str]:
    rows = [x.strip() for x in symbols_file.read_text(encoding="utf-8").splitlines()]
    symbols = [x for x in rows if x and not x.startswith("#")]
    if not symbols:
        raise ValueError(f"symbols file is empty: {symbols_file}")
    return symbols


def _load_trade_dates(data_dir: Path, ref_symbol: str, start: str, end: str) -> list[str]:
    csv_path = data_dir / f"{ref_symbol}.csv"
    if not csv_path.exists():
        raise FileNotFoundError(f"参考标的数据文件不存在: {csv_path}")
    out: list[str] = []
    for line in csv_path.read_text(encoding="utf-8").splitlines():
        if not line:
            continue
        dt = line.split(",", 1)[0].strip()
        if len(dt) != 10:
            continue
        if start <= dt <= end:
            out.append(dt)
    if not out:
        raise ValueError(f"未在 {csv_path} 中找到区间 {start}~{end} 的交易日")
    return sorted(set(out))


def _run(cmd: list[str], env: dict[str, str], dry_run: bool = False) -> None:
    print("$", " ".join(cmd))
    if dry_run:
        return
    subprocess.run(cmd, check=True, env=env)


def main() -> None:
    args = _parse_args()
    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    data_dir = Path(args.data_dir)

    token = args.token.strip() or os.environ.get("TUSHARE_TOKEN", "").strip()
    if not token:
        raise ValueError("missing token. pass --token or set env TUSHARE_TOKEN")

    params_file = Path(args.params_file) if args.params_file else None
    symbols_file = Path(args.symbols_file) if args.symbols_file else None
    if params_file is None or symbols_file is None:
        auto_params, auto_symbols = _resolve_latest_pipeline_assets(report_dir)
        params_file = params_file or auto_params
        symbols_file = symbols_file or auto_symbols
    if not params_file.exists():
        raise FileNotFoundError(f"params file not found: {params_file}")
    if not symbols_file.exists():
        raise FileNotFoundError(f"symbols file not found: {symbols_file}")

    symbols = _load_symbols(symbols_file)
    ref_symbol = symbols[0]
    trade_dates = _load_trade_dates(data_dir, ref_symbol, args.start, args.end)
    replay_dates = trade_dates[-max(int(args.days), 1):]
    if not replay_dates:
        raise ValueError("no replay dates")

    env = dict(os.environ)
    env["TUSHARE_TOKEN"] = token
    started = datetime.now().isoformat(timespec="seconds")
    print(f"[backfill] started_at={started}")
    print(f"[backfill] params_file={params_file}")
    print(f"[backfill] symbols_file={symbols_file} symbols={len(symbols)}")
    print(f"[backfill] replay_dates={replay_dates[0]}..{replay_dates[-1]} count={len(replay_dates)}")

    syms = ",".join(symbols)
    state_file = str(Path(args.state_file))
    account_risk_state_file = str(Path(args.account_risk_state_file))
    completed = 0
    skipped = 0
    for d in replay_dates:
        pt = report_dir / f"paper_trade_{d}.json"
        rc = report_dir / f"reconciliation_{d}.json"
        if args.skip_existing and pt.exists() and rc.exists():
            skipped += 1
            print(f"[skip] {d} 已存在 paper_trade + reconciliation")
            continue

        print(f"[run] {d}")
        guard_cmd = [
            "python3",
            "scripts/run_quant_daily_guard_tushare.py",
            "--token",
            token,
            "--start",
            args.start,
            "--end",
            d,
            "--params-file",
            str(params_file),
            "--force-refresh-freeze",
            "--skip-existing",
            "--symbols-file",
            str(symbols_file),
        ]
        _run(guard_cmd, env=env, dry_run=args.dry_run)

        advice_cmd = [
            "python3",
            "scripts/run_quant_stock_advice_tushare.py",
            "--token",
            token,
            "--start",
            args.start,
            "--end",
            d,
            "--params-file",
            str(params_file),
            "--daily-plan-file",
            str(report_dir / "daily_execution_plan_latest.json"),
            "--report-dir",
            str(report_dir),
            "--objective",
            "return_first",
            "--symbols",
            syms,
            "--universe-date",
            d,
            "--skip-existing",
        ]
        _run(advice_cmd, env=env, dry_run=args.dry_run)

        paper_cmd = [
            "python3",
            "scripts/run_quant_paper_trade.py",
            "--advice-file",
            str(report_dir / "stock_advice_latest.json"),
            "--guard-file",
            str(report_dir / "daily_execution_plan_latest.json"),
            "--report-dir",
            str(report_dir),
            "--state-file",
            state_file,
            "--account-risk-state-file",
            account_risk_state_file,
            "--trade-date",
            d,
        ]
        _run(paper_cmd, env=env, dry_run=args.dry_run)
        completed += 1

    if not args.dry_run:
        _run(
            [
                "python3",
                "scripts/run_quant_paper_trade_acceptance.py",
                "--report-dir",
                str(report_dir),
                "--min-days",
                "20",
                "--target-days",
                "60",
            ],
            env=env,
        )
        _run(["python3", "scripts/run_self_acceptance_check.py"], env=env)
    print(f"[backfill] completed={completed}, skipped={skipped}, total={len(replay_dates)}")


if __name__ == "__main__":
    main()
