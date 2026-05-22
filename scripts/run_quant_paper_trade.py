"""纸上交易脚本。

读取最新选股建议与风险状态，通过模拟券商执行交易，
生成执行结果与对账报告。

用法:
    python scripts/run_quant_paper_trade.py
    python scripts/run_quant_paper_trade.py --advice-file reports/quant_mvp/stock_advice_latest.json
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.broker import MarketSnapshot, PaperBroker, PaperBrokerConfig
from quant_mvp.account_risk import (
    AccountRiskConfig,
    evaluate_account_risk,
    load_account_risk_state,
    save_account_risk_state,
)
from quant_mvp.execution import PaperTradingEngine
from quant_mvp.reconciliation import (
    format_reconciliation_md,
    reconcile_positions,
    save_reconciliation_report,
)


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="纸上交易执行引擎")
    parser.add_argument(
        "--advice-file",
        default="reports/quant_mvp/stock_advice_latest.json",
        help="选股建议 JSON 文件路径",
    )
    parser.add_argument(
        "--guard-file",
        default="reports/quant_mvp/daily_execution_plan_latest.json",
        help="每日守护 JSON 文件路径",
    )
    parser.add_argument(
        "--state-file",
        default="reports/quant_mvp/paper_trade_state.json",
        help="模拟账户状态文件",
    )
    parser.add_argument(
        "--report-dir",
        default="reports/quant_mvp",
        help="报告输出目录",
    )
    parser.add_argument(
        "--initial-cash",
        type=float,
        default=1_000_000.0,
        help="初始资金",
    )
    parser.add_argument(
        "--lot-size",
        type=int,
        default=100,
        help="最小交易单位",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=2,
        help="订单提交最大重试次数",
    )
    parser.add_argument(
        "--account-risk-state-file",
        default="reports/quant_mvp/account_risk_state.json",
        help="账户级硬风控状态文件",
    )
    parser.add_argument(
        "--daily-loss-limit-pct",
        type=float,
        default=-0.03,
        help="单日亏损触发停机阈值（如 -0.03 表示 -3%）",
    )
    parser.add_argument(
        "--max-drawdown-limit-pct",
        type=float,
        default=-0.15,
        help="账户最大回撤触发停机阈值",
    )
    parser.add_argument(
        "--max-consecutive-loss-days",
        type=int,
        default=3,
        help="连续亏损停机阈值（天）",
    )
    parser.add_argument(
        "--trade-date",
        default="",
        help="指定交易日（YYYY-MM-DD）；默认从建议文件 asof 或当天日期推断",
    )
    parser.add_argument(
        "--data-dir",
        default="data/quant_mvp/tushare_daily",
        help="本地日线 CSV 目录；用于回填'已持仓但不在建议池'的标的兜底价格",
    )
    return parser.parse_args()


def _load_json(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _resolve_trade_date(trade_date_arg: str, advice_payload: dict) -> date:
    raw = trade_date_arg.strip()
    if not raw:
        asof_raw = advice_payload.get("asof")
        if isinstance(asof_raw, str) and asof_raw.strip():
            raw = asof_raw.strip()
    if raw:
        try:
            return datetime.fromisoformat(raw).date()
        except ValueError:
            return date.fromisoformat(raw[:10])
    return date.today()


def _load_risk_state(guard_path: Path) -> str:
    """从每日守护文件中读取风险状态。"""
    data = _load_json(guard_path)
    return str(data.get("risk_state", "NORMAL"))


def _load_target_holdings(advice_path: Path, total_cash: float) -> dict[str, int]:
    """从选股建议中提取目标持仓。

    根据 execution_guidance 中的 action 和价格，
    结合总资金和等权分配，计算目标股数。
    """
    data = _load_json(advice_path)
    guidance = data.get("execution_guidance", [])
    risk_state = str(data.get("risk_state", "NORMAL"))
    allow_new = bool(data.get("allow_new_positions", True))

    if risk_state == "STOP" or not allow_new:
        # STOP 状态不生成新的买入目标
        return {}

    # 提取可执行的标的
    actionable = []
    for g in guidance:
        action = str(g.get("action", ""))
        if action in ("staged_buy", "pilot_buy", "light_buy"):
            actionable.append(g)

    if not actionable:
        return {}

    # 等权分配
    per_stock = total_cash / max(len(actionable), 1)
    lot_size = 100

    holdings: dict[str, int] = {}
    for g in actionable:
        symbol = str(g.get("symbol", ""))
        price = float(g.get("entry_low", 0) or g.get("last_close", 0))
        if not symbol or price <= 0:
            continue
        shares = int(per_stock / price)
        shares = (shares // lot_size) * lot_size
        if shares > 0:
            holdings[symbol] = shares

    return holdings


def _load_market_snapshots(advice_path: Path) -> dict[str, MarketSnapshot]:
    """从选股建议中提取市场快照。"""
    data = _load_json(advice_path)
    snapshots: dict[str, MarketSnapshot] = {}

    for key in ("execution_guidance", "portfolio_holdings", "watchlist_top"):
        rows = data.get(key, [])
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            symbol = str(row.get("symbol", "")).strip()
            if not symbol:
                continue
            price = float(row.get("last_close", 0) or row.get("latest_price", 0) or 0)
            if price <= 0:
                continue
            snapshots[symbol] = MarketSnapshot(
                symbol=symbol,
                current_price=price,
            )

    return snapshots


def _resolve_csv_last_close(symbol: str, data_dir: Path) -> float:
    """从本地日线 CSV 读取标的最后一根收盘价。

    用于 T5：当某标的"已持仓但不在新建议池"时，纸上交易卖单不能依赖 advice/watchlist
    的快照（会拿到 0 价 → broker "无有效价格"拒单）。本函数提供一条独立兜底通道，
    优先读取与回测/守护脚本相同的日线缓存（默认 data/quant_mvp/tushare_daily）。
    """

    if not symbol or not data_dir:
        return 0.0
    path = Path(data_dir) / f"{symbol}.csv"
    if not path.exists():
        return 0.0
    last_close = 0.0
    try:
        with path.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    val = float(row.get("close") or 0.0)
                except (TypeError, ValueError):
                    continue
                if val > 0:
                    last_close = val
    except OSError:
        return 0.0
    return last_close


def _augment_snapshots_for_held_positions(
    snapshots: dict[str, MarketSnapshot],
    held_symbols: list[str],
    *,
    prev_position_prices: dict[str, float] | None,
    data_dir: Path | None,
) -> tuple[dict[str, MarketSnapshot], list[str]]:
    """T5：为"已持仓但不在新建议池"的标的回填兜底价格。

    回填链：
        1. 已有 advice/watchlist 快照 → 跳过。
        2. 上次账户状态中保存的 position_prices（持仓价）→ 用作兜底。
        3. 本地日线 CSV 的最后收盘价 → 用作兜底。
        4. 全部失败 → 记入 unresolved，让 broker 走原拒单分支，但责任清晰。

    返回 (合并后的快照, 仍未解析的标的列表)。
    """

    augmented = dict(snapshots)
    unresolved: list[str] = []
    if prev_position_prices is None:
        prev_position_prices = {}
    for symbol in held_symbols:
        if symbol in augmented:
            continue
        price = float(prev_position_prices.get(symbol) or 0.0)
        if price <= 0 and data_dir is not None:
            price = _resolve_csv_last_close(symbol, data_dir)
        if price > 0:
            augmented[symbol] = MarketSnapshot(symbol=symbol, current_price=price)
        else:
            unresolved.append(symbol)
    return augmented, unresolved


def _load_account_state(state_path: Path) -> dict:
    """加载上一次的账户状态。"""
    return _load_json(state_path)


def _save_account_state(
    state_path: Path,
    cash: float,
    positions: dict[str, int],
    trade_date: str,
    position_prices: dict[str, float] | None = None,
) -> None:
    """保存账户状态。

    T5：新增 position_prices 字段（symbol → 最近一次见到的成交/快照价格），
    为下次运行的 SELL 路径提供独立于 advice/watchlist 的兜底价格来源。
    旧字段保持兼容，未传 position_prices 时不会写出该键。
    """
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state: dict[str, object] = {
        "cash": round(cash, 2),
        "positions": positions,
        "updated_at": trade_date,
    }
    if position_prices:
        state["position_prices"] = {
            sym: round(float(price), 4)
            for sym, price in position_prices.items()
            if price and float(price) > 0
        }
    state_path.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> None:
    args = _parse_args()
    advice_path = Path(args.advice_file)
    guard_path = Path(args.guard_file)
    state_path = Path(args.state_file)
    report_dir = Path(args.report_dir)
    account_risk_state_path = Path(args.account_risk_state_file)

    print("=" * 60)
    print("纸上交易执行引擎")
    print("=" * 60)

    advice_payload = _load_json(advice_path)
    trade_date = _resolve_trade_date(str(args.trade_date), advice_payload)

    # 1. 加载风险状态
    risk_state = _load_risk_state(guard_path)
    print(f"风险状态: {risk_state}")
    print(f"交易日期: {trade_date.isoformat()}")

    # 1b. 加载账户级硬风控状态
    risk_cfg = AccountRiskConfig(
        daily_loss_limit_pct=float(args.daily_loss_limit_pct),
        max_drawdown_limit_pct=float(args.max_drawdown_limit_pct),
        max_consecutive_loss_days=int(args.max_consecutive_loss_days),
        auto_resume=False,
    )
    account_risk_state = load_account_risk_state(account_risk_state_path)

    # 2. 加载/初始化账户
    prev_state = _load_account_state(state_path)
    initial_cash = prev_state.get("cash", args.initial_cash)
    prev_positions = prev_state.get("positions", {})
    prev_position_prices_raw = prev_state.get("position_prices", {}) or {}
    prev_position_prices: dict[str, float] = {}
    if isinstance(prev_position_prices_raw, dict):
        for sym, val in prev_position_prices_raw.items():
            try:
                px = float(val)
            except (TypeError, ValueError):
                continue
            if px > 0:
                prev_position_prices[str(sym)] = px

    broker_config = PaperBrokerConfig(
        initial_cash=initial_cash,
        lot_size=args.lot_size,
        risk_state=risk_state,
    )
    broker = PaperBroker(broker_config)
    broker.set_date(trade_date)

    # 恢复上次持仓
    for symbol, shares in prev_positions.items():
        broker._positions[symbol] = int(shares)

    # 3. 加载市场数据
    advice_market = _load_market_snapshots(advice_path)
    held_symbols = [s for s, qty in broker.get_positions().items() if int(qty) > 0]
    market, unresolved_held = _augment_snapshots_for_held_positions(
        advice_market,
        held_symbols,
        prev_position_prices=prev_position_prices,
        data_dir=Path(args.data_dir) if args.data_dir else None,
    )
    broker.update_market(list(market.values()))
    print(
        f"市场快照: {len(market)} 只标的 "
        f"(建议={len(advice_market)}, 持仓回填={len(market) - len(advice_market)}, "
        f"未解析={len(unresolved_held)})"
    )
    if unresolved_held:
        print(
            "[WARN] 以下持仓无法在建议/上次持仓价/本地 CSV 中获取兜底价格，"
            f"卖单可能被拒：{', '.join(unresolved_held)}"
        )

    # 4. 加载目标持仓
    target = _load_target_holdings(advice_path, broker.portfolio_value())
    print(f"目标持仓: {len(target)} 只标的")

    def _current_position_prices() -> dict[str, float]:
        """收集当前持仓的最近一次可信价格，供下次运行的 SELL 兜底使用。"""

        snapshot_prices: dict[str, float] = {}
        for sym, qty in broker.get_positions().items():
            if int(qty) <= 0:
                continue
            snap = market.get(sym)
            if snap and snap.current_price > 0:
                snapshot_prices[sym] = float(snap.current_price)
            elif prev_position_prices.get(sym):
                snapshot_prices[sym] = float(prev_position_prices[sym])
        return snapshot_prices

    if account_risk_state.halted:
        print(f"[ACCOUNT HALT] 账户硬风控停机中: {account_risk_state.halt_reason}")
        _save_account_state(
            state_path,
            broker.get_cash(),
            broker.get_positions(),
            trade_date.isoformat(),
            position_prices=_current_position_prices(),
        )
        save_account_risk_state(account_risk_state_path, account_risk_state, risk_cfg)
        print("完成")
        return

    if risk_state == "STOP":
        print("[STOP] 风控阻断，不执行新增委托")
        # 仅保存状态
        _save_account_state(
            state_path,
            broker.get_cash(),
            broker.get_positions(),
            trade_date.isoformat(),
            position_prices=_current_position_prices(),
        )
        account_risk_state = evaluate_account_risk(
            cfg=risk_cfg,
            state=account_risk_state,
            trade_date=trade_date.isoformat(),
            equity_before=broker.portfolio_value(),
            equity_after=broker.portfolio_value(),
        )
        save_account_risk_state(account_risk_state_path, account_risk_state, risk_cfg)
        print("完成")
        return

    # 5. 执行
    equity_before = broker.portfolio_value()
    engine = PaperTradingEngine(
        broker=broker,
        lot_size=args.lot_size,
        max_retries=args.max_retries,
    )
    result = engine.execute_rebalance(target, market, trade_date=trade_date)

    print(f"\n执行结果:")
    print(f"  提交: {result.submitted}")
    print(f"  成交: {result.filled}")
    print(f"  部分: {result.partial}")
    print(f"  拒绝: {result.rejected}")
    print(f"  费用: {result.total_fee:.2f}")
    print(f"  现金: {result.cash_after:.2f}")
    print(f"  总市值: {result.portfolio_value_after:.2f}")

    if result.errors:
        print(f"\n异常:")
        for err in result.errors:
            print(f"  - {err}")

    # 6. 保存执行结果
    exec_path = engine.save_result(result, report_dir)
    print(f"\n执行报告: {exec_path}")

    # 7. 对账
    actual = broker.get_positions()
    recon = reconcile_positions(
        target_holdings=target,
        actual_holdings=actual,
        orders=broker.get_all_orders(),
        trade_date=trade_date,
    )
    recon_path = save_reconciliation_report(recon, report_dir)
    print(f"对账报告: {recon_path}")
    print(f"对账状态: {'清洁' if recon.is_clean else '存在差异'}")

    if not recon.is_clean:
        md = format_reconciliation_md(recon)
        md_path = report_dir / "reconciliation_latest.md"
        md_path.write_text(md, encoding="utf-8")

    # 8. 保存账户状态（含 position_prices 兜底缓存）
    _save_account_state(
        state_path,
        broker.get_cash(),
        broker.get_positions(),
        trade_date.isoformat(),
        position_prices=_current_position_prices(),
    )
    account_risk_state = evaluate_account_risk(
        cfg=risk_cfg,
        state=account_risk_state,
        trade_date=trade_date.isoformat(),
        equity_before=equity_before,
        equity_after=result.portfolio_value_after,
    )
    save_account_risk_state(account_risk_state_path, account_risk_state, risk_cfg)
    print(
        f"账户硬风控: halted={account_risk_state.halted}, "
        f"daily_return={account_risk_state.last_daily_return:.2%}, "
        f"drawdown={account_risk_state.last_drawdown:.2%}, "
        f"loss_streak={account_risk_state.consecutive_loss_days}"
    )
    if account_risk_state.halted:
        print(f"[ACCOUNT HALT] {account_risk_state.halt_reason}")
    print("\n完成")


if __name__ == "__main__":
    main()
