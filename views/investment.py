from datetime import date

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
from sources import metals as metals_source
from sources import wealthsimple
from ui import cad, cad_signed, sign_pct

cfg = config.load()
data = assets.build(cfg)
alist, state, usd_cad = data["assets"], data["state"], data["usd_cad"]

if not alist:
    st.info("No assets yet. Import your exports on Manage data.", icon=":material/upload:")
    st.stop()

# --- Selection (table clicks set session state; ?asset= deep-links) ---
ids = [a["id"] for a in alist]
by_id = {a["id"]: a for a in alist}


def label(aid):
    a = by_id[aid]
    parts = [a["symbol"] or a["name"]]
    if a["name"] and a["name"] != a["symbol"]:
        parts.append(a["name"])
    if a["account"]:
        parts.append(a["account"])
    if a["watch_only"]:
        parts.append("watching")
    return " · ".join(str(p) for p in parts)


preselect = st.session_state.get("selected_asset") or st.query_params.get("asset")
nav = st.container(horizontal=True, vertical_alignment="center")
asset_held = preselect in by_id and not by_id[preselect]["watch_only"]
nav.page_link(
    "views/holdings.py" if asset_held or preselect not in by_id else "views/watchlist.py",
    label="Holdings" if asset_held or preselect not in by_id else "Watchlist",
    icon=":material/arrow_back:",
)
choice = nav.selectbox(
    "Investment", ids, index=ids.index(preselect) if preselect in ids else 0,
    format_func=label, label_visibility="collapsed", width=420,
)
st.session_state["selected_asset"] = choice
st.query_params["asset"] = choice
asset = by_id[choice]
kind, held = asset["kind"], not asset["watch_only"]

# --- Header ---
st.title(asset["name"] + (f" · {asset['account']}" if asset["account"] else ""))
badges = st.container(horizontal=True)
badges.badge(asset["symbol"] or asset["name"], color="gray")
badges.badge(asset["asset_class"], color={
    assets.CLASS_STOCKS: "blue", assets.CLASS_CRYPTO: "orange",
    assets.CLASS_CASH: "green", assets.CLASS_METALS: "yellow",
}.get(asset["asset_class"], "gray"))
if asset["extra"].get("sector"):
    badges.badge(asset["extra"]["sector"], color="gray")
if not held:
    badges.badge("Watching", icon=":material/visibility:", color="violet")

closes, _ = performance.daily_closes(cfg, alist)
trend = performance.asset_trends(closes, [asset]).get(asset["id"]) or {}


def trend_text(key):
    """A trend figure as markdown: changes green/red by sign; the distance
    below the 52-week high red only once it counts as a dip."""
    v = trend.get(key)
    if key == "from_high_pct":
        return ui.tinted(sign_pct(v, 1), planner.high_tone(v))
    return ui.gain_text(sign_pct(v, 1), v)

# --- Key figures ---
qty = asset["quantity"] or 0
card = {"border": True, "height": "stretch"}
if kind == "cash":
    m = st.columns(2)
    m[0].metric("Balance", cad(asset["value_cad"]), **card)
    m[1].metric("Accounts", len(asset["extra"].get("accounts") or []), **card)
else:
    m = st.columns(4)
    m[0].metric(
        "Price (CAD)", cad(asset["price_cad"]) if asset["price_cad"] is not None else "—",
        delta=sign_pct(asset["change_day_pct"]) if asset["change_day_pct"] is not None else None,
        delta_description="24h" if kind == "crypto" else "today", **card,
        help=(f"US${asset['price_usd']:,.2f}" if asset["price_usd"] is not None else None),
    )
    if held:
        avg = asset["cost_cad"] / qty if asset["cost_cad"] is not None and qty > 0 else None
        m[1].metric(
            "Market value", cad(asset["value_cad"]),
            delta=ui.money_delta(asset["change_day_cad"]), delta_description="today", **card,
        )
        m[2].metric(
            f"Average cost / {asset['unit'].rstrip('s') if asset['unit'] else 'unit'}",
            cad(avg) if avg is not None else "—", **card,
            help=f"Book cost {cad(asset['cost_cad'])} for {ui.qty(qty)} {asset['unit']}."
            if asset["cost_cad"] is not None else "Cost basis unknown.",
        )
        if asset["cost_cad"] is not None and asset["cost_cad"] > 0:
            pnl = asset["value_cad"] - asset["cost_cad"]
            m[3].metric("Unrealized gain", ui.gain_text(cad_signed(pnl), pnl),
                        delta=sign_pct(pnl / asset["cost_cad"] * 100),
                        delta_description="on book cost", **card)
        else:
            m[3].metric("Unrealized gain", "—", **card, help="Cost basis unknown, so excluded from gain totals.")
    else:
        m[1].metric("1 month", trend_text("chg_1m"), **card)
        m[2].metric("1 year", trend_text("chg_1y"), **card)
        m[3].metric("vs 52-week high", trend_text("from_high_pct"), **card)

