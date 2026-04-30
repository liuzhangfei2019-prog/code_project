"""StarRocks 连接管理 + 数据写入（Stream Load HTTP + pymysql fallback）。"""
from __future__ import annotations

import hashlib
import logging
import threading
import time
from contextlib import contextmanager
from typing import Generator

import pandas as pd
import pymysql
import requests

from . import config as cfg

logger = logging.getLogger(__name__)

# ── 进程级 BE URL 缓存（消除每次 Stream Load 的探测请求）────────────────────
_be_url_cache: str | None = None
_be_url_lock = threading.Lock()

# ── 磁盘检查 TTL（60s 内最多检查一次 SHOW BACKENDS）───────────────────────
_disk_last_check: float = 0.0
_DISK_CHECK_INTERVAL = 60.0
_disk_lock = threading.Lock()


# ──────────────────────────────────────────────
# 连接管理
# ──────────────────────────────────────────────

def get_connection() -> pymysql.Connection:
    """获取 pymysql 连接（用于 DDL / 元数据 / DELETE）。"""
    return pymysql.connect(
        host=cfg.SR_HOST,
        port=cfg.SR_PORT,
        user=cfg.SR_USER,
        password=cfg.SR_PASSWORD,
        database=cfg.SR_DATABASE,
        charset="utf8mb4",
        autocommit=False,
        connect_timeout=30,
        read_timeout=120,   # INSERT 最多等 120s，防止无限挂死
        write_timeout=120,
    )


@contextmanager
def connection_ctx() -> Generator[pymysql.Connection, None, None]:
    conn = get_connection()
    try:
        yield conn
    finally:
        try:
            conn.close()
        except Exception:
            pass


# ──────────────────────────────────────────────
# 写入：Stream Load（优先）
# ──────────────────────────────────────────────

def _clean_df(df: pd.DataFrame) -> pd.DataFrame:
    """将 NaN/Inf 替换为 None（JSON null），避免写入类型错误。"""
    # 避免修改原始 DataFrame
    df = df.copy()
    for col in df.columns:
        if df[col].dtype.kind in ("f",):  # float 列
            df[col] = df[col].where(df[col].notna() & ~df[col].isin([float("inf"), float("-inf")]), other=None)
    return df


def _make_label(table: str, chunk_key: str) -> str:
    """生成确定性 Stream Load label。相同参数 → 相同 label，保证重试幂等。"""
    h = hashlib.md5(f"{table}_{chunk_key}".encode()).hexdigest()[:16]
    # label 最大 128 字符，只允许字母/数字/-/_
    return f"py_{table[:28]}_{h}"


_DISK_WAIT_INTERVAL = 30       # 每轮等待秒数
_DISK_WAIT_MAX     = 3600      # 最多等待 1 小时后强制放行（防止永久阻塞）


def _check_disk_before_write(conn: pymysql.Connection) -> None:
    """写入前检查 BE 磁盘水位，60s 内最多查询一次；超阈值循环等待直到降下来。"""
    global _disk_last_check
    # 快速路径：TTL 未到，直接跳过
    if time.monotonic() - _disk_last_check < _DISK_CHECK_INTERVAL:
        return
    with _disk_lock:
        # double-check
        if time.monotonic() - _disk_last_check < _DISK_CHECK_INTERVAL:
            return
        threshold = int(cfg.SR_DISK_WARN_PCT)
        deadline  = time.monotonic() + _DISK_WAIT_MAX
        try:
            while True:
                with conn.cursor() as cur:
                    cur.execute("SHOW BACKENDS")
                    cols = [d[0] for d in cur.description]
                    rows = cur.fetchall()
                pct_idx = cols.index("UsedPct") if "UsedPct" in cols else None
                if pct_idx is None:
                    break   # 字段不存在，跳过检查
                max_pct = max(
                    float(str(row[pct_idx]).strip().replace("%", "").split()[0])
                    for row in rows
                ) if rows else 0.0
                if max_pct < threshold:
                    break   # 磁盘已释放，继续写入
                if time.monotonic() >= deadline:
                    logger.warning("BE 磁盘使用率 %.1f%% 持续超阈值，已等待 %ds，强制放行",
                                   max_pct, _DISK_WAIT_MAX)
                    break
                logger.warning(
                    "BE 磁盘使用率 %.1f%% >= %d%%，等待 %ds 再写入",
                    max_pct, threshold, _DISK_WAIT_INTERVAL,
                )
                time.sleep(_DISK_WAIT_INTERVAL)
                _disk_last_check = time.monotonic()  # 重置 TTL，连续等待不被外部跳过
        except Exception as exc:
            logger.debug("磁盘水位检查失败（不阻断写入）: %s", exc)
        finally:
            _disk_last_check = time.monotonic()


