"""Tushare 数据访问工具：股票池、行情与基准元数据。"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
import math
import os
import socket
import statistics
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

logger = logging.getLogger(__name__)
_SEEN_WARN_KEYS: set[str] = set()
# T7：CSV 关键字段的读取若拿到空值或非法值，不再"静默归零"，而是计 warn 让上游可观测。
# 仅对会进入回测路径的字段（OHLCV）做严格化；元数据/拓展字段维持兼容。
_CSV_PARSE_WARN_LIMIT = 5
_csv_parse_warn_count = 0


def _strict_csv_float(row: dict[str, object], key: str, *, default: float = 0.0, symbol: str = "") -> float:
    """读取 CSV 字段；遇到缺失或非法值时按 default 兜底，并在前 N 次发出 logger 警告。

    保留旧行为（不会让回测在临时坏数据上崩溃），但消除了原先"沉默归零"导致的
    数据质量问题难以排查的体验。STATE_STORE_STRICT=1 环境下不影响该函数，
    它的目的是数据可观测，而非中断流水线。
    """

    raw = row.get(key)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        global _csv_parse_warn_count
        if _csv_parse_warn_count < _CSV_PARSE_WARN_LIMIT:
            import logging as _logging
            _logging.getLogger(__name__).warning(
                "csv field %s=%r unparsable for symbol=%s, fallback to %s",
                key,
                raw,
                symbol,
                default,
            )
            _csv_parse_warn_count += 1
        return default


# T2：CSV 字段名带单位以消除"手 vs 股"、"千元 vs 元"的口径分歧。
# 旧 schema 仍用 "volume"/"turnover" 列名（单位为手/千元），CSV 读写两端都做兼容处理。
_CSV_HEADERS = [
    "date",
    "open",
    "high",
    "low",
    "close",
    "volume_shares",
    "amount_yuan",
    "is_st",
    "suspended",
    "limit_up",
    "limit_down",
    "adj_factor",
    "price_adjustment",
    "raw_open",
    "raw_high",
    "raw_low",
    "raw_close",
]
# 旧 schema 列名映射（仅供 reader 兼容旧缓存使用，写入路径不再生成）。
_CSV_LEGACY_VOLUME_COL = "volume"   # 旧 schema 单位：手（lots，1 手 = 100 股）
_CSV_LEGACY_AMOUNT_COL = "turnover"  # 旧 schema 单位：千元
_CSV_REQUIRED_META_HEADERS = {"adj_factor", "price_adjustment", "raw_open", "raw_high", "raw_low", "raw_close"}

_SOCKET_TIMEOUT_SECONDS = float(os.getenv("TUSHARE_SOCKET_TIMEOUT_SECONDS", "25"))
if _SOCKET_TIMEOUT_SECONDS > 0:
    socket.setdefaulttimeout(_SOCKET_TIMEOUT_SECONDS)


def _warn_once(key: str, msg: str, *args: object) -> None:
    """相同告警键只输出一次，避免批量拉取时刷屏。"""

    if key in _SEEN_WARN_KEYS:
        return
    _SEEN_WARN_KEYS.add(key)
    logger.warning(msg, *args)


def _is_non_retryable_tushare_error(exc: Exception) -> bool:
    """判断是否为确定性参数错误（重试无意义）。"""

    text = str(exc)
    markers = (
        "必填参数",
        "参数校验失败",
        "至少输入一个参数",
        "不能为空",
    )
    return any(m in text for m in markers)


def _limit_pct_for_symbol(ts_code: str) -> float:
    """按板块代码返回默认涨跌停比例。"""

    if ts_code.startswith("300") or ts_code.startswith("688"):
        return 0.20
    if ts_code.startswith("8"):
        return 0.30
    return 0.10


def _normalize_price_adjustment(value: str | None) -> str:
    """规范化价格口径配置。"""

    mode = (value or "qfq").strip().lower()
    aliases = {
        "": "qfq",
        "bfq": "none",
        "none": "none",
        "raw": "none",
        "qfq": "qfq",
        "front": "qfq",
        "front_adjusted": "qfq",
        "hfq": "hfq",
        "back": "hfq",
        "back_adjusted": "hfq",
    }
    normalized = aliases.get(mode)
    if normalized is None:
        raise ValueError(f"unsupported price_adjustment: {value}")
    return normalized


def _csv_has_compatible_schema(file_path: Path, price_adjustment: str) -> bool:
    """检查本地 CSV 是否与目标价格口径兼容。"""

    if not file_path.exists():
        return False
    mode = _normalize_price_adjustment(price_adjustment)
    try:
        with file_path.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            headers = set(reader.fieldnames or [])
            if not _CSV_REQUIRED_META_HEADERS.issubset(headers):
                return False
            for row in reader:
                stored_mode = _normalize_price_adjustment(str(row.get("price_adjustment") or "").strip())
                return stored_mode == mode
    except (OSError, ValueError, KeyError):
        return False
    return False


def _fill_adj_factor_map(trade_dates: list[str], raw_map: dict[str, float]) -> dict[str, float]:
    """用前后向填充补齐缺失复权因子，避免个别交易日缺口破坏连续性。"""

    if not trade_dates:
        return {}
    if not raw_map:
        return {td: 1.0 for td in trade_dates}

    values: list[float | None] = [raw_map.get(td) for td in trade_dates]
    last_seen: float | None = None
    for i, val in enumerate(values):
        if val is not None and val > 0:
            last_seen = float(val)
            continue
        values[i] = last_seen
    next_seen: float | None = None
    for i in range(len(values) - 1, -1, -1):
        val = values[i]
        if val is not None and val > 0:
            next_seen = float(val)
            continue
        values[i] = next_seen

    filled: dict[str, float] = {}
    for td, val in zip(trade_dates, values, strict=False):
        filled[td] = float(val) if val is not None and val > 0 else 1.0
    return filled


def _adjust_price(raw_price: float, factor: float, anchor_factor: float, price_adjustment: str) -> float:
    """按复权口径转换单个价格。"""

    mode = _normalize_price_adjustment(price_adjustment)
    if mode == "none":
        return raw_price
    if raw_price <= 0:
        return raw_price
    if factor <= 0 or anchor_factor <= 0:
        return raw_price
    adjusted = raw_price * factor / anchor_factor
    return adjusted if adjusted > 0 else raw_price


def _as_iso_date(yyyymmdd: str) -> str:
    """将 YYYYMMDD 转为 YYYY-MM-DD。"""

    return datetime.strptime(yyyymmdd, "%Y%m%d").strftime("%Y-%m-%d")


def _as_yyyymmdd(iso_or_yyyymmdd: str) -> str:
    """将日期字符串规范化为 YYYYMMDD。"""

    value = (iso_or_yyyymmdd or "").strip()
    if not value:
        raise ValueError("empty date string")
    return value.replace("-", "")


def _parse_trade_date(yyyymmdd: str) -> date:
    """将 YYYYMMDD 字符串解析为 date。"""

    return datetime.strptime(yyyymmdd, "%Y%m%d").date()


def _yyyymmdd_to_date(value: str) -> date:
    """将 YYYYMMDD 转为 date。"""

    return datetime.strptime(value, "%Y%m%d").date()


def _date_to_yyyymmdd(value: date) -> str:
    """将 date 转为 YYYYMMDD。"""

    return value.strftime("%Y%m%d")


def _is_st_name(name: str) -> bool:
    """判断名称或变更原因是否暗示 ST 状态。"""

    text = (name or "").upper()
    return "ST" in text


def _in_period(trade_date: str, start_date: str, end_date: str) -> bool:
    """判断 trade_date 是否位于 [start_date, end_date]。"""

    start = start_date or "19000101"
    end = end_date or "29991231"
    return start <= trade_date <= end


def _call_with_retry(
    func: Callable[..., object],
    *,
    retries: int = 3,
    retry_sleep_seconds: float = 0.8,
    **kwargs: object,
) -> object:
    """带重试地调用 Tushare 接口，降低临时网络抖动影响。"""

    last_error: Exception | None = None
    max_attempts = max(1, retries)
    for i in range(max_attempts):
        try:
            return func(**kwargs)
        except Exception as exc:  # pragma: no cover
            if _is_non_retryable_tushare_error(exc):
                # 参数类错误为确定性失败，直接抛出，避免无效重试打满配额。
                raise
            last_error = exc
            logger.warning(
                "tushare call failed: %s attempt=%d/%d err=%s",
                getattr(func, "__name__", "unknown"),
                i + 1,
                max_attempts,
                exc,
            )
            if i >= max_attempts - 1:
                break
            if retry_sleep_seconds > 0:
                time.sleep(retry_sleep_seconds)
    if last_error is not None:  # pragma: no cover
        raise last_error
    raise RuntimeError("unexpected retry state")


def _csv_covers_period(file_path: Path, start_yyyymmdd: str, end_yyyymmdd: str) -> bool:
    """判断本地 CSV 是否覆盖请求区间。"""

    if not file_path.exists():
        return False
    if not _csv_has_compatible_schema(file_path, "qfq"):
        return False
    return _csv_covers_period_with_adjustment(file_path, start_yyyymmdd, end_yyyymmdd, price_adjustment="qfq")


def _csv_covers_period_with_adjustment(
    file_path: Path,
    start_yyyymmdd: str,
    end_yyyymmdd: str,
    *,
    price_adjustment: str,
) -> bool:
    """判断本地 CSV 是否覆盖请求区间且价格口径匹配。"""

    if not file_path.exists():
        return False
    if not _csv_has_compatible_schema(file_path, price_adjustment):
        return False
    start_iso = _as_iso_date(start_yyyymmdd)
    end_iso = _as_iso_date(end_yyyymmdd)
    first_date: str | None = None
    last_date: str | None = None
    try:
        with file_path.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                dt = str(row.get("date") or "").strip()
                if not dt:
                    continue
                if first_date is None:
                    first_date = dt
                last_date = dt
    except (OSError, ValueError, KeyError):
        return False

    if first_date is None or last_date is None:
        return False
    return first_date <= start_iso and last_date >= end_iso


def _csv_date_bounds(file_path: Path) -> tuple[str, str] | None:
    """读取本地 CSV 的起止日期（ISO），读取失败返回 None。"""

    if not file_path.exists():
        return None
    first_date: str | None = None
    last_date: str | None = None
    try:
        with file_path.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                dt = str(row.get("date") or "").strip()
                if not dt:
                    continue
                if first_date is None:
                    first_date = dt
                last_date = dt
    except (OSError, ValueError, KeyError):
        return None
    if first_date is None or last_date is None:
        return None
    return first_date, last_date


def _fetch_symbol_rows(
    *,
    pro: object,
    ts_code: str,
    start_yyyymmdd: str,
    end_yyyymmdd: str,
    price_adjustment: str,
    retries: int,
    retry_sleep_seconds: float,
) -> list[list[object]]:
    """拉取单个标的在指定区间的标准化行。"""

    df = _call_with_retry(
        pro.daily,
        ts_code=ts_code,
        start_date=start_yyyymmdd,
        end_date=end_yyyymmdd,
        retries=retries,
        retry_sleep_seconds=retry_sleep_seconds,
    )
    if df is None or df.empty:
        return []

    df = df.sort_values("trade_date")
    trade_dates = [str(x) for x in df["trade_date"].tolist()]
    price_adjustment = _normalize_price_adjustment(price_adjustment)
    st_dates: set[str] = set()
    suspended_dates: set[str] = set()
    up_limit_map: dict[str, float] = {}
    down_limit_map: dict[str, float] = {}
    adj_factor_map: dict[str, float] = {}

    namechange_df = _call_with_retry(
        pro.namechange,
        ts_code=ts_code,
        start_date=start_yyyymmdd,
        end_date=end_yyyymmdd,
        fields="ts_code,name,start_date,end_date,change_reason",
        retries=retries,
        retry_sleep_seconds=retry_sleep_seconds,
    )
    if namechange_df is not None and not namechange_df.empty:
        _names = namechange_df["name"].fillna("").astype(str)
        _reasons = namechange_df["change_reason"].fillna("").astype(str)
        _starts = namechange_df["start_date"].fillna("").astype(str)
        _ends = namechange_df["end_date"].fillna("").astype(str)
        for j in range(len(namechange_df)):
            if _is_st_name(_names.iat[j]) or _is_st_name(_reasons.iat[j]):
                s = _starts.iat[j]
                e = _ends.iat[j]
                for td in trade_dates:
                    if _in_period(td, s, e):
                        st_dates.add(td)

    suspend_df = _call_with_retry(
        pro.suspend_d,
        ts_code=ts_code,
        start_date=start_yyyymmdd,
        end_date=end_yyyymmdd,
        fields="ts_code,trade_date,suspend_type",
        retries=retries,
        retry_sleep_seconds=retry_sleep_seconds,
    )
    if suspend_df is not None and not suspend_df.empty:
        suspended_dates = {str(x) for x in suspend_df["trade_date"].tolist()}

    limit_df = _call_with_retry(
        pro.stk_limit,
        ts_code=ts_code,
        start_date=start_yyyymmdd,
        end_date=end_yyyymmdd,
        fields="ts_code,trade_date,up_limit,down_limit",
        retries=retries,
        retry_sleep_seconds=retry_sleep_seconds,
    )
    if limit_df is not None and not limit_df.empty:
        _tds = limit_df["trade_date"].astype(str)
        _ups = limit_df["up_limit"].fillna(0.0).astype(float)
        _downs = limit_df["down_limit"].fillna(0.0).astype(float)
        _up_mask = _ups > 0
        _down_mask = _downs > 0
        up_limit_map = dict(zip(_tds[_up_mask], _ups[_up_mask]))
        down_limit_map = dict(zip(_tds[_down_mask], _downs[_down_mask]))

    adj_df = _call_with_retry(
        pro.adj_factor,
        ts_code=ts_code,
        start_date=start_yyyymmdd,
        end_date=end_yyyymmdd,
        fields="ts_code,trade_date,adj_factor",
        retries=retries,
        retry_sleep_seconds=retry_sleep_seconds,
    )
    if adj_df is not None and not adj_df.empty:
        _tds = adj_df["trade_date"].astype(str)
        _factors = adj_df["adj_factor"].fillna(0.0).astype(float)
        adj_factor_map = {
            str(td): float(factor)
            for td, factor in zip(_tds, _factors, strict=False)
            if float(factor) > 0
        }
    adj_factor_map = _fill_adj_factor_map(trade_dates, adj_factor_map)
    anchor_factor = (
        adj_factor_map.get(trade_dates[-1], 1.0)
        if price_adjustment == "qfq"
        else adj_factor_map.get(trade_dates[0], 1.0)
    )

    limit_pct = _limit_pct_for_symbol(ts_code)
    _td_col = df["trade_date"].astype(str)
    _close_col = df["close"].astype(float)
    _pct_col = df["pct_chg"].fillna(0.0).astype(float)
    _open_col = df["open"].astype(float)
    _high_col = df["high"].astype(float)
    _low_col = df["low"].astype(float)
    _vol_col = df["vol"].astype(float)
    _amount_col = df["amount"].fillna(0.0).astype(float) if "amount" in df.columns else None
    n_rows = len(df)
    rows: list[list[object]] = [None] * n_rows  # type: ignore[assignment]
    pct_up_thresh = limit_pct * 100 - 0.2
    pct_down_thresh = -limit_pct * 100 + 0.2
    for j in range(n_rows):
        trade_date = _td_col.iat[j]
        raw_open = _open_col.iat[j]
        raw_high = _high_col.iat[j]
        raw_low = _low_col.iat[j]
        raw_close = _close_col.iat[j]
        close = raw_close
        pct_chg = _pct_col.iat[j]
        up_limit = up_limit_map.get(trade_date)
        down_limit = down_limit_map.get(trade_date)
        factor = adj_factor_map.get(trade_date, 1.0)
        open_price = _adjust_price(raw_open, factor, anchor_factor, price_adjustment)
        high_price = _adjust_price(raw_high, factor, anchor_factor, price_adjustment)
        low_price = _adjust_price(raw_low, factor, anchor_factor, price_adjustment)
        close_price = _adjust_price(raw_close, factor, anchor_factor, price_adjustment)
        if up_limit is not None and up_limit > 0:
            limit_up = 1 if close >= up_limit * 0.999 else 0
        else:
            limit_up = 1 if pct_chg >= pct_up_thresh else 0
        if down_limit is not None and down_limit > 0:
            limit_down = 1 if close <= down_limit * 1.001 else 0
        else:
            limit_down = 1 if pct_chg <= pct_down_thresh else 0
        # T2：Tushare 原始字段 `vol` 单位为手（1 手 = 100 股），`amount` 单位为千元。
        # 这里在落 CSV 前把它们换算成 "股" 与 "元"，所有下游一律以 shares / yuan 为口径。
        raw_vol_lots = float(_vol_col.iat[j])
        raw_amount_kyuan = (
            float(_amount_col.iat[j]) if _amount_col is not None else 0.0
        )
        volume_shares = raw_vol_lots * 100.0
        amount_yuan = raw_amount_kyuan * 1000.0
        rows[j] = [
            _as_iso_date(trade_date),
            open_price,
            high_price,
            low_price,
            close_price,
            volume_shares,
            amount_yuan,
            int(trade_date in st_dates),
            int(trade_date in suspended_dates),
            limit_up,
            limit_down,
            factor,
            price_adjustment,
            raw_open,
            raw_high,
            raw_low,
            raw_close,
        ]
    return rows


def fetch_tushare_daily_to_csv(
    token: str,
    symbols: list[str],
    start_date: str,
    end_date: str,
    data_dir: str | Path,
    pause_seconds: float = 0.15,
    skip_existing: bool = False,
    price_adjustment: str = "qfq",
    retries: int = 3,
    retry_sleep_seconds: float = 0.8,
) -> Path:
    """从 Tushare 拉取日线并落盘为标准化 CSV。"""

    try:
        import tushare as ts
    except ImportError as exc:  # pragma: no cover
        raise ImportError("tushare is required. Install with: pip install tushare") from exc

    if not token:
        raise ValueError("empty Tushare token")
    if not symbols:
        raise ValueError("symbols must not be empty")

    out_dir = Path(data_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    price_adjustment = _normalize_price_adjustment(price_adjustment)

    pro = ts.pro_api(token)
    start = start_date.replace("-", "")
    end = end_date.replace("-", "")

    for ts_code in symbols:
        file_path = out_dir / f"{ts_code}.csv"
        schema_ok = _csv_has_compatible_schema(file_path, price_adjustment)
        if skip_existing and _csv_covers_period_with_adjustment(file_path, start, end, price_adjustment=price_adjustment):
            continue
        ranges_to_fetch: list[tuple[str, str]]
        bounds = _csv_date_bounds(file_path) if skip_existing and schema_ok else None
        if bounds is None:
            ranges_to_fetch = [(start, end)]
        else:
            first_iso, last_iso = bounds
            first_dt = datetime.strptime(first_iso, "%Y-%m-%d").date()
            last_dt = datetime.strptime(last_iso, "%Y-%m-%d").date()
            req_start = _yyyymmdd_to_date(start)
            req_end = _yyyymmdd_to_date(end)
            ranges_to_fetch = []
            if req_start < first_dt:
                prefix_end = first_dt - timedelta(days=1)
                if req_start <= prefix_end:
                    ranges_to_fetch.append((_date_to_yyyymmdd(req_start), _date_to_yyyymmdd(prefix_end)))
            if req_end > last_dt:
                suffix_start = last_dt + timedelta(days=1)
                if suffix_start <= req_end:
                    ranges_to_fetch.append((_date_to_yyyymmdd(suffix_start), _date_to_yyyymmdd(req_end)))
            if not ranges_to_fetch and skip_existing:
                continue

        rows_by_date: dict[str, list[object]] = {}
        if file_path.exists() and schema_ok:
            with file_path.open("r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                fieldnames = set(reader.fieldnames or [])
                # T2：兼容旧 CSV（列名 volume/turnover，单位为手/千元），读时换算到 股/元。
                has_new_volume = "volume_shares" in fieldnames
                has_new_amount = "amount_yuan" in fieldnames
                for row in reader:
                    dt = str(row.get("date") or "").strip()
                    if not dt:
                        continue
                    if has_new_volume:
                        volume_shares = float(row.get("volume_shares") or 0.0)
                    else:
                        volume_shares = float(row.get(_CSV_LEGACY_VOLUME_COL) or 0.0) * 100.0
                    if has_new_amount:
                        amount_yuan = float(row.get("amount_yuan") or 0.0)
                    else:
                        amount_yuan = float(row.get(_CSV_LEGACY_AMOUNT_COL) or 0.0) * 1000.0
                    rows_by_date[dt] = [
                        dt,
                        float(row.get("open") or 0.0),
                        float(row.get("high") or 0.0),
                        float(row.get("low") or 0.0),
                        float(row.get("close") or 0.0),
                        volume_shares,
                        amount_yuan,
                        int(float(row.get("is_st") or 0)),
                        int(float(row.get("suspended") or 0)),
                        int(float(row.get("limit_up") or 0)),
                        int(float(row.get("limit_down") or 0)),
                        float(row.get("adj_factor") or 1.0),
                        _normalize_price_adjustment(str(row.get("price_adjustment") or price_adjustment)),
                        float(row.get("raw_open") or row.get("open") or 0.0),
                        float(row.get("raw_high") or row.get("high") or 0.0),
                        float(row.get("raw_low") or row.get("low") or 0.0),
                        float(row.get("raw_close") or row.get("close") or 0.0),
                    ]

        for fetch_start, fetch_end in ranges_to_fetch:
            fetched_rows = _fetch_symbol_rows(
                pro=pro,
                ts_code=ts_code,
                start_yyyymmdd=fetch_start,
                end_yyyymmdd=fetch_end,
                price_adjustment=price_adjustment,
                retries=retries,
                retry_sleep_seconds=retry_sleep_seconds,
            )
            for row in fetched_rows:
                rows_by_date[str(row[0])] = row

        if not rows_by_date:
            continue

        sorted_rows = [rows_by_date[k] for k in sorted(rows_by_date.keys())]
        with file_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(_CSV_HEADERS)
            writer.writerows(sorted_rows)

        if pause_seconds > 0:
            time.sleep(pause_seconds)

    return out_dir


def get_tushare_token_from_env() -> str:
    """从环境变量读取 Tushare token。"""

    return os.getenv("TUSHARE_TOKEN", "").strip()


def fetch_realtime_price_map(
    token: str,
    symbols: list[str],
    *,
    src: str = "sina",
    retries: int = 2,
    retry_sleep_seconds: float = 0.5,
) -> dict[str, float]:
    """批量获取实时价格，失败时返回空映射。

    优先使用 tushare 文档中的 ``ts.realtime_quote``。
    文档参考：
    - https://www.tushare.pro/document/2?doc_id=315
    """

    try:
        import tushare as ts
    except ImportError as exc:  # pragma: no cover
        raise ImportError("tushare is required. Install with: pip install tushare") from exc

    clean_symbols = [str(symbol).strip().upper() for symbol in symbols if str(symbol).strip()]
    if not token or not clean_symbols:
        return {}

    previous_token = os.environ.get("TUSHARE_TOKEN")
    os.environ["TUSHARE_TOKEN"] = token
    out: dict[str, float] = {}
    try:
        chunk_size = 50
        for start in range(0, len(clean_symbols), chunk_size):
            chunk = clean_symbols[start : start + chunk_size]
            try:
                frame = _call_with_retry(
                    ts.realtime_quote,
                    retries=retries,
                    retry_sleep_seconds=retry_sleep_seconds,
                    ts_code=",".join(chunk),
                    src=src,
                )
            except Exception as exc:  # pragma: no cover
                _warn_once(
                    f"realtime_quote:{src}:{','.join(chunk)}",
                    "realtime_quote failed for %s src=%s err=%s",
                    ",".join(chunk),
                    src,
                    exc,
                )
                continue
            if frame is None or getattr(frame, "empty", True):
                continue
            columns = {str(col).strip().lower(): col for col in getattr(frame, "columns", [])}
            symbol_col = columns.get("ts_code") or columns.get("code")
            price_col = columns.get("price") or columns.get("current")
            if symbol_col is None or price_col is None:
                continue
            for _, row in frame.iterrows():
                symbol = str(row.get(symbol_col, "")).strip().upper()
                if not symbol:
                    continue
                try:
                    price = float(row.get(price_col, 0.0) or 0.0)
                except (TypeError, ValueError):
                    continue
                if price > 0:
                    out[symbol] = price
    finally:
        if previous_token is None:
            os.environ.pop("TUSHARE_TOKEN", None)
        else:
            os.environ["TUSHARE_TOKEN"] = previous_token
    return out


def fetch_index_close_by_date(
    token: str,
    index_code: str,
    start_date: str,
    end_date: str,
) -> dict[date, float]:
    """按日期拉取基准指数收盘价序列。"""

    try:
        import tushare as ts
    except ImportError as exc:  # pragma: no cover
        raise ImportError("tushare is required. Install with: pip install tushare") from exc

    pro = ts.pro_api(token)
    start = _as_yyyymmdd(start_date)
    end = _as_yyyymmdd(end_date)
    df = pro.index_daily(ts_code=index_code, start_date=start, end_date=end, fields="trade_date,close")
    if df is None or df.empty:
        return {}

    _tds = df["trade_date"].astype(str)
    _closes = df["close"].fillna(0.0).astype(float)
    result: dict[date, float] = {}
    for j in range(len(df)):
        close = _closes.iat[j]
        if close > 0:
            result[_parse_trade_date(str(_tds.iat[j]))] = close
    return result


def select_universe_symbols(
    token: str,
    trade_date: str,
    max_symbols: int = 60,
    min_list_days: int = 180,
    min_price: float = 3.0,
    min_amount: float = 80_000.0,
    min_turnover_rate: float = 0.5,
) -> list[str]:
    """基于单个快照日筛选流动性较好的 A 股股票池。"""
    try:
        import tushare as ts
    except ImportError as exc:  # pragma: no cover
        raise ImportError("tushare is required. Install with: pip install tushare") from exc

    if max_symbols <= 0:
        raise ValueError("max_symbols must be > 0")

    pro = ts.pro_api(token)
    target_td = _as_yyyymmdd(trade_date)
    basic_frames = []
    for status in ("L", "P", "D"):
        try:
            df_status = pro.stock_basic(
                exchange="",
                list_status=status,
                fields="ts_code,name,list_date,delist_date,market",
            )
        except Exception:  # noqa: BLE001
            df_status = pro.stock_basic(
                exchange="",
                list_status=status,
                fields="ts_code,name,list_date,market",
            )
            df_status["delist_date"] = ""
        if df_status is not None and not df_status.empty:
            basic_frames.append(df_status)
    if not basic_frames:
        return []
    df_basic = pd.concat(basic_frames, ignore_index=True).drop_duplicates(subset=["ts_code"], keep="first")
    df_basic["list_date"] = df_basic["list_date"].fillna("").astype(str)
    df_basic["delist_date"] = df_basic["delist_date"].fillna("").astype(str)
    df_basic = df_basic[
        (df_basic["list_date"].str.len() == 8)
        & (df_basic["list_date"] <= target_td)
        & ((df_basic["delist_date"] == "") | (df_basic["delist_date"] >= target_td))
    ]
    dt = datetime.strptime(target_td, "%Y%m%d").date()
    df_daily_basic = None
    df_daily = None
    for _ in range(20):
        td = dt.strftime("%Y%m%d")
        df_daily_basic = pro.daily_basic(
            trade_date=td,
            fields="ts_code,turnover_rate,total_mv",
        )
        df_daily = pro.daily(
            trade_date=td,
            fields="ts_code,close,amount",
        )
        if df_daily is not None and not df_daily.empty:
            break
        dt -= timedelta(days=1)

    if (
        df_basic is None
        or df_basic.empty
        or df_daily is None
        or df_daily.empty
        or df_daily_basic is None
        or df_daily_basic.empty
    ):
        return []

    df = df_daily.merge(df_daily_basic, on="ts_code", how="inner").merge(df_basic, on="ts_code", how="inner")
    if df.empty:
        return []

    today = dt
    df["list_days"] = df["list_date"].apply(
        lambda x: (today - datetime.strptime(str(x), "%Y%m%d").date()).days if str(x).isdigit() else 0
    )
    df["name"] = df["name"].astype(str)
    df = df[~df["name"].str.contains("ST", case=False, na=False)]
    df = df[df["close"].fillna(0) >= min_price]
    df = df[df["list_days"] >= min_list_days]

    # 保留主板、创业板、科创板；按后缀规则剔除其他市场代码。
    df = df[df["ts_code"].astype(str).str.endswith((".SZ", ".SH"))]
    if df.empty:
        return []

    # 逐级放宽筛选条件，避免阈值过严导致股票池为空。
    candidates = df[
        (df["turnover_rate"].fillna(0) >= min_turnover_rate)
        & (df["amount"].fillna(0) >= min_amount)
    ]
    if len(candidates) < max_symbols:
        candidates = df[
            (df["turnover_rate"].fillna(0) >= min_turnover_rate * 0.5)
            & (df["amount"].fillna(0) >= min_amount * 0.5)
        ]
    if candidates.empty:
        candidates = df

    candidates = candidates.sort_values(["amount", "total_mv"], ascending=[False, False])
    top = candidates.head(max_symbols)
    return [str(x) for x in top["ts_code"].tolist()]


def select_universe_symbols_dynamic(
    token: str,
    start_date: str,
    end_date: str,
    snapshot_size: int = 40,
    max_symbols: int = 80,
    min_list_days: int = 180,
    min_price: float = 3.0,
    min_amount: float = 80_000.0,
    min_turnover_rate: float = 0.5,
) -> list[str]:
    """按月快照构建动态股票池，并按出现频次排序。"""
    start = datetime.strptime(_as_yyyymmdd(start_date), "%Y%m%d").date().replace(day=1)
    end = datetime.strptime(_as_yyyymmdd(end_date), "%Y%m%d").date().replace(day=1)

    # 月度快照断点缓存：保证“完整拉取”可以续跑，不因单次中断从头开始。
    cache_dir = Path(os.getenv("TUSHARE_DYNAMIC_CACHE_DIR", "reports/quant_mvp/_dynamic_universe_cache"))
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_key = (
        f"{token}|{start_date}|{end_date}|{snapshot_size}|{max_symbols}|"
        f"{min_list_days}|{min_price}|{min_amount}|{min_turnover_rate}"
    )
    cache_name = hashlib.sha256(cache_key.encode("utf-8")).hexdigest()[:16]
    cache_file = cache_dir / f"dynamic_universe_{cache_name}.json"

    cache_payload: dict[str, object] = {}
    month_snapshots: dict[str, list[str]] = {}
    if cache_file.exists():
        try:
            cache_payload = json.loads(cache_file.read_text(encoding="utf-8"))
            raw_snapshots = cache_payload.get("month_snapshots")
            if isinstance(raw_snapshots, dict):
                for month, symbols in raw_snapshots.items():
                    if isinstance(month, str) and isinstance(symbols, list):
                        month_snapshots[month] = [str(x) for x in symbols if isinstance(x, str)]
        except (json.JSONDecodeError, OSError):
            month_snapshots = {}

    months: list[date] = []
    dt = start
    while dt <= end:
        months.append(dt)
        year = dt.year + (1 if dt.month == 12 else 0)
        month = 1 if dt.month == 12 else dt.month + 1
        dt = date(year, month, 1)

    counts: dict[str, int] = {}
    for idx, dt in enumerate(months, start=1):
        month_key = dt.strftime("%Y-%m")
        snapshot = month_snapshots.get(month_key)
        if snapshot is None:
            logger.info(
                "dynamic universe snapshot %s (%d/%d): fetching",
                month_key,
                idx,
                len(months),
            )
            snapshot = select_universe_symbols(
                token=token,
                trade_date=dt.isoformat(),
                max_symbols=snapshot_size,
                min_list_days=min_list_days,
                min_price=min_price,
                min_amount=min_amount,
                min_turnover_rate=min_turnover_rate,
            )
            month_snapshots[month_key] = snapshot
            cache_payload = {
                "updated_at": datetime.now().isoformat(timespec="seconds"),
                "start_month": start.strftime("%Y-%m"),
                "end_month": end.strftime("%Y-%m"),
                "snapshot_size": int(snapshot_size),
                "max_symbols": int(max_symbols),
                "month_snapshots": month_snapshots,
            }
            cache_file.write_text(json.dumps(cache_payload, ensure_ascii=False, indent=2), encoding="utf-8")
        else:
            logger.info(
                "dynamic universe snapshot %s (%d/%d): cache hit",
                month_key,
                idx,
                len(months),
            )
        for sym in snapshot:
            counts[sym] = counts.get(sym, 0) + 1

    ranked = sorted(counts.items(), key=lambda x: (x[1], x[0]), reverse=True)
    return [sym for sym, _ in ranked[:max_symbols]]


def select_universe_symbols_with_meta(
    token: str,
    trade_date: str,
    max_symbols: int = 60,
    min_list_days: int = 180,
    min_price: float = 3.0,
    min_amount: float = 80_000.0,
    min_turnover_rate: float = 0.5,
) -> tuple[list[str], dict[str, object]]:
    """Select universe symbols and return funnel metadata."""

    try:
        import tushare as ts
    except ImportError as exc:  # pragma: no cover
        raise ImportError("tushare is required. Install with: pip install tushare") from exc

    if max_symbols <= 0:
        raise ValueError("max_symbols must be > 0")

    pro = ts.pro_api(token)
    target_td = _as_yyyymmdd(trade_date)
    basic_frames = []
    for status in ("L", "P", "D"):
        try:
            df_status = pro.stock_basic(
                exchange="",
                list_status=status,
                fields="ts_code,name,list_date,delist_date,market",
            )
        except Exception:  # noqa: BLE001
            df_status = pro.stock_basic(
                exchange="",
                list_status=status,
                fields="ts_code,name,list_date,market",
            )
            df_status["delist_date"] = ""
        if df_status is not None and not df_status.empty:
            basic_frames.append(df_status)
    if not basic_frames:
        return [], {
            "snapshot_trade_date": trade_date,
            "requested_trade_date": trade_date,
            "max_symbols": int(max_symbols),
            "counts": {},
            "selection_stage": "no_basic_data",
        }
    df_basic = pd.concat(basic_frames, ignore_index=True).drop_duplicates(subset=["ts_code"], keep="first")
    df_basic["list_date"] = df_basic["list_date"].fillna("").astype(str)
    df_basic["delist_date"] = df_basic["delist_date"].fillna("").astype(str)
    df_basic = df_basic[
        (df_basic["list_date"].str.len() == 8)
        & (df_basic["list_date"] <= target_td)
        & ((df_basic["delist_date"] == "") | (df_basic["delist_date"] >= target_td))
    ]
    dt = datetime.strptime(target_td, "%Y%m%d").date()
    df_daily_basic = None
    df_daily = None
    for _ in range(20):
        td = dt.strftime("%Y%m%d")
        df_daily_basic = pro.daily_basic(trade_date=td, fields="ts_code,turnover_rate,total_mv")
        df_daily = pro.daily(trade_date=td, fields="ts_code,close,amount")
        if df_daily is not None and not df_daily.empty:
            break
        dt -= timedelta(days=1)

    base_meta: dict[str, object] = {
        "snapshot_trade_date": dt.strftime("%Y-%m-%d"),
        "requested_trade_date": trade_date,
        "max_symbols": int(max_symbols),
        "counts": {},
        "selection_stage": "none",
    }
    if (
        df_basic is None
        or df_basic.empty
        or df_daily is None
        or df_daily.empty
        or df_daily_basic is None
        or df_daily_basic.empty
    ):
        return [], base_meta

    merged = df_daily.merge(df_daily_basic, on="ts_code", how="inner").merge(df_basic, on="ts_code", how="inner")
    if merged.empty:
        return [], base_meta

    counts: dict[str, int] = {"merged": int(len(merged))}
    today = dt
    merged["list_days"] = merged["list_date"].apply(
        lambda x: (today - datetime.strptime(str(x), "%Y%m%d").date()).days if str(x).isdigit() else 0
    )
    merged["name"] = merged["name"].astype(str)
    stage = merged[~merged["name"].str.contains("ST", case=False, na=False)]
    counts["after_st"] = int(len(stage))
    stage = stage[stage["close"].fillna(0) >= min_price]
    counts["after_price"] = int(len(stage))
    stage = stage[stage["list_days"] >= min_list_days]
    counts["after_list_days"] = int(len(stage))
    stage = stage[stage["ts_code"].astype(str).str.endswith((".SZ", ".SH"))]
    counts["after_exchange"] = int(len(stage))

    if stage.empty:
        return [], {**base_meta, "counts": counts, "selection_stage": "empty_after_exchange"}

    strict = stage[
        (stage["turnover_rate"].fillna(0) >= min_turnover_rate)
        & (stage["amount"].fillna(0) >= min_amount)
    ]
    counts["strict_liquidity"] = int(len(strict))

    selection_stage = "strict_liquidity"
    candidates = strict
    if len(candidates) < max_symbols:
        relaxed = stage[
            (stage["turnover_rate"].fillna(0) >= min_turnover_rate * 0.5)
            & (stage["amount"].fillna(0) >= min_amount * 0.5)
        ]
        counts["relaxed_liquidity"] = int(len(relaxed))
        candidates = relaxed
        selection_stage = "relaxed_liquidity"
    if candidates.empty:
        candidates = stage
        selection_stage = "exchange_filtered"

    candidates = candidates.sort_values(["amount", "total_mv"], ascending=[False, False])
    top = candidates.head(max_symbols)
    symbols = [str(x) for x in top["ts_code"].tolist()]
    counts["final"] = int(len(symbols))
    return symbols, {
        **base_meta,
        "counts": counts,
        "selection_stage": selection_stage,
    }


def select_universe_symbols_dynamic_with_meta(
    token: str,
    start_date: str,
    end_date: str,
    snapshot_size: int = 40,
    max_symbols: int = 80,
    min_list_days: int = 180,
    min_price: float = 3.0,
    min_amount: float = 80_000.0,
    min_turnover_rate: float = 0.5,
) -> tuple[list[str], dict[str, object]]:
    """Build dynamic universe and return per-snapshot funnel metadata."""

    start = datetime.strptime(_as_yyyymmdd(start_date), "%Y%m%d").date().replace(day=1)
    end = datetime.strptime(_as_yyyymmdd(end_date), "%Y%m%d").date().replace(day=1)
    counts: dict[str, int] = {}
    snapshots: list[dict[str, object]] = []
    dt = start
    while dt <= end:
        snapshot, meta = select_universe_symbols_with_meta(
            token=token,
            trade_date=dt.isoformat(),
            max_symbols=snapshot_size,
            min_list_days=min_list_days,
            min_price=min_price,
            min_amount=min_amount,
            min_turnover_rate=min_turnover_rate,
        )
        for sym in snapshot:
            counts[sym] = counts.get(sym, 0) + 1
        snapshots.append(
            {
                "snapshot_month": dt.strftime("%Y-%m"),
                "snapshot_count": len(snapshot),
                "selection_stage": meta.get("selection_stage", ""),
                "counts": meta.get("counts", {}),
            }
        )
        year = dt.year + (1 if dt.month == 12 else 0)
        month = 1 if dt.month == 12 else dt.month + 1
        dt = date(year, month, 1)

    ranked = sorted(counts.items(), key=lambda x: (x[1], x[0]), reverse=True)
    symbols = [sym for sym, _ in ranked[:max_symbols]]
    return symbols, {
        "start_month": start.strftime("%Y-%m"),
        "end_month": end.strftime("%Y-%m"),
        "snapshot_size": int(snapshot_size),
        "max_symbols": int(max_symbols),
        "snapshot_count": len(snapshots),
        "snapshots": snapshots[:24],
        "appearance_preview": [
            {"symbol": sym, "appearances": freq}
            for sym, freq in ranked[:30]
        ],
    }


def fetch_industry_map(token: str, symbols: list[str]) -> dict[str, str]:
    """拉取给定股票列表的“股票-行业”映射。"""

    try:
        import tushare as ts
    except ImportError as exc:  # pragma: no cover
        raise ImportError("tushare is required. Install with: pip install tushare") from exc

    if not symbols:
        return {}

    pro = ts.pro_api(token)
    basic = pro.stock_basic(exchange="", list_status="L", fields="ts_code,industry")
    if basic is None or basic.empty:
        return {}

    target = set(symbols)
    result: dict[str, str] = {}
    for _, row in basic.iterrows():
        ts_code = str(row.get("ts_code", "") or "")
        if ts_code not in target:
            continue
        industry = str(row.get("industry", "") or "").strip()
        result[ts_code] = industry if industry else "UNKNOWN"

    for sym in symbols:
        result.setdefault(sym, "UNKNOWN")
    return result


def fetch_benchmark_industry_weights(
    token: str,
    index_code: str,
    snapshot_date: str,
) -> dict[str, float]:
    """基于最新指数成分股估算基准行业权重。"""

    try:
        import tushare as ts
    except ImportError as exc:  # pragma: no cover
        raise ImportError("tushare is required. Install with: pip install tushare") from exc

    pro = ts.pro_api(token)
    snap = datetime.strptime(_as_yyyymmdd(snapshot_date), "%Y%m%d").date()
    start = (snap - timedelta(days=90)).strftime("%Y%m%d")
    end = snap.strftime("%Y%m%d")

    idx_df = pro.index_weight(
        index_code=index_code,
        start_date=start,
        end_date=end,
        fields="index_code,con_code,trade_date,weight",
    )
    if idx_df is None or idx_df.empty:
        return {}

    idx_df["trade_date"] = idx_df["trade_date"].astype(str)
    latest_td = idx_df["trade_date"].max()
    latest = idx_df[idx_df["trade_date"] == latest_td]
    if latest.empty:
        return {}

    symbols = [str(x) for x in latest["con_code"].tolist()]
    ind_map = fetch_industry_map(token, symbols)

    weights: dict[str, float] = {}
    total = 0.0
    for _, row in latest.iterrows():
        sym = str(row.get("con_code", "") or "")
        w = float(row.get("weight") or 0.0) / 100.0
        if w <= 0:
            continue
        ind = ind_map.get(sym, "UNKNOWN")
        weights[ind] = weights.get(ind, 0.0) + w
        total += w

    if total <= 0:
        return {}
    return {k: v / total for k, v in weights.items()}


def select_exchange_symbols(
    token: str,
    suffix: str = ".SZ",
    list_status: str = "L",
) -> list[str]:
    """按交易所后缀筛选股票代码列表。"""

    try:
        import tushare as ts
    except ImportError as exc:  # pragma: no cover
        raise ImportError("tushare is required. Install with: pip install tushare") from exc

    pro = ts.pro_api(token)
    basic = pro.stock_basic(exchange="", list_status=list_status, fields="ts_code")
    if basic is None or basic.empty:
        return []

    suffix_norm = (suffix or "").strip().upper()
    if not suffix_norm.startswith("."):
        suffix_norm = f".{suffix_norm}"
    symbols = [str(x) for x in basic["ts_code"].tolist()]
    return [x for x in symbols if x.upper().endswith(suffix_norm)]


def _zscore_by_symbol(raw: dict[str, float], invert: bool = False) -> dict[str, float]:
    """将原始因子值标准化为截尾 z-score。"""

    if not raw:
        return {}
    values = [v for v in raw.values() if math.isfinite(v)]
    if len(values) < 2:
        return {k: 0.0 for k in raw}
    mean = statistics.mean(values)
    std = statistics.pstdev(values)
    if std <= 1e-12:
        return {k: 0.0 for k in raw}

    out: dict[str, float] = {}
    for k, v in raw.items():
        z = (v - mean) / std if math.isfinite(v) else 0.0
        z = max(-3.0, min(3.0, z))
        out[k] = -z if invert else z
    return out


def _recent_trade_date_from_daily_basic(
    token: str,
    asof_date: str,
    retries: int,
    retry_sleep_seconds: float,
) -> str:
    """回溯寻找最近可用交易日。"""

    import tushare as ts

    pro = ts.pro_api(token)
    dt = datetime.strptime(_as_yyyymmdd(asof_date), "%Y%m%d").date()
    for _ in range(20):
        td = dt.strftime("%Y%m%d")
        df = _call_with_retry(
            pro.daily_basic,
            trade_date=td,
            fields="ts_code,pe_ttm,pb,ps_ttm",
            retries=retries,
            retry_sleep_seconds=retry_sleep_seconds,
        )
        if df is not None and not df.empty:
            return td
        dt -= timedelta(days=1)
    return _as_yyyymmdd(asof_date)


def _fetch_northbound_flow(
    pro: object,
    symbols: set[str],
    asof_date: str,
    retries: int = 3,
    retry_sleep_seconds: float = 0.8,
) -> dict[str, float]:
    """北向资金：近5个交易日沪深股通十大成交股净买额。"""

    raw: dict[str, float] = {}
    dt = datetime.strptime(_as_yyyymmdd(asof_date), "%Y%m%d").date()
    for offset in range(20):
        td = (dt - timedelta(days=offset)).strftime("%Y%m%d")
        found = 0
        for mkt in ("1", "3"):  # 1=沪股通, 3=深股通
            try:
                df = _call_with_retry(
                    pro.hsgt_top10,
                    trade_date=td,
                    market_type=mkt,
                    retries=retries,
                    retry_sleep_seconds=retry_sleep_seconds,
                )
            except Exception:  # noqa: BLE001
                continue
            if df is None or df.empty:
                continue
            found += len(df)
            for _, row in df.iterrows():
                s = str(row.get("ts_code", "") or "")
                if s not in symbols:
                    continue
                net = float(row.get("net_amount") or 0.0)
                raw[s] = raw.get(s, 0.0) + net
        if found > 0:
            break
    return raw


def _fetch_margin_sentiment(
    pro: object,
    symbols: set[str],
    asof_date: str,
    retries: int = 3,
    retry_sleep_seconds: float = 0.8,
) -> dict[str, float]:
    """融资融券情绪：最近交易日融资余额 − 融券余额的截面排序。"""

    raw: dict[str, float] = {}
    dt = datetime.strptime(_as_yyyymmdd(asof_date), "%Y%m%d").date()
    for offset in range(20):
        td = (dt - timedelta(days=offset)).strftime("%Y%m%d")
        try:
            df = _call_with_retry(
                pro.margin_detail,
                trade_date=td,
                fields="ts_code,rzye,rqye",
                retries=retries,
                retry_sleep_seconds=retry_sleep_seconds,
            )
        except Exception:  # noqa: BLE001
            continue
        if df is None or df.empty:
            continue
        for _, row in df.iterrows():
            s = str(row.get("ts_code", "") or "")
            if s not in symbols:
                continue
            rzye = float(row.get("rzye") or 0.0)
            rqye = float(row.get("rqye") or 0.0)
            raw[s] = rzye - rqye
        break
    return raw


def _fetch_hsgt_institution_flow(
    pro: object,
    symbols: set[str],
    asof_date: str,
    retries: int = 3,
    retry_sleep_seconds: float = 0.8,
) -> dict[str, float]:
    """沪深港通资金总量：近5日北向净买入（市场级别汇总后按持仓辐射）。"""

    raw: dict[str, float] = {}
    dt = datetime.strptime(_as_yyyymmdd(asof_date), "%Y%m%d").date()
    total_north_net = 0.0
    days_found = 0
    for offset in range(30):
        td = (dt - timedelta(days=offset)).strftime("%Y%m%d")
        try:
            df = _call_with_retry(
                pro.moneyflow_hsgt,
                trade_date=td,
                retries=retries,
                retry_sleep_seconds=retry_sleep_seconds,
            )
        except Exception:  # noqa: BLE001
            continue
        if df is None or df.empty:
            continue
        north_money = float(df.iloc[0].get("north_money") or 0.0)
        total_north_net += north_money
        days_found += 1
        if days_found >= 5:
            break
    if days_found > 0 and symbols:
        avg_flow = total_north_net / days_found
        for s in symbols:
            raw[s] = avg_flow
    return raw


def build_multifactor_scores(
    token: str,
    symbols: list[str],
    bars_by_symbol: dict[str, list],
    asof_date: str,
    retries: int = 3,
    retry_sleep_seconds: float = 0.8,
    use_enhanced_alternative: bool = True,
    cache_dir: str | Path | None = None,
) -> dict[str, dict[str, float]]:
    """构建多因子分数：基本面 / 事件 / 另类 / 机构行为 / 筹码分布。"""

    # ── 文件缓存 ──
    if cache_dir is not None:
        import hashlib
        cache_path = Path(cache_dir)
        cache_path.mkdir(parents=True, exist_ok=True)
        key_str = ",".join(sorted(symbols)) + "|" + _as_yyyymmdd(asof_date) + "|" + str(use_enhanced_alternative)
        digest = hashlib.sha256(key_str.encode()).hexdigest()[:16]
        cache_file = cache_path / f"mf_{digest}.json"
        if cache_file.exists():
            try:
                cached = json.loads(cache_file.read_text(encoding="utf-8"))
                if isinstance(cached, dict):
                    return cached
            except Exception:  # noqa: BLE001
                pass

    try:
        import tushare as ts
    except ImportError as exc:  # pragma: no cover
        raise ImportError("tushare is required. Install with: pip install tushare") from exc

    if not symbols:
        return {}
    target = set(symbols)
    pro = ts.pro_api(token)

    # 1) 基本面因子：估值 + 盈利质量/成长（若接口可用）。
    td = _recent_trade_date_from_daily_basic(token, asof_date, retries, retry_sleep_seconds)
    basic_df = _call_with_retry(
        pro.daily_basic,
        trade_date=td,
        fields="ts_code,pe_ttm,pb,ps_ttm",
        retries=retries,
        retry_sleep_seconds=retry_sleep_seconds,
    )
    pe_raw: dict[str, float] = {}
    pb_raw: dict[str, float] = {}
    ps_raw: dict[str, float] = {}
    if basic_df is not None and not basic_df.empty:
        for _, row in basic_df.iterrows():
            s = str(row.get("ts_code", "") or "")
            if s not in target:
                continue
            pe = float(row.get("pe_ttm") or 0.0)
            pb = float(row.get("pb") or 0.0)
            ps = float(row.get("ps_ttm") or 0.0)
            if pe > 0:
                pe_raw[s] = pe
            if pb > 0:
                pb_raw[s] = pb
            if ps > 0:
                ps_raw[s] = ps
    pe_z = _zscore_by_symbol(pe_raw, invert=True)
    pb_z = _zscore_by_symbol(pb_raw, invert=True)
    ps_z = _zscore_by_symbol(ps_raw, invert=True)

    growth_raw: dict[str, float] = {}
    quality_raw: dict[str, float] = {}
    year = int(_as_yyyymmdd(asof_date)[:4])
    period = f"{year - 1}1231"
    try:
        fi_df = _call_with_retry(
            pro.fina_indicator,
            period=period,
            fields="ts_code,roe_dt,or_yoy",
            retries=retries,
            retry_sleep_seconds=retry_sleep_seconds,
        )
        if fi_df is not None and not fi_df.empty:
            for _, row in fi_df.iterrows():
                s = str(row.get("ts_code", "") or "")
                if s not in target:
                    continue
                roe = float(row.get("roe_dt") or 0.0)
                yoy = float(row.get("or_yoy") or 0.0)
                quality_raw[s] = roe
                growth_raw[s] = yoy
    except Exception as exc:  # noqa: BLE001
        # Tushare 端可能要求 ts_code，批量接口失败时降级为逐票拉取。
        _warn_once("fina_indicator_batch_fallback", "fina_indicator batch failed, fallback to per-symbol: %s", exc)
        if len(symbols) >= 50:
            _warn_once(
                "fina_indicator_skip_large_universe",
                "fina_indicator per-symbol skipped for large universe: symbols=%d >= 50",
                len(symbols),
            )
            fi_df = None
        else:
            fi_df = None
        if len(symbols) < 50:
            for s in symbols:
                try:
                    row_df = _call_with_retry(
                        pro.fina_indicator,
                        ts_code=s,
                        period=period,
                        fields="ts_code,roe_dt,or_yoy",
                        retries=retries,
                        retry_sleep_seconds=retry_sleep_seconds,
                    )
                except Exception as row_exc:  # noqa: BLE001
                    logger.debug("fina_indicator per-symbol failed: %s %s", s, row_exc)
                    continue
                if row_df is None or row_df.empty:
                    continue
                row = row_df.iloc[0]
                roe = float(row.get("roe_dt") or 0.0)
                yoy = float(row.get("or_yoy") or 0.0)
                quality_raw[s] = roe
                growth_raw[s] = yoy
    quality_z = _zscore_by_symbol(quality_raw)
    growth_z = _zscore_by_symbol(growth_raw)

    fundamental_score: dict[str, float] = {}
    for s in symbols:
        parts = [
            pe_z.get(s, 0.0),
            pb_z.get(s, 0.0),
            ps_z.get(s, 0.0),
            quality_z.get(s, 0.0),
            growth_z.get(s, 0.0),
        ]
        fundamental_score[s] = sum(parts) / len(parts)

    # 2) 事件因子：业绩预告（forecast）+ 业绩快报（express）近 180 天。
    event_raw: dict[str, float] = {s: 0.0 for s in symbols}
    asof = datetime.strptime(_as_yyyymmdd(asof_date), "%Y%m%d").date()
    start = (asof - timedelta(days=180)).strftime("%Y%m%d")
    end = asof.strftime("%Y%m%d")
    try:
        fc_df = _call_with_retry(
            pro.forecast,
            start_date=start,
            end_date=end,
            fields="ts_code,type,p_change_min,p_change_max,ann_date",
            retries=retries,
            retry_sleep_seconds=retry_sleep_seconds,
        )
        if fc_df is not None and not fc_df.empty:
            type_bias = {
                "预增": 0.8,
                "略增": 0.4,
                "续盈": 0.4,
                "扭亏": 0.6,
                "预减": -0.5,
                "略减": -0.3,
                "续亏": -0.7,
                "首亏": -0.9,
            }
            for _, row in fc_df.iterrows():
                s = str(row.get("ts_code", "") or "")
                if s not in target:
                    continue
                pmin = float(row.get("p_change_min") or 0.0)
                pmax = float(row.get("p_change_max") or 0.0)
                ann = str(row.get("ann_date", "") or "")
                t = str(row.get("type", "") or "")
                mid = (pmin + pmax) / 2.0
                bias = 0.0
                for k, v in type_bias.items():
                    if k in t:
                        bias = v
                        break
                recency = 1.0
                if len(ann) == 8 and ann.isdigit():
                    days = (asof - datetime.strptime(ann, "%Y%m%d").date()).days
                    recency = max(0.2, 1.0 - max(0, days) / 240.0)
                event_raw[s] += recency * (0.01 * mid + bias)
    except Exception as exc:  # noqa: BLE001
        # Tushare 端可能限制查询参数，批量接口失败时降级为逐票拉取。
        _warn_once("forecast_batch_fallback", "forecast batch failed, fallback to per-symbol: %s", exc)
        type_bias = {
            "预增": 0.8,
            "略增": 0.4,
            "续盈": 0.4,
            "扭亏": 0.6,
            "预减": -0.5,
            "略减": -0.3,
            "续亏": -0.7,
            "首亏": -0.9,
        }
        if len(symbols) >= 50:
            _warn_once(
                "forecast_skip_large_universe",
                "forecast per-symbol skipped for large universe: symbols=%d >= 50",
                len(symbols),
            )
        else:
            for s in symbols:
                try:
                    row_df = _call_with_retry(
                        pro.forecast,
                        ts_code=s,
                        start_date=start,
                        end_date=end,
                        fields="ts_code,type,p_change_min,p_change_max,ann_date",
                        retries=retries,
                        retry_sleep_seconds=retry_sleep_seconds,
                    )
                except Exception as row_exc:  # noqa: BLE001
                    logger.debug("forecast per-symbol failed: %s %s", s, row_exc)
                    continue
                if row_df is None or row_df.empty:
                    continue
                for _, row in row_df.iterrows():
                    pmin = float(row.get("p_change_min") or 0.0)
                    pmax = float(row.get("p_change_max") or 0.0)
                    ann = str(row.get("ann_date", "") or "")
                    t = str(row.get("type", "") or "")
                    mid = (pmin + pmax) / 2.0
                    bias = 0.0
                    for k, v in type_bias.items():
                        if k in t:
                            bias = v
                            break
                    recency = 1.0
                    if len(ann) == 8 and ann.isdigit():
                        days = (asof - datetime.strptime(ann, "%Y%m%d").date()).days
                        recency = max(0.2, 1.0 - max(0, days) / 240.0)
                    event_raw[s] += recency * (0.01 * mid + bias)
    event_score = _zscore_by_symbol(event_raw)
    # 3) 另类因子：量价微观 + (可选)资金流/筹码/股东户数增强。
    alt_price_volume_raw: dict[str, float] = {}
    for s in symbols:
        bars = bars_by_symbol.get(s, [])
        if len(bars) < 25:
            alt_price_volume_raw[s] = 0.0
            continue
        closes = [b.close for b in bars if b.close > 0]
        # T2：amounts 现在统一为「元」口径。
        # `b.amount_yuan` 由 Tushare amount(千元)×1000 得到；缺失时回退到 close × volume_shares。
        amounts = [
            (b.amount_yuan if b.amount_yuan > 0 else b.close * b.volume_shares)
            for b in bars
            if b.close > 0 and b.volume_shares > 0
        ]
        if len(closes) < 25 or len(amounts) < 25:
            alt_price_volume_raw[s] = 0.0
            continue
        ret20 = closes[-1] / closes[-21] - 1.0
        avg5 = sum(amounts[-5:]) / 5.0
        avg20 = sum(amounts[-20:]) / 20.0
        vol_boost = avg5 / max(1.0, avg20) - 1.0
        alt_price_volume_raw[s] = 0.7 * ret20 + 0.3 * vol_boost

    # 3.1 资金流：净流入与大单净流入（trade_date 横截面）。
    flow_raw: dict[str, float] = {s: 0.0 for s in symbols}
    if use_enhanced_alternative:
        try:
            mf_df = _call_with_retry(
                pro.moneyflow,
                trade_date=td,
                fields="ts_code,net_mf_amount,buy_lg_amount,sell_lg_amount,buy_elg_amount,sell_elg_amount",
                retries=retries,
                retry_sleep_seconds=retry_sleep_seconds,
            )
            if mf_df is not None and not mf_df.empty:
                for _, row in mf_df.iterrows():
                    s = str(row.get("ts_code", "") or "")
                    if s not in target:
                        continue
                    net_mf = float(row.get("net_mf_amount") or 0.0)
                    big_net = float(row.get("buy_lg_amount") or 0.0) + float(row.get("buy_elg_amount") or 0.0) - float(
                        row.get("sell_lg_amount") or 0.0
                    ) - float(row.get("sell_elg_amount") or 0.0)
                    flow_raw[s] = 0.6 * net_mf + 0.4 * big_net
        except Exception as exc:  # noqa: BLE001
            _warn_once("moneyflow_batch_fallback", "moneyflow batch failed, fallback to neutral: %s", exc)

    # 3.2 筹码分布：winner_rate + close 相对 cost_50pct（trade_date 横截面）。
    chip_raw: dict[str, float] = {s: 0.0 for s in symbols}
    close_by_symbol: dict[str, float] = {}
    for s in symbols:
        bars = bars_by_symbol.get(s, [])
        if bars:
            close_by_symbol[s] = float(bars[-1].close)
    cyq_use_proxy_only = use_enhanced_alternative and len(symbols) >= 30
    if cyq_use_proxy_only:
        _warn_once("cyq_perf_proxy_large_universe", "cyq_perf skipped for large universe: symbols=%d >= 30", len(symbols))
    elif use_enhanced_alternative:
        try:
            cyq_df = _call_with_retry(
                pro.cyq_perf,
                trade_date=td,
                fields="ts_code,winner_rate,cost_50pct",
                retries=retries,
                retry_sleep_seconds=retry_sleep_seconds,
            )
            if cyq_df is not None and not cyq_df.empty:
                for _, row in cyq_df.iterrows():
                    s = str(row.get("ts_code", "") or "")
                    if s not in target:
                        continue
                    winner_rate = float(row.get("winner_rate") or 0.0)
                    cost50 = float(row.get("cost_50pct") or 0.0)
                    close_px = float(close_by_symbol.get(s, 0.0))
                    price_vs_cost = close_px / cost50 - 1.0 if cost50 > 0 and close_px > 0 else 0.0
                    chip_raw[s] = 0.6 * (winner_rate / 100.0) + 0.4 * price_vs_cost
        except Exception as exc:  # noqa: BLE001
            _warn_once("cyq_perf_batch_fallback", "cyq_perf batch failed, fallback to proxy: %s", exc)
    if use_enhanced_alternative:
        # 限流、参数限制或显式跳过时，统一使用价格区间位置 + 波动率代理筹码舒适度。
        for s in symbols:
            if chip_raw.get(s, 0.0) != 0.0:
                continue
            bars = bars_by_symbol.get(s, [])
            if len(bars) < 60:
                continue
            closes = [b.close for b in bars if b.close > 0]
            if len(closes) < 60:
                continue
            w = closes[-60:]
            lo = min(w)
            hi = max(w)
            if hi <= lo:
                continue
            pos = (w[-1] - lo) / (hi - lo)
            rets: list[float] = []
            for i in range(1, len(w)):
                if w[i - 1] > 0:
                    rets.append(w[i] / w[i - 1] - 1.0)
            vol = statistics.pstdev(rets) if len(rets) > 2 else 0.0
            chip_raw[s] = 0.7 * pos - 0.3 * vol

    # 3.3 股东户数：户数下降视为筹码集中，赋正分（逐票、低频）。
    holder_raw: dict[str, float] = {s: 0.0 for s in symbols}
    holder_start = (asof - timedelta(days=540)).strftime("%Y%m%d")
    holder_end = asof.strftime("%Y%m%d")
    holder_symbols = symbols if use_enhanced_alternative else []
    if use_enhanced_alternative and len(symbols) > 30:
        # 股东户数接口为逐票调用，大样本下会显著拖慢构建流程，超限时按日线动量代理中性处理。
        _warn_once("holdernumber_skip_large_universe", "stk_holdernumber skipped: symbols=%d > 30", len(symbols))
        holder_symbols = []
    for s in holder_symbols:
        try:
            hn_df = _call_with_retry(
                pro.stk_holdernumber,
                ts_code=s,
                start_date=holder_start,
                end_date=holder_end,
                retries=retries,
                retry_sleep_seconds=retry_sleep_seconds,
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("stk_holdernumber failed: %s %s", s, exc)
            continue
        if hn_df is None or hn_df.empty:
            continue
        points: list[tuple[str, float]] = []
        for _, row in hn_df.iterrows():
            ann = str(row.get("ann_date", "") or "")
            num = float(row.get("holder_num") or 0.0)
            if ann and num > 0:
                points.append((ann, num))
        points.sort(key=lambda x: x[0], reverse=True)
        if len(points) >= 2 and points[0][1] > 0:
            holder_raw[s] = points[1][1] / points[0][1] - 1.0

    alt_price_volume_z = _zscore_by_symbol(alt_price_volume_raw)
    flow_z = _zscore_by_symbol(flow_raw)
    chip_z = _zscore_by_symbol(chip_raw)
    holder_z = _zscore_by_symbol(holder_raw)

    # 另类因子：量价微观（降低与 momentum 的共线性）。
    alternative_score: dict[str, float] = {}
    for s in symbols:
        alternative_score[s] = alt_price_volume_z.get(s, 0.0)

    # 4) 机构行为因子：北向资金 + 融资融券 + 沪深港通总量。
    northbound_raw: dict[str, float] = {}
    margin_raw: dict[str, float] = {}
    hsgt_flow_raw: dict[str, float] = {}
    if use_enhanced_alternative:
        try:
            northbound_raw = _fetch_northbound_flow(
                pro, target, asof_date, retries, retry_sleep_seconds,
            )
        except Exception as exc:  # noqa: BLE001
            _warn_once("northbound_flow_fail", "北向资金因子获取失败: %s", exc)
        try:
            margin_raw = _fetch_margin_sentiment(
                pro, target, asof_date, retries, retry_sleep_seconds,
            )
        except Exception as exc:  # noqa: BLE001
            _warn_once("margin_sentiment_fail", "融资融券因子获取失败: %s", exc)
        try:
            hsgt_flow_raw = _fetch_hsgt_institution_flow(
                pro, target, asof_date, retries, retry_sleep_seconds,
            )
        except Exception as exc:  # noqa: BLE001
            _warn_once("hsgt_flow_fail", "沪深港通总量因子获取失败: %s", exc)

    northbound_z = _zscore_by_symbol(northbound_raw)
    margin_z = _zscore_by_symbol(margin_raw)
    hsgt_flow_z = _zscore_by_symbol(hsgt_flow_raw)

    institutional_score: dict[str, float] = {}
    for s in symbols:
        parts = [
            northbound_z.get(s, 0.0),
            margin_z.get(s, 0.0),
            hsgt_flow_z.get(s, 0.0),
        ]
        institutional_score[s] = sum(parts) / max(1, len([p for p in parts if p != 0.0])) if any(p != 0.0 for p in parts) else 0.0

    # 5) 筹码分布因子：资金流 + 筹码峰 + 股东户数。
    chip_score: dict[str, float] = {}
    for s in symbols:
        parts = [
            flow_z.get(s, 0.0),
            chip_z.get(s, 0.0),
            holder_z.get(s, 0.0),
        ]
        chip_score[s] = sum(parts) / max(1, len([p for p in parts if p != 0.0])) if any(p != 0.0 for p in parts) else 0.0

    out: dict[str, dict[str, float]] = {}
    for s in symbols:
        out[s] = {
            "fundamental": float(fundamental_score.get(s, 0.0)),
            "event": float(event_score.get(s, 0.0)),
            "alternative": float(alternative_score.get(s, 0.0)),
            "institutional": float(institutional_score.get(s, 0.0)),
            "chip": float(chip_score.get(s, 0.0)),
        }

    # ── 写入缓存 ──
    if cache_dir is not None:
        try:
            cache_file.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    return out


def _snapshot_dates_from_bars(
    bars_by_symbol: dict[str, list],
    start_dt: date,
    end_dt: date,
    frequency: str,
) -> list[date]:
    """从行情中提取区间内因子快照时点（每月/每季度首个交易日）。"""

    freq = str(frequency or "monthly").strip().lower()
    if freq not in {"monthly", "quarterly"}:
        raise ValueError("snapshot frequency must be 'monthly' or 'quarterly'")
    all_dates = sorted({bar.dt for bars in bars_by_symbol.values() for bar in bars if start_dt <= bar.dt <= end_dt})
    out: list[date] = []
    seen: set[tuple[int, int]] = set()
    for dt in all_dates:
        if freq == "monthly":
            key = (dt.year, dt.month)
        else:
            key = (dt.year, (dt.month - 1) // 3 + 1)
        if key in seen:
            continue
        seen.add(key)
        out.append(dt)
    return out


def build_multifactor_timeline(
    *,
    token: str,
    symbols: list[str],
    bars_by_symbol: dict[str, list],
    start_date: str,
    end_date: str,
    snapshot_frequency: str = "monthly",
    retries: int = 3,
    retry_sleep_seconds: float = 0.8,
    use_enhanced_alternative: bool = True,
    cache_dir: str | Path | None = None,
) -> dict[str, object]:
    """构建多因子时间线，供回测在调仓日按日期读取（避免前视偏差）。"""

    start_dt = datetime.strptime(start_date, "%Y-%m-%d").date()
    end_dt = datetime.strptime(end_date, "%Y-%m-%d").date()
    snapshot_dates = _snapshot_dates_from_bars(
        bars_by_symbol=bars_by_symbol,
        start_dt=start_dt,
        end_dt=end_dt,
        frequency=snapshot_frequency,
    )
    timeline: dict[str, dict[str, dict[str, float]]] = {}
    for dt in snapshot_dates:
        asof = dt.isoformat()
        scores = build_multifactor_scores(
            token=token,
            symbols=symbols,
            bars_by_symbol=bars_by_symbol,
            asof_date=asof,
            retries=retries,
            retry_sleep_seconds=retry_sleep_seconds,
            use_enhanced_alternative=use_enhanced_alternative,
            cache_dir=cache_dir,
        )
        timeline[asof] = scores
    return {"__timeline__": timeline}

