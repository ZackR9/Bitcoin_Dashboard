import pandas as pd
import streamlit as st

import assets
import config
import performance
import planner
import ui
from ui import cad, cad_signed, sign_pct

cfg = config.load()
data = assets.build(cfg)
alist = data["assets"]
held = assets.held(alist)
total = sum(a["value_cad"] for a in held)

ui.page_header("Holdings", "Every position by asset class. Select a row for its chart, details and to record a buy.")
if not held or total <= 0:
    st.info("No holdings yet. Import your exports on Manage data.", icon=":material/upload:")
    st.stop()

closes, _ = performance.daily_closes(cfg, alist)
trend_by_id = performance.asset_trends(closes, alist)

present = [c for c in ui.CLASS_ORDER if any(a["asset_class"] == c and a["value_cad"] for a in held)]
choice = st.segmented_control(
    "Show", ["All"] + present, default="All", key="holdings_filter", label_visibility="collapsed",
) or "All"


def position_rows(items):
    rows = []
    for a in items:
        t = trend_by_id.get(a["id"]) or {}
        pnl = pnl_pct = None
        if a["cost_cad"] is not None:
            pnl = a["value_cad"] - a["cost_cad"]
            pnl_pct = pnl / a["cost_cad"] * 100 if a["cost_cad"] > 0 else None
        rows.append({
            "id": a["id"],
            "symbol": a["symbol"],
            "name": a["name"],
            "account": a["account"] or ("Physical" if a["kind"] == "metal" else "Ledger / Shakepay"),
            "quantity": a["quantity"],
            "price_cad": a["price_cad"],
            "day_pct": a["change_day_pct"],
            "value_cad": a["value_cad"],
            "weight": a["value_cad"] / total * 100,
            "cost_cad": a["cost_cad"],
            "pnl_cad": pnl,
            "pnl_pct": pnl_pct,
            "from_high": t.get("from_high_pct"),
            "trend": t.get("spark"),
        })
    return pd.DataFrame(rows).sort_values("value_cad", ascending=False)


COLUMNS = {
    "id": None,
    "symbol": st.column_config.TextColumn("Symbol", pinned=True),
    "name": st.column_config.TextColumn("Name", width=160),
    "account": "Account",
    "quantity": st.column_config.NumberColumn("Quantity", format="%.4f"),
    "price_cad": st.column_config.NumberColumn("Price", format="dollar"),
    "day_pct": st.column_config.NumberColumn("Today", format="%+.2f%%",
                                             help="Since the previous close (24h for crypto)."),
    "value_cad": st.column_config.NumberColumn("Value", format="dollar"),
    "weight": st.column_config.NumberColumn("Weight", format="%.1f%%", help="Share of the whole portfolio."),
    "cost_cad": None,  # shown on the asset's page; the gain columns carry it here
    # No format: the Styler shows it signed (+$1,234.56).
    "pnl_cad": st.column_config.NumberColumn("Gain", help="Value minus book cost (CAD)."),
    "pnl_pct": st.column_config.NumberColumn("Gain %", format="%+.1f%%"),
    "from_high": st.column_config.NumberColumn(
        "vs 52w high", format="%+.1f%%",
        help=f"Distance below the highest close of the past year; red from "
             f"{planner.DIP_FROM_HIGH:.0f}%, where Ideas counts it as a dip."),
    "trend": st.column_config.LineChartColumn("3 months", width="small"),
}


def styled(df):
    """Gains and today's move green/red; dips below the 52-week high in red."""
    return ui.style_table(
        df, signed=["day_pct", "pnl_cad", "pnl_pct"], money=["pnl_cad"], strong=["symbol"],
        tones={"from_high": [planner.high_tone(v) for v in df["from_high"]]},
    )

