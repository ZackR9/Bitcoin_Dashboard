"""Unified asset model: one record per investment across all classes.

Every view consumes the records built here; portfolio.summarize consumes them
via to_classes(). Keeps the existing conventions: fail-soft (missing data ->
None), cost_cad=None means "valued but excluded from P&L".
"""

import streamlit as st

import prices
import store
from sources import bitcoin, ethereum, metals, shakepay, wealthsimple

CLASS_CRYPTO = "Crypto"
CLASS_STOCKS = "Stocks/ETFs"
CLASS_METALS = "Metals"
CLASS_CASH = "Cash"

COIN_META = {
    "bitcoin": {"symbol": "BTC", "name": "Bitcoin", "yahoo": "BTC-CAD"},
    "ethereum": {"symbol": "ETH", "name": "Ethereum (incl. stETH)", "yahoo": "ETH-CAD"},
}
METAL_API_SYMBOLS = {"gold": "XAU", "silver": "XAG"}
CAD_SUFFIXES = (".TO", ".V", ".NE", ".CN")


def pct(new, old):
    """Percent change from old to new; None when either side is unknown/zero."""
    if new is None or old is None or old == 0:
        return None
    return (new - old) / old * 100


def _asset(**kw):
    base = {
        "id": None, "name": None, "symbol": None, "asset_class": None,
        "kind": None,  # stock | crypto | metal | cash
        "account": None, "quantity": None, "unit": None, "cost_cad": None,
        "price_cad": None, "price_usd": None, "value_cad": 0.0,
        "change_intraday_pct": None, "change_overnight_pct": None,
        "change_24h_pct": None,
        # Change vs the previous close (24h for crypto) and what it means in
        # CAD for the position: feeds the portfolio's "today" figure.
        "change_day_pct": None, "change_day_cad": None,
        # Yahoo symbol for daily-close history (trend stats, sparklines).
        "history_symbol": None,
        "watch_only": False, "extra": {},
    }
    base.update(kw)
    return base


def _day_change(a):
    """Fill change_day_cad from change_day_pct for held, priced assets."""
    p = a["change_day_pct"]
    if p is not None and a["value_cad"] and not a["watch_only"] and p > -100:
        a["change_day_cad"] = a["value_cad"] - a["value_cad"] / (1 + p / 100)
    return a


# --- Crypto ---
def crypto_addresses(cfg):
    """(btc_addresses, eth_addresses): config.json extras plus every address
    the Shakepay export shows coins being sent to, deduplicated."""
    sent = shakepay.get_withdrawal_addresses(cfg["shakepay_csv_path"])
    btc = tuple(dict.fromkeys(list(cfg["btc_addresses"]) + sent["btc"]))
    eth = {}
    for addr in ([cfg["eth_address"]] if cfg["eth_address"] else []) + sent["eth"]:
        eth.setdefault(addr.lower(), addr)  # ETH addresses are case-insensitive
    return btc, tuple(eth.values())


