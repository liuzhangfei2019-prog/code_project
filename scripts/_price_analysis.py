"""一次性脚本：计算候选股的关键价位与执行计划。"""

import json
import os
import sys
import time

import numpy as np
import tushare as ts

token = os.environ.get("TUSHARE_TOKEN", "")
pro = ts.pro_api(token)

# 来自六因子模型的 Top 10 候选股
candidates = [
    ("688525.SH", "半导体", 1.330),
    ("000988.SZ", "专用机械", 1.116),
    ("300502.SZ", "通信设备", 1.071),
    ("002384.SZ", "元器件", 0.816),
    ("002594.SZ", "汽车整车", 0.805),
    ("300014.SZ", "电气设备", 0.649),
    ("002463.SZ", "元器件", 0.589),
    ("600938.SH", "石油开采", 0.541),
    ("300750.SZ", "电气设备", 0.503),
    ("300308.SZ", "通信设备", 0.551),
]

results = []
for sym, ind, score in candidates:
    try:
        df = pro.daily(
            ts_code=sym,
            start_date="20251001",
            end_date="20260323",
            fields="ts_code,trade_date,open,high,low,close,vol,amount",
        )
        time.sleep(0.15)
        if df is None or df.empty:
            print(f"{sym}: no data", file=sys.stderr)
            continue
        df = df.sort_values("trade_date").reset_index(drop=True)
        closes = df["close"].values
        highs = df["high"].values
        lows = df["low"].values
        vols = df["vol"].values

        n = len(closes)
        cur = float(closes[-1])

        # 均线
        d5 = min(5, n)
        d10 = min(10, n)
        d20 = min(20, n)
        d60 = min(60, n)
        ma5 = float(np.mean(closes[-d5:]))
        ma10 = float(np.mean(closes[-d10:]))
        ma20 = float(np.mean(closes[-d20:]))
        ma60 = float(np.mean(closes[-d60:]))

        # 区间统计
        high_5 = float(np.max(highs[-d5:]))
        low_5 = float(np.min(lows[-d5:]))
        high_20 = float(np.max(highs[-d20:]))
        low_20 = float(np.min(lows[-d20:]))
        high_60 = float(np.max(highs[-d60:]))
        low_60 = float(np.min(lows[-d60:]))

        # ATR-14
        d14 = min(14, n - 1)
        trs = []
        for i in range(-d14, 0):
            tr = max(
                highs[i] - lows[i],
                abs(highs[i] - closes[i - 1]),
                abs(lows[i] - closes[i - 1]),
            )
            trs.append(tr)
        atr = float(np.mean(trs)) if trs else 0.0

        # 年化波动率
        if d20 > 1:
            rets = np.diff(np.log(closes[-d20:]))
            vol_annual = float(np.std(rets) * np.sqrt(252) * 100)
        else:
            vol_annual = 0.0

        # 关键价位
        support_1 = round(low_5, 2)
        support_2 = round(low_20, 2)
        resistance_1 = round(high_5, 2)
        resistance_2 = round(high_20, 2)
        stop_loss = round(cur - 2 * atr, 2)
        target_1 = round(cur + 1.5 * atr, 2)
        target_2 = round(cur + 3 * atr, 2)

        # 位置
        from_high_20 = round((cur / high_20 - 1) * 100, 1)
        from_low_20 = round((cur / low_20 - 1) * 100, 1)

        # 趋势判断
        if ma5 > ma20 > ma60:
            trend = "UP"
        elif ma5 < ma20 < ma60:
            trend = "DOWN"
        else:
            trend = "MIXED"

        # 量比
        vol_5 = float(np.mean(vols[-d5:])) if d5 > 0 else 0.0
        vol_20 = float(np.mean(vols[-d20:])) if d20 > 0 else 1.0
        vol_ratio = round(vol_5 / vol_20, 2) if vol_20 > 0 else 0.0

        results.append(
            {
                "sym": sym,
                "ind": ind,
                "score": score,
                "cur": cur,
                "ma5": round(ma5, 2),
                "ma10": round(ma10, 2),
                "ma20": round(ma20, 2),
                "ma60": round(ma60, 2),
                "sup1": support_1,
                "sup2": support_2,
                "res1": resistance_1,
                "res2": resistance_2,
                "stop": stop_loss,
                "tgt1": target_1,
                "tgt2": target_2,
                "atr": round(atr, 2),
                "vol_ann": round(vol_annual, 1),
                "from_high": from_high_20,
                "from_low": from_low_20,
                "trend": trend,
                "vol_ratio": vol_ratio,
                "high_20": high_20,
                "low_20": low_20,
                "high_60": high_60,
                "low_60": low_60,
            }
        )
    except Exception as e:
        print(f"{sym} error: {e}", file=sys.stderr)

# ── 输出 ──
print("=" * 130)
print("                            === 六因子量化选股 · 关键价位分析 ===")
print("=" * 130)

print(f"\n{'代码':<12} {'行业':<8} {'评分':>6} {'现价':>8} {'MA5':>8} {'MA10':>8} {'MA20':>8} {'MA60':>8} {'趋势':<6} {'量比':>5} {'波动率':>6}")
print("-" * 130)
for r in results:
    print(
        f"{r['sym']:<12} {r['ind']:<8} {r['score']:>6.3f} {r['cur']:>8.2f} "
        f"{r['ma5']:>8.2f} {r['ma10']:>8.2f} {r['ma20']:>8.2f} {r['ma60']:>8.2f} "
        f"{r['trend']:<6} {r['vol_ratio']:>5.2f} {r['vol_ann']:>5.1f}%"
    )

