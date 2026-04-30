# 收益优先选股建议

- run_id: 20260401_130900
- asof: 2026-03-31
- objective: return_first
- risk_state: UNKNOWN
- recommendation: 仅供研究参考
- allow_new_positions: True
- target_exposure: 100.00%
- universe_size: 110

## 策略指标
- annual_return: 11.03%
- max_drawdown: -18.73%
- sharpe: 0.88
- turnover: 27.21

## 容量估算
- safe_capacity: 3651114.67
- p50_capacity: 22631573.82
- p75_capacity: 35895388.65

## 当前持仓
- 1. 600522.SH (通信设备): weight=38.82%, shares=8600, close=30.09
- 2. 300058.SZ (广告包装): weight=33.30%, shares=15000, close=14.80
- 3. 300394.SZ (通信设备): weight=27.15%, shares=600, close=301.60
- 4. 300418.SZ (互联网): weight=0.74%, shares=100, close=49.00

## 观察清单 Top9
- 1. 601166.SH (银行): score=-0.010211, close=18.82, tech=-0.0102, fund=0.0000, event=0.0000, alt=0.0000, inst=0.0000, chip=0.0000
- 2. 002240.SZ (小金属): score=-0.024085, close=40.10, tech=-0.0241, fund=0.0000, event=0.0000, alt=0.0000, inst=0.0000, chip=0.0000
- 3. 601669.SH (建筑工程): score=-0.050250, close=5.74, tech=-0.0503, fund=0.0000, event=0.0000, alt=0.0000, inst=0.0000, chip=0.0000
- 4. 600196.SH (化学制药): score=-0.067404, close=26.63, tech=-0.0674, fund=0.0000, event=0.0000, alt=0.0000, inst=0.0000, chip=0.0000
- 5. 600096.SH (农药化肥): score=-0.157289, close=33.39, tech=-0.1573, fund=0.0000, event=0.0000, alt=0.0000, inst=0.0000, chip=0.0000
- 6. 000661.SZ (生物制药): score=-0.165661, close=85.87, tech=-0.1657, fund=0.0000, event=0.0000, alt=0.0000, inst=0.0000, chip=0.0000
- 7. 600031.SH (工程机械): score=-0.179318, close=19.22, tech=-0.1793, fund=0.0000, event=0.0000, alt=0.0000, inst=0.0000, chip=0.0000
- 8. 000776.SZ (证券): score=-0.217985, close=17.96, tech=-0.2180, fund=0.0000, event=0.0000, alt=0.0000, inst=0.0000, chip=0.0000
- 9. 600703.SH (半导体): score=-0.303197, close=11.67, tech=-0.3032, fund=0.0000, event=0.0000, alt=0.0000, inst=0.0000, chip=0.0000

## 执行模板
- 1. 601166.SH: entry=18.50~18.91, stop=17.97, tp1=20.01, tp2=20.67, action=等待更优入场位置, position_hint=0%~10%, rr1=1.40, rr2=2.18, style=仅在回落到买入区间下沿附近考虑试仓
- 2. 002240.SZ: entry=38.09~40.78, stop=35.29, tp1=47.32, tp2=52.13, action=等待更优入场位置, position_hint=0%~10%, rr1=1.50, rr2=2.50, style=区间内可分批跟进
- 3. 601669.SH: entry=5.60~5.78, stop=5.37, tp1=6.26, tp2=6.55, action=等待更优入场位置, position_hint=0%~10%, rr1=1.41, rr2=2.19, style=仅在回落到买入区间下沿附近考虑试仓
- 4. 600196.SH: entry=25.79~26.87, stop=24.40, tp1=29.76, tp2=31.50, action=等待更优入场位置, position_hint=0%~10%, rr1=1.40, rr2=2.18, style=仅在回落到买入区间下沿附近考虑试仓
- 5. 600096.SH: entry=32.31~33.70, stop=30.52, tp1=37.43, tp2=39.67, action=等待更优入场位置, position_hint=0%~10%, rr1=1.41, rr2=2.19, style=仅在回落到买入区间下沿附近考虑试仓
- 6. 000661.SZ: entry=83.91~86.44, stop=80.64, tp1=93.22, tp2=97.30, action=等待更优入场位置, position_hint=0%~10%, rr1=1.41, rr2=2.19, style=仅在回落到买入区间下沿附近考虑试仓
- 7. 600031.SH: entry=18.61~19.40, stop=17.60, tp1=21.50, tp2=22.76, action=等待更优入场位置, position_hint=0%~10%, rr1=1.41, rr2=2.19, style=仅在回落到买入区间下沿附近考虑试仓
- 8. 000776.SZ: entry=17.58~18.07, stop=16.95, tp1=19.39, tp2=20.18, action=等待更优入场位置, position_hint=0%~10%, rr1=1.42, rr2=2.20, style=仅在回落到买入区间下沿附近考虑试仓
- 9. 600703.SH: entry=11.13~11.83, stop=10.27, tp1=13.68, tp2=14.80, action=等待更优入场位置, position_hint=0%~10%, rr1=1.44, rr2=2.24, style=仅在回落到买入区间下沿附近考虑试仓

