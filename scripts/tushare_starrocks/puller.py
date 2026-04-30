"""单接口拉取逻辑（puller）。

支持三种策略：
  FULL_REFRESH        — 全量拉取，TRUNCATE 后写入
  INCREMENTAL_DAILY   — 按 date_field 分 batch_days 天批次增量写入
  per_date=True       — INCREMENTAL_DAILY + 逐交易日拉取（避免 6000 行限制）
"""
from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta

import pandas as pd

from . import config as cfg
from .api_catalog import ApiSpec
from .meta import get_ingested_dates, get_last_success_date, insert_log
from .schema import sync_schema
from .store import write_df
from .token_pool import get_pool

logger = logging.getLogger(__name__)

_TODAY = datetime.now().strftime("%Y%m%d")


def _date_segments(start: str, end: str, batch_days: int) -> list[tuple[str, str]]:
    """将 [start, end] 切分成 batch_days 天的批次列表。"""
    fmt = "%Y%m%d"
    cur = datetime.strptime(start, fmt)
    stop = datetime.strptime(end, fmt)
    segments: list[tuple[str, str]] = []
    while cur <= stop:
        seg_end = min(cur + timedelta(days=batch_days - 1), stop)
        segments.append((cur.strftime(fmt), seg_end.strftime(fmt)))
        cur = seg_end + timedelta(days=1)
    return segments


def _get_trade_dates(conn, start: str, end: str) -> list[str]:
    """从 StarRocks trade_cal 表获取 [start, end] 内的交易日列表。"""
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT cal_date FROM ods_tushare_trade_cal "
                "WHERE is_open=1 AND exchange='SSE' "
                "  AND cal_date >= %s AND cal_date <= %s "
                "ORDER BY cal_date",
                (start, end),
            )
            rows = cur.fetchall()
        return [str(r[0]) for r in rows]
    except Exception as e:
        logger.warning("trade_cal 查询失败，降级为日期范围拉取: %s", e)
        return []


def pull_one(
    spec: ApiSpec,
    conn,
    *,
    today: str | None = None,
    force_start: str | None = None,
    force_end: str | None = None,
    force_full: bool = False,
) -> None:
    """拉取单个接口数据并写入 StarRocks。"""
    today = today or _TODAY
    pool = get_pool()

    # ── FULL_REFRESH ─────────────────────────────────────────────────────────
    if spec.strategy == "FULL_REFRESH":
        _pull_full_refresh(spec, conn, pool, today)
        return

    # ── PER_CODE：逐股票拉取（财务报表等强制要求 ts_code 的接口）────────────
    if spec.strategy == "PER_CODE":
        history_start = force_start or spec.effective_history_start()
        end_date = force_end or today
        _pull_per_code(spec, conn, pool, history_start, end_date, force_full)
        return

    # ── INCREMENTAL_DAILY ────────────────────────────────────────────────────
    history_start = force_start or spec.effective_history_start()
    end_date = force_end or today

    # ── per_date：直接基于目标表实际数据探测缺口（跳过 pull_log 判断）────────
    # pull_log 可能含有 rows_written=0 的伪 SUCCESS 记录，不可信；
    # 缺口检测查实际表，是唯一可信的增量判断依据。
    if spec.per_date:
        scan_start = force_start or history_start
        all_trade_dates = _get_trade_dates(conn, scan_start, end_date)
        if not all_trade_dates:
            logger.warning("[%s] 无法获取交易日历，降级为批次策略", spec.name)
        else:
            if force_full:
                missing_dates = all_trade_dates
                logger.info("[%s] per_date 全量模式，共 %d 个交易日",
                            spec.name, len(missing_dates))
            else:
                ingested = get_ingested_dates(
                    conn, spec.table, spec.date_field, scan_start, end_date
                )
                missing_dates = [td for td in all_trade_dates if td not in ingested]
                logger.info(
                    "[%s] per_date 缺口检测：共 %d 交易日，已入库 %d，待拉取 %d",
                    spec.name, len(all_trade_dates), len(ingested), len(missing_dates),
                )
            if not missing_dates:
                logger.info("[%s] 已是最新，跳过", spec.name)
                return
            concurrency = cfg.PER_DATE_CONCURRENCY
            if concurrency <= 1:
                for td in missing_dates:
                    result = _pull_single_date(spec, conn, pool, td)
                    if result == "permission":
                        logger.warning("[%s] 权限不足，停止后续 per_date 拉取", spec.name)
                        break
            else:
                _pull_per_date_concurrent(spec, pool, missing_dates, concurrency)
            return

    # ── 普通分批策略（非 per_date 接口）──────────────────────────────────────
    if force_full:
        start_date = history_start
    else:
        last_ok = get_last_success_date(conn, spec.name)
        if last_ok:
            last_dt = datetime.strptime(last_ok, "%Y%m%d") + timedelta(days=1)
            start_date = last_dt.strftime("%Y%m%d")
        else:
            start_date = history_start

    if start_date > end_date:
        logger.info("[%s] 已是最新，跳过", spec.name)
        return

    segments = _date_segments(start_date, end_date, spec.batch_days)
    logger.info("[%s] 开始拉取 %s → %s，共 %d 批", spec.name, start_date, end_date, len(segments))

    for seg_start, seg_end in segments:
        _pull_segment(spec, conn, pool, seg_start, seg_end, today)


