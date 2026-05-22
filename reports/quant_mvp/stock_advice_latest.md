# 收益优先选股建议

- run_id: 20260522_084102
- asof: 2026-05-21
- objective: return_first
- risk_state: WARN
- recommendation: 轻仓观察
- allow_new_positions: True
- target_exposure: 30.00%
- universe_size: 110

## 策略指标
- annual_return: 18.00%
- max_drawdown: -25.25%
- sharpe: 1.07
- turnover: 26.93

## 容量估算
- safe_capacity: 7352372240.52
- p50_capacity: 20016726928.95
- p75_capacity: 28633482471.35

## 当前持仓
- 1. 002281.SZ (通信设备): weight=16.47%, shares=1700, close=217.30
- 2. 688008.SH (半导体): weight=15.20%, shares=1300, close=262.17
- 3. 300274.SZ (电气设备): weight=12.54%, shares=1700, close=165.38
- 4. 002050.SZ (家用电器): weight=12.01%, shares=5100, close=52.83
- 5. 002407.SZ (化工原料): weight=12.01%, shares=6600, close=40.81
- 6. 002384.SZ (元器件): weight=11.07%, shares=1200, close=206.97
- 7. 600030.SH (证券): weight=10.87%, shares=9300, close=26.22
- 8. 601318.SH (保险): weight=9.83%, shares=4100, close=53.76

## 观察清单 Top15
- 1. 688008.SH (半导体): score=1.687830, close=262.17, tech=0.6048, fund=-0.8089, event=0.0000, alt=3.0000, inst=1.0790, chip=1.9239
- 2. 603986.SH (半导体): score=1.229310, close=431.90, tech=0.4205, fund=-0.3648, event=0.0000, alt=2.6249, inst=1.3054, chip=-0.5190
- 3. 002281.SZ (通信设备): score=1.141841, close=217.30, tech=0.7329, fund=-0.3799, event=0.0000, alt=3.0000, inst=0.0000, chip=-0.7724
- 4. 300274.SZ (电气设备): score=1.080000, close=165.38, tech=0.1628, fund=0.1374, event=0.0000, alt=1.7907, inst=0.0000, chip=1.7193
- 5. 002407.SZ (化工原料): score=1.062320, close=40.81, tech=0.2792, fund=0.0607, event=0.0000, alt=1.9976, inst=0.0000, chip=1.0465
- 6. 002371.SZ (半导体): score=1.045426, close=662.99, tech=0.3541, fund=-0.1392, event=0.0000, alt=2.2653, inst=0.0000, chip=0.7605
- 7. 002050.SZ (家用电器): score=0.989169, close=52.83, tech=0.1072, fund=0.0640, event=0.0000, alt=1.3495, inst=0.0000, chip=2.3327
- 8. 002156.SZ (半导体): score=0.949615, close=61.76, tech=0.2117, fund=0.1166, event=0.0000, alt=1.5320, inst=0.0000, chip=1.3116
- 9. 601318.SH (保险): score=0.706600, close=53.76, tech=-0.0998, fund=0.3217, event=0.0000, alt=-0.3442, inst=3.0000, chip=-0.8559
- 10. 600522.SH (通信设备): score=0.698505, close=41.90, tech=0.2762, fund=0.1943, event=0.0000, alt=1.6170, inst=-0.1167, chip=-0.3487
- 11. 000988.SZ (专用机械): score=0.615154, close=153.96, tech=0.2733, fund=-0.1447, event=0.0000, alt=1.7341, inst=0.0000, chip=-0.2567
- 12. 002709.SZ (化工原料): score=0.393471, close=57.71, tech=0.0933, fund=0.1083, event=0.0000, alt=0.3913, inst=0.0000, chip=0.7366
- 13. 000333.SZ (家用电器): score=0.379289, close=81.50, tech=0.0108, fund=0.2761, event=0.0000, alt=0.2125, inst=0.0000, chip=0.8441
- 14. 000725.SZ (元器件): score=0.333635, close=4.69, tech=0.0792, fund=0.2846, event=0.0000, alt=0.7638, inst=0.0000, chip=-0.5056
- 15. 600580.SH (电气设备): score=0.321554, close=40.66, tech=0.0165, fund=0.1198, event=0.0000, alt=0.9981, inst=-0.6492, chip=0.7192