## 最终执行建议
- 1. 601166.SH: final_action=avoid_chasing, intraday_signal=unknown, intraday_score=0.0000, note=分钟级偏弱，避免追高或延后执行
  - step1: trigger=价格回落到 18.50~18.70, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 18.70 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 18.91 且信号继续增强, allocation=剩余仓位（总目标 0%~10%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=17.97, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 2. 002240.SZ: final_action=wait, intraday_signal=hold, intraday_score=-0.0248, note=日线可跟踪，但分钟级未确认，优先等回踩
  - step1: trigger=价格回落到 38.09~39.44, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 39.44 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 40.78 且信号继续增强, allocation=剩余仓位（总目标 0%~10%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=35.29, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 3. 601669.SH: final_action=wait, intraday_signal=hold, intraday_score=0.1163, note=日线可跟踪，但分钟级未确认，优先等回踩
  - step1: trigger=价格回落到 5.60~5.69, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 5.69 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 5.78 且信号继续增强, allocation=剩余仓位（总目标 0%~10%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=5.37, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 4. 600196.SH: final_action=wait, intraday_signal=hold, intraday_score=-0.0183, note=日线可跟踪，但分钟级未确认，优先等回踩
  - step1: trigger=价格回落到 25.79~26.33, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 26.33 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 26.87 且信号继续增强, allocation=剩余仓位（总目标 0%~10%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=24.4, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 5. 600096.SH: final_action=wait, intraday_signal=hold, intraday_score=0.0944, note=日线可跟踪，但分钟级未确认，优先等回踩
  - step1: trigger=价格回落到 32.31~33.01, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 33.01 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 33.70 且信号继续增强, allocation=剩余仓位（总目标 0%~10%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=30.52, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 6. 000661.SZ: final_action=wait, intraday_signal=hold, intraday_score=-0.0010, note=日线可跟踪，但分钟级未确认，优先等回踩
  - step1: trigger=价格回落到 83.91~85.17, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 85.17 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 86.44 且信号继续增强, allocation=剩余仓位（总目标 0%~10%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=80.64, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 7. 600031.SH: final_action=wait, intraday_signal=buy, intraday_score=0.0472, note=可按买入区间轻仓试探，确认后再补仓
  - step1: trigger=价格回落到 18.61~19.00, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 19.00 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 19.40 且信号继续增强, allocation=剩余仓位（总目标 0%~10%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=17.6, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 8. 000776.SZ: final_action=wait, intraday_signal=hold, intraday_score=0.1226, note=日线可跟踪，但分钟级未确认，优先等回踩
  - step1: trigger=价格回落到 17.58~17.82, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 17.82 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 18.07 且信号继续增强, allocation=剩余仓位（总目标 0%~10%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=16.95, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈
- 9. 600703.SH: final_action=wait, intraday_signal=hold, intraday_score=0.0757, note=日线可跟踪，但分钟级未确认，优先等回踩
  - step1: trigger=价格回落到 11.13~11.48, allocation=40%, condition=仅首笔试仓，观察量价是否稳定
  - step2: trigger=价格重新站稳 11.48 上方, allocation=30%, condition=分钟级信号不弱于 hold，且未跌破止损
  - step3: trigger=价格靠近 11.83 且信号继续增强, allocation=剩余仓位（总目标 0%~10%）, condition=仅在趋势延续时补足，避免一次性追高
  - trailing: initial_stop=10.27, after_tp1=减仓 30%~50%，并将止损抬到成本价附近, after_tp2=继续减仓，并将止损抬到 tp1 附近，采用移动止盈

## 持仓管理
- 1. 600522.SH: action=hold_manage, last_close=30.09, stop=26.52, tp1=35.11, tp2=37.90, intraday_signal=unknown, note=持有观察，按移动止盈规则管理
- 2. 300058.SZ: action=hold_manage, last_close=14.80, stop=13.26, tp1=16.97, tp2=18.17, intraday_signal=unknown, note=持有观察，按移动止盈规则管理
- 3. 300394.SZ: action=hold_manage, last_close=301.60, stop=265.41, tp1=355.89, tp2=390.73, intraday_signal=unknown, note=持有观察，按移动止盈规则管理
- 4. 300418.SZ: action=hold_manage, last_close=49.00, stop=43.12, tp1=57.82, tp2=63.70, intraday_signal=unknown, note=持有观察，按移动止盈规则管理

## 今日操作清单
- 1. 600522.SH [holding]: action=hold_manage, note=持有观察，按移动止盈规则管理
- 2. 300058.SZ [holding]: action=hold_manage, note=持有观察，按移动止盈规则管理
- 3. 300394.SZ [holding]: action=hold_manage, note=持有观察，按移动止盈规则管理
- 4. 300418.SZ [holding]: action=hold_manage, note=持有观察，按移动止盈规则管理
- 5. 601166.SH [watchlist]: action=avoid_chasing, note=分钟级偏弱，避免追高或延后执行
- 6. 002240.SZ [watchlist]: action=wait, note=日线可跟踪，但分钟级未确认，优先等回踩
- 7. 601669.SH [watchlist]: action=wait, note=日线可跟踪，但分钟级未确认，优先等回踩
- 8. 600196.SH [watchlist]: action=wait, note=日线可跟踪，但分钟级未确认，优先等回踩
- 9. 600096.SH [watchlist]: action=wait, note=日线可跟踪，但分钟级未确认，优先等回踩
- 10. 000661.SZ [watchlist]: action=wait, note=日线可跟踪，但分钟级未确认，优先等回踩
- 11. 600031.SH [watchlist]: action=wait, note=可按买入区间轻仓试探，确认后再补仓
- 12. 000776.SZ [watchlist]: action=wait, note=日线可跟踪，但分钟级未确认，优先等回踩
- 13. 600703.SH [watchlist]: action=wait, note=日线可跟踪，但分钟级未确认，优先等回踩

## 结果解读
- 目标模式：return_first（收益优先）。
- 风险状态：UNKNOWN，执行建议：仅供研究参考。
- 允许开新仓，可按目标暴露逐步建仓。
- 重点观察前5：601166.SH, 002240.SZ, 601669.SH, 600196.SH, 600096.SH。