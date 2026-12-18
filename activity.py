"""Every buy and sell across asset classes, from the dated records on file.

Sources (each row keeps which one it came from):
- Wealthsimple exports: Trade BUY/SELL and share splits (CorporateAction
  SUBDIVISION). CAD amounts are the net cash of the trade, so US-listed buys
  include the FX conversion; price = amount / shares.
- Shakepay export: Buy, Sell, Reward (free sats) and Send (a transfer to your
  own wallet, not a sale). Prices are the CAD actually paid per coin.
- Metals log: one Buy per purchase; undated rows keep a blank date.
- The "Record a buy" ledger (transactions.csv): only rows no source above
  already has. Metals buys are always in the metals log too, and a stock or
  Shakepay buy shows up in the next export, so a ledger row is dropped when a
  source row has the same symbol and quantity (within 1%) within a week.
"""

import os

import pandas as pd
import streamlit as st

import assets
import store
from sources import metals, shakepay, ws_export

TYPES = ["Buy", "Sell", "Reward", "Transfer", "Split"]
SOURCE_WS, SOURCE_SP, SOURCE_METALS, SOURCE_LEDGER = (
    "Wealthsimple", "Shakepay", "Metals log", "Recorded buy",
)
COLUMNS = ["date", "type", "asset_class", "symbol", "name", "account", "quantity",
           "amount_cad", "price_cad", "source", "note", "order"]
COIN_IDS = {"BTC": "bitcoin", "ETH": "ethereum"}
MATCH_DAYS = 7
MATCH_QTY = 0.01


def _mtime(path):
    try:
        return os.path.getmtime(path)
    except (OSError, TypeError):
        return 0.0


def _dir_signature(directory):
    if not directory or not os.path.isdir(directory):
        return ()
    return tuple(sorted(
        (f, _mtime(os.path.join(directory, f))) for f in os.listdir(directory) if f.endswith(".csv")
    ))


def _empty():
    return pd.DataFrame(columns=COLUMNS)


# --- Per source ---
def _ws_rows(exports_dir, overrides):
    exports, _ = ws_export.read_dir(exports_dir) if exports_dir and os.path.isdir(exports_dir) else ([], [])
    if not exports:
        return _empty()
    rows, _ = ws_export.merge(exports)
    symbols = ws_export.yahoo_symbols(rows, overrides)
    labels = ws_export.account_labels(rows)
    out = []
    for i, r in enumerate(rows):
        if not r["symbol"] or r["sub_type"] not in ws_export.POSITION_SUB_TYPES or r["quantity"] is None:
            continue
        kind = {"BUY": "Buy", "SELL": "Sell"}.get(r["sub_type"], "Split")
        # "VFV - Vanguard Investments Canada Inc. - S&P 500 Index ETF: Bought ..."
        name = r["description"].split(":")[0].split(" - ")[-1].strip() or None
        out.append({
            "date": pd.Timestamp(r["date"]), "type": kind, "asset_class": assets.CLASS_STOCKS,
            "symbol": symbols[r["symbol"]], "name": name, "account": labels[r["account_id"]],
            "quantity": abs(r["quantity"]) if kind != "Split" else r["quantity"],
            "amount_cad": abs(r["amount"]) if kind != "Split" and r["amount"] is not None else None,
            "source": SOURCE_WS, "note": "", "order": i,
        })
    return pd.DataFrame(out, columns=COLUMNS)


def _shakepay_rows(csv_path):
    df = shakepay.load_export(csv_path)
    if df is None or df.empty:
        return _empty()
    out = []
    for i, rec in enumerate(df.to_dict("records")):
        t = str(rec.get("Type") or "")
        credited, debited = rec.get("Asset Credited"), rec.get("Asset Debited")
        value, spot = rec.get("Market Value"), rec.get("Spot Rate")
        if t == "Buy" and credited in COIN_IDS:
            kind, coin, qty, amount = "Buy", credited, rec["Amount Credited"], rec["Book Cost"]
        elif t == "Reward" and credited in COIN_IDS:
            kind, coin, qty, amount = "Reward", credited, rec["Amount Credited"], value
        elif t == "Sell" and debited in COIN_IDS:
            kind, coin, qty, amount = "Sell", debited, rec["Amount Debited"], rec["Amount Credited"]
        elif t == "Send" and debited in COIN_IDS:
            kind, coin, qty, amount = "Transfer", debited, rec["Amount Debited"], value
        else:
            continue
        amount = pd.to_numeric(amount, errors="coerce")
        # Rewards are fractions of a cent, so amount / quantity is mostly
        # rounding: rewards and transfers use the spot rate instead.
        price = pd.to_numeric(spot, errors="coerce") if kind in ("Reward", "Transfer") else None
        out.append({
            "date": rec["Date"], "type": kind, "asset_class": assets.CLASS_CRYPTO,
            "symbol": coin, "name": None, "account": "Shakepay",
            "quantity": float(qty or 0), "amount_cad": None if pd.isna(amount) else float(amount),
            "price_cad": None if price is None or pd.isna(price) else float(price), "source": SOURCE_SP, "note": "To your own wallet" if kind == "Transfer" else "",
            "order": i,
        })
    return pd.DataFrame(out, columns=COLUMNS)


