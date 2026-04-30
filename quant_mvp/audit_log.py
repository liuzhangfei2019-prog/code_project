"""审计日志模块。

为每条建议生成不可变的审计记录，包含：
- 数据版本（数据截止日期、股票池快照）
- 参数版本（策略参数哈希、来源文件）
- 风险状态（当时的 risk_state、allow_new_positions）
- 生成时间戳
- 模型版本标识

审计日志按日追加写入，支持查询与回溯。
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class AuditEntry:
    """单条审计记录。"""

    # 唯一标识
    entry_id: str = ""
    timestamp: str = ""

    # 建议信息
    advice_type: str = ""  # "stock_advice" | "daily_guard" | "paper_trade"
    symbols: list[str] = field(default_factory=list)

    # 数据版本
    data_asof: str = ""  # 数据截止日期
    universe_size: int = 0
    universe_hash: str = ""  # 股票池哈希

    # 参数版本
    params_hash: str = ""  # 参数哈希
    params_source: str = ""  # 参数来源文件
    config_snapshot: dict = field(default_factory=dict)

    # 风控状态
    risk_state: str = ""
    allow_new_positions: bool = True
    maturity_stage: str = ""
    maturity_score: int = 0

    # 模型版本
    model_version: str = "quant_mvp_v1"

    # 执行结果摘要
    action_summary: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _compute_hash(data: object) -> str:
    """计算 JSON 可序列化数据的 SHA-256 短哈希。"""
    raw = json.dumps(data, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _generate_entry_id(advice_type: str, timestamp: str) -> str:
    """生成审计记录 ID。"""
    raw = f"{advice_type}:{timestamp}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def build_audit_entry(
    *,
    advice_type: str,
    symbols: list[str] | None = None,
    data_asof: str = "",
    universe_symbols: list[str] | None = None,
    params: dict | None = None,
    params_source: str = "",
    config: dict | None = None,
    risk_state: str = "NORMAL",
    allow_new_positions: bool = True,
    maturity_stage: str = "",
    maturity_score: int = 0,
    action_summary: str = "",
) -> AuditEntry:
    """构建审计记录。

    参数:
        advice_type: 建议类型（stock_advice / daily_guard / paper_trade）
        symbols: 涉及的标的列表
        data_asof: 数据截止日期
        universe_symbols: 完整股票池（用于计算哈希）
        params: 策略参数字典
        params_source: 参数来源文件路径
        config: 回测配置字典
        risk_state: 当前风险状态
        allow_new_positions: 是否允许开新仓
        maturity_stage: 成熟度阶段
        maturity_score: 成熟度得分
        action_summary: 执行摘要

    返回:
        AuditEntry
    """
    now = datetime.now().isoformat()
    entry_id = _generate_entry_id(advice_type, now)

    universe_hash = _compute_hash(sorted(universe_symbols)) if universe_symbols else ""
    params_hash = _compute_hash(params) if params else ""

    return AuditEntry(
        entry_id=entry_id,
        timestamp=now,
        advice_type=advice_type,
        symbols=list(symbols or []),
        data_asof=data_asof,
        universe_size=len(universe_symbols) if universe_symbols else 0,
        universe_hash=universe_hash,
        params_hash=params_hash,
        params_source=params_source,
        config_snapshot=dict(config) if config else {},
        risk_state=risk_state,
        allow_new_positions=allow_new_positions,
        maturity_stage=maturity_stage,
        maturity_score=maturity_score,
        action_summary=action_summary,
    )


def append_audit_log(
    entry: AuditEntry,
    log_dir: str | Path,
    max_entries: int = 2000,
) -> Path:
    """追加审计记录到日志文件。

    日志文件按 JSON Lines 格式存储，自动截断超过 max_entries 的旧记录。

    参数:
        entry: 审计记录
        log_dir: 日志目录
        max_entries: 最大保留条数

    返回:
        日志文件路径
    """
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / "audit_log.jsonl"

    new_line = json.dumps(entry.to_dict(), ensure_ascii=False)

    # 快速路径：直接追加，无需读取整个文件
    needs_truncation = False
    if log_path.exists():
        try:
            line_count = sum(1 for _ in log_path.open(encoding="utf-8"))
            needs_truncation = line_count >= max_entries
        except OSError:
            needs_truncation = False

    if not needs_truncation:
        with log_path.open("a", encoding="utf-8") as f:
            f.write(new_line + "\n")
    else:
        # 仅在需要截断时才读取全文件
        existing = [
            line
            for line in log_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        existing.append(new_line)
        existing = existing[-max_entries:]
        log_path.write_text("\n".join(existing) + "\n", encoding="utf-8")
    logger.info("审计记录 %s 已写入 %s", entry.entry_id, log_path)
    return log_path


def load_audit_log(
    log_dir: str | Path,
    limit: int = 100,
    advice_type: str = "",
) -> list[AuditEntry]:
    """读取审计日志。

    参数:
        log_dir: 日志目录
        limit: 最多返回条数（从最新开始）
        advice_type: 筛选建议类型（空字符串=不筛选）

    返回:
        AuditEntry 列表（最新在前）
    """
    log_dir = Path(log_dir)
    log_path = log_dir / "audit_log.jsonl"
    if not log_path.exists():
        return []

    lines = [
        line
        for line in log_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]

    entries: list[AuditEntry] = []
    for line in reversed(lines):
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue

        if advice_type and d.get("advice_type") != advice_type:
            continue

        # 构建 AuditEntry，忽略未知字段
        entry = AuditEntry(
            entry_id=d.get("entry_id", ""),
            timestamp=d.get("timestamp", ""),
            advice_type=d.get("advice_type", ""),
            symbols=d.get("symbols", []),
            data_asof=d.get("data_asof", ""),
            universe_size=d.get("universe_size", 0),
            universe_hash=d.get("universe_hash", ""),
            params_hash=d.get("params_hash", ""),
            params_source=d.get("params_source", ""),
            config_snapshot=d.get("config_snapshot", {}),
            risk_state=d.get("risk_state", ""),
            allow_new_positions=d.get("allow_new_positions", True),
            maturity_stage=d.get("maturity_stage", ""),
            maturity_score=d.get("maturity_score", 0),
            action_summary=d.get("action_summary", ""),
        )
        entries.append(entry)
        if len(entries) >= limit:
            break

    return entries


def query_audit_by_symbol(
    log_dir: str | Path,
    symbol: str,
    limit: int = 50,
) -> list[AuditEntry]:
    """按标的查询审计记录。"""
    all_entries = load_audit_log(log_dir, limit=9999)
    matched = [e for e in all_entries if symbol in e.symbols]
    return matched[:limit]
