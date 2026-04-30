# A股量化成熟度评估

- run_id: 20260430_084052

## 摘要
- stage: 实盘可用
- overall_score: 45
- max_score: 50
- verdict: 当前系统已具备较高成熟度，可进入更严格的仿真或小规模验证阶段。

## 结果解读
- 当前成熟阶段：实盘可用。
- 综合得分：45/50。
- 当前系统已具备较高成熟度，可进入更严格的仿真或小规模验证阶段。
- 优势：单元测试覆盖基础较完整，工程基础稳定。
- 优势：增强因子在部分窗口中展现出正向改进潜力。
- 建议：扩展时间区间与股票池，增加样本外窗口数量。
- 建议：修复 daily_pipeline 的短样本降级逻辑，避免 walk-forward 无窗口时报错。
- 建议：将成熟度评估纳入日常流水线，持续追踪阶段变化。

## 详细信息
- dimensions: [{'name': '研究有效性', 'score': 9, 'max_score': 10, 'status': '强', 'rationale': 'OOS 窗口数=17，best_final_score=1.6066，AB 正向次数=2/7。'}, {'name': '收益有效性', 'score': 9, 'max_score': 10, 'status': '强', 'rationale': '年化收益=0.1415，超额收益=1.0528，夏普=0.9200，最大回撤=-0.2449。'}, {'name': '风控有效性', 'score': 8, 'max_score': 10, 'status': '强', 'rationale': 'risk_state=NORMAL，allow_new_positions=True。'}, {'name': '工程稳定性', 'score': 10, 'max_score': 10, 'status': '强', 'rationale': 'tests_passed=47，pipeline_walkforward_ok=True。'}, {'name': '生产就绪度', 'score': 9, 'max_score': 10, 'status': '强', 'rationale': '综合研究、收益、风控、工程四项结果，并对 OOS 不足和负超额做额外扣分。'}]
- tests_passed: 47
- single_annual_return: 0.141500
- single_excess_return: 1.052800
- single_sharpe: 0.920000
- single_max_drawdown: -0.244900
- daily_guard_risk_state: NORMAL
- daily_guard_recommendation: 中性置信
- stock_advice_allow_new_positions: True
- auto_tune_best_final_score: 1.606612
- auto_tune_best_oos_window_count: 17
- factor_ab_positive_count: 2
- factor_ab_total_count: 7
- pipeline_walkforward_ok: True

## 关联文件
- single_log: reports/quant_mvp/daily_pipeline_20260430_083003/corrected_b_single.log
- daily_guard_json: reports/quant_mvp/daily_guard_latest.json
- stock_advice_json: reports/quant_mvp/stock_advice_latest.json
- daily_plan_json: reports/quant_mvp/daily_execution_plan_latest.json
- auto_tune_json: reports/quant_mvp/auto_tune_run_20260430_083537.json
- factor_ab_history: reports/quant_mvp/factor_ab_history.csv
- walkforward_log: reports/quant_mvp/daily_pipeline_20260430_083003/corrected_b_walkforward.log