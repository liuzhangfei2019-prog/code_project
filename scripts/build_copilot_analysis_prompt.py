#!/usr/bin/env python3
"""Build a Codex prompt for the daily quant analysis report."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def _load_json(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError(f"json root is not object: {path}")
    return payload


def _build_prompt(context: dict[str, Any]) -> str:
    return (
        "你现在要写一份中文的A股量化交易分析报告。\n"
        "要求：\n"
        "1. 这是一份专业交易员/研究员看的分析，不是模板摘要，不是字段翻译。\n"
        "2. 必须基于上下文给出判断、解释和意见，尤其要回答：今天总体该怎么做、真实持仓怎么处理、候选应该如何分层、风险许可意味着什么。\n"
        "3. 文案要更精简，优先写重心内容，少写铺垫和重复解释。\n"
        "4. 先给结论，再给依据；一句话能说清的，不要写成一段。\n"
        "5. 必须严格受上下文约束，不得编造不存在的持仓、收益、时间、信号或策略表现。\n"
        "6. 如果数据存在时点不一致、结果过期、真实持仓与旧跟踪结果冲突，必须明确指出，不要替系统圆过去。\n"
        "7. 只分析真实持仓，不得把候选股、watchlist、模型组合写成已持仓。\n"
        "8. 风格要专业、克制、有判断力，像盘前晨会稿或盘后复盘材料。\n"
        "9. 结构建议：总判断、持仓动作、风险许可、候选分层、执行条件、结论。\n"
        "10. 控制篇幅，避免大段空泛描述；每一节只保留最重要的2到4点。\n"
        "11. 进一步压缩成“交易员便签”风格：短句、短段、少形容词、少背景复述。\n"
        "12. 优先突出三件事：今天总判断、真实持仓动作、哪些候选能看但不能追。\n"
        "13. 除非确有必要，不要展开长段论证；一段最好不超过3句。\n"
        "14. 直接输出 Markdown 正文，不要输出 JSON，不要解释你的推理过程，不要写“根据上下文”。\n\n"
        "下面是结构化上下文：\n\n"
        + json.dumps(context, ensure_ascii=False, indent=2)
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Build prompt for Codex analysis report")
    parser.add_argument("--context", required=True, help="Path to copilot analysis context JSON")
    args = parser.parse_args()
    context = _load_json(Path(args.context))
    print(_build_prompt(context))


if __name__ == "__main__":
    main()