def _metal_rows(csv_path):
    df = metals.load_purchases(csv_path)
    if df is None or df.empty:
        return _empty()
    items = df["item"] if "item" in df else pd.Series([""] * len(df))
    return pd.DataFrame({
        "date": df["date"], "type": "Buy", "asset_class": assets.CLASS_METALS,
        "symbol": df["metal"].map(lambda m: assets.METAL_API_SYMBOLS.get(m, m)),
        "name": df["metal"].str.title(), "account": "Physical",
        "quantity": df["ounces"], "amount_cad": df["total_cost_cad"],
        "source": SOURCE_METALS, "note": items.fillna("").astype(str),
        "order": range(len(df)),
    }, columns=COLUMNS)


def _ledger_rows(sources):
    tx = store.load_transactions()
    if tx.empty:
        return _empty()
    out = []
    for i, r in tx.iterrows():
        day = pd.to_datetime(r.get("date"), errors="coerce")
        sym, qty = str(r.get("symbol") or ""), pd.to_numeric(r.get("quantity"), errors="coerce")
        if pd.isna(qty) or not sym:
            continue
        same = sources[(sources["symbol"] == sym) & (sources["type"] == "Buy")]
        if pd.notna(day) and not same.empty:
            near = (same["date"].dt.normalize() - day).abs() <= pd.Timedelta(days=MATCH_DAYS)
            close = (same["quantity"] - qty).abs() <= abs(qty) * MATCH_QTY
            if (near & close).any():
                continue
        out.append({
            "date": day, "type": "Buy", "asset_class": r.get("asset_class"), "symbol": sym,
            "name": None, "account": r.get("account") if pd.notna(r.get("account")) else "",
            "quantity": float(qty), "amount_cad": pd.to_numeric(r.get("total_cad"), errors="coerce"),
            "source": SOURCE_LEDGER, "note": r.get("note") if pd.notna(r.get("note")) else "",
            "order": i,
        })
    return pd.DataFrame(out, columns=COLUMNS)


@st.cache_data(show_spinner=False)
def _load(exports_dir, ws_sig, overrides, sp_path, sp_mtime, metals_path, metals_mtime, ledger_mtime):
    """All rows, newest first (file signatures are only cache keys)."""
    frames = [_ws_rows(exports_dir, dict(overrides)), _shakepay_rows(sp_path), _metal_rows(metals_path)]
    frames = [f for f in frames if not f.empty]
    sources = pd.concat(frames, ignore_index=True) if frames else _empty()
    sources["date"] = pd.to_datetime(sources["date"])
    ledger = _ledger_rows(sources)
    df = pd.concat([f for f in (sources, ledger) if not f.empty], ignore_index=True) if not ledger.empty else sources
    df["date"] = pd.to_datetime(df["date"])
    for col in ("quantity", "amount_cad", "price_cad"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.sort_values(["date", "source", "order"], ascending=False, na_position="last")
    return df.drop(columns="order").reset_index(drop=True)


# --- Public ---
def transactions(cfg, alist):
    """DataFrame: date, type, asset_class, symbol, name, account, quantity,
    amount_cad, price_cad, source, note, asset_id (None when the position is
    no longer held). Newest first; undated rows last."""
    ex_dir, sp, mp = cfg["ws_exports_dir"], cfg["shakepay_csv_path"], cfg["metals_purchases_csv_path"]
    df = _load(
        ex_dir, _dir_signature(ex_dir), tuple(sorted(cfg["symbol_overrides"].items())),
        sp, _mtime(sp), mp, _mtime(mp), _mtime(store.TRANSACTIONS_PATH),
    ).copy()
    if df.empty:
        return df.assign(asset_id=None)

    names, ids = {}, {}
    for a in alist:
        if a["kind"] == "cash" or not a["symbol"]:
            continue
        names.setdefault(a["symbol"], a["name"])
        if not a["watch_only"]:
            ids.setdefault(a["symbol"], a["id"])
            if a["kind"] == "stock":
                ids[(a["account"], a["symbol"])] = a["id"]
    df["name"] = [names.get(s) or n or s for s, n in zip(df["symbol"], df["name"])]
    df["asset_id"] = [ids.get((acct, s)) or ids.get(s) for acct, s in zip(df["account"], df["symbol"])]
    q = df["quantity"].where(df["quantity"].abs() > 0)
    df["price_cad"] = df["price_cad"].fillna(df["amount_cad"] / q)
    return df


def _all_or_nothing(s):
    """Sum, or NaN if any part is unknown (a partial total would mislead)."""
    return s.sum() if s.notna().all() else float("nan")


def combine_same_day(df):
    """One row per day, type, asset, account and source: summed quantity and
    amount, quantity-weighted average price, count = trades combined.
    Undated rows stay separate (nothing says they share a day)."""
    if df.empty:
        return df.assign(count=[])
    key = ["day", "type", "asset_class", "symbol", "name", "account", "source"]
    work = df.assign(day=df["date"].dt.normalize().astype(object), count=1,
                     paid=df["price_cad"] * df["quantity"])
    undated = work["date"].isna()
    work.loc[undated, "day"] = [f"undated-{i}" for i in work.index[undated]]
    out = work.groupby(key, dropna=False, sort=False).agg(
        date=("date", "max"), quantity=("quantity", "sum"),
        amount_cad=("amount_cad", _all_or_nothing), paid=("paid", _all_or_nothing),
        count=("count", "sum"),
        note=("note", lambda s: "; ".join(dict.fromkeys(x for x in s if x))),
        asset_id=("asset_id", "first"),
    ).reset_index()
    out["price_cad"] = out["paid"] / out["quantity"].where(out["quantity"].abs() > 0)
    out = out.drop(columns=["day", "paid"])
    return out.sort_values("date", ascending=False, na_position="last").reset_index(drop=True)
