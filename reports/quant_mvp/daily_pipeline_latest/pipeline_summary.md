# 日常流水线汇总

- run_id: 20260430_083003
- objective: return_first
- decision: PASS
- final_eval_tag: corrected_b
- eval_universe_count: 110
- eval_universe_window: 2025-05-01 -> 2026-04-29
- eval_universe_lookback_months: 12
- max_weight_used: 0.0950
- max_industry_weight_used: 0.2850
- enable_multifactor_used: True
- signal_weight_momentum_used: 0.8000
- factor_weight_fundamental_used: 0.6000
- factor_weight_event_used: 0.1700
- factor_weight_alternative_used: 0.2550
- factor_weight_institutional_used: 0.3300
- factor_weight_chip_used: 0.2200

## Gate 明细
- single_annual_return: value=0.141516, threshold=0.100000, pass=True
- single_max_drawdown: value=-0.244886, threshold=-0.320000, pass=True
- single_sharpe: value=0.915737, threshold=0.350000, pass=True
- wf_oos_cum_return: value=0.457102, threshold=0.150000, pass=True
- wf_win_rate: value=0.470588, threshold=0.450000, pass=True
- wf_avg_sharpe: value=0.441826, threshold=0.200000, pass=True
- stress_std_sharpe: value=0.068706, threshold=0.400000, pass=True
- stress_worst_dd: value=-0.249860, threshold=-0.400000, pass=True
- oos_window_count: value=17.000000, threshold=4.000000, pass=True

- correction_decision: PASS

## Daily Guard
- daily_guard_latest_json: reports/quant_mvp/daily_guard_latest.json

## Stock Advice
- stock_advice_latest_json: reports/quant_mvp/stock_advice_latest.json
- stock_advice_params_file: reports/quant_mvp/daily_pipeline_20260430_083003/stock_advice_params_effective.json

## Today Trade Brief
- today_trade_brief_latest_json: reports/quant_mvp/today_trade_brief_latest.json
- today_trade_brief_latest_md: reports/quant_mvp/today_trade_brief_latest.md

## Param Consistency
- is_consistent: True
- top_n: pipeline=7, daily_guard=7, stock_advice=7, consistent=True
- lookback: pipeline=60, daily_guard=60, stock_advice=60, consistent=True
- rebalance_freq: pipeline=weekly, daily_guard=weekly, stock_advice=weekly, consistent=True
- signal_mode: pipeline=mom_vol, daily_guard=mom_vol, stock_advice=mom_vol, consistent=True

## Intraday
- intraday_advice_latest_json: reports/quant_mvp/intraday_advice_latest.json
- intraday_frequency: 15m
- intraday_risk_state: NORMAL
- intraday_recommendation: 中性置信
- intraday_top3: 600522.SH, 601869.SH, 002407.SZ

## Benchmark Excess
- 399300.SZ: bm_total=-0.0868, bm_annual=-0.0176, excess_total=1.0528, excess_annual=0.1591
- 000905.SH: bm_total=0.2869, bm_annual=0.0506, excess_total=0.6791, excess_annual=0.0909

## Walkforward Status
- wf_available: True
- wf_status: ok

## Maturity Review
- maturity_review_latest_json: reports/quant_mvp/maturity_review_latest.json
- maturity_review_latest_md: reports/quant_mvp/maturity_review_latest.md