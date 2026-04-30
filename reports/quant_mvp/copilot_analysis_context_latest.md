# Copilot Analysis Context

## Rules
- 只能依据下方结构化上下文写结论，不允许补充未出现的持仓、动作或价格关系。
- `real_positions` 是唯一的当前持仓来源；watchlist 和 intraday 只允许写成候选或观察对象。
- 若某个结论缺少字段支持，必须明确写“数据未提供”，不能猜测。
- 所有引用的 symbol、signal、action 必须逐项来自上下文字段。

## Structured Context
```json
{
  "generated_at": "2026-04-30T15:30:21",
  "data_asof": "2026-04-30",
  "source_dates": {
    "pipeline_window_end": "2026-04-29",
    "daily_guard_period_end": "2026-04-29",
    "stock_advice_asof": "2026-04-29",
    "today_trade_brief_generated_date": "2026-04-30",
    "intraday_generated_date": "2026-04-30",
    "real_positions_asof": "2026-04-30"
  },
  "source_date_policy": "允许日线/选股使用 T-1 稳定口径，盘中/真实持仓使用 T 当日口径；报告必须显式说明该组合。",
  "report_dir": "/opt/pyproject/quant/reports/quant_mvp",
  "report_refresh": {
    "trigger": "real_positions",
    "trigger_label": "真实持仓",
    "scope": "局部刷新",
    "updated_sections": [
      "真实持仓分析"
    ],
    "updated_at": "2026-04-30 15:30:21"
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
    "执行摘要": "2026-04-30 08:40:52",
    "真实持仓分析": "2026-04-30 15:30:21",
    "环境与风险": "2026-04-30 08:40:11",
    "候选与观察名单": "2026-04-30 14:45:12"
  },
  "pipeline": {
    "run_id": "20260430_083003",
    "decision": "PASS",
    "final_eval_tag": "corrected_b",
    "annual_return_pct": 14.15,
    "max_drawdown_pct": -24.49,
    "sharpe": 0.916,
    "universe_count": 110,
    "window_start": "2025-05-01",
    "window_end": "2026-04-29"
  },
  "guard": {
    "risk_state": "NORMAL",
    "recommendation": "中性置信",
    "annual_return_pct": 13.45,
    "max_drawdown_pct": -32.26,
    "sharpe": 0.826,
    "recent_sharpe": 3.793,
    "recent_drawdown_pct": -3.96
  },
  "execution_gate": {
    "allow_new_positions": true,
    "target_exposure": 0.8,
    "freeze_until": "2026-05-30"
  },
  "real_positions": {
    "asof": "2026-04-30",
    "total_market_value": 17497.0,
    "total_pnl": 1197.0,
    "tracked_positions": [
      {
        "symbol": "603083.SH",
        "shares": 100,
        "cost_price": 163.0,
        "current_price": 174.97,
        "market_value": 17497.0,
        "pnl": 1197.0,
        "pnl_pct": 0.0734,
        "stop_loss": 150.22,
        "take_profit_1": 201.44,
        "take_profit_2": 221.92,
        "distance_to_stop_pct": -0.1415,
        "distance_to_take_profit_1_pct": 0.1513,
        "distance_to_take_profit_2_pct": 0.2683,
        "risk_alert": "正常跟踪",
        "intraday_confirmation": {
          "signal": "hold",
          "score": -0.03995845858322905
        },
        "action": "hold_manage",
        "action_text": "暂时继续持有，按移动止盈规则管理。",
        "opened_at": "",
        "note": "",
        "price_source": "realtime_quote"
      }
    ]
  },
  "intraday": {
    "generated_at": "2026-04-30T14:45:12",
    "frequency": "15m",
    "count": 240,
    "decision": {
      "status": "WAIT",
      "action": "wait_for_better_entry",
      "new_position_permission": "watch_only",
      "position_scale": 0.0,
      "reason": "主流程 PASS、风控 NORMAL，但分钟级仅为 hold，等待更好的入场窗口。"
    },
    "pipeline_context": {
      "source_path": "reports/quant_mvp/daily_pipeline_20260430_083003/pipeline_summary.json",
      "run_id": "20260430_083003",
      "decision": "PASS",
      "final_eval_tag": "corrected_b",
      "window_end": "2026-04-29",
      "is_stable_for_intraday": true,
      "source_policy": "stable_t_minus_1"
    },
    "top_signals": [
      {
        "symbol": "603083.SH",
        "ashare_symbol": "603083.XSHG",
        "last_close": 175.13,
        "momentum": -0.010229456312874419,
        "intraday_vol": 0.019255686630609715,
        "breakout": -0.06597333333333333,
        "volume_z": -0.10842338658048047,
        "score": -0.03995845858322905,
        "signal": "hold",
        "execution_action": "wait_for_better_entry"
      },
      {
        "symbol": "002384.SZ",
        "ashare_symbol": "002384.XSHE",
        "last_close": 186.99,
        "momentum": 0.010756756756756802,
        "intraday_vol": 0.0077069231438846,
        "breakout": -0.025840062516280127,
        "volume_z": -0.3537825592789171,
        "score": -0.05278488913197859,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "002281.SZ",
        "ashare_symbol": "002281.XSHE",
        "last_close": 143.35,
        "momentum": 0.027451261467889898,
        "intraday_vol": 0.012465484752220576,
        "breakout": -0.01922550629447184,
        "volume_z": -0.5386464204437408,
        "score": -0.06929184132177116,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "600487.SH",
        "ashare_symbol": "600487.XSHG",
        "last_close": 65.71,
        "momentum": -0.012176788935658434,
        "intraday_vol": 0.008445149565547818,
        "breakout": -0.03367647058823542,
        "volume_z": -0.3590756614557269,
        "score": -0.07020058605729367,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "002709.SZ",
        "ashare_symbol": "002709.XSHE",
        "last_close": 60.71,
        "momentum": 0.01794097920858495,
        "intraday_vol": 0.00554659035218814,
        "breakout": -0.004754098360655767,
        "volume_z": -0.707713442684615,
        "score": -0.0965555176596808,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "601869.SH",
        "ashare_symbol": "601869.XSHG",
        "last_close": 354.97,
        "momentum": 0.015970691777097423,
        "intraday_vol": 0.017156354637664187,
        "breakout": -0.046420416386836694,
        "volume_z": -0.6331631087721747,
        "score": -0.09730887086561306,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "600522.SH",
        "ashare_symbol": "600522.XSHG",
        "last_close": 33.06,
        "momentum": 0.002121855107608317,
        "intraday_vol": 0.008382655552352557,
        "breakout": -0.03755458515283838,
        "volume_z": -0.8916732026408832,
        "score": -0.14155922271722526,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "002407.SZ",
        "ashare_symbol": "002407.XSHE",
        "last_close": 36.13,
        "momentum": 0.024673851389676926,
        "intraday_vol": 0.006299307893809781,
        "breakout": -0.01526301444535283,
        "volume_z": -1.0734785008040464,
        "score": -0.14929623618514948,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "000988.SZ",
        "ashare_symbol": "000988.XSHE",
        "last_close": 119.66,
        "momentum": 0.021076883693147863,
        "intraday_vol": 0.007600436342646985,
        "breakout": -0.0108291311895512,
        "volume_z": -1.1181355669650335,
        "score": -0.15770627415064853,
        "signal": "avoid",
        "execution_action": "avoid_chasing"
      },
      {
        "symbol": "300308.SZ",
        "ashare_symbol": "300308.XSHE",
        "last_close": 858.0,
        "momentum": 0.004660312404861644,
        "intraday_vol": 0.004774351620408057,
        "breakout": -0.019036185902932545,
        "volume_z": -1.0414852840592592,
        "score": -0.15795569705039694,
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
      "source_path": "reports/quant_mvp/daily_pipeline_20260430_083003/intraday_pipeline_context.json",
      "run_id": "20260430_083003",
      "decision": "PASS",
      "final_eval_tag": "corrected_b",
      "window_end": "2026-04-29",
      "is_stable_for_intraday": true,
      "source_policy": "explicit"
    },
    "top_watchlist_symbols": [
      "002384.SZ",
      "002281.SZ",
      "600487.SH",
      "601869.SH",
      "603083.SH",
      "002709.SZ",
      "601318.SH",
      "002407.SZ",
      "300476.SZ",
      "300308.SZ"
    ],
    "final_execution_plan": [
      {
        "symbol": "002384.SZ",
        "action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 175.04,
          "high": 187.24,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 162.14,
        "take_profit_1": 217.41,
        "take_profit_2": 239.53,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "002281.SZ",
        "action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 126.23,
          "high": 134.88,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 116.93,
        "take_profit_1": 156.79,
        "take_profit_2": 172.73,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "600487.SH",
        "action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 64.01,
          "high": 68.45,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 59.29,
        "take_profit_1": 79.51,
        "take_profit_2": 87.59,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "601869.SH",
        "action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 351.99,
          "high": 376.36,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 326.06,
        "take_profit_1": 437.21,
        "take_profit_2": 481.68,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "603083.SH",
        "action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 162.17,
          "high": 173.47,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 150.22,
        "take_profit_1": 201.44,
        "take_profit_2": 221.92,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "002709.SZ",
        "action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 56.43,
          "high": 60.16,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 52.2,
        "take_profit_1": 70.0,
        "take_profit_2": 76.18,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "601318.SH",
        "action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 58.22,
          "high": 59.78,
          "style": "仅在回落到买入区间下沿附近考虑试仓"
        },
        "stop_loss": 56.21,
        "take_profit_1": 63.96,
        "take_profit_2": 66.48,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "002407.SZ",
        "action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 34.16,
          "high": 36.37,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 31.57,
        "take_profit_1": 42.27,
        "take_profit_2": 45.82,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "300476.SZ",
        "action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 318.2,
          "high": 338.44,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 293.81,
        "take_profit_1": 392.63,
        "take_profit_2": 425.28,
        "position_hint": "28%~48%",
        "confidence": "high"
      },
      {
        "symbol": "300308.SZ",
        "action": "avoid_chasing",
        "effective_action": "avoid_chasing",
        "action_text": "分钟级偏弱，避免追高或延后执行",
        "entry_zone": {
          "low": 809.32,
          "high": 856.7,
          "style": "回踩买入优先，避免追高"
        },
        "stop_loss": 748.17,
        "take_profit_1": 983.57,
        "take_profit_2": 1059.99,
        "position_hint": "12%~24%",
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
