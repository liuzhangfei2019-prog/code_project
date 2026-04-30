# 今日交易建议摘要（可执行清单）

- run_id: 20260430_083003
- risk_state: NORMAL
- recommendation: 中性置信
- allow_new_positions: True
- hard_stop: False
- target_exposure: 0.80
- intraday_status: EXECUTE
- intraday_action: normal_execute
- intraday_position_scale: 0.80
- freeze_until: 2026-05-30
- watchlist_top10: 002384.SZ, 002281.SZ, 600487.SH, 601869.SH, 603083.SH, 002709.SZ, 601318.SH, 002407.SZ, 300476.SZ, 300308.SZ

## 盘中执行决策
- 主流程 PASS、风控 NORMAL，且分钟级出现买入确认，可按计划分批执行。
- pipeline_source: explicit | decision=PASS | run_id=20260430_083003

## 可执行清单（Final Plan）
- 1. 002384.SZ | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 175.04, 'high': 187.24, 'style': '回踩买入优先，避免追高'} | stop=162.14 | tp1=217.41 | tp2=239.53
- 2. 002281.SZ | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 126.23, 'high': 134.88, 'style': '回踩买入优先，避免追高'} | stop=116.93 | tp1=156.79 | tp2=172.73
- 3. 600487.SH | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 64.01, 'high': 68.45, 'style': '回踩买入优先，避免追高'} | stop=59.29 | tp1=79.51 | tp2=87.59
- 4. 601869.SH | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 351.99, 'high': 376.36, 'style': '回踩买入优先，避免追高'} | stop=326.06 | tp1=437.21 | tp2=481.68
- 5. 603083.SH | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 162.17, 'high': 173.47, 'style': '回踩买入优先，避免追高'} | stop=150.22 | tp1=201.44 | tp2=221.92
- 6. 002709.SZ | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 56.43, 'high': 60.16, 'style': '回踩买入优先，避免追高'} | stop=52.2 | tp1=70.0 | tp2=76.18
- 7. 601318.SH | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 58.22, 'high': 59.78, 'style': '仅在回落到买入区间下沿附近考虑试仓'} | stop=56.21 | tp1=63.96 | tp2=66.48
- 8. 002407.SZ | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 34.16, 'high': 36.37, 'style': '回踩买入优先，避免追高'} | stop=31.57 | tp1=42.27 | tp2=45.82
- 9. 300476.SZ | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 318.2, 'high': 338.44, 'style': '回踩买入优先，避免追高'} | stop=293.81 | tp1=392.63 | tp2=425.28
- 10. 300308.SZ | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 809.32, 'high': 856.7, 'style': '回踩买入优先，避免追高'} | stop=748.17 | tp1=983.57 | tp2=1059.99
- 11. 002475.SZ | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 65.37, 'high': 69.59, 'style': '回踩买入优先，避免追高'} | stop=60.4 | tp1=80.9 | tp2=87.72
- 12. 600105.SH | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 41.15, 'high': 44.1, 'style': '回踩买入优先，避免追高'} | stop=38.12 | tp1=51.12 | tp2=56.32
- 13. 601138.SH | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 63.46, 'high': 67.08, 'style': '回踩买入优先，避免追高'} | stop=58.8 | tp1=76.75 | tp2=82.58
- 14. 600522.SH | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 32.57, 'high': 34.78, 'style': '回踩买入优先，避免追高'} | stop=30.17 | tp1=40.45 | tp2=44.36
- 15. 000988.SZ | effective=avoid_chasing | raw=avoid_chasing | 分钟级偏弱，避免追高或延后执行 | entry={'low': 113.69, 'high': 120.6, 'style': '回踩买入优先，避免追高'} | stop=104.78 | tp1=139.1 | tp2=150.24

## 快速动作（Daily Action List）
- 1. 002709.SZ | holding | hold_manage | 持有观察，按移动止盈规则管理
- 2. 002384.SZ | holding | tighten_stop | 分钟级转弱，收紧止损并降低仓位
- 3. 601318.SH | holding | tighten_stop | 分钟级转弱，收紧止损并降低仓位
- 4. 300750.SZ | holding | hold_manage | 持有观察，按移动止盈规则管理
- 5. 600030.SH | holding | hold_manage | 持有观察，按移动止盈规则管理
- 6. 600487.SH | holding | tighten_stop | 分钟级转弱，收紧止损并降低仓位
- 7. 301308.SZ | holding | hold_manage | 持有观察，按移动止盈规则管理
- 8. 000988.SZ | holding | hold_manage | 持有观察，按移动止盈规则管理
- 9. 002384.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 10. 002281.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 11. 600487.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 12. 601869.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 13. 603083.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 14. 002709.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 15. 601318.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 16. 002407.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 17. 300476.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 18. 300308.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 19. 002475.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 20. 600105.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 21. 601138.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 22. 600522.SH | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行
- 23. 000988.SZ | watchlist | avoid_chasing | 分钟级偏弱，避免追高或延后执行