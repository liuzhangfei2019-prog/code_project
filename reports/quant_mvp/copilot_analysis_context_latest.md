# Copilot Analysis Context

## Rules
- 只能依据下方结构化上下文写结论，不允许补充未出现的持仓、动作或价格关系。
- `real_positions` 是唯一的当前持仓来源；watchlist 和 intraday 只允许写成候选或观察对象。
- 若某个结论缺少字段支持，必须明确写“数据未提供”，不能猜测。
- 所有引用的 symbol、signal、action 必须逐项来自上下文字段。

## Structured Context
```json
{
  "generated_at": "2026-05-20T17:45:02",
  "data_asof": "2026-05-07",
  "source_dates": {
    "pipeline_window_end": "2026-05-19",
    "daily_guard_period_end": "2026-05-19",
    "stock_advice_asof": "2026-05-19",
    "today_trade_brief_generated_date": "2026-05-20",
    "intraday_generated_date": "2026-05-20",
    "real_positions_asof": "2026-05-07"
  },
  "source_date_policy": "允许日线/选股使用 T-1 稳定口径，盘中/真实持仓使用 T 当日口径；报告必须显式说明该组合。",
  "context_warnings": [
    "real_positions_track_latest.json is stale versus pipeline window_end: real_positions=2026-05-07, pipeline=2026-05-19",
    "intraday_advice_latest.json is newer than daily pipeline window_end: intraday=2026-05-20, pipeline=2026-05-19",
    "today_trade_brief_latest.json is newer than daily pipeline window_end: brief=2026-05-20, pipeline=2026-05-19"
  ],
  "report_dir": "/opt/pyproject/quant/reports/quant_mvp",
  "report_refresh": {
    "trigger": "manual",
    "trigger_label": "手动刷新",
    "scope": "手动刷新",
    "updated_sections": [
      "整篇报告"
    ],
    "updated_at": "2026-05-20 17:45:02"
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
    "执行摘要": "2026-05-20 14:44:34",
    "真实持仓分析": "2026-05-07 10:43:33",
    "环境与风险": "2026-05-20 14:43:47",
    "候选与观察名单": "2026-05-20 14:45:15"
  },
  "pipeline": {
    "run_id": "20260520_064044",
    "decision": "PASS",
    "final_eval_tag": "initial",
    "annual_return_pct": 24.31,
    "max_drawdown_pct": -22.4,
    "sharpe": 1.429,
    "universe_count": 110,
    "window_start": "2025-06-01",
    "window_end": "2026-05-19"
  },
  "guard": {
    "risk_state": "NORMAL",
    "recommendation": "中高置信",
    "annual_return_pct": 15.96,
    "max_drawdown_pct": -25.08,
    "sharpe": 1.117,
    "recent_sharpe": 0.566,
    "recent_drawdown_pct": -3.65
  },
  "execution_gate": {
    "allow_new_positions": true,
    "target_exposure": 0.8,
    "freeze_until": "2026-06-19"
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
    "generated_at": "2026-05-20T14:45:15",
    "frequency": "15m",
    "count": 240,
    "decision": {
      "status": "EXECUTE",
      "action": "normal_execute",
      "new_position_permission": "allowed",
      "position_scale": 0.8,
      "reason": "主流程 PASS、风控 NORMAL，且分钟级出现买入确认，可按计划分批执行。"
    },
    "pipeline_context": {
      "source_path": "reports/quant_mvp/daily_pipeline_20260520_064044/pipeline_summary.json",
      "run_id": "20260520_064044",
      "decision": "PASS",
      "final_eval_tag": "initial",
      "window_end": "2026-05-19",
      "is_stable_for_intraday": true,
      "source_policy": "stable_t_minus_1"
    },
    "top_signals": [
      {
        "symbol": "601138.SH",
        "ashare_symbol": "601138.XSHG",
        "last_close": 67.79,
        "momentum": 0.009831669894235118,
        "intraday_vol": 0.006053359962363043,
        "breakout": -0.014107038976148956,
        "volume_z": 0.38439380005359314,
        "score": 0.06001757565158939,
        "signal": "buy",
        "execution_action": "normal_execute"
      },
      {
        "symbol": "603986.SH",
        "ashare_symbol": "603986.XSHG",
        "last_close": 445.02,
        "momentum": 0.017025847293004492,
        "intraday_vol": 0.01452408121830092,
        "breakout": 0.0,
        "volume_z": 0.03338089258472395,
        "score": 0.01316911838450133,
        "signal": "hold",
        "execution_action": "wait_for_better_entry"
      },
      {
        "symbol": "002475.SZ",
        "ashare_symbol": "002475.XSHE",
        "last_close": 70.29,
        "momentum": 0.004142857142857226,
        "intraday_vol": 0.007015533758508934,
        "breakout": -0.031818181818181634,
        "volume_z": -0.06661627067974436,
        "score": -0.015066326574442571,
        "signal": "hold",
        "execution_action": "wait_for_better_entry"
      },
      {
        "symbol": "300136.SZ",
        "ashare_symbol": "300136.XSHE",
        "last_close": 111.84,
        "momentum": 0.0136862140850178,
        "intraday_vol": 0.010806355586531537,
        "breakout": -0.015059445178335462,
        "volume_z": -0.18314498807640328,
        "score": -0.02374886920917232,
        "signal": "hold",
        "execution_action": "wait_for_better_entry"
      },
      {
        "symbol": "002384.SZ",
        "ashare_symbol": "002384.XSHE",
        "last_close": 222.78,
        "momentum": 0.017446108878333977,
        "intraday_vol": 0.0076584444215731995,
        "breakout": -0.012368666046016719,
        "volume_z": -0.25389452367303034,
        "score": -0.030749629873555447,
        "signal": "hold",
        "execution_action": "wait_for_better_entry"
      },
      {
        "symbol": "002371.SZ",
        "ashare_symbol": "002371.XSHE",
        "last_close": 654.8,
        "momentum": 0.025705289869828674,
        "intraday_vol": 0.00762725342782185,
        "breakout": -0.00787878787878793,
        "volume_z": -0.46973570859218206,
        "score": -0.05685312613476062,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "002600.SZ",
        "ashare_symbol": "002600.XSHE",
        "last_close": 16.23,
        "momentum": 0.023974763406940047,
        "intraday_vol": 0.01417565452149935,
        "breakout": -0.04191263282172375,
        "volume_z": -0.4828277397979095,
        "score": -0.06805822222382,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "688008.SH",
        "ashare_symbol": "688008.XSHG",
        "last_close": 256.66,
        "momentum": 0.007062701090795098,
        "intraday_vol": 0.009592248334077198,
        "breakout": -0.020306893656004243,
        "volume_z": -0.45211456051448945,
        "score": -0.06920625676617288,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "000988.SZ",
        "ashare_symbol": "000988.XSHE",
        "last_close": 163.83,
        "momentum": -0.020682646900591628,
        "intraday_vol": 0.012164839830372517,
        "breakout": -0.04125702247190999,
        "volume_z": -0.42375230414613224,
        "score": -0.08769093856776089,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "601318.SH",
        "ashare_symbol": "601318.XSHG",
        "last_close": 54.09,
        "momentum": 0.0014812071838550267,
        "intraday_vol": 0.002757349333950726,
        "breakout": -0.008432630614115366,
        "volume_z": -0.6296324394401301,
        "score": -0.09572007723612695,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      }
    ]
  },
  "today_trade_brief": {
    "intraday_decision": {
      "status": "EXECUTE",
      "action": "normal_execute",
      "new_position_permission": "allowed",
      "position_scale": 0.8,
      "reason": "主流程 PASS、风控 NORMAL，且分钟级出现买入确认，可按计划分批执行。"
    },
    "intraday_pipeline_context": {
      "source_path": "reports/quant_mvp/daily_pipeline_20260520_064044/intraday_pipeline_context.json",
      "run_id": "20260520_064044",
      "decision": "PASS",
      "final_eval_tag": "initial",
      "window_end": "2026-05-19",
      "is_stable_for_intraday": true,
      "source_policy": "explicit"
    },
    "top_watchlist_symbols": [
      "002281.SZ",
      "002384.SZ",
      "688008.SH",
      "600522.SH",
      "600487.SH",
      "300136.SZ",
      "603986.SH",
      "603083.SH",
      "002428.SZ",
      "002600.SZ"
    ],
    "final_execution_plan": [
      {
        "symbol": "002281.SZ",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 219.35,
          "high": 234.63,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 203.18,
        "take_profit_1": 272.45,
        "take_profit_2": 300.16,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "002384.SZ",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "wait_for_better_entry",
        "action_text": "分钟级未确认，继续观察等待更好入场",
        "entry_zone": {
          "low": 210.98,
          "high": 225.45,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 195.43,
        "take_profit_1": 262.05,
        "take_profit_2": 288.7,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "688008.SH",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 234.75,
          "high": 252.05,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 217.46,
        "take_profit_1": 291.59,
        "take_profit_2": 321.24,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "600522.SH",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 42.32,
          "high": 45.33,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 39.2,
        "take_profit_1": 52.57,
        "take_profit_2": 57.91,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "600487.SH",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 71.7,
          "high": 76.7,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 66.41,
        "take_profit_1": 89.05,
        "take_profit_2": 98.11,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "300136.SZ",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "wait_for_better_entry",
        "action_text": "分钟级未确认，继续观察等待更好入场",
        "entry_zone": {
          "low": 105.45,
          "high": 113.22,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 97.68,
        "take_profit_1": 130.98,
        "take_profit_2": 144.3,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "603986.SH",
        "action": "staged_buy",
        "previous_action": "wait",
        "effective_action": "wait_for_better_entry",
        "action_text": "分钟级未确认，继续观察等待更好入场",
        "entry_zone": {
          "low": 385.84,
          "high": 410.02,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 356.01,
        "take_profit_1": 474.76,
        "take_profit_2": 513.75,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "603083.SH",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 192.3,
          "high": 205.82,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 178.13,
        "take_profit_1": 238.86,
        "take_profit_2": 263.15,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "002428.SZ",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 86.06,
          "high": 92.4,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 79.72,
        "take_profit_1": 106.9,
        "take_profit_2": 117.77,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "002600.SZ",
        "action": "staged_buy",
        "previous_action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 16.32,
          "high": 17.08,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 15.34,
        "take_profit_1": 19.11,
        "take_profit_2": 20.34,
        "position_hint": "28%~48%",
        "confidence": "high"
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
