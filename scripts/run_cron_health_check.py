#!/usr/bin/env python3
"""Cron 任务运维健康检查。

用法：
  python3 scripts/run_cron_health_check.py              # 检查今天
  python3 scripts/run_cron_health_check.py 2026-04-22   # 检查指定日期

退出码：
  0  全部正常（OK / SKIP / NOT_SCHEDULED）
  1  至少一个任务 MISSED 或 FAILED
  2  配置/环境错误
"""
import os
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

# 确保时区一致（与 cron 脚本保持 Asia/Shanghai）
if not os.environ.get("TZ"):
    os.environ["TZ"] = "Asia/Shanghai"
    time.tzset()

# Python 3.6 兼容：不使用 from __future__ import annotations
from typing import Any

# ── 项目路径 ─────────────────────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parents[1]
CONFIG_FILE = ROOT / "config" / "cron_schedule.conf"
LOG_DIR = ROOT / "reports" / "quant_mvp" / "cron"

# ── 脚本名 → 日志文件前缀 映射 ──────────────────────────────────────────────
# 前缀对应 {prefix}_{YYYYMMDD}_{HHMMSS}.log 命名规则
SCRIPT_TO_PREFIX = {
    "run_daily_pipeline_cron.sh":   "pipeline",
    "run_intraday_cron.sh":         "intraday",
    "run_postmarket_cron.sh":       "postmarket",
    "run_weekly_check_cron.sh":     "weekly_check",
    "run_monthly_ab_cron.sh":       "monthly_ab",
    "run_log_cleanup_cron.sh":      "log_cleanup",
    "run_cron_health_check.sh":     "health_check",
    "run_copilot_analysis.sh":      "copilot_analysis",
    "ensure_webui_alive.sh":        None,   # 特殊：滚动日志
}


# ── cron 表达式字段解析（仅日级，不需精确分钟） ───────────────────────────────
def _field_matches(field: str, value: int) -> bool:
    """判断 cron 字段是否匹配给定数值。

    支持：* | */N | N | N-M | N,M,... 及其组合（如 1,3-5,7）。
    */N 在分/时字段表示"每 N 单位"，日级检查视为"每天均有可能"。
    """
    field = field.strip()
    if field == "*":
        return True
    # 逗号分隔：任一子项匹配即可
    if "," in field:
        return any(_field_matches(part, value) for part in field.split(","))
    if field.startswith("*/"):
        return True          # 每 N 分钟/小时，日级检查视为"每天"
    if "-" in field:
        parts = field.split("-", 1)
        try:
            return int(parts[0]) <= value <= int(parts[1])
        except ValueError:
            return False
    try:
        return int(field) == value
    except ValueError:
        return False


def should_fire_today(cron_expr: str, today: date) -> bool:
    """根据 cron 表达式判断今天是否应当触发。

    按照标准 cron 语义：
    - DOM 和 DOW 均非 * → 取 OR（任一满足即触发）
    - 只有一方非 * → 仅检查该字段
    - 月份字段也纳入检查
    """
    parts = cron_expr.split()
    if len(parts) < 5:
        return False
    _min, _hour, dom_field, month_field, dow_field = parts[:5]

    # 月份检查（1-12）
    if not _field_matches(month_field, today.month):
        return False

    # cron DOW 双格式兼容：
    #   标准 0-6（0=Sun），扩展 1-7（7=Sun），本项目用 1-5（Mon-Fri）
    dow_cron = today.isoweekday() % 7   # 0=Sun … 6=Sat
    dow_iso  = today.isoweekday()       # 1=Mon … 7=Sun
    dow_is_wildcard = dow_field == "*"
    dom_is_wildcard = dom_field == "*"

    dow_ok = _field_matches(dow_field, dow_iso) or _field_matches(dow_field, dow_cron)
    dom_ok = _field_matches(dom_field, today.day)

    # 标准 cron OR 语义：两者均受限时取 OR，否则取 AND
    if not dom_is_wildcard and not dow_is_wildcard:
        return dom_ok or dow_ok
    return dom_ok and dow_ok


def get_cron_hour(cron_expr: str) -> Optional[int]:
    """从 cron 表达式提取触发小时（纯数字时返回，否则 None）。"""
    parts = cron_expr.split()
    if len(parts) < 2:
        return None
    try:
        return int(parts[1])
    except ValueError:
        return None



