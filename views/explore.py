import pandas as pd
import streamlit as st

import assets
import config
import history
import planner
import prices
import store
import ui
from sources import wealthsimple
from ui import cad, sign_pct

cfg = config.load()
state = store.load_state()

ui.page_header(
    "Explore",
    "Look up any stock, ETF, fund or coin, browse today's biggest movers, and add what "
    "you like to your watchlist.",
)

SEEN = "explore_seen"    # {table key: selected rows} so a preview opens only on a new pick
TOAST = "explore_toast"  # message to show after the rerun that closes the dialog

if msg := st.session_state.pop(TOAST, None):
    st.toast(msg, icon=":material/check:")


# --- Helpers ---
def compact(n):
    for div, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M")):
        if abs(n) >= div:
            return f"{n / div:,.1f}{suffix}"
    return f"{n:,.0f}"


def vs_high_text(from_high_pct):
    """'-12.3%', red once it's far enough below the 52-week high to be a dip."""
    return ui.tinted(sign_pct(from_high_pct, 1), planner.high_tone(from_high_pct))


def known_asset_id(kind, ident):
    """Asset-page id if this is already held or watched, else None."""
    if kind == "crypto":
        known = (set(prices.CORE_COINS) | set(state["crypto_adjustments"])
                 | {w["symbol"] for w in state["watchlist"] if w["kind"] == "crypto"})
        return f"crypto:{ident}" if ident in known else None
    sym = ident.upper()
    holdings = wealthsimple.load_holdings(cfg["stocks_holdings_csv_path"])
    if holdings is not None and not holdings.empty:
        rows = holdings[holdings["symbol"] == sym]
        if not rows.empty:
            return f"stock:{rows.iloc[0]['account']}:{sym}"
    if {"symbol": sym, "kind": "stock"} in state["watchlist"]:
        return f"watch:stock:{sym}"
    return None


def pickable_table(df, key, kind, id_col, column_config, signed=()):
    """Selectable table (signed columns green/red); returns (kind, id, name)
    when a row is newly picked."""
    event = st.dataframe(
        ui.style_table(df, signed=signed, strong=["symbol"]), hide_index=True, width="stretch", on_select="rerun",
        selection_mode="single-row", key=key, column_config=column_config,
        height=ui.table_height(len(df)),
    )
    rows = tuple(event.selection.rows)
    seen = st.session_state.setdefault(SEEN, {})
    if seen.get(key) == rows:
        return None
    seen[key] = rows
    if not rows:
        return None
    row = df.iloc[rows[0]]
    return kind, row[id_col], row.get("name")


def render_preview(kind, ident):
    if kind == "stock":
        info = prices.get_stock_info(ident)
        quote = prices.get_stock_quotes((ident,)).get(ident) or {}
        currency = quote.get("currency") or info.get("currency") or ""
        badges = st.container(horizontal=True)
        badges.badge(ident, color="gray")
        if info.get("quoteType"):
            badges.badge(info["quoteType"].title().replace("Etf", "ETF").replace("Mutualfund", "Fund"), color="blue")
        if info.get("sector") or info.get("category"):
            badges.badge(info.get("sector") or info.get("category"), color="gray")
        price = quote.get("price")
        hi52, lo52 = info.get("fiftyTwoWeekHigh"), info.get("fiftyTwoWeekLow")
        cards = [
            (f"Price ({currency})", f"{price:,.2f}" if price else "—", {
                "delta": sign_pct(assets.pct(price, quote.get("previous_close"))) if price else None,
                "delta_description": "today"}),
            ("vs 52-week high", vs_high_text(assets.pct(price, hi52)) if price and hi52 else "—", {
                "help": f"52-week range {lo52:,.2f} – {hi52:,.2f} {currency}." if hi52 and lo52 else None}),
        ]
        if info.get("marketCap"):
            cards.append(("Market cap", f"{compact(info['marketCap'])} {currency}", {}))
        elif info.get("totalAssets"):
            cards.append(("Fund size", f"{compact(info['totalAssets'])} {currency}", {"help": "Net assets."}))
        if info.get("netExpenseRatio") is not None:
            cards.append(("Fee (MER)", f"{info['netExpenseRatio']:.2f}%", {"help": "Yearly management expense ratio."}))
        cards.append(("Dividend yield", f"{info['dividendYield']:.2f}%" if info.get("dividendYield") else "—", {}))
        for col, (label, value, kw) in zip(st.columns(len(cards)), cards):
            col.metric(label, value, border=True, height="stretch", **kw)
        period = st.segmented_control(
            "Period", list(history.PERIODS), default="1Y", key="explore_period",
            label_visibility="collapsed",
        ) or "1Y"
        hist = history.get_stock_history(ident, period)
        chart_note = f"Prices in {currency or 'the listing currency'}."
    else:
        market = prices.get_crypto_markets((ident,)).get(ident) or {}
        info = prices.get_coin_info(ident)
        symbol = market.get("symbol") or info.get("symbol") or ident
        badges = st.container(horizontal=True)
        badges.badge(symbol, color="gray")
        badges.badge("Crypto", color="orange")
        if market.get("rank"):
            badges.badge(f"Rank #{market['rank']}", color="gray")
        m = st.columns(4)
        m[0].metric("Price (CAD)", cad(market.get("price_cad")) if market.get("price_cad") else "—",
                    delta=sign_pct(market.get("chg_24h")) if market.get("chg_24h") is not None else None,
                    delta_description="24h", border=True, height="stretch")
        m[1].metric("30 days", ui.gain_text(sign_pct(market.get("chg_30d")), market.get("chg_30d")),
                    border=True, height="stretch")
        m[2].metric("1 year", ui.gain_text(sign_pct(market.get("chg_1y")), market.get("chg_1y")),
                    border=True, height="stretch")
        m[3].metric("Market cap", f"${compact(market['market_cap_cad'])}" if market.get("market_cap_cad") else "—",
                    border=True, height="stretch")
        period = st.segmented_control(
            "Period", list(history.PERIODS), default="1Y", key="explore_period",
            label_visibility="collapsed",
        ) or "1Y"
        hist = history.get_crypto_history(ident, period, f"{symbol}-CAD")
        chart_note = "Prices in CAD."

    if hist is None or hist.empty:
        st.caption("No price history available.")
    else:
        st.altair_chart(ui.price_chart(hist), width="stretch")
        st.caption(chart_note)

    summary = info.get("longBusinessSummary") or info.get("description")
    if summary:
        with st.expander("About"):
            st.write(summary[:1500] + ("…" if len(summary) > 1500 else ""))

    entry = {"symbol": ident.upper() if kind == "stock" else ident, "kind": kind}
    asset_id = known_asset_id(kind, ident)
    actions = st.container(horizontal=True, vertical_alignment="center")
    if asset_id:
        held = not asset_id.startswith("watch:") and entry not in state["watchlist"]
        actions.badge("In your portfolio" if held else "On your watchlist", icon=":material/check:", color="green")
        if actions.button("Open full page", icon=":material/open_in_new:"):
            ui.open_asset(asset_id)
    elif actions.button("Add to watchlist", type="primary", icon=":material/add:"):
        state["watchlist"].append(entry)
        store.save_state(state)
        st.session_state[TOAST] = f"Added {entry['symbol']} to your watchlist."
        st.rerun()


