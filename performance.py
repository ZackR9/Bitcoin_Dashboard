"""Portfolio value over time, plus per-asset trend stats.

Nothing is recorded day by day. The history is rebuilt from the dated records
already on file and priced with Yahoo daily closes:

- Wealthsimple exports: shares per symbol (buys, sells, splits), cash per
  tracked account, and money moved in or out (MoneyMovement rows = deposits).
- Shakepay export: BTC/ETH acquired (buys + rewards; sends to your own
  wallets change nothing) and CAD spent on buys (= deposits).
- Metals log: ounces and cost per purchase (undated rows are placed right
  after the previous dated row, since the log is kept in purchase order).

"Earnings" = value - net deposits, so it includes realized and unrealized
gains, dividends, interest and crypto rewards. Quantities with no dated record
(crypto adjustments, coins bought before Shakepay, staking rewards, other
cash) are treated as held from the start so the series joins today's live
value without a jump; the last row is always the live value.
"""

import os
from datetime import date, timedelta

import pandas as pd
import streamlit as st

import assets
import history
from sources import metals, shakepay, ws_export

FX_SYMBOL = "CAD=X"  # USD -> CAD
CLASSES = [assets.CLASS_STOCKS, assets.CLASS_CRYPTO, assets.CLASS_CASH, assets.CLASS_METALS]
COIN_PAIRS = {"BTC": "BTC-CAD", "ETH": "ETH-CAD"}
COIN_IDS = {"BTC": "crypto:bitcoin", "ETH": "crypto:ethereum"}
METAL_FUTURES = {"gold": "GC=F", "silver": "SI=F"}
# How much daily history the trend stats need (52-week high, 1-year change).
STATS_LOOKBACK_DAYS = 400
PERIOD_DAYS = {"1M": 30, "3M": 91, "6M": 182, "1Y": 365}


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except (OSError, TypeError):
        return 0.0


def _dir_signature(directory):
    if not directory or not os.path.isdir(directory):
        return ()
    return tuple(sorted(
        (f, _mtime(os.path.join(directory, f)))
        for f in os.listdir(directory) if f.endswith(".csv")
    ))


def _is_cad_listing(symbol):
    return symbol.endswith(assets.CAD_SUFFIXES)


def qty_text(x):
    return f"{x:+.8f}".rstrip("0").rstrip(".")


# --- Dated records -> event tables (cached on file mtimes) ---
@st.cache_data(show_spinner=False)
def _ws_events(exports_dir, signature, overrides):
    """Merged Wealthsimple rows as three event tables (or None):
    shares (date, symbol, delta), cash (date, account_id, amount, deposit),
    trades (date, symbol, price_cad) - the last is a fallback price source."""
    exports, _ = ws_export.read_dir(exports_dir)
    if not exports:
        return None
    rows, _ = ws_export.merge(exports)
    symbols = ws_export.yahoo_symbols(rows, dict(overrides))
    shares, cash, trades = [], [], []
    for r in rows:
        day = pd.Timestamp(r["date"])
        if r["amount"] is not None:
            cash.append((day, r["account_id"], r["amount"], r["activity_type"] == "MoneyMovement"))
        if r["symbol"] and r["sub_type"] in ws_export.POSITION_SUB_TYPES and r["quantity"] is not None:
            sym, q = symbols[r["symbol"]], r["quantity"]
            if r["sub_type"] == "BUY":
                delta = abs(q)
            elif r["sub_type"] == "SELL":
                delta = -abs(q)
            else:  # SUBDIVISION: shares added at unchanged cost
                delta = q
            shares.append((day, sym, delta))
            if r["sub_type"] in ("BUY", "SELL") and r["amount"] and abs(q) > 0:
                trades.append((day, sym, abs(r["amount"]) / abs(q)))
    return {
        "shares": pd.DataFrame(shares, columns=["date", "symbol", "delta"]),
        "cash": pd.DataFrame(cash, columns=["date", "account_id", "amount", "deposit"]),
        "trades": pd.DataFrame(trades, columns=["date", "symbol", "price_cad"]),
    }