def _extract_run_time(filename: str) -> str:
    """从 prefix_YYYYMMDD_HHMMSS.log 提取运行时间字符串 HH:MM:SS。"""
    m = re.search(r"_(\d{8})_(\d{6})\.", filename)
    if m:
        t = m.group(2)
        return f"{t[:2]}:{t[2:4]}:{t[4:]}"
    return "?"


def _parse_log(log_path: Path) -> Tuple[str, str]:
    """
    解析日志文件，返回 (status, detail)。
    status: OK / FAIL / SKIP / RUNNING
    """
    try:
        content = log_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "UNKNOWN", "cannot read log"

    lines = content.strip().splitlines()
    tail = "\n".join(lines[-10:])

    # 0. 含有 ERROR 且无 finished 行 → 直接判为 FAIL（如 token 缺失等启动错误）
    if re.search(r"\[ERROR\]", tail) and not re.search(r"finished\b.*status=", content):
        err_line = next((l for l in reversed(lines) if "[ERROR]" in l), "")
        reason = re.sub(r".*\[ERROR\]\s*", "", err_line).strip()[:60]
        return "FAIL", f"error: {reason}"

    # 1. 完成且状态=0
    if re.search(r"finished\b.*status=0", tail):
        return "OK", "status=0"

    # 2. 完成但状态非零
    m = re.search(r"finished\b.*status=(\d+)", tail)
    if m and m.group(1) != "0":
        return "FAIL", f"exit={m.group(1)}"

    # 3. SKIP（交易日守卫 / 非首个交易日 / 文件不新鲜）
    skip_line = next((l for l in lines if "[SKIP]" in l), None)
    if skip_line:
        reason = re.sub(r".*\[SKIP\]\s*", "", skip_line).strip()[:60]
        return "SKIP", reason

    # 4. 日志存在但没有结束行（崩溃 / 还在运行）
    return "RUNNING", "no finish line (still running or crashed?)"


def check_job(
    name: str,
    script: str,
    cron_expr: str,
    today: date,
) -> Dict[str, Any]:
    """
    检查单个 job，返回结果 dict：
      status: NOT_SCHEDULED / MISSED / OK / FAIL / SKIP / RUNNING / SPECIAL
      run_time: HH:MM:SS 或 None
      count: 今天运行次数
      detail: 说明文字
    """
    result = {
        "name": name,
        "script": script,
        "cron": cron_expr,
        "status": "NOT_SCHEDULED",
        "run_time": None,
        "count": 0,
        "detail": "",
    }

    # ── WebUI keepalive：检查 webui_keepalive.log 今天是否有写入 ──
    if script == "ensure_webui_alive.sh":
        log_file = LOG_DIR / "webui_keepalive.log"
        if log_file.exists():
            mtime = datetime.fromtimestamp(log_file.stat().st_mtime).date()
            if mtime == today:
                result.update(status="OK", detail="keepalive active today")
            else:
                # webui 一直在线时不写日志（正常），不报错
                result.update(status="OK", detail="webui up (no restart needed today)")
        else:
            result.update(status="OK", detail="keepalive log not yet created")
        return result

    # ── health_check 自引用：自身正在运行中，跳过自检 ───────────
    if script == "run_cron_health_check.sh":
        result.update(status="SKIP", detail="self-check skipped (currently running)")
        return result

    # ── 判断今天 cron 是否应触发 ──────────────────────────────────
    if not should_fire_today(cron_expr, today):
        result.update(status="NOT_SCHEDULED", detail="cron expr not due today")
        return result

    # ── 查找今天的时间戳日志 ──────────────────────────────────────
    prefix = SCRIPT_TO_PREFIX.get(script)
    if prefix is None:
        result.update(status="SPECIAL", detail="no per-run log (check manually)")
        return result

    today_str = today.strftime("%Y%m%d")
    logs = sorted(LOG_DIR.glob(f"{prefix}_{today_str}_*.log"))
    result["count"] = len(logs)

    if not logs:
        # 若触发时间尚未到（今天检查时该任务还未到预定时刻），显示 PENDING
        cron_hour = get_cron_hour(cron_expr)
        now_hour = datetime.now().hour
        if cron_hour is not None and now_hour < cron_hour:
            result.update(status="NOT_SCHEDULED", detail=f"scheduled at {cron_hour:02d}:xx, not yet due")
        else:
            result.update(status="MISSED", detail="no log found for today")
        return result

    # 取最近一次运行的日志
    latest_log = logs[-1]
    run_time = _extract_run_time(latest_log.name)
    status, detail = _parse_log(latest_log)
    result.update(status=status, run_time=run_time, detail=detail)

    # 对于一天跑多次的任务（intraday），如果有任一次 OK 则整体 OK
    if status != "OK" and len(logs) > 1:
        for log in logs:
            s, d = _parse_log(log)
            if s == "OK":
                result.update(status="OK", run_time=_extract_run_time(log.name), detail=d)
                break

    return result


