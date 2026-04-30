"""全局配置：StarRocks 连接参数、历史起点、日志。"""
from __future__ import annotations

import logging
import os
from pathlib import Path

# 自动加载项目根目录下的 .env 文件（不依赖第三方包）
_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
if _ENV_FILE.exists():
    with open(_ENV_FILE) as _f:
        for _line in _f:
            _line = _line.strip()
            if not _line or _line.startswith("#") or "=" not in _line:
                continue
            _k, _, _v = _line.partition("=")
            _k = _k.strip()
            _v = _v.strip().strip('"').strip("'")
            if _k:  # .env 文件显式配置时覆盖环境变量
                os.environ[_k] = _v

# ──────────────────────────────────────────────
# StarRocks 连接参数
# ──────────────────────────────────────────────
SR_HOST = os.getenv("SR_HOST", "127.0.0.1")
SR_PORT = int(os.getenv("SR_PORT", "9030"))          # MySQL 协议端口
SR_HTTP_PORT = int(os.getenv("SR_HTTP_PORT", "8030")) # Stream Load HTTP 端口
SR_USER = os.getenv("SR_USER", "root")
SR_PASSWORD = os.getenv("SR_PASSWORD", "12345")
SR_DATABASE = os.getenv("SR_DATABASE", "tushare")

# ──────────────────────────────────────────────
# Tushare API 服务地址（默认官方，可指向私有代理）
# ──────────────────────────────────────────────
TUSHARE_API_URL = os.getenv("TUSHARE_API_URL", "").strip()  # 空字符串=使用官方地址

# ──────────────────────────────────────────────
# Tushare Token（支持多 Token 池）
#   TUSHARE_TOKENS=token1,token2         使用 TUSHARE_API_URL（代理）
#   TUSHARE_OFFICIAL_TOKENS=token3,token4  使用官方 Tushare API
#   或 TUSHARE_TOKEN=token1（单个，兼容旧配置）
# ──────────────────────────────────────────────
def get_token_configs() -> list[tuple[str, str]]:
    """返回 (api_url, token) 列表。api_url 空字符串=官方地址。"""
    result: list[tuple[str, str]] = []
    proxy_url = TUSHARE_API_URL
    raw = os.getenv("TUSHARE_TOKENS", "").strip()
    if raw:
        for t in raw.split(","):
            t = t.strip()
            if t:
                result.append((proxy_url, t))
    else:
        single = os.getenv("TUSHARE_TOKEN", "").strip()
        if single:
            result.append((proxy_url, single))
    official = os.getenv("TUSHARE_OFFICIAL_TOKENS", "").strip()
    for t in official.split(","):
        t = t.strip()
        if t:
            result.append(("", t))  # 空字符串=官方 Tushare API
    return result


def get_tokens() -> list[str]:
    return [tok for _, tok in get_token_configs()]

# ──────────────────────────────────────────────
# 历史拉取起点
# ──────────────────────────────────────────────
HISTORY_START = os.getenv("TUSHARE_HISTORY_START", "20150101")

# ──────────────────────────────────────────────
# 并发配置
# ──────────────────────────────────────────────
# 接口级并发数（同时拉几个接口）
API_CONCURRENCY = int(os.getenv("API_CONCURRENCY", "3"))
# per_date 模式内部并发数（同一接口多日并行拉取）
PER_DATE_CONCURRENCY = int(os.getenv("PER_DATE_CONCURRENCY", "4"))
# 每个 Token 每分钟最大调用次数（2000积分约200次/分）
RATE_LIMIT_PER_MIN = int(os.getenv("RATE_LIMIT_PER_MIN", "200"))
# Stream Load 单批次最大行数
STREAM_LOAD_CHUNK = int(os.getenv("STREAM_LOAD_CHUNK", "50000"))
# BE 磁盘使用率告警阈值（%），超过时写入前暂停 30s
SR_DISK_WARN_PCT = int(os.getenv("SR_DISK_WARN_PCT", "80"))

# ──────────────────────────────────────────────
# 日志
# ──────────────────────────────────────────────
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

def setup_logging() -> None:
    logging.basicConfig(
        level=getattr(logging, LOG_LEVEL, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