@st.cache_data(show_spinner=False)
def _shakepay_events(csv_path, mtime):
    """(coins: date, coin, delta), (deposits: date, amount) from the export.
    Sends go to your own wallets, so only other debits (a sell, a
    conversion) reduce holdings; buys are deposits, sell proceeds withdrawals."""
    coins = pd.DataFrame(columns=["date", "coin", "delta"])
    deposits = pd.DataFrame(columns=["date", "amount"])
    df = shakepay.load_export(csv_path)
    if df is None or df.empty:
        return coins, deposits
    day = df["Date"].dt.normalize()
    cred = df["Asset Credited"].isin(COIN_PAIRS)
    deb = df["Asset Debited"].isin(COIN_PAIRS) & (df["Type"] != "Send")
    coins = pd.concat([
        pd.DataFrame({"date": day[cred], "coin": df.loc[cred, "Asset Credited"],
                      "delta": df.loc[cred, "Amount Credited"]}),
        pd.DataFrame({"date": day[deb], "coin": df.loc[deb, "Asset Debited"],
                      "delta": -df.loc[deb, "Amount Debited"]}),
    ], ignore_index=True)
    buys = df["Type"] == "Buy"
    sells = (df["Type"] == "Sell") & (df["Asset Credited"] == "CAD")
    deposits = pd.concat([
        pd.DataFrame({"date": day[buys], "amount": df.loc[buys, "Book Cost"]}),
        pd.DataFrame({"date": day[sells], "amount": -df.loc[sells, "Amount Credited"]}),
    ], ignore_index=True)
    return coins, deposits


@st.cache_data(show_spinner=False)
def _metal_events(csv_path, mtime):
    """((date, metal, ounces, cost) per purchase, number of undated rows).
    Undated rows inherit the previous dated row's date."""
    df = metals.load_purchases(csv_path)
    if df is None or df.empty:
        return pd.DataFrame(columns=["date", "metal", "ounces", "cost"]), 0
    out = pd.DataFrame({
        "date": df["date"].ffill().bfill().dt.normalize(),
        "metal": df["metal"],
        "ounces": df["ounces"].fillna(0.0),
        "cost": df["total_cost_cad"].fillna(0.0),
    }).dropna(subset=["date"])
    return out, int(df["date"].isna().sum())


def _running(events, key, value, days):
    """Running total per key (one column each) on every calendar day."""
    if events is None or events.empty or len(days) == 0:
        return pd.DataFrame(index=days)
    pivot = events.pivot_table(index="date", columns=key, values=value, aggfunc="sum")
    pivot = pivot.reindex(pivot.index.union(days)).fillna(0.0).cumsum()
    return pivot.reindex(days)


def _total_through(events, value, day):
    if events is None or events.empty:
        return 0.0
    return float(events.loc[events["date"] <= day, value].sum())


# --- Inputs & prices ---
def _inputs(cfg, alist):
    """Event tables, the first record date, and the symbol universe/start for
    the one shared daily-close download."""
    ws = _ws_events(cfg["ws_exports_dir"], _dir_signature(cfg["ws_exports_dir"]),
                    tuple(sorted(cfg["symbol_overrides"].items())))
    sp_path, metals_path = cfg["shakepay_csv_path"], cfg["metals_purchases_csv_path"]
    sp_coins, sp_deposits = _shakepay_events(sp_path, _mtime(sp_path))
    metal_events, undated = _metal_events(metals_path, _mtime(metals_path))

    tables = [metal_events, sp_coins] + ([ws["cash"], ws["shares"]] if ws else [])
    starts = [t["date"].min() for t in tables if not t.empty]
    first_record = min(starts).date() if starts else None

    by_id = {a["id"]: a for a in alist}
    symbols = {FX_SYMBOL}
    if ws:
        symbols.update(ws["shares"]["symbol"].unique())
    symbols.update(COIN_PAIRS[c] for c in sp_coins["coin"].unique())
    symbols.update(COIN_PAIRS[c] for c, aid in COIN_IDS.items() if (by_id.get(aid) or {}).get("quantity"))
    symbols.update(METAL_FUTURES[m] for m in metal_events["metal"].unique() if m in METAL_FUTURES)
    symbols.update(a["history_symbol"] for a in alist if a["history_symbol"])

    today = date.today()
    stats_start = today - timedelta(days=STATS_LOOKBACK_DAYS)
    start = min(first_record, stats_start) if first_record else stats_start
    return {
        "ws": ws, "sp_coins": sp_coins, "sp_deposits": sp_deposits,
        "metal_events": metal_events, "undated_metals": undated,
        "first_record": first_record, "symbols": tuple(sorted(symbols)),
        "start": start.isoformat(), "today": today,
    }


def daily_closes(cfg, alist):
    """(closes, inputs): shared daily closes (listing currency) for everything
    the portfolio views value or chart, in one cached batch download."""
    inp = _inputs(cfg, alist)
    return history.get_daily_closes(inp["symbols"], inp["start"]), inp


def _price_frame(closes, days, symbols):
    """Calendar-day prices: the last close carries over weekends/holidays and
    the first close carries back before a symbol's first trading day."""
    cols = [s for s in symbols if s in closes.columns]
    if not cols or len(days) == 0:
        return pd.DataFrame(index=days)
    px = closes[cols]
    return px.reindex(px.index.union(days)).ffill().reindex(days).bfill()


