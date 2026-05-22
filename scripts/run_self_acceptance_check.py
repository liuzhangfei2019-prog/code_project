"""自用直投验收清单自动复核脚本。"""

from __future__ import annotations

import ast
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path


@dataclass(slots=True)
class CheckItem:
    name: str
    status: str
    evidence: str


def _load_json(path: Path) -> dict[str, object]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
        return payload if isinstance(payload, dict) else {}
    except json.JSONDecodeError:
        return {}


def _parse_maybe_mapping(raw: object) -> dict[str, object]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            pass
        try:
            parsed = ast.literal_eval(text)
            if isinstance(parsed, dict):
                return parsed
        except (ValueError, SyntaxError):
            return {}
    return {}


def _fmt(status: bool) -> str:
    return "已完成" if status else "待办"


def _gate_rows_passed(gate: object) -> tuple[bool, list[str]]:
    """判断有效评估的 gate 行是否全部通过，避免被顶层 pipeline decision 反向污染。"""

    if not isinstance(gate, list) or not gate:
        return False, ["missing_gate"]
    failed: list[str] = []
    valid_rows = 0
    for row in gate:
        if not isinstance(row, dict):
            continue
        metric = str(row.get("metric") or "unknown_metric")
        valid_rows += 1
        if not bool(row.get("pass")):
            failed.append(metric)
    if valid_rows == 0:
        return False, ["missing_gate"]
    return not failed, failed


def _resolve_effective_eval(pipeline: dict[str, object]) -> tuple[dict[str, object], str]:
    final_tag = str(pipeline.get("final_eval_tag", "") or "").strip()
    eval_candidates: list[tuple[str, dict[str, object]]] = []
    for name in ("initial_eval", "correction_eval", "fallback_eval"):
        raw = pipeline.get(name)
        if isinstance(raw, dict):
            eval_candidates.append((name, raw))

    if final_tag:
        for name, payload in eval_candidates:
            if str(payload.get("tag", "") or "").strip() == final_tag:
                return payload, name
        if final_tag.startswith("corrected"):
            for name, payload in eval_candidates:
                if name == "correction_eval":
                    return payload, name
        if final_tag.startswith("fallback"):
            for name, payload in eval_candidates:
                if name == "fallback_eval":
                    return payload, name

    for name, payload in eval_candidates:
        if name == "initial_eval":
            return payload, name
    if eval_candidates:
        return eval_candidates[0][1], eval_candidates[0][0]
    return {}, "missing"


def build_ops_readiness_summary(items: list["CheckItem"]) -> dict[str, object]:
    """聚合 18 项验收为 pipeline gate 可消费的 ops_readiness 结构。

    T3：当前 self_acceptance 的 18 项里既包含运行期硬要求（如"运行期监控需达到可交易等级"
    "实盘前连续模拟盘验收 20~60 交易日"等），又包含工程稳定性项。pipeline 的 PASS gate
    只看回测指标，无法感知这层"运营就绪"信号，导致 pipeline decision=PASS 与 self_acceptance
    某项 FAIL 同时成立。这里把"任一非已完成项 → ops_readiness_passed=False"作为最严格的
    硬门槛输出，让 pipeline _decision_with_context 把它当 hard requirement。
    """

    failed_names: list[str] = []
    for item in items:
        if str(item.status).strip() != "已完成":
            failed_names.append(item.name)
    return {
        "ops_readiness_passed": not failed_names,
        "total_items": len(items),
        "passed_items": len(items) - len(failed_names),
        "failed_item_names": failed_names,
    }


def _parse_pytest_log(path: Path) -> tuple[bool, str]:
    """解析 pytest 日志，返回是否通过与证据文案。"""

    if not path.exists():
        return False, "缺少 reports/quant_mvp/test_latest.log"
    text = path.read_text(encoding="utf-8", errors="ignore")
    lower = text.lower()
    failed_markers = (" failed", " error", "errors=", "traceback", "exception")
    if any(marker in lower for marker in failed_markers):
        return False, "test_latest.log 存在失败或异常关键字"
    passed = re.search(r"(\d+)\s+passed", lower)
    if passed:
        return True, f"pytest passed={passed.group(1)}（来源 test_latest.log）"
    if "[100%]" in text:
        return True, "pytest 日志到达 100%（来源 test_latest.log）"
    return False, "test_latest.log 未识别到通过摘要"


