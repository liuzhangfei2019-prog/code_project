"""T8：webui DTO 集中地。

把分散在 webui_data / run_quant_webui 里的展示型数据结构搬到一处。
保留原模块的旧导入路径继续工作（在 webui_data 里 re-export），
以避免一次性破坏调用方。
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class HistoryEntry:
    """单条历史记录，供 UI 展示用。"""

    category: str
    path: str
    name: str
    modified_at: float
    size_bytes: int


@dataclass(slots=True)
class TaskEntry:
    """Web UI 后台任务记录。"""

    task_id: str
    title: str
    category: str
    status: str
    created_at: str
    updated_at: str
    path: str
    log_path: str
    returncode: int | None
    runner_pid: int | None
    command_pid: int | None
    started_at: str
    finished_at: str
