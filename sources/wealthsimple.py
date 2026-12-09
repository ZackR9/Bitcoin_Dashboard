"""Wealthsimple positions and cash for the app.

ws_holdings.csv and ws_cash.csv are derived files: rebuilt from every raw
activity export archived under exports/wealthsimple/ (see ws_export.py for
how overlapping exports are merged). ws_holdings.csv stays hand-editable and
'Record a buy' still updates it; the next rebuild replaces it with whatever
the exports say, which by then includes that buy.
"""

import os
import shutil

import pandas as pd
import streamlit as st

from sources import ws_export

HOLDINGS_COLUMNS = ws_export.HOLDINGS_COLUMNS
CASH_COLUMNS = ws_export.CASH_COLUMNS


def _backup(path):
    if os.path.exists(path):
        shutil.copy2(path, path + ".bak")


# --- Holdings CSV ---
def load_holdings(csv_path):
    if not csv_path or not os.path.exists(csv_path):
        return None
    try:
        df = pd.read_csv(csv_path)
        missing = [c for c in HOLDINGS_COLUMNS if c not in df.columns]
        if missing:
            st.error(f"Holdings CSV is missing columns: {missing}")
            return None
        return df
    except Exception as e:
        st.error(f"Could not read holdings CSV: {e}")
        return None


def save_holdings(df, csv_path):
    _backup(csv_path)
    df.to_csv(csv_path, index=False)


# --- Cash CSV (balances per WS account) ---
def load_cash(csv_path):
    """Current cash accounts as a DataFrame, or None if never imported."""
    if not csv_path or not os.path.exists(csv_path):
        return None
    try:
        df = pd.read_csv(csv_path)
        df["current"] = df["current"].astype(str).str.lower() == "true"
        return df
    except Exception as e:
        st.error(f"Could not read Wealthsimple cash CSV: {e}")
        return None


# --- Rebuild from archived exports ---
def archive_upload(uploaded_file, exports_dir):
    """Save an uploaded export into the archive; returns (archived_path or
    None if it was a duplicate, error)."""
    os.makedirs(exports_dir, exist_ok=True)
    tmp = os.path.join(exports_dir, ".upload.tmp")
    with open(tmp, "wb") as f:
        f.write(uploaded_file.getbuffer())
    try:
        return ws_export.store_export(tmp, exports_dir), None
    except ValueError as e:
        return None, str(e)
    finally:
        os.remove(tmp)


def rebuild(exports_dir, overrides=None):
    """ws_export.rebuild over every archived export, or (None, errors)."""
    exports, errors = ws_export.read_dir(exports_dir)
    if not exports:
        return None, errors or ["No Wealthsimple exports archived yet."]
    return ws_export.rebuild(exports, overrides), errors


def apply_rebuild(result, holdings_path, cash_path):
    """Write the rebuilt holdings + cash (previous files backed up as .bak)."""
    ws_export.write_csv(holdings_path, result["holdings"], HOLDINGS_COLUMNS)
    ws_export.write_csv(cash_path, result["cash"], CASH_COLUMNS)