def _build_crypto(cfg, state, out):
    adjustments = state["crypto_adjustments"]
    watch_ids = [
        w["symbol"].strip().lower() for w in state["watchlist"] if w["kind"] == "crypto"
    ]
    coin_ids = tuple(dict.fromkeys(
        list(prices.CORE_COINS) + list(adjustments) + watch_ids
    ))
    coin_prices = prices.get_crypto_prices(coin_ids) or {}

    sp_path = cfg["shakepay_csv_path"]
    btc_addresses, eth_addresses = crypto_addresses(cfg)
    btc_balance, btc_complete, btc_stale = bitcoin.get_balance(btc_addresses)
    eth_balance, steth_balance, eth_complete, eth_stale = ethereum.get_total_balances(eth_addresses)
    # Bought but not yet withdrawn: cost is already in the Shakepay basis, so
    # the coins must count too or P&L understates.
    btc_on_sp = shakepay.get_held_on_shakepay(sp_path, "BTC")
    eth_on_sp = shakepay.get_held_on_shakepay(sp_path, "ETH")
    btc_basis = shakepay.get_cost_basis(sp_path, "BTC")
    eth_basis = shakepay.get_cost_basis(sp_path, "ETH")

    def coin_price(coin_id):
        p = coin_prices.get(coin_id) or {}
        return p.get("cad"), p.get("usd"), p.get("cad_24h_change")

    def crypto_cost(source_basis, adj, fetch_failed):
        """Follows the existing convention: None (excluded from P&L) when the
        balance fetch failed or no basis source exists at all."""
        if fetch_failed or (source_basis is None and not adj):
            return None
        return (source_basis["cad_spent"] if source_basis else 0) + adj.get("cost_cad", 0)

    # BTC: on-chain across all addresses + still on Shakepay + manual adjustment.
    adj = adjustments.get("bitcoin", {})
    # An address with no live or cached balance leaves the total short: value
    # what we have, but keep the coin out of P&L (and history residuals)
    # rather than show a fake loss.
    fetch_failed = bool(btc_addresses) and not btc_complete
    qty = (btc_balance or 0) + btc_on_sp + adj.get("quantity", 0)
    cad_p, usd_p, chg = coin_price("bitcoin")
    out.append(_day_change(_asset(
        id="crypto:bitcoin", name="Bitcoin", symbol="BTC",
        asset_class=CLASS_CRYPTO, kind="crypto", quantity=qty, unit="BTC",
        cost_cad=crypto_cost(btc_basis, adj, fetch_failed),
        price_cad=cad_p, price_usd=usd_p, value_cad=qty * (cad_p or 0),
        change_24h_pct=chg, change_day_pct=chg, history_symbol="BTC-CAD",
        extra={"coin_id": "bitcoin", "onchain": btc_balance, "on_shakepay": btc_on_sp,
               "addresses": len(btc_addresses), "adjustment": adj,
               "basis": btc_basis, "fetch_failed": fetch_failed, "stale_since": btc_stale},
    )))

    # ETH: on-chain ETH + stETH (rebases, so balance includes staking rewards)
    # + still on Shakepay + manual adjustment. One row; breakdown kept in extra.
    adj = adjustments.get("ethereum", {})
    fetch_failed = bool(eth_addresses) and not eth_complete
    qty = (eth_balance or 0) + (steth_balance or 0) + eth_on_sp + adj.get("quantity", 0)
    eth_cad, eth_usd, eth_chg = coin_price("ethereum")
    steth_cad, _, _ = coin_price("staked-ether")
    value = (
        ((eth_balance or 0) + eth_on_sp + adj.get("quantity", 0)) * (eth_cad or 0)
        + (steth_balance or 0) * (steth_cad or eth_cad or 0)
    )
    out.append(_day_change(_asset(
        id="crypto:ethereum", name="Ethereum (incl. stETH)", symbol="ETH",
        asset_class=CLASS_CRYPTO, kind="crypto", quantity=qty, unit="ETH",
        cost_cad=crypto_cost(eth_basis, adj, fetch_failed),
        price_cad=eth_cad, price_usd=eth_usd, value_cad=value,
        change_24h_pct=eth_chg, change_day_pct=eth_chg, history_symbol="ETH-CAD",
        extra={"coin_id": "ethereum", "onchain": eth_balance, "steth": steth_balance,
               "on_shakepay": eth_on_sp, "addresses": len(eth_addresses),
               "steth_price_cad": steth_cad, "adjustment": adj, "basis": eth_basis,
               "fetch_failed": fetch_failed, "stale_since": eth_stale},
    )))

    # Other coins: held purely via manual adjustments, or watch-only.
    markets = prices.get_crypto_markets(tuple(c for c in coin_ids if c not in prices.CORE_COINS))
    for coin_id in coin_ids:
        if coin_id in prices.CORE_COINS:
            continue
        adj = adjustments.get(coin_id, {})
        qty = adj.get("quantity", 0)
        cad_p, usd_p, chg = coin_price(coin_id)
        meta = COIN_META.get(coin_id, {})
        market = markets.get(coin_id, {})
        symbol = meta.get("symbol") or market.get("symbol") or coin_id
        out.append(_day_change(_asset(
            id=f"crypto:{coin_id}",
            name=meta.get("name") or market.get("name") or coin_id.replace("-", " ").title(),
            symbol=symbol,
            asset_class=CLASS_CRYPTO, kind="crypto", quantity=qty, unit=symbol,
            cost_cad=adj.get("cost_cad") if adj else None,
            price_cad=cad_p, price_usd=usd_p, value_cad=qty * (cad_p or 0),
            change_24h_pct=chg, change_day_pct=chg, watch_only=not adj,
            history_symbol=f"{symbol}-CAD" if market.get("symbol") else None,
            extra={"coin_id": coin_id, "adjustment": adj, "market": market},
        )))


