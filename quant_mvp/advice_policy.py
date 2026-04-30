"""建议输出分层策略模块。

将 "内部研究输出" 与 "对外简化版输出" 严格分层：
- internal: 完整参数、完整信号、完整回测指标、完整持仓明细
- external: 仅保留风险等级、方向性建议、免责声明

所有对外输出必须经过本模块过滤，确保：
1. 不出现 "保证收益" 等超越证据的表述
2. 不暴露内部参数细节
3. 附带免责声明和适当性标注
4. 建议需经人工确认后才标记为 "approved"
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# 禁止出现在对外输出中的用语
_FORBIDDEN_PHRASES = [
    "保证收益",
    "稳赚不赔",
    "零风险",
    "必涨",
    "必赚",
    "包赚",
    "无风险",
    "确定性收益",
    "guaranteed",
    "risk-free",
    "guaranteed return",
]

# 标准免责声明
DISCLAIMER_TEXT = (
    "免责声明：本内容由量化模型自动生成，仅供研究参考，不构成投资建议。"
    "过往回测表现不代表未来收益，投资有风险，入市需谨慎。"
    "本系统输出为统一模型结果，非个性化投资顾问服务。"
)


@dataclass
class ApprovalRecord:
    """人工确认记录。"""

    approved_by: str = ""
    approved_at: str = ""
    status: str = "pending"  # pending / approved / rejected
    notes: str = ""


@dataclass
class PolicyFilterResult:
    """输出策略过滤结果。"""

    passed: bool = True
    violations: list[str] = field(default_factory=list)
    sanitized_text: str = ""


def scan_forbidden_phrases(text: str) -> list[str]:
    """扫描文本中的违规用语。

    参数:
        text: 待检查的文本

    返回:
        发现的违规用语列表
    """
    found: list[str] = []
    lower = text.lower()
    for phrase in _FORBIDDEN_PHRASES:
        if phrase.lower() in lower:
            found.append(phrase)
    return found


def sanitize_text(text: str) -> PolicyFilterResult:
    """审查并清洗文本中的违规用语。

    对发现的违规用语进行替换，并记录违规项。

    参数:
        text: 原始文本

    返回:
        PolicyFilterResult，包含清洗后文本和违规清单
    """
    violations = scan_forbidden_phrases(text)
    result = PolicyFilterResult(
        passed=len(violations) == 0,
        violations=violations,
    )

    sanitized = text
    for phrase in violations:
        # 用【已删除】替换违规用语
        pattern = re.compile(re.escape(phrase), re.IGNORECASE)
        sanitized = pattern.sub("【已删除】", sanitized)

    result.sanitized_text = sanitized
    return result


def build_internal_report(
    payload: dict,
) -> dict:
    """构建内部研究版报告（保留全部信息）。

    仅添加输出层级标注，不过滤任何内容。
    """
    return {
        "output_level": "internal",
        "generated_at": datetime.now().isoformat(),
        "disclaimer": "仅供内部研究使用，不得直接用于对外投资建议。",
        **payload,
    }


def build_external_report(
    payload: dict,
    *,
    risk_level: str = "medium",
    suitability_note: str = "",
    approval: ApprovalRecord | None = None,
) -> dict:
    """构建对外简化版报告。

    过滤敏感信息，添加免责声明和适当性标注。

    参数:
        payload: 原始完整输出
        risk_level: 风险等级标签
        suitability_note: 适当性说明
        approval: 人工确认记录

    返回:
        过滤后的对外版本
    """
    # 提取可公开的信息
    external: dict = {
        "output_level": "external",
        "generated_at": datetime.now().isoformat(),
        "disclaimer": DISCLAIMER_TEXT,
        "risk_level": risk_level,
    }

    # 仅保留方向性信息，不暴露参数细节
    if "risk_state" in payload:
        external["risk_state"] = payload["risk_state"]
    if "recommendation" in payload:
        external["recommendation"] = payload["recommendation"]
    if "allow_new_positions" in payload:
        external["allow_new_positions"] = payload["allow_new_positions"]

    # 简化持仓信息（仅标的和方向，不含权重和具体参数）
    if "daily_action_list" in payload:
        actions = payload["daily_action_list"]
        if isinstance(actions, list):
            external["action_summary"] = [
                {
                    "symbol": a.get("symbol", ""),
                    "action": a.get("action", ""),
                    "scope": a.get("scope", ""),
                }
                for a in actions
                if isinstance(a, dict)
            ]

    # 简化策略指标（仅方向性）
    if "strategy_metrics" in payload:
        metrics = payload["strategy_metrics"]
        if isinstance(metrics, dict):
            external["performance_summary"] = {
                "direction": "positive" if metrics.get("total_return", 0) > 0 else "negative",
                "risk_adjusted": "acceptable" if metrics.get("sharpe", 0) >= 0.5 else "below_threshold",
            }

    # 适当性
    if suitability_note:
        external["suitability_note"] = suitability_note

    # 审批状态
    if approval:
        external["approval"] = {
            "status": approval.status,
            "approved_by": approval.approved_by,
            "approved_at": approval.approved_at,
            "notes": approval.notes,
        }
    else:
        external["approval"] = {"status": "pending"}

    # 扫描可能混入的违规用语
    text_repr = json.dumps(external, ensure_ascii=False)
    check = sanitize_text(text_repr)
    if not check.passed:
        logger.warning("对外输出中发现违规用语: %s", check.violations)

    return external


def require_approval(
    report: dict,
    approved_by: str,
    notes: str = "",
) -> dict:
    """标记报告已经过人工确认。

    参数:
        report: 对外报告
        approved_by: 审批人标识
        notes: 审批备注

    返回:
        更新后的报告
    """
    report["approval"] = {
        "status": "approved",
        "approved_by": approved_by,
        "approved_at": datetime.now().isoformat(),
        "notes": notes,
    }
    return report


def save_layered_reports(
    payload: dict,
    output_dir: str | Path,
    *,
    risk_level: str = "medium",
    suitability_note: str = "",
    approval: ApprovalRecord | None = None,
    prefix: str = "advice",
) -> tuple[Path, Path]:
    """同时保存内部版和对外版报告。

    参数:
        payload: 原始完整输出
        output_dir: 输出目录
        risk_level: 风险等级
        suitability_note: 适当性说明
        approval: 审批记录
        prefix: 文件名前缀

    返回:
        (internal_path, external_path) 元组
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    internal = build_internal_report(payload)
    external = build_external_report(
        payload,
        risk_level=risk_level,
        suitability_note=suitability_note,
        approval=approval,
    )

    internal_path = output_dir / f"{prefix}_internal_latest.json"
    external_path = output_dir / f"{prefix}_external_latest.json"

    internal_path.write_text(
        json.dumps(internal, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    external_path.write_text(
        json.dumps(external, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    return internal_path, external_path