## 执行模板
- 1. 688008.SH: entry=249.06~267.41, stop=230.71, tp1=309.36, tp2=340.82, action=分两到三笔试建仓, position_hint=10%~18%, rr1=1.50, rr2=2.50, style=回踩买入优先，避免追高
- 2. 603986.SH: entry=410.30~438.55, stop=380.07, tp1=509.64, tp2=561.47, action=分两到三笔试建仓, position_hint=10%~18%, rr1=1.50, rr2=2.50, style=回踩买入优先，避免追高
- 3. 002281.SZ: entry=206.44~221.22, stop=191.22, tp1=256.41, tp2=282.49, action=分两到三笔试建仓, position_hint=10%~18%, rr1=1.50, rr2=2.50, style=回踩买入优先，避免追高
- 4. 300274.SZ: entry=157.38~167.71, stop=145.53, tp1=195.15, tp2=212.03, action=分两到三笔试建仓, position_hint=10%~18%, rr1=1.50, rr2=2.35, style=回踩买入优先，避免追高
- 5. 002407.SZ: entry=38.77~41.53, stop=35.91, tp1=48.16, tp2=53.05, action=分两到三笔试建仓, position_hint=10%~18%, rr1=1.50, rr2=2.50, style=回踩买入优先，避免追高
- 6. 002371.SZ: entry=634.99~671.16, stop=588.32, tp1=767.99, tp2=826.33, action=分两到三笔试建仓, position_hint=10%~18%, rr1=1.41, rr2=2.19, style=回踩买入优先，避免追高
- 7. 002050.SZ: entry=51.02~53.36, stop=48.01, tp1=59.60, tp2=63.37, action=分两到三笔试建仓, position_hint=10%~18%, rr1=1.40, rr2=2.19, style=回踩买入优先，避免追高
- 8. 002156.SZ: entry=58.70~62.65, stop=54.35, tp1=72.88, tp2=79.61, action=分两到三笔试建仓, position_hint=10%~18%, rr1=1.50, rr2=2.41, style=回踩买入优先，避免追高
- 9. 601318.SH: entry=52.98~53.99, stop=51.68, tp1=56.69, tp2=58.31, action=轻仓试探，确认后再加仓, position_hint=4%~9%, rr1=1.41, rr2=2.19, style=仅在回落到买入区间下沿附近考虑试仓
- 10. 600522.SH: entry=39.80~42.66, stop=36.87, tp1=49.44, tp2=54.47, action=轻仓试探，确认后再加仓, position_hint=4%~9%, rr1=1.50, rr2=2.50, style=回踩买入优先，避免追高
- 11. 000988.SZ: entry=146.26~156.32, stop=135.48, tp1=181.67, tp2=200.15, action=轻仓试探，确认后再加仓, position_hint=4%~9%, rr1=1.50, rr2=2.50, style=回踩买入优先，避免追高
- 12. 002709.SZ: entry=54.82~58.64, stop=50.78, tp1=68.10, tp2=75.02, action=轻仓试探，确认后再加仓, position_hint=4%~9%, rr1=1.50, rr2=2.50, style=回踩买入优先，避免追高
- 13. 000333.SZ: entry=80.63~81.83, stop=79.05, tp1=85.58, tp2=88.02, action=轻仓试探，确认后再加仓, position_hint=4%~9%, rr1=1.67, rr2=2.66, style=区间内可分批跟进
- 14. 000725.SZ: entry=4.54~4.73, stop=4.29, tp1=5.26, tp2=5.57, action=轻仓试探，确认后再加仓, position_hint=4%~9%, rr1=1.42, rr2=2.20, style=回踩买入优先，避免追高
- 15. 600580.SH: entry=39.55~40.98, stop=37.70, tp1=44.83, tp2=47.14, action=轻仓试探，确认后再加仓, position_hint=4%~9%, rr1=1.41, rr2=2.19, style=回踩买入优先，避免追高