# --- Stocks/ETFs ---
def _build_stocks(cfg, state, usd_cad, out):
    holdings = wealthsimple.load_holdings(cfg["stocks_holdings_csv_path"])
    watch_syms = [
        w["symbol"].strip().upper() for w in state["watchlist"] if w["kind"] == "stock"
    ]
    held_syms = (
        list(holdings["symbol"]) if holdings is not None and not holdings.empty else []
    )
    symbols = tuple(dict.fromkeys(held_syms + watch_syms))
    if not symbols:
        return
    quotes = prices.get_stock_quotes(symbols)
    profiles = prices.get_stock_profiles(symbols)

    def in_cad(symbol, value):
        q = quotes.get(symbol)
        if value is None or q is None:
            return None
        if q["currency"] == "CAD":
            return value
        if q["currency"] == "USD" and usd_cad:
            return value * usd_cad
        st.warning(f"Unsupported quote currency {q['currency']} for {symbol}")
        return None

    def stock_asset(symbol, **kw):
        q = quotes.get(symbol) or {}
        profile = profiles.get(symbol) or {}
        price_cad = in_cad(symbol, q.get("price"))
        return _asset(
            symbol=symbol, name=profile.get("name") or symbol,
            asset_class=CLASS_STOCKS, kind="stock",
            unit="shares", price_cad=price_cad,
            price_usd=q.get("price") if q.get("currency") == "USD" else None,
            change_intraday_pct=pct(q.get("price"), q.get("open")),
            change_overnight_pct=pct(q.get("open"), q.get("previous_close")),
            change_day_pct=pct(q.get("price"), q.get("previous_close")),
            history_symbol=symbol,
            extra={"currency": q.get("currency"), "type": profile.get("type"),
                   "sector": profile.get("sector")},
            **kw,
        )

    if holdings is not None:
        for _, row in holdings.iterrows():
            a = stock_asset(
                row["symbol"],
                id=f"stock:{row['account']}:{row['symbol']}",
                account=row["account"], quantity=float(row["shares"]),
            )
            if a["price_cad"] is not None:
                a["value_cad"] = a["price_cad"] * a["quantity"]
                # Unpriced rows keep cost None so a failed quote isn't a fake loss.
                a["cost_cad"] = float(row["book_cost_cad"])
            out.append(_day_change(a))

    for sym in watch_syms:
        if sym in held_syms:
            continue
        out.append(stock_asset(sym, id=f"watch:stock:{sym}", quantity=0.0, watch_only=True))


# --- Metals ---
def _build_metals(cfg, usd_cad, out):
    purchases = metals.load_purchases(cfg["metals_purchases_csv_path"])
    if purchases is None or purchases.empty:
        return
    for metal_name, pos in metals.summarize(purchases).items():
        api_symbol = METAL_API_SYMBOLS.get(metal_name)
        spot_usd = prices.get_metal_spot_usd(api_symbol) if api_symbol else None
        spot_cad = spot_usd * usd_cad if spot_usd and usd_cad else None
        refs = prices.get_metal_futures_refs(api_symbol) if api_symbol else {}
        if spot_cad is None:
            st.warning(f"No spot price for '{metal_name}'; it is excluded from totals.")
        out.append(_day_change(_asset(
            id=f"metal:{metal_name}", name=metal_name.title(),
            symbol=api_symbol or metal_name, asset_class=CLASS_METALS, kind="metal",
            quantity=pos["ounces"], unit="oz",
            cost_cad=pos["cost_cad"] if spot_cad is not None else None,
            price_cad=spot_cad, price_usd=spot_usd,
            value_cad=pos["ounces"] * spot_cad if spot_cad is not None else 0,
            change_intraday_pct=pct(refs.get("last"), refs.get("open")),
            change_overnight_pct=pct(refs.get("open"), refs.get("previous_close")),
            change_day_pct=pct(refs.get("last"), refs.get("previous_close")),
            history_symbol=prices.METAL_FUTURES.get(api_symbol),
            extra={"futures_symbol": prices.METAL_FUTURES.get(api_symbol),
                   "avg_cost_per_oz": pos["avg_cost_per_oz"],
                   "missing_cost_rows": pos["missing_cost_rows"]},
        )))


