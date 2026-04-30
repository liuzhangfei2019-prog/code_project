# 策略优化建议（2026-04-01 执行版）

## 1. 当前状态快照

1. `pipeline`: `PASS`（`corrected_b`）。
2. `daily_guard`: `WARN`，`allow_new_positions=True`，目标仓位 30%。
3. `runtime_verification`: `warning`（漂移 + 因子不稳定）。
4. `suitability`: `NOT suitable`（moderate 画像下回撤超限）。

## 2. 已完成项（本轮）

1. 参数一致性（pipeline/daily_guard/stock_advice）已闭环。
2. 运行期监控从 `critical` 调整为分级 `warning`。
3. 交易开关已从 STOP 恢复到 WARN 小仓模式。
4. 账户级硬风控模块已接入纸上交易链路（单日亏损/最大回撤/连续亏损停机）。
5. 连续模拟盘验收脚本已补齐（`paper_trade_acceptance_latest.*`）。
6. A/B 有效性判定已增强（零增益也会判 `invalid_ab_test`）。
7. 连续模拟盘验收已达标（`20` 交易日，`passed=true`，拒单率 `4.17%`，对账清洁率 `90%`）。

## 3. 剩余高优先级任务（策略效果层）

说明（2026-04-01 新验证）：  
`objective=balanced` 的快速闭环结果为 `FAIL`，且门控新增 `stress_worst_dd` 未通过；因此短期不建议直接切换 objective，应继续做“参数收敛降回撤”而非仅切目标函数。

### A. 回撤约束收敛到账户可接受区间

目标：把策略最大回撤从当前约 `-25%` 收敛至 `-15%` 附近。  
建议动作：
1. 收紧组合权重与行业权重（先压风险，再看收益）。
2. 提高回撤保护强度（soft/hard threshold 与 exposure 限幅）。
3. 固定周/月调仓并降低单次换手上限，减少冲击和回撤放大。

### B. 运行态稳定性提升

目标：`runtime_verification` 连续运行保持 `warning/ok`，并减少漂移告警频率。  
建议动作：
1. 以滚动窗口复核 `wf_avg_sharpe`，将其作为下一轮调参硬约束之一。
2. 对因子有效性采用分层淘汰，优先剔除长期负 IC_IR 因子。
3. 增加漂移恢复条件（例如近 20 日夏普回升才恢复更高仓位）。

### C. Suitability 风险画像匹配

目标：将 `NOT suitable` 收敛为 `suitable`。  
建议动作：
1. 保持 `WARN` 小仓运行，降低仓位波动峰值。
2. 以回撤约束优先于收益目标做一轮参数重估。
3. 当最大回撤持续收敛至画像阈值以内后再评估提升仓位。

## 4. 执行顺序建议

1. 优先推进回撤收敛参数组（风险优先，不追求短期收益最优）。
2. 并行持续跑纸上交易，滚动更新验收与复盘。
3. 基于新样本复核 suitability，再决定是否进入更高仓位。
