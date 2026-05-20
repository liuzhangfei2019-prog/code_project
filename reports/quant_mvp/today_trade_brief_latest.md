# 今日交易建议摘要（可执行清单）

- run_id: 20260520_064044
- risk_state: NORMAL
- recommendation: 中高置信
- allow_new_positions: True
- hard_stop: False
- target_exposure: 0.80
- intraday_status: EXECUTE
- intraday_action: normal_execute
- intraday_position_scale: 0.80
- freeze_until: 2026-06-19
- watchlist_top10: 002281.SZ, 002384.SZ, 688008.SH, 600522.SH, 600487.SH, 300136.SZ, 603986.SH, 603083.SH, 002428.SZ, 002600.SZ

## 盘中执行决策
- 主流程 PASS、风控 NORMAL，且分钟级出现买入确认，可按计划分批执行。
- pipeline_source: explicit | decision=PASS | run_id=20260520_064044

## 可执行清单（Final Plan）
- 1. 002281.SZ | effective=avoid_chasing | raw=staged_buy | 分钟级偏弱，避免追高或延后执行 | entry={'low': 219.35, 'high': 234.63, 'style': '回踩买入优先，避免追高'} | stop=203.18 | tp1=272.45 | tp2=300.16
- 2. 002384.SZ | effective=wait_for_better_entry | raw=staged_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 210.98, 'high': 225.45, 'style': '回踩买入优先，避免追高'} | stop=195.43 | tp1=262.05 | tp2=288.7
- 3. 688008.SH | effective=avoid_chasing | raw=staged_buy | 分钟级偏弱，避免追高或延后执行 | entry={'low': 234.75, 'high': 252.05, 'style': '回踩买入优先，避免追高'} | stop=217.46 | tp1=291.59 | tp2=321.24
- 4. 600522.SH | effective=avoid_chasing | raw=staged_buy | 分钟级偏弱，避免追高或延后执行 | entry={'low': 42.32, 'high': 45.33, 'style': '回踩买入优先，避免追高'} | stop=39.2 | tp1=52.57 | tp2=57.91
- 5. 600487.SH | effective=avoid_chasing | raw=staged_buy | 分钟级偏弱，避免追高或延后执行 | entry={'low': 71.7, 'high': 76.7, 'style': '回踩买入优先，避免追高'} | stop=66.41 | tp1=89.05 | tp2=98.11
- 6. 300136.SZ | effective=wait_for_better_entry | raw=staged_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 105.45, 'high': 113.22, 'style': '回踩买入优先，避免追高'} | stop=97.68 | tp1=130.98 | tp2=144.3
- 7. 603986.SH | effective=wait_for_better_entry | raw=staged_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 385.84, 'high': 410.02, 'style': '回踩买入优先，避免追高'} | stop=356.01 | tp1=474.76 | tp2=513.75
- 8. 603083.SH | effective=avoid_chasing | raw=staged_buy | 分钟级偏弱，避免追高或延后执行 | entry={'low': 192.3, 'high': 205.82, 'style': '回踩买入优先，避免追高'} | stop=178.13 | tp1=238.86 | tp2=263.15
- 9. 002428.SZ | effective=avoid_chasing | raw=staged_buy | 分钟级偏弱，避免追高或延后执行 | entry={'low': 86.06, 'high': 92.4, 'style': '回踩买入优先，避免追高'} | stop=79.72 | tp1=106.9 | tp2=117.77
- 10. 002600.SZ | effective=avoid_chasing | raw=staged_buy | 分钟级偏弱，避免追高或延后执行 | entry={'low': 16.32, 'high': 17.08, 'style': '回踩买入优先，避免追高'} | stop=15.34 | tp1=19.11 | tp2=20.34
- 11. 002371.SZ | effective=avoid_chasing | raw=staged_buy | 分钟级偏弱，避免追高或延后执行 | entry={'low': 594.15, 'high': 627.15, 'style': '回踩买入优先，避免追高'} | stop=551.58 | tp1=715.49 | tp2=768.71
- 12. 000988.SZ | effective=avoid_chasing | raw=pilot_buy | 分钟级偏弱，避免追高或延后执行 | entry={'low': 150.58, 'high': 160.68, 'style': '回踩买入优先，避免追高'} | stop=139.39 | tp1=186.91 | tp2=204.01
- 13. 601138.SH | effective=normal_execute | raw=pilot_buy | 分钟级确认，可按计划分批执行 | entry={'low': 65.36, 'high': 69.49, 'style': '回踩买入优先，避免追高'} | stop=60.33 | tp1=80.55 | tp2=87.22
- 14. 002475.SZ | effective=wait_for_better_entry | raw=pilot_buy | 分钟级未确认，继续观察等待更好入场 | entry={'low': 68.82, 'high': 73.44, 'style': '回踩买入优先，避免追高'} | stop=63.71 | tp1=85.43 | tp2=93.29
- 15. 601318.SH | effective=avoid_chasing | raw=pilot_buy | 分钟级偏弱，避免追高或延后执行 | entry={'low': 53.66, 'high': 54.72, 'style': '仅在回落到买入区间下沿附近考虑试仓'} | stop=52.28 | tp1=57.57 | tp2=59.28

## 快速动作（Daily Action List）
- 1. 002281.SZ | holding | tighten_stop | 分钟级转弱，收紧止损并降低仓位
- 2. 002384.SZ | holding | tighten_stop | 分钟级转弱，收紧止损并降低仓位
- 3. 000988.SZ | holding | tighten_stop | 分钟级转弱，收紧止损并降低仓位
- 4. 601318.SH | holding | tighten_stop | 分钟级转弱，收紧止损并降低仓位
- 5. 688012.SH | holding | hold_manage | 持有观察，按移动止盈规则管理
- 6. 002407.SZ | holding | hold_manage | 持有观察，按移动止盈规则管理
- 7. 600030.SH | holding | hold_manage | 持有观察，按移动止盈规则管理
- 8. 002281.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 9. 002384.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 10. 688008.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 11. 600522.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 12. 600487.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 13. 300136.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 14. 603986.SH | watchlist | wait | 日线可跟踪，但分钟级未确认，优先等回踩
- 15. 603083.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 16. 002428.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 17. 002600.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 18. 002371.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 19. 000988.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 20. 601138.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 21. 002475.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 22. 601318.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行