# --- Cash ---
def tracked_cash_account_ids(cfg, state):
    """Wealthsimple account ids whose cash counts today: in the newest export
    and not marked closed/untracked."""
    closed = set(state.get("closed_cash_accounts") or [])
    ws = wealthsimple.load_cash(cfg["ws_cash_csv_path"])
    if ws is None:
        return ()
    return tuple(
        str(r["account_id"]) for _, r in ws.iterrows()
        if r["current"] and r.get("account_id") not in closed
    )


def cash_accounts(cfg, state):
    """(accounts, stale): current Wealthsimple cash per account (rebuilt from
    the exports) plus the manual 'other cash' figure; stale = accounts only
    seen in older exports, whose balances are therefore out of date. Accounts
    the user marked closed are left out of both."""
    accounts, stale = [], []
    closed = set(state.get("closed_cash_accounts") or [])
    ws = wealthsimple.load_cash(cfg["ws_cash_csv_path"])
    if ws is not None:
        for _, r in ws.iterrows():
            if r.get("account_id") in closed:
                continue
            row = {"account": r["account"], "account_id": r.get("account_id"),
                   "balance_cad": float(r["balance_cad"]), "as_of": r["as_of"]}
            if not r["current"]:
                stale.append(row)
            elif abs(row["balance_cad"]) >= 0.005:
                accounts.append(row)
    manual = state["cash_cad"] if state["cash_cad"] is not None else cfg["cash_cad"]
    if manual:
        accounts.append({"account": "Other (manual)", "balance_cad": float(manual), "as_of": None})
    return accounts, stale


def _build_cash(cfg, state, out):
    accounts, stale = cash_accounts(cfg, state)
    cash = sum(a["balance_cad"] for a in accounts)
    out.append(_asset(
        id="cash", name="Cash", symbol="CAD", asset_class=CLASS_CASH,
        kind="cash", quantity=cash, unit="CAD", cost_cad=cash, price_cad=1.0,
        value_cad=cash, change_day_pct=0.0, change_day_cad=0.0,
        extra={"accounts": accounts, "stale": stale},
    ))


def build(cfg):
    """All asset records plus the shared context the views need."""
    state = store.load_state()
    usd_cad = prices.get_usd_cad()
    out = []
    _build_crypto(cfg, state, out)
    _build_stocks(cfg, state, usd_cad, out)
    _build_metals(cfg, usd_cad, out)
    _build_cash(cfg, state, out)
    return {"assets": out, "state": state, "usd_cad": usd_cad}


def held(assets_list):
    return [a for a in assets_list if not a["watch_only"]]


def to_classes(assets_list):
    """Per-asset entries for portfolio.summarize (which aggregates allocation
    by class name); watch-only rows carry no value and are skipped."""
    return [
        {"name": a["asset_class"], "value_cad": a["value_cad"], "cost_cad": a["cost_cad"]}
        for a in assets_list if not a["watch_only"]
    ]


def by_account(assets_list):
    """[(where it's held, value_cad)] largest first: Wealthsimple accounts for
    stocks and cash, Ledger vs Shakepay for crypto, Physical for metals."""
    totals = {}

    def add(where, value):
        if value:
            totals[where] = totals.get(where, 0.0) + value

    for a in held(assets_list):
        if a["kind"] == "stock":
            add(a["account"] or "Wealthsimple", a["value_cad"])
        elif a["kind"] == "metal":
            add("Physical metals", a["value_cad"])
        elif a["kind"] == "cash":
            for acct in a["extra"].get("accounts") or []:
                add(acct["account"], acct["balance_cad"])
        elif a["kind"] == "crypto":
            q = a["quantity"] or 0
            on_sp = a["extra"].get("on_shakepay") or 0
            if q > 0 and on_sp:
                add("Shakepay", a["value_cad"] * on_sp / q)
                add("Ledger", a["value_cad"] * (q - on_sp) / q)
            else:
                add("Ledger" if a["extra"].get("onchain") else "Crypto (other)", a["value_cad"])
    return sorted(totals.items(), key=lambda kv: -kv[1])