## 最终执行建议
- 1. 688008.SH: final_action=avoid_chasing, intraday_signal=avoid, intraday_score=-0.1721, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 249.06~258.24, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 258.24 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 267.41 且信号继续增强, allocation=剩余仓位（总目标 10%~18%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=230.71, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 2. 603986.SH: final_action=wait, intraday_signal=hold, intraday_score=0.0067, note=日线可跟踪，但分钟级未确认，优先等回踩
  - step1: trigger=价格回落到 410.30~424.43, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 424.43 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 438.55 且信号继续增强, allocation=剩余仓位（总目标 10%~18%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=380.07, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 3. 002281.SZ: final_action=avoid_chasing, intraday_signal=avoid, intraday_score=-0.1589, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 206.44~213.83, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 213.83 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 221.22 且信号继续增强, allocation=剩余仓位（总目标 10%~18%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=191.22, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 4. 300274.SZ: final_action=avoid_chasing, intraday_signal=avoid, intraday_score=-0.2381, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 157.38~162.55, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 162.55 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 167.71 且信号继续增强, allocation=剩余仓位（总目标 10%~18%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=145.53, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 5. 002407.SZ: final_action=avoid_chasing, intraday_signal=avoid, intraday_score=-0.1217, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 38.77~40.15, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 40.15 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 41.53 且信号继续增强, allocation=剩余仓位（总目标 10%~18%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=35.91, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 6. 002371.SZ: final_action=avoid_chasing, intraday_signal=avoid, intraday_score=-0.2599, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 634.99~653.08, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 653.08 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 671.16 且信号继续增强, allocation=剩余仓位（总目标 10%~18%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=588.32, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 7. 002050.SZ: final_action=avoid_chasing, intraday_signal=unknown, intraday_score=0.0000, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 51.02~52.19, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 52.19 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 53.36 且信号继续增强, allocation=剩余仓位（总目标 10%~18%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=48.01, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 8. 002156.SZ: final_action=avoid_chasing, intraday_signal=avoid, intraday_score=-0.1878, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 58.70~60.67, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 60.67 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 62.65 且信号继续增强, allocation=剩余仓位（总目标 10%~18%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=54.35, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 9. 601318.SH: final_action=avoid_chasing, intraday_signal=avoid, intraday_score=-0.2570, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 52.98~53.48, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 53.48 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 53.99 且信号继续增强, allocation=剩余仓位（总目标 4%~9%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=51.68, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 10. 600522.SH: final_action=avoid_chasing, intraday_signal=avoid, intraday_score=-0.1667, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 39.80~41.23, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 41.23 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 42.66 且信号继续增强, allocation=剩余仓位（总目标 4%~9%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=36.87, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 11. 000988.SZ: final_action=avoid_chasing, intraday_signal=avoid, intraday_score=-0.1905, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 146.26~151.29, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 151.29 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 156.32 且信号继续增强, allocation=剩余仓位（总目标 4%~9%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=135.48, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 12. 002709.SZ: final_action=avoid_chasing, intraday_signal=unknown, intraday_score=0.0000, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 54.82~56.73, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 56.73 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 58.64 且信号继续增强, allocation=剩余仓位（总目标 4%~9%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=50.78, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 13. 000333.SZ: final_action=avoid_chasing, intraday_signal=unknown, intraday_score=0.0000, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 80.63~81.23, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 81.23 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 81.83 且信号继续增强, allocation=剩余仓位（总目标 4%~9%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=79.05, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 14. 000725.SZ: final_action=avoid_chasing, intraday_signal=unknown, intraday_score=0.0000, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 4.54~4.63, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 4.63 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 4.73 且信号继续增强, allocation=剩余仓位（总目标 4%~9%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=4.29, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 15. 600580.SH: final_action=avoid_chasing, intraday_signal=unknown, intraday_score=0.0000, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 39.55~40.27, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 40.27 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 40.98 且信号继续增强, allocation=剩余仓位（总目标 4%~9%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=37.7, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈

