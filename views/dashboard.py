from datetime import date

import pandas as pd
import streamlit as st

import assets
import config
import performance
import planner
import portfolio
import ui
from ui import cad, cad_signed, sign_pct

cfg = config.load()
data = assets.build(cfg)
alist, state, usd_cad = data["assets"], data["state"], data["usd_cad"]
held = assets.held(alist)
summary = portfolio.summarize(assets.to_classes(alist))
total = summary["total_value_cad"] or 0.0

ui.page_header("Portfolio", f"{ui.friendly_date(date.today())} · all values in CAD")
if not cfg["config_found"]:
    st.info(
        "No config.json in the data folder yet: wallet addresses come from the "
        "Shakepay export, so this only matters for extra addresses or settings.",
        icon=":material/info:",
    )
if not held or total <= 0:
    st.info("No holdings yet. Import your exports on Manage data to get started.", icon=":material/upload:")
    st.page_link("views/data.py", label="Go to Manage data", icon=":material/database:")
    st.stop()

with st.spinner("Loading price history…"):
    closes, inputs = performance.daily_closes(cfg, alist)
    tl, notes = performance.timeline(cfg, state, alist, usd_cad, closes, inputs)
trend_by_id = performance.asset_trends(closes, alist)

# --- Headline numbers ---
day_change = sum(a["change_day_cad"] or 0.0 for a in held)
day_pct = day_change / (total - day_change) * 100 if total - day_change else None
deposits = float(tl.iloc[-1]["deposits"]) if tl is not None else None
earnings = total - deposits if deposits is not None else None
positions = [a for a in held if a["kind"] != "cash" and a["cost_cad"] is not None]
book = sum(a["cost_cad"] for a in positions)
unrealized = sum(a["value_cad"] - a["cost_cad"] for a in positions)

def last_30(column):
    return list(tl[column].tail(30).round(2)) if tl is not None else None


k1, k2, k3, k4 = st.columns(4)
k1.metric(
    "Portfolio value", cad(total), delta=ui.money_delta(day_change, day_pct),
    delta_description="today", border=True, height="stretch",
    chart_data=last_30("value"), chart_type="area",
    help="Everything you hold, valued now. The change is since the previous close "
         "(24h for crypto). Line: last 30 days.",
)
k2.metric(
    "All-time earnings", ui.gain_text(cad_signed(earnings), earnings) if earnings is not None else "—",
    delta=sign_pct(earnings / deposits * 100) if earnings is not None and deposits else None,
    delta_description="on net deposits", border=True, height="stretch",
    chart_data=last_30("earnings"), chart_type="area",
    help="Portfolio value minus net deposits: realized and unrealized gains, dividends, "
         "interest and crypto rewards, after any losses. Line: last 30 days.",
)
k3.metric(
    "Net deposits", cad(deposits) if deposits is not None else "—", border=True,
    height="stretch", chart_data=last_30("deposits"), chart_type="area",
    help="Money put in minus money taken out: Wealthsimple deposits/withdrawals on "
         "tracked accounts, CAD spent on Shakepay buys, metal purchases (gifts at their "
         "value). Line: last 30 days.",
)
k4.metric(
    "Unrealized gain", ui.gain_text(cad_signed(unrealized), unrealized),
    delta=sign_pct(unrealized / book * 100) if book else None,
    delta_description="on book cost", border=True, height="stretch",
    help="Current positions (excluding cash) versus what they cost. Excludes gains "
         "already realized by selling.",
)
if usd_cad:
    st.caption(f"≈ US${total / usd_cad:,.0f} at {usd_cad:.4f} CAD per USD")

# --- Performance ---
with st.container(border=True):
    st.subheader("Performance")
    if tl is None or len(tl) < 2:
        st.info(" ".join(notes) or "Not enough history yet.")
    else:
        controls = st.container(horizontal=True, gap="medium")
        view = controls.segmented_control(
            "View", ["Balance", "Earnings"], default="Balance", key="perf_view",
            label_visibility="collapsed",
        ) or "Balance"
        period = controls.segmented_control(
            "Period", ["1M", "3M", "6M", "YTD", "1Y", "All"], default="1Y", key="perf_period",
            label_visibility="collapsed",
        ) or "1Y"
        sliced = performance.period_slice(tl, period)
        s = performance.period_summary(sliced)
        p1, p2, p3 = st.columns(3)
        p1.metric(
            "Change in value", ui.gain_text(cad_signed(s["value_change"]), s["value_change"]),
            help=f"From {ui.friendly_date(s['start'])} to {ui.friendly_date(s['end'])}.",
        )
        p2.metric("Net deposits in period", cad_signed(s["deposits"]))
        p3.metric(
            "Earnings in period", ui.gain_text(cad_signed(s["earnings"]), s["earnings"]),
            delta=sign_pct(s["return_pct"]) if s["return_pct"] is not None else None,
            delta_description="return",
            help="Change in value minus money added. Return = earnings over the starting "
                 "value plus half the money added (a simple time-weighting).",
        )
        st.altair_chart(ui.history_chart(sliced, view), width="stretch")
        with st.expander("How this history is built"):
            st.caption(
                "Rebuilt from your records, not recorded day by day: Wealthsimple exports "
                "(shares, cash, deposits), the Shakepay export (coins and CAD spent) and the "
                "metals log, each valued at that day's closing prices (Yahoo; USD converted "
                "at that day's rate). Today's point is the live value. Earnings = value − "
                "net deposits."
            )
            for n in notes:
                st.caption(f"• {n}")
            table = sliced[["date", "value", "deposits", "earnings"]].iloc[::-1].reset_index(drop=True)
            st.dataframe(
                ui.style_table(table, signed=["earnings"]), hide_index=True, width="stretch", height=240,
                column_config={
                    "date": st.column_config.DateColumn("Date", format="MMM D, YYYY"),
                    "value": st.column_config.NumberColumn("Value", format="dollar"),
                    "deposits": st.column_config.NumberColumn("Net deposits", format="dollar"),
                    "earnings": st.column_config.NumberColumn("Earnings", format="dollar"),
                },
            )

