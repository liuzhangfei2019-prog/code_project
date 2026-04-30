"""运行结果归档工具。

将脚本运行结果与评价解释统一格式化落盘，便于后续对比分析。
"""

from __future__ import annotations

import csv
import json
import logging
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from .safe_io import atomic_write_text, atomic_write_json

logger = logging.getLogger(__name__)


def build_run_id() -> str:
    """生成用于文件命名的运行时间戳。"""

    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _get_git_revision() -> str:
    """尝试获取当前 git commit 短哈希，失败时返回 'unknown'。"""

    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return "unknown"


def _fmt_value(value: Any) -> str:
    """将值格式化为可读文本。"""

    if isinstance(value, float):
        return f"{value:.6f}"
    return str(value)


def save_formatted_run(
    *,
    report_dir: str | Path,
    run_prefix: str,
    title: str,
    summary: dict[str, Any],
    interpretation: list[str],
    details: dict[str, Any] | None = None,
    attachments: dict[str, str] | None = None,
    run_id: str | None = None,
) -> dict[str, Path]:
    """保存标准化的 md/json 归档文件。"""

    out_dir = Path(report_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    final_run_id = run_id or build_run_id()

    payload = {
        "run_id": final_run_id,
        "title": title,
        "code_version": _get_git_revision(),
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "summary": summary,
        "interpretation": interpretation,
        "details": details or {},
        "attachments": attachments or {},
    }

    md_lines = [f"# {title}", "", f"- run_id: {final_run_id}", "", "## 摘要"]
    for k, v in summary.items():
        md_lines.append(f"- {k}: {_fmt_value(v)}")

    md_lines.extend(["", "## 结果解读"])
    for line in interpretation:
        md_lines.append(f"- {line}")

    if details:
        md_lines.extend(["", "## 详细信息"])
        for k, v in details.items():
            md_lines.append(f"- {k}: {_fmt_value(v)}")

    if attachments:
        md_lines.extend(["", "## 关联文件"])
        for k, v in attachments.items():
            md_lines.append(f"- {k}: {v}")

    md_path = out_dir / f"{run_prefix}_{final_run_id}.md"
    json_path = out_dir / f"{run_prefix}_{final_run_id}.json"
    atomic_write_text(md_path, "\n".join(md_lines))
    atomic_write_json(json_path, payload)

    registry = out_dir / "run_registry.csv"
    exists = registry.exists()
    with registry.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "run_id",
                "run_prefix",
                "title",
                "created_at",
                "md_path",
                "json_path",
                "summary_json",
            ],
        )
        if not exists:
            writer.writeheader()
        writer.writerow(
            {
                "run_id": final_run_id,
                "run_prefix": run_prefix,
                "title": title,
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "md_path": str(md_path),
                "json_path": str(json_path),
                "summary_json": json.dumps(summary, ensure_ascii=False),
            }
        )

    return {"md": md_path, "json": json_path}
