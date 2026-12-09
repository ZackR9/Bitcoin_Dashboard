import os

import pandas as pd
import streamlit as st

import assets
import config
import store
from sources import detect
from sources import metals as metals_source
from sources import shakepay, wealthsimple, ws_export
from ui import cad

cfg = config.load()
state = store.load_state()

st.title("🗂️ Manage Data")
st.caption(
    f"All files live in the data directory (`{os.path.abspath(config.DATA_DIR)}`). "
    "Every save backs up the previous file as `.bak`."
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


# --- Import exports ---
st.header("Import exports")
st.caption(
    "Drop in any mix of **Wealthsimple activity exports** and the **Shakepay crypto "
    "transactions export** — each file is recognised by its columns. Wealthsimple "
    "exports are archived and holdings + cash are rebuilt from all of them (keep "
    "uploading new ones; old ones stay archived, so a year-to-date export is enough). "
    "Shakepay replaces the previous export; BTC/ETH addresses and coins still on "
    "Shakepay update automatically. Afterwards the downloaded files can be deleted."
)
uploads = st.file_uploader(
    "Export CSVs", type="csv", accept_multiple_files=True, key="export_uploads",
)
if uploads and st.button(f"Import {len(uploads)} file(s)", type="primary"):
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
            st.info(f"{up.name}: Shakepay cash export — not needed (the crypto export has every buy)")
        else:
            st.error(f"{up.name}: not a recognised export")
    if ws_changed:
        result, errors = wealthsimple.rebuild(cfg["ws_exports_dir"], cfg["symbol_overrides"])
        for e in errors:
            st.error(e)
        if result:
            show_rebuild(result)
            wealthsimple.apply_rebuild(
                result, cfg["stocks_holdings_csv_path"], cfg["ws_cash_csv_path"]
            )
            st.success("Holdings and cash updated.")

archived = sorted(
    f for f in os.listdir(cfg["ws_exports_dir"]) if f.endswith(".csv")
) if os.path.isdir(cfg["ws_exports_dir"]) else []
with st.expander(f"Archived Wealthsimple exports ({len(archived)})"):
    for name in archived:
        st.write(f"`{name}`")
    if archived and st.button("Rebuild holdings + cash from archive"):
        result, errors = wealthsimple.rebuild(cfg["ws_exports_dir"], cfg["symbol_overrides"])
        for e in errors:
            st.error(e)
        if result:
            show_rebuild(result)
            wealthsimple.apply_rebuild(
                result, cfg["stocks_holdings_csv_path"], cfg["ws_cash_csv_path"]
            )
            st.success("Rebuilt.")

# --- Cash ---
st.header("Cash")
accounts, stale = assets.cash_accounts(cfg, state)
ws_accounts = [a for a in accounts if a["as_of"]]
if ws_accounts:
    st.dataframe(
        pd.DataFrame(ws_accounts), hide_index=True, width="stretch",
        column_config={
            "account_id": None,
            "balance_cad": st.column_config.NumberColumn("Balance (CAD)", format="$%.2f"),
        },
    )
for s in stale:
    c1, c2 = st.columns([4, 1])
    c1.caption(
        f"⚠️ {s['account']} ({cad(s['balance_cad'])} as of {s['as_of']}) isn't in your "
        "newest Wealthsimple export, so it's excluded. Include it in the next export, "
        "enter its balance below, or stop tracking it (closed, or just spending money)."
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
)
if st.button("Save other cash"):
    state["cash_cad"] = cash
    store.save_state(state)
    st.success("Saved.")

# --- Stocks/ETFs ---
st.header("Stocks / ETFs")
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

# --- Shakepay ---
st.header("Shakepay (crypto cost basis)")
btc_addresses, eth_addresses = assets.crypto_addresses(cfg)
for coin in ("BTC", "ETH"):
    basis = shakepay.get_cost_basis(cfg["shakepay_csv_path"], coin)
    if basis and basis["amount_purchased"] > 0:
        held = shakepay.get_held_on_shakepay(cfg["shakepay_csv_path"], coin)
        st.write(
            f"**{coin}:** {basis['amount_purchased']:.6f} bought for "
            f"{cad(basis['cad_spent'])} (avg {cad(basis['avg_price'])}) · "
            f"{held:.8f} still on Shakepay"
        )
if os.path.exists(cfg["shakepay_csv_path"] or ""):
    st.caption(
        f"Tracking {len(btc_addresses)} BTC and {len(eth_addresses)} ETH withdrawal "
        "addresses read from the export."
    )
else:
    st.info("No Shakepay export on file yet — import one above.")

# --- Crypto adjustments ---
st.header("Crypto adjustments")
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
st.header("Metals")
st.caption(
    "One row per purchase: date, metal (gold/silver), fine ounces (actual metal "
    "content, e.g. 0.6 oz for an 80% silver dollar), total cost incl. tax/shipping, "
    "source, item. Gifts: cost = market value on the day received (that's your ACB)."
)
purchases = metals_source.load_purchases(cfg["metals_purchases_csv_path"])
if purchases is None:
    purchases = pd.DataFrame(columns=metals_source.PURCHASE_COLUMNS)
edited_purchases = st.data_editor(
    purchases, num_rows="dynamic", width="stretch", key="metals_editor",
)
if st.button("Save metal purchases"):
    metals_source.save_purchases(edited_purchases, cfg["metals_purchases_csv_path"])
    st.success(f"Wrote {len(edited_purchases)} purchases to {cfg['metals_purchases_csv_path']}.")

# --- Watchlist ---
st.header("Watchlist")
st.caption(
    "Assets to track without holding them. Stocks use Yahoo symbols (NVDA, VFV.TO); "
    "crypto uses CoinGecko ids (solana, cardano)."
)
w1, w2, w3 = st.columns([2, 1, 1])
new_symbol = w1.text_input("Symbol / CoinGecko id", key="watch_symbol")
new_kind = w2.selectbox("Kind", ["stock", "crypto"], key="watch_kind")
if w3.button("Add to watchlist") and new_symbol.strip():
    entry = {"symbol": new_symbol.strip(), "kind": new_kind}
    if entry not in state["watchlist"]:
        state["watchlist"].append(entry)
        store.save_state(state)
    st.rerun()
if state["watchlist"]:
    labels = [f"{w['symbol']} ({w['kind']})" for w in state["watchlist"]]
    to_remove = st.multiselect("Remove entries", labels)
    if to_remove and st.button("Remove selected"):
        state["watchlist"] = [
            w for w, lbl in zip(state["watchlist"], labels) if lbl not in to_remove
        ]
        store.save_state(state)
        st.rerun()
else:
    st.info("Watchlist is empty.")

# --- Transactions ledger ---
st.header("Transactions ledger")
st.caption(
    "Your time-stamped buy record (tax evidence). Rows are added automatically by "
    "'Record a buy' on the Investment page; fix mistakes here and save. Note: "
    "deleting a row does NOT undo the holdings update the buy made."
)
tx = store.load_transactions()
edited_tx = st.data_editor(
    tx, num_rows="dynamic", width="stretch", key="tx_editor",
)
if st.button("Save ledger"):
    store.save_transactions(edited_tx)
    st.success("Ledger saved.")

# --- Config ---
with st.expander("Config (addresses & settings)"):
    st.write(
        "Withdrawal addresses come from the Shakepay export automatically; "
        "`config.json` in the data directory can add extra addresses, the refresh "
        "interval and Yahoo symbol overrides (`stocks.symbol_overrides`)."
    )
    st.json({
        "config_found": cfg["config_found"],
        "refresh_interval": cfg["refresh_interval"],
        "btc_addresses_tracked": list(btc_addresses),
        "eth_addresses_tracked": list(eth_addresses),
        "symbol_overrides": cfg["symbol_overrides"],
        "ws_exports_dir": cfg["ws_exports_dir"],
    })