# --- Allocation ---
targets = state.get("targets") or {}
with st.container(border=True):
    st.subheader("Allocation")
    group = st.segmented_control(
        "Group by", ["Asset class", "Holding", "Account"], default="Asset class",
        key="alloc_group", label_visibility="collapsed",
    ) or "Asset class"

    if group == "Asset class":
        drift = planner.drift_table(alist, targets if planner.targets_set(targets) else {})
        drift = drift[drift["value_cad"] > 0.005]
        rows = [
            {"color": ui.class_color(r.asset_class), "label": r.asset_class, "value": r.value_cad,
             "share": r.value_cad / total, "target": r.target_pct, "drift": r.drift_pts,
             "drift_tone": planner.drift_tone(r.drift_pts), "order": i}
            for i, r in enumerate(drift.itertuples())
        ]
        left, right = st.columns([1, 1.25], vertical_alignment="center")
        with left:
            ring = pd.DataFrame(rows)
            n_positions = sum(1 for a in held if a["kind"] != "cash" and a["value_cad"] > 0.005)
            st.altair_chart(
                ui.donut(ring, ui.cad_compact(total), f"{n_positions} positions + cash"),
                width="stretch",
            )
        with right:
            ui.legend_table(rows, show_target=planner.targets_set(targets))
            if not planner.targets_set(targets):
                st.page_link(
                    "views/plan.py", label="Set your target allocation",
                    icon=":material/balance:",
                )
    elif group == "Holding":
        items = sorted(
            ({"label": a["symbol"] if a["kind"] != "cash" else "Cash", "value": a["value_cad"],
              "asset_class": a["asset_class"]} for a in held if a["value_cad"] > 0.005),
            key=lambda r: -r["value"],
        )
        top, rest = items[:14], items[14:]
        if rest:
            top.append({"label": f"Other ({len(rest)})", "value": sum(r["value"] for r in rest),
                        "asset_class": "Other"})
        df = pd.DataFrame(top)
        df["share"] = df["value"] / total
        st.altair_chart(ui.ranked_bars(df), width="stretch")
    else:
        df = pd.DataFrame(assets.by_account(alist), columns=["label", "value"])
        df["share"] = df["value"] / total
        st.altair_chart(ui.ranked_bars(df, by_class=False), width="stretch")
        st.caption(
            "Crypto is split between your Ledger wallets and coins still on Shakepay; "
            "cash shows each tracked account."
        )

# --- Today & ideas ---
left, right = st.columns(2)
with left.container(border=True, height="stretch"):
    st.subheader("Today's movers")
    movers = [a for a in held if a["change_day_pct"] is not None and a["kind"] != "cash"]
    if not movers:
        st.caption("No price changes available yet.")
    else:
        movers.sort(key=lambda a: -abs(a["change_day_cad"] or 0))
        df = pd.DataFrame([
            {"id": a["id"], "symbol": a["symbol"], "name": a["name"],
             "day_pct": a["change_day_pct"], "day_cad": a["change_day_cad"]}
            for a in movers[:6]
        ])
        event = st.dataframe(
            ui.style_table(df, signed=["day_pct", "day_cad"], money=["day_cad"], strong=["symbol"]),
            hide_index=True, width="stretch", on_select="rerun",
            selection_mode="single-row", key="movers_table",
            column_config={
                "id": None,
                "symbol": "Symbol",
                "name": st.column_config.TextColumn("Name", width="medium"),
                "day_pct": st.column_config.NumberColumn("Change", format="%+.2f%%"),
                "day_cad": st.column_config.NumberColumn("Impact (CAD)"),
            },
        )
        if event.selection.rows:
            ui.open_asset(df.iloc[event.selection.rows[0]]["id"])
        st.caption("Largest moves by dollar impact on your portfolio. Select a row for details.")

with right.container(border=True, height="stretch"):
    st.subheader("Ideas")
    found = planner.ideas(alist, trend_by_id, targets)
    if not found:
        st.caption(
            "Nothing stands out: no holding is well below its recent prices"
            + (" and every class is near target." if planner.targets_set(targets) else ".")
        )
    for idea in found[:3]:
        st.markdown(f"{idea['badges']}  \n**{idea['title']}**  \n{idea['detail']}")
    st.page_link("views/plan.py", label="Plan & rebalance", icon=":material/arrow_forward:")
