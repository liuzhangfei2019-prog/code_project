"""Token 池：RoundRobin 轮询 + 独立令牌桶 + 故障摘除。"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field

import tushare as ts

from . import config as cfg

logger = logging.getLogger(__name__)

# 权限不足关键词（不摘除 token，所有 token 同权限）
_PERMISSION_KEYWORDS = ("权限", "没有权限", "没权限", "permission", "not authorized", "积分")
# 认证失败关键词（该 token 失效，摘除）
_AUTH_FAIL_KEYWORDS = ("token", "invalid", "非法", "无效")


def _is_permission_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(k in msg for k in _PERMISSION_KEYWORDS)


def _is_auth_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(k in msg for k in _AUTH_FAIL_KEYWORDS) and "token" in msg


def _is_rate_limit_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "每分钟" in msg or "频次" in msg or "rate" in msg or "limit" in msg


def _is_network_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "timed out" in msg
        or "connectionerror" in msg
        or "connection error" in msg
        or "connection refused" in msg
        or "remotedisconnected" in msg
        or "incompleteread" in msg
        or "connection broken" in msg
        or "服务暂时不可用" in str(exc)
        or "service unavailable" in msg
    )


@dataclass
class _TokenEntry:
    token: str
    pro: object                      # tushare pro_api 对象
    active: bool = True
    fail_count: int = 0
    _last_call_ts: list[float] = field(default_factory=list)  # 滑动窗口记录
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def acquire(self, rate_per_min: int) -> None:
        """阻塞直到令牌桶有余量（滑动窗口算法）。"""
        window = 60.0
        interval = window / rate_per_min
        while True:
            with self._lock:
                now = time.monotonic()
                # 移除窗口外的记录
                self._last_call_ts = [t for t in self._last_call_ts if now - t < window]
                if len(self._last_call_ts) < rate_per_min:
                    self._last_call_ts.append(now)
                    return
            time.sleep(interval * 0.5)


def _apply_api_url(api_url: str) -> None:
    """覆盖 tushare DataApi 的请求地址（类变量）。"""
    if not api_url:
        return
    from tushare.pro.client import DataApi
    # __http_url 是 name-mangled 私有变量
    # SDK 拼接方式: f"{__http_url}/{api_name}"
    # 官方默认值: http://api.waditu.com/dataapi -> 实际请求 /dataapi/{api_name}
    # 自定义服务路径: {base}/{api_name}，因此 __http_url 应设为不带 /dataapi 后缀的根地址
    DataApi._DataApi__http_url = api_url.rstrip("/")
    logger.info("Tushare API URL 已覆盖为: %s", DataApi._DataApi__http_url)


class TokenPool:
    """线程安全的 Token 池，RoundRobin 轮询，支持故障摘除。"""

    def __init__(self, token_configs: list[tuple[str, str]], rate_per_min: int = 200) -> None:
        """token_configs: [(api_url, token), ...]，api_url 空字符串=官方地址。"""
        if not token_configs:
            raise ValueError("至少需要一个 Tushare Token，请设置 TUSHARE_TOKENS 或 TUSHARE_TOKEN 环境变量。")
        self._rate = rate_per_min
        self._entries: list[_TokenEntry] = []
        for api_url, tok in token_configs:
            pro = ts.pro_api(tok, timeout=120)
            if api_url:
                # 设置实例级属性，不影响其他 pro 对象（名称修饰后的私有变量）
                pro._DataApi__http_url = api_url.rstrip("/")
                logger.info("Token ***%s → %s", tok[-6:], api_url)
            else:
                logger.info("Token ***%s → 官方 Tushare API", tok[-6:])
            self._entries.append(_TokenEntry(token=tok, pro=pro))
        self._idx = 0
        self._lock = threading.Lock()
        logger.info("TokenPool 初始化完成，共 %d 个 token，聚合频次上限 %d 次/分钟",
                    len(token_configs), rate_per_min * len(token_configs))

    @property
    def active_count(self) -> int:
        return sum(1 for e in self._entries if e.active)

    def acquire(self) -> _TokenEntry:
        """获取下一个可用的 token entry，已限速。"""
        attempts = 0
        total = len(self._entries)
        while True:
            with self._lock:
                active = [e for e in self._entries if e.active]
                if not active:
                    raise RuntimeError("所有 Token 均已失效，无法继续拉取数据。")
                entry = active[self._idx % len(active)]
                self._idx = (self._idx + 1) % len(active)
            entry.acquire(self._rate)
            if entry.active:
                return entry
            attempts += 1
            if attempts > total * 2:
                raise RuntimeError("找不到可用 Token。")

    def on_success(self, entry: _TokenEntry) -> None:
        entry.fail_count = 0

    def on_error(self, entry: _TokenEntry, exc: Exception) -> str:
        """
        处理调用错误，返回错误分类：
        'permission' | 'rate_limit' | 'auth' | 'other'
        """
        if _is_permission_error(exc):
            return "permission"
        if _is_rate_limit_error(exc):
            logger.warning("Token ***%s 触发频次限制，等待 60s", entry.token[-6:])
            time.sleep(60)
            return "rate_limit"
        if _is_network_error(exc):
            return "network_error"
        if _is_auth_error(exc):
            entry.fail_count += 1
            if entry.fail_count >= 3:
                entry.active = False
                logger.error("Token ***%s 连续认证失败 %d 次，已摘除，剩余可用 %d 个",
                             entry.token[-6:], entry.fail_count, self.active_count)
            return "auth"
        entry.fail_count += 1
        return "other"


# 全局单例（懒加载）
_pool: TokenPool | None = None
_pool_lock = threading.Lock()


def get_pool() -> TokenPool:
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                token_configs = cfg.get_token_configs()
                _pool = TokenPool(
                    token_configs,
                    rate_per_min=cfg.RATE_LIMIT_PER_MIN,
                )
    return _pool
