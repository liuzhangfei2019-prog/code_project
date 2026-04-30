"""StarRocks DDL 推断：DataFrame → DUPLICATE KEY 建表语句，支持加列。"""
from __future__ import annotations

import logging
import re

import pandas as pd
import pymysql

logger = logging.getLogger(__name__)

# pandas dtype → StarRocks 列类型映射
_DTYPE_MAP = {
    "int8":    "TINYINT",
    "int16":   "SMALLINT",
    "int32":   "INT",
    "int64":   "BIGINT",
    "uint8":   "SMALLINT",
    "uint16":  "INT",
    "uint32":  "BIGINT",
    "uint64":  "LARGEINT",
    "float32": "FLOAT",
    "float64": "DOUBLE",
    "bool":    "BOOLEAN",
    "object":  "VARCHAR(512)",
    "string":  "VARCHAR(512)",
}

_DEFAULT_PARTITION_BUCKETS = 4


def _sr_type(series: pd.Series) -> str:
    dtype_name = series.dtype.name
    if dtype_name.startswith("datetime"):
        return "DATETIME"
    if dtype_name in _DTYPE_MAP:
        return _DTYPE_MAP[dtype_name]
    return "VARCHAR(512)"


def _safe_col(name: str) -> str:
    """给列名加反引号，避免保留字冲突。"""
    return f"`{name}`"


def infer_ddl(table_name: str, df: pd.DataFrame) -> str:
    """
    根据 DataFrame 推断 CREATE TABLE DDL。
    使用 DUPLICATE KEY 模型（所有列均可重复，写入最简单）。
    """
    col_defs = []
    for col in df.columns:
        sr_type = _sr_type(df[col])
        col_defs.append(f"  {_safe_col(col)} {sr_type}")

    # DUPLICATE KEY 选取规则：
    #   1. 不能是 DOUBLE/FLOAT 类型
    #   2. 列名不能以数字开头（StarRocks key 顺序限制）
    #   3. 最多选 2 列，且必须是 schema 最前面的连续列
    _FLOAT_TYPES = {"DOUBLE", "FLOAT"}
    key_cols = []
    for c in df.columns:
        if len(key_cols) >= 2:
            break
        if _sr_type(df[c]) in _FLOAT_TYPES:
            break  # key 列必须连续，遇到浮点立即停止
        if c[0].isdigit():
            break  # 数字开头列名不能作 key
        key_cols.append(_safe_col(c))
    # 极端情况退化为第一列（VARCHAR）
    if not key_cols:
        first_col = df.columns[0]
        # 强制转为 VARCHAR 以满足 key 约束
        col_defs[0] = f"  {_safe_col(first_col)} VARCHAR(512)"
        key_cols = [_safe_col(first_col)]
    key_clause = ", ".join(key_cols)

    # 分桶列取第一列
    bucket_col = _safe_col(df.columns[0])

    ddl = (
        f"CREATE TABLE IF NOT EXISTS `{table_name}` (\n"
        + ",\n".join(col_defs)
        + f"\n) DUPLICATE KEY({key_clause})\n"
        f"DISTRIBUTED BY HASH({bucket_col}) BUCKETS {_DEFAULT_PARTITION_BUCKETS}\n"
        f"PROPERTIES (\"replication_num\" = \"1\");"
    )
    return ddl


def _get_existing_columns(conn: pymysql.Connection, table: str) -> set[str]:
    """查询 StarRocks 表已有列名。"""
    try:
        with conn.cursor() as cur:
            cur.execute(f"DESCRIBE `{table}`")
            rows = cur.fetchall()
        return {str(r[0]) for r in rows}
    except Exception:
        return set()


def sync_schema(conn: pymysql.Connection, table: str, df: pd.DataFrame) -> None:
    """
    建表（若不存在）；若已存在则对比补加新列。
    """
    # 1. 建表
    ddl = infer_ddl(table, df)
    with conn.cursor() as cur:
        cur.execute(ddl)
    conn.commit()

    # 2. 检查缺失列并补加
    existing = _get_existing_columns(conn, table)
    for col in df.columns:
        if col not in existing:
            sr_type = _sr_type(df[col])
            alter_sql = f"ALTER TABLE `{table}` ADD COLUMN {_safe_col(col)} {sr_type}"
            logger.info("补列: %s.%s %s", table, col, sr_type)
            with conn.cursor() as cur:
                cur.execute(alter_sql)
            conn.commit()