for cls in present:
    if choice not in ("All", cls):
        continue
    items = [a for a in held if a["asset_class"] == cls and a["value_cad"] > 0.005]
    value = sum(a["value_cad"] for a in items)
    costed = [a for a in items if a["cost_cad"] is not None]
    gain = sum(a["value_cad"] - a["cost_cad"] for a in costed)
    cost = sum(a["cost_cad"] for a in costed)
    with st.container(border=True):
        stats = [f"<b>{cad(value, 0)}</b>", f"{value / total * 100:.1f}% of portfolio"]
        if cls != assets.CLASS_CASH and cost:
            tone = ui.sign_tone(gain)
            color = f" style='color:{ui.tone_hex(tone)}'" if tone else ""
            stats.append(
                f"gain <b{color}>{cad_signed(gain, 0)} ({sign_pct(gain / cost * 100, 1)})</b>"
            )
        st.html(
            "<div style='display:flex;align-items:baseline;gap:16px;flex-wrap:wrap'>"
            f"<span style='font-size:1.3rem;font-weight:600'>{ui.swatch(ui.class_color(cls), 12)}{cls}</span>"
            f"<span style='opacity:.8'>{' · '.join(stats)}</span></div>"
        )

        if cls == assets.CLASS_CASH:
            cash = items[0] if items else None
            accounts = pd.DataFrame((cash or {}).get("extra", {}).get("accounts") or [])
            if "as_of" in accounts:
                accounts["as_of"] = pd.to_datetime(accounts["as_of"], errors="coerce")
            st.dataframe(
                accounts, hide_index=True, width="stretch",
                column_config={
                    "account": "Account",
                    "account_id": None,
                    "balance_cad": st.column_config.NumberColumn("Balance", format="dollar"),
                    "as_of": st.column_config.DateColumn("As of", format="MMM D, YYYY",
                                                         help="Date of the export the balance comes from."),
                },
            )
            for s in (cash or {}).get("extra", {}).get("stale") or []:
                st.caption(
                    f":orange[:material/warning:] {s['account']} ({cad(s['balance_cad'])}) is missing "
                    "from your newest Wealthsimple export, so it's excluded. See Manage data → Cash."
                )
            continue

        df = position_rows(items).reset_index(drop=True)
        drop = {}
        if cls != assets.CLASS_STOCKS:
            drop["account"] = None
        event = st.dataframe(
            styled(df), hide_index=True, width="stretch", on_select="rerun",
            selection_mode="single-row", key=f"holdings_{cls}",
            column_config={**COLUMNS, **drop}, height=ui.table_height(len(df)),
        )
        if event.selection.rows:
            ui.open_asset(df.iloc[event.selection.rows[0]]["id"])

        warn, info = ":orange[:material/warning:]", ":gray[:material/history:]"
        notes = []
        for a in items:
            if a["cost_cad"] is None and not a["extra"].get("fetch_failed"):
                notes.append((warn, f"{a['symbol']}: cost basis unknown, so it's left out of gain totals."))
            if a["kind"] == "metal" and a["extra"].get("missing_cost_rows"):
                notes.append((warn,
                    f"{a['name']}: {a['extra']['missing_cost_rows']} purchase(s) have no cost, so "
                    "book cost is understated (Manage data → Metals)."
                ))
            if a["kind"] == "crypto" and a["extra"].get("fetch_failed"):
                notes.append((warn, f"{a['symbol']}: on-chain balance lookup failed, so the quantity "
                                    "may be incomplete and it's left out of gain totals until it works."))
            elif a["kind"] == "crypto" and a["extra"].get("stale_since"):
                notes.append((info,
                    f"{a['symbol']}: live balance lookup failed, so the on-chain quantity is the "
                    f"last good one, from {ui.friendly_time(a['extra']['stale_since'])}."
                ))
        for icon, n in notes:
            st.caption(f"{icon} {n}")

st.caption(
    "Gain = value − book cost for current positions (average cost). USD-listed stocks are "
    "converted at today's rate. Trend lines use daily closes in the listing currency."
)
