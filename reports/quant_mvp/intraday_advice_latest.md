# 分钟级量化分析

- run_id: 20260520_144515
- objective: return_first
- frequency: 15m
- count: 240
- symbols_input: 15
- data_ok_count: 15
- data_reused_from_latest: False
- risk_state: NORMAL
- recommendation: 中高置信
- allow_new_positions: True
- target_exposure: 80.00%
- pipeline_decision: PASS
- pipeline_source: reports/quant_mvp/daily_pipeline_20260520_064044/pipeline_summary.json
- intraday_status: EXECUTE
- intraday_action: normal_execute
- position_scale: 80.00%

## 执行提示
- 风控为 NORMAL，可结合分钟级信号做节奏优化。
- 主流程 PASS、风控 NORMAL，且分钟级出现买入确认，可按计划分批执行。

## Top10 信号
- 1. 601138.SH: signal=buy, score=0.060018, execution=normal_execute, mom=0.9832%, breakout=-1.4107%, vol_z=0.384, intraday_vol=0.6053%
- 2. 603986.SH: signal=hold, score=0.013169, execution=wait_for_better_entry, mom=1.7026%, breakout=0.0000%, vol_z=0.033, intraday_vol=1.4524%
- 3. 002475.SZ: signal=hold, score=-0.015066, execution=wait_for_better_entry, mom=0.4143%, breakout=-3.1818%, vol_z=-0.067, intraday_vol=0.7016%
- 4. 300136.SZ: signal=hold, score=-0.023749, execution=wait_for_better_entry, mom=1.3686%, breakout=-1.5059%, vol_z=-0.183, intraday_vol=1.0806%
- 5. 002384.SZ: signal=hold, score=-0.030750, execution=wait_for_better_entry, mom=1.7446%, breakout=-1.2369%, vol_z=-0.254, intraday_vol=0.7658%
- 6. 002371.SZ: signal=avoid, score=-0.056853, execution=avoid_chasing, mom=2.5705%, breakout=-0.7879%, vol_z=-0.470, intraday_vol=0.7627%
- 7. 002600.SZ: signal=avoid, score=-0.068058, execution=avoid_chasing, mom=2.3975%, breakout=-4.1913%, vol_z=-0.483, intraday_vol=1.4176%
- 8. 688008.SH: signal=avoid, score=-0.069206, execution=avoid_chasing, mom=0.7063%, breakout=-2.0307%, vol_z=-0.452, intraday_vol=0.9592%
- 9. 000988.SZ: signal=avoid, score=-0.087691, execution=avoid_chasing, mom=-2.0683%, breakout=-4.1257%, vol_z=-0.424, intraday_vol=1.2165%
- 10. 601318.SH: signal=avoid, score=-0.095720, execution=avoid_chasing, mom=0.1481%, breakout=-0.8433%, vol_z=-0.630, intraday_vol=0.2757%