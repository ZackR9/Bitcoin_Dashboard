from datetime import date, timedelta

import pandas as pd
import streamlit as st

import assets
import config
import history
import performance
import planner
import prices
import store
import ui
from ui import sign_pct

cfg = config.load()
data = assets.build(cfg)
alist, state = data["assets"], data["state"]

ui.page_header("Watchlist", "Markets at a glance, and everything you're keeping an eye on.")

TOAST = "watch_toast"  # shown after the rerun that follows an add
if msg := st.session_state.pop(TOAST, None):
    st.toast(msg, icon=":material/check:")

# --- Market overview ---
# Crypto tiles reuse the portfolio's CoinGecko quote so "today" means the same
# rolling 24h everywhere (Yahoo's crypto "previous close" is 00:00 UTC).
TILE_ASSETS = {"BTC-CAD": "crypto:bitcoin"}
by_id = {a["id"]: a for a in alist}
tile_symbols = tuple(s for s, _, _ in prices.MARKET_TILES)
quotes = prices.get_stock_quotes(tile_symbols)
tile_closes = history.get_daily_closes(tile_symbols, (date.today() - timedelta(days=60)).isoformat())
tiles = st.columns(len(prices.MARKET_TILES))
for col, (sym, label, unit) in zip(tiles, prices.MARKET_TILES):
    q = quotes.get(sym)
    a = by_id.get(TILE_ASSETS.get(sym))
    if a and a["price_cad"]:
        price, change, basis = a["price_cad"], a["change_day_pct"], "24h change"
    elif q:
        price, change, basis = q["price"], assets.pct(q["price"], q.get("previous_close")), "change since the previous close"
    else:
        col.metric(label, "—", border=True, height="stretch")
        continue
    if unit == "rate":
        shown = f"{price:.4f}"
    elif unit == "pts":
        shown = f"{price:,.0f}"
    else:
        shown = ui.cad_compact(price) if price >= 10_000 else f"${price:,.0f}"
        if unit.startswith("USD"):
            label = f"{label} (US$)"
    spark = (
        list(tile_closes[sym].dropna().tail(30).round(4))
        if sym in tile_closes.columns else None
    )
    col.metric(
        label, shown, delta=sign_pct(change) if change is not None else None,
        delta_color="off" if unit == "rate" else "normal", border=True, height="stretch",
        chart_data=spark, chart_type="line",
        help=f"{sym} · {unit} · {basis}; line = last 30 trading days.",
    )

# --- Watchlist table ---
closes, _ = performance.daily_closes(cfg, alist)
trend_by_id = performance.asset_trends(closes, alist)

