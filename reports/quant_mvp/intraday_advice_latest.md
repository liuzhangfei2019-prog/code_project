# 分钟级量化分析

- run_id: 20260430_144512
- objective: return_first
- frequency: 15m
- count: 240
- symbols_input: 15
- data_ok_count: 15
- data_reused_from_latest: False
- risk_state: NORMAL
- recommendation: 中性置信
- allow_new_positions: True
- target_exposure: 80.00%
- pipeline_decision: PASS
- pipeline_source: reports/quant_mvp/daily_pipeline_20260430_083003/pipeline_summary.json
- intraday_status: WAIT
- intraday_action: wait_for_better_entry
- position_scale: 0.00%

## 执行提示
- 风控为 NORMAL，可结合分钟级信号做节奏优化。
- 主流程 PASS、风控 NORMAL，但分钟级仅为 hold，等待更好的入场窗口。

## Top10 信号
- 1. 603083.SH: signal=hold, score=-0.039958, execution=wait_for_better_entry, mom=-1.0229%, breakout=-6.5973%, vol_z=-0.108, intraday_vol=1.9256%
- 2. 002384.SZ: signal=avoid, score=-0.052785, execution=avoid_chasing, mom=1.0757%, breakout=-2.5840%, vol_z=-0.354, intraday_vol=0.7707%
- 3. 002281.SZ: signal=avoid, score=-0.069292, execution=avoid_chasing, mom=2.7451%, breakout=-1.9226%, vol_z=-0.539, intraday_vol=1.2465%
- 4. 600487.SH: signal=avoid, score=-0.070201, execution=avoid_chasing, mom=-1.2177%, breakout=-3.3676%, vol_z=-0.359, intraday_vol=0.8445%
- 5. 002709.SZ: signal=avoid, score=-0.096556, execution=avoid_chasing, mom=1.7941%, breakout=-0.4754%, vol_z=-0.708, intraday_vol=0.5547%
- 6. 601869.SH: signal=avoid, score=-0.097309, execution=avoid_chasing, mom=1.5971%, breakout=-4.6420%, vol_z=-0.633, intraday_vol=1.7156%
- 7. 600522.SH: signal=avoid, score=-0.141559, execution=avoid_chasing, mom=0.2122%, breakout=-3.7555%, vol_z=-0.892, intraday_vol=0.8383%
- 8. 002407.SZ: signal=avoid, score=-0.149296, execution=avoid_chasing, mom=2.4674%, breakout=-1.5263%, vol_z=-1.073, intraday_vol=0.6299%
- 9. 000988.SZ: signal=avoid, score=-0.157706, execution=avoid_chasing, mom=2.1077%, breakout=-1.0829%, vol_z=-1.118, intraday_vol=0.7600%
- 10. 300308.SZ: signal=avoid, score=-0.157956, execution=avoid_chasing, mom=0.4660%, breakout=-1.9036%, vol_z=-1.041, intraday_vol=0.4774%