# ── 私有辅助 ──────────────────────────────────────────────────────────────────

def _pull_per_date_concurrent(spec: ApiSpec, pool, trade_dates: list[str],
                               concurrency: int) -> None:
    """
    per_date 并发模式：每个工作线程独立拥有一个数据库连接。
    Token Pool 已内置限速，并发不会超过 RATE_LIMIT_PER_MIN。
    """
    from .store import connection_ctx

    def _worker(td: str) -> str:
        with connection_ctx() as conn:
            return _pull_single_date(spec, conn, pool, td)

    permission_hit = False
    with ThreadPoolExecutor(max_workers=concurrency) as executor:
        futures = {executor.submit(_worker, td): td for td in trade_dates}
        done = 0
        total = len(trade_dates)
        for fut in as_completed(futures):
            td = futures[fut]
            try:
                result = fut.result()
            except Exception as exc:
                logger.error("[%s] %s 并发工作异常: %s", spec.name, td, exc)
                result = "failed"
            done += 1
            if result == "permission":
                permission_hit = True
                for f in futures:
                    f.cancel()
                break
            if done % 100 == 0:
                logger.info("[%s] per_date 进度 %d/%d", spec.name, done, total)
    if permission_hit:
        logger.warning("[%s] 权限不足，已停止 per_date 并发拉取", spec.name)


_NETWORK_RETRY_MAX = 3       # 网络超时最大重试次数
_NETWORK_RETRY_WAIT = 30    # 每次重试前等待秒数


def _call_api(pool, spec: ApiSpec, **extra_kwargs) -> "pd.DataFrame | None":
    """向 token pool 申请令牌并调用 Tushare 接口，返回 DataFrame 或 None（权限不足）。"""
    network_retries = 0
    while True:
        entry = pool.acquire()
        if entry is None:
            raise RuntimeError("Token pool 已耗尽（所有 token 均不可用）")

        call_kwargs = {**spec.call_kwargs, **extra_kwargs}
        t0 = time.monotonic()
        try:
            df: pd.DataFrame = getattr(entry.pro, spec.name)(**call_kwargs)
            pool.on_success(entry)
            elapsed = time.monotonic() - t0
            logger.debug("[%s] API 调用成功 %.2fs，返回 %d 行", spec.name, elapsed, len(df) if df is not None else 0)
            return df
        except Exception as exc:
            action = pool.on_error(entry, exc)
            if action == "permission":
                logger.warning("[%s] 权限不足，跳过", spec.name)
                return None
            if action == "retry":
                logger.warning("[%s] 限速/token 故障，换 token 重试", spec.name)
                continue
            if action == "network_error":
                network_retries += 1
                if network_retries <= _NETWORK_RETRY_MAX:
                    logger.warning("[%s] 网络超时/连接失败（第 %d/%d 次重试），等待 %ds：%s",
                                   spec.name, network_retries, _NETWORK_RETRY_MAX,
                                   _NETWORK_RETRY_WAIT, exc)
                    time.sleep(_NETWORK_RETRY_WAIT)
                    continue
                logger.error("[%s] 网络错误已重试 %d 次，放弃：%s", spec.name, _NETWORK_RETRY_MAX, exc)
            # "raise" or network exhausted
            raise