# --- Chart ---
if kind != "cash":
    with st.container(border=True):
        period = st.segmented_control(
            "Period", list(history.PERIODS), default="1Y", key="detail_period",
            label_visibility="collapsed",
        ) or "1Y"
        ref = ref_label = None
        avg_cad = asset["cost_cad"] / qty if held and asset["cost_cad"] and qty > 0 else None
        if kind == "crypto":
            hist = history.get_crypto_history(asset["extra"]["coin_id"], period, asset["history_symbol"])
            note = "Prices in CAD."
            if avg_cad:
                ref, ref_label = avg_cad, f"Your average cost {cad(avg_cad)}"
        elif kind == "metal":
            fut = asset["extra"]["futures_symbol"]
            hist = history.get_stock_history(fut, period)
            note = f"Prices in USD per oz ({fut} futures, which track spot closely)."
            if avg_cad and usd_cad:
                ref, ref_label = avg_cad / usd_cad, f"Your average cost ≈ US${avg_cad / usd_cad:,.2f}"
                note += " Your average cost is converted at today's exchange rate."
        else:
            hist = history.get_stock_history(asset["symbol"], period)
            currency = asset["extra"].get("currency") or ""
            note = f"Prices in {currency or 'the listing currency'}."
            if avg_cad:
                if currency == "USD" and usd_cad:
                    ref, ref_label = avg_cad / usd_cad, f"Your average cost ≈ US${avg_cad / usd_cad:,.2f}"
                    note += " Your average cost is converted at today's exchange rate."
                elif currency == "CAD":
                    ref, ref_label = avg_cad, f"Your average cost {cad(avg_cad)}"
        if hist is None or hist.empty:
            st.info("No price history available.")
        else:
            st.altair_chart(ui.price_chart(hist, ref, ref_label), width="stretch")
            st.caption(note)
        if trend:
            t = st.container(horizontal=True, gap="large")
            for lbl, key in (("1 week", "chg_1w"), ("1 month", "chg_1m"), ("3 months", "chg_3m"),
                             ("Year to date", "chg_ytd"), ("1 year", "chg_1y"), ("vs 52w high", "from_high_pct")):
                t.metric(lbl, trend_text(key), width="content")

# --- About ---
if kind == "stock":
    with st.expander("About this investment"):
        info = prices.get_stock_info(asset["symbol"])
        if not info:
            st.info("No details available.")
        else:
            st.markdown(f"**{info.get('longName') or info.get('shortName') or asset['symbol']}**")
            facts = {
                "Type": info.get("quoteType"),
                "Exchange": info.get("exchange"),
                "Sector": info.get("sector"),
                "Industry": info.get("industry"),
                "Fund family": info.get("fundFamily"),
                "Category": info.get("category"),
                "Currency": info.get("currency"),
                "Market cap": f"{info['marketCap']:,.0f}" if info.get("marketCap") else None,
                "Fund size (net assets)": f"{info['totalAssets']:,.0f}" if info.get("totalAssets") else None,
                "Fee (MER)": f"{info['netExpenseRatio']:.2f}%" if info.get("netExpenseRatio") is not None else None,
                "P/E (trailing)": f"{info['trailingPE']:.2f}" if info.get("trailingPE") else None,
                "Dividend yield": f"{info['dividendYield']:.2f}%" if info.get("dividendYield") else None,
                "52-week range": (
                    f"{info['fiftyTwoWeekLow']:,.2f} – {info['fiftyTwoWeekHigh']:,.2f}"
                    if info.get("fiftyTwoWeekLow") and info.get("fiftyTwoWeekHigh") else None
                ),
            }
            st.dataframe(
                pd.DataFrame([{"Fact": k, "Value": str(v)} for k, v in facts.items() if v]),
                hide_index=True, width="stretch",
            )
            if info.get("longBusinessSummary"):
                st.caption(info["longBusinessSummary"])
