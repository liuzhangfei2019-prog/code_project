# A股量化每日守护报告

- run_id: 20260520_064347

## 摘要
- period_start: 2021-01-01
- period_end: 2026-05-19
- symbols_count: 110
- annual_return: 0.159563
- max_drawdown: -0.250778
- sharpe: 1.116653
- recent_sharpe: 0.565940
- medium_sharpe: 0.355312
- recent_drawdown: -0.036517
- risk_state: NORMAL
- recommendation: 中高置信

## 结果解读
- 收益评价：总收益 147.27%，年化 15.96%。
- 风险评价：最大回撤 -25.08%（回撤偏大）。
- 效率评价：夏普 1.12（良好）。
- 交易评价：换手 41.16x，交易频率偏高，实盘成本敏感。
- 风险状态：NORMAL（短窗夏普 0.57，中窗夏普 0.36，近期回撤 -3.65%）。
- 建议等级：中高置信。
- 参数冻结到：2026-06-19。

## 详细信息
- freeze_file: reports/quant_mvp/param_freeze_state.json
- freeze_until: 2026-06-19
- effective_params: {"lookback": 40, "top_n": 8, "max_weight": 0.1, "max_industry_weight": 0.3, "industry_dev_cap": 0.1, "rebalance_freq": "monthly", "signal_mode": "mom_vol", "signal_vol_lookback_days": 20, "signal_vol_penalty": 1.5, "fee_rate": 0.0003, "stamp_duty_rate": 0.0005, "slippage_rate": 0.0005, "impact_coeff": 0.0005, "impact_power": 1.2, "impact_adv_lookback_days": 20, "impact_adv_exponent": 0.5, "impact_adv_scale": 1.0, "impact_max_multiplier": 5.0, "max_adv_participation": 0.2, "lot_size": 100, "max_turnover_per_rebalance": 0.35, "target_vol_annual": 0.3, "vol_lookback_days": 20, "min_exposure": 0.2, "max_exposure": 1.0, "drawdown_soft_threshold": -0.12, "drawdown_soft_exposure": 0.75, "drawdown_hard_threshold": -0.22, "drawdown_hard_exposure": 0.45, "enable_trend_filter": false, "trend_ma_days": 60}
- latest_params_snapshot: {"lookback": 40, "top_n": 8, "max_weight": 0.1, "max_industry_weight": 0.3, "industry_dev_cap": 0.1, "rebalance_freq": "monthly", "signal_mode": "mom_vol", "signal_vol_lookback_days": 20, "signal_vol_penalty": 1.5, "fee_rate": 0.0003, "stamp_duty_rate": 0.0005, "slippage_rate": 0.0005, "impact_coeff": 0.0005, "impact_power": 1.2, "impact_adv_lookback_days": 20, "impact_adv_exponent": 0.5, "impact_adv_scale": 1.0, "impact_max_multiplier": 5.0, "max_adv_participation": 0.2, "lot_size": 100, "max_turnover_per_rebalance": 0.35, "target_vol_annual": 0.3, "vol_lookback_days": 20, "min_exposure": 0.2, "max_exposure": 1.0, "drawdown_soft_threshold": -0.12, "drawdown_soft_exposure": 0.75, "drawdown_hard_threshold": -0.22, "drawdown_hard_exposure": 0.45, "enable_trend_filter": false, "trend_ma_days": 60}

## 关联文件
- params_file: reports/quant_mvp/daily_pipeline_20260520_064044/pipeline_params_effective.json