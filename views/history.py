from datetime import date, timedelta

import pandas as pd
import streamlit as st

import activity
import assets
import config
import ui
from ui import cad

cfg = config.load()
data = assets.build(cfg)
alist = data["assets"]

ui.page_header(
    "History",
    "Every buy and sell across your accounts, newest first. Select a row to open that asset.",
)
tx = activity.transactions(cfg, alist)
if tx.empty:
    st.info("No transactions on file yet. Import your exports on Manage data.", icon=":material/upload:")
    st.stop()

# Text tone per type (always beside the word itself): money going in is blue
# like "under target" (where new money goes), sales orange, free coins green.
TYPE_TONES = {"Buy": "blue", "Sell": "orange", "Reward": "green", "Transfer": "gray", "Split": "gray"}
PERIOD_START = {
    "1M": lambda t: t - timedelta(days=30), "3M": lambda t: t - timedelta(days=91),
    "6M": lambda t: t - timedelta(days=182), "1Y": lambda t: t - timedelta(days=365),
    "YTD": lambda t: date(t.year, 1, 1), "All": lambda t: None,
}
UNITS = {assets.CLASS_STOCKS: "sh", assets.CLASS_METALS: "oz"}

# --- Filters ---
types_present = [t for t in activity.TYPES if t in set(tx["type"])]
classes_present = [c for c in ui.CLASS_ORDER if c in set(tx["asset_class"])]
bar = st.container(horizontal=True, gap="medium", vertical_alignment="bottom")
period = bar.segmented_control(
    "Period", list(PERIOD_START), default="1Y", key="hist_period",
) or "All"
kinds = bar.pills(
    "Type", types_present, selection_mode="multi", key="hist_types",
    default=[t for t in ("Buy", "Sell") if t in types_present],
)
classes = bar.pills(
    "Asset class", classes_present, selection_mode="multi", key="hist_classes",
    default=classes_present,
)
search = bar.text_input("Search", placeholder="Symbol, name or account", key="hist_search",
                        width=220).strip().lower()

start = PERIOD_START[period](date.today())
scope = tx[tx["asset_class"].isin(classes)]
if start is not None:
    scope = scope[scope["date"] >= pd.Timestamp(start)]  # undated rows only under All
if search:
    hay = scope["symbol"].str.lower() + " " + scope["name"].str.lower() + " " + scope["account"].str.lower()
    scope = scope[hay.str.contains(search, regex=False, na=False)]

# --- Totals (period, class and search apply; the type filter doesn't) ---
buys, sells, rewards = (scope[scope["type"] == t] for t in ("Buy", "Sell", "Reward"))
bought, sold = buys["amount_cad"].sum(), sells["amount_cad"].sum()
card = {"border": True, "height": "stretch"}
has_rewards = (tx["type"] == "Reward").any()
k = st.columns(4 if has_rewards else 3)
k[0].metric("Bought", cad(bought), delta=f"{len(buys):,} buys", delta_color="off", delta_arrow="off",
            **card, help="Total CAD paid, fees included.")
k[1].metric("Sold", cad(sold), delta=f"{len(sells):,} sells", delta_color="off", delta_arrow="off",
            **card, help="Total CAD received from sales.")
k[2].metric("Net bought", cad(bought - sold), **card, help="Bought minus sold.")
if has_rewards:
    k[3].metric("Rewards", cad(rewards["amount_cad"].sum()), delta=f"{len(rewards):,} rewards",
                delta_color="off", delta_arrow="off", **card,
                help="Free crypto (e.g. Shakepay's daily sats), valued when received.")
no_cost = int(buys["amount_cad"].isna().sum())
if no_cost:
    st.caption(f":orange[:material/warning:] {no_cost} buy(s) have no recorded cost, so they "
               "aren't in the totals. Fill them in on Manage data.")

