"""T8：webui scheduler 占位模块。

把"后台任务调度 / 进程管理 / 状态轮询"相关代码收口到此处。
当前最小实现：仅提供一个 noop 助手，便于在 routes.py 中渐进迁移。
"""

from __future__ import annotations

from typing import Callable


def schedule_task(task_id: str, runner: Callable[[], None]) -> None:
    """占位接口：当前同步执行 runner。

    未来：接入 ThreadPoolExecutor / asyncio.Task，并把状态写入 SQLite。
    """

    runner()


__all__ = ["schedule_task"]
