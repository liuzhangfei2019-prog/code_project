"""Elite Strategy v2.

目标：
1. 可直接运行（修复参数不可关闭问题）
2. 产出可执行门控结论（PASS/FAIL + risk_state）
3. 股票池、风控、报告口径一致且可审计
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import statistics
import sys
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quant_mvp.archive import save_formatted_run
from quant_mvp.backtest import run_backtest
from quant_mvp.config import BacktestConfig
from quant_mvp.data import load_daily_bars
from quant_mvp.interpretation import explain_backtest
from quant_mvp.report import build_benchmark_comparison
from quant_mvp.tushare_data import (
    build_multifactor_scores,
    fetch_benchmark_industry_weights,
    fetch_index_close_by_date,
    fetch_industry_map,
    fetch_tushare_daily_to_csv,
    get_tushare_token_from_env,
    select_universe_symbols,
    select_universe_symbols_dynamic,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)


DEFAULT_START = "2021-01-01"
DEFAULT_END = "2026-03-31"
DEFAULT_BENCHMARK = "399300.SZ"
DEFAULT_REPORT_DIR = "reports/quant_mvp_elite"


@dataclass
class GateThresholds:
    min_annual_return: float = 0.10
    max_drawdown_floor: float = -0.30
    min_sharpe: float = 0.60
    min_recent_sharpe: float = -0.20


@dataclass
class RiskThresholds:
    stop_drawdown: float = -0.20
    warn_drawdown: float = -0.12
    stop_recent_sharpe: float = -0.80
    warn_recent_sharpe: float = 0.00


@dataclass
class FundamentalThresholds:
    min_cash_income_ratio: float = 1.10
    min_roic: float = 15.0
    min_gross_margin: float = 30.0
    min_net_margin: float = 10.0
    max_pb: float = 2.5
    max_debt_to_assets: float = 50.0
    max_interest_debt_ratio: float = 30.0
    min_revenue_cagr: float = 0.10
    min_netprofit_cagr: float = 0.12
    pe_industry_discount: float = 0.80
    max_ar_growth_3y: float = 1.20
    max_inventory_growth_3y: float = 1.20


def _base_config() -> BacktestConfig:
    return BacktestConfig(
        initial_cash=1_000_000.0,
        lookback_days=40,
        top_n=5,
        max_weight_per_stock=0.13,
        max_industry_weight=0.90,
        fee_rate=0.0003,
        stamp_duty_rate=0.0005,
        slippage_rate=0.0010,
        impact_coeff=0.05,
        impact_power=1.2,
        impact_adv_lookback_days=20,
        impact_adv_exponent=0.5,
        impact_adv_scale=1.0,
        impact_max_multiplier=5.0,
        max_adv_participation=0.20,
        rebalance_frequency="weekly",
        rebalance_weekday=0,
        min_price=3.0,
        lot_size=100,
        max_turnover_per_rebalance=0.38,
        target_vol_annual=0.15,
        vol_lookback_days=20,
        min_exposure=0.20,
        max_exposure=1.0,
        drawdown_soft_threshold=-0.08,
        drawdown_soft_exposure=0.65,
        drawdown_hard_threshold=-0.15,
        drawdown_hard_exposure=0.30,
        drawdown_recovery_buffer=0.03,
        enable_trend_filter=True,
        trend_ma_days=60,
        signal_mode="mom_vol",
        signal_vol_lookback_days=10,
        signal_vol_penalty=0.5,
        enable_regime_filter=True,
        regime_lookback_days=60,
        regime_bear_exposure=0.30,
        regime_neutral_exposure=0.60,
        enable_mean_reversion=True,
        mean_reversion_lookback=5,
        mean_reversion_weight=0.20,
        signal_score_min_threshold=0.0,
        enable_multifactor=True,
        signal_weight_momentum=1.0,
        factor_weight_fundamental=0.30,
        factor_weight_event=0.15,
        factor_weight_alternative=0.20,
        factor_weight_institutional=0.20,
        factor_weight_chip=0.15,
        enable_signal_cache=True,
    )


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Elite Strategy v2")
    parser.add_argument("--start", default=DEFAULT_START)
    parser.add_argument("--end", default=DEFAULT_END)
    parser.add_argument("--token", default="")
    parser.add_argument("--data-dir", default="data/quant_mvp/tushare_daily")
    parser.add_argument("--benchmark", default=DEFAULT_BENCHMARK)
    parser.add_argument("--report-dir", default=DEFAULT_REPORT_DIR)
    parser.add_argument("--skip-existing", action="store_true")

    parser.add_argument("--dynamic-universe", action="store_true", dest="dynamic_universe")
    parser.add_argument("--no-dynamic-universe", action="store_false", dest="dynamic_universe")
    parser.set_defaults(dynamic_universe=True)

    parser.add_argument("--symbols", default="")
    parser.add_argument("--symbols-file", default="")
    parser.add_argument("--universe-size", type=int, default=70)
    parser.add_argument("--dynamic-max-symbols", type=int, default=110)
    parser.add_argument("--min-list-days", type=int, default=360)
    parser.add_argument("--min-price", type=float, default=4.5)
    parser.add_argument("--min-amount", type=float, default=130_000.0)
    parser.add_argument("--min-turnover", type=float, default=0.9)
    parser.add_argument("--multifactor-cache-dir", default="reports/quant_mvp_elite/_mf_cache")

    parser.add_argument("--lookback", type=int, default=40)
    parser.add_argument("--top-n", type=int, default=5)
    parser.add_argument("--max-weight", type=float, default=0.13)
    parser.add_argument("--max-industry-weight", type=float, default=0.90)
    parser.add_argument("--industry-dev-cap", type=float, default=0.35)
    parser.add_argument("--rebalance-freq", default="weekly", choices=["weekly", "monthly"])

    parser.add_argument("--gate-min-annual-return", type=float, default=0.10)
    parser.add_argument("--gate-max-drawdown-floor", type=float, default=-0.30)
    parser.add_argument("--gate-min-sharpe", type=float, default=0.60)
    parser.add_argument("--gate-min-recent-sharpe", type=float, default=-0.20)
    parser.add_argument("--recent-window", type=int, default=60)

    parser.add_argument("--risk-stop-drawdown", type=float, default=-0.20)
    parser.add_argument("--risk-warn-drawdown", type=float, default=-0.12)
    parser.add_argument("--risk-stop-recent-sharpe", type=float, default=-0.80)
    parser.add_argument("--risk-warn-recent-sharpe", type=float, default=0.00)
    parser.add_argument("--screen-only", action="store_true", help="仅执行财务硬筛并输出结果，不跑回测")

    parser.add_argument("--enable-fundamental-screen", action="store_true", dest="enable_fundamental_screen")
    parser.add_argument("--disable-fundamental-screen", action="store_false", dest="enable_fundamental_screen")
    parser.set_defaults(enable_fundamental_screen=True)
    parser.add_argument("--min-screened-symbols", type=int, default=20)
    parser.add_argument("--min-cash-income-ratio", type=float, default=1.10)
    parser.add_argument("--min-roic", type=float, default=15.0)
    parser.add_argument("--min-gross-margin", type=float, default=30.0)
    parser.add_argument("--min-net-margin", type=float, default=10.0)
    parser.add_argument("--max-pb", type=float, default=2.5)
    parser.add_argument("--max-debt-to-assets", type=float, default=50.0)
    parser.add_argument("--max-interest-debt-ratio", type=float, default=30.0)
    parser.add_argument("--min-revenue-cagr", type=float, default=0.10)
    parser.add_argument("--min-netprofit-cagr", type=float, default=0.12)
    parser.add_argument("--pe-industry-discount", type=float, default=0.80)
    parser.add_argument("--max-ar-growth-3y", type=float, default=1.20)
    parser.add_argument("--max-inventory-growth-3y", type=float, default=1.20)
    return parser.parse_args()


def _to_float(v: Any) -> float | None:
    try:
        if v is None:
            return None
        f = float(v)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except Exception:  # noqa: BLE001
        return None


def _fetch_with_retry(pro: Any, fn: str, retries: int = 3, retry_sleep: float = 0.6, **kwargs: Any) -> Any:
    last_exc: Exception | None = None
    for i in range(retries):
        try:
            return getattr(pro, fn)(**kwargs)
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if i < retries - 1:
                time.sleep(retry_sleep)
    if last_exc is not None:
        raise last_exc
    return None


def _latest_trade_date_for_daily_basic(pro: Any, asof_date: str) -> str | None:
    dt = datetime.strptime(asof_date, "%Y-%m-%d").date()
    for _ in range(20):
        td = dt.strftime("%Y%m%d")
        try:
            df = _fetch_with_retry(
                pro,
                "daily_basic",
                trade_date=td,
                fields="ts_code,pe_ttm,pb",
            )
            if df is not None and not df.empty:
                return td
        except Exception:  # noqa: BLE001
            pass
        dt -= timedelta(days=1)
    return None


def _pick_annual(df: Any, keep: int = 4) -> list[dict[str, Any]]:
    if df is None or getattr(df, "empty", True):
        return []
    rows: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        end_date = str(row.get("end_date", "") or "")
        if len(end_date) != 8 or not end_date.isdigit() or not end_date.endswith("1231"):
            continue
        rows.append({k: row.get(k) for k in row.index})
    rows.sort(key=lambda x: str(x.get("end_date", "")), reverse=True)
    out: list[dict[str, Any]] = []
    seen_year: set[str] = set()
    for r in rows:
        y = str(r.get("end_date", ""))[:4]
        if y in seen_year:
            continue
        out.append(r)
        seen_year.add(y)
        if len(out) >= keep:
            break
    return out


def _compute_cagr(v0: float | None, v1: float | None, years: int) -> float | None:
    if v0 is None or v1 is None or years <= 0 or v0 <= 0 or v1 <= 0:
        return None
    return (v1 / v0) ** (1.0 / years) - 1.0


def _fundamental_screen(
    token: str,
    asof_date: str,
    symbols: list[str],
    th: FundamentalThresholds,
) -> tuple[list[str], dict[str, Any]]:
    try:
        import tushare as ts
    except ImportError as exc:  # pragma: no cover
        raise ImportError("tushare is required. Install with: pip install tushare") from exc

    pro = ts.pro_api(token)
    passed: list[str] = []
    details: list[dict[str, Any]] = []
    target = set(symbols)

    stock_basic = _fetch_with_retry(
        pro,
        "stock_basic",
        exchange="",
        list_status="L",
        fields="ts_code,name,industry",
    )
    basic_map: dict[str, dict[str, str]] = {}
    if stock_basic is not None and not stock_basic.empty:
        for _, row in stock_basic.iterrows():
            s = str(row.get("ts_code", "") or "")
            basic_map[s] = {
                "name": str(row.get("name", "") or ""),
                "industry": str(row.get("industry", "") or "UNKNOWN"),
            }

    td = _latest_trade_date_for_daily_basic(pro, asof_date)
    pe_by_symbol: dict[str, float] = {}
    pb_by_symbol: dict[str, float] = {}
    industry_pe_values: dict[str, list[float]] = {}
    if td is not None:
        db = _fetch_with_retry(pro, "daily_basic", trade_date=td, fields="ts_code,pe_ttm,pb")
        if db is not None and not db.empty:
            for _, row in db.iterrows():
                s = str(row.get("ts_code", "") or "")
                if s not in target:
                    continue
                pe = _to_float(row.get("pe_ttm"))
                pb = _to_float(row.get("pb"))
                if pe is not None and pe > 0:
                    pe_by_symbol[s] = pe
                    ind = basic_map.get(s, {}).get("industry", "UNKNOWN")
                    industry_pe_values.setdefault(ind, []).append(pe)
                if pb is not None and pb > 0:
                    pb_by_symbol[s] = pb
    industry_pe_mean = {
        ind: sum(vals) / len(vals) for ind, vals in industry_pe_values.items() if vals
    }

    start_date = f"{int(asof_date[:4]) - 4}0101"
    end_date = f"{int(asof_date[:4])}1231"

    total = len(symbols)
    for idx, s in enumerate(symbols, start=1):
        if idx == 1 or idx % 10 == 0 or idx == total:
            logger.info("财务筛选进度: %d/%d", idx, total)
        name = basic_map.get(s, {}).get("name", "")
        industry = basic_map.get(s, {}).get("industry", "UNKNOWN")
        reasons: list[str] = []
        checks: dict[str, Any] = {}

        if "ST" in name.upper():
            reasons.append("st_risk")

        try:
            fi = _fetch_with_retry(pro, "fina_indicator", ts_code=s, start_date=start_date, end_date=end_date)
        except Exception:  # noqa: BLE001
            fi = None
        fi_rows = _pick_annual(fi, keep=4)
        fi_latest = fi_rows[0] if fi_rows else {}

        try:
            income = _fetch_with_retry(pro, "income", ts_code=s, start_date=start_date, end_date=end_date)
        except Exception:  # noqa: BLE001
            income = None
        income_rows = _pick_annual(income, keep=4)

        try:
            cash = _fetch_with_retry(pro, "cashflow", ts_code=s, start_date=start_date, end_date=end_date)
        except Exception:  # noqa: BLE001
            cash = None
        cash_rows = _pick_annual(cash, keep=4)

        try:
            bs = _fetch_with_retry(pro, "balancesheet", ts_code=s, start_date=start_date, end_date=end_date)
        except Exception:  # noqa: BLE001
            bs = None
        bs_rows = _pick_annual(bs, keep=4)

        ocf3 = [_to_float(r.get("n_cashflow_act")) for r in cash_rows[:3]]
        fcf3: list[float | None] = []
        for r in cash_rows[:3]:
            ocf = _to_float(r.get("n_cashflow_act"))
            icf = _to_float(r.get("n_cashflow_inv_act"))
            fcf3.append((ocf + icf) if (ocf is not None and icf is not None) else None)
        checks["ocf_3y_all_positive"] = bool(len(ocf3) == 3 and all(v is not None and v > 0 for v in ocf3))
        checks["fcf_3y_all_positive"] = bool(len(fcf3) == 3 and all(v is not None and v > 0 for v in fcf3))
        if not checks["ocf_3y_all_positive"]:
            reasons.append("ocf_3y_not_positive")
        if not checks["fcf_3y_all_positive"]:
            reasons.append("fcf_3y_not_positive")

        latest_cash = cash_rows[0] if cash_rows else {}
        latest_income = income_rows[0] if income_rows else {}
        cash_in = _to_float(latest_cash.get("c_fr_sale_sg"))
        revenue = _to_float(latest_income.get("total_revenue")) or _to_float(latest_income.get("revenue"))
        cash_income_ratio = (cash_in / revenue) if (cash_in is not None and revenue and revenue > 0) else None
        checks["cash_income_ratio"] = cash_income_ratio
        if cash_income_ratio is None or cash_income_ratio < th.min_cash_income_ratio:
            reasons.append("cash_income_ratio_low")

        roic = _to_float(fi_latest.get("roic")) or _to_float(fi_latest.get("roic_yearly"))
        roic_hist = [
            _to_float(r.get("roic")) or _to_float(r.get("roic_yearly"))
            for r in fi_rows[:3]
        ]
        roic_valid = [x for x in roic_hist if x is not None]
        gross_margin = _to_float(fi_latest.get("grossprofit_margin"))
        net_margin = _to_float(fi_latest.get("netprofit_margin"))
        dt_np_yoy = _to_float(fi_latest.get("dt_netprofit_yoy"))
        dt_np_hist = [_to_float(r.get("dt_netprofit_yoy")) for r in fi_rows[:3]]
        checks["roic"] = roic
        checks["roic_3y"] = roic_hist
        checks["gross_margin"] = gross_margin
        checks["net_margin"] = net_margin
        checks["dt_netprofit_yoy"] = dt_np_yoy
        checks["dt_netprofit_yoy_3y"] = dt_np_hist
        roic_stable = bool(
            len(roic_valid) == 3
            and (sum(roic_valid) / 3.0) >= th.min_roic
            and min(roic_valid) >= th.min_roic * 0.8
        )
        if not roic_stable:
            reasons.append("roic_low")
        if gross_margin is None or gross_margin < th.min_gross_margin:
            reasons.append("gross_margin_low")
        if net_margin is None or net_margin < th.min_net_margin:
            reasons.append("net_margin_low")
        dt_np_3y_grow = bool(len(dt_np_hist) == 3 and all(v is not None and v > 0 for v in dt_np_hist))
        if not dt_np_3y_grow:
            reasons.append("dt_netprofit_not_growing")

        pe = pe_by_symbol.get(s)
        pb = pb_by_symbol.get(s)
        industry_pe = industry_pe_mean.get(industry)
        checks["pe_ttm"] = pe
        checks["industry_pe_mean"] = industry_pe
        checks["pb"] = pb
        if pe is None or industry_pe is None or pe > industry_pe * th.pe_industry_discount:
            reasons.append("pe_not_discounted")
        if pb is None or pb > th.max_pb:
            reasons.append("pb_too_high")

        debt_to_assets = _to_float(fi_latest.get("debt_to_assets"))
        interest_debt = _to_float(fi_latest.get("int_to_talcap"))
        checks["debt_to_assets"] = debt_to_assets
        checks["interest_debt_ratio"] = interest_debt
        if debt_to_assets is None or debt_to_assets > th.max_debt_to_assets:
            reasons.append("debt_to_assets_high")
        if interest_debt is None or interest_debt > th.max_interest_debt_ratio:
            reasons.append("interest_debt_ratio_high")

        if len(income_rows) >= 4:
            rev_new = _to_float(income_rows[0].get("total_revenue")) or _to_float(income_rows[0].get("revenue"))
            rev_old = _to_float(income_rows[3].get("total_revenue")) or _to_float(income_rows[3].get("revenue"))
            np_new = _to_float(income_rows[0].get("n_income_attr_p"))
            np_old = _to_float(income_rows[3].get("n_income_attr_p"))
            rev_cagr = _compute_cagr(rev_old, rev_new, years=3)
            np_cagr = _compute_cagr(np_old, np_new, years=3)
        else:
            rev_cagr = None
            np_cagr = None
        checks["revenue_cagr_3y"] = rev_cagr
        checks["netprofit_cagr_3y"] = np_cagr
        if rev_cagr is None or rev_cagr < th.min_revenue_cagr:
            reasons.append("revenue_cagr_low")
        if np_cagr is None or np_cagr < th.min_netprofit_cagr:
            reasons.append("netprofit_cagr_low")

        if len(bs_rows) >= 4 and len(income_rows) >= 4:
            ar_new = _to_float(bs_rows[0].get("accounts_receiv"))
            ar_old = _to_float(bs_rows[3].get("accounts_receiv"))
            inv_new = _to_float(bs_rows[0].get("inventories"))
            inv_old = _to_float(bs_rows[3].get("inventories"))
            ar_g = ((ar_new / ar_old) - 1.0) if (ar_new is not None and ar_old and ar_old > 0) else None
            inv_g = ((inv_new / inv_old) - 1.0) if (inv_new is not None and inv_old and inv_old > 0) else None
            checks["ar_growth_3y"] = ar_g
            checks["inventory_growth_3y"] = inv_g
            if ar_g is not None and ar_g > th.max_ar_growth_3y:
                reasons.append("receivable_surge")
            if inv_g is not None and inv_g > th.max_inventory_growth_3y:
                reasons.append("inventory_surge")
        else:
            checks["ar_growth_3y"] = None
            checks["inventory_growth_3y"] = None

        is_pass = len(reasons) == 0
        if is_pass:
            passed.append(s)
        details.append(
            {
                "symbol": s,
                "name": name,
                "industry": industry,
                "pass": is_pass,
                "fail_reasons": reasons,
                "checks": checks,
            }
        )

    reason_counter: dict[str, int] = {}
    for row in details:
        for r in row["fail_reasons"]:
            reason_counter[r] = reason_counter.get(r, 0) + 1

    return passed, {
        "enabled": True,
        "asof_date": asof_date,
        "input_count": len(symbols),
        "passed_count": len(passed),
        "failed_count": len(symbols) - len(passed),
        "thresholds": asdict(th),
        "reason_counter": reason_counter,
        "sample_passed": passed[:30],
        "details": details,
    }


def _load_symbols_file(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    merged = text.replace("\n", ",").replace("\r", ",")
    return [x.strip() for x in merged.split(",") if x.strip()]


def _resolve_symbols(token: str, args: argparse.Namespace) -> tuple[list[str], dict[str, Any]]:
    if args.symbols.strip():
        symbols = [x.strip() for x in args.symbols.split(",") if x.strip()]
        return symbols, {
            "mode": "manual_symbols",
            "resolved_count": len(symbols),
            "filters": {},
            "resolved_preview": symbols[:30],
        }

    if args.symbols_file.strip():
        symbols = _load_symbols_file(Path(args.symbols_file.strip()))
        return symbols, {
            "mode": "symbols_file",
            "resolved_count": len(symbols),
            "filters": {"symbols_file": args.symbols_file.strip()},
            "resolved_preview": symbols[:30],
        }

    filters = {
        "start": args.start,
        "end": args.end,
        "snapshot_size": args.universe_size,
        "max_symbols": args.dynamic_max_symbols,
        "min_list_days": args.min_list_days,
        "min_price": args.min_price,
        "min_amount": args.min_amount,
        "min_turnover_rate": args.min_turnover,
    }

    if args.dynamic_universe:
        symbols = select_universe_symbols_dynamic(
            token=token,
            start_date=args.start,
            end_date=args.end,
            snapshot_size=args.universe_size,
            max_symbols=args.dynamic_max_symbols,
            min_list_days=args.min_list_days,
            min_price=args.min_price,
            min_amount=args.min_amount,
            min_turnover_rate=args.min_turnover,
        )
        if symbols:
            return symbols, {
                "mode": "dynamic_universe",
                "resolved_count": len(symbols),
                "filters": filters,
                "resolved_preview": symbols[:30],
            }

    symbols = select_universe_symbols(
        token=token,
        trade_date=args.end,
        max_symbols=args.universe_size,
        min_list_days=args.min_list_days,
        min_price=args.min_price,
        min_amount=args.min_amount,
        min_turnover_rate=args.min_turnover,
    )
    return symbols, {
        "mode": "static_universe",
        "resolved_count": len(symbols),
        "filters": filters,
        "resolved_preview": symbols[:30],
    }


def _compute_recent_sharpe(equity_curve: list[float], recent_window: int) -> float:
    if len(equity_curve) < 3:
        return 0.0
    rets: list[float] = []
    for i in range(1, len(equity_curve)):
        prev = equity_curve[i - 1]
        curr = equity_curve[i]
        if prev <= 0:
            continue
        rets.append(curr / prev - 1.0)
    if not rets:
        return 0.0
    sample = rets[-recent_window:] if len(rets) > recent_window else rets
    if len(sample) < 2:
        return 0.0
    mean = statistics.mean(sample)
    stdev = statistics.pstdev(sample)
    if stdev <= 0:
        return 0.0
    return float((mean / stdev) * math.sqrt(252.0))


def _risk_state(max_drawdown: float, recent_sharpe: float, t: RiskThresholds) -> tuple[str, float]:
    if max_drawdown <= t.stop_drawdown or recent_sharpe <= t.stop_recent_sharpe:
        return "STOP", 0.0
    if max_drawdown <= t.warn_drawdown or recent_sharpe <= t.warn_recent_sharpe:
        return "WARN", 0.35
    return "NORMAL", 1.0


def _gate_metrics(
    annual_return: float,
    max_drawdown: float,
    sharpe: float,
    recent_sharpe: float,
    t: GateThresholds,
) -> tuple[list[dict[str, Any]], str]:
    rows = [
        {
            "metric": "annual_return",
            "value": annual_return,
            "threshold": t.min_annual_return,
            "pass": annual_return >= t.min_annual_return,
        },
        {
            "metric": "max_drawdown",
            "value": max_drawdown,
            "threshold": t.max_drawdown_floor,
            "pass": max_drawdown >= t.max_drawdown_floor,
        },
        {
            "metric": "sharpe",
            "value": sharpe,
            "threshold": t.min_sharpe,
            "pass": sharpe >= t.min_sharpe,
        },
        {
            "metric": "recent_sharpe",
            "value": recent_sharpe,
            "threshold": t.min_recent_sharpe,
            "pass": recent_sharpe >= t.min_recent_sharpe,
        },
    ]
    decision = "PASS" if all(bool(x["pass"]) for x in rows) else "FAIL"
    return rows, decision


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def _save_outputs(
    report_dir: Path,
    payload: dict[str, Any],
    symbols: list[str],
    summary_lines: list[str],
) -> tuple[Path, Path]:
    run_id = payload["run_id"]
    md_path = report_dir / f"elite_strategy_{run_id}.md"
    json_path = report_dir / f"elite_strategy_{run_id}.json"
    symbols_path = report_dir / f"elite_universe_{run_id}.txt"

    _write_text(md_path, "\n".join(summary_lines))
    _write_text(json_path, json.dumps(payload, ensure_ascii=False, indent=2))
    _write_text(symbols_path, "\n".join(symbols))

    _write_text(report_dir / "elite_strategy_latest.md", "\n".join(summary_lines))
    _write_text(report_dir / "elite_strategy_latest.json", json.dumps(payload, ensure_ascii=False, indent=2))
    _write_text(report_dir / "elite_universe_latest.txt", "\n".join(symbols))
    return md_path, json_path


def _build_summary_md(payload: dict[str, Any]) -> list[str]:
    perf = payload["performance"]
    gate_rows = payload["gate"]["rows"]
    lines = [
        "# Elite Strategy v2 报告",
        "",
        f"- run_id: {payload['run_id']}",
        f"- period: {payload['period']['start']} -> {payload['period']['end']}",
        f"- generated_at: {payload['generated_at']}",
        "",
        "## 结论",
        "",
        f"- decision: {payload['gate']['decision']}",
        f"- risk_state: {payload['risk_state']}",
        f"- allow_new_positions: {payload['allow_new_positions']}",
        f"- target_exposure: {payload['target_exposure']:.2f}",
        "",
        "## 绩效",
        "",
        f"- total_return: {perf['total_return']:.2%}",
        f"- annual_return: {perf['annual_return']:.2%}",
        f"- max_drawdown: {perf['max_drawdown']:.2%}",
        f"- sharpe: {perf['sharpe']:.3f}",
        f"- recent_sharpe: {perf['recent_sharpe']:.3f}",
        f"- turnover: {perf['turnover']:.2f}x",
        "",
        "## 门控",
        "",
    ]
    for row in gate_rows:
        lines.append(
            f"- {row['metric']}: value={row['value']:.6f}, threshold={row['threshold']:.6f}, pass={row['pass']}"
        )
    lines.extend(
        [
            "",
            "## 财务硬筛",
            "",
            f"- enabled: {payload['fundamental_screen']['enabled']}",
            f"- input_count: {payload['fundamental_screen']['input_count']}",
            f"- passed_count: {payload['fundamental_screen']['passed_count']}",
            f"- failed_count: {payload['fundamental_screen']['failed_count']}",
            f"- top_fail_reasons: {payload['fundamental_screen'].get('top_fail_reasons', [])}",
            "",
            "## 股票池",
            "",
            f"- mode: {payload['universe_build']['mode']}",
            f"- resolved_count: {payload['universe_build']['resolved_count']}",
            f"- preview: {', '.join(payload['universe_build']['resolved_preview'][:12])}",
        ]
    )
    return lines


def main() -> None:
    args = _parse_args()
    report_dir = Path(args.report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)

    token = args.token.strip() or get_tushare_token_from_env()
    if not token:
        logger.error("缺少 token: 请传 --token 或设置 TUSHARE_TOKEN")
        sys.exit(1)

    config = _base_config()
    config.lookback_days = args.lookback
    config.top_n = args.top_n
    config.max_weight_per_stock = args.max_weight
    config.max_industry_weight = args.max_industry_weight
    config.rebalance_frequency = args.rebalance_freq

    gate_thresholds = GateThresholds(
        min_annual_return=args.gate_min_annual_return,
        max_drawdown_floor=args.gate_max_drawdown_floor,
        min_sharpe=args.gate_min_sharpe,
        min_recent_sharpe=args.gate_min_recent_sharpe,
    )
    risk_thresholds = RiskThresholds(
        stop_drawdown=args.risk_stop_drawdown,
        warn_drawdown=args.risk_warn_drawdown,
        stop_recent_sharpe=args.risk_stop_recent_sharpe,
        warn_recent_sharpe=args.risk_warn_recent_sharpe,
    )
    fundamental_thresholds = FundamentalThresholds(
        min_cash_income_ratio=args.min_cash_income_ratio,
        min_roic=args.min_roic,
        min_gross_margin=args.min_gross_margin,
        min_net_margin=args.min_net_margin,
        max_pb=args.max_pb,
        max_debt_to_assets=args.max_debt_to_assets,
        max_interest_debt_ratio=args.max_interest_debt_ratio,
        min_revenue_cagr=args.min_revenue_cagr,
        min_netprofit_cagr=args.min_netprofit_cagr,
        pe_industry_discount=args.pe_industry_discount,
        max_ar_growth_3y=args.max_ar_growth_3y,
        max_inventory_growth_3y=args.max_inventory_growth_3y,
    )

    symbols, universe_meta = _resolve_symbols(token, args)
    if not symbols:
        logger.error("股票池为空，无法继续")
        sys.exit(1)
    logger.info("股票池解析完成: %d 只 (%s)", len(symbols), universe_meta["mode"])
    raw_symbols = list(symbols)

    if args.enable_fundamental_screen:
        symbols, screen_meta = _fundamental_screen(
            token=token,
            asof_date=args.end,
            symbols=symbols,
            th=fundamental_thresholds,
        )
        top_fail_reasons = sorted(
            screen_meta.get("reason_counter", {}).items(),
            key=lambda x: x[1],
            reverse=True,
        )[:8]
        screen_meta["top_fail_reasons"] = top_fail_reasons
        universe_meta["pre_fundamental_count"] = len(raw_symbols)
        universe_meta["post_fundamental_count"] = len(symbols)
        universe_meta["resolved_count"] = len(symbols)
        universe_meta["resolved_preview"] = symbols[:30]
        logger.info("财务硬筛后股票池: %d 只", len(symbols))
        if (not args.screen_only) and len(symbols) < max(args.min_screened_symbols, args.top_n):
            logger.error(
                "财务硬筛后股票池过小: %d < min(%d, top_n=%d)，策略不可行",
                len(symbols),
                args.min_screened_symbols,
                args.top_n,
            )
            sys.exit(2)
    else:
        screen_meta = {
            "enabled": False,
            "asof_date": args.end,
            "input_count": len(raw_symbols),
            "passed_count": len(raw_symbols),
            "failed_count": 0,
            "thresholds": asdict(fundamental_thresholds),
            "reason_counter": {},
            "top_fail_reasons": [],
            "sample_passed": raw_symbols[:30],
            "details": [],
        }

    if args.screen_only:
        run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
        top_fail_reasons = screen_meta.get("top_fail_reasons", [])
        payload = {
            "run_id": run_id,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "period": {"start": args.start, "end": args.end},
            "mode": "screen_only",
            "universe_build": universe_meta,
            "fundamental_screen": {
                "enabled": bool(screen_meta.get("enabled", False)),
                "asof_date": screen_meta.get("asof_date"),
                "input_count": int(screen_meta.get("input_count", 0)),
                "passed_count": int(screen_meta.get("passed_count", 0)),
                "failed_count": int(screen_meta.get("failed_count", 0)),
                "thresholds": screen_meta.get("thresholds", {}),
                "top_fail_reasons": top_fail_reasons,
                "sample_passed": screen_meta.get("sample_passed", []),
            },
        }
        lines = [
            "# Elite Strategy v2 筛选评估",
            "",
            f"- run_id: {run_id}",
            f"- input_count: {payload['fundamental_screen']['input_count']}",
            f"- passed_count: {payload['fundamental_screen']['passed_count']}",
            f"- failed_count: {payload['fundamental_screen']['failed_count']}",
            f"- top_fail_reasons: {top_fail_reasons}",
            "",
            f"- feasibility: {'可行' if payload['fundamental_screen']['passed_count'] >= max(args.top_n, args.min_screened_symbols) else '不可行'}",
        ]
        _write_text(report_dir / "elite_strategy_screen_latest.json", json.dumps(payload, ensure_ascii=False, indent=2))
        _write_text(report_dir / f"elite_strategy_screen_{run_id}.json", json.dumps(payload, ensure_ascii=False, indent=2))
        _write_text(report_dir / "elite_strategy_screen_latest.md", "\n".join(lines))
        _write_text(report_dir / "fundamental_screen_latest.json", json.dumps(screen_meta, ensure_ascii=False, indent=2))
        _write_text(report_dir / f"fundamental_screen_{run_id}.json", json.dumps(screen_meta, ensure_ascii=False, indent=2))
        logger.info("screen-only 结果已输出: %s", report_dir / "elite_strategy_screen_latest.json")
        sys.exit(0)

    data_dir = fetch_tushare_daily_to_csv(
        token=token,
        symbols=symbols,
        start_date=args.start,
        end_date=args.end,
        data_dir=args.data_dir,
        skip_existing=args.skip_existing,
    )
    bars_by_symbol = load_daily_bars(str(data_dir))
    if not bars_by_symbol:
        logger.error("无可用行情数据")
        sys.exit(1)

    industry_map = fetch_industry_map(token, symbols)
    benchmark_industry_weights = fetch_benchmark_industry_weights(
        token=token,
        index_code=args.benchmark,
        snapshot_date=args.end,
    )

    factor_scores = None
    if config.enable_multifactor:
        factor_scores = build_multifactor_scores(
            token=token,
            symbols=symbols,
            bars_by_symbol=bars_by_symbol,
            asof_date=args.end,
            cache_dir=args.multifactor_cache_dir,
        )

    result = run_backtest(
        bars_by_symbol=bars_by_symbol,
        config=config,
        industry_by_symbol=industry_map,
        benchmark_industry_weights=benchmark_industry_weights,
        industry_dev_cap=args.industry_dev_cap,
        factor_scores_by_symbol=factor_scores,
    )
    rep = result.report
    recent_sharpe = _compute_recent_sharpe(result.equity_curve, args.recent_window)
    gate_rows, decision = _gate_metrics(
        annual_return=rep.annual_return,
        max_drawdown=rep.max_drawdown,
        sharpe=rep.sharpe,
        recent_sharpe=recent_sharpe,
        t=gate_thresholds,
    )
    risk_state, base_target_exposure = _risk_state(rep.max_drawdown, recent_sharpe, risk_thresholds)
    allow_new_positions = bool(decision == "PASS" and risk_state != "STOP")
    target_exposure = base_target_exposure if allow_new_positions else 0.0
    recommendation = (
        "正常执行" if risk_state == "NORMAL" and allow_new_positions else
        "轻仓观察" if risk_state == "WARN" and allow_new_positions else
        "暂停交易"
    )

    benchmark = None
    try:
        bench_closes = fetch_index_close_by_date(token, args.benchmark, args.start, args.end)
        if bench_closes:
            benchmark = build_benchmark_comparison(
                result.dates,
                result.equity_curve,
                bench_closes,
                args.benchmark,
            )
    except Exception as exc:  # pragma: no cover
        logger.warning("基准对比失败: %s", exc)

    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    payload: dict[str, Any] = {
        "run_id": run_id,
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "period": {"start": args.start, "end": args.end},
        "decision": decision,
        "risk_state": risk_state,
        "recommendation": recommendation,
        "allow_new_positions": allow_new_positions,
        "target_exposure": float(target_exposure),
        "universe_size": len(symbols),
        "universe_build": universe_meta,
        "config": asdict(config),
        "industry_constraints": {
            "max_industry_weight": args.max_industry_weight,
            "industry_dev_cap": args.industry_dev_cap,
            "benchmark_snapshot_date": args.end,
        },
        "performance": {
            "total_return": rep.total_return,
            "annual_return": rep.annual_return,
            "max_drawdown": rep.max_drawdown,
            "sharpe": rep.sharpe,
            "sortino": rep.sortino,
            "calmar": rep.calmar,
            "turnover": rep.turnover,
            "recent_sharpe": recent_sharpe,
            "max_consecutive_loss_days": rep.max_consecutive_loss_days,
        },
        "gate": {
            "rows": gate_rows,
            "thresholds": asdict(gate_thresholds),
            "decision": decision,
        },
        "risk_thresholds": asdict(risk_thresholds),
        "capacity_estimate": result.capacity_estimate,
        "fundamental_screen": {
            "enabled": bool(screen_meta.get("enabled", False)),
            "asof_date": screen_meta.get("asof_date"),
            "input_count": int(screen_meta.get("input_count", 0)),
            "passed_count": int(screen_meta.get("passed_count", 0)),
            "failed_count": int(screen_meta.get("failed_count", 0)),
            "thresholds": screen_meta.get("thresholds", {}),
            "top_fail_reasons": screen_meta.get("top_fail_reasons", []),
            "sample_passed": screen_meta.get("sample_passed", []),
        },
    }
    if benchmark is not None:
        payload["benchmark"] = {
            "benchmark_code": benchmark.benchmark_code,
            "benchmark_total_return": benchmark.benchmark_total_return,
            "excess_total_return": benchmark.excess_total_return,
            "information_ratio": benchmark.information_ratio,
        }

    summary_lines = _build_summary_md(payload)
    md_path, json_path = _save_outputs(report_dir, payload, symbols, summary_lines)
    logger.info("输出完成: %s", md_path)
    logger.info("输出完成: %s", json_path)
    if args.enable_fundamental_screen:
        _write_text(
            report_dir / "fundamental_screen_latest.json",
            json.dumps(screen_meta, ensure_ascii=False, indent=2),
        )
        _write_text(
            report_dir / f"fundamental_screen_{run_id}.json",
            json.dumps(screen_meta, ensure_ascii=False, indent=2),
        )

    try:
        save_formatted_run(
            report_dir=str(report_dir),
            dates=result.dates,
            equity_curve=result.equity_curve,
            holdings_snapshots=result.holdings_snapshots,
            report=rep,
            config=config,
            tag="elite_strategy_v2",
        )
    except Exception as exc:  # pragma: no cover
        logger.warning("归档保存失败: %s", exc)

    try:
        logger.info("\n策略解读:\n%s", explain_backtest(rep))
    except Exception as exc:  # pragma: no cover
        logger.warning("策略解读失败: %s", exc)


if __name__ == "__main__":
    main()