print(f"\n{'代码':<12} {'近支撑':>8} {'强支撑':>8} {'止损价':>8}  | {'近阻力':>8} {'强阻力':>8} {'目标1':>8} {'目标2':>8}  | {'距高点':>6} {'距低点':>6} {'ATR':>6}")
print("-" * 130)
for r in results:
    print(
        f"{r['sym']:<12} {r['sup1']:>8.2f} {r['sup2']:>8.2f} {r['stop']:>8.2f}  | "
        f"{r['res1']:>8.2f} {r['res2']:>8.2f} {r['tgt1']:>8.2f} {r['tgt2']:>8.2f}  | "
        f"{r['from_high']:>5.1f}% {r['from_low']:>5.1f}% {r['atr']:>6.2f}"
    )

print("\n" + "=" * 130)
print("                            === 执行计划 · 风险收益比 ===")
print("=" * 130)

for r in results:
    risk = r["cur"] - r["stop"]
    reward1 = r["tgt1"] - r["cur"]
    reward2 = r["tgt2"] - r["cur"]
    rr1 = reward1 / risk if risk > 0 else 0
    rr2 = reward2 / risk if risk > 0 else 0
    stop_pct = risk / r["cur"] * 100
    tgt1_pct = reward1 / r["cur"] * 100
    tgt2_pct = reward2 / r["cur"] * 100

    buy_lo = r["sup1"]
    buy_hi = r["cur"]

    print(f"\n{'─' * 100}")
    print(f"  {r['sym']} ({r['ind']})  |  模型评分: {r['score']:.3f}  |  趋势: {r['trend']}  |  量比: {r['vol_ratio']:.2f}  |  波动率: {r['vol_ann']:.1f}%")
    print(f"  现价: {r['cur']:.2f}  |  20日区间: {r['low_20']:.2f} ~ {r['high_20']:.2f}  |  60日区间: {r['low_60']:.2f} ~ {r['high_60']:.2f}")
    print(f"  均线: MA5={r['ma5']:.2f}  MA10={r['ma10']:.2f}  MA20={r['ma20']:.2f}  MA60={r['ma60']:.2f}")
    print(f"  ├─ 理想买入区间: {buy_lo:.2f} ~ {buy_hi:.2f}")
    print(f"  ├─ 止损价:       {r['stop']:.2f}  (亏 {risk:.2f} = {stop_pct:.1f}%)")
    print(f"  ├─ 目标价 1:     {r['tgt1']:.2f}  (赚 {reward1:.2f} = {tgt1_pct:.1f}%,  盈亏比 {rr1:.1f}:1)")
    print(f"  └─ 目标价 2:     {r['tgt2']:.2f}  (赚 {reward2:.2f} = {tgt2_pct:.1f}%,  盈亏比 {rr2:.1f}:1)")

    # 建议
    tags = []
    if r["trend"] == "UP":
        tags.append("趋势向上")
    elif r["trend"] == "DOWN":
        tags.append("趋势向下")
    if r["vol_ratio"] > 1.3:
        tags.append("放量")
    elif r["vol_ratio"] < 0.7:
        tags.append("缩量")
    if r["from_high"] > -3:
        tags.append("近高点")
    elif r["from_high"] < -10:
        tags.append("远离高点")
    if r["score"] > 0.8:
        tags.append("高评分")

    action = "观察等待"
    if r["trend"] == "UP" and r["score"] > 0.5 and r["from_high"] > -8:
        action = "信号恢复后优先建仓"
    elif r["trend"] == "MIXED" and r["score"] > 0.8:
        action = "回踩支撑时分批建仓"
    elif r["trend"] == "DOWN":
        action = "暂不操作，等企稳"
    elif r["score"] > 0.5:
        action = "回踩MA20附近可轻仓试探"

    print(f"  >> 操作建议: {action}  |  标签: {', '.join(tags) if tags else '无'}")

# 资金分配建议
print(f"\n{'=' * 130}")
print("                            === 100万资金分配建议 ===")
print("=" * 130)
total_cash = 1_000_000
# 当前 STOP 状态，最多 50% 仓位
max_alloc = 0.50
usable = total_cash * max_alloc
# 最多同时持 6 只
max_positions = 6
per_stock = usable / max_positions

# 按评分排序取前6
top6 = sorted(results, key=lambda x: -x["score"])[:max_positions]
print(f"\n  注意: 当前风控状态为 STOP，建议暂不建仓。以下为信号恢复后的参考方案。")
print(f"  可用资金: {usable:,.0f} 元 (总资金 {total_cash:,.0f} × 最大仓位 {max_alloc:.0%})")
print(f"  单只上限: {per_stock:,.0f} 元\n")

print(f"  {'序号':>4} {'代码':<12} {'行业':<8} {'评分':>6} {'现价':>8} {'买入股数':>8} {'金额':>12} {'止损价':>8} {'最大亏损':>10}")
print(f"  {'-' * 100}")
total_invested = 0
total_risk = 0
for i, r in enumerate(top6, 1):
    shares = int(per_stock / r["cur"] / 100) * 100  # 整百股
    if shares < 100:
        shares = 100
    amount = shares * r["cur"]
    loss = shares * (r["cur"] - r["stop"])
    total_invested += amount
    total_risk += loss
    print(
        f"  {i:>4} {r['sym']:<12} {r['ind']:<8} {r['score']:>6.3f} {r['cur']:>8.2f} "
        f"{shares:>8} {amount:>12,.2f} {r['stop']:>8.2f} {loss:>10,.2f}"
    )

print(f"  {'-' * 100}")
print(f"  {'合计':<26} {'':>6} {'':>8} {'':>8} {total_invested:>12,.2f} {'':>8} {total_risk:>10,.2f}")
print(f"  总投入占比: {total_invested / total_cash:.1%}  |  最大风险占比: {total_risk / total_cash:.1%}")
print()