def _stream_load(table: str, df: pd.DataFrame, *, label: str | None = None) -> int:
    """
    使用 StarRocks Stream Load 写入 DataFrame（JSON Lines 格式）。
    返回实际写入行数。
    - label 传入确定性值时，重试找到已成功的同名任务直接返回，避免 already_exists 冲突。
    StarRocks FE 会把 PUT 307 重定向到 BE，requests 默认在跨主机重定向时
    会丢弃 Authorization 头；使用自定义 Session + allow_redirects=False 先
    获取 BE 地址，再直接 PUT 到 BE，确保鉴权头全程存在。
    """
    fe_url = (
        f"http://{cfg.SR_HOST}:{cfg.SR_HTTP_PORT}"
        f"/api/{cfg.SR_DATABASE}/{table}/_stream_load"
    )

    df = _clean_df(df)
    # JSON Lines 格式：每行一个 JSON 对象，StarRocks 原生支持，null 无歧义
    json_data = df.to_json(orient="records", lines=True,
                           date_format="iso", force_ascii=False)
    payload = json_data.encode("utf-8")

    headers = {
        "Expect": "100-continue",
        "format": "json",
        "strip_outer_array": "false",
        "jsonpaths": "[" + ",".join(f'"$.{c}"' for c in df.columns) + "]",
        "columns": ",".join(f"`{c}`" for c in df.columns),
        "max_filter_ratio": "1.0",
        "strict_mode": "false",
    }
    if label:
        headers["label"] = label

    session = requests.Session()
    session.auth = (cfg.SR_USER, cfg.SR_PASSWORD)

    # 获取 BE 地址（进程内缓存，避免每次发空包探测）
    global _be_url_cache
    if _be_url_cache is None:
        with _be_url_lock:
            if _be_url_cache is None:
                probe = session.put(fe_url, data=b"", headers=headers,
                                    allow_redirects=False, timeout=10)
                _be_url_cache = (
                    probe.headers.get("Location", fe_url)
                    if probe.status_code == 307
                    else fe_url
                )
                logger.info("Stream Load BE URL 已缓存: %s", _be_url_cache)
    be_url = _be_url_cache

    # 直接 PUT 到 BE（携带完整数据 + auth）
    resp = session.put(be_url, data=payload, headers=headers,
                       allow_redirects=False, timeout=300)
    resp.raise_for_status()
    result = resp.json()

    status = result.get("Status", "")
    if status not in ("Success", "Publish Timeout"):
        msg = result.get("Message", "")
        # 幂等处理：同一 label 上次已成功（重试场景），直接视为成功
        existing_status = result.get("ExistingJobStatus", "")
        if existing_status in ("FINISHED",) or "Label already exists" in msg:
            loaded = int(result.get("NumberLoadedRows", 0))
            logger.info(
                "Stream Load label=%s 上次已成功(幂等重试)，loaded=%d: %s",
                label, loaded, msg,
            )
            return loaded
        if label and "has already been used" in msg:
            # label 被取消的旧事务占用，换新 label 重试一次
            new_label = label + "_r" + str(int(time.time()))[-6:]
            logger.warning("Stream Load label=%s 被旧事务占用，换新 label=%s 重试", label, new_label)
            return _stream_load(table, df, label=new_label)
        raise RuntimeError(
            f"Stream Load 失败: {msg} | {result}"
        )

    loaded = int(result.get("NumberLoadedRows", len(df)))
    logger.debug("Stream Load %s: loaded=%d, filtered=%d",
                 table, loaded, result.get("NumberFilteredRows", 0))
    return loaded


