# Copilot Analysis Context

## Rules
- 只能依据下方结构化上下文写结论，不允许补充未出现的持仓、动作或价格关系。
- `real_positions` 是唯一的当前持仓来源；watchlist 和 intraday 只允许写成候选或观察对象。
- 若某个结论缺少字段支持，必须明确写“数据未提供”，不能猜测。
- 所有引用的 symbol、signal、action 必须逐项来自上下文字段。

## Structured Context
```json
{
  "generated_at": "2026-05-22T14:45:17",
  "data_asof": "2026-05-07",
  "source_dates": {
    "pipeline_window_end": "2026-05-21",
    "daily_guard_period_end": "2026-05-21",
    "stock_advice_asof": "2026-05-21",
    "today_trade_brief_generated_date": "2026-05-22",
    "intraday_generated_date": "2026-05-22",
    "real_positions_asof": "2026-05-07"
  },
  "source_date_policy": "允许日线/选股使用 T-1 稳定口径，盘中/真实持仓使用 T 当日口径；报告必须显式说明该组合。",
  "context_warnings": [
    "real_positions_track_latest.json is stale versus pipeline window_end: real_positions=2026-05-07, pipeline=2026-05-21",
    "intraday_advice_latest.json is newer than daily pipeline window_end: intraday=2026-05-22, pipeline=2026-05-21",
    "today_trade_brief_latest.json is newer than daily pipeline window_end: brief=2026-05-22, pipeline=2026-05-21"
  ],
  "report_dir": "/opt/pyproject/quant/reports/quant_mvp",
  "report_refresh": {
    "trigger": "intraday",
    "trigger_label": "分钟级信号",
    "scope": "局部刷新",
    "updated_sections": [
      "候选与观察名单"
    ],
    "updated_at": "2026-05-22 14:45:17"
  },
  "sources": {
    "pipeline_summary": "/opt/pyproject/quant/reports/quant_mvp/daily_pipeline_latest/pipeline_summary.json",
    "daily_guard_latest": "/opt/pyproject/quant/reports/quant_mvp/daily_guard_latest.json",
    "stock_advice_latest": "/opt/pyproject/quant/reports/quant_mvp/stock_advice_latest.json",
    "intraday_advice_latest": "/opt/pyproject/quant/reports/quant_mvp/intraday_advice_latest.json",
    "real_positions_track_latest": "/opt/pyproject/quant/reports/quant_mvp/real_positions_track_latest.json",
    "today_trade_brief_latest": "/opt/pyproject/quant/reports/quant_mvp/today_trade_brief_latest.json"
  },
  "section_update_times": {
    "执行摘要": "2026-05-22 08:41:20",
    "真实持仓分析": "2026-05-07 10:43:33",
    "环境与风险": "2026-05-22 08:40:36",
    "候选与观察名单": "2026-05-22 14:45:17"
  },
  "pipeline": {
    "run_id": "20260522_083003",
    "decision": "PASS",
    "final_eval_tag": "initial",
    "annual_return_pct": 15.46,
    "max_drawdown_pct": -20.78,
    "sharpe": 1.161,
    "universe_count": 110,
    "window_start": "2021-01-01",
    "window_end": "2026-05-21"
  },
  "guard": {
    "risk_state": "WARN",
    "recommendation": "轻仓观察",
    "annual_return_pct": 33.5,
    "max_drawdown_pct": -6.2,
    "sharpe": 2.352,
    "recent_sharpe": 2.736,
    "recent_drawdown_pct": -1.23
  },
  "execution_gate": {
    "allow_new_positions": true,
    "target_exposure": 0.3,
    "freeze_until": "2026-06-21"
  },
  "real_positions": {
    "asof": "2026-05-07",
    "total_market_value": 18134.0,
    "total_pnl": 1834.0,
    "tracked_positions": [
      {
        "symbol": "603083.SH",
        "shares": 100,
        "cost_price": 163.0,
        "current_price": 181.34,
        "market_value": 18134.0,
        "pnl": 1834.0,
        "pnl_pct": 0.1125,
        "stop_loss": 157.71,
        "take_profit_1": 211.48,
        "take_profit_2": 232.99,
        "distance_to_stop_pct": -0.1303,
        "distance_to_take_profit_1_pct": 0.1662,
        "distance_to_take_profit_2_pct": 0.2848,
        "risk_alert": "正常跟踪",
        "intraday_confirmation": {
          "signal": "hold",
          "score": -0.02221473629576109
        },
        "action": "hold_manage",
        "action_text": "暂时继续持有，按移动止盈规则管理。",
        "opened_at": "",
        "note": "",
        "price_source": "realtime_quote",
        "risk_point_source": "stock_advice_or_default"
      }
    ]
  },
  "intraday": {
    "generated_at": "2026-05-22T14:45:17",
    "frequency": "15m",
    "count": 240,
    "decision": {
      "status": "WAIT",
      "action": "low_absorb_only",
      "new_position_permission": "reduced",
      "position_scale": 0.3,
      "reason": "主流程 PASS 但日内风控 WARN，只允许低吸或分批小仓，不追高。"
    },
    "pipeline_context": {
      "source_path": "reports/quant_mvp/daily_pipeline_20260522_083003/pipeline_summary.json",
      "run_id": "20260522_083003",
      "decision": "PASS",
      "final_eval_tag": "initial",
      "window_end": "2026-05-21",
      "is_stable_for_intraday": true,
      "source_policy": "stable_t_minus_1"
    },
    "top_signals": [
      {
        "symbol": "002371.SZ",
        "ashare_symbol": "002371.XSHE",
        "last_close": 665.56,
        "momentum": 0.040392671793909596,
        "intraday_vol": 0.010379681501063151,
        "breakout": -0.02961202560251952,
        "volume_z": -0.03266071128153042,
        "score": 0.013357788553095142,
        "signal": "hold",
        "execution_action": "wait_for_better_entry"
      },
      {
        "symbol": "603986.SH",
        "ashare_symbol": "603986.XSHG",
        "last_close": 469.81,
        "momentum": 0.0665380249716232,
        "intraday_vol": 0.015538134533988423,
        "breakout": -0.0067231865367132215,
        "volume_z": -0.22793788986194807,
        "score": 0.00460676853812254,
        "signal": "hold",
        "execution_action": "wait_for_better_entry"
      },
      {
        "symbol": "688008.SH",
        "ashare_symbol": "688008.XSHG",
        "last_close": 272.75,
        "momentum": 0.031190926275992403,
        "intraday_vol": 0.01139387531209915,
        "breakout": -0.014417865144178643,
        "volume_z": -0.3123769283985837,
        "score": -0.03174478527164805,
        "signal": "hold",
        "execution_action": "wait_for_better_entry"
      },
      {
        "symbol": "002281.SZ",
        "ashare_symbol": "002281.XSHE",
        "last_close": 216.13,
        "momentum": 0.014266272467032604,
        "intraday_vol": 0.013265989817091895,
        "breakout": -0.0403605363644437,
        "volume_z": -0.37052882391157227,
        "score": -0.057031551719471774,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "002407.SZ",
        "ashare_symbol": "002407.XSHE",
        "last_close": 42.68,
        "momentum": -0.00697999069334565,
        "intraday_vol": 0.011685827199087168,
        "breakout": -0.01658986175115207,
        "volume_z": -0.4753631071288329,
        "score": -0.08149659781004745,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "000725.SZ",
        "ashare_symbol": "000725.XSHE",
        "last_close": 5.15,
        "momentum": 0.0751565762004176,
        "intraday_vol": 0.017428409010069718,
        "breakout": -0.0019379844961240345,
        "volume_z": -0.9042587801337261,
        "score": -0.09066032119102621,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "300274.SZ",
        "ashare_symbol": "300274.XSHE",
        "last_close": 164.34,
        "momentum": -0.007009063444108787,
        "intraday_vol": 0.011505053714747906,
        "breakout": -0.045034574931721805,
        "volume_z": -0.616668142494839,
        "score": -0.10836403834219051,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "600522.SH",
        "ashare_symbol": "600522.XSHG",
        "last_close": 43.68,
        "momentum": 0.006915629322268302,
        "intraday_vol": 0.011623219659894614,
        "breakout": -0.004557885141294515,
        "volume_z": -1.1807996429804222,
        "score": -0.17586100834782675,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "002050.SZ",
        "ashare_symbol": "002050.XSHE",
        "last_close": 53.63,
        "momentum": 0.011886792452830308,
        "intraday_vol": 0.005346954068695817,
        "breakout": -0.004085422469823574,
        "volume_z": -1.2349926510026616,
        "score": -0.1794089578637634,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "000988.SZ",
        "ashare_symbol": "000988.XSHE",
        "last_close": 156.2,
        "momentum": 0.006443298969072142,
        "intraday_vol": 0.007074367315516005,
        "breakout": -0.01847429935905487,
        "volume_z": -1.3363377189136956,
        "score": -0.2013722468420716,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      }
    ]
  },
  "today_trade_brief": {
    "intraday_decision": {
      "status": "WAIT",
      "action": "low_absorb_only",
      "new_position_permission": "reduced",
      "position_scale": 0.3,
      "reason": "主流程 PASS 但日内风控 WARN，只允许低吸或分批小仓，不追高。"
    },
    "intraday_pipeline_context": {
      "source_path": "reports/quant_mvp/daily_pipeline_20260522_083003/intraday_pipeline_context.json",
      "run_id": "20260522_083003",
      "decision": "PASS",
      "final_eval_tag": "initial",
      "window_end": "2026-05-21",
      "is_stable_for_intraday": true,
      "source_policy": "explicit"
    },
    "top_watchlist_symbols": [
      "688008.SH",
      "603986.SH",
      "002281.SZ",
      "300274.SZ",
      "002407.SZ",
      "002371.SZ",
      "002050.SZ",
      "002156.SZ",
      "601318.SH",
      "600522.SH"
    ],
    "final_execution_plan": [
      {
        "symbol": "688008.SH",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "wait_for_better_entry",
        "action_text": "分钟级未确认，继续观察等待更好入场",
        "entry_zone": {
          "low": 249.06,
          "high": 267.41,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 230.71,
        "take_profit_1": 309.36,
        "take_profit_2": 340.82,
        "position_hint": "10%~18%",
        "confidence": "high"
      },
      {
        "symbol": "603986.SH",
        "action": "staged_buy",
        "previous_action": "wait",
        "effective_action": "wait_for_better_entry",
        "action_text": "分钟级未确认，继续观察等待更好入场",
        "entry_zone": {
          "low": 410.3,
          "high": 438.55,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 380.07,
        "take_profit_1": 509.64,
        "take_profit_2": 561.47,
        "position_hint": "10%~18%",
        "confidence": "high"
      },
      {
        "symbol": "002281.SZ",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 206.44,
          "high": 221.22,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 191.22,
        "take_profit_1": 256.41,
        "take_profit_2": 282.49,
        "position_hint": "10%~18%",
        "confidence": "high"
      },
      {
        "symbol": "300274.SZ",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "wait_for_better_entry",
        "action_text": "分钟级未确认，继续观察等待更好入场",
        "entry_zone": {
          "low": 157.38,
          "high": 167.71,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 145.53,
        "take_profit_1": 195.15,
        "take_profit_2": 212.03,
        "position_hint": "10%~18%",
        "confidence": "high"
      },
      {
        "symbol": "002407.SZ",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "wait_for_better_entry",
        "action_text": "分钟级未确认，继续观察等待更好入场",
        "entry_zone": {
          "low": 38.77,
          "high": 41.53,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 35.91,
        "take_profit_1": 48.16,
        "take_profit_2": 53.05,
        "position_hint": "10%~18%",
        "confidence": "high"
      },
      {
        "symbol": "002371.SZ",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "wait_for_better_entry",
        "action_text": "分钟级未确认，继续观察等待更好入场",
        "entry_zone": {
          "low": 634.99,
          "high": 671.16,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 588.32,
        "take_profit_1": 767.99,
        "take_profit_2": 826.33,
        "position_hint": "10%~18%",
        "confidence": "high"
      },
      {
        "symbol": "002050.SZ",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "low_absorb_only",
        "action_text": "仅低吸，不追高",
        "entry_zone": {
          "low": 51.02,
          "high": 53.36,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 48.01,
        "take_profit_1": 59.6,
        "take_profit_2": 63.37,
        "position_hint": "10%~18%",
        "confidence": "high"
      },
      {
        "symbol": "002156.SZ",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "wait_for_better_entry",
        "action_text": "分钟级未确认，继续观察等待更好入场",
        "entry_zone": {
          "low": 58.7,
          "high": 62.65,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 54.35,
        "take_profit_1": 72.88,
        "take_profit_2": 79.61,
        "position_hint": "10%~18%",
        "confidence": "high"
      },
      {
        "symbol": "601318.SH",
        "action": "pilot_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "wait_for_better_entry",
        "action_text": "分钟级未确认，继续观察等待更好入场",
        "entry_zone": {
          "low": 52.98,
          "high": 53.99,
          "style": "仅在回落到买入区间下沿附近考虑试仓"
        },
        "stop_loss": 51.68,
        "take_profit_1": 56.69,
        "take_profit_2": 58.31,
        "position_hint": "4%~9%",
        "confidence": "medium"
      },
      {
        "symbol": "600522.SH",
        "action": "pilot_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "wait_for_better_entry",
        "action_text": "分钟级未确认，继续观察等待更好入场",
        "entry_zone": {
          "low": 39.8,
          "high": 42.66,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 36.87,
        "take_profit_1": 49.44,
        "take_profit_2": 54.47,
        "position_hint": "4%~9%",
        "confidence": "medium"
      }
    ]
  },
  "invariants": [
    "real_positions 是唯一允许写成当前持仓的来源",
    "watchlist 和 intraday 信号只能写成观察或候选，不得写成已持仓",
    "若上下文无字段支持，不得自行推断 symbol 的持仓身份或操作状态"
  ]
}
```
