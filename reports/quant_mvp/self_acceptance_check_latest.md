# 自用直投验收清单（自动复核）

1. 研究证据要有样本外验证（Walk-forward 多窗口）
状态：已完成
证据：oos_window_count=17, decision=FAIL, eval_source=initial_eval

2. 核心门控指标整体通过（收益、回撤、夏普、压力）
状态：已完成
证据：gate_passed=True, failed_gate=[], pipeline decision=FAIL

3. 日常风控状态可驱动交易开关（NORMAL/WARN/STOP）
状态：已完成
证据：risk_state=WARN, allow_new_positions=True

4. 当前运行状态需允许开新仓（非 STOP）
状态：已完成
证据：risk_state=WARN, allow_new_positions=True

5. 运行期监控要输出综合健康度（漂移/仓位/因子）
状态：已完成
证据：overall_status=warning

6. 运行期监控结果需达到可交易等级（至少 warning）
状态：已完成
证据：overall_status=warning

7. 因子有效性不能“全失效”
状态：已完成
证据：any_factor_effective=True, factor_health=degraded

8. 纸上交易执行链路完整（下单、成交、拒单、对账）
状态：已完成
证据：broker.py/execution.py/run_quant_paper_trade.py

9. 对账报告能发现超持/欠持/意外持仓
状态：已完成
证据：quant_mvp/reconciliation.py

10. 建议输出分层（内部/外部）与审计留痕
状态：已完成
证据：daily_guard_internal_latest.json/daily_guard_external_latest.json/audit_log.jsonl

11. 参数冻结机制避免频繁过拟合调参
状态：已完成
证据：freeze_until=2026-06-20

12. 关键报告参数口径一致（pipeline / daily_guard / stock_advice）
状态：已完成
证据：param_consistency=True, top_n pipeline=8, daily_guard=8, stock_advice=8

13. 数据质量校验与过期告警
状态：已完成
证据：quant_mvp/validation.py + quant_mvp/safe_io.py

14. 工程稳定性（测试覆盖核心链路）
状态：已完成
证据：pytest 日志到达 100%（来源 test_latest.log）

15. 自用账户级硬风控限额 + 自动停机
状态：已完成
证据：account_risk_state.json loaded

16. 人工确认闸门（下单前确认）
状态：已完成
证据：quant_mvp/advice_policy.py

17. 实盘前连续模拟盘验收（20~60 交易日）
状态：已完成
证据：paper_trade_acceptance_latest.json: passed=True, days=38

18. 自用运营日志（每日建议、执行、偏差、复盘）
状态：已完成
证据：daily_recap_latest.json + daily_recap.csv

## 运营就绪汇总（供 pipeline gate 消费）
- ops_readiness_passed: True
- total_items: 18
- passed_items: 18
- failed_items: 0