# ──────────────────────────────────────────────
# 核心写入函数（删后插，幂等）
# ──────────────────────────────────────────────

def write_df(
    conn: pymysql.Connection,
    table: str,
    df: pd.DataFrame,
    *,
    date_col: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    full_refresh: bool = False,
    label_key: str | None = None,
) -> int:
    """
    将 DataFrame 写入 StarRocks，幂等。

    - full_refresh=True：TRUNCATE 整表后写入
    - 否则：DELETE 日期范围 [start_date, end_date] 后写入
    返回写入行数。
    """
    if df.empty:
        return 0

    # 1. 清理旧数据
    with conn.cursor() as cur:
        if full_refresh:
            cur.execute(f"TRUNCATE TABLE `{table}`")
            logger.debug("TRUNCATE %s", table)
        elif date_col and start_date and end_date:
            cur.execute(
                f"DELETE FROM `{table}` WHERE `{date_col}` >= %s AND `{date_col}` <= %s",
                (start_date, end_date),
            )
            logger.debug("DELETE %s WHERE %s BETWEEN %s AND %s",
                         table, date_col, start_date, end_date)
    conn.commit()

    # 2. 写入前检查磁盘水位
    _check_disk_before_write(conn)

    # 3. 写入（按 chunk 分批 Stream Load）
    total_written = 0
    chunk = cfg.STREAM_LOAD_CHUNK
    # chunk_key 基础：table + 日期范围 + label_key（如 ts_code，保证多股 PER_CODE 写入时 label 不重复）
    chunk_key_base = f"{start_date or 'na'}_{end_date or 'na'}{('_' + label_key) if label_key else ''}"
    for i in range(0, len(df), chunk):
        sub = df.iloc[i: i + chunk]
        chunk_idx = i // chunk
        chunk_label = _make_label(table, f"{chunk_key_base}_{chunk_idx}")
        try:
            n = _stream_load(table, sub, label=chunk_label)
        except Exception as exc:
            # Stream Load 失败降级到 pymysql INSERT
            logger.warning("Stream Load 失败，降级到 INSERT: %s", exc)
            n = _insert_batch(conn, table, sub)
        total_written += n
        if len(df) > chunk:
            logger.debug("%s: 已写 %d/%d 行", table, total_written, len(df))

    return total_written


def _insert_batch(conn: pymysql.Connection, table: str, df: pd.DataFrame) -> int:
    """pymysql 批量 INSERT（Stream Load 的 fallback）。"""
    if df.empty:
        return 0

    df = _clean_df(df)
    cols = ", ".join(f"`{c}`" for c in df.columns)
    placeholders = ", ".join(["%s"] * len(df.columns))
    sql = f"INSERT INTO `{table}` ({cols}) VALUES ({placeholders})"

    # 将 NaN / Inf 转为 None → SQL NULL
    records = [
        tuple(None if (isinstance(v, float) and (v != v or abs(v) == float("inf"))) else v
              for v in row)
        for row in df.itertuples(index=False, name=None)
    ]

    BATCH = 2000
    written = 0
    with conn.cursor() as cur:
        # 关闭 strict 模式，允许类型自动转换（避免 '' -> INT 报错）
        cur.execute("SET enable_insert_strict = false")
        for i in range(0, len(records), BATCH):
            cur.executemany(sql, records[i: i + BATCH])
            written += cur.rowcount
    conn.commit()
    return written