with st.container(border=True):
    head = st.container(horizontal=True, vertical_alignment="center")
    head.subheader("Watching", width="stretch")
    # Until something is on the watchlist, show holdings so the page is useful.
    include_held = head.toggle(
        "Include my holdings", value=not state["watchlist"], key="watch_include_held",
    )
    items = [a for a in alist if a["watch_only"] or (include_held and a["kind"] != "cash")]
    seen, rows = set(), []
    for a in items:
        key = (a["kind"], a["symbol"])
        if key in seen:  # one row per symbol even if held in two accounts
            continue
        seen.add(key)
        t = trend_by_id.get(a["id"]) or {}
        market = a["extra"].get("market") or {}
        rows.append({
            "id": a["id"],
            "symbol": a["symbol"],
            "name": a["name"],
            "kind": {"stock": "Stock/ETF", "crypto": "Crypto", "metal": "Metal"}.get(a["kind"], a["kind"]),
            "held": not a["watch_only"],
            "price_cad": a["price_cad"],
            "day_pct": a["change_day_pct"],
            "chg_1w": t.get("chg_1w", market.get("chg_7d")),
            "chg_1m": t.get("chg_1m", market.get("chg_30d")),
            "chg_ytd": t.get("chg_ytd"),
            "chg_1y": t.get("chg_1y", market.get("chg_1y")),
            "from_high": t.get("from_high_pct"),
            "trend": t.get("spark"),
        })
    if not rows:
        st.info(
            "Your watchlist is empty. Search for anything on Explore, or add a Yahoo symbol "
            "or CoinGecko id below.", icon=":material/visibility:",
        )
    else:
        df = pd.DataFrame(rows)
        styled = ui.style_table(
            df, signed=["day_pct", "chg_1w", "chg_1m", "chg_ytd", "chg_1y"], strong=["symbol"],
            tones={"from_high": [planner.high_tone(v) for v in df["from_high"]]},
        )
        event = st.dataframe(
            styled, hide_index=True, width="stretch", on_select="rerun",
            selection_mode="single-row", key="watch_table", height=ui.table_height(len(df)),
            column_config={
                "id": None,
                "symbol": st.column_config.TextColumn("Symbol", pinned=True),
                "name": st.column_config.TextColumn("Name", width=170),
                "kind": "Type",
                "held": None if not include_held else st.column_config.CheckboxColumn(
                    "Held", help="In your portfolio (otherwise watch-only)."),
                "price_cad": st.column_config.NumberColumn("Price (CAD)", format="dollar"),
                "day_pct": st.column_config.NumberColumn("Today", format="%+.2f%%"),
                "chg_1w": st.column_config.NumberColumn("1W", format="%+.1f%%"),
                "chg_1m": st.column_config.NumberColumn("1M", format="%+.1f%%"),
                "chg_ytd": st.column_config.NumberColumn("YTD", format="%+.1f%%"),
                "chg_1y": st.column_config.NumberColumn("1Y", format="%+.1f%%"),
                "from_high": st.column_config.NumberColumn(
                    "vs 52w high", format="%+.1f%%",
                    help=f"Red from {planner.DIP_FROM_HIGH:.0f}%, where Ideas counts it as a dip."),
                "trend": st.column_config.LineChartColumn("3 months", width="small"),
            },
        )
        if event.selection.rows:
            ui.open_asset(df.iloc[event.selection.rows[0]]["id"])
        st.caption(
            "Today = since the previous close (24h for crypto). Longer changes use daily "
            "closes in the listing currency. Select a row for the full view."
        )

# --- Add / remove ---
with st.container(border=True):
    st.subheader("Edit watchlist")
    st.page_link("views/explore.py", label="Search for something to add", icon=":material/search:")
    with st.form("watch_add", clear_on_submit=True, border=False):
        a1, a2, a3 = st.columns([3, 1.4, 1], vertical_alignment="bottom")
        symbol = a1.text_input(
            "Yahoo symbol or CoinGecko id", placeholder="e.g. VFV.TO, AAPL, solana",
        )
        kind = a2.selectbox("Type", ["stock", "crypto"], format_func=lambda k: "Stock/ETF" if k == "stock" else "Crypto")
        if a3.form_submit_button("Add", icon=":material/add:", width="stretch") and symbol.strip():
            entry = {
                "symbol": symbol.strip().upper() if kind == "stock" else symbol.strip().lower(),
                "kind": kind,
            }
            if entry not in state["watchlist"]:
                state["watchlist"].append(entry)
                store.save_state(state)
                st.session_state[TOAST] = f"Added {entry['symbol']} to your watchlist."
            st.rerun()
    if state["watchlist"]:
        labels = [f"{w['symbol']} ({'Stock/ETF' if w['kind'] == 'stock' else 'Crypto'})" for w in state["watchlist"]]
        r1, r2 = st.columns([4.4, 1], vertical_alignment="bottom")
        to_remove = r1.multiselect("Remove", labels, placeholder="Choose entries to remove")
        if r2.button("Remove", icon=":material/delete:", width="stretch", disabled=not to_remove):
            state["watchlist"] = [w for w, lbl in zip(state["watchlist"], labels) if lbl not in to_remove]
            store.save_state(state)
            st.rerun()
