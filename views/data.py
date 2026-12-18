import os

import pandas as pd
import streamlit as st

import assets
import config
import store
import ui
from sources import detect
from sources import metals as metals_source
from sources import shakepay, wealthsimple, ws_export
from ui import cad

cfg = config.load()
state = store.load_state()

ui.page_header(
    "Manage data",
    f"Everything lives in the data folder (`{os.path.abspath(config.DATA_DIR)}`). "
    "Every save backs up the previous file as `.bak`.",
)


def show_rebuild(result):
    """Summary of a Wealthsimple rebuild: position changes, cash, anything odd."""
    before = wealthsimple.load_holdings(cfg["stocks_holdings_csv_path"])
    before_rows = before.to_dict("records") if before is not None else []
    changes = ws_export.diff_holdings(before_rows, result["holdings"])
    st.write(
        f"**Wealthsimple:** {len(result['holdings'])} positions, data as of "
        f"{result['as_of']}" + (" — changes:" if changes else " — no position changes.")
    )
    for line in changes:
        st.write(f"`{line}`")
    for rep in result["report"]:
        for r in rep["unmatched_older_rows_in_window"]:
            st.warning(
                f"Kept an older-export row with no match in {rep['export']}: {r['date']} "
                f"{r['account_type']} {r['sub_type']} {r['symbol']} {r['quantity']} {r['amount']}"
            )
    for w in result["warnings"]:
        st.warning(w)


def rebuild_and_apply():
    result, errors = wealthsimple.rebuild(cfg["ws_exports_dir"], cfg["symbol_overrides"])
    for e in errors:
        st.error(e)
    if result:
        show_rebuild(result)
        wealthsimple.apply_rebuild(result, cfg["stocks_holdings_csv_path"], cfg["ws_cash_csv_path"])
        return True
    return False


tabs = st.tabs(
    ["Import", "Cash", "Stocks", "Crypto", "Metals", "Buy ledger", "Settings"], key="data_tabs",
)

# --- Import exports ---
with tabs[0]:
    st.markdown(
        "Drop in any mix of **Wealthsimple activity exports** and the **Shakepay crypto "
        "transactions export**. Each file is recognised by its columns."
    )
    st.caption(
        "Wealthsimple exports are archived and holdings + cash are rebuilt from all of them "
        "(a year-to-date export is enough; older ones stay archived). The Shakepay export "
        "replaces the previous one; wallet addresses and coins still on Shakepay update "
        "automatically. Afterwards the downloaded files can be deleted."
    )
    uploads = st.file_uploader(
        "Export CSVs", type="csv", accept_multiple_files=True, key="export_uploads",
    )
    if uploads and st.button(f"Import {len(uploads)} file(s)", type="primary", icon=":material/upload:"):
        ws_changed = False
        for up in uploads:
            kind = detect.kind_of_bytes(up.getvalue())
            if kind == detect.WEALTHSIMPLE:
                dest, error = wealthsimple.archive_upload(up, cfg["ws_exports_dir"])
                if error:
                    st.error(error)
                elif dest:
                    ws_changed = True
                    st.success(f"{up.name}: archived as {os.path.basename(dest)}")
                else:
                    st.info(f"{up.name}: already archived")
            elif kind == detect.SHAKEPAY_CRYPTO:
                store.save_uploaded(cfg["shakepay_csv_path"], up)
                st.success(f"{up.name}: saved as the Shakepay export")
            elif kind == detect.SHAKEPAY_CASH:
                st.info(f"{up.name}: Shakepay cash export, not needed (the crypto export has every buy)")
            else:
                st.error(f"{up.name}: not a recognised export")
        if ws_changed and rebuild_and_apply():
            st.success("Holdings and cash updated.")

    status = st.columns(2)
    cash_df = wealthsimple.load_cash(cfg["ws_cash_csv_path"])
    ws_as_of = max(cash_df["as_of"].astype(str)) if cash_df is not None and not cash_df.empty else None
    sp_as_of = shakepay.export_as_of(cfg["shakepay_csv_path"])
    fresh_help = (f"Green up to {ui.EXPORT_FRESH_DAYS} days old, orange up to "
                  f"{ui.EXPORT_STALE_DAYS}, red beyond: time for a fresh export.")
    status[0].metric(
        "Wealthsimple data as of", ui.friendly_date(ws_as_of) if ws_as_of else "—",
        delta=ui.days_ago(ws_as_of) if ws_as_of else None, delta_arrow="off",
        delta_color=ui.freshness_tone(ws_as_of) if ws_as_of else "off",
        border=True, height="stretch", help=fresh_help,
    )
    status[1].metric(
        "Shakepay data as of", ui.friendly_date(sp_as_of) if sp_as_of else "—",
        delta=ui.days_ago(sp_as_of) if sp_as_of else None, delta_arrow="off",
        delta_color=ui.freshness_tone(sp_as_of) if sp_as_of else "off",
        border=True, height="stretch", help=fresh_help,
    )

    archived = sorted(
        f for f in os.listdir(cfg["ws_exports_dir"]) if f.endswith(".csv")
    ) if os.path.isdir(cfg["ws_exports_dir"]) else []
    with st.expander(f"Archived Wealthsimple exports ({len(archived)})"):
        for name in archived:
            st.write(f"`{name}`")
        if archived and st.button("Rebuild holdings + cash from archive", icon=":material/sync:"):
            if rebuild_and_apply():
                st.success("Rebuilt.")

    with st.expander("Why not connect to Wealthsimple / Shakepay directly?"):
        st.markdown(
            "Neither offers a personal API. Wealthsimple can only be reached through "
            "unofficial, reverse-engineered logins that need your full credentials and "
            "2FA, grant trading access, and break whenever their app changes; Shakepay has "
            "no account API at all. Exports keep this app read-only and credential-free. "
            "Everything else is already live: prices, FX, on-chain wallet balances (with new "
            "Ledger addresses picked up from Shakepay sends) and the portfolio history."
        )

