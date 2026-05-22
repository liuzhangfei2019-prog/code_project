# A股量化每日守护报告

- run_id: 20260522_084036

## 摘要
- requested_start: 2021-01-01
- period_start: 2025-03-27
- backtest_window_start: 2025-03-27
- period_end: 2026-05-21
- symbols_count: 110
- annual_return: 0.335024
- max_drawdown: -0.061979
- sharpe: 2.352110
- recent_sharpe: 2.736000
- medium_sharpe: 2.583754
- recent_drawdown: -0.012331
- risk_state: WARN
- recommendation: 轻仓观察
- runtime_signals: {'runtime_status': 'warning', 'factor_health': 'degraded', 'position_underutilized': None}

## 结果解读
- 收益评价：总收益 37.38%，年化 33.50%。
- 风险评价：最大回撤 -6.20%（回撤可控）。
- 效率评价：夏普 2.35（优秀）。
- 交易评价：换手 5.28x，交易节奏相对温和。
- 风险状态：WARN（短窗夏普 2.74，中窗夏普 2.58，近期回撤 -1.23%）。
- 建议等级：轻仓观察。
- 参数冻结到：2026-06-21。
- 运行期监控降档信号：factor_health=degraded。

## 详细信息
- freeze_file: reports/quant_mvp/param_freeze_state.json
- freeze_until: 2026-06-21
- effective_params: {"lookback": 20, "top_n": 8, "max_weight": 0.1, "max_industry_weight": 0.3, "industry_dev_cap": 0.1, "rebalance_freq": "monthly", "signal_mode": "mom_vol", "signal_vol_lookback_days": 20, "signal_vol_penalty": 1.5, "fee_rate": 0.0003, "stamp_duty_rate": 0.0005, "slippage_rate": 0.0005, "impact_coeff": 0.0005, "impact_power": 1.2, "impact_adv_lookback_days": 20, "impact_adv_exponent": 0.5, "impact_adv_scale": 1.0, "impact_max_multiplier": 5.0, "max_adv_participation": 0.2, "lot_size": 100, "max_turnover_per_rebalance": 0.35, "target_vol_annual": 0.3, "vol_lookback_days": 20, "min_exposure": 0.2, "max_exposure": 1.0, "drawdown_soft_threshold": -0.12, "drawdown_soft_exposure": 0.75, "drawdown_hard_threshold": -0.22, "drawdown_hard_exposure": 0.45, "enable_trend_filter": false, "trend_ma_days": 60}
- latest_params_snapshot: {"lookback": 20, "top_n": 8, "max_weight": 0.1, "max_industry_weight": 0.3, "industry_dev_cap": 0.1, "rebalance_freq": "monthly", "signal_mode": "mom_vol", "signal_vol_lookback_days": 20, "signal_vol_penalty": 1.5, "fee_rate": 0.0003, "stamp_duty_rate": 0.0005, "slippage_rate": 0.0005, "impact_coeff": 0.0005, "impact_power": 1.2, "impact_adv_lookback_days": 20, "impact_adv_exponent": 0.5, "impact_adv_scale": 1.0, "impact_max_multiplier": 5.0, "max_adv_participation": 0.2, "lot_size": 100, "max_turnover_per_rebalance": 0.35, "target_vol_annual": 0.3, "vol_lookback_days": 20, "min_exposure": 0.2, "max_exposure": 1.0, "drawdown_soft_threshold": -0.12, "drawdown_soft_exposure": 0.75, "drawdown_hard_threshold": -0.22, "drawdown_hard_exposure": 0.45, "enable_trend_filter": false, "trend_ma_days": 60}

## 关联文件
- params_file: reports/quant_mvp/daily_pipeline_20260522_083003/pipeline_params_effective.json