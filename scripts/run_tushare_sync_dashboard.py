"""Tushare → StarRocks 同步状态看板 v2

布局:
  Tab 1 「总览」  — 5列KPI + 接口状态主表 + 分类完成度进度条
  Tab 2 「接口详情」— 历史运行 / 成功率趋势 / 错误分析 / 缺口检测
  Tab 3 「系统状态」— SR 集群 / 磁盘水位 / 失败原因 / 日志
侧边栏: 分步补跑 Wizard + 任务历史
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    import pandas as pd
    import streamlit as st
    import pymysql
except ImportError as exc:
    raise SystemExit(f"缺少依赖: {exc}") from exc

from scripts.tushare_starrocks.api_catalog import API_LABELS, CATALOG

# ─────────────────────────────────────────────────────────────
# 常量
# ─────────────────────────────────────────────────────────────
SR_CONF = dict(
    host="127.0.0.1", port=9030, user="root",
    password="12345", database="tushare", connect_timeout=8,
)
LOG_DAILY       = "/tmp/sr_pipeline_daily.log"
LOG_MANUAL_GLOB = "/tmp/sr_manual_*.log"
TODAY_STR       = date.today().strftime("%Y%m%d")
TODAY_DATE      = date.today()

CATALOG_MAP   = {s.name: s for s in CATALOG}
CATALOG_NAMES = [s.name for s in sorted(CATALOG, key=lambda x: x.priority)]

CATEGORY_MAP: dict[str, list[str]] = {
    "基础数据": [
        "stock_basic", "trade_cal", "hs_const", "index_basic",
        "index_classify", "index_member_all", "fund_basic", "fund_company",
        "fut_basic", "opt_basic", "namechange",
    ],
    "股票行情": [
        "daily", "weekly", "monthly", "daily_basic", "adj_factor",
        "stk_limit", "suspend_d", "moneyflow", "cyq_perf", "block_trade",
        "stk_holdernumber", "stk_holdertrade", "top_list", "top_inst",
    ],
    "指数行情": ["index_daily", "index_weekly", "index_monthly", "index_weight"],
    "基金行情": ["fund_nav", "fund_daily", "fund_div", "fund_portfolio"],
    "期货行情": ["fut_daily", "fut_holding", "fut_wsr", "fut_settle"],
    "可转债":   ["cb_basic", "cb_issue", "cb_daily"],
    "港股通":   ["hsgt_top10", "ggt_top10", "moneyflow_hsgt", "hk_hold"],
    "财务数据": [
        "income", "balancesheet", "cashflow", "forecast", "express",
        "dividend", "fina_indicator", "fina_audit", "fina_mainbz",
        "disclosure_date", "pledge_stat", "pledge_detail", "repurchase", "new_share",
    ],
    "宏观利率": [
        "shibor", "shibor_quote", "shibor_lpr", "libor", "hibor",
        "wz_index", "gz_index",
    ],
}

STATUS_ICONS = ["✅ 已追平", "🟡 近期滞后", "🔴 严重滞后", "❌ 全失败", "⬜ 未运行"]


# ─────────────────────────────────────────────────────────────
# 数据层
# ─────────────────────────────────────────────────────────────
@st.cache_resource
def _get_shared_conn():
    """进程级共享连接（cache_resource 不清除）。"""
    try:
        return pymysql.connect(**SR_CONF)
    except Exception:
        return None


def _conn():
    conn = _get_shared_conn()
    if conn is None:
        return None
    try:
        conn.ping(reconnect=True)
        return conn
    except Exception:
        return None


def sr_ok() -> bool:
    return _conn() is not None


def _query(sql: str, params=None) -> "pd.DataFrame | None":
    conn = _conn()
    if conn is None:
        return None
    try:
        return pd.read_sql(sql, conn, params=params)
    except Exception:
        return None


@st.cache_data(ttl=30)
def load_latest_trade_date() -> str:
    df = _query(
        "SELECT MAX(cal_date) AS d FROM ods_tushare_trade_cal "
        "WHERE is_open=1 AND exchange='SSE' AND cal_date <= %s",
        (TODAY_STR,),
    )
    if df is not None and not df.empty and df["d"].iloc[0]:
        return str(df["d"].iloc[0])
    return TODAY_STR


@st.cache_data(ttl=30)
def load_sync_stats() -> pd.DataFrame:
    df = _query("""
        SELECT
            api_name,
            COUNT(CASE WHEN status='SUCCESS' THEN 1 END)  AS ok,
            COUNT(CASE WHEN status='FAILED'  THEN 1 END)  AS fail,
            COUNT(CASE WHEN status='SKIPPED' THEN 1 END)  AS skip,
            COALESCE(SUM(CASE WHEN status='SUCCESS' THEN rows_written END), 0) AS total_rows,
            MIN(CASE WHEN status='SUCCESS' THEN COALESCE(end_date,start_date) END) AS data_start,
            MAX(CASE WHEN status='SUCCESS' THEN COALESCE(end_date,start_date) END) AS data_end,
            MAX(CASE WHEN status='SUCCESS' THEN pull_time END) AS last_pull
        FROM ods_tushare_pull_log
        GROUP BY api_name
    """)
    return df if df is not None else pd.DataFrame()


@st.cache_data(ttl=15)
def load_table_count(table: str, date_col: str, start: str, end: str) -> int:
    """查某张表在指定日期范围内的实际行数（COUNT(*) from DB）。
    start/end 格式 YYYYMMDD 或 YYYY-MM-DD，date_col 为空时返回全表行数。
    """
    if not table:
        return 0
    try:
        if date_col:
            df = _query(
                f"SELECT COUNT(*) AS n FROM `{table}` "
                f"WHERE `{date_col}` >= %s AND `{date_col}` <= %s",
                (start, end),
            )
        else:
            df = _query(f"SELECT COUNT(*) AS n FROM `{table}`")
        return int(df["n"].iloc[0]) if df is not None and not df.empty else 0
    except Exception:
        return 0


@st.cache_data(ttl=60)
def load_all_table_counts() -> dict[str, int]:
    """批量查所有接口对应表的实际行数，返回 {api_name: count}。TTL=60s。"""
    result: dict[str, int] = {}
    for spec in CATALOG:
        if not spec.table:
            result[spec.name] = 0
            continue
        try:
            if spec.date_field:
                df = _query(
                    f"SELECT COUNT(*) AS n FROM `{spec.table}` "
                    f"WHERE `{spec.date_field}` >= %s",
                    (spec.effective_history_start(),),
                )
            else:
                df = _query(f"SELECT COUNT(*) AS n FROM `{spec.table}`")
            result[spec.name] = int(df["n"].iloc[0]) if df is not None and not df.empty else 0
        except Exception:
            result[spec.name] = 0
    return result


@st.cache_data(ttl=60)
def load_all_table_max_dates() -> dict[str, str]:
    """批量查所有有日期字段的表的实际最大日期，返回 {api_name: 'YYYYMMDD'}。TTL=60s。"""
    result: dict[str, str] = {}
    for spec in CATALOG:
        if not spec.table or not spec.date_field:
            continue
        try:
            df = _query(f"SELECT MAX(`{spec.date_field}`) AS d FROM `{spec.table}`")
            val = df["d"].iloc[0] if df is not None and not df.empty else None
            if val:
                result[spec.name] = str(val).replace("-", "")
        except Exception:
            pass
    return result


@st.cache_data(ttl=15)
def load_today_rows() -> int:
    df = _query(
        "SELECT COALESCE(SUM(rows_written),0) AS n FROM ods_tushare_pull_log "
        "WHERE status='SUCCESS' AND pull_time >= %s",
        (TODAY_STR,),
    )
    return int(df["n"].iloc[0]) if df is not None and not df.empty else 0


@st.cache_data(ttl=15)
def load_disk_pct() -> "float | None":
    df = _query("SHOW BACKENDS")
    if df is None or df.empty:
        return None
    for col in df.columns:
        if "usedpct" in col.lower() or col == "UsedPct":
            try:
                return float(str(df[col].iloc[0]).replace("%", "").strip())
            except ValueError:
                pass
    return None


@st.cache_data(ttl=30)
def load_recent_trade_dates(n: int = 7) -> list[str]:
    df = _query(
        "SELECT cal_date FROM ods_tushare_trade_cal "
        "WHERE is_open=1 AND exchange='SSE' AND cal_date <= %s "
        "ORDER BY cal_date DESC LIMIT %s",
        (TODAY_STR, n),
    )
    if df is not None and not df.empty:
        return [str(v) for v in df["cal_date"].tolist()]
    return []


@st.cache_data(ttl=60)
def load_api_history(api_name: str, limit: int = 100) -> pd.DataFrame:
    df = _query(
        "SELECT pull_time, start_date, end_date, status, "
        "rows_fetched, rows_written, duration_sec, LEFT(error_msg,200) AS error_msg "
        "FROM ods_tushare_pull_log "
        "WHERE api_name=%s ORDER BY pull_time DESC LIMIT %s",
        (api_name, limit),
    )
    return df if df is not None else pd.DataFrame()


@st.cache_data(ttl=60)
def load_api_daily_trend(api_name: str) -> pd.DataFrame:
    df = _query(
        "SELECT DATE(pull_time) AS day, "
        "COUNT(CASE WHEN status='SUCCESS' THEN 1 END) AS ok, "
        "COUNT(CASE WHEN status='FAILED'  THEN 1 END) AS fail "
        "FROM ods_tushare_pull_log WHERE api_name=%s "
        "GROUP BY DATE(pull_time) ORDER BY day DESC LIMIT 30",
        (api_name,),
    )
    return df if df is not None else pd.DataFrame()


@st.cache_data(ttl=60)
def load_api_errors(api_name: str) -> pd.DataFrame:
    df = _query(
        "SELECT LEFT(error_msg,120) AS error, COUNT(*) AS cnt "
        "FROM ods_tushare_pull_log "
        "WHERE api_name=%s AND status='FAILED' AND error_msg IS NOT NULL AND error_msg != '' "
        "GROUP BY LEFT(error_msg,120) ORDER BY cnt DESC LIMIT 10",
        (api_name,),
    )
    return df if df is not None else pd.DataFrame()


@st.cache_data(ttl=60)
def load_api_gaps(api_name: str) -> pd.DataFrame:
    df = _query(
        "SELECT t.cal_date "
        "FROM ods_tushare_trade_cal t "
        "LEFT JOIN ("
        "  SELECT DISTINCT COALESCE(end_date,start_date) AS d "
        "  FROM ods_tushare_pull_log "
        "  WHERE api_name=%s AND status='SUCCESS'"
        ") p ON t.cal_date = p.d "
        "WHERE t.is_open=1 AND t.exchange='SSE' "
        "  AND t.cal_date >= '20150101' AND t.cal_date <= %s "
        "  AND p.d IS NULL "
        "ORDER BY t.cal_date DESC LIMIT 200",
        (api_name, TODAY_STR),
    )
    return df if df is not None else pd.DataFrame()


@st.cache_data(ttl=30)
def load_backends() -> pd.DataFrame:
    df = _query("SHOW BACKENDS")
    return df if df is not None else pd.DataFrame()


@st.cache_data(ttl=60)
def load_recent_errors_summary(days: int = 7) -> pd.DataFrame:
    cutoff = (TODAY_DATE - timedelta(days=days)).strftime("%Y%m%d")
    df = _query(
        "SELECT LEFT(error_msg,100) AS error, COUNT(*) AS cnt, "
        "COUNT(DISTINCT api_name) AS apis "
        "FROM ods_tushare_pull_log "
        "WHERE status='FAILED' AND pull_time >= %s "
        "  AND error_msg IS NOT NULL AND error_msg != '' "
        "GROUP BY LEFT(error_msg,100) ORDER BY cnt DESC LIMIT 15",
        (cutoff,),
    )
    return df if df is not None else pd.DataFrame()


# ─────────────────────────────────────────────────────────────
# 工具函数
# ─────────────────────────────────────────────────────────────
def classify_status(data_end: "str | None", ok: int, fail: int, latest_td: str) -> str:
    if ok == 0 and fail > 0:
        return "❌ 全失败"
    if ok == 0:
        return "⬜ 未运行"
    if not data_end:
        return "⬜ 未运行"
    de = str(data_end).replace("-", "")
    lt = latest_td.replace("-", "")
    if de >= lt:
        return "✅ 已追平"
    try:
        gap = (datetime.strptime(lt, "%Y%m%d") - datetime.strptime(de, "%Y%m%d")).days
    except ValueError:
        return "🟡 近期滞后"
    if gap <= 5:
        return "🟡 近期滞后"
    return "🔴 严重滞后"


def lag_label(data_end: "str | None", latest_td: str) -> str:
    if not data_end:
        return ""
    try:
        de = str(data_end).replace("-", "")
        lt = latest_td.replace("-", "")
        gap = (datetime.strptime(lt, "%Y%m%d") - datetime.strptime(de, "%Y%m%d")).days
        return "0" if gap <= 0 else f"+{gap}天"
    except ValueError:
        return ""


def get_pipeline_pid() -> "int | None":
    try:
        r = subprocess.run(
            ["pgrep", "-f", "tushare_starrocks.main"],
            capture_output=True, text=True,
        )
        pids = [int(p) for p in r.stdout.strip().split() if p.strip()]
        return pids[0] if pids else None
    except Exception:
        return None


def read_log_tail(path: str, n: int = 40) -> str:
    try:
        with open(path) as f:
            lines = f.readlines()
        return "".join(lines[-n:]) if lines else "（日志为空）"
    except FileNotFoundError:
        return f"（日志文件不存在: {path}）"
    except Exception as e:
        return f"（读取出错: {e}）"


def get_active_log_path() -> str:
    """返回当前正在写入的 pipeline 日志路径（按最近修改时间选）。"""
    import glob
    candidates = [LOG_DAILY] + sorted(glob.glob(LOG_MANUAL_GLOB), reverse=True)[:5]
    best, best_mtime = LOG_DAILY, 0.0
    for p in candidates:
        try:
            mt = Path(p).stat().st_mtime
            if mt > best_mtime:
                best_mtime, best = mt, p
        except FileNotFoundError:
            pass
    return best


_RE_PERDATE_PLAN = re.compile(
    r'\[(\w+)\] per_date 缺口检测：共 (\d+) 交易日，已入库 (\d+)，待拉取 (\d+)'
)
_RE_PERDATE_PROG = re.compile(
    r'\[(\w+)\] per_date 进度 (\d+)/(\d+)'
)
_RE_PERDATE_WRIT = re.compile(
    r'\[(\w+)\] (\d{8}) 写入 (\d+) 行'
)
# per_date 旧格式：[api] per_date 模式，共 N 个交易日
# per_date 新全量格式：[api] per_date 全量模式，共 N 个交易日
_RE_PD_START = re.compile(
    r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*\[(\w+)\] per_date\s+\S*模式，共 (\d+) 个交易日'
)
# PER_CODE 策略
_RE_PERCODE_PLAN = re.compile(
    r'\[(\w+)\] PER_CODE 策略，共 (\d+) 支股票'
)
_RE_PERCODE_PROG = re.compile(
    r'\[(\w+)\] PER_CODE 进度 (\d+)/(\d+) 股，累计写入 (\d+) 行'
)
# 磁盘阻塞告警
_RE_DISK_WARN = re.compile(
    r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*BE 磁盘使用率 ([\d.]+)% >= \d+%'
)


def parse_live_progress(log_path: str) -> dict:
    """从日志文件提取当前运行接口的实时进度及磁盘阻塞状态。

    返回:
        {
          "current_api": str | None,        # 正在执行的接口名
          "current_start": str,             # 任务开始时间
          "biz_range": str,                 # 业务期间
          "plan_total": int,                # per_date 计划交易日数
          "done": int,                      # 已完成交易日数
          "written_today": int,             # 本次任务已写入行数
          "recent_done": list[dict],        # 近 N 条已完成任务
          "disk_blocking": bool,            # 是否被磁盘阻塞
          "disk_pct": float,                # 最新磁盘使用率
          "disk_block_since": str,          # 首次磁盘告警时间
          "disk_last_warn": str,            # 最近磁盘告警时间
        }
    """
    result: dict = {
        "current_api": None, "current_start": "", "biz_range": "",
        "plan_total": 0, "done": 0, "written_today": 0,
        "recent_done": [],
        "disk_blocking": False, "disk_pct": 0.0,
        "disk_block_since": "", "disk_last_warn": "",
    }
    try:
        with open(log_path) as f:
            lines = f.readlines()
    except FileNotFoundError:
        return result

    # ── 磁盘阻塞检测（扫描全部日志）─────────────────────────────────────────
    disk_block_since = ""
    disk_pct = 0.0
    disk_last_warn = ""
    for line in lines:
        dm = _RE_DISK_WARN.match(line)
        if dm:
            if not disk_block_since:
                disk_block_since = dm.group(1)
            disk_pct = float(dm.group(2))
            disk_last_warn = dm.group(1)
    if disk_block_since:
        result["disk_blocking"]     = True
        result["disk_pct"]          = disk_pct
        result["disk_block_since"]  = disk_block_since
        result["disk_last_warn"]    = disk_last_warn

    # ── 用完整解析器获取任务列表 ─────────────────────────────────────────────
    tasks = parse_task_state(log_path)
    running = [t for t in tasks if t["status"] == "🔄 运行中"]
    recent_done = [t for t in tasks if t["status"] in ("✅ 成功", "❌ 失败")][:5]
    result["recent_done"] = recent_done

    # ── Fallback：parse_task_state 未识别到运行中任务时，扫 per_date 旧格式 ──
    if not running:
        pd_tasks = []
        for line in lines:
            m = _RE_PD_START.match(line)
            if m:
                pd_tasks.append({
                    "api_name":   m.group(2),
                    "start_time": m.group(1),
                    "total":      int(m.group(3)),
                    "biz_start":  "--",
                    "biz_end":    "--",
                })
            # 新增量格式也识别
            m2 = _RE_PERDATE_PLAN.search(line)
            if m2:
                api2 = m2.group(1)
                # 找已有 pd_task 更新，或新增
                existing = next((t for t in pd_tasks if t["api_name"] == api2), None)
                if existing:
                    existing["total"] = int(m2.group(2))
                else:
                    ts2 = line[:19]
                    pd_tasks.append({
                        "api_name": api2, "start_time": ts2,
                        "total": int(m2.group(2)),
                        "biz_start": "--", "biz_end": "--",
                    })
        if pd_tasks:
            # 最后一个 per_date 任务即当前运行中（尚未被新任务替代）
            last = pd_tasks[-1]
            running = [last]
            result["plan_total"] = last["total"]

    if not running:
        return result

    cur = running[0]
    result["current_api"]   = cur["api_name"]
    result["current_start"] = cur["start_time"]
    result["biz_range"]     = f"{cur.get('biz_start', '--')} → {cur.get('biz_end', '--')}"

    api = cur["api_name"]
    # 从整份日志找进度信息（只取最后一次出现）
    plan_total = result.get("plan_total", 0)
    done = written = 0
    is_percode = False
    for line in lines:
        m = _RE_PERDATE_PLAN.search(line)
        if m and m.group(1) == api:
            plan_total = int(m.group(2))
            done = int(m.group(2)) - int(m.group(4))   # 已入库不算本次进度

        m = _RE_PERDATE_PROG.search(line)
        if m and m.group(1) == api:
            done = int(m.group(2))
            plan_total = max(plan_total, int(m.group(3)))

        m = _RE_PERDATE_WRIT.search(line)
        if m and m.group(1) == api:
            written += int(m.group(3))

        # PER_CODE 策略
        m = _RE_PERCODE_PLAN.search(line)
        if m and m.group(1) == api:
            plan_total = int(m.group(2))
            is_percode = True

        m = _RE_PERCODE_PROG.search(line)
        if m and m.group(1) == api:
            done    = int(m.group(2))
            plan_total = max(plan_total, int(m.group(3)))
            written = int(m.group(4))   # PER_CODE 进度行直接带累计写入数

    result["plan_total"]    = plan_total
    result["done"]          = done
    result["written_today"] = written
    result["is_percode"]    = is_percode
    return result


# 日志解析模式
_RE_TASK_START = re.compile(
    r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \[INFO\].* - \[(\w+)\] 任务开始 业务期间=(\S+)→(\S+)'
)
_RE_TASK_DONE = re.compile(
    r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) \[(INFO|ERROR)\].* - \[(\w+)\] 任务(完成|失败) 耗时=([0-9.]+)s'
)


def parse_task_state(log_path: str, max_lines: int = 6000) -> list[dict]:
    """解析日志文件，返回任务列表（运行中 + 运行完成/失败）。
    返回列表箔1个元素是 task_id、api_name、status、
    start_time、end_time、duration、biz_start、biz_end。
    """
    try:
        with open(log_path) as f:
            lines = f.readlines()[-max_lines:]
    except FileNotFoundError:
        return []

    tasks: dict[str, dict] = {}    # api_name → 当前任务
    task_list: list[dict] = []
    counter: dict[str, int] = {}   # 每个接口累计任务次数（用于 ID）

    for line in lines:
        line = line.rstrip()
        m = _RE_TASK_START.match(line)
        if m:
            ts, api, biz_s, biz_e = m.groups()
            counter[api] = counter.get(api, 0) + 1
            task = {
                "task_id":    f"{api}-{counter[api]}",
                "api_name":   api,
                "status":     "🔄 运行中",
                "start_time": ts,
                "end_time":   "",
                "duration":   "",
                "biz_start":  biz_s.replace("增量", "--"),
                "biz_end":    biz_e,
                "rows":       "",
                "error":      "",
            }
            # 将上一次未完成的同名任务先抨进列表
            if api in tasks:
                tasks[api]["status"] = "⚠️ 未知"
                task_list.append(tasks[api])
            tasks[api] = task
            continue

        m = _RE_TASK_DONE.match(line)
        if m:
            ts, _level, api, result, elapsed = m.groups()
            if api in tasks:
                t = tasks.pop(api)
                t["status"]   = "✅ 成功" if result == "完成" else "❌ 失败"
                t["end_time"] = ts
                t["duration"] = f"{float(elapsed):.1f}s"
                task_list.append(t)
            continue

    # 剩余在 tasks 山中的 = 据日志尚未完成（运行中）
    for t in tasks.values():
        task_list.append(t)

    task_list.sort(key=lambda x: x["start_time"], reverse=True)
    return task_list


@st.cache_data(ttl=30)
def load_recent_tasks(limit: int = 300) -> pd.DataFrame:
    """从 DB 加载最近 N 条任务记录。"""
    df = _query(
        "SELECT id, api_name, pull_time AS start_time, "
        "  start_date AS biz_start, end_date AS biz_end, "
        "  status, rows_written, duration_sec, "
        "  LEFT(error_msg, 120) AS error_msg "
        "FROM ods_tushare_pull_log "
        "ORDER BY pull_time DESC LIMIT %s",
        (limit,),
    )
    return df if df is not None else pd.DataFrame()


def list_manual_logs() -> list[Path]:
    import glob
    files = sorted(glob.glob(LOG_MANUAL_GLOB), reverse=True)
    return [Path(f) for f in files[:10]]


def launch_pipeline(api_names: list[str], start: str, end: str,
                    force_full: bool, concurrency: int) -> tuple[int, str]:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_path = f"/tmp/sr_manual_{ts}.log"
    cmd = [
        "python3", "-m", "scripts.tushare_starrocks.main",
        "--start", start, "--end", end,
        "--concurrency", str(concurrency),
    ]
    if api_names:
        cmd += ["--api", ",".join(api_names)]
    if force_full:
        cmd += ["--force-full"]
    with open(log_path, "w") as logf:
        proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=logf, stderr=logf)
    return proc.pid, log_path


# ─────────────────────────────────────────────────────────────
# 侧边栏 — 补跑 Wizard
# ─────────────────────────────────────────────────────────────
def render_sidebar(stats_df: pd.DataFrame, latest_td: str) -> None:
    with st.sidebar:
        st.header("🔄 手动补跑")

        pid = get_pipeline_pid()
        if pid:
            st.warning(f"⏳ Pipeline 运行中 PID={pid}")
            if st.button("⏹ 停止", use_container_width=True):
                subprocess.run(["kill", str(pid)], check=False)
                st.toast("已发送终止信号")
                time.sleep(1)
                st.rerun()

        # Step 1 选择目标
        with st.expander("Step 1 ｜ 选择目标", expanded=True):
            mode = st.radio(
                "补跑模式",
                ["自定义", "补跑所有失败接口", "今日增量"],
                horizontal=True,
                label_visibility="collapsed",
            )

            if mode == "补跑所有失败接口" and not stats_df.empty:
                fail_apis = stats_df[stats_df["fail"] > 0]["api_name"].tolist()
                sel_apis = st.multiselect("失败接口（自动填入可删改）", CATALOG_NAMES,
                                          default=fail_apis, key="wiz_apis_fail")
                col1, col2 = st.columns(2)
                with col1:
                    start_d = st.date_input("起始", date(2015, 1, 1),
                                            min_value=date(2015, 1, 1),
                                            max_value=TODAY_DATE, key="wiz_s_fail")
                with col2:
                    end_d = st.date_input("截止", TODAY_DATE,
                                          min_value=date(2015, 1, 1),
                                          max_value=TODAY_DATE, key="wiz_e_fail")

            elif mode == "今日增量":
                sel_apis = []
                start_d = TODAY_DATE
                end_d   = TODAY_DATE
                st.info(f"将拉取所有接口 {TODAY_STR} 增量数据")

            else:  # 自定义
                sel_apis = st.multiselect("接口（空=全部接口）", CATALOG_NAMES,
                                          default=[], key="wiz_apis_custom")
                col1, col2 = st.columns(2)
                with col1:
                    start_d = st.date_input("起始", TODAY_DATE - timedelta(days=7),
                                            min_value=date(2015, 1, 1),
                                            max_value=TODAY_DATE, key="wiz_s_custom")
                with col2:
                    end_d = st.date_input("截止", TODAY_DATE,
                                          min_value=date(2015, 1, 1),
                                          max_value=TODAY_DATE, key="wiz_e_custom")

        # Step 2 参数确认
        with st.expander("Step 2 ｜ 参数确认"):
            concurrency = st.slider("并发接口数", 1, 4, 1, key="wiz_conc")
            force_full  = st.checkbox("强制全量重拉 (--force-full)", key="wiz_ff")
            if force_full:
                st.error("⚠️ 将删除日期范围内已有数据后重新写入")
            api_arg = ",".join(sel_apis) if sel_apis else "（全部接口）"
            cmd_preview = (
                f"python3 -m scripts.tushare_starrocks.main\n"
                f"  --start {start_d.strftime('%Y%m%d')}\n"
                f"  --end   {end_d.strftime('%Y%m%d')}\n"
                f"  --concurrency {concurrency}"
                + (f"\n  --api {api_arg}" if sel_apis else "")
                + ("\n  --force-full" if force_full else "")
            )
            st.code(cmd_preview, language="bash")

        # Step 3 执行
        with st.expander("Step 3 ｜ 执行", expanded=True):
            run_btn = st.button(
                "▶ 启动补跑", type="primary",
                disabled=bool(pid), use_container_width=True,
            )
            if run_btn:
                p_pid, p_log = launch_pipeline(
                    sel_apis,
                    start_d.strftime("%Y%m%d"),
                    end_d.strftime("%Y%m%d"),
                    force_full, concurrency,
                )
                st.session_state["last_manual_log"] = p_log
                st.success(f"已启动 PID={p_pid}")
                time.sleep(1)
                st.rerun()

            if "last_manual_log" in st.session_state:
                log_path = st.session_state["last_manual_log"]
                tail = read_log_tail(log_path, n=15)
                st.code(tail, language="text")

        # 任务历史
        st.divider()
        with st.expander("📋 手动补跑历史"):
            manual_logs = list_manual_logs()
            if not manual_logs:
                st.caption("暂无记录")
            for lp in manual_logs:
                try:
                    mtime = datetime.fromtimestamp(lp.stat().st_mtime).strftime("%m-%d %H:%M")
                except Exception:
                    mtime = "?"
                try:
                    with open(lp) as f:
                        first = f.readline().strip()[:70]
                except Exception:
                    first = lp.name
                st.caption(f"🕐 {mtime}  {first}")

        st.divider()
        if st.button("🔃 刷新全部数据", use_container_width=True):
            st.cache_data.clear()
            st.rerun()


# ─────────────────────────────────────────────────────────────
# Tab 1 — 总览
# ─────────────────────────────────────────────────────────────
def render_tab_overview(stats_df: pd.DataFrame, latest_td: str) -> None:
    # 建索引
    stat_map: dict[str, dict] = {}
    if not stats_df.empty:
        for _, row in stats_df.iterrows():
            stat_map[row["api_name"]] = row.to_dict()

    total_apis = len(CATALOG)
    _db_max = load_all_table_max_dates()
    synced  = sum(1 for spec in CATALOG
                  if classify_status(
                      _db_max.get(spec.name) or (
                          str((stat_map.get(spec.name) or {}).get("data_end", "") or "").replace("-", "") or None
                      ) if spec.date_field else None,
                      int((stat_map.get(spec.name) or {}).get("ok", 0)),
                      int((stat_map.get(spec.name) or {}).get("fail", 0)),
                      latest_td) == "✅ 已追平")
    no_fail = sum(1 for n in CATALOG_NAMES
                  if int((stat_map.get(n) or {}).get("fail", 0)) == 0
                  and int((stat_map.get(n) or {}).get("ok", 0)) > 0)

    pid        = get_pipeline_pid()
    today_rows = load_today_rows()
    disk_pct   = load_disk_pct()

    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("已追平 / 接口总数",
              f"{synced} / {total_apis}",
              delta=f"{synced / total_apis * 100:.0f}%",
              delta_color="normal")
    k2.metric("无失败记录接口",
              f"{no_fail} / {total_apis}",
              delta=f"{no_fail / total_apis * 100:.0f}%",
              delta_color="normal")
    k3.metric("今日写入行数", f"{today_rows:,}")
    if disk_pct is not None:
        dc = "inverse" if disk_pct >= 85 else ("off" if disk_pct >= 75 else "normal")
        k4.metric("SR 磁盘使用率", f"{disk_pct:.1f}%",
                  delta="⚠️ 告警" if disk_pct >= 75 else "正常",
                  delta_color=dc)
    else:
        k4.metric("SR 磁盘使用率", "N/A")
    k5.metric("Pipeline",
              "运行中 🟢" if pid else "空闲 ⚪",
              delta=f"PID={pid}" if pid else "",
              delta_color="off")

    # ── 实时进度面板（仅 pipeline 运行中时显示）─────────────────────────────
    if pid:
        active_log = get_active_log_path()
        prog = parse_live_progress(active_log)

        with st.container(border=True):
            ph1, ph2 = st.columns([3, 1])
            with ph1:
                api = prog["current_api"]
                if api:
                    label = API_LABELS.get(api, "")
                    st.markdown(
                        f"⏳ **正在同步：** `{api}`{'  ' + label if label else ''}"
                        f"　业务期间 `{prog['biz_range']}`"
                    )
                    # 磁盘阻塞告警
                    if prog["disk_blocking"]:
                        st.error(
                            f"🔴 **写入阻塞** — 磁盘 **{prog['disk_pct']:.1f}%** 已达阈值，"
                            f"等待释放（自 {prog['disk_block_since']}，"
                            f"最近告警 {prog['disk_last_warn']}）"
                        )
                    # 进度条（per_date 或 PER_CODE 通用）
                    total = prog["plan_total"]
                    done  = prog["done"]
                    if total > 0:
                        pct = done / total
                        unit = "支股票" if prog.get("is_percode") else "交易日"
                        label_mode = "PER_CODE" if prog.get("is_percode") else "per_date"
                        st.progress(pct, text=f"{label_mode} 进度：{done} / {total} {unit}（{pct*100:.1f}%）")
                    elif prog["current_start"]:
                        st.caption(f"开始时间 {prog['current_start']}（进度信息待写入日志）")
                else:
                    # 没找到当前接口，但可能有磁盘阻塞
                    if prog["disk_blocking"]:
                        st.error(
                            f"🔴 **写入阻塞** — 磁盘 **{prog['disk_pct']:.1f}%** 已达阈值，"
                            f"Pipeline 卡在等待磁盘释放（自 {prog['disk_block_since']}，"
                            f"最近告警 {prog['disk_last_warn']}）"
                        )
                    else:
                        st.markdown("⏳ **Pipeline 运行中**，等待第一个接口任务开始…")
            with ph2:
                # 已用时
                if prog["current_start"]:
                    try:
                        elapsed_s = int((datetime.now() -
                            datetime.strptime(prog["current_start"], "%Y-%m-%d %H:%M:%S")
                        ).total_seconds())
                        st.metric("已用时", f"{elapsed_s // 60}m {elapsed_s % 60}s")
                    except Exception:
                        pass
                # 实际写入行数：直接查数据库 COUNT(*)
                if prog["current_api"]:
                    _spec = CATALOG_MAP.get(prog["current_api"])
                    if _spec:
                        _biz = prog.get("biz_range", "")
                        _start, _end = (_biz.split(" → ") + ["", ""])[:2]
                        _cnt = load_table_count(
                            _spec.table,
                            _spec.date_field or "",
                            _start.strip(), _end.strip(),
                        )
                        st.metric("业务期间行数", f"{_cnt:,} 行")

            # 近几条已完成任务
            if prog["recent_done"]:
                done_rows = []
                for t in prog["recent_done"][:5]:
                    done_rows.append({
                        "接口":   t["api_name"],
                        "状态":   t["status"],
                        "耗时":   t["duration"],
                        "业务起始": t["biz_start"],
                        "业务截止": t["biz_end"],
                    })
                done_df = pd.DataFrame(done_rows)
                st.caption("本次 Pipeline 近期完成任务：")
                st.dataframe(done_df, use_container_width=True,
                             hide_index=True, height=min(38 + len(done_df) * 35, 220))

    st.divider()

    # 过滤器
    fc1, fc2, fc3 = st.columns([2, 2, 3])
    with fc1:
        cat_filter = st.multiselect(
            "按分类", list(CATEGORY_MAP.keys()), key="ov_cat",
            placeholder="全部分类",
        )
    with fc2:
        status_filter = st.multiselect(
            "按状态", STATUS_ICONS, key="ov_status",
            placeholder="全部状态",
        )
    with fc3:
        search = st.text_input("搜索接口名", placeholder="输入关键字...", key="ov_search")

    # 构建数据行
    db_counts = load_all_table_counts()
    db_max_dates = load_all_table_max_dates()
    rows = []
    for spec in sorted(CATALOG, key=lambda x: x.priority):
        row  = stat_map.get(spec.name)
        cat  = next((c for c, ns in CATEGORY_MAP.items() if spec.name in ns), "其他")
        ok   = int(row["ok"])   if row else 0
        fail = int(row["fail"]) if row else 0

        has_date = bool(spec.date_field)
        # 实际截止：优先用表内最大日期，没有则 fallback 到 pull_log
        real_end = db_max_dates.get(spec.name) if has_date else None
        log_end  = (str(row["data_end"]).replace("-", "") if row and row.get("data_end") else None) if has_date else None
        actual_end = real_end or log_end  # 表有数据用真实值，否则用日志值

        status = classify_status(actual_end, ok, fail, latest_td) if has_date else (
            "✅ 已追平" if ok > 0 else ("❌ 全失败" if fail > 0 else "⬜ 未运行")
        )

        if has_date:
            plan_start = spec.effective_history_start()
            plan_end   = TODAY_STR
        else:
            plan_start = "全量"
            plan_end   = "全量"

        rows.append({
            "分类":     cat,
            "接口":     spec.name,
            "中文名":   API_LABELS.get(spec.name, ""),
            "策略":     spec.strategy,
            "状态":     status,
            "计划起始": plan_start,
            "计划截止": plan_end,
            "实际起始": (str(row["data_start"])[:10].replace("-","") if row and row.get("data_start") else "") if has_date else "—",
            "实际截止": (actual_end or "") if has_date else "—",
            "滞后":     lag_label(actual_end, latest_td) if has_date else "—",
            "写入行数": db_counts.get(spec.name, 0),
            "成功":     ok,
            "失败":     fail,
            "最近写入": str(row["last_pull"])[:16] if row and row.get("last_pull") else "",
        })

    table_df = pd.DataFrame(rows)

    if cat_filter:
        table_df = table_df[table_df["分类"].isin(cat_filter)]
    if status_filter:
        table_df = table_df[table_df["状态"].isin(status_filter)]
    if search:
        table_df = table_df[table_df["接口"].str.contains(search, case=False, na=False)]

    # 颜色映射
    STATUS_BG = {
        "✅ 已追平":   "background-color:#d4edda;color:#155724",
        "🟡 近期滞后": "background-color:#fff3cd;color:#856404",
        "🔴 严重滞后": "background-color:#f8d7da;color:#721c24",
        "❌ 全失败":   "background-color:#f5c6cb;color:#721c24;font-weight:bold",
        "⬜ 未运行":   "background-color:#e2e3e5;color:#383d41",
    }

    def _style_row(row):  # type: ignore[override]
        styles = [""] * len(row)
        idx = row.index.tolist()
        status_val = row.get("状态", "")
        fail_val   = row.get("失败", 0)
        lag_val    = row.get("滞后", "")

        if "状态" in idx:
            styles[idx.index("状态")] = STATUS_BG.get(status_val, "")
        if "失败" in idx and isinstance(fail_val, (int, float)) and fail_val > 0:
            styles[idx.index("失败")] = "color:#dc3545;font-weight:bold"
        if "滞后" in idx and lag_val and lag_val not in ("0", "—"):
            try:
                n = int(str(lag_val).replace("+", "").replace("天", ""))
                styles[idx.index("滞后")] = (
                    "color:#721c24;font-weight:bold" if n > 5 else "color:#856404"
                )
            except ValueError:
                pass
        # 灰化"全量"计划单元格（无日期字段接口）
        for col in ("计划起始", "计划截止"):
            if col in idx and row.get(col) == "全量":
                styles[idx.index(col)] = "color:#aaa;font-style:italic"
        return styles

    styled = (
        table_df.style
        .apply(_style_row, axis=1)
        .format({"写入行数": "{:,}", "成功": "{:,}", "失败": "{:,}"})
    )
    st.dataframe(styled, use_container_width=True, height=480, hide_index=True)
    st.caption(
        f"显示 {len(table_df)} / {len(CATALOG)} 个接口  ｜  "
        f"最近交易日基准: {latest_td}"
    )

    st.divider()

    # 分类完成度
    st.subheader("📊 分类完成度")
    for cat_name, names in CATEGORY_MAP.items():
        in_catalog = [n for n in names if n in CATALOG_MAP]
        total = len(in_catalog)
        if total == 0:
            continue
        done = sum(1 for n in in_catalog
                   if classify_status(
                       (stat_map.get(n) or {}).get("data_end"),
                       int((stat_map.get(n) or {}).get("ok", 0)),
                       int((stat_map.get(n) or {}).get("fail", 0)),
                       latest_td) == "✅ 已追平")
        pct = done / total
        last_syncs = [
            str(stat_map[n]["last_pull"])[:16]
            for n in in_catalog
            if n in stat_map and stat_map[n].get("last_pull")
        ]
        last_sync = max(last_syncs) if last_syncs else "—"
        c_l, c_r = st.columns([4, 1])
        with c_l:
            st.markdown(f"**{cat_name}** `{done}/{total}` ({pct*100:.0f}%)")
            st.progress(pct)
        with c_r:
            st.caption(f"最近: {last_sync}")


# ─────────────────────────────────────────────────────────────
# Tab 2 — 接口详情
# ─────────────────────────────────────────────────────────────
def render_tab_detail() -> None:
    selected = st.selectbox(
        "选择接口",
        CATALOG_NAMES,
        format_func=lambda n: f"{n}  {API_LABELS.get(n, '')}".rstrip(),
        key="detail_api",
    )
    spec = CATALOG_MAP.get(selected)
    if not spec:
        return

    label = API_LABELS.get(selected, "")
    st.subheader(f"`{selected}`{'  ' + label if label else ''}")

    st.divider()
    c1, c2, c3, c4 = st.columns(4)
    c1.markdown(f"**表名**\n\n`{spec.table}`")
    c2.markdown(f"**策略**\n\n`{spec.strategy}`")
    c3.markdown(f"**日期字段**\n\n`{spec.date_field or '—'}`")
    c4.markdown(f"**历史起点** `{spec.history_start or '(全局默认)'}` ｜ 优先级 `{spec.priority}`")

    # 计划日期范围 vs 实际入库范围
    has_date = bool(spec.date_field)
    _all_stats = load_sync_stats()
    _api_row = (
        _all_stats[_all_stats["api_name"] == selected].iloc[0]
        if _all_stats is not None and not _all_stats.empty
           and selected in _all_stats["api_name"].values
        else None
    )

    d1, d2, d3, d4 = st.columns(4)
    if has_date:
        plan_start = spec.effective_history_start()
        plan_end   = TODAY_STR
        actual_start = str(_api_row["data_start"])[:10].replace("-", "") if _api_row is not None and _api_row.get("data_start") else "—"
        actual_end   = str(_api_row["data_end"])[:10].replace("-", "")   if _api_row is not None and _api_row.get("data_end")   else "—"
        d1.metric("计划起始", plan_start)
        d2.metric("计划截止", plan_end)
        d3.metric("实际起始", actual_start)
        if actual_end != "—":
            try:
                _lag = (datetime.strptime(plan_end, "%Y%m%d") -
                        datetime.strptime(actual_end, "%Y%m%d")).days
                _delta_str = f"滞后 {_lag}天" if _lag > 0 else "已追平"
                _delta_col  = "inverse" if _lag > 0 else "normal"
            except ValueError:
                _delta_str, _delta_col = None, "off"
        else:
            _delta_str, _delta_col = None, "off"
        d4.metric("实际截止", actual_end, delta=_delta_str, delta_color=_delta_col)
    else:
        last_pull = str(_api_row["last_pull"])[:16] if _api_row is not None and _api_row.get("last_pull") else "—"
        total_rows = int(_api_row["total_rows"]) if _api_row is not None and _api_row.get("total_rows") else 0
        d1.metric("同步方式", "全量覆盖")
        d2.metric("日期字段", "无（不按日期增量）")
        d3.metric("最近入库时间", last_pull)
        d4.metric("累计写入行数", f"{total_rows:,}")

    st.divider()

    t_hist, t_trend, t_err, t_gap = st.tabs(
        ["📅 运行历史", "📈 成功率趋势", "🔥 错误分析", "🔍 数据缺口"]
    )

    with t_hist:
        hist_df = load_api_history(selected)
        if hist_df.empty:
            st.info("暂无历史记录")
        else:
            def _hist_style(val):
                if val == "SUCCESS":
                    return "color:#155724;background-color:#d4edda"
                if val == "FAILED":
                    return "color:#721c24;background-color:#f5c6cb"
                return ""
            styled_h = hist_df.style.applymap(_hist_style, subset=["status"])
            st.dataframe(styled_h, use_container_width=True, height=420, hide_index=True)

    with t_trend:
        trend_df = load_api_daily_trend(selected)
        if trend_df.empty:
            st.info("暂无趋势数据")
        else:
            trend_df = trend_df.sort_values("day").copy()
            trend_df["day"] = trend_df["day"].astype(str)
            st.line_chart(
                trend_df.set_index("day")[["ok", "fail"]],
                use_container_width=True,
                color=["#28a745", "#dc3545"],
            )
            st.caption("近30天每日 成功/失败 笔数")

    with t_err:
        err_df = load_api_errors(selected)
        if err_df.empty:
            st.success("✅ 无失败记录")
        else:
            st.bar_chart(
                err_df.set_index("error")["cnt"],
                use_container_width=True,
                color="#dc3545",
            )
            st.dataframe(err_df, use_container_width=True, hide_index=True)

    with t_gap:
        if spec.strategy == "FULL_REFRESH":
            st.info("FULL_REFRESH 策略：每次全量拉取，不按日期增量，无需缺口检测。")
        elif spec.strategy == "PER_CODE":
            st.info("PER_CODE 策略：按股票代码拉取，缺口检测不适用。")
        else:
            with st.spinner("查询数据缺口（可能需要几秒）..."):
                gap_df = load_api_gaps(selected)
            if gap_df.empty:
                st.success("✅ 与 trade_cal 对比：无数据缺口！")
            else:
                st.warning(f"发现 {len(gap_df)} 个缺失交易日（最多显示200个）")
                st.dataframe(gap_df, use_container_width=True, height=280, hide_index=True)
                if st.button(f"🔄 补跑以上 {len(gap_df)} 个缺口日", key="btn_fill_gap"):
                    dates = sorted(str(d).replace("-", "") for d in gap_df["cal_date"].tolist())
                    if dates:
                        p_pid, p_log = launch_pipeline(
                            [selected], dates[0], dates[-1], False, 1
                        )
                        st.session_state["last_manual_log"] = p_log
                        st.success(f"已启动 PID={p_pid}，补跑 {dates[0]} ~ {dates[-1]}")


# ─────────────────────────────────────────────────────────────
# Tab 4 — 任务追踪
# ─────────────────────────────────────────────────────────────
def render_tab_tasks() -> None:
    pid = get_pipeline_pid()

    # 选择日志源
    manual_logs = list_manual_logs()
    log_options = ["日常 pipeline"] + [lp.name for lp in manual_logs]
    log_sel = st.radio("查看哪次任务", log_options, horizontal=True,
                       label_visibility="collapsed", key="task_log_sel")
    if log_sel == "日常 pipeline":
        log_path = LOG_DAILY
    else:
        idx = log_options.index(log_sel) - 1
        log_path = str(manual_logs[idx]) if 0 <= idx < len(manual_logs) else LOG_DAILY

    # 解析日志任务状态
    log_tasks = parse_task_state(log_path)

    # — 运行中任务 ———————————————————————————————
    running = [t for t in log_tasks if t["status"] == "🔄 运行中"]
    if running and pid:
        st.subheader("🔄 运行中")
        run_df = pd.DataFrame(running)[[
            "task_id", "api_name", "start_time", "biz_start", "biz_end"
        ]].rename(columns={
            "task_id": "ID", "api_name": "接口",
            "start_time": "开始时间",
            "biz_start": "业务起始", "biz_end": "业务截止",
        })
        # 计算已用时（直接拼字符串）
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        def _elapsed(start: str) -> str:
            try:
                s = datetime.strptime(start, "%Y-%m-%d %H:%M:%S")
                secs = int((datetime.now() - s).total_seconds())
                return f"{secs // 60}m {secs % 60}s"
            except Exception:
                return ""
        run_df["已运行"] = run_df["开始时间"].apply(_elapsed)

        def _run_style(val):
            return "background-color:#fff3cd;color:#856404" if val else ""

        st.dataframe(
            run_df.style.applymap(_run_style, subset=["已运行"]),
            use_container_width=True, hide_index=True, height=min(38 + len(run_df) * 35, 300),
        )
        st.divider()
    elif pid:
        st.info("⚠️ Pipeline 运行中，但尚未检测到任务开始日志（log_path 卡則取决于较新版本 pipeline）")

    # — 历史任务表（日志 + DB 合并）——————————————————
    st.subheader("📊 任务记录")

    # 过滤器
    fc1, fc2, fc3 = st.columns([2, 2, 3])
    with fc1:
        status_f = st.multiselect("状态", ["✅ 成功", "❌ 失败", "➡️ 跳过"], key="task_sf",
                                  placeholder="全部")
    with fc2:
        api_f = st.multiselect("接口", CATALOG_NAMES, key="task_af",
                               placeholder="全部")
    with fc3:
        kw_f = st.text_input("搜索接口名", placeholder="关键字...", key="task_kw")

    # 加载 DB 记录
    db_df = load_recent_tasks(300)
    if db_df.empty:
        st.info("暂无 DB 任务记录")
        return

    # 构建显示表
    disp = db_df.copy()
    # 计算 end_time
    def _end_time(row) -> str:
        try:
            if pd.notna(row["duration_sec"]) and row["duration_sec"] > 0:
                st_dt = pd.to_datetime(row["start_time"])
                et = st_dt + timedelta(seconds=float(row["duration_sec"]))
                return et.strftime("%Y-%m-%d %H:%M:%S")
        except Exception:
            pass
        return ""

    disp["end_time"]   = disp.apply(_end_time, axis=1)
    disp["duration"]   = disp["duration_sec"].apply(
        lambda v: f"{float(v):.1f}s" if pd.notna(v) and v > 0 else ""
    )
    disp["start_time"] = disp["start_time"].astype(str).str[:19]
    disp["biz_start"]  = disp["biz_start"].astype(str).str.replace("-", "", regex=False)
    disp["biz_end"]    = disp["biz_end"].astype(str).str.replace("-", "", regex=False)

    # 状态标准化
    status_map = {"SUCCESS": "✅ 成功", "FAILED": "❌ 失败", "SKIPPED": "➡️ 跳过"}
    disp["status"] = disp["status"].map(status_map).fillna(disp["status"])

    out = disp[["id", "api_name", "status", "start_time", "end_time",
                "duration", "biz_start", "biz_end", "rows_written", "error_msg"]].rename(columns={
        "id":           "ID",
        "api_name":     "接口",
        "status":       "状态",
        "start_time":   "开始时间",
        "end_time":     "结束时间",
        "duration":     "运行时长",
        "biz_start":    "业务起始",
        "biz_end":      "业务截止",
        "rows_written": "写入行数",
        "error_msg":    "错误信息",
    })

    # 应用过滤
    if status_f:
        out = out[out["状态"].isin(status_f)]
    if api_f:
        out = out[out["接口"].isin(api_f)]
    if kw_f:
        out = out[out["接口"].str.contains(kw_f, case=False, na=False)]

    def _style_status(val: str) -> str:
        if val == "✅ 成功":   return "color:#155724;background-color:#d4edda"
        if val == "❌ 失败":   return "color:#721c24;background-color:#f5c6cb;font-weight:bold"
        if val == "➡️ 跳过": return "color:#383d41;background-color:#e2e3e5"
        return ""

    styled = (
        out.style
        .applymap(_style_status, subset=["状态"])
        .format({"写入行数": lambda v: f"{int(v):,}" if pd.notna(v) and v != "" else ""})
    )
    st.dataframe(styled, use_container_width=True, height=520, hide_index=True)
    st.caption(f"显示 {len(out)} 条（最新300条数据库记录）")



# ─────────────────────────────────────────────────────────────
def render_tab_system() -> None:
    c_be, c_disk = st.columns([3, 1])

    with c_be:
        st.subheader("SR 集群节点 — SHOW BACKENDS")
        be_df = load_backends()
        if be_df.empty:
            st.error("无法查询 SHOW BACKENDS，请检查 SR 服务。")
        else:
            key_cols = [
                c for c in [
                    "BackendId", "IP", "Alive", "TabletNum",
                    "DataUsedCapacity", "AvailCapacity",
                    "TotalCapacity", "UsedPct", "Version",
                ]
                if c in be_df.columns
            ]
            st.dataframe(
                be_df[key_cols] if key_cols else be_df,
                use_container_width=True, hide_index=True,
            )

    with c_disk:
        st.subheader("磁盘水位")
        disk_pct = load_disk_pct()
        if disk_pct is not None:
            dc = "inverse" if disk_pct >= 85 else ("off" if disk_pct >= 75 else "normal")
            st.metric("使用率", f"{disk_pct:.1f}%",
                      delta="⚠️ 告警" if disk_pct >= 75 else "正常",
                      delta_color=dc)
            st.progress(min(disk_pct / 100, 1.0))
            if disk_pct >= 85:
                st.error("磁盘 >85%，触发写入限流！")
            elif disk_pct >= 75:
                st.warning("磁盘 >75%，接近告警阈值。")
        else:
            st.info("无法获取磁盘信息")

    st.divider()

    # 近7日失败原因
    st.subheader("近7日失败原因 TOP15")
    err_sum = load_recent_errors_summary(7)
    if err_sum.empty:
        st.success("近7日无失败记录 🎉")
    else:
        st.bar_chart(err_sum.set_index("error")["cnt"],
                     use_container_width=True, color="#dc3545")
        st.dataframe(err_sum, use_container_width=True, hide_index=True)

    st.divider()

    # Pipeline 日志
    st.subheader("Pipeline 日志")
    manual_logs = list_manual_logs()
    log_options = ["日常 pipeline"] + [lp.name for lp in manual_logs]
    log_sel = st.radio(
        "日志来源", log_options, horizontal=True,
        label_visibility="collapsed", key="sys_log_sel",
    )
    kw = st.text_input("关键字过滤", placeholder="如: FAILED / api_name",
                       key="sys_log_kw")

    if log_sel == "日常 pipeline":
        log_path = LOG_DAILY
    else:
        idx = log_options.index(log_sel) - 1
        log_path = str(manual_logs[idx]) if 0 <= idx < len(manual_logs) else LOG_DAILY

    raw = read_log_tail(log_path, n=60)
    if kw:
        filtered = [l for l in raw.splitlines() if kw.lower() in l.lower()]
        raw = "\n".join(filtered) if filtered else "（无匹配行）"

    st.code(raw, language="text")
    st.caption(f"来源: {log_path}")


# ─────────────────────────────────────────────────────────────
# 主入口
# ─────────────────────────────────────────────────────────────
def main() -> None:
    st.set_page_config(
        page_title="Tushare 同步看板",
        page_icon="📡",
        layout="wide",
        initial_sidebar_state="expanded",
    )

    # ── 过滤器 session_state 初始化（确保刷新后保留选中状态）───────────────
    # setdefault 只在 key 不存在时写入，已有值则原样保留
    st.session_state.setdefault("ov_cat", [])
    st.session_state.setdefault("ov_status", [])
    st.session_state.setdefault("ov_search", "")

    # SR 连接健康检查
    if not sr_ok():
        st.error(
            "⛔ StarRocks 连接失败（127.0.0.1:9030）— 数据暂不可用，请检查 SR 容器状态。"
        )

    title_col, btn_col = st.columns([8, 1])
    with title_col:
        st.title("📡 Tushare → StarRocks 同步看板")
    with btn_col:
        st.markdown("<div style='margin-top:18px'>", unsafe_allow_html=True)
        if st.button("🔃 刷新", use_container_width=True, help="清除缓存并重新加载所有数据"):
            st.cache_data.clear()
            st.rerun()
        st.markdown("</div>", unsafe_allow_html=True)

    # 核心数据加载
    latest_td = load_latest_trade_date()
    stats_df  = load_sync_stats()

    st.caption(
        f"📅 最近交易日基准: **{latest_td}**  ｜  "
        f"刷新时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
    )

    # 侧边栏
    render_sidebar(stats_df, latest_td)

    # 主 Tab
    tab1, tab2, tab3, tab4 = st.tabs(["📋 总览", "🔍 接口详情", "🖥 系统状态", "📅 任务追踪"])

    with tab1:
        render_tab_overview(stats_df, latest_td)

    with tab2:
        render_tab_detail()

    with tab3:
        render_tab_system()

    with tab4:
        render_tab_tasks()

if __name__ == "__main__":
    main()