# --- Cash ---
with tabs[1]:
    accounts, stale = assets.cash_accounts(cfg, state)
    ws_accounts = [a for a in accounts if a["as_of"]]
    if ws_accounts:
        st.dataframe(
            pd.DataFrame(ws_accounts), hide_index=True, width="stretch",
            column_config={
                "account": "Account",
                "account_id": None,
                "balance_cad": st.column_config.NumberColumn("Balance (CAD)", format="dollar"),
                "as_of": "As of",
            },
        )
    for s in stale:
        c1, c2 = st.columns([4, 1], vertical_alignment="center")
        c1.caption(
            f":orange[:material/warning:] {s['account']} ({cad(s['balance_cad'])} as of {s['as_of']}) "
            "isn't in your newest Wealthsimple export, so it's excluded. Include it in the next "
            "export, enter its balance below, or stop tracking it (closed, or just spending money)."
        )
        if c2.button("Stop tracking", key=f"close_{s['account_id']}"):
            state["closed_cash_accounts"] = list(state["closed_cash_accounts"]) + [s["account_id"]]
            store.save_state(state)
            st.rerun()
    if state["closed_cash_accounts"]:
        reopen = st.multiselect(
            "Untracked accounts (select to track again)", state["closed_cash_accounts"],
        )
        if reopen and st.button("Track again"):
            state["closed_cash_accounts"] = [a for a in state["closed_cash_accounts"] if a not in reopen]
            store.save_state(state)
            st.rerun()
    current_cash = state["cash_cad"] if state["cash_cad"] is not None else cfg["cash_cad"]
    cash = st.number_input(
        "Other cash not in the exports (CAD)", min_value=0.0,
        value=float(current_cash), step=100.0,
        help="Any cash held elsewhere that you want counted (e.g. another bank).",
    )
    if st.button("Save other cash"):
        state["cash_cad"] = cash
        store.save_state(state)
        st.success("Saved.")

# --- Stocks/ETFs ---
with tabs[2]:
    st.caption(
        "Rebuilt from your Wealthsimple exports on every import. Edits here (or 'Record a "
        "buy') hold until the next import replaces them. Symbols in Yahoo format (VFV.TO)."
    )
    holdings = wealthsimple.load_holdings(cfg["stocks_holdings_csv_path"])
    if holdings is None:
        holdings = pd.DataFrame(columns=wealthsimple.HOLDINGS_COLUMNS)
    edited_holdings = st.data_editor(
        holdings, num_rows="dynamic", width="stretch", key="holdings_editor",
    )
    if st.button("Save holdings"):
        wealthsimple.save_holdings(edited_holdings, cfg["stocks_holdings_csv_path"])
        st.success(f"Wrote {len(edited_holdings)} holdings to {cfg['stocks_holdings_csv_path']}.")