elif kind == "crypto":
    with st.expander("About this investment"):
        info = prices.get_coin_info(asset["extra"]["coin_id"])
        if not info:
            st.info("No details available.")
        else:
            st.markdown(f"**{info.get('name')} ({info.get('symbol')})**")
            changes = {"7-day change": info.get("change_7d_pct"), "30-day change": info.get("change_30d_pct")}
            facts = {
                "Market cap rank": f"#{info['rank']}" if info.get("rank") else None,
                "Market cap": cad(info["market_cap_cad"]) if info.get("market_cap_cad") else None,
                "All-time high": cad(info["ath_cad"]) if info.get("ath_cad") else None,
                **{k: sign_pct(v) if v is not None else None for k, v in changes.items()},
            }
            fact_df = pd.DataFrame([{"Fact": k, "Value": v} for k, v in facts.items() if v],
                                   columns=["Fact", "Value"])
            st.dataframe(
                ui.style_table(fact_df, tones={"Value": [ui.sign_tone(changes.get(k)) for k in fact_df["Fact"]]}),
                hide_index=True, width="stretch",
            )
            if info.get("description"):
                st.caption(info["description"][:1500])

# --- Your position ---
if held:
    with st.container(border=True):
        st.subheader("Your position")
        if kind == "cash":
            accounts = asset["extra"].get("accounts") or []
            if accounts:
                st.dataframe(
                    pd.DataFrame(accounts), hide_index=True, width="stretch",
                    column_config={
                        "account": "Account",
                        "account_id": None,
                        "balance_cad": st.column_config.NumberColumn("Balance", format="dollar"),
                        "as_of": "As of",
                    },
                )
            for s in asset["extra"].get("stale") or []:
                st.caption(
                    f":orange[:material/warning:] Excluded: {s['account']}, last seen in an export "
                    f"dated {s['as_of']} ({cad(s['balance_cad'])}). See Manage data → Cash."
                )
        else:
            p = st.columns(3)
            p[0].metric(f"Quantity ({asset['unit']})", ui.qty(qty, 8))
            p[1].metric("Book cost", cad(asset["cost_cad"]) if asset["cost_cad"] is not None else "—")
            total_value = sum(a["value_cad"] for a in assets.held(alist))
            p[2].metric("Share of portfolio", f"{asset['value_cad'] / total_value * 100:.1f}%" if total_value else "—")

        if kind == "metal" and asset["extra"].get("missing_cost_rows"):
            st.warning(
                f"{asset['extra']['missing_cost_rows']} purchase row(s) have no cost, so book "
                "cost and ACB are understated. Fill them in on Manage data → Metals.",
                icon=":material/warning:",
            )
        if kind == "crypto":
            extra = asset["extra"]
            parts = []
            if extra.get("onchain") is not None:
                parts.append(f"on-chain {extra['onchain']:.8f} ({extra.get('addresses', 0)} addresses)")
            if extra.get("steth") is not None:
                parts.append(f"Lido stETH {extra['steth']:.8f} (grows with staking rewards)")
            if extra.get("on_shakepay"):
                parts.append(f"still on Shakepay {extra['on_shakepay']:.8f}")
            adj = extra.get("adjustment") or {}
            if adj.get("quantity"):
                parts.append(f"manual adjustment {adj['quantity']:.8f}")
            if parts:
                st.caption("Quantity breakdown: " + " · ".join(parts))
            if extra.get("fetch_failed"):
                st.warning("Some on-chain balance lookups failed, so the quantity may be incomplete "
                           "and gain is hidden until they succeed. Try Refresh now in the sidebar "
                           "in a minute.", icon=":material/warning:")
            elif extra.get("stale_since"):
                st.caption(
                    f":gray[:material/history:] The live balance lookup failed, so the on-chain "
                    f"quantity is the last good one, from {ui.friendly_time(extra['stale_since'])}."
                )

# --- Tax ---
if held and kind != "cash":
    with st.expander("Tax"):
        if asset["asset_class"] in (assets.CLASS_CRYPTO, assets.CLASS_METALS):
            st.write("Capital property: selling or otherwise disposing of it triggers a capital "
                     "gain or loss (50% of the gain is taxable).")
            if asset["cost_cad"] is not None:
                unrealized = asset["value_cad"] - asset["cost_cad"]
                if unrealized > 0:
                    st.markdown(f"**Unrealized gain:** {ui.tinted(cad(unrealized), 'green', True)} → "
                                f"{ui.md_escape(cad(unrealized * 0.5))} taxable if fully disposed of today.")
                else:
                    st.markdown(f"**Unrealized loss:** {ui.tinted(cad(abs(unrealized)), 'red', True)}")
        else:
            st.write("Held in a TFSA/FHSA: gains are tax-sheltered (FHSA when withdrawn for a "
                     "qualifying home purchase), so there's nothing to track for capital gains.")
        tx = store.load_transactions()
        mine = tx[tx["symbol"] == asset["symbol"]] if not tx.empty else tx
        if not mine.empty:
            st.write("**Recorded buys for this asset**")
            st.dataframe(mine, width="stretch", hide_index=True)

