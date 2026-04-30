"""元数据表 ods_tushare_pull_log 的 DDL 与 CRUD。"""
from __future__ import annotations

import logging
import time
from datetime import datetime

import pymysql

logger = logging.getLogger(__name__)

_CREATE_LOG_TABLE = """
CREATE TABLE IF NOT EXISTS `ods_tushare_pull_log` (
  `id`           BIGINT        NOT NULL COMMENT '雪花ID',
  `api_name`     VARCHAR(64)   NOT NULL COMMENT 'Tushare 接口名',
  `pull_time`    DATETIME      NOT NULL COMMENT '本次拉取开始时间',
  `start_date`   VARCHAR(8)    COMMENT '本批起始日期 YYYYMMDD',
  `end_date`     VARCHAR(8)    COMMENT '本批结束日期 YYYYMMDD',
  `rows_fetched` INT           COMMENT 'API 返回行数',
  `rows_written` INT           COMMENT '实际写入 StarRocks 行数',
  `status`       VARCHAR(16)   COMMENT 'SUCCESS / FAILED / SKIPPED',
  `error_msg`    VARCHAR(2048) COMMENT '错误信息',
  `duration_sec` DOUBLE        COMMENT '耗时（秒）'
) DUPLICATE KEY(`id`)
DISTRIBUTED BY HASH(`id`) BUCKETS 4
PROPERTIES ("replication_num" = "1");
"""

_SNOWFLAKE_EPOCH = 1_700_000_000_000  # 自定义 epoch（毫秒）
_SEQ = 0
_SEQ_LOCK = None


def _next_id() -> int:
    """简单自增雪花 ID（单进程内唯一）。"""
    import threading
    global _SEQ, _SEQ_LOCK
    if _SEQ_LOCK is None:
        _SEQ_LOCK = threading.Lock()
    with _SEQ_LOCK:
        _SEQ = (_SEQ + 1) & 0xFFF
        ts_ms = int(time.time() * 1000) - _SNOWFLAKE_EPOCH
        return (ts_ms << 22) | (_SEQ & 0xFFF)


def ensure_log_table(conn: pymysql.Connection) -> None:
    """确保元数据表存在。"""
    with conn.cursor() as cur:
        cur.execute(_CREATE_LOG_TABLE)
    conn.commit()


def get_last_success_date(conn: pymysql.Connection, api_name: str) -> str | None:
    """
    返回该接口最后一次成功拉取的 end_date（YYYYMMDD），
    若无记录返回 None。
    """
    sql = """
        SELECT end_date
        FROM ods_tushare_pull_log
        WHERE api_name = %s AND status = 'SUCCESS'
        ORDER BY pull_time DESC
        LIMIT 1
    """
    with conn.cursor() as cur:
        cur.execute(sql, (api_name,))
        row = cur.fetchone()
    return str(row[0]) if row and row[0] else None


def get_ingested_dates(
    conn: pymysql.Connection,
    table: str,
    date_col: str,
    start: str,
    end: str,
) -> set[str]:
    """查询目标表中 [start, end] 范围内已有数据的日期集合（YYYYMMDD 格式）。

    用于 per_date 增量模式：只拉取目标表中尚无数据的交易日，
    自动跳过已入库日期，并能探测历史缺口。
    """
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT DISTINCT `{date_col}` FROM `{table}` "
                f"WHERE `{date_col}` >= %s AND `{date_col}` <= %s",
                (start, end),
            )
            rows = cur.fetchall()
        # 兼容 DATE 类型（2023-06-01）和 VARCHAR/CHAR（20230601）
        return {str(r[0]).replace("-", "") for r in rows if r[0]}
    except Exception as e:
        logger.warning("get_ingested_dates(%s) 失败，视为空集: %s", table, e)
        return set()


def insert_log(
    conn: pymysql.Connection,
    *,
    api_name: str,
    pull_time: datetime,
    start_date: str | None,
    end_date: str | None,
    rows_fetched: int,
    rows_written: int,
    status: str,
    error_msg: str = "",
    duration_sec: float,
) -> None:
    """写一条运行记录。"""
    sql = """
        INSERT INTO ods_tushare_pull_log
          (id, api_name, pull_time, start_date, end_date,
           rows_fetched, rows_written, status, error_msg, duration_sec)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    with conn.cursor() as cur:
        cur.execute(sql, (
            _next_id(),
            api_name,
            pull_time.strftime("%Y-%m-%d %H:%M:%S"),
            start_date,
            end_date,
            rows_fetched,
            rows_written,
            status,
            error_msg[:2048] if error_msg else "",
            round(duration_sec, 3),
        ))
    conn.commit()
