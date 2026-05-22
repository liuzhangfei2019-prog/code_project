# 日常流水线汇总

- run_id: 20260522_083003
- objective: return_first
- decision: PASS
- final_eval_tag: initial
- eval_universe_count: 110
- eval_universe_window: 2021-01-01 -> 2026-05-21
- eval_universe_lookback_months: 0
- max_weight_used: 0.1000
- max_industry_weight_used: 0.3000
- enable_multifactor_used: True
- signal_weight_momentum_used: 0.8000
- factor_weight_fundamental_used: 0.5000
- factor_weight_event_used: 0.2000
- factor_weight_alternative_used: 0.3000
- factor_weight_institutional_used: 0.3000
- factor_weight_chip_used: 0.2000

## Gate 明细
- single_annual_return: value=0.154634, threshold=0.100000, pass=True
- single_max_drawdown: value=-0.207815, threshold=-0.320000, pass=True
- single_sharpe: value=1.161377, threshold=0.350000, pass=True
- wf_oos_cum_return: value=0.438129, threshold=0.150000, pass=True
- wf_win_rate: value=0.588235, threshold=0.450000, pass=True
- wf_avg_sharpe: value=0.704888, threshold=0.200000, pass=True
- stress_std_sharpe: value=0.027886, threshold=0.400000, pass=True
- stress_worst_dd: value=-0.212672, threshold=-0.400000, pass=True
- oos_window_count: value=17.000000, threshold=4.000000, pass=True

## Daily Guard
- daily_guard_latest_json: reports/quant_mvp/daily_guard_latest.json

## Stock Advice
- stock_advice_latest_json: reports/quant_mvp/stock_advice_latest.json
- stock_advice_params_file: reports/quant_mvp/daily_pipeline_20260522_083003/stock_advice_params_effective.json

## Today Trade Brief
- today_trade_brief_latest_json: reports/quant_mvp/today_trade_brief_latest.json
- today_trade_brief_latest_md: reports/quant_mvp/today_trade_brief_latest.md

## Param Consistency
- is_consistent: True
- top_n: pipeline=8, daily_guard=8, stock_advice=8, consistent=True
- lookback: pipeline=20, daily_guard=20, stock_advice=20, consistent=True
- rebalance_freq: pipeline=monthly, daily_guard=monthly, stock_advice=monthly, consistent=True
- signal_mode: pipeline=mom_vol, daily_guard=mom_vol, stock_advice=mom_vol, consistent=True

## Intraday
- intraday_advice_latest_json: reports/quant_mvp/intraday_advice_latest.json
- intraday_frequency: 15m
- intraday_risk_state: WARN
- intraday_recommendation: 轻仓观察
- intraday_top3: 000725.SZ, 300274.SZ, 000333.SZ

## Benchmark Excess
- 399300.SZ: bm_total=-0.0920, bm_annual=-0.0185, excess_total=1.1916, excess_annual=0.1732
- 000905.SH: bm_total=0.2988, bm_annual=0.0520, excess_total=0.8008, excess_annual=0.1026

## Walkforward Status
- wf_available: True
- wf_status: ok

## Maturity Review
- maturity_review_latest_json: reports/quant_mvp/maturity_review_latest.json
- maturity_review_latest_md: reports/quant_mvp/maturity_review_latest.md