# 策略自检报告

- run_id: 20260518_163001
- overall: good (73)
- statement: 可用于指导交易

## Pipeline 质量
- level: excellent (100)
- decision: PASS
- final_eval_tag: initial
- eval_source_tag: initial_eval
- reason: annual=24.07%, sharpe=1.42, max_dd=-22.40%, wf_sharpe=0.57, wf_win=64.71%
- turnover_total: 31.50x
- turnover_annualized: 6.12x/year
- eval_years_estimate: 5.15
- gate_fail: none

## 因子增强质量
- level: weak (22)
- reason: delta_ann=-0.0089, delta_sharpe=-0.0837, delta_dd=0.0047, diff_ratio=100.00%

## 交易就绪度
- level: ready (85)
- reason: risk_state=NORMAL, recent_sh=1.52, medium_sh=0.15, recent_dd=-3.65%
- risk_state: NORMAL
- recommendation: 中高置信
- stock_advice risk context source: daily_plan

## 待办
- 1. [P1] 多因子增强优势不够强，需继续做因子稳健性筛选