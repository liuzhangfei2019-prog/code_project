"""A股量化 MVP 核心包。"""

from .backtest import run_backtest
from .config import BacktestConfig

__all__ = ["run_backtest", "BacktestConfig"]

# 新增模块可按需导入：
# from .validation import validate_bars, clean_bars, check_data_freshness
# from .factor_analysis import analyze_all_factors, format_factor_report
# from .param_stability import analyze_param_stability, format_stability_report
# from .advice_confidence import build_advice_with_confidence, grade_confidence
# from .safe_io import atomic_write_json, atomic_write_text, send_alert
