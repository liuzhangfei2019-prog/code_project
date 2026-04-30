"""???????????????"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _parse_args() -> argparse.Namespace:
    """????????????"""

    parser = argparse.ArgumentParser(description="??????????????")
    parser.add_argument("--token", default="")
    parser.add_argument("--start", default="2024-01-01")
    parser.add_argument("--end", default="2026-03-24")
    parser.add_argument("--objective", default="return_first", choices=["return_first", "balanced"])
    parser.add_argument("--report-dir", default="reports/quant_mvp")
    parser.add_argument("--retries", type=int, default=1)
    parser.add_argument("--retry-sleep", type=float, default=1.0)
    return parser.parse_args()


def main() -> None:
    """????? daily pipeline????????????"""

    args = _parse_args()
    cmd = [
        sys.executable,
        "scripts/run_quant_daily_pipeline_tushare.py",
        "--token",
        args.token,
        "--start",
        args.start,
        "--end",
        args.end,
        "--objective",
        args.objective,
        "--report-dir",
        args.report_dir,
        "--retries",
        str(args.retries),
        "--retry-sleep",
        str(args.retry_sleep),
        "--run-daily-guard",
    ]
    proc = subprocess.run(cmd, cwd=ROOT)
    if proc.returncode != 0:
        raise SystemExit(proc.returncode)


if __name__ == "__main__":
    main()