# --- Timeline ---
def timeline(cfg, state, alist, usd_cad, closes=None, inp=None):
    """(DataFrame, notes). Columns: date, one per asset class, value,
    deposits, earnings; one row per day from the first record, the last row
    being today's live value. (None, notes) without dated records."""
    if closes is None or inp is None:
        closes, inp = daily_closes(cfg, alist)
    if inp["first_record"] is None:
        return None, ["No dated records yet: import a Wealthsimple or Shakepay export, or log a metals purchase."]
    notes = []
    today = pd.Timestamp(inp["today"])
    days = pd.date_range(pd.Timestamp(inp["first_record"]), today - pd.Timedelta(days=1), freq="D")
    held = assets.held(alist)
    by_id = {a["id"]: a for a in held}
    px = _price_frame(closes, days, inp["symbols"])
    fx = px[FX_SYMBOL] if FX_SYMBOL in px else pd.Series(usd_cad or 1.0, index=days)

    frame = pd.DataFrame(0.0, index=days, columns=CLASSES)
    deposits = pd.Series(0.0, index=days)
    deposits_today = 0.0

    # Stocks/ETFs and Wealthsimple cash
    ws = inp["ws"]
    if ws:
        shares = _running(ws["shares"], "symbol", "delta", days).clip(lower=0.0)
        trade_px = None
        if not ws["trades"].empty:
            last_trade = ws["trades"].groupby(["date", "symbol"])["price_cad"].last().unstack()
            trade_px = last_trade.reindex(last_trade.index.union(days)).ffill().reindex(days)
        unpriced = []
        for sym in shares.columns:
            price = None
            if sym in px:
                price = px[sym] if _is_cad_listing(sym) else px[sym] * fx
            if trade_px is not None and sym in trade_px:
                if price is None:
                    unpriced.append(sym)
                    price = trade_px[sym]
                else:
                    price = price.fillna(trade_px[sym])
            if price is not None:
                frame[assets.CLASS_STOCKS] += (shares[sym] * price).fillna(0.0)
        if unpriced:
            notes.append(
                "No Yahoo price history for " + ", ".join(sorted(unpriced))
                + ": valued at your own trade prices between trades."
            )
        tracked = set(assets.tracked_cash_account_ids(cfg, state))
        cash_ev = ws["cash"][ws["cash"]["account_id"].isin(tracked)]
        frame[assets.CLASS_CASH] += _running(cash_ev, "account_id", "amount", days).sum(axis=1)
        dep_ev = cash_ev[cash_ev["deposit"]]
        deposits += _running(dep_ev.assign(k="ws"), "k", "amount", days).sum(axis=1)
        deposits_today += _total_through(dep_ev, "amount", today)

    # Crypto: the Shakepay record plus whatever today's balance holds beyond it
    coins = _running(inp["sp_coins"], "coin", "delta", days)
    recorded = inp["sp_coins"].groupby("coin")["delta"].sum()
    for coin, aid in COIN_IDS.items():
        a = by_id.get(aid)
        if a is None:
            continue
        adj_qty = (a["extra"].get("adjustment") or {}).get("quantity", 0.0)
        live_qty = a["quantity"] or 0.0
        residual = adj_qty if a["extra"].get("fetch_failed") else live_qty - float(recorded.get(coin, 0.0))
        qty = (coins[coin] if coin in coins else pd.Series(0.0, index=days)) + residual
        pair = COIN_PAIRS[coin]
        price = px[pair] if pair in px else pd.Series(a["price_cad"] or 0.0, index=days)
        frame[assets.CLASS_CRYPTO] += (qty.clip(lower=0.0) * price).fillna(0.0)
        if abs(residual) * (a["price_cad"] or 0) >= 1:
            notes.append(
                f"{qty_text(residual)} {coin} beyond the Shakepay record (coins from "
                "elsewhere, staking rewards, fees) is counted from the start."
            )
    other = sum(a["value_cad"] for a in held if a["kind"] == "crypto" and a["id"] not in COIN_IDS.values())
    if other:
        frame[assets.CLASS_CRYPTO] += other
        notes.append("Other coins (crypto adjustments) are held at today's value across the history.")
    deposits += _running(inp["sp_deposits"].assign(k="sp"), "k", "amount", days).sum(axis=1)
    deposits_today += _total_through(inp["sp_deposits"], "amount", today)
    adj_cost = sum((a["extra"].get("adjustment") or {}).get("cost_cad", 0.0) for a in held if a["kind"] == "crypto")
    deposits += adj_cost
    deposits_today += adj_cost

    # Metals
    me = inp["metal_events"]
    oz = _running(me, "metal", "ounces", days)
    for metal in oz.columns:
        fut = METAL_FUTURES.get(metal)
        if fut in px:
            price = px[fut] * fx
        else:
            price = pd.Series((by_id.get(f"metal:{metal}") or {}).get("price_cad") or 0.0, index=days)
        frame[assets.CLASS_METALS] += (oz[metal] * price).fillna(0.0)
    deposits += _running(me.assign(k="m"), "k", "cost", days).sum(axis=1)
    deposits_today += _total_through(me, "cost", today)
    if inp["undated_metals"]:
        notes.append(
            f"{inp['undated_metals']} undated metals purchase(s) are placed right after "
            "the previous dated purchase."
        )

    # Other (manual) cash has no dates, so it is constant.
    cash_asset = by_id.get("cash") or {"extra": {}}
    manual = sum(a["balance_cad"] for a in cash_asset["extra"].get("accounts") or [] if not a.get("as_of"))
    if manual:
        frame[assets.CLASS_CASH] += manual
        deposits += manual
        deposits_today += manual
        notes.append("'Other cash' has no dates, so it is counted across the whole history.")

    frame["deposits"] = deposits
    live = {cls: sum(a["value_cad"] for a in held if a["asset_class"] == cls) for cls in CLASSES}
    live["deposits"] = deposits_today
    frame = pd.concat([frame, pd.DataFrame([live], index=[today])]).fillna(0.0)
    frame["value"] = frame[CLASSES].sum(axis=1)
    frame["earnings"] = frame["value"] - frame["deposits"]
    frame.index.name = "date"
    return frame.reset_index(), notes


