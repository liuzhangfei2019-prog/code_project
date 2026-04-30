# 策略测评报告（2026-04-01 最新校准）

> 对齐产物：`reports/quant_mvp/daily_pipeline_20260401_080443/pipeline_summary.json`、`daily_guard_latest.json`、`stock_advice_latest.json`、`runtime_verification_latest.json`、`maturity_review_latest.json`。

## 1. 最新结论

1. 主流水线：`PASS`（`final_eval_tag=corrected_b`）。
2. 参数一致性：已修复并通过（pipeline / daily_guard / stock_advice 一致）。
3. 交易状态：`WARN`，允许新开仓（目标仓位 30%）。
4. 运行期健康：`overall_status=warning`（不再是 critical）。
5. 账户适配：仍为 `NOT suitable`（回撤与风险等级超出 moderate 画像）。

## 2. 本轮关键指标

| 项目 | 最新值 | 说明 |
|---|---:|---|
| Pipeline 决策 | `PASS` | 已通过门控 |
| 最终评估标签 | `corrected_b` | 纠偏后方案 |
| 单次年化 | `11.92%` | 过门槛 |
| 单次最大回撤 | `-26.97%` | 低于 -32% 门槛，但仍偏大 |
| 单次夏普 | `0.65` | 过门槛 |
| OOS 累计收益 | `38.92%` | 过门槛 |
| OOS 平均夏普 | `0.0903` | 未过 0.2（仍弱） |
| Daily Guard | `WARN` | 轻仓观察 |
| Allow New Positions | `True` | 已打开 |
| Runtime 状态 | `warning` | 漂移与因子不稳定告警 |
| Mature 阶段 | `仿真有效` | 可继续小规模验证 |

补充（2026-04-01 12:42 基线复核）：
`balanced` 目标在相同参数基线下 `decision=FAIL`，新增未通过项 `stress_worst_dd`，未优于当前 `return_first + corrected_b` 方案。

## 3. 已闭环问题

1. `strict-param-consistency` 误判问题已修复。
2. `risk_state` 从 `STOP` 修复到 `WARN`，交易开关恢复。
3. `runtime_verification` 从 `critical` 降到 `warning`。
4. `factor_ab_history.csv` 缺失导致 maturity 报错的问题已修复。

## 4. 当前剩余风险点（非流程缺陷）

1. 账户适配仍不通过：当前策略回撤约 `-25%`，高于 moderate 画像上限 `-15%`。
2. 运行态仍有漂移和因子退化（`drift_status=warning`, `factor_health=degraded`）。
3. A/B 增益证据仍弱（最新历史记录 `delta_annual_return=0.0`）。
4. 连续模拟盘验收已通过（`20` 交易日，`passed=true`，执行链路完整）。

## 5. 阶段判断

当前阶段应定义为：
**“流程闭环已完成 + 可小仓运行，但仍需做风险匹配优化（Suitability）”**。
