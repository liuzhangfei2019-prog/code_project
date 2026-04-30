# 策略自检报告

- run_id: 20260427_163002
- overall: good (73)
- statement: 可用于指导交易

## Pipeline 质量
- level: good (70)
- decision: FAIL
- final_eval_tag: initial
- eval_source_tag: initial_eval
- reason: annual=5.21%, sharpe=0.57, max_dd=-17.37%, wf_sharpe=0.51, wf_win=52.94%
- turnover_total: 16.76x
- turnover_annualized: 3.29x/year
- eval_years_estimate: 5.10
- gate_fail: single_annual_return

## 因子增强质量
- level: pass (67)
- reason: delta_ann=0.0276, delta_sharpe=0.1721, delta_dd=0.0142, diff_ratio=100.00%

## 交易就绪度
- level: ready (85)
- reason: risk_state=NORMAL, recent_sh=5.25, medium_sh=1.84, recent_dd=-2.74%
- risk_state: NORMAL
- recommendation: 中性置信
- stock_advice risk context source: daily_plan

## 待办
- 1. [P0] 修复核心 gate_fail: single_annual_return
- 2. [P1] 多因子增强优势不够强，需继续做因子稳健性筛选