def period_slice(df, period):
    """Rows of a timeline inside a period key (1M/3M/6M/YTD/1Y/All)."""
    if df is None or df.empty or period == "All":
        return df
    end = df["date"].max()
    if period == "YTD":
        start = pd.Timestamp(end.year, 1, 1)
    else:
        start = end - pd.Timedelta(days=PERIOD_DAYS[period])
    out = df[df["date"] >= start]
    return out if len(out) >= 2 else df.tail(2)


def period_summary(df):
    """Change between the first and last row of a (sliced) timeline."""
    first, last = df.iloc[0], df.iloc[-1]
    value_change = last["value"] - first["value"]
    deposits_change = last["deposits"] - first["deposits"]
    earnings = value_change - deposits_change
    # Simple Modified-Dietz-style return: gain over the starting value plus
    # half the money added during the period.
    base = first["value"] + deposits_change / 2
    return {
        "start": first["date"], "end": last["date"],
        "value_change": value_change, "deposits": deposits_change, "earnings": earnings,
        "return_pct": earnings / base * 100 if base > 0 else None,
    }


# --- Per-asset trend stats ---
def _trend(series):
    s = series.dropna()
    s = s[s > 0]
    if len(s) < 2:
        return None
    last_day, last = s.index[-1], float(s.iloc[-1])

    def change(days):
        ref = s[s.index <= last_day - pd.Timedelta(days=days)]
        return (last / float(ref.iloc[-1]) - 1) * 100 if len(ref) else None

    year = s[s.index > last_day - pd.Timedelta(days=365)]
    high, low = float(year.max()), float(year.min())
    before_year = s[s.index < pd.Timestamp(last_day.year, 1, 1)]
    return {
        "last": last,
        "chg_1w": change(7), "chg_1m": change(30), "chg_3m": change(91), "chg_1y": change(365),
        "chg_ytd": (last / float(before_year.iloc[-1]) - 1) * 100 if len(before_year) else None,
        "high_52w": high, "low_52w": low,
        "from_high_pct": (last / high - 1) * 100 if high else None,
        # Position in the 52-week range: 0 = at the low, 1 = at the high.
        "range_pos": (last - low) / (high - low) if high > low else None,
        "spark": [round(float(v), 6) for v in s[s.index > last_day - pd.Timedelta(days=91)]],
    }


def trends(closes, symbols):
    """{symbol: trend stats} for the symbols that have daily closes."""
    if closes is None or closes.empty:
        return {}
    out = {}
    for sym in dict.fromkeys(symbols):
        if sym and sym in closes.columns:
            t = _trend(closes[sym])
            if t:
                out[sym] = t
    return out


def asset_trends(closes, alist):
    """{asset id: trend stats} via each asset's history symbol."""
    by_symbol = trends(closes, [a["history_symbol"] for a in alist])
    return {a["id"]: by_symbol[a["history_symbol"]] for a in alist if a["history_symbol"] in by_symbol}