# --- Record a buy / watchlist ---
if kind != "cash":
    with st.expander("Record a buy", icon=":material/add_shopping_cart:"):
        st.caption(
            "Adds a time-stamped row to the transactions ledger (your tax record) and "
            "updates your holdings so the dashboard reflects the purchase."
        )
        with st.form("buy_form", border=False):
            b1, b2, b3 = st.columns(3)
            buy_date = b1.date_input("Date", value=date.today())
            buy_qty = b2.number_input(f"Quantity ({asset['unit']})", min_value=0.0, format="%.8f")
            buy_price = b3.number_input(
                "Price per unit (CAD)", min_value=0.0,
                value=float(asset["price_cad"] or 0), format="%.4f",
            )
            b4, b5 = st.columns(2)
            buy_account = b4.text_input(
                "Account", value=asset["account"] or ("Ledger" if kind == "crypto" else ""),
            )
            buy_note = b5.text_input("Note (e.g. dealer/exchange)", value="")
            submitted = st.form_submit_button("Record buy", type="primary")

        if submitted:
            if buy_qty <= 0 or buy_price <= 0:
                st.error("Quantity and price must both be greater than zero.")
            else:
                total = buy_qty * buy_price
                store.append_transaction({
                    "date": buy_date.isoformat(),
                    "asset_class": asset["asset_class"],
                    "symbol": asset["symbol"],
                    "quantity": buy_qty,
                    "price_cad": buy_price,
                    "total_cad": total,
                    "account": buy_account,
                    "note": buy_note,
                })
                if kind == "stock":
                    holdings = wealthsimple.load_holdings(cfg["stocks_holdings_csv_path"])
                    if holdings is None:
                        holdings = pd.DataFrame(columns=wealthsimple.HOLDINGS_COLUMNS)
                    account = buy_account or "UNKNOWN"
                    mask = (holdings["account"] == account) & (holdings["symbol"] == asset["symbol"])
                    if mask.any():
                        holdings.loc[mask, "shares"] += buy_qty
                        holdings.loc[mask, "book_cost_cad"] += total
                    else:
                        holdings = pd.concat([holdings, pd.DataFrame([{
                            "account": account, "symbol": asset["symbol"],
                            "shares": buy_qty, "book_cost_cad": total,
                        }])], ignore_index=True)
                    wealthsimple.save_holdings(holdings, cfg["stocks_holdings_csv_path"])
                elif kind == "metal":
                    purchases = metals_source.load_purchases(cfg["metals_purchases_csv_path"])
                    if purchases is None:
                        purchases = pd.DataFrame(columns=metals_source.PURCHASE_COLUMNS)
                    purchases = pd.concat([purchases, pd.DataFrame([{
                        "date": buy_date.isoformat(), "metal": asset["name"].lower(),
                        "ounces": buy_qty, "total_cost_cad": total,
                        "source": buy_note or "manual",
                    }])], ignore_index=True)
                    metals_source.save_purchases(purchases, cfg["metals_purchases_csv_path"])
                elif kind == "crypto":
                    # On-chain stays authoritative; the adjustment covers coins not
                    # yet in tracked addresses (e.g. still on Shakepay).
                    st_state = store.load_state()
                    adj = st_state["crypto_adjustments"].setdefault(
                        asset["extra"]["coin_id"], {"quantity": 0.0, "cost_cad": 0.0}
                    )
                    adj["quantity"] = adj.get("quantity", 0) + buy_qty
                    adj["cost_cad"] = adj.get("cost_cad", 0) + total
                    store.save_state(st_state)
                st.toast(f"Recorded a buy of {ui.qty(buy_qty)} {asset['unit']} at {cad(buy_price)}.",
                         icon=":material/check:")
                st.rerun()

if not held:
    entry = next((w for w in state["watchlist"]
                  if (w["kind"] == "stock" and w["symbol"].strip().upper() == asset["symbol"])
                  or (w["kind"] == "crypto" and w["symbol"].strip().lower() == asset["extra"].get("coin_id"))), None)
    if entry and st.button("Remove from watchlist", icon=":material/visibility_off:"):
        state["watchlist"] = [w for w in state["watchlist"] if w != entry]
        store.save_state(state)
        st.session_state.pop("selected_asset", None)
        st.switch_page("views/watchlist.py")
