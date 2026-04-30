# 回撤收敛网格结果（2026-04-01）

## 1. 任务范围

- 目标：在 `return_first` 前提下，收敛回撤（不切换 objective）。
- 网格维度：`top_n / max_weight / max_industry_weight`（并联动 `industry_dev_cap`）。
- 数据区间：`2021-01-01` ~ `2026-03-31`。
- 股票池：固定为 `reports/quant_mvp/daily_pipeline_20260401_080443/eval_universe.txt`（110只）。

## 2. 搜索配置

- 候选总数：`162`
- 二阶段评估：`12`
- 目标：`return_first`
- 额外风控参数：
  - `target_vol_annual=0.18`
  - `max_turnover_per_rebalance=0.35`
  - `drawdown_soft_threshold=-0.08`, `drawdown_soft_exposure=0.55`
  - `drawdown_hard_threshold=-0.15`, `drawdown_hard_exposure=0.30`

## 3. 最优参数（实验）

- 文件：`reports/quant_mvp/drawdown_grid_best_params_latest.json`
- 参数：
  - `lookback=40`
  - `top_n=4`
  - `max_weight=0.135`
  - `max_industry_weight=0.7`
  - `industry_dev_cap=0.5`
  - `rebalance_freq=monthly`
  - `signal_mode=mom_vol`
  - `signal_vol_lookback_days=10`
  - `signal_vol_penalty=0.5`

## 4. 指标对比（与当前线上方案）

- 当前线上（`return_first + corrected_b`）：
  - `top_n=6`, `max_weight=0.15`, `max_industry_weight=1.0`
  - `single_max_drawdown=-33.32%`
  - `wf_oos_cum_return=24.54%`
  - `wf_avg_sharpe=-0.093`
  - `stress_worst_dd=-33.54%`

- 本次网格最优（stage2）：
  - `in_sample_max_dd=-16.09%`
  - `oos_worst_dd=-6.84%`
  - `wf_oos_cum_return=43.09%`
  - `wf_avg_sharpe=0.610`
  - `stress_worst_dd=-19.29%`

## 5. 风险提示

- 参数稳定性：`stability_score=0.526`，`is_stable=false`（邻域敏感）。
- 结论：该组参数有明显“降回撤”效果，但仍需一轮独立复核（避免过拟合发布）。

## 6. 建议下一步

1. 用该参数文件跑一轮完整 `daily_pipeline`（含 `daily_guard/stock_advice`），验证门控与运行态一致性。
2. 若通过，再进入 20~60 交易日滚动纸上交易观察，再决定是否替换当前生产参数。