# --- Search ---
query = st.text_input(
    "Search", value=st.query_params.get("q", ""),
    placeholder="Company, ticker, ETF or coin, e.g. Shopify, VFV, solana",
    key="explore_query", label_visibility="collapsed", icon=":material/search:",
)
picks = []
if query.strip():
    st.query_params["q"] = query.strip()
    found = prices.search(query.strip())
    st.markdown("**Stocks, ETFs & funds**")
    if found["securities"]:
        picks.append(pickable_table(
            pd.DataFrame(found["securities"]), "search_sec", "stock", "symbol",
            {"symbol": "Symbol", "name": "Name", "type": "Type", "exchange": "Exchange"},
        ))
    else:
        st.caption("No matches.")
    st.markdown("**Crypto**")
    if found["crypto"]:
        picks.append(pickable_table(
            pd.DataFrame(found["crypto"]), "search_crypto", "crypto", "id",
            {"id": None, "symbol": "Symbol", "name": "Name",
             "rank": st.column_config.NumberColumn("Market cap rank", format="#%d")},
        ))
    else:
        st.caption("No matches.")
    st.caption("Select a result to see its chart and details.")
elif "q" in st.query_params:
    del st.query_params["q"]

# --- Market movers ---
with st.container(border=True):
    st.subheader("Market movers")
    tab_names = list(prices.SCREENS.values()) + ["Trending crypto"]
    # Lazy tabs: only the open one fetches its list.
    tabs = st.tabs(tab_names, key="explore_tabs", on_change="rerun")
    for tab, (screen, label) in zip(tabs, prices.SCREENS.items()):
        if not tab.open:
            continue
        with tab:
            rows = prices.get_screen(screen)
            if not rows:
                st.caption("Not available right now.")
                continue
            picks.append(pickable_table(
                pd.DataFrame(rows), f"screen_{screen}", "stock", "symbol",
                {
                    "symbol": "Symbol",
                    "name": "Name",
                    "price": st.column_config.NumberColumn("Price", format="%.2f"),
                    "currency": "Cur.",
                    "change_pct": st.column_config.NumberColumn("Change", format="%+.2f%%"),
                    "market_cap": st.column_config.NumberColumn("Market cap", format="compact"),
                    "volume": st.column_config.NumberColumn("Volume", format="compact"),
                },
                signed=["change_pct"],
            ))
            st.caption("US-listed stocks, from Yahoo Finance's screeners. Select a row to preview.")
    if tabs[-1].open:
        trending = prices.get_trending_coins()
        with tabs[-1]:
            if not trending:
                st.caption("Not available right now.")
            else:
                picks.append(pickable_table(
                    pd.DataFrame(trending), "screen_trending", "crypto", "id",
                    {
                        "id": None, "symbol": "Symbol", "name": "Name",
                        "rank": st.column_config.NumberColumn("Market cap rank", format="#%d"),
                        "chg_24h": st.column_config.NumberColumn("24h", format="%+.2f%%"),
                    },
                    signed=["chg_24h"],
                ))
                st.caption("Most-searched coins on CoinGecko in the last 24 hours. Select a row to preview.")

# --- Preview (a dialog, so it opens where you are instead of at the page bottom) ---
picked = next((p for p in picks if p), None)
if picked:
    kind, ident, name = picked
    st.dialog(str(name or ident), width="large")(render_preview)(kind, ident)
