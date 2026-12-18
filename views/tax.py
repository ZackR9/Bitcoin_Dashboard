from datetime import date

import pandas as pd
import streamlit as st

import assets
import config
import store
import ui
from ui import cad, cad_signed

INCLUSION_RATE = 0.5

cfg = config.load()
data = assets.build(cfg)
alist = data["assets"]

ui.page_header(
    "Tax",
    f"Capital property (crypto and metals) for the {date.today().year} tax year, Canada. "
    "Informational only; confirm with a tax professional.",
)

# --- Capital property (crypto + metals) ---
taxable = [
    a for a in assets.held(alist)
    if a["asset_class"] in (assets.CLASS_CRYPTO, assets.CLASS_METALS) and (a["quantity"] or 0) > 0
]
known = [a for a in taxable if a["cost_cad"] is not None]
acb = sum(a["cost_cad"] for a in known)
fmv = sum(a["value_cad"] for a in known)
unrealized = fmv - acb

card = {"border": True, "height": "stretch"}
k = st.columns(4)
k[0].metric("Adjusted cost base", cad(acb), **card,
            help="What you paid, including fees; gifts at their market value when received.")
k[1].metric("Market value", cad(fmv), **card)
k[2].metric("Unrealized gain" if unrealized >= 0 else "Unrealized loss",
            ui.gain_text(cad_signed(unrealized), unrealized), **card)
k[3].metric(
    "Taxable if all sold today", cad(max(unrealized, 0) * INCLUSION_RATE), **card,
    help=f"{INCLUSION_RATE:.0%} of the net capital gain (gains minus losses in the same year) "
         "is added to income. A net capital loss isn't deductible from other income, but can "
         "offset capital gains of the previous 3 years or any later year. Nothing is taxed "
         "until you sell or otherwise dispose of the asset.",
)

excluded = [a for a in taxable if a["cost_cad"] is None]
failed = [a["name"] for a in excluded if a["extra"].get("fetch_failed")]
unknown = [a["name"] for a in excluded if not a["extra"].get("fetch_failed")]
if failed:
    st.warning(
        "Left out because an on-chain balance lookup failed: " + ", ".join(failed)
        + ". Try Refresh now in the sidebar in a minute.", icon=":material/warning:",
    )
if unknown:
    st.warning(
        "Left out (cost basis unknown): " + ", ".join(unknown)
        + ". Add the cost via Manage data → Crypto adjustments or the metals log.",
        icon=":material/warning:",
    )

if known:
    with st.container(border=True):
        st.subheader("Per asset")
        rows = []
        for a in known:
            gain = a["value_cad"] - a["cost_cad"]
            q = a["quantity"] or 0
            rows.append({
                "asset": a["name"], "quantity": q, "unit": a["unit"],
                "acb": a["cost_cad"], "acb_unit": a["cost_cad"] / q if q else None,
                "fmv": a["value_cad"], "gain": gain,
                "taxable": max(gain, 0) * INCLUSION_RATE,
            })
        st.dataframe(
            ui.style_table(pd.DataFrame(rows), signed=["gain"], money=["gain"]),
            hide_index=True, width="stretch",
            column_config={
                "asset": "Asset",
                "quantity": st.column_config.NumberColumn("Quantity", format="%.6f"),
                "unit": "Unit",
                "acb": st.column_config.NumberColumn("ACB", format="dollar"),
                "acb_unit": st.column_config.NumberColumn("ACB per unit", format="dollar"),
                "fmv": st.column_config.NumberColumn("Market value", format="dollar"),
                "gain": st.column_config.NumberColumn("Gain / loss"),
                "taxable": st.column_config.NumberColumn(
                    "Taxable if sold alone", format="dollar",
                    help="Selling several assets in one year nets their gains and losses first.",
                ),
            },
        )
        missing = sum(a["extra"].get("missing_cost_rows") or 0 for a in known if a["kind"] == "metal")
        if missing:
            st.caption(
                f":orange[:material/warning:] {missing} metals purchase(s) have no recorded cost, "
                "so ACB is understated and the gain overstated until you fill them in."
            )

st.info(
    "Stocks/ETFs are left out: gains inside a TFSA are tax-free, and FHSA gains are "
    "tax-free when withdrawn for a qualifying first home purchase.",
    icon=":material/shield:",
)

# --- Buy ledger ---
with st.container(border=True):
    st.subheader("Recorded buys")
    st.caption("Time-stamped price evidence, written by 'Record a buy' on an asset's page.")
    tx = store.load_transactions()
    if tx.empty:
        st.caption(
            "No buys recorded yet. Record each purchase as you make it to lock in "
            "date, price and quantity."
        )
    else:
        st.dataframe(tx, width="stretch", hide_index=True)

with st.expander("Notes"):
    st.markdown(
        "- **Crypto bought outside Shakepay** (e.g. before you used it) needs its cost added "
        "via Manage data → Crypto adjustments, or its ACB is understated.\n"
        "- **Crypto-to-crypto trades and spending crypto** are dispositions too, not just "
        "sales for cash.\n"
        "- **Superficial loss rule:** a loss is denied if you (or an affiliated person) buy the "
        "same property within 30 days before or after the sale.\n"
        "- **Average cost:** ACB per unit is averaged across all purchases of identical "
        "property, which is how this page computes it."
    )