# --- Money in and out per month ---
flows = scope[scope["type"].isin(["Buy", "Sell"]) & scope["date"].notna() & scope["amount_cad"].notna()]
if not flows.empty:
    with st.container(border=True):
        st.subheader("Bought and sold per month")
        monthly = (
            flows.assign(
                month=flows["date"].dt.to_period("M").dt.to_timestamp(),
                amount=flows["amount_cad"].where(flows["type"] == "Buy", -flows["amount_cad"]),
            # Grouped by side too: netting a month's buys against its sales
            # would hide both.
            ).groupby(["month", "asset_class", "type"], as_index=False)["amount"].sum()
        )
        left, right = st.columns([2.4, 1], gap="large")
        left.altair_chart(ui.flow_bars(monthly), width="stretch")
        left.caption("Purchases above the line, sales below.")
        by_class = buys.groupby("asset_class")["amount_cad"].sum()
        by_class = by_class[by_class > 0]
        with right:
            if by_class.sum() > 0:
                ui.legend_table([
                    {"color": ui.class_color(c), "label": c, "value": by_class[c],
                     "share": by_class[c] / by_class.sum()}
                    for c in sorted(by_class.index, key=ui.class_sort_key)
                ], value_label="Bought")

# --- Transactions ---
with st.container(border=True):
    head = st.container(horizontal=True, vertical_alignment="center")
    head.subheader("Transactions")
    combine = head.toggle(
        "Combine same-day trades", value=True, key="hist_combine",
        help="One row per asset, account and day: e.g. recurring Shakepay buys, or an order "
             "that filled in parts. Price becomes the average paid.",
    )
    rows = scope[scope["type"].isin(kinds or [])]
    if combine:
        rows = activity.combine_same_day(rows)
    rows = rows.reset_index(drop=True)
    if rows.empty:
        st.caption("Nothing matches these filters.")
        st.stop()

    table = pd.DataFrame({
        "date": rows["date"],
        "type": rows["type"],
        "symbol": rows["symbol"],
        "name": rows["name"],
        "asset_class": rows["asset_class"],
        "account": rows["account"],
        "quantity": [
            f"{ui.qty(q)} {UNITS.get(c, s)}" if pd.notna(q) else "—"
            for q, c, s in zip(rows["quantity"], rows["asset_class"], rows["symbol"])
        ],
        "price_cad": rows["price_cad"],
        "amount_cad": rows["amount_cad"],
        "count": rows["count"] if combine else 1,
        "source": rows["source"],
        "note": rows["note"],
        "asset_id": rows["asset_id"],
    })
    styled = ui.style_table(
        table, strong=["symbol"],
        tones={"type": [TYPE_TONES.get(t) for t in table["type"]]},
    ).map(lambda _: "font-weight: 600", subset=["type"])
    event = st.dataframe(
        styled, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
        key="hist_table", height=ui.table_height(len(table), max_rows=25),
        column_config={
            "date": st.column_config.DateColumn("Date", format="MMM D, YYYY"),
            "type": "Type",
            "symbol": st.column_config.TextColumn("Symbol", pinned=True),
            "name": st.column_config.TextColumn("Name", width=170),
            "asset_class": "Class",
            "account": "Account",
            "quantity": st.column_config.TextColumn("Quantity"),
            "price_cad": st.column_config.NumberColumn(
                "Price", format="dollar", help="CAD paid or received per unit, fees and FX included."),
            "amount_cad": st.column_config.NumberColumn(
                "Amount", format="dollar",
                help="CAD paid (buys), received (sells), or the value when received (rewards, transfers)."),
            "count": st.column_config.NumberColumn("Trades", help="Trades combined into this row.")
            if combine else None,
            "source": "Source",
            "note": "Note",
            "asset_id": None,
        },
    )
    foot = st.container(horizontal=True, vertical_alignment="center")
    n_trades = int(table["count"].sum()) if combine else len(table)
    foot.caption(f"{len(table):,} rows" + (f" · {n_trades:,} trades" if combine else ""))
    foot.download_button(
        "Download CSV", table.drop(columns="asset_id").to_csv(index=False),
        file_name=f"transactions-{date.today().isoformat()}.csv", mime="text/csv",
        icon=":material/download:", type="tertiary",
    )

    picked = event.selection.rows if event and event.selection else []
    if picked:
        asset_id = table.loc[picked[0], "asset_id"]
        if isinstance(asset_id, str) and asset_id:
            ui.open_asset(asset_id)
        else:
            st.caption("That position is no longer held, so it has no details page.")