## 持仓管理
- 1. 002281.SZ: action=tighten_stop, last_close=217.30, stop=191.22, tp1=256.41, tp2=282.49, intraday_signal=avoid, note=分钟级转弱，收紧止损并降低仓位
- 2. 688008.SH: action=tighten_stop, last_close=262.17, stop=230.71, tp1=309.36, tp2=340.82, intraday_signal=avoid, note=分钟级转弱，收紧止损并降低仓位
- 3. 300274.SZ: action=tighten_stop, last_close=165.38, stop=145.53, tp1=195.15, tp2=212.03, intraday_signal=avoid, note=分钟级转弱，收紧止损并降低仓位
- 4. 002050.SZ: action=hold_manage, last_close=52.83, stop=48.01, tp1=59.60, tp2=63.37, intraday_signal=unknown, note=持有观察，按移动止盈规则管理
- 5. 002407.SZ: action=tighten_stop, last_close=40.81, stop=35.91, tp1=48.16, tp2=53.05, intraday_signal=avoid, note=分钟级转弱，收紧止损并降低仓位
- 6. 002384.SZ: action=tighten_stop, last_close=206.97, stop=182.13, tp1=244.22, tp2=269.06, intraday_signal=avoid, note=分钟级转弱，收紧止损并降低仓位
- 7. 600030.SH: action=hold_manage, last_close=26.22, stop=25.28, tp1=27.54, tp2=28.32, intraday_signal=unknown, note=持有观察，按移动止盈规则管理
- 8. 601318.SH: action=tighten_stop, last_close=53.76, stop=51.68, tp1=56.69, tp2=58.31, intraday_signal=avoid, note=分钟级转弱，收紧止损并降低仓位

## 今日操作清单
- 1. 002281.SZ [holding]: action=tighten_stop, note=分钟级转弱，收紧止损并降低仓位
- 2. 688008.SH [holding]: action=tighten_stop, note=分钟级转弱，收紧止损并降低仓位
- 3. 300274.SZ [holding]: action=tighten_stop, note=分钟级转弱，收紧止损并降低仓位
- 4. 002050.SZ [holding]: action=hold_manage, note=持有观察，按移动止盈规则管理
- 5. 002407.SZ [holding]: action=tighten_stop, note=分钟级转弱，收紧止损并降低仓位
- 6. 002384.SZ [holding]: action=tighten_stop, note=分钟级转弱，收紧止损并降低仓位
- 7. 600030.SH [holding]: action=hold_manage, note=持有观察，按移动止盈规则管理
- 8. 601318.SH [holding]: action=tighten_stop, note=分钟级转弱，收紧止损并降低仓位
- 9. 688008.SH [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行
- 10. 603986.SH [watchlist]: action=wait, note=日线可跟踪，但分钟级未确认，优先等回踩
- 11. 002281.SZ [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行
- 12. 300274.SZ [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行
- 13. 002407.SZ [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行
- 14. 002371.SZ [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行
- 15. 002050.SZ [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行
- 16. 002156.SZ [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行
- 17. 601318.SH [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行
- 18. 600522.SH [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行
- 19. 000988.SZ [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行
- 20. 002709.SZ [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行
- 21. 000333.SZ [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行
- 22. 000725.SZ [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行
- 23. 600580.SH [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行

## 结果解读
- 目标模式：return_first（收益优先）。
- 风险状态：WARN，执行建议：轻仓观察。
- 允许开新仓，可按目标暴露逐步建仓。
- 重点观察前5：688008.SH, 603986.SH, 002281.SZ, 300274.SZ, 002407.SZ。