def _pull_full_refresh(spec: ApiSpec, conn, pool, today: str) -> None:
    t0 = time.monotonic()
    try:
        df = _call_api(pool, spec)
    except Exception as exc:
        _log_failed(conn, spec, today, today, 0, 0, time.monotonic() - t0, str(exc))
        raise

    if df is None:
        _insert_log_safe(conn, api_name=spec.name, pull_time=_now(),
                        start_date=today, end_date=today,
                        rows_fetched=0, rows_written=0,
                        status="SKIPPED", error_msg="权限不足", duration_sec=0.0)
        return

    if df.empty:
        _insert_log_safe(conn, api_name=spec.name, pull_time=_now(),
                        start_date=today, end_date=today,
                        rows_fetched=0, rows_written=0,
                        status="SUCCESS", duration_sec=time.monotonic() - t0)
        return

    sync_schema(conn, spec.table, df)
    written = write_df(conn, spec.table, df, full_refresh=True)
    elapsed = time.monotonic() - t0
    _insert_log_safe(conn, api_name=spec.name, pull_time=_now(),
                    start_date=today, end_date=today,
                    rows_fetched=len(df), rows_written=written,
                    status="SUCCESS", duration_sec=elapsed)
    logger.info("[%s] FULL_REFRESH 完成：%d 行，耗时 %.1fs", spec.name, written, elapsed)


def _pull_segment(
    spec: ApiSpec,
    conn,
    pool,
    seg_start: str,
    seg_end: str,
    today: str,
) -> None:
    t0 = time.monotonic()
    try:
        df = _call_api(pool, spec,
                       **{f"start_{spec.date_field}": seg_start,
                          f"end_{spec.date_field}": seg_end})
    except Exception as exc:
        _log_failed(conn, spec, seg_start, seg_end, 0, 0, time.monotonic() - t0, str(exc))
        logger.error("[%s] 批次 %s~%s 拉取失败：%s", spec.name, seg_start, seg_end, exc)
        return   # 记录失败后继续下一批（不中断整个接口）

    if df is None:
        _insert_log_safe(conn, api_name=spec.name, pull_time=_now(),
                        start_date=seg_start, end_date=seg_end,
                        rows_fetched=0, rows_written=0,
                        status="SKIPPED", error_msg="权限不足", duration_sec=0.0)
        return

    if df.empty:
        _insert_log_safe(conn, api_name=spec.name, pull_time=_now(),
                        start_date=seg_start, end_date=seg_end,
                        rows_fetched=0, rows_written=0,
                        status="SUCCESS", duration_sec=time.monotonic() - t0)
        logger.debug("[%s] %s~%s 空数据，跳过写入", spec.name, seg_start, seg_end)
        return

    sync_schema(conn, spec.table, df)
    written = write_df(conn, spec.table, df,
                       date_col=spec.date_field,
                       start_date=seg_start,
                       end_date=seg_end)
    elapsed = time.monotonic() - t0
    _insert_log_safe(conn, api_name=spec.name, pull_time=_now(),
                    start_date=seg_start, end_date=seg_end,
                    rows_fetched=len(df), rows_written=written,
                    status="SUCCESS", duration_sec=elapsed)
    logger.info("[%s] %s~%s 写入 %d 行，耗时 %.1fs", spec.name, seg_start, seg_end, written, elapsed)