# ── 配置文件解析 ──────────────────────────────────────────────────────────────
def _trim(s: str) -> str:
    return s.strip().rstrip("\r")


def load_config(config_path: Path) -> List[Dict[str, str]]:
    jobs = []
    for lineno, raw in enumerate(config_path.read_text(encoding="utf-8").splitlines(), 1):
        line = _trim(raw)
        if not line or line.startswith("#"):
            continue
        parts = [_trim(p) for p in line.split("|")]
        if len(parts) < 6:
            continue
        name, enabled, cron_expr, script, _logfile, desc = parts[:6]
        if not name or name.startswith("#"):
            continue
        if enabled != "true":
            continue
        jobs.append({
            "name": name,
            "script": script,
            "cron": cron_expr,
            "desc": desc,
        })
    return jobs


# ── 报告输出 ──────────────────────────────────────────────────────────────────
STATUS_ICON = {
    "OK":            "✅",
    "SKIP":          "⏭ ",
    "FAIL":          "❌",
    "MISSED":        "🔴",
    "RUNNING":       "🔄",
    "NOT_SCHEDULED": "──",
    "SPECIAL":       "ℹ️ ",
    "UNKNOWN":       "❓",
}


def print_report(results: List[Dict[str, Any]], today: date) -> None:
    width = 90
    print("=" * width)
    print(f"  Cron 任务健康检查报告  {today}  ({datetime.now().strftime('%H:%M:%S')})")
    print("=" * width)
    print(f"  {'任务名称':<20} {'状态':<8} {'运行时间':<10} {'次数':<5} 说明")
    print("  " + "-" * (width - 2))

    for r in results:
        icon  = STATUS_ICON.get(r["status"], "?")
        rtime = r["run_time"] or "      "
        count = str(r["count"]) if r["count"] else " "
        print(f"  {r['name']:<20} {icon} {r['status']:<7} {rtime:<10} {count:<5} {r['detail']}")

    print("  " + "-" * (width - 2))

    # 汇总
    total = len(results)
    ok    = sum(1 for r in results if r["status"] in ("OK", "SKIP"))
    fail  = sum(1 for r in results if r["status"] in ("FAIL", "MISSED", "RUNNING"))
    skip  = sum(1 for r in results if r["status"] == "NOT_SCHEDULED")
    print(f"  汇总：共 {total} 个任务  |  ✅ 正常 {ok}  |  ❌ 异常 {fail}  |  ── 未排期 {skip}")
    print("=" * width)


# ── 主入口 ────────────────────────────────────────────────────────────────────
def main() -> int:
    # 解析日期参数
    if len(sys.argv) >= 2:
        try:
            today = datetime.strptime(sys.argv[1], "%Y-%m-%d").date()
        except ValueError:
            print(f"[ERROR] invalid date: {sys.argv[1]}", file=sys.stderr)
            return 2
    else:
        today = date.today()

    if not CONFIG_FILE.exists():
        print(f"[ERROR] config not found: {CONFIG_FILE}", file=sys.stderr)
        return 2

    if not LOG_DIR.exists():
        print(f"[WARN] log dir not found: {LOG_DIR} — no jobs have run yet", file=sys.stderr)

    jobs = load_config(CONFIG_FILE)
    if not jobs:
        print("[WARN] no enabled jobs found in config", file=sys.stderr)
        return 0

    results = [check_job(j["name"], j["script"], j["cron"], today) for j in jobs]

    print_report(results, today)

    # 异常判断
    problems = [r for r in results if r["status"] in ("FAIL", "MISSED", "RUNNING")]
    if problems:
        print("\n[ALERT] 异常任务：")
        for r in problems:
            print(f"  ❌ {r['name']}: {r['detail']}")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
