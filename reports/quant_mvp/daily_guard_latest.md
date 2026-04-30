# A股量化每日守护报告

- run_id: 20260430_084011

## 摘要
- period_start: 2021-01-01
- period_end: 2026-04-29
- symbols_count: 110
- annual_return: 0.134511
- max_drawdown: -0.322556
- sharpe: 0.826409
- recent_sharpe: 3.793037
- medium_sharpe: -0.181407
- recent_drawdown: -0.039644
- risk_state: NORMAL
- recommendation: 中性置信

## 结果解读
- 收益评价：总收益 115.16%，年化 13.45%。
- 风险评价：最大回撤 -32.26%（回撤过大）。
- 效率评价：夏普 0.83（良好）。
- 交易评价：换手 100.52x，交易频率偏高，实盘成本敏感。
- 风险状态：NORMAL（短窗夏普 3.79，中窗夏普 -0.18，近期回撤 -3.96%）。
- 建议等级：中性置信。
- 参数冻结到：2026-05-30。

## 详细信息
- freeze_file: reports/quant_mvp/param_freeze_state.json
- freeze_until: 2026-05-30
- effective_params: {"lookback": 60, "top_n": 7, "max_weight": 0.095, "max_industry_weight": 0.285, "industry_dev_cap": 0.1, "rebalance_freq": "weekly", "signal_mode": "mom_vol", "signal_vol_lookback_days": 20, "signal_vol_penalty": 1.0, "fee_rate": 0.0003, "stamp_duty_rate": 0.0005, "slippage_rate": 0.0005, "impact_coeff": 0.0005, "impact_power": 1.2, "impact_adv_lookback_days": 20, "impact_adv_exponent": 0.5, "impact_adv_scale": 1.0, "impact_max_multiplier": 5.0, "max_adv_participation": 0.2, "lot_size": 100, "max_turnover_per_rebalance": 0.35, "target_vol_annual": 0.3, "vol_lookback_days": 20, "min_exposure": 0.2, "max_exposure": 1.0, "drawdown_soft_threshold": -0.12, "drawdown_soft_exposure": 0.75, "drawdown_hard_threshold": -0.22, "drawdown_hard_exposure": 0.45, "enable_trend_filter": false, "trend_ma_days": 60}
- latest_params_snapshot: {"lookback": 60, "top_n": 7, "max_weight": 0.095, "max_industry_weight": 0.285, "industry_dev_cap": 0.1, "rebalance_freq": "weekly", "signal_mode": "mom_vol", "signal_vol_lookback_days": 20, "signal_vol_penalty": 1.0, "fee_rate": 0.0003, "stamp_duty_rate": 0.0005, "slippage_rate": 0.0005, "impact_coeff": 0.0005, "impact_power": 1.2, "impact_adv_lookback_days": 20, "impact_adv_exponent": 0.5, "impact_adv_scale": 1.0, "impact_max_multiplier": 5.0, "max_adv_participation": 0.2, "lot_size": 100, "max_turnover_per_rebalance": 0.35, "target_vol_annual": 0.3, "vol_lookback_days": 20, "min_exposure": 0.2, "max_exposure": 1.0, "drawdown_soft_threshold": -0.12, "drawdown_soft_exposure": 0.75, "drawdown_hard_threshold": -0.22, "drawdown_hard_exposure": 0.45, "enable_trend_filter": false, "trend_ma_days": 60}

## 关联文件
- params_file: reports/quant_mvp/daily_pipeline_20260430_083003/pipeline_params_effective.json