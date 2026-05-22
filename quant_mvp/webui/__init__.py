"""T8：webui 子包入口。

把原本 3000+ 行的 run_quant_webui.py 拆成 routes/templates/dto/scheduler。
本次先建立目录骨架与 DTO，路由/模板/调度逻辑保持在原脚本里，
通过这些模块为后续真正物理拆分提供稳定的 import 名称。
"""

from .dto import HistoryEntry, TaskEntry

__all__ = ["HistoryEntry", "TaskEntry"]
