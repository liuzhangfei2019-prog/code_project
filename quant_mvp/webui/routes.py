"""T8：webui routes 占位模块。

后续会把 run_quant_webui.py 里的 Flask/FastAPI 路由函数搬到这里。
当前仅作为稳定 import 名称存在，便于在不动 4000 行脚本的情况下渐进迁移。

如果你要新增路由：
- 把 handler 函数写到这里。
- 在 run_quant_webui.py 顶部 from quant_mvp.webui.routes import <name> 后注册。
"""

from __future__ import annotations

__all__: list[str] = []