def _now():
    return datetime.now()


def _insert_log_safe(conn, *, api_name: str, pull_time, start_date: str | None, 
                     end_date: str | None, rows_fetched: int, rows_written: int, 
                     status: str, error_msg: str = "", duration_sec: float) -> None:
    """带重试和容错的日志写入，失败不中断任务。"""
    max_retries = 3
    for attempt in range(1, max_retries + 1):
        try:
            insert_log(conn, api_name=api_name, pull_time=pull_time,
                      start_date=start_date, end_date=end_date,
                      rows_fetched=rows_fetched, rows_written=rows_written,
                      status=status, error_msg=error_msg, duration_sec=duration_sec)
            return  # 成功则返回
        except Exception as e:
            if attempt < max_retries:
                logger.warning("[%s] insert_log 失败（尝试 %d/%d），1秒后重试：%s", 
                              api_name, attempt, max_retries, str(e)[:100])
                time.sleep(1)
            else:
                logger.error("[%s] insert_log 最终失败（已重试 %d 次），跳过日志记录但继续任务", 
                            api_name, max_retries)


def _log_failed(conn, spec, seg_start, seg_end, fetched, written, elapsed, err_msg):
    _insert_log_safe(conn, api_name=spec.name, pull_time=_now(),
                    start_date=seg_start, end_date=seg_end,
                    rows_fetched=fetched, rows_written=written,
                    status="FAILED", error_msg=err_msg[:500], duration_sec=elapsed)


def _pull_single_date(spec: ApiSpec, conn, pool, trade_date: str) -> str:
    """per_date 策略：拉取单个交易日的全市场数据。"""
    t0 = time.monotonic()
    try:
        df = _call_api(pool, spec, **{spec.date_field: trade_date})
    except Exception as exc:
        _log_failed(conn, spec, trade_date, trade_date, 0, 0, time.monotonic() - t0, str(exc))
        logger.error("[%s] %s 拉取失败：%s", spec.name, trade_date, exc)
        return "failed"

    if df is None:
        _insert_log_safe(conn, api_name=spec.name, pull_time=_now(),
                        start_date=trade_date, end_date=trade_date,
                        rows_fetched=0, rows_written=0,
                        status="SKIPPED", error_msg="权限不足", duration_sec=0.0)
        return "permission"

    if df.empty:
        _insert_log_safe(conn, api_name=spec.name, pull_time=_now(),
                        start_date=trade_date, end_date=trade_date,
                        rows_fetched=0, rows_written=0,
                        status="SUCCESS", duration_sec=time.monotonic() - t0)
        return "empty"

    sync_schema(conn, spec.table, df)
    written = write_df(conn, spec.table, df,
                       date_col=spec.date_field,
                       start_date=trade_date,
                       end_date=trade_date)
    elapsed = time.monotonic() - t0
    _insert_log_safe(conn, api_name=spec.name, pull_time=_now(),
                    start_date=trade_date, end_date=trade_date,
                    rows_fetched=len(df), rows_written=written,
                    status="SUCCESS", duration_sec=elapsed)
    logger.debug("[%s] %s 写入 %d 行，耗时 %.1fs", spec.name, trade_date, written, elapsed)
    return "success"


# ── PER_CODE 策略 ─────────────────────────────────────────────────────────────

def _get_all_ts_codes(conn) -> list[str]:
    """从 ods_tushare_stock_basic 获取全部 ts_code。"""
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT ts_code FROM ods_tushare_stock_basic ORDER BY ts_code")
            rows = cur.fetchall()
        return [str(r[0]) for r in rows if r[0] is not None and str(r[0]).strip()]
    except Exception as e:
        logger.error("获取 ts_code 列表失败: %s", e)
        return []


