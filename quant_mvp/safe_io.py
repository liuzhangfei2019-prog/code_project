"""原子文件写入与告警通知工具模块。

提供：
1. 原子写入（write-to-temp + rename）防止文件损坏
2. 告警通知（日志 + 本地文件 + 可选 Webhook）
"""

from __future__ import annotations

import json
import logging
import urllib.request
import urllib.error
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


# ─── 原子文件写入 ───────────────────────────────────────────────────────────


def atomic_write_text(path: str | Path, content: str, encoding: str = "utf-8") -> None:
    """原子写入文本文件：先写临时文件再 rename，防止中途写入失败导致数据丢失。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    try:
        tmp.write_text(content, encoding=encoding)
        tmp.replace(target)
    except BaseException:
        # 清理临时文件
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
        raise


def atomic_write_json(path: str | Path, data: Any, **kwargs) -> None:
    """原子写入 JSON 文件。"""
    content = json.dumps(data, ensure_ascii=False, indent=2, default=str, **kwargs)
    atomic_write_text(path, content)


# ─── 告警通知 ───────────────────────────────────────────────────────────────


ALERT_LEVELS = ("INFO", "WARN", "CRITICAL")


def _format_alert(
    level: str,
    title: str,
    message: str,
    details: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """构建标准化告警消息。"""
    return {
        "level": level,
        "title": title,
        "message": message,
        "details": details or {},
        "timestamp": datetime.now().isoformat(timespec="seconds"),
    }


def send_alert(
    level: str,
    title: str,
    message: str,
    *,
    details: dict[str, Any] | None = None,
    alert_log_dir: str | Path | None = None,
    webhook_url: str | None = None,
) -> None:
    """发送告警通知。

    渠道：
    1. 日志输出（始终）
    2. 本地 JSON 文件归档（如指定 alert_log_dir）
    3. Webhook POST（如指定 webhook_url）

    Args:
        level: 告警级别 INFO/WARN/CRITICAL
        title: 告警标题
        message: 告警内容
        details: 附加数据
        alert_log_dir: 告警日志目录
        webhook_url: Webhook 通知 URL
    """
    alert = _format_alert(level, title, message, details)

    # 1. 日志输出
    log_fn = {
        "INFO": logger.info,
        "WARN": logger.warning,
        "CRITICAL": logger.critical,
    }.get(level, logger.warning)
    log_fn("[ALERT-%s] %s: %s", level, title, message)

    # 2. 本地文件归档
    if alert_log_dir:
        alert_dir = Path(alert_log_dir)
        alert_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        alert_file = alert_dir / f"alert_{level}_{ts}.json"
        try:
            atomic_write_json(alert_file, alert)
        except OSError as exc:
            logger.error("告警文件写入失败: %s", exc)

    # 3. Webhook
    if webhook_url:
        _send_webhook(webhook_url, alert)


def _send_webhook(url: str, payload: dict[str, Any]) -> None:
    """通过 HTTP POST 发送 Webhook 通知。"""
    try:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status >= 400:
                logger.warning("Webhook 返回 %s", resp.status)
    except (urllib.error.URLError, OSError) as exc:
        logger.warning("Webhook 发送失败: %s", exc)


# ─── 管线级告警辅助 ──────────────────────────────────────────────────────────


def alert_risk_state(
    risk_state: str,
    *,
    sharpe: float = 0.0,
    drawdown: float = 0.0,
    alert_log_dir: str | Path | None = None,
    webhook_url: str | None = None,
) -> None:
    """风险状态告警。"""
    if risk_state == "STOP":
        send_alert(
            "CRITICAL",
            "风险状态: STOP",
            f"策略触发硬止损，夏普={sharpe:.2f}，回撤={drawdown:.2%}",
            details={"sharpe": sharpe, "drawdown": drawdown},
            alert_log_dir=alert_log_dir,
            webhook_url=webhook_url,
        )
    elif risk_state == "WARN":
        send_alert(
            "WARN",
            "风险状态: WARN",
            f"策略进入警告区，夏普={sharpe:.2f}，回撤={drawdown:.2%}",
            details={"sharpe": sharpe, "drawdown": drawdown},
            alert_log_dir=alert_log_dir,
            webhook_url=webhook_url,
        )


def alert_data_stale(
    days_stale: int,
    latest_date: str,
    *,
    alert_log_dir: str | Path | None = None,
    webhook_url: str | None = None,
) -> None:
    """数据过期告警。"""
    if days_stale > 3:
        send_alert(
            "WARN",
            "数据过期",
            f"数据最新日期 {latest_date}，已过期 {days_stale} 天",
            details={"days_stale": days_stale, "latest_date": latest_date},
            alert_log_dir=alert_log_dir,
            webhook_url=webhook_url,
        )


def alert_gate_fail(
    failed_metrics: list[str],
    *,
    alert_log_dir: str | Path | None = None,
    webhook_url: str | None = None,
) -> None:
    """Gate 未通过告警。"""
    send_alert(
        "WARN",
        "Gate 门控未通过",
        f"未通过指标: {', '.join(failed_metrics)}",
        details={"failed_metrics": failed_metrics},
        alert_log_dir=alert_log_dir,
        webhook_url=webhook_url,
    )


def alert_large_slippage(
    symbol: str,
    expected_price: float,
    actual_price: float,
    *,
    alert_log_dir: str | Path | None = None,
    webhook_url: str | None = None,
) -> None:
    """大额滑点告警。"""
    slippage = abs(actual_price / expected_price - 1.0) if expected_price > 0 else 0.0
    if slippage > 0.02:  # 超过 2% 的滑点
        send_alert(
            "WARN",
            "大额滑点",
            f"{symbol}: 预期={expected_price:.2f}, 实际={actual_price:.2f}, 滑点={slippage:.2%}",
            details={"symbol": symbol, "expected": expected_price,
                     "actual": actual_price, "slippage": slippage},
            alert_log_dir=alert_log_dir,
            webhook_url=webhook_url,
        )
