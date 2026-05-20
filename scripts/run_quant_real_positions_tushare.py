"""\u6839\u636e\u771f\u5b9e\u6301\u4ed3\u6587\u4ef6\u751f\u6210\u6bcf\u65e5\u6301\u4ed3\u8ddf\u8e2a\u5efa\u8bae\u3002"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.archive import build_run_id, save_formatted_run
from quant_mvp.data import load_daily_bars
from quant_mvp.models import Bar
from quant_mvp.tushare_data import (
    fetch_realtime_price_map,
    fetch_tushare_daily_to_csv,
    get_tushare_token_from_env,
)
from quant_mvp.webui_data import load_positions as load_state_positions
from quant_mvp.webui_data import save_positions as save_state_positions


def _refresh_copilot_report(trigger: str) -> None:
    script = ROOT / "scripts" / "run_copilot_analysis.sh"
    if os.environ.get("COPILOT_ANALYSIS_SKIP_AUTO_REFRESH") == "1":
        return
    try:
        subprocess.run(["bash", str(script), "--trigger", trigger], check=True, cwd=ROOT)
    except Exception as exc:
        print(f"[WARN] copilot_analysis refresh failed ({trigger}): {exc}")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="\u6839\u636e\u771f\u5b9e\u6301\u4ed3\u751f\u6210\u6bcf\u65e5\u8ddf\u8e2a\u5efa\u8bae")
    parser.add_argument("--token", default="")
    parser.add_argument("--positions-file", default="reports/quant_mvp/real_positions.json")
    parser.add_argument("--stock-advice-file", default="reports/quant_mvp/stock_advice_latest.json")
    parser.add_argument("--intraday-file", default="reports/quant_mvp/intraday_advice_latest.json")
    parser.add_argument("--report-dir", default="reports/quant_mvp")
    parser.add_argument("--data-dir", default="data/quant_mvp/tushare_daily")
    parser.add_argument("--price-adjustment", default="qfq", choices=["qfq", "hfq", "none"])
    parser.add_argument("--history-days", type=int, default=120)
    parser.add_argument("--skip-existing", action="store_true")
    parser.add_argument("--download-retries", type=int, default=3)
    parser.add_argument("--retry-sleep", type=float, default=0.8)
    parser.add_argument("--disable-realtime-quote", action="store_true")
    parser.add_argument("--realtime-source", default="sina", choices=["sina", "dc"])
    parser.add_argument("--init-template", action="store_true", help="\u4ec5\u521d\u59cb\u5316\u771f\u5b9e\u6301\u4ed3\u6a21\u677f")
    return parser.parse_args()


def _load_json(path: Path) -> dict[str, object]:
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload if isinstance(payload, dict) else {}


def _default_positions_template() -> list[dict[str, object]]:
    return [
        {
            "symbol": "300750.SZ",
            "shares": 100,
            "cost_price": 380.0,
            "opened_at": "2026-03-01",
            "note": "\u793a\u4f8b\uff0c\u8bf7\u66ff\u6362\u4e3a\u4f60\u7684\u771f\u5b9e\u6301\u4ed3",
        }
    ]


def _init_positions_template(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    current = load_state_positions(path).get("positions", [])
    if not current:
        save_state_positions(path, _default_positions_template())
    return path


def _load_positions(path: Path) -> list[dict[str, object]]:
    payload = load_state_positions(path)
    rows = payload.get("positions", [])
    return [row for row in rows if isinstance(row, dict) and row.get("symbol")]


def _positive_float_or_none(value: object) -> float | None:
    if value in ("", None):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def _manual_risk_points(row: dict[str, object]) -> dict[str, float]:
    points: dict[str, float] = {}
    for key in ("stop_loss", "take_profit_1", "take_profit_2"):
        value = _positive_float_or_none(row.get(key))
        if value is not None:
            points[key] = value
    return points


def _intraday_map(payload: dict[str, object]) -> dict[str, dict[str, object]]:
    rows = payload.get("all_signals", [])
    out: dict[str, dict[str, object]] = {}
    if not isinstance(rows, list):
        return out
    for row in rows:
        if isinstance(row, dict):
            symbol = str(row.get("symbol", "")).strip()
            if symbol:
                out[symbol] = row
    return out


def _guidance_map(payload: dict[str, object], key: str) -> dict[str, dict[str, object]]:
    rows = payload.get(key, [])
    out: dict[str, dict[str, object]] = {}
    if not isinstance(rows, list):
        return out
    for row in rows:
        if isinstance(row, dict):
            symbol = str(row.get("symbol", "")).strip()
            if symbol:
                out[symbol] = row
    return out


def _latest_price_map(payload: dict[str, object]) -> dict[str, float]:
    out: dict[str, float] = {}
    for key in ("portfolio_holdings", "watchlist_top", "execution_guidance", "holding_management_plan"):
        rows = payload.get(key, [])
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            symbol = str(row.get("symbol", "")).strip()
            price = row.get("last_close")
            if symbol and isinstance(price, (int, float)):
                out[symbol] = float(price)
    return out


def _pick_last_close(bars: list[Bar]) -> float:
    if not bars:
        return 0.0
    return float(bars[-1].close)


def _build_position_action(
    *,
    symbol: str,
    shares: int,
    cost_price: float,
    current_price: float,
    risk_state: str,
    holding_row: dict[str, object] | None,
    final_row: dict[str, object] | None,
    intraday_row: dict[str, object] | None,
) -> dict[str, object]:
    market_value = shares * current_price
    pnl = shares * (current_price - cost_price)
    pnl_pct = 0.0 if cost_price <= 0 else current_price / cost_price - 1.0

    stop_loss = float(
        (holding_row or {}).get("stop_loss")
        or (final_row or {}).get("stop_loss")
        or max(0.0, cost_price * 0.92)
    )
    take_profit_1 = float(
        (holding_row or {}).get("take_profit_1")
        or (final_row or {}).get("take_profit_1")
        or cost_price * 1.08
    )
    take_profit_2 = float(
        (holding_row or {}).get("take_profit_2")
        or (final_row or {}).get("take_profit_2")
        or cost_price * 1.15
    )
    intraday_signal = str((intraday_row or {}).get("signal", "unknown"))
    intraday_score = float((intraday_row or {}).get("score", 0.0) or 0.0)

    distance_to_stop_pct = 0.0 if current_price <= 0 else stop_loss / current_price - 1.0
    distance_to_tp1_pct = 0.0 if current_price <= 0 else take_profit_1 / current_price - 1.0
    distance_to_tp2_pct = 0.0 if current_price <= 0 else take_profit_2 / current_price - 1.0

    if current_price <= stop_loss:
        risk_alert = "\u5df2\u89e6\u53d1\u6b62\u635f"
    elif distance_to_stop_pct >= -0.01:
        risk_alert = "\u63a5\u8fd1\u6b62\u635f"
    elif current_price >= take_profit_2:
        risk_alert = "\u5df2\u89e6\u53d1\u7b2c\u4e8c\u6b62\u76c8"
    elif current_price >= take_profit_1:
        risk_alert = "\u5df2\u89e6\u53d1\u7b2c\u4e00\u6b62\u76c8"
    elif distance_to_tp1_pct <= 0.02:
        risk_alert = "\u63a5\u8fd1\u7b2c\u4e00\u6b62\u76c8"
    else:
        risk_alert = "\u6b63\u5e38\u8ddf\u8e2a"

    if current_price <= stop_loss:
        action = "stop_loss_exit"
        action_text = f"\u73b0\u4ef7\u8dcc\u7834\u6b62\u635f {stop_loss:.2f}\uff0c\u4f18\u5148\u9000\u51fa\u3002"
    elif current_price >= take_profit_2:
        action = "take_profit_reduce_more"
        action_text = f"\u73b0\u4ef7\u89e6\u53ca\u7b2c\u4e8c\u6b62\u76c8 {take_profit_2:.2f}\uff0c\u7ee7\u7eed\u51cf\u4ed3\u5e76\u4e0a\u79fb\u6b62\u635f\u3002"
    elif current_price >= take_profit_1:
        action = "take_profit_partial"
        action_text = f"\u73b0\u4ef7\u89e6\u53ca\u7b2c\u4e00\u6b62\u76c8 {take_profit_1:.2f}\uff0c\u53ef\u4ee5\u5148\u5151\u73b0\u90e8\u5206\u5229\u6da6\u3002"
    elif risk_state == "STOP":
        action = "reduce_on_strength"
        action_text = "\u603b\u98ce\u63a7\u4e3a STOP\uff0c\u6301\u4ed3\u4ee5\u53cd\u5f39\u51cf\u4ed3\u548c\u9632\u5b88\u4e3a\u4e3b\u3002"
    elif intraday_signal == "avoid":
        action = "tighten_stop"
        action_text = "\u5206\u949f\u7ea7\u504f\u5f31\uff0c\u5efa\u8bae\u6536\u7d27\u6b62\u635f\u5e76\u964d\u4f4e\u4ed3\u4f4d\u3002"
    else:
        action = "hold_manage"
        action_text = "\u6682\u65f6\u7ee7\u7eed\u6301\u6709\uff0c\u6309\u79fb\u52a8\u6b62\u76c8\u89c4\u5219\u7ba1\u7406\u3002"

    return {
        "symbol": symbol,
        "shares": shares,
        "cost_price": round(cost_price, 2),
        "current_price": round(current_price, 2),
        "market_value": round(market_value, 2),
        "pnl": round(pnl, 2),
        "pnl_pct": round(pnl_pct, 4),
        "stop_loss": round(stop_loss, 2),
        "take_profit_1": round(take_profit_1, 2),
        "take_profit_2": round(take_profit_2, 2),
        "distance_to_stop_pct": round(distance_to_stop_pct, 4),
        "distance_to_take_profit_1_pct": round(distance_to_tp1_pct, 4),
        "distance_to_take_profit_2_pct": round(distance_to_tp2_pct, 4),
        "risk_alert": risk_alert,
        "intraday_confirmation": {
            "signal": intraday_signal,
            "score": intraday_score,
        },
        "action": action,
        "action_text": action_text,
    }


def main() -> None:
    args = _parse_args()
    positions_file = Path(args.positions_file)
    if args.init_template:
        _init_positions_template(positions_file)
        print(f"Template State : {positions_file.parent / 'quant_state.sqlite'}")
        return

    positions = _load_positions(positions_file)
    if not positions:
        raise ValueError(f"no positions found in {positions_file}")

    symbols = sorted({str(row["symbol"]).strip() for row in positions})
    token = args.token.strip() or get_tushare_token_from_env()
    if not token:
        raise ValueError("missing token. pass --token or set env TUSHARE_TOKEN")

    end_dt = date.today()
    start_dt = end_dt - timedelta(days=max(30, int(args.history_days)))
    fetch_tushare_daily_to_csv(
        token=token,
        symbols=symbols,
        start_date=start_dt.isoformat(),
        end_date=end_dt.isoformat(),
        data_dir=args.data_dir,
        skip_existing=args.skip_existing,
        price_adjustment=args.price_adjustment,
        retries=args.download_retries,
        retry_sleep_seconds=args.retry_sleep,
    )
    bars_all = load_daily_bars(args.data_dir)
    bars_by_symbol = {symbol: bars_all.get(symbol, []) for symbol in symbols}

    stock_advice = _load_json(Path(args.stock_advice_file))
    intraday_payload = _load_json(Path(args.intraday_file))
    latest_price = _latest_price_map(stock_advice)
    realtime_price: dict[str, float] = {}
    if not args.disable_realtime_quote:
        realtime_price = fetch_realtime_price_map(
            token=token,
            symbols=symbols,
            src=args.realtime_source,
            retries=max(1, min(int(args.download_retries), 2)),
            retry_sleep_seconds=min(float(args.retry_sleep), 0.6),
        )
    holding_map = _guidance_map(stock_advice, "holding_management_plan")
    final_map = _guidance_map(stock_advice, "final_execution_plan")
    intraday_map = _intraday_map(intraday_payload)
    risk_state = str(stock_advice.get("risk_state", "UNKNOWN"))
    recommendation = str(stock_advice.get("recommendation", "\u4ec5\u4f9b\u7814\u7a76\u53c2\u8003"))

    tracked_positions: list[dict[str, object]] = []
    for row in positions:
        symbol = str(row["symbol"]).strip()
        shares = int(row.get("shares", 0) or 0)
        cost_price = float(row.get("cost_price", 0.0) or 0.0)
        current_price = (
            realtime_price.get(symbol)
            or latest_price.get(symbol)
            or _pick_last_close(bars_by_symbol.get(symbol, []))
        )
        manual_points = _manual_risk_points(row)
        advice_holding_row = holding_map.get(symbol) or {}
        effective_holding_row = {**advice_holding_row, **manual_points}
        tracked = _build_position_action(
            symbol=symbol,
            shares=shares,
            cost_price=cost_price,
            current_price=float(current_price),
            risk_state=risk_state,
            holding_row=effective_holding_row,
            final_row=final_map.get(symbol),
            intraday_row=intraday_map.get(symbol),
        )
        tracked["opened_at"] = row.get("opened_at", "")
        tracked["note"] = row.get("note", "")
        tracked["price_source"] = (
            "realtime_quote"
            if symbol in realtime_price
            else ("stock_advice_latest" if symbol in latest_price else "daily_bar_close")
        )
        tracked["risk_point_source"] = "manual_position" if manual_points else "stock_advice_or_default"
        tracked_positions.append(tracked)

    tracked_positions.sort(key=lambda row: float(row.get("market_value", 0.0)), reverse=True)
    total_market_value = sum(float(row["market_value"]) for row in tracked_positions)
    total_pnl = sum(float(row["pnl"]) for row in tracked_positions)

    daily_action_list = [
        {
            "symbol": row["symbol"],
            "action": row["action"],
            "risk_alert": row["risk_alert"],
            "note": row["action_text"],
        }
        for row in tracked_positions
    ]

    run_id = build_run_id()
    payload = {
        "run_id": run_id,
        "asof": end_dt.isoformat(),
        "risk_state": risk_state,
        "recommendation": recommendation,
        "positions_file": str(positions_file),
        "realtime_quote_enabled": not args.disable_realtime_quote,
        "realtime_quote_source": args.realtime_source,
        "realtime_quote_hit_count": sum(1 for row in tracked_positions if row.get("price_source") == "realtime_quote"),
        "total_market_value": round(total_market_value, 2),
        "total_pnl": round(total_pnl, 2),
        "tracked_positions": tracked_positions,
        "daily_action_list": daily_action_list,
    }

    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    json_path = report_dir / f"real_positions_track_{run_id}.json"
    md_path = report_dir / f"real_positions_track_{run_id}.md"
    latest_json = report_dir / "real_positions_track_latest.json"
    latest_md = report_dir / "real_positions_track_latest.md"

    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    md_lines = [
        "# \u771f\u5b9e\u6301\u4ed3\u8ddf\u8e2a",
        "",
        f"- run_id: {run_id}",
        f"- asof: {payload['asof']}",
        f"- risk_state: {risk_state}",
        f"- recommendation: {recommendation}",
        f"- total_market_value: {total_market_value:.2f}",
        f"- total_pnl: {total_pnl:.2f}",
        "",
        "## \u6301\u4ed3\u8ddf\u8e2a",
    ]
    for index, row in enumerate(tracked_positions, start=1):
        intraday = row.get("intraday_confirmation", {})
        md_lines.append(
            f"- {index}. {row['symbol']}: shares={row['shares']}, cost={row['cost_price']:.2f}, "
            f"last={row['current_price']:.2f}, pnl={row['pnl']:.2f}, pnl_pct={row['pnl_pct']:.2%}, "
            f"stop={row['stop_loss']:.2f}, tp1={row['take_profit_1']:.2f}, tp2={row['take_profit_2']:.2f}, "
            f"to_stop={row['distance_to_stop_pct']:.2%}, to_tp1={row['distance_to_take_profit_1_pct']:.2%}, "
            f"to_tp2={row['distance_to_take_profit_2_pct']:.2%}, risk_alert={row['risk_alert']}, "
            f"intraday_signal={intraday.get('signal')}, price_source={row.get('price_source')}, "
            f"action={row['action']}, note={row['action_text']}"
        )

    md_lines.extend(["", "## \u4eca\u65e5\u64cd\u4f5c\u6e05\u5355"])
    for index, row in enumerate(daily_action_list, start=1):
        md_lines.append(
            f"- {index}. {row['symbol']}: action={row['action']}, risk_alert={row['risk_alert']}, note={row['note']}"
        )

    md_path.write_text("\n".join(md_lines), encoding="utf-8")
    latest_json.write_text(json_path.read_text(encoding="utf-8"), encoding="utf-8")
    latest_md.write_text(md_path.read_text(encoding="utf-8"), encoding="utf-8")

    archive_paths = save_formatted_run(
        report_dir=report_dir,
        run_prefix="real_positions_track_run",
        run_id=run_id,
        title="A\u80a1\u771f\u5b9e\u6301\u4ed3\u8ddf\u8e2a\u5f52\u6863",
        summary={
            "asof": payload["asof"],
            "risk_state": risk_state,
            "recommendation": recommendation,
            "positions_count": len(tracked_positions),
            "total_market_value": total_market_value,
            "total_pnl": total_pnl,
        },
        interpretation=[
            f"\u603b\u98ce\u63a7\u72b6\u6001\uff1a{risk_state}\u3002",
            f"\u5f53\u524d\u7ec4\u5408\u6d6e\u76c8\u4e8f\uff1a{total_pnl:.2f}\u3002",
            "\u4ee5\u4e0b\u5efa\u8bae\u57fa\u4e8e\u771f\u5b9e\u6301\u4ed3\u6210\u672c\u3001\u5206\u949f\u7ea7\u8282\u594f\u548c\u5f53\u524d\u98ce\u63a7\u72b6\u6001\u751f\u6210\u3002",
        ],
        details={
            "positions_file": str(positions_file),
            "tracked_positions_count": len(tracked_positions),
        },
        attachments={
            "track_json": str(json_path),
            "track_md": str(md_path),
            "latest_json": str(latest_json),
            "latest_md": str(latest_md),
        },
    )

    print("=== Real Positions Track ===")
    print(f"As of           : {payload['asof']}")
    print(f"Risk State      : {risk_state}")
    print(f"Recommendation  : {recommendation}")
    print(f"Positions Count : {len(tracked_positions)}")
    print(f"Track JSON      : {json_path}")
    print(f"Track MD        : {md_path}")
    print(f"Latest JSON     : {latest_json}")
    print(f"Latest MD       : {latest_md}")
    print(f"Archive MD      : {archive_paths['md']}")
    print(f"Archive JSON    : {archive_paths['json']}")
    _refresh_copilot_report("real_positions")


if __name__ == "__main__":
    main()