def _pull_per_code(
    spec: ApiSpec,
    conn,
    pool,
    start_date: str,
    end_date: str,
    force_full: bool,
) -> None:
    """PER_CODE 策略：遍历每支股票，用 ts_code + 日期范围拉取。
    写入时使用 ts_code + date_field 范围去重（DELETE + INSERT）。
    进度通过 pull_log 的 start_date 字段跟踪（记录最新已完成的 ts_code 截止日期）。
    """
    ts_codes = _get_all_ts_codes(conn)
    if not ts_codes:
        logger.error("[%s] PER_CODE 策略无法获取股票列表，跳过", spec.name)
        return

    logger.info("[%s] PER_CODE 策略，共 %d 支股票，日期 %s → %s",
                spec.name, len(ts_codes), start_date, end_date)

    schema_synced = False   # 仅首次同步 schema
    total_fetched = total_written = 0
    failed_codes: list[str] = []

    for i, ts_code in enumerate(ts_codes, 1):
        if not force_full:
            # 检查该 ts_code 是否已拉取到 end_date
            # pull_log 用 error_msg 存储: "ts_code=XXXXXX"，skip 已完成的
            pass  # 简化：每次全量跑（依靠 DELETE+INSERT 幂等）

        t0 = time.monotonic()
        try:
            date_kwargs = {} if spec.no_call_date else {
                f"start_{spec.date_field}": start_date,
                f"end_{spec.date_field}": end_date,
            }
            df = _call_api(pool, spec, ts_code=ts_code, **date_kwargs)
        except Exception as exc:
            failed_codes.append(ts_code)
            logger.warning("[%s] %s 拉取失败：%s", spec.name, ts_code, exc)
            continue

        if df is None:
            _insert_log_safe(conn, api_name=spec.name, pull_time=_now(),
                            start_date=start_date, end_date=end_date,
                            rows_fetched=0, rows_written=0,
                            status="SKIPPED", error_msg="权限不足", duration_sec=0.0)
            return  # 权限不足则整个接口跳过

        if df.empty:
            continue

        if not schema_synced:
            sync_schema(conn, spec.table, df)
            schema_synced = True

        # Some PER_CODE APIs return a different date column than spec.date_field
        # (e.g. fina_mainbz has end_date but no ann_date). Fallback to a real
        # column present in the returned dataframe to keep idempotent delete+insert.
        date_col = spec.date_field if spec.date_field in df.columns else None
        if date_col is None:
            for candidate in ("ann_date", "end_date", "trade_date", "date"):
                if candidate in df.columns:
                    date_col = candidate
                    break
        if date_col != spec.date_field:
            logger.warning("[%s] date_col 回退：spec=%s -> actual=%s",
                           spec.name, spec.date_field, date_col)

        written = write_df(conn, spec.table, df,
                           date_col=date_col,
                           start_date=start_date,
                           end_date=end_date,
                           label_key=ts_code)
        total_fetched += len(df)
        total_written += written

        if i % 100 == 0 or i == len(ts_codes):
            logger.info("[%s] PER_CODE 进度 %d/%d 股，累计写入 %d 行",
                        spec.name, i, len(ts_codes), total_written)

    elapsed_total = 0.0  # 累加在上面已隐含
    status = "FAILED" if failed_codes and total_written == 0 else "SUCCESS"
    err_msg = f"失败股票数: {len(failed_codes)}" if failed_codes else None
    _insert_log_safe(conn, api_name=spec.name, pull_time=_now(),
                    start_date=start_date, end_date=end_date,
                    rows_fetched=total_fetched, rows_written=total_written,
                    status=status, error_msg=err_msg or "", duration_sec=0.0)
    logger.info("[%s] PER_CODE 完成：%d 行，%d 支失败", spec.name, total_written, len(failed_codes))
