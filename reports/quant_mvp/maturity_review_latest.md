# A股量化成熟度评估

- run_id: 20260522_084120

## 摘要
- stage: 仿真有效
- overall_score: 42
- max_score: 50
- verdict: 当前系统已具备较高成熟度，可进入更严格的仿真或小规模验证阶段。

## 结果解读
- 当前成熟阶段：仿真有效。
- 综合得分：42/50。
- 当前系统已具备较高成熟度，可进入更严格的仿真或小规模验证阶段。
- 优势：单元测试覆盖基础较完整，工程基础稳定。
- 优势：增强因子在部分窗口中展现出正向改进潜力。
- 建议：扩展时间区间与股票池，增加样本外窗口数量。
- 建议：修复 daily_pipeline 的短样本降级逻辑，避免 walk-forward 无窗口时报错。
- 建议：将成熟度评估纳入日常流水线，持续追踪阶段变化。

## 详细信息
- dimensions: [{'name': '研究有效性', 'score': 9, 'max_score': 10, 'status': '强', 'rationale': 'OOS 窗口数=17，best_final_score=0.8333，AB 正向次数=2/8。'}, {'name': '收益有效性', 'score': 9, 'max_score': 10, 'status': '强', 'rationale': '年化收益=0.1546，超额收益=1.1916，夏普=1.1600，最大回撤=-0.2078。'}, {'name': '风控有效性', 'score': 6, 'max_score': 10, 'status': '中', 'rationale': 'risk_state=WARN，allow_new_positions=True。'}, {'name': '工程稳定性', 'score': 10, 'max_score': 10, 'status': '强', 'rationale': 'tests_passed=47，pipeline_walkforward_ok=True。'}, {'name': '生产就绪度', 'score': 8, 'max_score': 10, 'status': '强', 'rationale': '综合研究、收益、风控、工程四项结果，并对 OOS 不足和负超额做额外扣分。'}]
- tests_passed: 47
- single_annual_return: 0.154600
- single_excess_return: 1.191600
- single_sharpe: 1.160000
- single_max_drawdown: -0.207800
- daily_guard_risk_state: WARN
- daily_guard_recommendation: 轻仓观察
- stock_advice_allow_new_positions: True
- auto_tune_best_final_score: 0.833346
- auto_tune_best_oos_window_count: 17
- factor_ab_positive_count: 2
- factor_ab_total_count: 8
- pipeline_walkforward_ok: True

## 关联文件
- single_log: reports/quant_mvp/daily_pipeline_20260522_083003/initial_single.log
- daily_guard_json: reports/quant_mvp/daily_guard_latest.json
- stock_advice_json: reports/quant_mvp/stock_advice_latest.json
- daily_plan_json: reports/quant_mvp/daily_execution_plan_latest.json
- auto_tune_json: reports/quant_mvp/auto_tune_run_20260522_083919.json
- factor_ab_history: reports/quant_mvp/factor_ab_history.csv
- walkforward_log: reports/quant_mvp/daily_pipeline_20260522_083003/initial_walkforward.log