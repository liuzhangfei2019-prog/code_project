"""所有 Tushare 接口的注册表（ApiSpec）。

策略说明：
  FULL_REFRESH        - 每次全量拉取，TRUNCATE 后写入（基础列表类）
  INCREMENTAL_DAILY   - 按 date_field 增量，分 batch_days 天批次
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import config as cfg


@dataclass
class ApiSpec:
    name: str                          # tushare pro 方法名
    table: str                         # StarRocks 目标表名
    strategy: str                      # FULL_REFRESH | INCREMENTAL_DAILY
    date_field: str | None = None      # 增量日期字段（INCREMENTAL_DAILY 必填）
    batch_days: int = 30               # 每批拉取天数
    per_date: bool = False             # True=逐交易日担取一次（避免行数上限）
    no_call_date: bool = False         # True=PER_CODE 模式不传日期参数（接口不支持）
    call_kwargs: dict[str, Any] = field(default_factory=dict)  # 固定额外参数
    history_start: str | None = None   # 覆盖全局 HISTORY_START
    priority: int = 50                 # 数字越小越先执行

    def effective_history_start(self) -> str:
        return self.history_start or cfg.HISTORY_START


# ──────────────────────────────────────────────────────────────────────────────
# 接口目录（55 个，2000 积分权限范围）
# ──────────────────────────────────────────────────────────────────────────────
CATALOG: list[ApiSpec] = [

    # ── 基础数据（FULL_REFRESH，优先级最高） ──────────────────────────────────
    ApiSpec("stock_basic",    "ods_tushare_stock_basic",    "FULL_REFRESH",
            call_kwargs={"list_status": "L",
                         "fields": "ts_code,symbol,name,area,industry,list_date,list_status"},
            priority=1),
    ApiSpec("trade_cal",      "ods_tushare_trade_cal",      "FULL_REFRESH",
            call_kwargs={"start_date": "20100101"},
            priority=2),
    ApiSpec("hs_const",       "ods_tushare_hs_const",       "FULL_REFRESH",
            call_kwargs={"hs_type": "SH"},
            priority=3),
    ApiSpec("index_basic",    "ods_tushare_index_basic",    "FULL_REFRESH",
            priority=4),
    ApiSpec("index_classify", "ods_tushare_index_classify", "FULL_REFRESH",
            call_kwargs={"level": "L1", "src": "SW"},
            priority=5),
    ApiSpec("index_member_all","ods_tushare_index_member_all","FULL_REFRESH",
            priority=6),
    ApiSpec("fund_basic",     "ods_tushare_fund_basic",     "FULL_REFRESH",
            priority=7),
    ApiSpec("fund_company",   "ods_tushare_fund_company",   "FULL_REFRESH",
            priority=8),
    ApiSpec("fut_basic",      "ods_tushare_fut_basic",      "FULL_REFRESH",
            priority=9),
    ApiSpec("opt_basic",      "ods_tushare_opt_basic",      "FULL_REFRESH",
            priority=10),

    # ── 股票日线行情（trade_date，30天批） ───────────────────────────────────
    ApiSpec("daily",          "ods_tushare_daily",          "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=20),
    ApiSpec("weekly",         "ods_tushare_weekly",         "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=90, per_date=True, priority=21),
    ApiSpec("monthly",        "ods_tushare_monthly",        "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=180, per_date=True, priority=22),
    ApiSpec("daily_basic",    "ods_tushare_daily_basic",    "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=23),
    ApiSpec("adj_factor",     "ods_tushare_adj_factor",     "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=24),
    ApiSpec("stk_limit",      "ods_tushare_stk_limit",      "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=25),
    ApiSpec("suspend_d",      "ods_tushare_suspend_d",      "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=26),
    ApiSpec("cyq_perf",       "ods_tushare_cyq_perf",       "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=27),

    # ── 资金/融资/龙虎榜/大宗/股东/质押（trade_date，30天批） ────────────────
    ApiSpec("moneyflow",      "ods_tushare_moneyflow",      "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=30),
    ApiSpec("margin",         "ods_tushare_margin",         "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, priority=31),
    ApiSpec("margin_detail",  "ods_tushare_margin_detail",  "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=32),
    ApiSpec("top_list",       "ods_tushare_top_list",       "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=33),
    ApiSpec("top_inst",       "ods_tushare_top_inst",       "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=34),
    ApiSpec("block_trade",    "ods_tushare_block_trade",    "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=35),
    ApiSpec("stk_holdernumber","ods_tushare_stk_holdernumber","INCREMENTAL_DAILY",
            date_field="ann_date", batch_days=90, priority=36),
    ApiSpec("stk_holdertrade","ods_tushare_stk_holdertrade","INCREMENTAL_DAILY",
            date_field="ann_date", batch_days=90, priority=37),
    ApiSpec("pledge_stat",    "ods_tushare_pledge_stat",    "INCREMENTAL_DAILY",
            date_field="end_date", batch_days=90, priority=38),
    ApiSpec("pledge_detail",  "ods_tushare_pledge_detail",  "PER_CODE",
            date_field="ann_date", batch_days=90, no_call_date=True, priority=39),
    ApiSpec("hk_hold",        "ods_tushare_hk_hold",        "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=40),
    ApiSpec("repurchase",     "ods_tushare_repurchase",     "INCREMENTAL_DAILY",
            date_field="ann_date", batch_days=90, priority=41),
    ApiSpec("new_share",      "ods_tushare_new_share",      "INCREMENTAL_DAILY",
            date_field="ipo_date", batch_days=180, priority=42),
    ApiSpec("namechange",     "ods_tushare_namechange",     "PER_CODE",
            date_field="ann_date", batch_days=90, priority=43),

    # ── 指数行情（trade_date） ────────────────────────────────────────────────
    ApiSpec("index_daily",    "ods_tushare_index_daily",    "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, priority=50,
            call_kwargs={"ts_code": "000001.SH"}),   # 上证指数（示例，puller 会遍历主要指数）
    ApiSpec("index_weekly",   "ods_tushare_index_weekly",   "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=90, priority=51,
            call_kwargs={"ts_code": "000001.SH"}),
    ApiSpec("index_monthly",  "ods_tushare_index_monthly",  "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=180, priority=52,
            call_kwargs={"ts_code": "000001.SH"}),
    ApiSpec("index_weight",   "ods_tushare_index_weight",   "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=90, priority=53,
            call_kwargs={"index_code": "000300.SH"}),

    # ── 基金行情（per_date 逐日，API 要求单日或 ts_code） ─────────────────────
    ApiSpec("fund_nav",       "ods_tushare_fund_nav",       "INCREMENTAL_DAILY",
            date_field="nav_date", batch_days=30, per_date=True, priority=60),
    ApiSpec("fund_daily",     "ods_tushare_fund_daily",     "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=61),
    ApiSpec("fund_div",       "ods_tushare_fund_div",       "INCREMENTAL_DAILY",
            date_field="ann_date", batch_days=30, per_date=True, priority=62),
    ApiSpec("fund_portfolio", "ods_tushare_fund_portfolio", "INCREMENTAL_DAILY",
            date_field="ann_date", batch_days=90, per_date=True, priority=63),

    # ── 期货行情（trade_date） ────────────────────────────────────────────────
    ApiSpec("fut_daily",      "ods_tushare_fut_daily",      "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, priority=70,
            call_kwargs={"exchange": "CFFEX"},
            history_start="20150101"),
    ApiSpec("fut_holding",    "ods_tushare_fut_holding",    "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=71,
            call_kwargs={"exchange": "CFFEX"},
            history_start="20150101"),
    ApiSpec("fut_wsr",        "ods_tushare_fut_wsr",        "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=72,
            call_kwargs={"exchange": "CZCE"},
            history_start="20150101"),
    ApiSpec("fut_settle",     "ods_tushare_fut_settle",     "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=73,
            call_kwargs={"exchange": "CFFEX"},
            history_start="20150101"),

    # ── 可转债（trade_date / ann_date） ──────────────────────────────────────
    ApiSpec("cb_basic",       "ods_tushare_cb_basic",       "FULL_REFRESH",
            priority=80),
    ApiSpec("cb_issue",       "ods_tushare_cb_issue",       "FULL_REFRESH",
            priority=81),
    ApiSpec("cb_daily",       "ods_tushare_cb_daily",       "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, priority=82),

    # ── 财务数据（PER_CODE：逐股+日期范围，API 强制要求 ts_code） ─────────────
    ApiSpec("income",         "ods_tushare_income",         "PER_CODE",
            date_field="ann_date", batch_days=90, priority=90),
    ApiSpec("balancesheet",   "ods_tushare_balancesheet",   "PER_CODE",
            date_field="ann_date", batch_days=90, priority=91),
    ApiSpec("cashflow",       "ods_tushare_cashflow",       "PER_CODE",
            date_field="ann_date", batch_days=90, priority=92),
    ApiSpec("forecast",       "ods_tushare_forecast",       "PER_CODE",
            date_field="ann_date", batch_days=90, priority=93),
    ApiSpec("express",        "ods_tushare_express",        "INCREMENTAL_DAILY",
            date_field="ann_date", batch_days=90, priority=94),
    ApiSpec("dividend",       "ods_tushare_dividend",       "INCREMENTAL_DAILY",
            date_field="ann_date", batch_days=90, per_date=True, priority=95),
    ApiSpec("fina_indicator", "ods_tushare_fina_indicator", "PER_CODE",
            date_field="ann_date", batch_days=90, priority=96),
    ApiSpec("fina_audit",     "ods_tushare_fina_audit",     "PER_CODE",
            date_field="ann_date", batch_days=90, priority=97),
    ApiSpec("fina_mainbz",    "ods_tushare_fina_mainbz",    "PER_CODE",
            date_field="ann_date", batch_days=90, priority=98),
    ApiSpec("disclosure_date","ods_tushare_disclosure_date","INCREMENTAL_DAILY",
            date_field="pre_date", batch_days=90, priority=99),

    # ── 宏观利率（date，60天批） ──────────────────────────────────────────────
    ApiSpec("shibor",         "ods_tushare_shibor",         "INCREMENTAL_DAILY",
            date_field="date", batch_days=60, priority=100,
            history_start="20150101"),
    ApiSpec("shibor_quote",   "ods_tushare_shibor_quote",   "INCREMENTAL_DAILY",
            date_field="date", batch_days=60, priority=101,
            history_start="20150101"),
    ApiSpec("shibor_lpr",     "ods_tushare_shibor_lpr",     "INCREMENTAL_DAILY",
            date_field="date", batch_days=180, priority=102,
            history_start="20150101"),
    ApiSpec("libor",          "ods_tushare_libor",          "INCREMENTAL_DAILY",
            date_field="date", batch_days=180, priority=103,
            call_kwargs={"curr_type": "USD"},
            history_start="20150101"),
    ApiSpec("hibor",          "ods_tushare_hibor",          "INCREMENTAL_DAILY",
            date_field="date", batch_days=180, priority=104,
            history_start="20150101"),
    ApiSpec("wz_index",       "ods_tushare_wz_index",       "INCREMENTAL_DAILY",
            date_field="date", batch_days=180, priority=105,
            history_start="20150101"),
    ApiSpec("gz_index",       "ods_tushare_gz_index",       "INCREMENTAL_DAILY",
            date_field="date", batch_days=180, priority=106,
            history_start="20150101"),

    # ── 尝试拉取（权限不足自动 SKIPPED） ─────────────────────────────────────
    ApiSpec("moneyflow_hsgt", "ods_tushare_moneyflow_hsgt", "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, priority=110),
    ApiSpec("hsgt_top10",     "ods_tushare_hsgt_top10",     "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, priority=111,
            call_kwargs={"market_type": "N"}),
    ApiSpec("ggt_top10",      "ods_tushare_ggt_top10",      "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, priority=112,
            call_kwargs={"market_type": "N"}),

    # ── 扩展行情（高分析价值，逐交易日拉取） ─────────────────────────────────
    ApiSpec("opt_daily",   "ods_tushare_opt_daily",   "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=120,
            history_start="20150202"),   # 上交所期权上市日 2015-02-09
    ApiSpec("bak_daily",   "ods_tushare_bak_daily",   "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=121,
            history_start="20180101"),
    ApiSpec("stk_factor",  "ods_tushare_stk_factor",  "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=122,
            history_start="20100101"),
    ApiSpec("sw_daily",    "ods_tushare_sw_daily",    "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=123,
            history_start="20100101"),
    ApiSpec("fx_daily",    "ods_tushare_fx_daily",    "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=124,
            history_start="20150101"),
    ApiSpec("fund_share",  "ods_tushare_fund_share",  "INCREMENTAL_DAILY",
            date_field="trade_date", batch_days=30, per_date=True, priority=125,
            history_start="20150101"),

    # ── 宏观经济数据（FULL_REFRESH，月/季数据量小，date_field 非标准日期）───
    ApiSpec("cn_cpi",   "ods_tushare_cn_cpi",   "FULL_REFRESH", priority=140),
    ApiSpec("cn_ppi",   "ods_tushare_cn_ppi",   "FULL_REFRESH", priority=141),
    ApiSpec("cn_m",     "ods_tushare_cn_m",     "FULL_REFRESH", priority=142),
    ApiSpec("cn_gdp",   "ods_tushare_cn_gdp",   "FULL_REFRESH", priority=143),
    ApiSpec("sf_month", "ods_tushare_sf_month", "FULL_REFRESH", priority=144),
]

# 按 priority 排序
CATALOG.sort(key=lambda s: s.priority)

# 名称快查字典
CATALOG_MAP: dict[str, ApiSpec] = {s.name: s for s in CATALOG}

# ──────────────────────────────────────────────────────────────────────────────
# 接口中文名映射（用于看板展示）
# ──────────────────────────────────────────────────────────────────────────────
API_LABELS: dict[str, str] = {
    # 基础数据
    "stock_basic":       "股票基础信息",
    "trade_cal":         "交易日历",
    "hs_const":          "沪深股通成分股",
    "index_basic":       "指数基础信息",
    "index_classify":    "行业分类（申万）",
    "index_member_all":  "指数成分股",
    "fund_basic":        "基金基础信息",
    "fund_company":      "基金公司",
    "fut_basic":         "期货基础信息",
    "opt_basic":         "期权基础信息",
    # 股票行情
    "daily":             "股票日线行情",
    "weekly":            "股票周线行情",
    "monthly":           "股票月线行情",
    "daily_basic":       "每日基本指标",
    "adj_factor":        "复权因子",
    "stk_limit":         "涨跌停价格",
    "suspend_d":         "停复牌信息",
    "cyq_perf":          "筹码及胜率",
    # 资金/交易专题
    "moneyflow":         "个股资金流向",
    "margin":            "融资融券汇总",
    "margin_detail":     "融资融券明细",
    "top_list":          "龙虎榜",
    "top_inst":          "龙虎榜机构详情",
    "block_trade":       "大宗交易",
    "stk_holdernumber":  "股东户数",
    "stk_holdertrade":   "股东增减持",
    "pledge_stat":       "股权质押统计",
    "pledge_detail":     "股权质押明细",
    "hk_hold":           "沪深港股通持股",
    "repurchase":        "股票回购",
    "new_share":         "新股上市",
    "namechange":        "股票曾用名",
    # 指数行情
    "index_daily":       "指数日线行情",
    "index_weekly":      "指数周线行情",
    "index_monthly":     "指数月线行情",
    "index_weight":      "指数成分权重",
    # 基金行情
    "fund_nav":          "基金净值",
    "fund_daily":        "基金日线行情",
    "fund_div":          "基金分红",
    "fund_portfolio":    "基金持仓",
    # 期货
    "fut_daily":         "期货日线行情",
    "fut_holding":       "期货持仓排名",
    "fut_wsr":           "仓单日报",
    "fut_settle":        "期货结算参数",
    # 可转债
    "cb_basic":          "可转债基础信息",
    "cb_issue":          "可转债发行",
    "cb_daily":          "可转债日线行情",
    # 财务数据
    "income":            "利润表",
    "balancesheet":      "资产负债表",
    "cashflow":          "现金流量表",
    "forecast":          "业绩预告",
    "express":           "业绩快报",
    "dividend":          "分红送股",
    "fina_indicator":    "财务指标",
    "fina_audit":        "财务审计意见",
    "fina_mainbz":       "主营业务构成",
    "disclosure_date":   "财报披露日期",
    # 宏观利率
    "shibor":            "Shibor利率",
    "shibor_quote":      "Shibor报价",
    "shibor_lpr":        "LPR贷款基础利率",
    "libor":             "Libor利率",
    "hibor":             "Hibor利率",
    "wz_index":          "温州民间借贷利率",
    "gz_index":          "广州民间借贷利率",
    # 沪深港通
    "moneyflow_hsgt":    "沪深港通资金流向",
    "hsgt_top10":        "沪深股通十大成交股",
    "ggt_top10":         "港股通十大成交股",
    # 扩展行情
    "opt_daily":         "期权日线行情",
    "bak_daily":         "备用行情(含复权)",
    "stk_factor":        "股票技术因子",
    "sw_daily":          "申万行业指数日行情",
    "fx_daily":          "外汇行情",
    "fund_share":        "基金份额/规模",
    # 宏观经济
    "cn_cpi":            "居民消费价格指数CPI",
    "cn_ppi":            "工业生产者出厂价格PPI",
    "cn_m":              "货币供应量M0/M1/M2",
    "cn_gdp":            "GDP数据(季度)",
    "sf_month":          "社会融资规模",
}