def main() -> None:
    report_dir = Path("reports/quant_mvp")
    report_dir.mkdir(parents=True, exist_ok=True)

    pipeline = _load_json(report_dir / "daily_pipeline_latest" / "pipeline_summary.json")
    guard = _load_json(report_dir / "daily_guard_latest.json")
    guard_in = _load_json(report_dir / "daily_guard_internal_latest.json")
    advice = _load_json(report_dir / "stock_advice_latest.json")
    runtime = _load_json(report_dir / "runtime_verification_latest.json")
    freeze_state = _load_json(report_dir / "param_freeze_state.json")
    account_risk_state = _load_json(report_dir / "account_risk_state.json")
    paper_accept = _load_json(report_dir / "paper_trade_acceptance_latest.json")
    daily_recap = _load_json(report_dir / "daily_recap_latest.json")

    effective_eval, eval_source = _resolve_effective_eval(pipeline if isinstance(pipeline, dict) else {})
    gate = effective_eval.get("gate", []) if isinstance(effective_eval, dict) else []
    gate_by_metric = {
        str(x.get("metric")): x for x in gate if isinstance(x, dict) and x.get("metric") is not None
    }
    core_gate_passed, core_gate_failed = _gate_rows_passed(gate)

    oos_window = int(float(gate_by_metric.get("oos_window_count", {}).get("value", 0) or 0))
    decision = str(pipeline.get("decision", "UNKNOWN"))
    risk_state = str(guard_in.get("risk_state", guard.get("risk_state", "UNKNOWN")))
    allow_new_positions = bool(guard_in.get("allow_new_positions", advice.get("allow_new_positions", False)))
    overall_status = str(runtime.get("overall_status", "unknown")).lower()
    ic_rows = runtime.get("ic_tracking", [])
    any_factor_effective = False
    if isinstance(ic_rows, list):
        any_factor_effective = any(bool(row.get("is_effective")) for row in ic_rows if isinstance(row, dict))
    factor_health = str(runtime.get("factor_health", "")).lower()

    effective_params = _parse_maybe_mapping((guard.get("details") or {}).get("effective_params"))
    guard_top_n = effective_params.get("top_n")
    pipe_top_n = effective_eval.get("top_n_used")
    advice_top_n = (advice.get("params") or {}).get("top_n") if isinstance(advice.get("params"), dict) else None
    param_consistency = pipeline.get("param_consistency", {}) if isinstance(pipeline, dict) else {}
    top_n_aligned = (
        pipe_top_n is not None
        and guard_top_n is not None
        and advice_top_n is not None
        and int(pipe_top_n) == int(guard_top_n) == int(advice_top_n)
    )
    params_consistent = bool(param_consistency.get("is_consistent", False)) and top_n_aligned
    account_risk_ready = (
        isinstance(account_risk_state.get("config"), dict)
        and isinstance(account_risk_state.get("state"), dict)
        and {"daily_loss_limit_pct", "max_drawdown_limit_pct", "max_consecutive_loss_days"}
        <= set(account_risk_state.get("config", {}).keys())
    )
    paper_accept_summary = paper_accept.get("summary", {}) if isinstance(paper_accept.get("summary"), dict) else {}
    paper_accept_passed = bool(paper_accept_summary.get("passed", False))
    paper_accept_days = int(paper_accept_summary.get("consecutive_days", 0) or 0)
    recap_ready = bool(daily_recap) and (report_dir / "daily_recap.csv").exists()
    pytest_ok, pytest_evidence = _parse_pytest_log(report_dir / "test_latest.log")

    items: list[CheckItem] = [
        CheckItem(
            name="研究证据要有样本外验证（Walk-forward 多窗口）",
            status=_fmt(oos_window >= 4),
            evidence=f"oos_window_count={oos_window}, decision={decision}, eval_source={eval_source}",
        ),
        CheckItem(
            name="核心门控指标整体通过（收益、回撤、夏普、压力）",
            status=_fmt(core_gate_passed),
            evidence=(
                f"gate_passed={core_gate_passed}, failed_gate={core_gate_failed}, "
                f"pipeline decision={decision}"
            ),
        ),
        CheckItem(
            name="日常风控状态可驱动交易开关（NORMAL/WARN/STOP）",
            status=_fmt("risk_state" in guard_in and "allow_new_positions" in guard_in),
            evidence=f"risk_state={risk_state}, allow_new_positions={allow_new_positions}",
        ),
        CheckItem(
            name="当前运行状态需允许开新仓（非 STOP）",
            status=_fmt(risk_state != "STOP" and allow_new_positions),
            evidence=f"risk_state={risk_state}, allow_new_positions={allow_new_positions}",
        ),
        CheckItem(
            name="运行期监控要输出综合健康度（漂移/仓位/因子）",
            status=_fmt(bool(runtime.get("strategy_drift")) and bool(runtime.get("position_utilization")) and bool(ic_rows)),
            evidence=f"overall_status={runtime.get('overall_status', 'N/A')}",
        ),
        CheckItem(
            name="运行期监控结果需达到可交易等级（至少 warning）",
            status=_fmt(overall_status in {"ok", "warning"}),
            evidence=f"overall_status={runtime.get('overall_status', 'N/A')}",
        ),
        CheckItem(
            name="因子有效性不能“全失效”",
            status=_fmt(any_factor_effective),
            evidence=f"any_factor_effective={any_factor_effective}, factor_health={factor_health or 'N/A'}",
        ),
        CheckItem(
            name="纸上交易执行链路完整（下单、成交、拒单、对账）",
            status=_fmt(
                Path("quant_mvp/broker.py").exists()
                and Path("quant_mvp/execution.py").exists()
                and Path("scripts/run_quant_paper_trade.py").exists()
            ),
            evidence="broker.py/execution.py/run_quant_paper_trade.py",
        ),
        CheckItem(
            name="对账报告能发现超持/欠持/意外持仓",
            status=_fmt(Path("quant_mvp/reconciliation.py").exists()),
            evidence="quant_mvp/reconciliation.py",
        ),
        CheckItem(
            name="建议输出分层（内部/外部）与审计留痕",
            status=_fmt(
                (report_dir / "daily_guard_internal_latest.json").exists()
                and (report_dir / "daily_guard_external_latest.json").exists()
                and (report_dir / "audit_log.jsonl").exists()
            ),
            evidence="daily_guard_internal_latest.json/daily_guard_external_latest.json/audit_log.jsonl",
        ),
        CheckItem(
            name="参数冻结机制避免频繁过拟合调参",
            status=_fmt(bool(freeze_state.get("frozen_params")) and bool(freeze_state.get("freeze_until"))),
            evidence=f"freeze_until={freeze_state.get('freeze_until', 'N/A')}",
        ),
        CheckItem(
            name="关键报告参数口径一致（pipeline / daily_guard / stock_advice）",
            status=_fmt(params_consistent),
            evidence=(
                f"param_consistency={param_consistency.get('is_consistent', 'N/A')}, "
                f"top_n pipeline={pipe_top_n}, daily_guard={guard_top_n}, stock_advice={advice_top_n}"
            ),
        ),
        CheckItem(
            name="数据质量校验与过期告警",
            status=_fmt(Path("quant_mvp/validation.py").exists() and Path("quant_mvp/safe_io.py").exists()),
            evidence="quant_mvp/validation.py + quant_mvp/safe_io.py",
        ),
        CheckItem(
            name="工程稳定性（测试覆盖核心链路）",
            status=_fmt(pytest_ok),
            evidence=pytest_evidence,
        ),
        CheckItem(
            name="自用账户级硬风控限额 + 自动停机",
            status=_fmt(account_risk_ready),
            evidence=(
                "account_risk_state.json loaded"
                if account_risk_ready
                else "缺少 account_risk_state.json 或阈值字段不完整"
            ),
        ),
        CheckItem(
            name="人工确认闸门（下单前确认）",
            status=_fmt(Path("quant_mvp/advice_policy.py").exists()),
            evidence="quant_mvp/advice_policy.py",
        ),
        CheckItem(
            name="实盘前连续模拟盘验收（20~60 交易日）",
            status=_fmt(paper_accept_passed and paper_accept_days >= 20),
            evidence=f"paper_trade_acceptance_latest.json: passed={paper_accept_passed}, days={paper_accept_days}",
        ),
        CheckItem(
            name="自用运营日志（每日建议、执行、偏差、复盘）",
            status=_fmt(recap_ready),
            evidence=(
                "daily_recap_latest.json + daily_recap.csv"
                if recap_ready
                else "缺少 daily_recap_latest.json 或 daily_recap.csv"
            ),
        ),
    ]

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_json = report_dir / "self_acceptance_check_latest.json"
    out_md = report_dir / "self_acceptance_check_latest.md"
    out_hist_json = report_dir / f"self_acceptance_check_{ts}.json"
    out_hist_md = report_dir / f"self_acceptance_check_{ts}.md"

    summary = build_ops_readiness_summary(items)

    payload = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "items": [asdict(item) for item in items],
        "summary": summary,
    }
    out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    out_hist_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # T3：让 pipeline 可以低成本读到聚合后的"运营就绪"硬门槛信号。
    summary_path = report_dir / "self_acceptance_summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "generated_at": datetime.now().isoformat(timespec="seconds"),
                **summary,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    lines = ["# 自用直投验收清单（自动复核）", ""]
    for idx, item in enumerate(items, start=1):
        lines.append(f"{idx}. {item.name}")
        lines.append(f"状态：{item.status}")
        lines.append(f"证据：{item.evidence}")
        lines.append("")
    lines.extend(
        [
            "## 运营就绪汇总（供 pipeline gate 消费）",
            f"- ops_readiness_passed: {summary['ops_readiness_passed']}",
            f"- total_items: {summary['total_items']}",
            f"- passed_items: {summary['passed_items']}",
            f"- failed_items: {len(summary['failed_item_names'])}",
        ]
    )
    if summary["failed_item_names"]:
        lines.append("- 未通过项：")
        for name in summary["failed_item_names"]:
            lines.append(f"  - {name}")
    out_md.write_text("\n".join(lines), encoding="utf-8")
    out_hist_md.write_text("\n".join(lines), encoding="utf-8")

    print(out_json)
    print(out_md)
    print(summary_path)


if __name__ == "__main__":
    main()
