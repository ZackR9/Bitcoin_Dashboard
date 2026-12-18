"""Shakepay crypto transactions export: cost basis, coins still held on
Shakepay, and the withdrawal addresses coins were sent to.

Everything is derived from the one export file at runtime, so uploading a
fresh export (Manage Data) updates basis, balance and tracked addresses with
no config edits: Ledger Live hands out a new receive address per withdrawal,
and every one of them shows up here as a Send row.
"""

import os
import re

import pandas as pd
import streamlit as st

ADDRESS_PATTERNS = {
    "btc": re.compile(r"Bitcoin address (\S+)"),
    "eth": re.compile(r"Ethereum address (\S+)"),
}


@st.cache_data
def _read(csv_path, mtime):
    """Parsed export; mtime is only part of the cache key, so a re-upload
    invalidates the cache without a TTL."""
    df = pd.read_csv(csv_path)
    df["Date"] = pd.to_datetime(df["Date"])
    for col in ("Amount Credited", "Amount Debited", "Book Cost"):
        df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)
    return df


def _load(csv_path):
    if not csv_path or not os.path.exists(csv_path):
        return None
    try:
        return _read(csv_path, os.path.getmtime(csv_path))
    except Exception as e:
        st.error(f"Could not read Shakepay CSV: {e}")
        return None


def load_export(csv_path):
    """The parsed export (DataFrame, Date as datetime) or None. Shared and
    cached: treat it as read-only."""
    return _load(csv_path)


def export_as_of(csv_path):
    """Date of the newest row in the export, or None."""
    df = _load(csv_path)
    if df is None or df.empty:
        return None
    return df["Date"].max().date()


def get_cost_basis(csv_path, asset):
    """Cost basis for one asset ('BTC' or 'ETH') from Shakepay buys.

    Returns dict with amount_purchased, cad_spent, avg_price, buys (DataFrame),
    or None if the CSV is unavailable. Rewards (ShakingSats, cashback) carry
    no cost: they're treated as rebates, not purchases."""
    df = _load(csv_path)
    if df is None:
        return None
    buys = df[(df["Type"] == "Buy") & (df["Asset Credited"] == asset)].copy()
    amount = buys["Amount Credited"].sum()
    spent = buys["Book Cost"].sum()
    return {
        "amount_purchased": amount,
        "cad_spent": spent,
        "avg_price": spent / amount if amount > 0 else 0,
        "buys": buys,
    }


def get_held_on_shakepay(csv_path, asset):
    """Coins still sitting on Shakepay: everything credited (buys + rewards)
    minus everything debited (sends). 0.0 when no export is on file."""
    df = _load(csv_path)
    if df is None:
        return 0.0
    credited = df.loc[df["Asset Credited"] == asset, "Amount Credited"].sum()
    debited = df.loc[df["Asset Debited"] == asset, "Amount Debited"].sum()
    return max(float(credited - debited), 0.0)


def get_withdrawal_addresses(csv_path):
    """{'btc': [...], 'eth': [...]} every address coins were sent to, in
    first-use order."""
    df = _load(csv_path)
    found = {"btc": [], "eth": []}
    if df is None:
        return found
    for desc in df.loc[df["Type"] == "Send", "Description"].dropna():
        for coin, pattern in ADDRESS_PATTERNS.items():
            m = pattern.search(str(desc))
            if m and m.group(1) not in found[coin]:
                found[coin].append(m.group(1))
    return found
