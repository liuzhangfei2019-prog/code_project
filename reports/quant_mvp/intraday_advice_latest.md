# 分钟级量化分析

- run_id: 20260522_144517
- objective: return_first
- frequency: 15m
- count: 240
- symbols_input: 15
- data_ok_count: 15
- data_reused_from_latest: False
- risk_state: WARN
- recommendation: 轻仓观察
- allow_new_positions: True
- target_exposure: 30.00%
- pipeline_decision: PASS
- pipeline_source: reports/quant_mvp/daily_pipeline_20260522_083003/pipeline_summary.json
- intraday_status: WAIT
- intraday_action: low_absorb_only
- position_scale: 30.00%

## 执行提示
- 风控为 WARN，分钟级信号仅可小仓位试探。
- 主流程 PASS 但日内风控 WARN，只允许低吸或分批小仓，不追高。

## Top10 信号
- 1. 002371.SZ: signal=hold, score=0.013358, execution=wait_for_better_entry, mom=4.0393%, breakout=-2.9612%, vol_z=-0.033, intraday_vol=1.0380%
- 2. 603986.SH: signal=hold, score=0.004607, execution=wait_for_better_entry, mom=6.6538%, breakout=-0.6723%, vol_z=-0.228, intraday_vol=1.5538%
- 3. 688008.SH: signal=hold, score=-0.031745, execution=wait_for_better_entry, mom=3.1191%, breakout=-1.4418%, vol_z=-0.312, intraday_vol=1.1394%
- 4. 002281.SZ: signal=avoid, score=-0.057032, execution=avoid_chasing, mom=1.4266%, breakout=-4.0361%, vol_z=-0.371, intraday_vol=1.3266%
- 5. 002407.SZ: signal=avoid, score=-0.081497, execution=avoid_chasing, mom=-0.6980%, breakout=-1.6590%, vol_z=-0.475, intraday_vol=1.1686%
- 6. 000725.SZ: signal=avoid, score=-0.090660, execution=avoid_chasing, mom=7.5157%, breakout=-0.1938%, vol_z=-0.904, intraday_vol=1.7428%
- 7. 300274.SZ: signal=avoid, score=-0.108364, execution=avoid_chasing, mom=-0.7009%, breakout=-4.5035%, vol_z=-0.617, intraday_vol=1.1505%
- 8. 600522.SH: signal=avoid, score=-0.175861, execution=avoid_chasing, mom=0.6916%, breakout=-0.4558%, vol_z=-1.181, intraday_vol=1.1623%
- 9. 002050.SZ: signal=avoid, score=-0.179409, execution=avoid_chasing, mom=1.1887%, breakout=-0.4085%, vol_z=-1.235, intraday_vol=0.5347%
- 10. 000988.SZ: signal=avoid, score=-0.201372, execution=avoid_chasing, mom=0.6443%, breakout=-1.8474%, vol_z=-1.336, intraday_vol=0.7074%