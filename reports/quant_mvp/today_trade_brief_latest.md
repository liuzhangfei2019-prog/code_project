# 今日交易建议摘要（可执行清单）

- run_id: 20260522_083003
- risk_state: WARN
- recommendation: 轻仓观察
- allow_new_positions: True
- hard_stop: False
- target_exposure: 0.30
- intraday_status: WAIT
- intraday_action: low_absorb_only
- intraday_position_scale: 0.30
- freeze_until: 2026-06-21
- watchlist_top10: 688008.SH, 603986.SH, 002281.SZ, 300274.SZ, 002407.SZ, 002371.SZ, 002050.SZ, 002156.SZ, 601318.SH, 600522.SH

## 盘中执行决策
- 主流程 PASS 但日内风控 WARN，只允许低吸或分批小仓，不追高。
- pipeline_source: explicit | decision=PASS | run_id=20260522_083003

## 可执行清单（Final Plan）
- 1. 688008.SH | effective=wait_for_better_entry | raw=staged_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 249.06, 'high': 267.41, 'style': '回踩买入优先，避免追高'} | stop=230.71 | tp1=309.36 | tp2=340.82
- 2. 603986.SH | effective=wait_for_better_entry | raw=staged_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 410.3, 'high': 438.55, 'style': '回踩买入优先，避免追高'} | stop=380.07 | tp1=509.64 | tp2=561.47
- 3. 002281.SZ | effective=avoid_chasing | raw=staged_buy | 分钟级偏弱，避免追高或延后执行 | entry={'low': 206.44, 'high': 221.22, 'style': '回踩买入优先，避免追高'} | stop=191.22 | tp1=256.41 | tp2=282.49
- 4. 300274.SZ | effective=wait_for_better_entry | raw=staged_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 157.38, 'high': 167.71, 'style': '回踩买入优先，避免追高'} | stop=145.53 | tp1=195.15 | tp2=212.03
- 5. 002407.SZ | effective=wait_for_better_entry | raw=staged_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 38.77, 'high': 41.53, 'style': '回踩买入优先，避免追高'} | stop=35.91 | tp1=48.16 | tp2=53.05
- 6. 002371.SZ | effective=wait_for_better_entry | raw=staged_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 634.99, 'high': 671.16, 'style': '回踩买入优先，避免追高'} | stop=588.32 | tp1=767.99 | tp2=826.33
- 7. 002050.SZ | effective=low_absorb_only | raw=staged_buy | 仅低吸，不追高 | entry={'low': 51.02, 'high': 53.36, 'style': '回踩买入优先，避免追高'} | stop=48.01 | tp1=59.6 | tp2=63.37
- 8. 002156.SZ | effective=wait_for_better_entry | raw=staged_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 58.7, 'high': 62.65, 'style': '回踩买入优先，避免追高'} | stop=54.35 | tp1=72.88 | tp2=79.61
- 9. 601318.SH | effective=wait_for_better_entry | raw=pilot_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 52.98, 'high': 53.99, 'style': '仅在回落到买入区间下沿附近考虑试仓'} | stop=51.68 | tp1=56.69 | tp2=58.31
- 10. 600522.SH | effective=wait_for_better_entry | raw=pilot_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 39.8, 'high': 42.66, 'style': '回踩买入优先，避免追高'} | stop=36.87 | tp1=49.44 | tp2=54.47
- 11. 000988.SZ | effective=wait_for_better_entry | raw=pilot_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 146.26, 'high': 156.32, 'style': '回踩买入优先，避免追高'} | stop=135.48 | tp1=181.67 | tp2=200.15
- 12. 002709.SZ | effective=wait_for_better_entry | raw=pilot_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 54.82, 'high': 58.64, 'style': '回踩买入优先，避免追高'} | stop=50.78 | tp1=68.1 | tp2=75.02
- 13. 000333.SZ | effective=low_absorb_only | raw=pilot_buy | 仅低吸，不追高 | entry={'low': 80.63, 'high': 81.83, 'style': '区间内可分批跟进'} | stop=79.05 | tp1=85.58 | tp2=88.02
- 14. 000725.SZ | effective=low_absorb_only | raw=pilot_buy | 仅低吸，不追高 | entry={'low': 4.54, 'high': 4.73, 'style': '回踩买入优先，避免追高'} | stop=4.29 | tp1=5.26 | tp2=5.57
- 15. 600580.SH | effective=wait_for_better_entry | raw=pilot_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 39.55, 'high': 40.98, 'style': '回踩买入优先，避免追高'} | stop=37.7 | tp1=44.83 | tp2=47.14

## 快速动作（Daily Action List）
- 1. 002281.SZ | holding | tighten_stop | 分钟级转弱，收紧止损并降低仓位
- 2. 688008.SH | holding | tighten_stop | 分钟级转弱，收紧止损并降低仓位
- 3. 300274.SZ | holding | tighten_stop | 分钟级转弱，收紧止损并降低仓位
- 4. 002050.SZ | holding | hold_manage | 持有观察，按移动止盈规则管理
- 5. 002407.SZ | holding | tighten_stop | 分钟级转弱，收紧止损并降低仓位
- 6. 002384.SZ | holding | tighten_stop | 分钟级转弱，收紧止损并降低仓位
- 7. 600030.SH | holding | hold_manage | 持有观察，按移动止盈规则管理
- 8. 601318.SH | holding | tighten_stop | 分钟级转弱，收紧止损并降低仓位
- 9. 688008.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 10. 603986.SH | watchlist | wait | 日线可跟踪，但分钟级未确认，优先等回踩
- 11. 002281.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 12. 300274.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 13. 002407.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 14. 002371.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 15. 002050.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 16. 002156.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 17. 601318.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 18. 600522.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 19. 000988.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 20. 002709.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 21. 000333.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 22. 000725.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 23. 600580.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行