# --- Crypto ---
with tabs[3]:
    st.markdown("**From the Shakepay export**")
    btc_addresses, eth_addresses = assets.crypto_addresses(cfg)
    for coin in ("BTC", "ETH"):
        basis = shakepay.get_cost_basis(cfg["shakepay_csv_path"], coin)
        if basis and basis["amount_purchased"] > 0:
            held_sp = shakepay.get_held_on_shakepay(cfg["shakepay_csv_path"], coin)
            st.markdown(ui.md_escape(
                f"**{coin}:** {basis['amount_purchased']:.6f} bought for "
                f"{cad(basis['cad_spent'])} (avg {cad(basis['avg_price'])}) · "
                f"{held_sp:.8f} still on Shakepay"
            ))
    if os.path.exists(cfg["shakepay_csv_path"] or ""):
        st.caption(
            f"Tracking {len(btc_addresses)} BTC and {len(eth_addresses)} ETH withdrawal "
            "addresses read from the export."
        )
    else:
        st.info("No Shakepay export on file yet. Import one on the Import tab.")

    st.markdown("**Adjustments**")
    st.caption(
        "Quantity/cost added on top of the automatic numbers, for coins your tracked "
        "addresses and Shakepay export don't cover (bought elsewhere, or a coin the app "
        "doesn't track on-chain). Coins still on Shakepay are already counted. "
        "`coin_id` is the CoinGecko id: bitcoin, ethereum, solana, …"
    )
    adj_df = pd.DataFrame(
        [
            {"coin_id": k, "quantity": v.get("quantity", 0.0), "cost_cad": v.get("cost_cad", 0.0)}
            for k, v in state["crypto_adjustments"].items()
        ],
        columns=["coin_id", "quantity", "cost_cad"],
    )
    edited_adj = st.data_editor(
        adj_df, num_rows="dynamic", width="stretch", key="adj_editor",
    )
    if st.button("Save adjustments"):
        state["crypto_adjustments"] = {
            str(r["coin_id"]).strip().lower(): {
                "quantity": float(r["quantity"] or 0),
                "cost_cad": float(r["cost_cad"] or 0),
            }
            for _, r in edited_adj.iterrows()
            if str(r["coin_id"]).strip() and str(r["coin_id"]).lower() != "nan"
        }
        store.save_state(state)
        st.success("Adjustments saved.")

# --- Metals ---
with tabs[4]:
    st.caption(
        "One row per purchase: date, metal (gold/silver), fine ounces (actual metal "
        "content, e.g. 0.6 oz for an 80% silver dollar), total cost incl. tax/shipping, "
        "source, item. Gifts: cost = market value on the day received (that's your ACB). "
        "Keep rows in purchase order: the portfolio history places undated rows right "
        "after the previous dated one."
    )
    purchases = metals_source.load_purchases(cfg["metals_purchases_csv_path"])
    if purchases is None:
        purchases = pd.DataFrame(columns=metals_source.PURCHASE_COLUMNS)
    edited_purchases = st.data_editor(
        purchases, num_rows="dynamic", width="stretch", key="metals_editor",
        column_config={
            "date": st.column_config.DateColumn("Date", format="YYYY-MM-DD"),
            "metal": st.column_config.SelectboxColumn("Metal", options=["gold", "silver"]),
            "ounces": st.column_config.NumberColumn("Fine oz", format="%.4f"),
            "total_cost_cad": st.column_config.NumberColumn("Total cost (CAD)", format="%.2f"),
            "source": "Source",
            "item": st.column_config.TextColumn("Item", width="large"),
        },
    )
    if st.button("Save metal purchases"):
        metals_source.save_purchases(edited_purchases, cfg["metals_purchases_csv_path"])
        st.success(f"Wrote {len(edited_purchases)} purchases to {cfg['metals_purchases_csv_path']}.")

# --- Transactions ledger ---
with tabs[5]:
    st.caption(
        "Your time-stamped buy record (tax evidence). Rows are added automatically by "
        "'Record a buy' on an asset's page; fix mistakes here and save. Note: "
        "deleting a row does NOT undo the holdings update the buy made."
    )
    tx = store.load_transactions()
    edited_tx = st.data_editor(
        tx, num_rows="dynamic", width="stretch", key="tx_editor",
    )
    if st.button("Save ledger"):
        store.save_transactions(edited_tx)
        st.success("Ledger saved.")

# --- Settings ---
with tabs[6]:
    st.write(
        "Withdrawal addresses come from the Shakepay export automatically; "
        "`config.json` in the data directory can add extra addresses, the refresh "
        "interval and Yahoo symbol overrides (`stocks.symbol_overrides`). The watchlist "
        "lives on the Watchlist page and targets on Plan & rebalance."
    )
    btc_addresses, eth_addresses = assets.crypto_addresses(cfg)
    st.json({
        "config_found": cfg["config_found"],
        "refresh_interval": cfg["refresh_interval"],
        "btc_addresses_tracked": len(btc_addresses),
        "eth_addresses_tracked": len(eth_addresses),
        "symbol_overrides": cfg["symbol_overrides"],
        "ws_exports_dir": cfg["ws_exports_dir"],
        "targets": state.get("targets") or "not set",
    }, expanded=True)
