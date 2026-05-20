"""后台执行 Web UI 任务。"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.webui_data import reconcile_task_record, update_task_record  # noqa: E402


def parse_args() -> argparse.Namespace:
    """解析命令行参数。"""

    parser = argparse.ArgumentParser(description="Run a queued Web UI task.")
    parser.add_argument("--task-file", required=True, help="任务记录 JSON 路径")
    return parser.parse_args()


def main() -> int:
    """执行任务并更新状态。"""

    args = parse_args()
    task_file = Path(args.task_file)
    payload = reconcile_task_record(task_file)
    if not payload:
        return 2

    command = payload.get("command", [])
    if not isinstance(command, list) or not command:
        update_task_record(task_file, status="failed", returncode=2)
        return 2

    workdir = Path(str(payload.get("workdir", ROOT)))
    log_path = Path(str(payload.get("log_path", task_file.with_suffix(".log"))))
    log_path.parent.mkdir(parents=True, exist_ok=True)

    update_task_record(
        task_file,
        status="running",
        runner_pid=os.getpid(),
        started_at=datetime.now().isoformat(timespec="seconds"),
    )
    with log_path.open("w", encoding="utf-8") as fh:
        fh.write("COMMAND: " + " ".join(str(part) for part in command) + "\n\n")
        fh.flush()
        proc = subprocess.Popen(
            [str(part) for part in command],
            cwd=workdir,
            stdout=fh,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        update_task_record(task_file, command_pid=proc.pid)
        returncode = proc.wait()

    status = "success" if returncode == 0 else "failed"
    update_task_record(
        task_file,
        status=status,
        returncode=returncode,
        finished_at=datetime.now().isoformat(timespec="seconds"),
    )
    return int(returncode)


if __name__ == "__main__":
    raise SystemExit(main())
