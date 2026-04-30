"""检查 walkforward 和回测结果数据。"""
import csv
import json
import os
from pathlib import Path

report_dir = Path("reports/quant_mvp")

# 1. Walkforward results
print("=" * 50)
print("1. Walk-forward 结果")
print("=" * 50)
wf_files = sorted([f for f in os.listdir(report_dir) if "walkforward" in f.lower() and f.endswith(".csv")])
print(f"Walkforward CSV files: {wf_files}")
for wf in wf_files:
    path = report_dir / wf
    with open(path, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    print(f"\n{wf}: {len(rows)} windows")
    positive = sum(1 for r in rows if float(r.get("oos_cum_return", 0)) > 0)
    print(f"  正收益窗口: {positive}/{len(rows)}")
    for i, r in enumerate(rows):
        print(f"  Window {i+1}: oos_cum={r.get('oos_cum_return','N/A')}, oos_sharpe={r.get('oos_sharpe','N/A')}")

# 2. Latest backtest
print("\n" + "=" * 50)
print("2. 最新回测指标")
print("=" * 50)
tushare_runs = sorted(report_dir.glob("tushare_run_20*.json"))
if tushare_runs:
    latest = tushare_runs[-1]
    d = json.loads(latest.read_text(encoding="utf-8"))
    s = d.get("strategy", {})
    print(f"File: {latest.name}")
    print(f"  annual_return: {s.get('annual_return')}")
    print(f"  sharpe: {s.get('sharpe')}")
    print(f"  max_drawdown: {s.get('max_drawdown')}")
    print(f"  turnover: {s.get('turnover')}")
    print(f"  total_return: {s.get('total_return')}")

# 3. Stock advice latest
print("\n" + "=" * 50)
print("3. 最新选股建议")
print("=" * 50)
sa = report_dir / "stock_advice_latest.json"
if sa.exists():
    d = json.loads(sa.read_text(encoding="utf-8"))
    print(f"  risk_state: {d.get('risk_state')}")
    print(f"  recommendation: {d.get('recommendation')}")
    print(f"  allow_new_positions: {d.get('allow_new_positions')}")
    print(f"  target_exposure: {d.get('target_exposure')}")
    sm = d.get("strategy_metrics", {})
    print(f"  strategy annual_return: {sm.get('annual_return')}")
    print(f"  strategy sharpe: {sm.get('sharpe')}")
    print(f"  strategy max_drawdown: {sm.get('max_drawdown')}")
    cap = d.get("capacity_estimate", {})
    print(f"  capacity status: {cap.get('status')}")
    ce = cap.get("capacity_estimate", {})
    if ce:
        print(f"  safe_capacity: {ce.get('safe_capacity')}")

# 4. Daily guard latest
print("\n" + "=" * 50)
print("4. 日度守护状态")
print("=" * 50)
dg = report_dir / "daily_guard_latest.json"
if dg.exists():
    d = json.loads(dg.read_text(encoding="utf-8"))
    print(f"  risk_state: {d.get('risk_state')}")
    print(f"  recommendation: {d.get('recommendation')}")
    print(f"  recent_sharpe: {d.get('recent_sharpe')}")
    print(f"  recent_drawdown: {d.get('recent_drawdown')}")

# 5. Pipeline latest
print("\n" + "=" * 50)
print("5. 流水线状态")
print("=" * 50)
pl = report_dir / "daily_pipeline_latest"
if pl.exists():
    ps = pl / "pipeline_summary.json"
    if ps.exists():
        d = json.loads(ps.read_text(encoding="utf-8"))
        print(f"  decision: {d.get('decision')}")
        print(f"  objective: {d.get('objective')}")
        ie = d.get("initial_eval", {})
        print(f"  initial decision: {ie.get('decision')}")

print("\n" + "=" * 50)
print("验证完成")
print("=" * 50)
